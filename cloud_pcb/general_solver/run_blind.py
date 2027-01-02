"""Board-agnostic blind PCB solver consuming an arbitrary `blind_spec.json`.

Design constraints (strict zero-overfitting):
- Strictly reads ONLY `blind_spec.json` (never accesses any sealed reference files).
- Uses general EDA algorithms applicable to any PCB:
  1. Netlist-topology classification & perimeter-rail header/testpad alignment
  2. Value- and pin-capacity-aware IC decoupling capacitor assignment (no round-robin)
  3. Functional micro-clustering (coupled 2-pin chains + multi-pass barycenter refinement)
  4. Pitch-aware NetClass clearance clamping & microstrip impedance calibration
  5. Pre-route SMD GND pad fanout vias directly to inner planes (eliminating outer GND chains)
  6. Dual Specctra DSN/SES autorouter bake-off (fastroute v0.1.14 vs freerouting v2.5.0)
  7. True 4-layer GND copper pours (F.Cu, In1.Cu, In2.Cu, B.Cu) + GND stitching via fence
  8. Hole-free KiCad Zone export, rotated oval/roundrect RS-274X + Excellon export,
     and independent PyGerber + Shapely LVS/DRC + GND-plane continuity verification.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import time
import uuid
import warnings
from collections import defaultdict
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from gerbonara.apertures import CircleAperture, ExcellonTool, ObroundAperture, RectangleAperture
from gerbonara.excellon import ExcellonFile
from gerbonara.graphic_objects import Flash, Line, Region
from gerbonara.rs274x import GerberFile
from gerbonara.utils import MM
from kiutils.board import Board
from kiutils.footprint import DrillDefinition, Footprint, Pad
from kiutils.items.brditems import LayerToken, Segment, Stackup, StackupLayer, Via
from kiutils.items.common import Coordinate, Effects, Font, Net, Position, Stroke
from kiutils.items.fpitems import FpRect, FpText
from kiutils.items.gritems import GrLine
from kiutils.items.zones import FilledPolygon, FillSettings, Zone, ZonePolygon
from pygerber.gerberx3.api.v2 import GerberFile as PyGerberFile
from shapely.affinity import rotate as shp_rotate
from shapely.affinity import scale as shp_scale
from shapely.affinity import translate as shp_translate
from shapely.geometry import LineString as ShpLineString
from shapely.geometry import MultiPolygon as ShpMultiPolygon
from shapely.geometry import Point as ShpPoint
from shapely.geometry import Polygon as ShpPolygon
from shapely.geometry import box as shp_box
from shapely.geometry.polygon import orient as shp_orient
from shapely.ops import split as shp_split
from shapely.ops import unary_union

from cloud_pcb.general_solver.geometry import UnsupportedPadOffset, require_centered_drill_pads
from cloud_pcb.layout_route.dsn_ses_bridge import (
    _footprint_ref,
    _rotate_kicad,
    board_to_dsn,
    merge_ses_into_board,
    parse_ses,
)
from cloud_pcb.verify_gate.gerber_drc import (
    COPPER_LAYERS,
    _compute_min_annular_ring,
    _gerber_layer_union,
)
from cloud_pcb.verify_gate.fabrication_lands import PLATED_LANDS_GATE, StrictCopperParser, audit_fabrication_lands
from cloud_pcb.verify_gate.trace_widths import MINIMUM_TRACK_WIDTH_MM, TRACK_WIDTH_GATE, audit_trace_width_file
from contracts.schemas import NetClassRule, RoutingBenchmark, save_json
from cloud_pcb.general_solver.topology import analyze_topology, macro_targets
from cloud_pcb.general_solver.semantics import component_envelope, infer_rf, rf_keepouts, world_box, pad_bounds
from cloud_pcb.general_solver.power import specialize_power_rules, power_islands, width_distribution

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BLIND_SPEC = PROJECT_ROOT / "benchmark_case" / "blind_spec.json"
DEFAULT_OUTDIR = PROJECT_ROOT / "artifacts" / "blind_benchmark"


def _rounded_rect_points(
    w: float, h: float, radius: float, segs_per_corner: int = 8
) -> list[tuple[float, float]]:
    """Return closed polygon vertices (CCW) for [0..w] x [0..h] with corner radius."""
    r = max(0.0, min(radius, min(w, h) / 2.0 - 0.1))
    if r <= 1e-3:
        return [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)]
    corners = [
        (w - r, r, -math.pi / 2.0, 0.0),
        (w - r, h - r, 0.0, math.pi / 2.0),
        (r, h - r, math.pi / 2.0, math.pi),
        (r, r, math.pi, 1.5 * math.pi),
    ]
    pts: list[tuple[float, float]] = []
    for cx, cy, a0, a1 in corners:
        for k in range(segs_per_corner + 1):
            ang = a0 + (a1 - a0) * (k / segs_per_corner)
            pts.append((round(cx + r * math.cos(ang), 4), round(cy + r * math.sin(ang), 4)))
    return pts


def _comp_local_bbox(comp: dict[str, Any]) -> tuple[float, float, float, float]:
    """Compute local-frame (min_x, min_y, max_x, max_y) around all component pads."""
    pads = comp.get("pads", [])
    if not pads:
        return (-1.0, -1.0, 1.0, 1.0)
    min_x,min_y,max_x,max_y=pad_bounds(comp)
    body=component_envelope(comp)['bbox_mm']
    if comp.get('side')=='bottom': min_x,max_x=-max_x,-min_x
    return (min(min_x,body[0]),min(min_y,body[1]),max(max_x,body[2]),max(max_y,body[3]))


def _rotated_bbox(
    bbox: tuple[float, float, float, float], angle_deg: float
) -> tuple[float, float, float, float]:
    """Axis-aligned bounding box of a local bbox rotated by KiCad angle_deg."""
    x0, y0, x1, y1 = bbox
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    rot = [_rotate_kicad(cx, cy, angle_deg) for cx, cy in corners]
    xs = [p[0] for p in rot]
    ys = [p[1] for p in rot]
    return (min(xs), min(ys), max(xs), max(ys))


def _is_power_net(name: str) -> bool:
    u = name.upper()
    if u in {"GND", "AGND", "DGND", "PGND", "VSS", "VBUS", "VCC", "VDD", "VBAT", "VIN", "VOUT", "5V", "3V3", "3.3V", "1V8", "12V"}:
        return True
    return u.startswith("+") or u.startswith("VDD_") or u.startswith("VCC_")


def _is_gnd_net(name: str) -> bool:
    u = name.upper()
    return u in {"GND", "AGND", "DGND", "PGND", "VSS"}


def _fastroute_connectivity(report: dict) -> dict:
    """Keep the engine's connection count separate from its named-net count."""
    stats = report.get("stats", {})
    entries = report.get("unrouted", [])
    net_count = int(stats.get("nets", 0))
    connection_count = int(stats.get("unrouted", 0))
    names = sorted({entry["net"] for entry in entries if entry.get("net")})
    has_net_breakdown = len(entries) == connection_count and all(entry.get("net") for entry in entries)
    return {
        "nets": net_count, "connections": stats.get("connections"),
        "unrouted_connections": connection_count,
        "unrouted_net_names": names if has_net_breakdown else None,
        "routed_nets": max(0, net_count - (len(names) if has_net_breakdown else connection_count)),
    }


def _plane_ground_net(board: Board) -> Net | None:
    """Select one connected plane domain without equating different net IDs."""
    recognized = [net for net in board.nets if _is_gnd_net(net.name)]
    if len(recognized) <= 1:
        return recognized[0] if recognized else None
    used = {
        p.net.number
        for footprint in board.footprints for p in footprint.pads
        if p.net and p.type != "np_thru_hole" and _is_copper_pad(p)
    }
    return next((net for net in recognized if net.number in used), recognized[0])


def _parse_capacitance_farads(val: str, fp_name: str = "") -> float:
    """Parse capacitor value like '100nF', '10uF', '22pF', '0.1u' -> Farads."""
    s = (val or "").strip().lower().replace("μ", "u")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(p|n|u|m)?\s*f?", s)
    if m:
        num = float(m.group(1))
        unit = m.group(2) or ""
        scale = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3}.get(unit, 1e-6)
        return num * scale
    fp = fp_name.lower()
    if "1206" in fp or "1210" in fp or "elec" in fp:
        return 22e-6
    if "0805" in fp:
        return 4.7e-6
    return 100e-9


def _calibrate_diff_pair_geometry(target_ohm: float, h_mm: float = 0.2104, er: float = 4.4, t_mm: float = 0.035) -> tuple[float, float]:
    """Microstrip differential pair (trace_width_mm, gap_mm) for target Z_diff on 4L prepreg."""
    # Single-ended Z0 ~ (87 / sqrt(er + 1.41)) * ln(5.98*h / (0.8*w + t))
    # Z_diff ~ 2 * Z0 * (1 - 0.48 * exp(-0.96 * gap / h))
    # Search manufacturable widths [0.18..0.35] and gaps [0.13..0.35]
    best = (0.22, 0.18)
    best_err = float("inf")
    for iw in range(18, 36):
        w = iw * 0.01
        z0 = (87.0 / math.sqrt(er + 1.41)) * math.log((5.98 * h_mm) / (0.8 * w + t_mm))
        for ig in range(13, 36):
            g = ig * 0.01
            zd = 2.0 * z0 * (1.0 - 0.48 * math.exp(-0.96 * g / h_mm))
            err = abs(zd - target_ohm) + 0.02 * abs(w - 0.25)
            if err < best_err:
                best_err = err
                best = (round(w, 3), round(g, 3))
    return best


def _is_copper_pad(pad: Pad) -> bool:
    """Return True if a kiutils Pad has copper on any layer (excludes F.Paste/F.Mask-only apertures)."""
    if pad.type in ("thru_hole", "np_thru_hole"):
        return True
    return any(l.endswith(".Cu") or l == "*.Cu" for l in (pad.layers or []))


class PlacementExhausted(RuntimeError):
    """The conventional placer used all of its candidate slots."""


def _classify_components_and_place(
    spec: dict[str, Any],
    *,
    value_normalize: bool = False,
    packing_order: str | None = None,
    packing_compact: bool = False,
    packing_two_sided: bool = False,
    protect_sides: bool = False,
) -> tuple[dict[str, tuple[float, float, float]], dict[str, Any]]:
    """General topology-aware placement + perimeter rail alignment + IC-specific cap matching."""
    outline = spec["board_outline_mm"]
    W = float(outline["width"])
    H = float(outline["height"])
    ox = float(outline.get("origin_x", 0.0))
    oy = float(outline.get("origin_y", 0.0))
    cr = float(outline.get("corner_radius_mm", 0.0))

    board_poly = ShpPolygon(outline.get('vertices_mm') or _rounded_rect_points(W, H, cr))
    body_edge_buffer = .50 if packing_order is not None and packing_compact else 1.0
    safe_inner_poly = board_poly.buffer(-body_edge_buffer)

    placed: dict[str, tuple[float, float, float]] = {}
    occupied_by_ref: dict[str, Any] = {}
    fixed_obstacles: list[Any] = []
    mechanical_regions = ()
    if protect_sides:
        from cloud_pcb.general_solver.two_side_packing import (
            PlacementGeometryUnsupported, component_z_range, hits_mechanical_keepout,
            mechanical_keepouts, mounting_guard_radius, noninterfering,
        )
        mechanical_regions = mechanical_keepouts(spec)
        if any(part.get("side", "top") not in ("top", "bottom") for part in spec["components"]):
            raise PlacementGeometryUnsupported("Unknown explicit component side")

    # Reserve mounting hole keepout circles
    for mh in spec.get("mounting_holes", []):
        mx = float(mh["x_mm"]) - ox
        my = float(mh["y_mm"]) - oy
        r = mounting_guard_radius(mh) if protect_sides else float(mh["drill_mm"]) / 2.0 + 1.0
        fixed_obstacles.append(ShpPoint(mx, my).buffer(r, resolution=24))

    comp_by_ref: dict[str, dict[str, Any]] = {c["refdes"]: c for c in spec["components"]}
    local_bboxes = {ref: _comp_local_bbox(c) for ref, c in comp_by_ref.items()}
    hierarchy=analyze_topology(spec,value_normalize=value_normalize)
    targets=macro_targets(spec,hierarchy)

    def _world_pad_pos(ref: str, pad: dict[str, Any], x: float, y: float, ang: float) -> tuple[float, float]:
        flip=-1 if comp_by_ref[ref].get('side')=='bottom' else 1
        dx, dy = _rotate_kicad(flip*float(pad["x_rel_mm"]), float(pad["y_rel_mm"]), ang)
        return x + dx, y + dy

    def _courtyard_geom(ref: str, x: float, y: float, ang: float, pad_margin: float) -> Any:
        bx0, by0, bx1, by1 = _rotated_bbox(local_bboxes[ref], ang)
        return shp_box(x + bx0 - pad_margin, y + by0 - pad_margin, x + bx1 + pad_margin, y + by1 + pad_margin)

    side_geometry_local = {}
    side_geometry_placed = {}

    def typed_pose(ref, pose, side, *, cached=False):
        from cloud_pcb.general_solver.two_side_packing import local_occupancy
        x, y, angle = pose
        key = (ref, side, angle)
        if key not in side_geometry_local:
            side_geometry_local[key] = local_occupancy(comp_by_ref[ref], side).rotate(angle)
        if not cached:
            return side_geometry_local[key].translate(x, y)
        if (entry := side_geometry_placed.get(ref)) is None or entry[:2] != (pose, side):
            entry = (pose, side, side_geometry_local[key].translate(x, y))
            side_geometry_placed[ref] = entry
        return entry[2]

    def _is_valid_slot(ref: str, x: float, y: float, ang: float, margin: float = 0.65, ignore_ref: str | None = None) -> bool:
        g = _courtyard_geom(ref, x, y, ang, margin)
        if not safe_inner_poly.contains(g):
            return False
        for obs in fixed_obstacles:
            if g.intersects(obs):
                return False
        side = comp_by_ref[ref].get("side", "top")
        # In the opt-in path explicit assembly restrictions also count before
        # reaching the final two-sided packing attempt.
        if mechanical_regions:
            try:
                shape = typed_pose(ref, (x, y, ang), side)
                if hits_mechanical_keepout(shape.body, component_z_range(comp_by_ref[ref], side), mechanical_regions):
                    return False
            except PlacementGeometryUnsupported as exc:
                raise PlacementExhausted(str(exc)) from exc
        for oref, occ in occupied_by_ref.items():
            if oref == ignore_ref:
                continue
            if comp_by_ref[oref].get('side','top')!=comp_by_ref[ref].get('side','top'):
                if protect_sides:
                    old_side = comp_by_ref[oref].get('side', 'top')
                    try:
                        new_shape = typed_pose(ref, (x, y, ang), side)
                        old_shape = typed_pose(oref, placed[oref], old_side, cached=True)
                    except PlacementGeometryUnsupported as exc:
                        raise PlacementExhausted(str(exc)) from exc
                    if not noninterfering(side, new_shape, old_side, old_shape):
                        return False
                    continue
                # Bodies may overlap across sides, but plated pins occupy both sides.
                thru=[p for p in comp_by_ref[oref]['pads'] if p.get('type') in ('thru_hole','np_thru_hole')]
                for p in thru:
                    px,py=_world_pad_pos(oref,p,*placed[oref])
                    if g.intersects(ShpPoint(px,py).buffer(max(p['w_mm'],p['h_mm'])/2+0.3)): return False
                continue
            if g.intersects(occ):
                return False
        return True

    # 1. Pin mechanical edge connectors first
    edge_refs: set[str] = set()
    edge_sides: set[str] = set()
    for ec in spec.get("edge_connectors", []):
        ref = ec["refdes"]
        if ref not in comp_by_ref:
            continue
        ex = float(ec["x_mm"]) - ox
        ey = float(ec["y_mm"]) - oy
        ang = float(ec.get("angle_deg", 0.0))
        placed[ref] = (ex, ey, ang)
        occupied_by_ref[ref] = _courtyard_geom(ref, ex, ey, ang, 0.55)
        edge_refs.add(ref)
        if ec.get("edge_side"):
            edge_sides.add(str(ec["edge_side"]).lower())

    # Antenna lobes inferred in footprint coordinates must face a board edge.
    for ref,comp in comp_by_ref.items():
        rf=infer_rf(comp)
        if ref in placed or not rf or 'local_bbox_mm' not in rf: continue
        best=None
        for angle in (0.,90.,180.,270.):
            b=_rotated_bbox(tuple(pad_bounds(comp)),angle)
            lobe=world_box(rf['local_bbox_mm'],(0,0,angle)).centroid
            candidates=[(-b[0]+0.51,H/2),(W-b[2]-0.51,H/2),(W/2,-b[1]+0.51),(W/2,H-b[3]-0.51)]
            for x,y in candidates:
                physical=world_box(local_bboxes[ref],(x,y,angle))
                pads_geom=world_box(pad_bounds(comp),(x,y,angle))
                if not board_poly.buffer(-.50).covers(pads_geom): continue
                if any(physical.intersects(g) for g in fixed_obstacles+list(occupied_by_ref.values())): continue
                antenna=world_box(rf['local_bbox_mm'],(x,y,angle))
                score=antenna.intersection(board_poly).area
                if best is None or score<best[0]: best=(score,(x,y,angle))
        if best:
            placed[ref]=best[1]; occupied_by_ref[ref]=_courtyard_geom(ref,*best[1],0.65); edge_refs.add(ref)
            kg=world_box(rf['local_bbox_mm'],best[1]); fixed_obstacles.append(kg)

    # 2. Build netlist topology purely from spec["nets"]
    nets: dict[str, list[list[str]]] = spec.get("nets", {})
    power_rails = {r["net"] for r in spec.get("design_requirements", {}).get("power_rails", [])}
    power_rails |= {n for n in nets if _is_power_net(n)}
    gnd_names = {n for n in power_rails if _is_gnd_net(n)} or {"GND"}
    non_gnd_rails = power_rails - gnd_names

    comp_signal_neighbors: dict[str, set[str]] = defaultdict(set)
    comp_signal_nets: dict[str, set[str]] = defaultdict(set)
    for nname, pins in nets.items():
        if not nname or nname in gnd_names:
            continue
        refs_on_net = [p[0] for p in pins if p[0] in comp_by_ref]
        if nname not in power_rails:
            for r in refs_on_net:
                comp_signal_nets[r].add(nname)
                for r2 in refs_on_net:
                    if r != r2:
                        comp_signal_neighbors[r].add(r2)

    ics: list[str] = []
    regulators: list[str] = []
    multi_pin_headers: list[str] = []
    single_pad_tp: list[str] = []
    signal_passives: list[str] = []
    bypass_caps: list[str] = []

    for ref, comp in comp_by_ref.items():
        if ref in edge_refs:
            continue
        pads = comp.get("pads", [])
        npads = len(pads)
        fp_name = comp.get("footprint_name", "").lower()
        pad_nets = {p.get("net") for p in pads if p.get("net")}
        non_pwr = {n for n in pad_nets if n not in power_rails}
        cu_pads = [
            p for p in pads
            if p.get("type") == "thru_hole"
            or any(str(l).endswith(".Cu") or l == "*.Cu" for l in (p.get("layers") or ["F.Cu"]))
        ]
        th_count = sum(1 for p in cu_pads if p.get("type") == "thru_hole")
        is_th_conn = th_count >= max(1, len(cu_pads) // 2) if cu_pads else False

        if npads == 1:
            single_pad_tp.append(ref)
        elif (
            is_th_conn
            or "pinheader" in fp_name
            or "pinsocket" in fp_name
            or "header" in fp_name
            or "jst" in fp_name
            or "terminal" in fp_name
        ):
            multi_pin_headers.append(ref)
        elif npads >= 3:
            pwr_touch = pad_nets & non_gnd_rails
            if len(pwr_touch) >= 2 and npads <= 8 and len(non_pwr) == 0:
                regulators.append(ref)
            else:
                ics.append(ref)
        else:
            has_gnd = bool(pad_nets & gnd_names)
            has_rail = bool(pad_nets & non_gnd_rails)
            if not non_pwr and has_gnd and has_rail:
                bypass_caps.append(ref)
            else:
                signal_passives.append(ref)

    ics.sort(key=lambda r: (-len(comp_signal_nets[r]), -len(comp_by_ref[r]["pads"]), r))

    def _hpwl_cost(ref: str, cx: float, cy: float, ang: float, tx: float, ty: float, anchor_weight: float = 0.15) -> float:
        cost = 0.0
        for pad in comp_by_ref[ref]["pads"]:
            nn = pad.get("net")
            if not nn or nn in gnd_names:
                continue
            w = 0.20 if nn in power_rails else 1.0
            px, py = _world_pad_pos(ref, pad, cx, cy, ang)
            for other_ref, other_pin in nets.get(nn, []):
                if other_ref == ref or other_ref not in placed:
                    continue
                oxp, oyp, oang = placed[other_ref]
                opad = next((op for op in comp_by_ref[other_ref]["pads"] if op["num"] == other_pin), None)
                if opad is None:
                    continue
                wx, wy = _world_pad_pos(other_ref, opad, oxp, oyp, oang)
                cost += w * (abs(px - wx) + abs(py - wy))
        return cost + anchor_weight * math.hypot(cx - tx, cy - ty)

    def _find_nearest_legal(
        ref: str,
        tx: float,
        ty: float,
        prefer_angles: tuple[float, ...] = (0.0, 90.0, 180.0, 270.0),
        margin: float = 0.65,
        step: float = 0.6,
        max_radius: float = 38.0,
        ignore_self: bool = False,
        custom_cost: Any = None,
    ) -> tuple[float, float, float]:
        best_cost = float("inf")
        best_pos: tuple[float, float, float] | None = None
        tx_c = max(1.8, min(W - 1.8, tx))
        ty_c = max(1.8, min(H - 1.8, ty))
        ig = ref if ignore_self else None

        for r_ring in [k * step for k in range(int(max_radius / step) + 1)]:
            if r_ring == 0.0:
                pts = [(tx_c, ty_c)]
            else:
                n_ang = max(8, int(2 * math.pi * r_ring / max(step, 0.8)))
                pts = [
                    (
                        tx_c + r_ring * math.cos(2 * math.pi * k / n_ang),
                        ty_c + r_ring * math.sin(2 * math.pi * k / n_ang),
                    )
                    for k in range(n_ang)
                ]
            found_ring = False
            for cx, cy in pts:
                for ang in prefer_angles:
                    if _is_valid_slot(ref, cx, cy, ang, margin=margin, ignore_ref=ig):
                        cval = custom_cost(cx, cy, ang) if custom_cost else _hpwl_cost(ref, cx, cy, ang, tx, ty)
                        if cval < best_cost:
                            best_cost = cval
                            best_pos = (round(cx, 3), round(cy, 3), ang)
                            found_ring = True
            if found_ring and best_pos is not None:
                return best_pos

        if margin > 0.30:
            return _find_nearest_legal(
                ref, tx, ty, prefer_angles, margin=max(0.28, margin - 0.25), step=0.5, max_radius=45.0,
                ignore_self=ignore_self, custom_cost=custom_cost
            )
        if not protect_sides and comp_by_ref[ref].get('side','top')=='top' and len(comp_by_ref[ref]['pads'])<=2 and all(p.get('type')=='smd' for p in comp_by_ref[ref]['pads']):
            comp_by_ref[ref]['side']='bottom'
            local_bboxes[ref]=_comp_local_bbox(comp_by_ref[ref])
            return _find_nearest_legal(ref,tx,ty,prefer_angles,margin=0.55,step=0.5,max_radius=45.0,ignore_self=ignore_self,custom_cost=custom_cost)
        raise PlacementExhausted(f"Unable to place component {ref} without overlap on {W}x{H} mm board")

    def _barycenter(ref: str, default_xy: tuple[float, float]) -> tuple[float, float]:
        xs: list[float] = []
        ys: list[float] = []
        for nname, pins in nets.items():
            if not nname or nname in gnd_names:
                continue
            if not any(p[0] == ref for p in pins):
                continue
            wt = 4 if nname not in power_rails else 1
            for other_ref, other_pin in pins:
                if other_ref != ref and other_ref in placed:
                    oxp, oyp, oang = placed[other_ref]
                    opad = next((op for op in comp_by_ref[other_ref]["pads"] if op["num"] == other_pin), None)
                    if opad:
                        wx, wy = _world_pad_pos(other_ref, opad, oxp, oyp, oang)
                        xs.extend([wx] * wt)
                        ys.extend([wy] * wt)
        if not xs:
            return default_xy
        return (sum(xs) / len(xs), sum(ys) / len(ys))

    if packing_order is not None:
        from cloud_pcb.general_solver.placement_recovery import PackingExhausted, pack_movable

        margin = .28  # The ordinary nearest-slot search already uses this fallback.
        occupied_margin = {
            ref: distance
            for group, distance in ((ics, .85), (regulators, .85), (multi_pin_headers, .55),
                                    (single_pad_tp, .50), (signal_passives, .48), (bypass_caps, .45))
            for ref in group
        }
        if ics:
            occupied_margin[ics[0]] = 1.10

        def commit(ref, x, y, angle):
            placed[ref] = (x, y, angle)
            space = margin if packing_compact else occupied_margin.get(ref, .48)
            occupied_by_ref[ref] = _courtyard_geom(ref, x, y, angle, space)

        def support_bounds(ref):
            return [geometry.bounds for geometry in [*fixed_obstacles, *occupied_by_ref.values()]]

        header_refs = set(multi_pin_headers)

        def recovery_target(ref):
            x, y = _barycenter(ref, targets.get(ref, (W / 2, H / 2)))
            if packing_compact:
                return (0 if x <= W / 2 else W, 0 if y <= H / 2 else H)
            if ref in header_refs:
                x0, y0, x1, y1 = local_bboxes[ref]
                length = max(x1 - x0, y1 - y0) + 2 * (body_edge_buffer + margin)
                sides = []
                if length <= H:
                    sides.extend(((0, y), (W, y)))
                if length <= W:
                    sides.extend(((x, 0), (x, H)))
                if sides:
                    return min(sides, key=lambda point: math.hypot(point[0] - x, point[1] - y))
            return x, y

        if packing_two_sided:
            from cloud_pcb.general_solver.two_side_packing import PlacementGeometryUnsupported, pack_two_sided
            protected_nets = frozenset(
                pair[key] for pair in spec.get("design_requirements", {}).get("differential_pairs", [])
                for key in ("pos_net", "neg_net")
            )

            def commit_side(ref, pose, side):
                if side == "bottom" and "side" not in comp_by_ref[ref]:
                    comp_by_ref[ref]["side"] = side
                placed[ref] = pose

            try:
                auto_bottom = pack_two_sided(
                    comp_by_ref, placed, board_poly, fixed_obstacles, recovery_target, commit_side,
                    board_size=(W, H), mode=packing_order, protected_nets=protected_nets,
                    mechanical_regions=mechanical_regions,
                )
            except (PackingExhausted, PlacementGeometryUnsupported) as exc:
                raise PlacementExhausted(str(exc)) from exc
        else:
            auto_bottom = None
            try:
                pack_movable(
                    [ref for ref in comp_by_ref if ref not in placed], local_bboxes,
                    recovery_target,
                    lambda ref, x, y, angle: _is_valid_slot(ref, x, y, angle, margin),
                    commit, (W, H), mode=packing_order, clearance=margin, support_bounds=support_bounds,
                    edge_inset=body_edge_buffer,
                )
            except PackingExhausted as exc:
                raise PlacementExhausted(str(exc)) from exc
        recovery_meta = {"order": packing_order, "courtyard_margin_mm": margin,
                         "body_edge_buffer_mm": 0 if packing_two_sided else body_edge_buffer,
                         "compact": packing_compact}
        if auto_bottom is not None:
            recovery_meta.update(two_sided=True, auto_bottom=auto_bottom, copper_edge_mm=.50)
        return placed, {
            "board_width_mm": W, "board_height_mm": H, "corner_radius_mm": cr,
            "groups": {
                "edge_connectors": sorted(edge_refs), "ics": ics, "regulators": regulators,
                "multi_pin_headers": multi_pin_headers, "single_pad_tp": single_pad_tp,
                "signal_passives": signal_passives, "bypass_caps": bypass_caps,
            },
            "total_placed": len(placed), "hierarchy": hierarchy,
            "component_sides": {ref: part.get("side", "top") for ref, part in comp_by_ref.items()},
            "placement_recovery": recovery_meta,
        }

    # 3. Place central MCU & Regulators & Secondary ICs
    if ics:
        mcu_ref = ics[0]
        # Start near center; slightly shift away from left edge connector if board is compact
        cx0, cy0 = W * 0.50, H * 0.45
        pos = _find_nearest_legal(mcu_ref, cx0, cy0, margin=1.5)
        placed[mcu_ref] = pos
        occupied_by_ref[mcu_ref] = _courtyard_geom(mcu_ref, *pos, 1.1)

    pwr_anchor = (W * 0.25, H * 0.55)
    if edge_refs:
        er = next(iter(edge_refs))
        ex, ey, _ = placed[er]
        pwr_anchor = (min(W - 8.0, ex + 10.0), min(H - 6.0, ey + 4.0))
    for reg in regulators:
        tx, ty = _barycenter(reg, pwr_anchor)
        pos = _find_nearest_legal(reg, tx, ty, margin=1.0)
        placed[reg] = pos
        occupied_by_ref[reg] = _courtyard_geom(reg, *pos, 0.85)

    rem_ics = ics[1:]
    for idx, ref in enumerate(rem_ics):
        ang0 = (idx + 0.5) * (2.0 * math.pi / max(len(rem_ics), 1))
        fallback = (W * 0.55 + 11.0 * math.cos(ang0), H * 0.50 + 9.0 * math.sin(ang0))
        target=targets.get(ref,fallback)
        bx,by=_barycenter(ref,target)
        tx,ty=(0.75*target[0]+0.25*bx,0.75*target[1]+0.25*by)
        pos = _find_nearest_legal(ref, tx, ty, margin=1.0)
        placed[ref] = pos
        occupied_by_ref[ref] = _courtyard_geom(ref, *pos, 0.85)

    # 4. Place multi-pin headers ALONG BOARD PERIMETER EDGES (parallel to edge)
    multi_pin_headers.sort(key=lambda r: (-len(comp_by_ref[r]["pads"]), r))
    # Build perimeter rail candidates on Top, Bottom, Right, Left (skip side occupied by edge connector if tight)
    for ref in multi_pin_headers:
        bx, by = _barycenter(ref, (W * 0.5, H * 0.2))
        lx0, ly0, lx1, ly1 = local_bboxes[ref]
        w0, h0 = lx1 - lx0, ly1 - ly0
        # Determine horizontal vs vertical natural footprint orientation
        # Long dimension should run parallel to the chosen edge
        horiz_angles = (0.0, 180.0) if w0 >= h0 else (90.0, 270.0)
        vert_angles = (90.0, 270.0) if w0 >= h0 else (0.0, 180.0)

        best_edge_cost = float("inf")
        best_edge_pos: tuple[float, float, float] | None = None

        # Sample perimeter bands: top, bottom, right, left
        edge_bands: list[tuple[list[tuple[float, float]], tuple[float, ...]]] = []
        # Top edge band (y = 2.4..5.5)
        top_pts = [(x, y) for y in (2.6, 3.6, 5.2, 6.8) for x in [4.0 + 1.5 * k for k in range(int((W - 8.0) / 1.5) + 1)]]
        edge_bands.append((top_pts, horiz_angles))
        # Bottom edge band
        bot_pts = [(x, y) for y in (H - 2.6, H - 3.6, H - 5.2, H - 6.8) for x in [4.0 + 1.5 * k for k in range(int((W - 8.0) / 1.5) + 1)]]
        edge_bands.append((bot_pts, horiz_angles))
        # Right edge band
        right_pts = [(x, y) for x in (W - 2.6, W - 3.8, W - 5.5, W - 7.5) for y in [4.0 + 1.5 * k for k in range(int((H - 8.0) / 1.5) + 1)]]
        edge_bands.append((right_pts, vert_angles))
        if "left" not in edge_sides:
            left_pts = [(x, y) for x in (2.6, 3.8, 5.5) for y in [4.0 + 1.5 * k for k in range(int((H - 8.0) / 1.5) + 1)]]
            edge_bands.append((left_pts, vert_angles))

        for pts, angs in edge_bands:
            for cx, cy in pts:
                for ang in angs:
                    if _is_valid_slot(ref, cx, cy, ang, margin=0.65):
                        edge_dist = min(cx, W - cx, cy, H - cy)
                        cval = _hpwl_cost(ref, cx, cy, ang, bx, by, anchor_weight=0.05) + 1.8 * edge_dist
                        if cval < best_edge_cost:
                            best_edge_cost = cval
                            best_edge_pos = (round(cx, 3), round(cy, 3), ang)

        if best_edge_pos is None:
            best_edge_pos = _find_nearest_legal(ref, bx, by, margin=0.65)
        placed[ref] = best_edge_pos
        occupied_by_ref[ref] = _courtyard_geom(ref, *best_edge_pos, 0.55)

    # 5. Place single-pad test/solder points neatly aligned along available perimeter edge
    # Sort by connected net neighbor coordinate for untangled fanout
    def _tp_sort_key(r: str) -> tuple[float, float]:
        bx, by = _barycenter(r, (W * 0.9, H * 0.5))
        return (round(by, 1), round(bx, 1))

    single_pad_tp.sort(key=_tp_sort_key)
    for ref in single_pad_tp:
        bx, by = _barycenter(ref, (W * 0.9, H * 0.5))
        # Prefer right edge or bottom/top perimeter rail
        cand_rails = (
            [(W - 3.2, 4.0 + 1.2 * k) for k in range(int((H - 8.0) / 1.2) + 1)]
            + [(4.0 + 1.5 * k, 2.8) for k in range(int((W - 8.0) / 1.5) + 1)]
            + [(4.0 + 1.5 * k, H - 2.8) for k in range(int((W - 8.0) / 1.5) + 1)]
        )
        best_tp_cost = float("inf")
        best_tp_pos: tuple[float, float, float] | None = None
        for cx, cy in cand_rails:
            for ang in (0.0, 90.0):
                if _is_valid_slot(ref, cx, cy, ang, margin=0.55):
                    edge_dist = min(cx, W - cx, cy, H - cy)
                    cval = _hpwl_cost(ref, cx, cy, ang, bx, by, anchor_weight=0.05) + 1.5 * edge_dist
                    if cval < best_tp_cost:
                        best_tp_cost = cval
                        best_tp_pos = (round(cx, 3), round(cy, 3), ang)
        if best_tp_pos is None:
            best_tp_pos = _find_nearest_legal(ref, bx, by, margin=0.55)
        placed[ref] = best_tp_pos
        occupied_by_ref[ref] = _courtyard_geom(ref, *best_tp_pos, 0.50)

    # 6. Refine secondary ICs (now that headers are placed!)
    for ref in rem_ics:
        tx, ty = _barycenter(ref, (placed[ref][0], placed[ref][1]))
        if any(ref in g['anchors'] for g in hierarchy['repeated_channels']):
            tx,ty=targets[ref]
        pos = _find_nearest_legal(ref, tx, ty, margin=0.85, ignore_self=True)
        placed[ref] = pos
        occupied_by_ref[ref] = _courtyard_geom(ref, *pos, 0.75)

    # 8. IC-Specific Value- and Pin-Capacity-Aware Decoupling Capacitor Assignment
    # Collect exact world coords of every non-GND power pin on ICs, regulators, edge connectors
    rail_pins: dict[str, list[dict[str, Any]]] = defaultdict(list)
    ic_pin_counts: dict[str, int] = {r: len(comp_by_ref[r]["pads"]) for r in comp_by_ref}
    for ref in [*ics, *regulators, *edge_refs]:
        if ref not in placed:
            continue
        cx, cy, cang = placed[ref]
        role = "reg" if ref in regulators else ("edge" if ref in edge_refs else "ic")
        for pad in comp_by_ref[ref]["pads"]:
            pn = pad.get("net")
            if pn in non_gnd_rails:
                wx, wy = _world_pad_pos(ref, pad, cx, cy, cang)
                rail_pins[pn].append({
                    "ref": ref,
                    "pad": pad["num"],
                    "wx": wx,
                    "wy": wy,
                    "role": role,
                    "weight": ic_pin_counts[ref],
                    "assigned": 0,
                })

    # Sort bypass caps: bulk (>= 4.7uF) first (for regulators/edges), then small high-freq caps
    cap_records = []
    for ref in bypass_caps:
        comp = comp_by_ref[ref]
        cap_f = _parse_capacitance_farads(comp.get("value", ""), comp.get("footprint_name", ""))
        rail = next((p.get("net") for p in comp["pads"] if p.get("net") in non_gnd_rails), "+3V3")
        cap_records.append((ref, cap_f, rail))
    cap_records.sort(key=lambda t: (-t[1], t[0]))

    # Track total caps assigned per IC ref to ensure proportional distribution across ICs
    ic_cap_load: dict[str, float] = defaultdict(float)
    for ref, cap_f, rail in cap_records:
        candidates = rail_pins.get(rail) or []
        if not candidates:
            pos = _find_nearest_legal(ref, W * 0.5, H * 0.5, margin=0.50)
            placed[ref] = pos
            occupied_by_ref[ref] = _courtyard_geom(ref, *pos, 0.45)
            continue

        is_bulk = cap_f >= 4.7e-6
        if is_bulk:
            # Bulk caps strongly prefer regulators first, then power-entry edge, then largest IC
            def _bulk_score(t: dict[str, Any]) -> tuple[int, float, int]:
                role_pri = 0 if t["role"] == "reg" else (1 if t["role"] == "edge" else 2)
                return (role_pri, t["assigned"], -t["weight"])
            target = min(candidates, key=_bulk_score)
        else:
            # High-freq decoupling caps go to uncovered IC power pins first, balanced by sqrt(pin_count)
            def _hf_score(t: dict[str, Any]) -> tuple[int, int, float, float]:
                role_pri = 0 if t["role"] == "ic" else 1
                cap_norm = ic_cap_load[t["ref"]] / max(math.sqrt(t["weight"]), 1.0)
                return (role_pri, t["assigned"], cap_norm, -t["weight"])
            target = min(candidates, key=_hf_score)

        target["assigned"] += 1
        ic_cap_load[target["ref"]] += 1.0
        tx, ty = target["wx"], target["wy"]

        # Minimize distance from cap's power pad directly to the target IC power pin!
        pwr_pad = next((p for p in comp_by_ref[ref]["pads"] if p.get("net") == rail), comp_by_ref[ref]["pads"][0])

        def _cap_pin_cost(cx: float, cy: float, ang: float, _pp: dict[str, Any] = pwr_pad, _tx: float = tx, _ty: float = ty) -> float:
            px, py = _world_pad_pos(ref, _pp, cx, cy, ang)
            return math.hypot(px - _tx, py - _ty)

        pos = _find_nearest_legal(ref, tx, ty, margin=0.45, step=0.4, max_radius=25.0, custom_cost=_cap_pin_cost)
        placed[ref] = pos
        occupied_by_ref[ref] = _courtyard_geom(ref, *pos, 0.42)


    # 7. Place signal_passives using dynamic placed-neighbor degree + micro-clustering
    rem_passives = set(signal_passives)
    ordered_passives: list[str] = []
    while rem_passives:
        # Pick passive with highest number of already-placed neighbors (tie-break: smallest pad count / ref)
        nxt = max(
            rem_passives,
            key=lambda r: (
                sum(1 for nb in comp_signal_neighbors[r] if nb in placed),
                len(comp_signal_nets[r]),
                r,
            ),
        )
        rem_passives.remove(nxt)
        ordered_passives.append(nxt)
        tx, ty = _barycenter(nxt, (W * 0.5, H * 0.5))
        pos = _find_nearest_legal(nxt, tx, ty, margin=0.55)
        placed[nxt] = pos
        occupied_by_ref[nxt] = _courtyard_geom(nxt, *pos, 0.48)

    # 1 refinement pass on signal_passives so coupled chains (e.g., LED <-> R) pull tight
    for ref in ordered_passives:
        tx, ty = _barycenter(ref, (placed[ref][0], placed[ref][1]))
        pos = _find_nearest_legal(ref, tx, ty, margin=0.52, ignore_self=True)
        placed[ref] = pos
        occupied_by_ref[ref] = _courtyard_geom(ref, *pos, 0.46)

    meta = {
        "board_width_mm": W,
        "board_height_mm": H,
        "corner_radius_mm": cr,
        "groups": {
            "edge_connectors": sorted(edge_refs),
            "ics": ics,
            "regulators": regulators,
            "multi_pin_headers": multi_pin_headers,
            "single_pad_tp": single_pad_tp,
            "signal_passives": ordered_passives,
            "bypass_caps": bypass_caps,
        },
        "total_placed": len(placed),
        "hierarchy": hierarchy,
        "component_sides": {r:c.get('side','top') for r,c in comp_by_ref.items()},
    }
    return placed, meta


def _compute_min_pad_gap_by_class(
    spec: dict[str, Any],
    net_to_class: dict[str, str],
) -> dict[str, float]:
    """Measure physical edge-to-edge gap between distinct-net copper pads per NetClass."""
    min_gap: dict[str, float] = {}
    for comp in spec.get("components", []):
        pads = [
            p for p in comp.get("pads", [])
            if p.get("type") in ("thru_hole", "np_thru_hole")
            or any(str(l).endswith(".Cu") or l == "*.Cu" for l in (p.get("layers") or ["F.Cu"]))
        ]
        if len(pads) < 2:
            continue
        for i in range(len(pads)):
            p1 = pads[i]
            n1 = p1.get("net") or ""
            c1 = net_to_class.get(n1, "DEFAULT") if n1 else "DEFAULT"
            x1, y1, w1, h1 = float(p1["x_rel_mm"]), float(p1["y_rel_mm"]), float(p1["w_mm"]), float(p1["h_mm"])
            for j in range(i + 1, len(pads)):
                p2 = pads[j]
                n2 = p2.get("net") or ""
                if n1 and n1 == n2:
                    continue
                x2, y2, w2, h2 = float(p2["x_rel_mm"]), float(p2["y_rel_mm"]), float(p2["w_mm"]), float(p2["h_mm"])
                gx = abs(x1 - x2) - (w1 + w2) / 2.0
                gy = abs(y1 - y2) - (h1 + h2) / 2.0
                gap = max(gx, gy) if (gx > 0 or gy > 0) else 0.0
                if gap > 0.02:
                    c2 = net_to_class.get(n2, "DEFAULT") if n2 else "DEFAULT"
                    for cls in (c1, c2):
                        if cls not in min_gap or gap < min_gap[cls]:
                            min_gap[cls] = gap
    return min_gap


def _build_blind_kicad_board(
    spec: dict[str, Any],
    placed: dict[str, tuple[float, float, float]],
    *, guard_holes: bool = False,
) -> tuple[Board, dict[str, NetClassRule], dict[str, str], list[dict[str, Any]], ShpPolygon]:
    """Construct unrouted 4-layer kiutils Board with pitch-safe rules & impedance diff pairs."""
    outline = spec["board_outline_mm"]
    W = float(outline["width"])
    H = float(outline["height"])
    ox = float(outline.get("origin_x", 0.0))
    oy = float(outline.get("origin_y", 0.0))
    cr = float(outline.get("corner_radius_mm", 0.0))

    board_poly = ShpPolygon(outline.get('vertices_mm') or _rounded_rect_points(W, H, cr))

    board = Board.create_new()
    board.version = "20231120"
    board.generator = "cloud_pcb_general_solver"
    board.general.thickness = 1.6
    board.layers = [
        LayerToken(ordinal=0, name="F.Cu", type="signal"),
        LayerToken(ordinal=1, name="In1.Cu", type="power"),
        LayerToken(ordinal=2, name="In2.Cu", type="power"),
        LayerToken(ordinal=31, name="B.Cu", type="signal"),
        LayerToken(ordinal=34, name="B.Paste", type="user"),
        LayerToken(ordinal=35, name="F.Paste", type="user"),
        LayerToken(ordinal=36, name="B.SilkS", type="user"),
        LayerToken(ordinal=37, name="F.SilkS", type="user"),
        LayerToken(ordinal=38, name="B.Mask", type="user"),
        LayerToken(ordinal=39, name="F.Mask", type="user"),
        LayerToken(ordinal=44, name="Edge.Cuts", type="user"),
        LayerToken(ordinal=46, name="B.CrtYd", type="user"),
        LayerToken(ordinal=47, name="F.CrtYd", type="user"),
        LayerToken(ordinal=48, name="B.Fab", type="user"),
        LayerToken(ordinal=49, name="F.Fab", type="user"),
    ]
    board.setup.stackup = Stackup(
        layers=[
            StackupLayer(name="F.Cu", type="copper", thickness=0.035),
            StackupLayer(name="dielectric 1", type="prepreg", thickness=0.2104, material="FR4-7628", epsilonR=4.4),
            StackupLayer(name="In1.Cu", type="copper", thickness=0.0175),
            StackupLayer(name="dielectric 2", type="core", thickness=1.065, material="FR4", epsilonR=4.5),
            StackupLayer(name="In2.Cu", type="copper", thickness=0.0175),
            StackupLayer(name="dielectric 3", type="prepreg", thickness=0.2104, material="FR4-7628", epsilonR=4.4),
            StackupLayer(name="B.Cu", type="copper", thickness=0.035),
        ]
    )

    edge_pts = list(board_poly.exterior.coords)[:-1]
    for p1, p2 in zip(edge_pts, edge_pts[1:] + edge_pts[:1]):
        board.graphicItems.append(
            GrLine(start=Position(X=p1[0], Y=p1[1]), end=Position(X=p2[0], Y=p2[1]), layer="Edge.Cuts", width=0.1)
        )

    net_names = sorted({n for n in spec.get("nets", {}).keys() if n})
    gnd_first = [n for n in net_names if _is_gnd_net(n)]
    others = [n for n in net_names if not _is_gnd_net(n)]
    if "GND" not in gnd_first:
        gnd_first.insert(0, "GND")
    ordered_nets = gnd_first + others

    board.nets = [Net(number=0, name="")]
    net_map: dict[str, Net] = {}
    for idx, nname in enumerate(ordered_nets, start=1):
        net_obj = Net(number=idx, name=nname)
        board.nets.append(net_obj)
        net_map[nname] = net_obj

    for comp in spec["components"]:
        ref = comp["refdes"]
        fx, fy, fang = placed[ref]
        fp = Footprint()
        fp.libraryNickname = "cloud_pcb_blind"
        fp.entryName = comp.get("footprint_name", ref)
        fp.layer = 'B.Cu' if comp.get('side')=='bottom' else 'F.Cu'
        fp.position = Position(X=fx, Y=fy, angle=fang)
        fp.properties = {"Reference": ref, "Value": comp.get("value", "")}
        envelope=component_envelope(comp)
        fp.properties['MCAD_Envelope']='family='+envelope['family']+';bbox_mm='+','.join(f'{v:.4f}' for v in envelope['bbox_mm'])+f";height_mm={envelope['height_mm']:.4f};verified={str(envelope['verified']).lower()};height_source="+envelope['height_source']
        bx0, by0, bx1, by1 = _comp_local_bbox(comp)
        eff = Effects(font=Font(width=0.6, height=0.6, thickness=0.12))
        side_prefix = "B" if fp.layer == "B.Cu" else "F"
        fp.graphicItems = [
            FpText(type="reference", text=ref, position=Position(X=0.0, Y=by0 - 0.8), layer=f"{side_prefix}.SilkS", effects=eff),
            FpText(type="value", text=comp.get("value", ""), position=Position(X=0.0, Y=by1 + 0.8), layer=f"{side_prefix}.Fab", effects=eff),
            FpRect(start=Position(X=bx0 - 0.15, Y=by0 - 0.15), end=Position(X=bx1 + 0.15, Y=by1 + 0.15), layer=f"{side_prefix}.CrtYd", stroke=Stroke(width=0.12)),
        ]
        for pspec in comp["pads"]:
            pad = Pad()
            pad.number = str(pspec["num"])
            pad.type = pspec.get("type", "smd")
            pad.shape = pspec.get("shape", "rect")
            # KiCad stores pad angle as board-absolute orientation
            flip=-1 if fp.layer=='B.Cu' else 1
            pad.position = Position(X=flip*float(pspec["x_rel_mm"]), Y=float(pspec["y_rel_mm"]), angle=fang+flip*float(pspec.get('angle_rel_deg',0)))
            pad.size = Position(X=float(pspec["w_mm"]), Y=float(pspec["h_mm"]))
            pad.pinType=pspec.get('pin_type');pad.pinFunction=pspec.get('pin_function')
            if 'roundrect_ratio' in pspec: pad.roundrectRatio=float(pspec['roundrect_ratio'])
            if pad.type in ("thru_hole", "np_thru_hole"):
                pad.drill = DrillDefinition(diameter=float(pspec.get("drill_mm") or 0.9))
                if pspec.get('drill_shape')=='oval':
                    pad.drill.oval=True;pad.drill.diameter=float(pspec['drill_width_mm']);pad.drill.width=float(pspec['drill_height_mm'])
                if 'drill_offset_mm' in pspec:
                    dx,dy=pspec['drill_offset_mm'];pad.drill.offset=Position(X=flip*dx,Y=dy)
                pad.layers = ["*.Cu", "*.Mask"]
            else:
                pad.layers = list(pspec.get("layers") or ["F.Cu", "F.Paste", "F.Mask"])
                if fp.layer=='B.Cu': pad.layers=[l.replace('F.','B.') for l in pad.layers]
            nname = pspec.get("net")
            if nname and nname in net_map:
                pad.net = net_map[nname]
            fp.pads.append(pad)
        board.footprints.append(fp)

    keepouts: list[dict[str, Any]] = []
    mounting_pads = set()
    for idx, mh in enumerate(spec.get("mounting_holes", []), start=1):
        mx = float(mh["x_mm"]) - ox
        my = float(mh["y_mm"]) - oy
        drill = float(mh["drill_mm"])
        fp = Footprint()
        fp.libraryNickname = "cloud_pcb_blind"
        fp.entryName = f"MountingHole_{drill}mm"
        fp.layer = "F.Cu"
        fp.position = Position(X=mx, Y=my, angle=0.0)
        fp.properties = {"Reference": f"H{idx}", "Value": f"M_{drill}mm"}
        pad = Pad()
        pad.number = "1"
        pad.type = "np_thru_hole"
        pad.shape = "circle"
        pad.position = Position(X=0.0, Y=0.0)
        pad.size = Position(X=drill, Y=drill)
        pad.drill = DrillDefinition(diameter=drill)
        pad.layers = ["*.Cu", "*.Mask"]
        fp.pads.append(pad)
        board.footprints.append(fp)

        if guard_holes:
            mounting_pads.add(id(pad))
            continue
        kr = drill / 2.0 + 0.55
        keepouts.append({"x_min": mx - kr, "y_min": my - kr, "x_max": mx + kr, "y_max": my + kr, "layers": ["F.Cu", "B.Cu"]})

    # Net classes & impedance calibration
    net_to_class: dict[str, str] = {}
    dreq = spec.get("design_requirements", {})
    for pr in dreq.get("power_rails", []):
        if not _is_gnd_net(pr["net"]):
            net_to_class[pr["net"]] = "POWER"
    diff_targets: list[float] = []
    for dp in dreq.get("differential_pairs", []):
        net_to_class[dp["pos_net"]] = "DIFF_PAIR"
        net_to_class[dp["neg_net"]] = "DIFF_PAIR"
        if dp.get("target_diff_impedance_ohm"):
            diff_targets.append(float(dp["target_diff_impedance_ohm"]))
    for hsn in dreq.get("high_speed_or_clock_nets", []):
        net_to_class.setdefault(hsn, "HIGH_SPEED")
    for nname in ordered_nets:
        if not _is_gnd_net(nname) and _is_power_net(nname):
            net_to_class.setdefault(nname, "POWER")

    target_zdiff = diff_targets[0] if diff_targets else 100.0
    diff_w, diff_gap = _calibrate_diff_pair_geometry(target_zdiff)

    # Pitch-aware clearance clamping so fine-pitch pads (e.g. 0.5mm pitch) never cause unfixable violations
    min_gaps = _compute_min_pad_gap_by_class(spec, net_to_class)
    is_ultra_fine = min(min_gaps.values(), default=0.25) <= 0.22

    def _safe_clr(cls_name: str, desired: float) -> float:
        phys = min_gaps.get(cls_name, 0.25)
        return round(min(desired, max(0.125, phys - 0.002)), 3)

    des_clr = 0.130 if is_ultra_fine else 0.150
    sig_w = 0.16 if is_ultra_fine else 0.20
    pwr_width = 0.25 if is_ultra_fine else (0.35 if min_gaps.get("POWER", 0.30) < 0.28 else 0.42)
    via_pad = 0.50 if is_ultra_fine else 0.55
    via_drill = 0.25 if is_ultra_fine else 0.30

    netclasses = {
        "POWER": NetClassRule(name="POWER", trace_width_mm=pwr_width, clearance_mm=_safe_clr("POWER", des_clr), via_drill_mm=via_drill, via_pad_mm=via_pad, max_current_a=2.0, zero_via_allowed=True),
        "DIFF_PAIR": NetClassRule(name="DIFF_PAIR", trace_width_mm=diff_w, clearance_mm=_safe_clr("DIFF_PAIR", max(des_clr, diff_gap)), via_drill_mm=via_drill, via_pad_mm=via_pad, max_current_a=0.3, zero_via_allowed=True),
        "HIGH_SPEED": NetClassRule(name="HIGH_SPEED", trace_width_mm=sig_w, clearance_mm=_safe_clr("HIGH_SPEED", des_clr), via_drill_mm=via_drill, via_pad_mm=via_pad, max_current_a=0.3, zero_via_allowed=True),
        "DEFAULT": NetClassRule(name="DEFAULT", trace_width_mm=sig_w, clearance_mm=_safe_clr("DEFAULT", des_clr), via_drill_mm=via_drill, via_pad_mm=via_pad, max_current_a=0.5, zero_via_allowed=True),
    }

    netclasses,net_to_class,_=specialize_power_rules(spec,netclasses,net_to_class)
    from dataclasses import replace
    for i,pair in enumerate(dreq.get('differential_pairs',[])):
        width,gap=_calibrate_diff_pair_geometry(float(pair.get('target_diff_impedance_ohm',100)))
        name=f'DIFF_PAIR_{i:03d}'
        netclasses[name]=replace(netclasses['DIFF_PAIR'],name=name,trace_width_mm=width,diff_pair_gap_mm=gap,impedance_ohm=float(pair.get('target_diff_impedance_ohm',100)))
        net_to_class[pair['pos_net']]=name;net_to_class[pair['neg_net']]=name
    rf_regions,_=rf_keepouts(spec,placed)
    keepouts.extend(rf_regions)
    from kiutils.items.zones import KeepoutSettings
    for ko in rf_regions:
        zone=Zone(); zone.layers=list(ko['layers']); zone.name='RF_antenna'
        zone.keepoutSettings=KeepoutSettings(tracks='not_allowed',vias='not_allowed',pads='not_allowed',copperpour='not_allowed',footprints='allowed')
        zone.polygons=[ZonePolygon(coordinates=[Coordinate(X=x,Y=y) for x,y in ko['polygon_mm']])]
        board.zones.append(zone)

    if guard_holes:
        from cloud_pcb.general_solver.hole_guards import drill_guards
        keepouts.extend(drill_guards(board, _pad_world_polygon_kicad, mounting_pads=mounting_pads))
    return board, netclasses, net_to_class, keepouts, board_poly


def _routing_board(spec, placed, guard_holes):
    if guard_holes:
        return _build_blind_kicad_board(spec, placed, guard_holes=True)
    return _build_blind_kicad_board(spec, placed)


def _pad_world_polygon_kicad(fp: Footprint, pad: Pad) -> Any:
    """Return Shapely polygon of pad in KiCad world frame (Y-down), supporting oval & roundrect."""
    fx, fy = float(fp.position.X), float(fp.position.Y)
    fang = float(fp.position.angle or 0.0)
    dx, dy = _rotate_kicad(float(pad.position.X), float(pad.position.Y), fang)
    gx, gy = fx + dx, fy + dy
    sx, sy = float(pad.size.X), float(pad.size.Y)
    pang = float(pad.position.angle or 0.0)
    if pad.shape == "circle":
        return ShpPoint(gx, gy).buffer(max(sx / 2.0, 1e-4))
    if pad.shape == "oval":
        r = max(min(sx, sy) / 2.0, 1e-4)
        if sx >= sy:
            ex = max(sx / 2.0 - r, 0.0)
            g = ShpLineString([(gx - ex, gy), (gx + ex, gy)]).buffer(r)
        else:
            ey = max(sy / 2.0 - r, 0.0)
            g = ShpLineString([(gx, gy - ey), (gx, gy + ey)]).buffer(r)
        return shp_rotate(g, -pang, origin=(gx, gy)) if abs(pang) > 1e-6 else g
    if pad.shape == "roundrect":
        rr = min(sx, sy) * float(getattr(pad, "roundrectRatio", None) or 0.25)
        rr = max(0.0, min(rr, min(sx, sy) / 2.0 - 1e-4))
        g = shp_box(gx - sx / 2.0 + rr, gy - sy / 2.0 + rr, gx + sx / 2.0 - rr, gy + sy / 2.0 - rr).buffer(rr) if rr > 1e-4 else shp_box(gx - sx / 2.0, gy - sy / 2.0, gx + sx / 2.0, gy + sy / 2.0)
        return shp_rotate(g, -pang, origin=(gx, gy)) if abs(pang) > 1e-6 else g
    g = shp_box(gx - sx / 2.0, gy - sy / 2.0, gx + sx / 2.0, gy + sy / 2.0)
    return shp_rotate(g, -pang, origin=(gx, gy)) if abs(pang) > 1e-6 else g


def _add_gnd_fanout_vias(
    board: Board,
    board_poly: ShpPolygon,
    keepouts: list[dict[str, Any]],
    channel_corridors: Any = None,
    *,
    octagonal_keepouts: bool = False,
    via_pad_d: float = 0.55,
    via_drill_d: float = 0.30,
    corridor_penalty: float = 40.0,
    dense_escape_repair: bool = False,
    smd_via_clearance: float = 0.08,
    use_smd_bbox_guard: bool = False,
    register_intersecting_grounded: bool = False,
    best_bridge_target: bool = False,
    ic_escape_rings: dict[int, Any] | None = None,
    ic_escape_penalty: float = 0.0,
) -> tuple[set[str], dict[str, list[str]], dict[str, Any]]:
    """Place verified outward SMD GND fanout vias (and interior thermal EPAD vias) to In1.Cu/In2.Cu."""
    gnd_net_obj = _plane_ground_net(board)
    if gnd_net_obj is None:
        return set(), {}, {"fanout_vias_added": 0, "unvia_gnd_pins": []}

    gnd_net_num = int(gnd_net_obj.number)
    gnd_net_name = str(gnd_net_obj.name)
    safe_zone = board_poly.buffer(-0.65)
    rf_obstacles=[shp_box(k['x_min'],k['y_min'],k['x_max'],k['y_max']) for k in keepouts if k.get('kind')=='rf']
    if rf_obstacles: safe_zone=safe_zone.difference(unary_union(rf_obstacles))

    non_gnd_pads: list[Any] = []
    all_smd_pads: list[Any] = []
    hole_obst: list[Any] = []
    gnd_smd_pads: list[dict[str, Any]] = []
    gnd_th_pins: list[str] = []
    fp_grounded_geoms: dict[int, list[Any]] = defaultdict(list)

    for idx, fp in enumerate(board.footprints):
        ref = str(fp.properties.get("Reference", f"FP{idx}")) if isinstance(fp.properties, dict) else f"FP{idx}"
        fx, fy = float(fp.position.X), float(fp.position.Y)
        fang = float(fp.position.angle or 0.0)

        cu_pads = [pad for pad in fp.pads if _is_copper_pad(pad)]
        fp_pad_polys: list[Any] = []
        fp_non_gnd_centers: list[tuple[float, float]] = []
        fp_cu_local_pts: list[tuple[float, float]] = []

        for pad in cu_pads:
            pg = _pad_world_polygon_kicad(fp, pad)
            fp_pad_polys.append(pg)
            if pad.type == "np_thru_hole":
                d = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else 2.2
                from cloud_pcb.general_solver.geometry import drill_geometry
                hole_obst.append(drill_geometry(fp,pad).buffer(.50))
                continue
            fp_cu_local_pts.append((float(pad.position.X), float(pad.position.Y)))
            owns_ground = pad.net is not None and pad.net.number == gnd_net_num
            if pad.type == "thru_hole":
                if owns_ground:
                    gnd_th_pins.append(f"{ref}-{pad.number}")
                    fp_grounded_geoms[idx].append(pg)
                else:
                    non_gnd_pads.append(pg)
                    hole_obst.append(pg)
                    dx, dy = _rotate_kicad(float(pad.position.X), float(pad.position.Y), fang)
                    fp_non_gnd_centers.append((fx + dx, fy + dy))
            else:
                all_smd_pads.append(shp_box(*pg.bounds) if use_smd_bbox_guard else pg)
                if not owns_ground:
                    non_gnd_pads.append(pg)
                    dx, dy = _rotate_kicad(float(pad.position.X), float(pad.position.Y), fang)
                    fp_non_gnd_centers.append((fx + dx, fy + dy))

        ic_interior = None
        if len(cu_pads) >= 4 and fp_pad_polys:
            b = unary_union(fp_pad_polys).bounds
            if b[2] - b[0] > 1.0 and b[3] - b[1] > 1.0:
                ic_interior = shp_box(b[0] + 0.15, b[1] + 0.15, b[2] - 0.15, b[3] - 0.15)

        if len(fp_cu_local_pts) >= 6:
            fp_min_x = min(pt[0] for pt in fp_cu_local_pts)
            fp_max_x = max(pt[0] for pt in fp_cu_local_pts)
            fp_min_y = min(pt[1] for pt in fp_cu_local_pts)
            fp_max_y = max(pt[1] for pt in fp_cu_local_pts)
        else:
            fp_min_x = fp_max_x = fp_min_y = fp_max_y = 0.0

        for pad in cu_pads:
            if pad.type == "smd" and pad.net and pad.net.number == gnd_net_num:
                lx, ly = float(pad.position.X), float(pad.position.Y)
                dx, dy = _rotate_kicad(lx, ly, fang)
                px, py = fx + dx, fy + dy
                sx, sy = float(pad.size.X), float(pad.size.Y)
                pg = _pad_world_polygon_kicad(fp, pad)
                epad_size_ok = (
                    (min(sx, sy) >= 1.2 and sx * sy >= 2.0)
                    if dense_escape_repair
                    else (sx >= 1.6 and sy >= 1.6)
                )
                is_interior_epad = (
                    len(fp_cu_local_pts) >= 6
                    and epad_size_ok
                    and (fp_min_x + 0.35 <= lx <= fp_max_x - 0.35)
                    and (fp_min_y + 0.35 <= ly <= fp_max_y - 0.35)
                )
                min_ng_dist = (
                    min((math.hypot(px - nx, py - ny) for nx, ny in fp_non_gnd_centers), default=9.9)
                )
                gnd_smd_pads.append({
                    "fp_idx": idx,
                    "ref": ref,
                    "pnum": str(pad.number),
                    "px": px,
                    "py": py,
                    "fcx": fx,
                    "fcy": fy,
                    "pad_r": max(sx, sy) / 2.0,
                    "sx": sx,
                    "sy": sy,
                    "pg": pg,
                    "ic_interior": ic_interior,
                    "is_interior_epad": is_interior_epad,
                    "is_fine_pitch": (ic_interior is not None and min_ng_dist < 0.75),
                    "layer": 'B.Cu' if 'B.Cu' in pad.layers and 'F.Cu' not in pad.layers else 'F.Cu',
                })

    # Place largest/interior thermal pads first so overlapping sub-pads inherit connectivity
    gnd_smd_pads.sort(key=lambda d: (0 if d["is_interior_epad"] else 1, -(d["sx"] * d["sy"]), d["ref"], d["pnum"]))

    non_gnd_union = unary_union(non_gnd_pads) if non_gnd_pads else None
    all_smd_union = unary_union(all_smd_pads) if all_smd_pads else None
    hole_union = unary_union(hole_obst) if hole_obst else None
    placed_via_pts: list[tuple[float, float]] = []
    unvia_pins: list[str] = []
    unvia_records: list[dict[str, Any]] = []

    def _mark_grounded(fp_i: int, geom: Any) -> None:
        fp_grounded_geoms[fp_i].append(geom)
        if dense_escape_repair and any(r["fp_idx"] == fp_i and r["is_interior_epad"] for r in unvia_records):
            changed = True
            while changed:
                changed = False
                still: list[dict[str, Any]] = []
                for urec in unvia_records:
                    if urec["fp_idx"] == fp_i and any(
                        urec["pg"].intersects(gg) or urec["pg"].distance(gg) <= 1e-4
                        for gg in fp_grounded_geoms[fp_i]
                    ):
                        fp_grounded_geoms[fp_i].append(urec["pg"])
                        changed = True
                    else:
                        still.append(urec)
                unvia_records[:] = still
            unvia_pins[:] = [f"{r['ref']}-{r['pnum']}" for r in unvia_records]

    via_r = via_pad_d / 2.0
    min_via_spacing = max(0.65, via_pad_d + 0.17)
    guard_area_reclaimed = 0.0

    def add_via_guard(vx,vy,radius,layers):
        nonlocal guard_area_reclaimed
        if octagonal_keepouts:
            from cloud_pcb.general_solver.routing_guards import conservative_via_guard
            guard=conservative_via_guard(vx,vy,radius,layers)
            guard_area_reclaimed += max(0.0,4*radius*radius-ShpPolygon(guard['polygon_mm']).area)
        else:
            guard=dict(kind='fixed_ground_via',x_min=round(vx-radius,3),y_min=round(vy-radius,3),x_max=round(vx+radius,3),y_max=round(vy+radius,3),layers=layers)
        keepouts.append(guard)

    for rec_idx in range(len(gnd_smd_pads)):
        rec = gnd_smd_pads[rec_idx]
        fp_idx = rec["fp_idx"]
        ref = rec["ref"]
        pnum = rec["pnum"]
        px, py = rec["px"], rec["py"]
        fcx, fcy = rec["fcx"], rec["fcy"]
        pg = rec["pg"]
        ic_interior = rec["ic_interior"]

        # 0. Already connected via overlapping GND through-hole vias or overlapping GND SMD pad on same footprint
        if any(pg.intersects(gg) for gg in fp_grounded_geoms[fp_idx]):
            if register_intersecting_grounded:
                _mark_grounded(fp_idx, pg)
            continue

        # 1. Center thermal EPAD on multi-pin IC: place thermal via directly inside EPAD
        if rec["is_interior_epad"]:
            ep_pad_d = 0.50
            ep_drill_d = 0.25
            ep_r = ep_pad_d / 2.0
            chosen_ep: tuple[float, float] | None = None
            for ox_off, oy_off in ((0.0, 0.0), (0.35, 0.0), (-0.35, 0.0), (0.0, 0.35), (0.0, -0.35)):
                vx, vy = round(px + ox_off, 3), round(py + oy_off, 3)
                vp_pt = ShpPoint(vx, vy)
                if not safe_zone.contains(vp_pt):
                    continue
                vp_geom = vp_pt.buffer(ep_r)
                if non_gnd_union is not None and vp_geom.distance(non_gnd_union) < 0.18:
                    continue
                if hole_union is not None and vp_geom.distance(hole_union) < 0.20:
                    continue
                if any(math.hypot(vx - oxv, vy - oyv) < 0.65 for oxv, oyv in placed_via_pts):
                    continue
                chosen_ep = (vx, vy)
                break
            if chosen_ep is not None:
                vx, vy = chosen_ep
                placed_via_pts.append((vx, vy))
                _mark_grounded(fp_idx, pg)
                board.traceItems.append(
                    Via(
                        position=Position(X=vx, Y=vy),
                        size=ep_pad_d,
                        drill=ep_drill_d,
                        layers=["F.Cu", "B.Cu"],
                        net=gnd_net_num,
                        tstamp=str(uuid.uuid4()),
                    )
                )
                kr = ep_r + 0.145
                add_via_guard(vx,vy,kr,["B.Cu", "In1.Cu", "In2.Cu"])
                continue

        # 2. Check if an already-grounded pad/EPAD on the SAME footprint (e.g. QFN center EPAD) is within short bridge reach
        bridged_xy: tuple[float, float] | None = None
        best_bridge_key: tuple[float, float] | None = None
        for gg in fp_grounded_geoms[fp_idx]:
            d_gg = pg.distance(gg)
            if d_gg <= 0.85:
                # Find nearest point on gg to (px, py)
                from shapely.ops import nearest_points
                _, np_gg = nearest_points(ShpPoint(px, py), gg)
                bx, by = round(float(np_gg.x), 3), round(float(np_gg.y), 3)
                stub_len = math.hypot(px - bx, py - by)
                if stub_len <= 1.25:
                    stub = ShpLineString([(px, py), (bx, by)]).buffer(0.095)
                    ng_clr = float("inf") if non_gnd_union is None else float(stub.distance(non_gnd_union))
                    if ng_clr >= 0.150:
                        if not best_bridge_target:
                            bridged_xy = (bx, by)
                            break
                        bkey = (round(stub_len, 4), -round(ng_clr, 4))
                        if best_bridge_key is None or bkey < best_bridge_key:
                            best_bridge_key = bkey
                            bridged_xy = (bx, by)
        if bridged_xy is not None:
            _mark_grounded(fp_idx, pg)
            board.traceItems.append(
                Segment(
                    start=Position(X=px, Y=py),
                    end=Position(X=bridged_xy[0], Y=bridged_xy[1]),
                    width=0.18,
                    layer=rec["layer"],
                    net=gnd_net_num,
                    tstamp=str(uuid.uuid4()),
                )
            )
            continue

        # 3. Check if an already-placed GND fanout via is right next to this pad (e.g. adjacent GND pins)
        shared_via = None
        for oxv, oyv in placed_via_pts:
            if math.hypot(px - oxv, py - oyv) <= 0.95:
                stub = ShpLineString([(px, py), (oxv, oyv)]).buffer(0.12)
                if non_gnd_union is None or stub.distance(non_gnd_union) >= 0.155:
                    shared_via = (oxv, oyv)
                    break
        if shared_via is not None:
            _mark_grounded(fp_idx, pg)
            board.traceItems.append(
                Segment(
                    start=Position(X=px, Y=py),
                    end=Position(X=shared_via[0], Y=shared_via[1]),
                    width=0.22,
                    layer=rec["layer"],
                    net=gnd_net_num,
                    tstamp=str(uuid.uuid4()),
                )
            )
            continue

        # 3. Search outward fanout via position scaled by pad extent & fine-pitch clearance
        out_ang = math.atan2(py - fcy, px - fcx) if math.hypot(px - fcx, py - fcy) > 0.05 else 0.0
        dirs = [out_ang + k * (math.pi / 4.0) for k in ((0, 1, -1) if ic_interior is not None else (0, 1, -1, 2, -2))]

        pad_r = rec["pad_r"]
        if rec["is_fine_pitch"]:
            dists = [round(max(1.28, pad_r + 0.85) + off, 3) for off in (0.0, 0.22, 0.45, 0.70, 1.10)]
            req_ng_via = 0.28
        else:
            d0 = max(0.85, pad_r + 0.48)
            dists = [round(d0 + off, 3) for off in (0.0, 0.18, 0.40, 0.65)]
            req_ng_via = 0.165

        chosen_xy: tuple[float, float] | None = None
        best_channel_cost=float('inf')
        for dist in dists:
            for ang in dirs:
                vx = round(px + dist * math.cos(ang), 3)
                vy = round(py + dist * math.sin(ang), 3)
                vp_pt = ShpPoint(vx, vy)
                if not safe_zone.covers(vp_pt.buffer(via_r)):
                    continue
                if ic_interior is not None and ic_interior.contains(vp_pt):
                    continue
                vp_geom = vp_pt.buffer(via_r)
                # Ensure via pad NEVER overlaps any SMD solder pad (zero via-in-pad)
                if all_smd_union is not None and vp_geom.distance(all_smd_union) < smd_via_clearance:
                    continue
                stub_geom = ShpLineString([(px, py), (vx, vy)]).buffer(0.125)
                if non_gnd_union is not None:
                    if vp_geom.distance(non_gnd_union) < req_ng_via:
                        continue
                    if stub_geom.distance(non_gnd_union) < 0.16:
                        continue
                full_geom = unary_union([vp_geom, stub_geom])
                if hole_union is not None and full_geom.distance(hole_union) < 0.22:
                    continue
                if any(math.hypot(vx - oxv, vy - oyv) < min_via_spacing for oxv, oyv in placed_via_pts):
                    continue
                channel_cost=dist+(corridor_penalty*full_geom.intersection(channel_corridors).area if channel_corridors is not None else 0)
                if ic_escape_rings and ic_escape_penalty > 0.0:
                    for ring_fp_idx, ring_geom in ic_escape_rings.items():
                        if ring_fp_idx != fp_idx:
                            channel_cost += ic_escape_penalty * full_geom.intersection(ring_geom).area
                if channel_cost<best_channel_cost:
                    best_channel_cost=channel_cost
                    chosen_xy = (vx, vy)

        if chosen_xy is not None:
            vx, vy = chosen_xy
            placed_via_pts.append((vx, vy))
            _mark_grounded(fp_idx, pg)
            board.traceItems.append(
                Segment(
                    start=Position(X=px, Y=py),
                    end=Position(X=vx, Y=vy),
                    width=0.22,
                    layer=rec["layer"],
                    net=gnd_net_num,
                    tstamp=str(uuid.uuid4()),
                )
            )
            board.traceItems.append(
                Via(
                    position=Position(X=vx, Y=vy),
                    size=via_pad_d,
                    drill=via_drill_d,
                    layers=["F.Cu", "B.Cu"],
                    net=gnd_net_num,
                    tstamp=str(uuid.uuid4()),
                )
            )
            kr = via_r + 0.145
            add_via_guard(vx,vy,kr,["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"])
        else:
            unvia_pins.append(f"{ref}-{pnum}")
            unvia_records.append(rec)
            if dense_escape_repair and rec["is_interior_epad"]:
                fp_positions = [i for i in range(rec_idx + 1, len(gnd_smd_pads)) if gnd_smd_pads[i]["fp_idx"] == fp_idx]
                fp_items = [gnd_smd_pads[i] for i in fp_positions]
                fp_items.sort(key=lambda d: 0 if (d["pg"].intersects(pg) or d["pg"].distance(pg) <= 1e-4) else 1)
                for pos, item in zip(fp_positions, fp_items):
                    gnd_smd_pads[pos] = item

    if dense_escape_repair and unvia_records:
        # Propagate physical ground connectivity to any pad touching an already-grounded
        # same-footprint pad (e.g. an interior thermal pad processed before its touching perimeter tabs).
        changed = True
        while changed:
            changed = False
            still_unvia: list[dict[str, Any]] = []
            for rec in unvia_records:
                pg = rec["pg"]
                fp_idx = rec["fp_idx"]
                if any(pg.intersects(gg) or pg.distance(gg) <= 1e-4 for gg in fp_grounded_geoms[fp_idx]):
                    fp_grounded_geoms[fp_idx].append(pg)
                    changed = True
                else:
                    still_unvia.append(rec)
            unvia_records = still_unvia
        unvia_pins = [f"{r['ref']}-{r['pnum']}" for r in unvia_records]

    skip_nets: set[str] = set()
    override_pins: dict[str, list[str]] = {}
    if not unvia_pins:
        skip_nets.add(gnd_net_name)
    else:
        grounded_pins=[f"{p['ref']}-{p['pnum']}" for p in gnd_smd_pads if f"{p['ref']}-{p['pnum']}" not in unvia_pins]
        anchor = gnd_th_pins[0] if gnd_th_pins else (grounded_pins[0] if grounded_pins else None)
        if anchor:
            override_pins[gnd_net_name] = unvia_pins + [anchor]
        elif len(unvia_pins) >= 2:
            override_pins[gnd_net_name] = unvia_pins
        else:
            skip_nets.add(gnd_net_name)

    # The router must see the pre-routed STUBS as well as their via pads.
    # Wire/via-only keepouts protect their physical copper without falsely
    # treating same-net footprint pads as foreign copper obstacles.
    ground_pads=unary_union([_pad_world_polygon_kicad(fp,p) for fp in board.footprints for p in fp.pads if p.net and p.net.number==gnd_net_num and _is_copper_pad(p)])
    for item in board.traceItems:
        if not isinstance(item,Segment) or item.net!=gnd_net_num: continue
        copper=ShpLineString([(item.start.X,item.start.Y),(item.end.X,item.end.Y)]).buffer(item.width/2+.001)
        for kind,geom in (('wire_keepout',copper.difference(ground_pads)),('via_keepout',copper)):
            pieces=list(geom.geoms) if hasattr(geom,'geoms') else [geom]
            for piece in pieces:
                if piece.is_empty or piece.geom_type!='Polygon':continue
                for polygon in _slit_polygon_no_holes(piece):
                    x0,y0,x1,y1=polygon.bounds
                    keepouts.append(dict(kind='fixed_ground_stub',dsn_kind=kind,x_min=x0,y_min=y0,x_max=x1,y_max=y1,layers=[item.layer],polygon_mm=list(polygon.exterior.coords)))
    return skip_nets, override_pins, {
        "fanout_vias_added": len(placed_via_pts),
        "gnd_smd_pads_total": len(gnd_smd_pads),
        "unvia_gnd_pins": unvia_pins,
        "selected_ground_net": gnd_net_name,
        "via_guard_geometry": 'circumscribed_octagon' if octagonal_keepouts else 'legacy_square',
        "via_guard_area_reclaimed_sum_mm2": round(guard_area_reclaimed,6),
        "via_guard_area_statistic": 'sum over vias, not union area; original protection radii unchanged',
    }


def _build_physical_ground_plane_dsn_spec(
    board: Board,
    board_poly: ShpPolygon,
    keepouts: list[dict[str, Any]] | None = None,
    *,
    inner_antipad_clearance: float = 0.25,
) -> dict[str, Any] | None:
    """Build a fail-closed physical In1.Cu ground plane + fixed-copper DSN spec.

    Mirrors the exact In1.Cu cutout arithmetic of `_build_4layer_pours_and_stitching`,
    erodes conservatively before integer-micron quantization, and returns `None` if
    any geometric, anchor-containment, or thermal-EPAD-centering invariant fails.
    """
    from cloud_pcb.general_solver.geometry import drill_geometry

    gnd_net_obj = _plane_ground_net(board)
    if gnd_net_obj is None:
        return None
    gnd_net_num = int(gnd_net_obj.number)
    gnd_net_name = str(gnd_net_obj.name)

    base_poly = board_poly.buffer(-0.50)
    if base_poly.is_empty:
        return None
    rf_geoms = [
        shp_box(k["x_min"], k["y_min"], k["x_max"], k["y_max"])
        for k in (keepouts or [])
        if k.get("kind") == "rf"
    ]
    copper_base = base_poly.difference(unary_union(rf_geoms)) if rf_geoms else base_poly
    if copper_base.is_empty:
        return None

    inner_cutouts: list[Any] = []
    smd_pads: list[tuple[str, str, float, float, Any, int, float, float]] = []
    ground_anchors: list[tuple[float, float]] = []
    gnd_copper_pad_count = 0

    for idx, fp in enumerate(board.footprints):
        ref = _footprint_ref(fp, idx)
        fx, fy = float(fp.position.X), float(fp.position.Y)
        fang = float(fp.position.angle or 0.0)
        fx_um = round(fx * 1000)
        fy_um = round(-fy * 1000)
        for pad_idx, pad in enumerate(fp.pads):
            pad_num = str(pad.number or f"P{pad_idx + 1}").strip()
            if pad.type == "np_thru_hole":
                if pad.drill is None:
                    return None
                inner_cutouts.append(drill_geometry(fp, pad).buffer(0.50))
                continue
            if not _is_copper_pad(pad):
                continue
            dx, dy = _rotate_kicad(float(pad.position.X), float(pad.position.Y), fang)
            px, py = fx + dx, fy + dy
            dsn_px_mm = (fx_um + round(dx * 1000)) / 1000.0
            dsn_py_mm = -(fy_um + round(-dy * 1000)) / 1000.0
            pg = _pad_world_polygon_kicad(fp, pad)
            pnet = int(pad.net.number) if pad.net else 0
            if pnet == gnd_net_num:
                gnd_copper_pad_count += 1
            if pad.type == "thru_hole":
                if pnet != gnd_net_num:
                    inner_cutouts.append(pg.buffer(inner_antipad_clearance))
                else:
                    ground_anchors.append((px, py))
                    ground_anchors.append((dsn_px_mm, dsn_py_mm))
            else:
                smd_pads.append((ref, pad_num, px, py, pg, pnet, dsn_px_mm, dsn_py_mm))

    if gnd_copper_pad_count == 0:
        return None

    thermal_epad_vias: dict[tuple[str, str], int] = {}
    fixed_vias: list[dict[str, Any]] = []
    fixed_wires: list[dict[str, Any]] = []

    for item in board.traceItems:
        if isinstance(item, Via):
            vx, vy = float(item.position.X), float(item.position.Y)
            vsize, vdrill = float(item.size), float(item.drill)
            if not (math.isfinite(vx) and math.isfinite(vy) and math.isfinite(vsize) and math.isfinite(vdrill)):
                return None
            if vsize <= 0 or vdrill <= 0 or vsize <= vdrill:
                return None
            if int(item.net) != gnd_net_num:
                inner_cutouts.append(ShpPoint(vx, vy).buffer(vsize / 2.0 + inner_antipad_clearance, resolution=24))
                continue
            via_disk = ShpPoint(vx, vy).buffer(vsize / 2.0)
            hitting = [rec for rec in smd_pads if rec[4].intersects(via_disk)]
            if hitting:
                if any(rec[5] != gnd_net_num for rec in hitting):
                    return None
                centered = [rec for rec in hitting if math.hypot(vx - rec[2], vy - rec[3]) <= 0.01]
                if len(centered) != 1:
                    return None
                ref, pad_num, _, _, _, _, dsn_px_mm, dsn_py_mm = centered[0]
                key = (ref, pad_num)
                if key in thermal_epad_vias:
                    return None
                thermal_epad_vias[key] = round(vsize * 1000)
                ground_anchors.append((vx, vy))
                ground_anchors.append((dsn_px_mm, dsn_py_mm))
            else:
                vx_um = round(vx * 1000)
                vy_um = round(-vy * 1000)
                fixed_vias.append({
                    "x_um": vx_um,
                    "y_um": vy_um,
                    "pad_um": round(vsize * 1000),
                    "drill_um": round(vdrill * 1000),
                    "net": gnd_net_name,
                })
                ground_anchors.append((vx, vy))
                ground_anchors.append((vx_um / 1000.0, -vy_um / 1000.0))
        elif isinstance(item, Segment):
            if int(item.net) != gnd_net_num:
                if item.layer == "In1.Cu":
                    ls = ShpLineString([
                        (float(item.start.X), float(item.start.Y)),
                        (float(item.end.X), float(item.end.Y)),
                    ])
                    inner_cutouts.append(ls.buffer(float(item.width) / 2.0 + 0.221, resolution=32))
                continue
            x1_um = round(float(item.start.X) * 1000)
            y1_um = round(-float(item.start.Y) * 1000)
            x2_um = round(float(item.end.X) * 1000)
            y2_um = round(-float(item.end.Y) * 1000)
            width_um = round(float(item.width) * 1000)
            if width_um <= 0 or (x1_um == x2_um and y1_um == y2_um):
                continue
            fixed_wires.append({
                "layer": str(item.layer),
                "width_um": width_um,
                "x1_um": x1_um,
                "y1_um": y1_um,
                "x2_um": x2_um,
                "y2_um": y2_um,
                "net": gnd_net_name,
            })

    pre_plane = copper_base.difference(unary_union(inner_cutouts)) if inner_cutouts else copper_base
    if pre_plane.is_empty:
        return None

    def _quantize_ring(coords: Any) -> list[tuple[int, int]]:
        pts: list[tuple[int, int]] = []
        for x, y in coords:
            pt = (round(float(x) * 1000), round(-float(y) * 1000))
            if not pts or pts[-1] != pt:
                pts.append(pt)
        if len(pts) >= 2 and pts[0] == pts[-1]:
            pts.pop()
        return pts

    pre_plane_tol = pre_plane.buffer(1e-9)
    for erosion_mm in (0.002, 0.004):
        eroded = pre_plane.buffer(-erosion_mm)
        if eroded.is_empty:
            continue
        if eroded.geom_type == "MultiPolygon":
            polys = [p for p in eroded.geoms if not p.is_empty and p.area > 1e-4]
        elif eroded.geom_type == "Polygon":
            polys = [eroded] if eroded.area > 1e-4 else []
        else:
            polys = []
        if not polys:
            continue
        S = max(polys, key=lambda p: p.area)

        ext_um = _quantize_ring(S.exterior.coords)
        if len(ext_um) < 3:
            continue
        win_ums: list[list[tuple[int, int]]] = []
        windows_ok = True
        for interior in S.interiors:
            wring = _quantize_ring(interior.coords)
            if len(wring) < 3:
                windows_ok = False
                break
            win_ums.append(wring)
        if not windows_ok:
            continue

        q_dsn = ShpPolygon(ext_um, win_ums)
        if (
            q_dsn.is_empty
            or not q_dsn.is_valid
            or q_dsn.geom_type != "Polygon"
            or len(q_dsn.interiors) != len(S.interiors)
        ):
            continue
        q_dsn = shp_orient(q_dsn, sign=1.0)
        ext_um_closed = [(int(round(x)), int(round(y))) for x, y in q_dsn.exterior.coords]
        win_ums_closed = [
            [(int(round(x)), int(round(y))) for x, y in ring.coords]
            for ring in q_dsn.interiors
        ]

        q_mm = ShpPolygon(
            [(x / 1000.0, -y / 1000.0) for x, y in ext_um_closed],
            [[(x / 1000.0, -y / 1000.0) for x, y in ring] for ring in win_ums_closed],
        )
        if (
            q_mm.is_empty
            or not q_mm.is_valid
            or q_mm.area <= 0
            or len(q_mm.interiors) != len(S.interiors)
        ):
            continue
        if not (pre_plane.covers(q_mm) or pre_plane_tol.covers(q_mm)):
            continue
        if not all(q_mm.contains(ShpPoint(ax, ay)) for ax, ay in ground_anchors):
            continue

        return {
            "net_name": gnd_net_name,
            "plane_exterior_um": ext_um_closed,
            "plane_windows_um": win_ums_closed,
            "thermal_epad_vias": thermal_epad_vias,
            "fixed_vias": fixed_vias,
            "fixed_wires": fixed_wires,
        }

    return None


def _slit_polygon_no_holes(poly: ShpPolygon, depth: int = 0) -> list[ShpPolygon]:
    """Partition holes with ZERO-width cuts; never etch artificial plane slots.

    The previous buffered cuts created 1 um gaps across entire planes, which
    projected LVS concealed. Adjacent pieces now share their exact boundary.
    """
    pending=[poly]; out=[]
    while pending:
        current=pending.pop()
        if current.is_empty: continue
        if not current.interiors:
            out.append(current); continue
        ring=ShpPolygon(current.interiors[0]); cx=ring.representative_point().x
        minx,miny,maxx,maxy=current.bounds
        pieces=list(shp_split(current,ShpLineString([(cx,miny-1),(cx,maxy+1)])).geoms)
        if len(pieces)<2: raise RuntimeError('unable to partition plane hole without loss of copper')
        pending.extend(p for p in pieces if p.geom_type=='Polygon' and p.area>1e-10)
    return out


def _saved_ground_fill_rings(geometry):
    """Keep the same coordinate precision across all shared cuts in a zone."""
    if not geometry.is_valid:
        raise ValueError('Cannot serialize invalid ground zone geometry')
    pieces = list(geometry.geoms) if geometry.geom_type == "MultiPolygon" else [geometry]
    rings = [[list(part.exterior.coords) for part in _slit_polygon_no_holes(piece)] for piece in pieces]
    for digits, horizontal in ((4, False), (6, False), (6, True)):
        if horizontal:
            # A vertical zero-width slit can graze another hole after rounding.
            # Repartition the original shape without moving or filling that hole.
            if not any(piece.interiors for piece in pieces):
                break
            from shapely.affinity import affine_transform
            rings = [
                [[(y, x) for x, y in part.exterior.coords]
                 for part in _slit_polygon_no_holes(affine_transform(piece, [0, 1, 1, 0, 0, 0]))]
                for piece in pieces
            ]
        coordinates = [[[(round(x, digits), round(y, digits)) for x, y in ring] for ring in group]
                       for group in rings]
        rounded = [[ShpPolygon(ring) for ring in group] for group in coordinates]
        if not all(polygon.is_valid for group in rounded for polygon in group):
            continue
        components = [group[0] if len(group) == 1 else unary_union(group) for group in rounded]
        if any(current.geom_type != 'Polygon' or len(current.interiors) != len(original.interiors)
               for current, original in zip(components, pieces, strict=True)):
            continue
        if horizontal and any(
                not current.is_valid or current.symmetric_difference(original).area > original.length * 1e-6
                for current, original in zip(components, pieces, strict=True)):
            continue
        if len(components) == 1 or ShpMultiPolygon(components).is_valid:
            return [ring for group in coordinates for ring in group]
    raise ValueError('Ground zone topology is invalid at KiCad coordinate precision')


def _build_4layer_pours_and_stitching(
    board: Board,
    board_poly: ShpPolygon,
    edge_margin: float = 0.50,
    keepouts: list[dict[str, Any]] | None = None,
    islands: list[dict[str, Any]] | None = None,
    *,
    inner_antipad_clearance: float = 0.25,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build In1.Cu/In2.Cu solid GND planes + F.Cu/B.Cu GND pours + stitching via fence."""
    gnd_net_obj = _plane_ground_net(board)
    gnd_net_num = int(gnd_net_obj.number) if gnd_net_obj else 1
    gnd_net_name = str(gnd_net_obj.name) if gnd_net_obj else "GND"
    base_poly = board_poly.buffer(-edge_margin)
    rf_geoms=[shp_box(k['x_min'],k['y_min'],k['x_max'],k['y_max']) for k in keepouts or [] if k.get('kind')=='rf']
    copper_base=base_poly.difference(unary_union(rf_geoms)) if rf_geoms else base_poly

    # 1. Inner planes (In1.Cu / In2.Cu): subtract NPTH + non-GND PTH/vias
    inner_cutouts: list[Any] = []
    inner_layer_cutouts: dict[str,list[Any]]={'In1.Cu':[],'In2.Cu':[]}
    outer_cutouts: dict[str, list[Any]] = {"F.Cu": [], "B.Cu": []}
    gnd_bridges: list[Any] = []
    existing_vias: list[tuple[float, float]] = []
    non_gnd_copper_all: list[Any] = []

    for fp in board.footprints:
        fx, fy = float(fp.position.X), float(fp.position.Y)
        fang = float(fp.position.angle or 0.0)
        for pad in fp.pads:
            if pad.type != "np_thru_hole" and not _is_copper_pad(pad):
                continue
            dx, dy = _rotate_kicad(float(pad.position.X), float(pad.position.Y), fang)
            px, py = fx + dx, fy + dy
            if pad.type == "np_thru_hole":
                drill_d = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else 2.2
                from cloud_pcb.general_solver.geometry import drill_geometry
                c = drill_geometry(fp,pad).buffer(.50)
                inner_cutouts.append(c)
                outer_cutouts["F.Cu"].append(c)
                outer_cutouts["B.Cu"].append(c)
                non_gnd_copper_all.append(c)
                continue
            pg = _pad_world_polygon_kicad(fp, pad)
            pnet = int(pad.net.number) if pad.net else 0
            if pad.type == "thru_hole":
                if pnet != gnd_net_num:
                    inner_cutouts.append(pg.buffer(inner_antipad_clearance))
                    c_out = pg.buffer(0.24)
                    outer_cutouts["F.Cu"].append(c_out)
                    outer_cutouts["B.Cu"].append(c_out)
                    non_gnd_copper_all.append(pg)
                else:
                    gnd_bridges.append(pg)
                    non_gnd_copper_all.append(pg)
            else:
                lyr = "B.Cu" if pad.layers and "B.Cu" in pad.layers and "F.Cu" not in pad.layers else "F.Cu"
                non_gnd_copper_all.append(pg)
                if pnet != gnd_net_num:
                    outer_cutouts[lyr].append(pg.buffer(0.24))

    for item in board.traceItems:
        if isinstance(item, Via):
            vx, vy = float(item.position.X), float(item.position.Y)
            existing_vias.append((vx, vy))
            if int(item.net) != gnd_net_num:
                r_in = float(item.size) / 2.0 + inner_antipad_clearance
                c_in = ShpPoint(vx, vy).buffer(r_in, resolution=24)
                c_out = ShpPoint(vx, vy).buffer(float(item.size) / 2.0 + 0.25, resolution=24)
                inner_cutouts.append(c_in)
                outer_cutouts["F.Cu"].append(c_out)
                outer_cutouts["B.Cu"].append(c_out)
                non_gnd_copper_all.append(ShpPoint(vx, vy).buffer(float(item.size) / 2.0))
            else:
                gnd_bridges.append(ShpPoint(vx, vy).buffer(float(item.size) / 2.0))
        elif isinstance(item, Segment) and item.layer in ("F.Cu", "B.Cu"):
            if int(item.net) != gnd_net_num:
                ls = ShpLineString([(float(item.start.X), float(item.start.Y)), (float(item.end.X), float(item.end.Y))])
                w_half = max(float(item.width) / 2.0, 0.05)
                outer_cutouts[item.layer].append(ls.buffer(w_half + 0.22))
                non_gnd_copper_all.append(ls.buffer(w_half))
        elif isinstance(item,Segment) and item.layer in inner_layer_cutouts and int(item.net)!=gnd_net_num:
            ls=ShpLineString([(float(item.start.X),float(item.start.Y)),(float(item.end.X),float(item.end.Y))])
            # Polygonized circular caps must conservatively contain the intended
            # clearance even after 0.1 um coordinate serialization.
            inner_layer_cutouts[item.layer].append(ls.buffer(float(item.width)/2+0.221,resolution=32))

    inner_pour = copper_base.difference(unary_union(inner_cutouts)) if inner_cutouts else copper_base

    # 2. Outer layer pours (F.Cu / B.Cu) - keep only non-floating islands (>= 2.0 mm2 and touching GND via/TH)
    def _clean_outer_pour(lyr: str) -> Any:
        raw = copper_base.difference(unary_union(outer_cutouts[lyr])) if outer_cutouts[lyr] else copper_base
        if raw.is_empty:
            return ShpPolygon()
        br_u = unary_union(gnd_bridges) if gnd_bridges else None
        pieces = list(raw.geoms) if raw.geom_type == "MultiPolygon" else [raw]
        kept = []
        for p in pieces:
            if p.area < 2.0:
                continue
            if br_u is not None and not p.intersects(br_u):
                continue
            kept.append(p)
        return unary_union(kept) if kept else ShpPolygon()

    f_pour = _clean_outer_pour("F.Cu")
    b_pour = _clean_outer_pour("B.Cu")

    # 3. GND Stitching Via Fence / Grid in open poured zones
    stitch_added = 0
    non_gnd_u = unary_union(non_gnd_copper_all) if non_gnd_copper_all else None
    safe_inner_stitch = board_poly.buffer(-1.25)
    if islands:
        safe_inner_stitch=safe_inner_stitch.difference(unary_union([i['geometry'].buffer(.65) for i in islands]))
    if inner_layer_cutouts['In2.Cu']:
        safe_inner_stitch=safe_inner_stitch.difference(unary_union(inner_layer_cutouts['In2.Cu']).buffer(.4))
    minx, miny, maxx, maxy = safe_inner_stitch.bounds
    step = 6.5
    x = minx + 1.0
    while x <= maxx - 1.0:
        y = miny + 1.0
        while y <= maxy - 1.0:
            pt = ShpPoint(round(x, 2), round(y, 2))
            if safe_inner_stitch.contains(pt) and not f_pour.is_empty and not b_pour.is_empty:
                if f_pour.contains(pt) and b_pour.contains(pt):
                    ok_clear = (non_gnd_u is None) or (pt.distance(non_gnd_u) >= 0.65)
                    ok_via = not any(math.hypot(pt.x - oxv, pt.y - oyv) < 2.5 for oxv, oyv in existing_vias)
                    if ok_clear and ok_via:
                        board.traceItems.append(
                            Via(
                                position=Position(X=pt.x, Y=pt.y),
                                size=0.60,
                                drill=0.30,
                                layers=["F.Cu", "B.Cu"],
                                net=gnd_net_num,
                                tstamp=str(uuid.uuid4()),
                            )
                        )
                        existing_vias.append((pt.x, pt.y))
                        stitch_added += 1
            y += step
        x += step

    # Rebuild F.Cu/B.Cu clean pours now including newly added stitching vias so islands connect
    if stitch_added > 0:
        for vx, vy in existing_vias[-stitch_added:]:
            gnd_bridges.append(ShpPoint(vx, vy).buffer(0.30))
        f_pour = _clean_outer_pour("F.Cu")
        b_pour = _clean_outer_pour("B.Cu")

    pours = {
        "F.Cu": f_pour,
        "In1.Cu": inner_pour.difference(unary_union(inner_layer_cutouts['In1.Cu'])),
        "In2.Cu": inner_pour.difference(unary_union(inner_layer_cutouts['In2.Cu'])),
        "B.Cu": b_pour,
    }
    if islands:
        pours['In2.Cu']=pours['In2.Cu'].difference(unary_union([i['geometry'].buffer(0.25) for i in islands]))

    # Inject real KiCad Zone items with slit hole-free filledPolygons
    ext_pts = [Coordinate(X=round(px, 4), Y=round(py, 4)) for px, py in base_poly.exterior.coords]
    for lyr, geom in pours.items():
        if geom.is_empty:
            continue
        z = Zone()
        z.net = gnd_net_num
        z.netName = gnd_net_name
        z.layers = [lyr]
        z.name = f"GND_{lyr.replace('.', '_')}"
        z.clearance = round(min(0.22, inner_antipad_clearance), 3) if lyr in ("In1.Cu", "In2.Cu") else 0.22
        z.minThickness = 0.20
        z.connectPads = "yes"
        z.filledAreasThickness = "no"
        z.fillSettings = FillSettings(yes=True, thermalGap=0.30, thermalBridgeWidth=0.35)
        z.polygons = [ZonePolygon(coordinates=ext_pts)]
        for ring in _saved_ground_fill_rings(geom):
            coords = [Position(X=x, Y=y) for x, y in ring]
            z.filledPolygons.append(FilledPolygon(layer=lyr, coordinates=coords))
        board.zones.append(z)

    for island in islands or []:
        z=Zone(); z.net=next(n.number for n in board.nets if n.name==island['net']); z.netName=island['net']; z.layers=['In2.Cu']; z.name='POWER_island'; z.connectPads='yes'; z.minThickness=0.20; z.clearance=0.25
        z.filledAreasThickness = "no"
        z.fillSettings=FillSettings(yes=True,thermalGap=0.30,thermalBridgeWidth=0.35)
        geom=island['geometry']; pieces=list(geom.geoms) if geom.geom_type=='MultiPolygon' else [geom]
        for piece in pieces:
            z.polygons.append(ZonePolygon(coordinates=[Coordinate(X=x,Y=y) for x,y in piece.exterior.coords]))
            for part in _slit_polygon_no_holes(piece): z.filledPolygons.append(FilledPolygon(layer='In2.Cu',coordinates=[Position(X=x,Y=y) for x,y in part.exterior.coords]))
        board.zones.append(z)

    board_area = float(board_poly.area)
    in1_area = float(pours["In1.Cu"].area)
    stats = {
        "board_area_mm2": round(board_area, 3),
        "pour_area_mm2": round(in1_area, 3),
        "fill_ratio": round(in1_area / max(board_area, 1.0), 4),
        "f_cu_pour_mm2": round(float(f_pour.area), 3),
        "b_cu_pour_mm2": round(float(b_pour.area), 3),
        "stitching_vias_added": stitch_added,
        "antipad_cutouts": len(inner_cutouts),
        "is_empty": pours["In1.Cu"].is_empty,
        "power_islands": [{k:v for k,v in i.items() if k!='geometry'}|{'area_mm2':i['geometry'].area} for i in islands or []],
    }
    # Export aggregate copper while KiCad zones retain individual net identity.
    if islands: pours['In2.Cu']=unary_union([pours['In2.Cu']]+[i['geometry'] for i in islands])
    return pours, stats


def _export_blind_gerbers(
    board: Board,
    board_poly: ShpPolygon,
    pours: dict[str, Any],
    H: float,
    gerber_dir: Path,
    *, native_pth: bool = False,
) -> list[str]:
    """Export RS-274X Gerbers + PTH/NPTH Excellon drills with rotated oval/roundrect pads."""
    if type(native_pth) is not bool:
        raise ValueError("native_pth must be boolean")
    require_centered_drill_pads(board)
    outer_copper = {"F.Cu", "B.Cu"}
    copper_stack = {layer.name for layer in board.layers if layer.name.endswith(".Cu")}
    if copper_stack != outer_copper and copper_stack != set(COPPER_LAYERS):
        raise ValueError(f"Unsupported Gerber copper stack: {sorted(copper_stack)}")
    copper_layers = tuple(layer for layer in COPPER_LAYERS if layer in copper_stack)

    def _gy(yk: float) -> float:
        return H - yk

    layer_objs: dict[str, list[Any]] = {
        k: []
        for k in ("F_Cu", "In1_Cu", "In2_Cu", "B_Cu", "F_Mask", "B_Mask", "F_Paste", "B_Paste", "F_SilkS", "B_SilkS", "Edge_Cuts")
    }
    pth_objs: list[Flash] = []
    npth_objs: list[Flash] = []

    edge_ap = CircleAperture(0.10, unit=MM)
    epts = list(board_poly.exterior.coords)[:-1]
    for p1, p2 in zip(epts, epts[1:] + epts[:1]):
        layer_objs["Edge_Cuts"].append(Line(float(p1[0]), _gy(float(p1[1])), float(p2[0]), _gy(float(p2[1])), aperture=edge_ap, unit=MM))

    # 4-layer copper pours (F.Cu, In1.Cu, In2.Cu, B.Cu)
    for k_lyr, g_lyr in (("F.Cu", "F_Cu"), ("In1.Cu", "In1_Cu"), ("In2.Cu", "In2_Cu"), ("B.Cu", "B_Cu")):
        geom = pours.get(k_lyr)
        if geom is None or geom.is_empty:
            continue
        polys = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
        for poly in polys:
            if poly.area < 0.05:
                continue
            ext = [(float(x), _gy(float(y))) for x, y in poly.exterior.coords]
            layer_objs[g_lyr].append(Region(ext, unit=MM, polarity_dark=True))
            for ring in poly.interiors:
                layer_objs[g_lyr].append(Region([(float(x), _gy(float(y))) for x, y in ring.coords], unit=MM, polarity_dark=False))

    silk_ap = CircleAperture(0.15, unit=MM)
    mask_openings_by_side: dict[str, list[Any]] = {"F": [], "B": []}
    candidate_silk_by_side: dict[str, list[tuple[tuple[float, float], tuple[float, float]]]] = {"F": [], "B": []}

    for fp_idx, fp in enumerate(board.footprints):
        fx, fy = float(fp.position.X), float(fp.position.Y)
        fang = float(fp.position.angle or 0.0)
        for gi in fp.graphicItems:
            if isinstance(gi, FpRect) and gi.layer in ("F.SilkS", "F.CrtYd", "B.SilkS", "B.CrtYd"):
                silk_side = "B" if gi.layer.startswith("B.") else "F"
                corners_l = [
                    (float(gi.start.X), float(gi.start.Y)),
                    (float(gi.end.X), float(gi.start.Y)),
                    (float(gi.end.X), float(gi.end.Y)),
                    (float(gi.start.X), float(gi.end.Y)),
                ]
                wpts = []
                for lx, ly in corners_l:
                    rx, ry = _rotate_kicad(lx, ly, fang)
                    wpts.append((fx + rx, _gy(fy + ry)))
                for a, b in zip(wpts, wpts[1:] + wpts[:1]):
                    candidate_silk_by_side[silk_side].append((a, b))

        for pad in fp.pads:
            rx, ry = _rotate_kicad(float(pad.position.X), float(pad.position.Y), fang)
            px, py = fx + rx, _gy(fy + ry)
            pw, ph = float(pad.size.X), float(pad.size.Y)
            pang = float(pad.position.angle or 0.0)
            def _drill_object(plated):
                dr=pad.drill;w=float(dr.diameter);h=float(dr.width or w) if dr.oval else w
                offset=dr.offset or Position(X=0,Y=0)
                oxp,oyp=_rotate_kicad(float(offset.X),float(offset.Y),pang)
                cx,cy=px+oxp,py-oyp
                if abs(w-h)<1e-8: return Flash(cx,cy,ExcellonTool(w,plated=plated,unit=MM),unit=MM)
                dx,dy=((abs(w-h)/2,0) if w>h else (0,abs(h-w)/2));dx,dy=_rotate_kicad(dx,dy,pang)
                return Line(cx-dx,cy+dy,cx+dx,cy-dy,aperture=ExcellonTool(min(w,h),plated=plated,unit=MM),unit=MM)
            if round(pang) % 180 == 90:
                pw, ph = ph, pw

            if pad.type == "np_thru_hole":
                drill_d = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else 2.2
                npth_objs.append(_drill_object(False))
                hole_guard = ShpPoint(px, py).buffer(drill_d / 2.0 + 0.25)
                mask_openings_by_side["F"].append(hole_guard)
                mask_openings_by_side["B"].append(hole_guard)
                continue

            if pad.shape == "circle":
                ap_cu = CircleAperture(pw, unit=MM)
                ap_mask = CircleAperture(pw + 0.10, unit=MM)
                mask_guard_geom = ShpPoint(px, py).buffer((pw + 0.10) / 2.0 + 0.20)
            elif pad.shape == "oval":
                ap_cu = ObroundAperture(pw, ph, unit=MM)
                ap_mask = ObroundAperture(pw + 0.10, ph + 0.10, unit=MM)
                mask_guard_geom = shp_box(px - (pw + 0.5) / 2.0, py - (ph + 0.5) / 2.0, px + (pw + 0.5) / 2.0, py + (ph + 0.5) / 2.0)
            else:
                ap_cu = RectangleAperture(pw, ph, unit=MM)
                ap_mask = RectangleAperture(pw + 0.10, ph + 0.10, unit=MM)
                mask_guard_geom = shp_box(px - (pw + 0.5) / 2.0, py - (ph + 0.5) / 2.0, px + (pw + 0.5) / 2.0, py + (ph + 0.5) / 2.0)

            def _pad_artwork(mask=False):
                if pad.shape=='roundrect' or abs(pang/90-round(pang/90))>1e-8:
                    geom=_pad_world_polygon_kicad(fp,pad)
                    if mask: geom=geom.buffer(.05)
                    return Region([(float(x),_gy(float(y))) for x,y in geom.exterior.coords],unit=MM)
                return Flash(px,py,ap_mask if mask else ap_cu,unit=MM)

            if pad.type == "thru_hole":
                pad_label = f"{_footprint_ref(fp, fp_idx)} pad {pad.number}"
                if pad.removeUnusedLayers:
                    raise ValueError(f"Unsupported Gerber remove_unused_layers on {pad_label}")
                if pad.shape not in {"circle", "oval", "rect", "roundrect"} or pad.chamfer:
                    raise ValueError(f"Unsupported Gerber plated land shape on {pad_label}: {pad.shape}")
                pad_copper = {layer for layer in pad.layers if layer.endswith(".Cu")}
                unsupported = pad_copper - copper_stack - {"*.Cu", "F&B.Cu"}
                if unsupported:
                    raise ValueError(f"Unsupported Gerber copper layers on {pad_label}: {sorted(unsupported)}")
                if native_pth and (pad.keepEndLayers or not pad_copper):
                    raise ValueError(f"Unsupported native PTH layer policy on {pad_label}")
                # Native plots for ordinary through pads span all copper, even with
                # a partial mask. Preserve explicit masks for historical packets.
                if native_pth or "*.Cu" in pad_copper:
                    pad_copper.update(copper_stack)
                if "F&B.Cu" in pad_copper:
                    pad_copper.update(outer_copper)
                for layer in copper_layers:
                    if layer in pad_copper:
                        layer_objs[layer.replace(".", "_")].append(_pad_artwork())
                layer_objs["F_Mask"].append(_pad_artwork(True))
                layer_objs["B_Mask"].append(_pad_artwork(True))
                mask_openings_by_side["F"].append(mask_guard_geom)
                mask_openings_by_side["B"].append(mask_guard_geom)
                pth_objs.append(_drill_object(True))
            elif not _is_copper_pad(pad):
                pad_lyrs = set(pad.layers or [])
                if "F.Paste" in pad_lyrs:
                    layer_objs["F_Paste"].append(_pad_artwork())
                if "B.Paste" in pad_lyrs:
                    layer_objs["B_Paste"].append(_pad_artwork())
            else:
                pad_lyrs = set(pad.layers or ["F.Cu"])
                if "B.Cu" in pad_lyrs and "F.Cu" not in pad_lyrs:
                    layer_objs["B_Cu"].append(_pad_artwork())
                    layer_objs["B_Mask"].append(_pad_artwork(True))
                    layer_objs["B_Paste"].append(_pad_artwork())
                    mask_openings_by_side["B"].append(mask_guard_geom)
                else:
                    layer_objs["F_Cu"].append(_pad_artwork())
                    layer_objs["F_Mask"].append(_pad_artwork(True))
                    layer_objs["F_Paste"].append(_pad_artwork())
                    mask_openings_by_side["F"].append(mask_guard_geom)

    for silk_side in ("F", "B"):
        mask_guard = unary_union(mask_openings_by_side[silk_side]) if mask_openings_by_side[silk_side] else None
        target_silk = f"{silk_side}_SilkS"
        for a, b in candidate_silk_by_side[silk_side]:
            seg = ShpLineString([a, b])
            clipped = seg.difference(mask_guard) if mask_guard is not None else seg
            if clipped.is_empty:
                continue
            for g in (list(clipped.geoms) if hasattr(clipped, "geoms") else [clipped]):
                if g.geom_type == "LineString" and g.length >= 0.25:
                    coords = list(g.coords)
                    for p1, p2 in zip(coords, coords[1:]):
                        layer_objs[target_silk].append(Line(float(p1[0]), float(p1[1]), float(p2[0]), float(p2[1]), aperture=silk_ap, unit=MM))

    for item in board.traceItems:
        if isinstance(item, Via):
            if item.removeUnusedLayers:
                raise ValueError(f"Unsupported Gerber remove_unused_layers on via at {item.position.X}, {item.position.Y}")
            if item.type is not None or len(item.layers) != 2 or set(item.layers) != outer_copper:
                # PTH.drl represents full-depth holes. Partial spans need separate drill files and audit coverage.
                raise ValueError(f"Unsupported Gerber via span at {item.position.X}, {item.position.Y}: {item.layers}")
            vx, vy = float(item.position.X), _gy(float(item.position.Y))
            ap_via = CircleAperture(float(item.size), unit=MM)
            for layer in copper_layers:
                layer_objs[layer.replace(".", "_")].append(Flash(vx, vy, ap_via, unit=MM))
            pth_objs.append(Flash(vx, vy, ExcellonTool(float(item.drill), plated=True, unit=MM), unit=MM))
        elif isinstance(item, Segment):
            lname = item.layer.replace(".", "_")
            if lname in layer_objs:
                layer_objs[lname].append(
                    Line(float(item.start.X), _gy(float(item.start.Y)), float(item.end.X), _gy(float(item.end.Y)), aperture=CircleAperture(float(item.width), unit=MM), unit=MM)
                )

    gerber_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for lname, objs in layer_objs.items():
        raw = GerberFile(objects=objs).write_to_bytes().decode("utf-8")
        cleaned = ["G75*" if ln == "G75" else (ln.replace("**", "*") if "**" in ln else ln) for ln in raw.splitlines()]
        (gerber_dir / f"{lname}.gbr").write_text("\n".join(cleaned) + "\n", encoding="utf-8")
        written.append(f"{lname}.gbr")

    ExcellonFile(objects=pth_objs).save(gerber_dir / "PTH.drl")
    ExcellonFile(objects=npth_objs).save(gerber_dir / "NPTH.drl")
    written.extend(["PTH.drl", "NPTH.drl"])
    return sorted(written)


def _pad_world_polygon(fp: Footprint, pad: Pad, H: float) -> Any:
    """Return Shapely polygon of pad in Gerber frame (Y-flipped)."""
    g_kicad = _pad_world_polygon_kicad(fp, pad)
    if g_kicad.geom_type == "Polygon":
        return ShpPolygon([(x, H - y) for x, y in g_kicad.exterior.coords])
    return g_kicad


def _legacy_projected_lvs_opens(board: Board, H: float) -> list[str]:
    """Retain the projected diagnostic using the saved fill of each ground net."""
    from cloud_pcb.verify_gate.reference_pours import _collect_fills

    net_geoms: dict[str, list[Any]] = defaultdict(list)
    net_by_num = {net.number: net.name for net in board.nets}
    for fp in board.footprints:
        for pad in fp.pads:
            if not _is_copper_pad(pad) or not pad.net or not pad.net.name:
                continue
            geometry = _pad_world_polygon(fp, pad, H)
            if geometry is not None:
                net_geoms[pad.net.name].append(geometry)
    for item in board.traceItems:
        if isinstance(item, Segment):
            name = net_by_num.get(int(item.net), "")
            if name:
                line = ShpLineString([(float(item.start.X), H - float(item.start.Y)),
                                      (float(item.end.X), H - float(item.end.Y))])
                net_geoms[name].append(line.buffer(max(float(item.width) / 2.0, 0.02)))
        elif isinstance(item, Via):
            name = net_by_num.get(int(item.net), "")
            if name:
                point = ShpPoint(float(item.position.X), H - float(item.position.Y))
                net_geoms[name].append(point.buffer(float(item.size) / 2.0))

    for name, geometry in net_geoms.items():
        if _is_gnd_net(name):
            fills, layer_issues, issues = _collect_fills(board, name)
            if not issues and not layer_issues.get("In1.Cu"):
                geometry.extend(shp_translate(shp_scale(polygon, xfact=1.0, yfact=-1.0, origin=(0, 0)), yoff=H)
                                for polygon in fills.get("In1.Cu", ()))

    opens = []
    for name, pieces in net_geoms.items():
        merged = unary_union(pieces)
        if merged.geom_type == "MultiPolygon":
            opens.append(f"{name} ({len(merged.geoms)} islands)")
    return opens


def _audit_blind_output(
    board: Board,
    board_poly: ShpPolygon,
    pours: dict[str, Any],
    gerber_dir: Path,
    H: float,
    *,
    copper_parser: StrictCopperParser | None = None,
) -> dict[str, Any]:
    """Run strict independent PyGerber + Gerbonara + Shapely LVS/DRC + GND continuity audit."""
    require_centered_drill_pads(board)
    pygerber_ok: dict[str, bool] = {}
    cu_unions: dict[str, Any] = {}
    flashes: dict[str, list[Any]] = {}
    circle_lands: dict[str, list[Any]] = {"F.Cu": [], "B.Cu": []}
    if copper_parser is None:
        copper_parser = StrictCopperParser()
    for gname in ("F_Cu.gbr", "In1_Cu.gbr", "In2_Cu.gbr", "B_Cu.gbr",
                  "F_Mask.gbr", "B_Mask.gbr", "F_Paste.gbr", "B_Paste.gbr",
                  "F_SilkS.gbr", "B_SilkS.gbr", "Edge_Cuts.gbr"):
        gp = gerber_dir / gname
        layer = gname.removesuffix(".gbr").replace("_", ".")
        try:
            if layer in COPPER_LAYERS:
                # Match the land verifier's UTF-8 input exactly, including line endings.
                copper_parser.parse(gp.read_bytes().decode("utf-8"))
            else:
                PyGerberFile.from_file(gp).parse().get_info()
            pygerber_ok[gname] = True
        except Exception:
            pygerber_ok[gname] = False
        # This path just generated native absolute metric artwork, with no
        # image transform or negative image polarity. Only use strictly
        # parsed sides as candidates for analytic copper witnesses.
        lands = circle_lands.get(layer) if pygerber_ok[gname] else None
        u, fl, _ = _gerber_layer_union(gp, circle_lands=lands)
        cu_unions[gname] = u
        flashes[gname] = fl

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        pth = ExcellonFile.open(gerber_dir / "PTH.drl")
        npth = ExcellonFile.open(gerber_dir / "NPTH.drl")

    from cloud_pcb.verify_gate.gerber_drc import audit_annular_geometry
    annular_witnesses = []
    min_ar, ar_viols = audit_annular_geometry(
        pth, cu_unions["F_Cu.gbr"], cu_unions["B_Cu.gbr"],
        circle_lands=circle_lands, source_drills_are_plated=True,
        witness_records=annular_witnesses,
    )
    silk_mask_overlap_by_side = {
        side: float(cu_unions[f"{side}_SilkS.gbr"].intersection(cu_unions[f"{side}_Mask.gbr"]).area)
        for side in ("F", "B")
    }
    silk_mask_overlap = sum(silk_mask_overlap_by_side.values())

    g_poly = ShpPolygon([(x, H - y) for x, y in board_poly.exterior.coords])
    edge_margins: dict[str, float] = {}
    for lname in ("F_Cu.gbr", "In1_Cu.gbr", "In2_Cu.gbr", "B_Cu.gbr"):
        u = cu_unions[lname]
        if not u.is_empty:
            edge_margins[lname] = round(float(g_poly.exterior.distance(u)), 4)

    lvs_opens = _legacy_projected_lvs_opens(board, H)
    net_by_num = {n.number: n.name for n in board.nets}
    gnd_names = {n.name for n in board.nets if _is_gnd_net(n.name)} or {"GND"}

    layer_net_geoms: dict[str, dict[str, list[Any]]] = {"F.Cu": defaultdict(list), "B.Cu": defaultdict(list)}
    for fp in board.footprints:
        for pad in fp.pads:
            if not _is_copper_pad(pad) or not pad.net or not pad.net.name:
                continue
            pg = _pad_world_polygon(fp, pad, H)
            if pad.type == "thru_hole":
                layer_net_geoms["F.Cu"][pad.net.name].append(pg)
                layer_net_geoms["B.Cu"][pad.net.name].append(pg)
            else:
                pad_lyrs = set(pad.layers or ["F.Cu"])
                if "B.Cu" in pad_lyrs and "F.Cu" not in pad_lyrs:
                    layer_net_geoms["B.Cu"][pad.net.name].append(pg)
                else:
                    layer_net_geoms["F.Cu"][pad.net.name].append(pg)
    for item in board.traceItems:
        if isinstance(item, Segment) and item.layer in layer_net_geoms:
            nname = net_by_num.get(int(item.net), "")
            if nname:
                ls = ShpLineString([(float(item.start.X), H - float(item.start.Y)), (float(item.end.X), H - float(item.end.Y))])
                layer_net_geoms[item.layer][nname].append(ls.buffer(max(float(item.width) / 2.0, 0.02)))
        elif isinstance(item, Via):
            nname = net_by_num.get(int(item.net), "")
            if nname:
                pt = ShpPoint(float(item.position.X), H - float(item.position.Y)).buffer(float(item.size) / 2.0)
                layer_net_geoms["F.Cu"][nname].append(pt)
                layer_net_geoms["B.Cu"][nname].append(pt)
    # Include F.Cu/B.Cu GND pours (NOT full Gerber unions!) in clearance/short check
    for k_lyr in ("F.Cu", "B.Cu"):
        pour_geom = pours.get(k_lyr)
        if pour_geom is not None and not pour_geom.is_empty:
            pour_gerb = shp_translate(shp_scale(pour_geom, xfact=1.0, yfact=-1.0, origin=(0.0, 0.0)), yoff=H)
            for gn in gnd_names:
                if gn in layer_net_geoms[k_lyr]:
                    layer_net_geoms[k_lyr][gn].append(pour_gerb)
                    break

    lvs_shorts: list[dict[str, Any]] = []
    min_clearance = float("inf")
    for lyr, nmap in layer_net_geoms.items():
        items = [(n, unary_union(gs)) for n, gs in nmap.items() if gs]
        for i in range(len(items)):
            n1, g1 = items[i]
            for j in range(i + 1, len(items)):
                n2, g2 = items[j]
                d = float(g1.distance(g2))
                if d < min_clearance:
                    min_clearance = d
                inter = g1.intersection(g2)
                if inter.area > 1e-4:
                    lvs_shorts.append({"layer": lyr, "net_a": n1, "net_b": n2, "overlap_mm2": round(float(inter.area), 5)})

    return {
        "pygerber_all_ok": all(pygerber_ok.values()),
        "pygerber_by_layer": pygerber_ok,
        "pth_hole_count": len(pth.objects),
        "npth_hole_count": len(npth.objects),
        "min_annular_ring_mm": round(min_ar, 4) if min_ar is not None else None,
        "annular_ring_violations": len(ar_viols),
        "annular_circle_witnesses": annular_witnesses,
        "silk_to_mask_overlap_mm2": round(silk_mask_overlap, 4),
        "silk_to_mask_overlap_by_side_mm2": silk_mask_overlap_by_side,
        "copper_edge_margins_mm": edge_margins,
        "lvs_opens": lvs_opens,
        "lvs_shorts": lvs_shorts,
        "min_inter_net_clearance_mm": round(min_clearance, 4) if math.isfinite(min_clearance) else None,
    }


def _open_island_excess(lvs_opens: list[dict[str, Any]]) -> int:
    return sum(max(0, int(item.get("components", 2)) - 1) for item in lvs_opens)


def _direct_repair_lvs_improved(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    allow_partial_islands: bool = False,
) -> bool:
    """Confirm strict LVS connectivity gain without introducing new defects or migrating opens."""
    if any(
        finding not in before[key]
        for key in ("lvs_shorts", "via_in_pad_violations")
        for finding in after[key]
    ):
        return False
    if any(a["passed"] and not b["passed"] for a, b in zip(before["rf_keepout"], after["rf_keepout"])):
        return False
    if not allow_partial_islands:
        return len(after["lvs_opens"]) < len(before["lvs_opens"]) and all(
            finding in before["lvs_opens"] for finding in after["lvs_opens"]
        )
    before_by_net = {item["net"]: int(item.get("components", 2)) for item in before["lvs_opens"]}
    for item in after["lvs_opens"]:
        net = item["net"]
        if net not in before_by_net:
            return False
        if int(item.get("components", 2)) > before_by_net[net]:
            return False
    return (
        len(after["lvs_opens"]) <= len(before["lvs_opens"])
        and _open_island_excess(after["lvs_opens"]) < _open_island_excess(before["lvs_opens"])
    )


def _build_fine_ic_escape_rings(board: Board, ring_width_mm: float = 2.0) -> dict[int, Any]:
    """Build outward pin-escape ring geometries around multi-pin fine-pitch ICs."""
    gnd_net_obj = _plane_ground_net(board)
    gnd_net_num = int(gnd_net_obj.number) if gnd_net_obj else -1
    rings: dict[int, Any] = {}
    for idx, fp in enumerate(board.footprints):
        smd_pads = [p for p in fp.pads if p.type == "smd" and _is_copper_pad(p)]
        if len(smd_pads) < 12:
            continue
        pts = [(float(p.position.X), float(p.position.Y)) for p in smd_pads]
        min_pitch = min(
            (math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
             for i in range(len(pts)) for j in range(i + 1, len(pts))),
            default=99.0,
        )
        if min_pitch > 0.55:
            continue
        non_gnd_geoms = [
            _pad_world_polygon_kicad(fp, p)
            for p in smd_pads
            if p.net is None or int(p.net.number) != gnd_net_num
        ]
        if not non_gnd_geoms:
            continue
        all_geoms = [_pad_world_polygon_kicad(fp, p) for p in smd_pads]
        fp_u = unary_union(all_geoms)
        fx0, fy0, fx1, fy1 = fp_u.bounds
        interior = shp_box(fx0, fy0, fx1, fy1)
        ring = unary_union(non_gnd_geoms).buffer(ring_width_mm).difference(interior)
        if not ring.is_empty:
            rings[idx] = ring
    return rings



_FASTROUTE_BIN_SHA_CACHE: dict[tuple[str, int, int], str] = {}


def _fastroute_binary_sha256(executable: str) -> str | None:
    resolved = shutil.which(executable)
    candidate = Path(resolved) if resolved else Path(executable)
    try:
        resolved_path = candidate.resolve()
        st = resolved_path.stat()
    except OSError:
        return None
    if not resolved_path.is_file():
        return None
    memo_key = (str(resolved_path), st.st_mtime_ns, st.st_size)
    cached = _FASTROUTE_BIN_SHA_CACHE.get(memo_key)
    if cached is not None:
        return cached
    h = hashlib.sha256()
    with resolved_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    digest = h.hexdigest()
    _FASTROUTE_BIN_SHA_CACHE[memo_key] = digest
    return digest


def _normalize_fastroute_flags(cmd: list[str]) -> list[str]:
    normalized: list[str] = []
    args = [str(part) for part in cmd[1:]]
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in ("-de", "-do"):
            i += 2
            continue
        if tok.startswith("--report=") or tok.startswith("--de=") or tok.startswith("--do="):
            i += 1
            continue
        if tok.startswith("--pairs=") or tok.startswith("--tune="):
            flag_name, raw_path = tok.split("=", 1)
            fpath = Path(raw_path)
            if fpath.is_file():
                fsha = hashlib.sha256(fpath.read_bytes()).hexdigest()
                normalized.append(f"{flag_name}-sha256={fsha}")
            else:
                normalized.append(tok)
            i += 1
            continue
        normalized.append(tok)
        i += 1
    normalized.sort()
    return normalized


def _fastroute_cache_key(cmd: list[str], dsn_path: Path) -> str | None:
    if not cmd:
        return None
    bin_sha = _fastroute_binary_sha256(str(cmd[0]))
    if bin_sha is None:
        return None
    try:
        dsn_sha = hashlib.sha256(Path(dsn_path).read_bytes()).hexdigest()
    except OSError:
        return None
    payload = json.dumps(
        {
            "fastroute_binary_sha256": bin_sha,
            "dsn_bytes_sha256": dsn_sha,
            "normalized_cli_flags": _normalize_fastroute_flags(cmd),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _scale_fastroute_retry_cmd(cmd: list[str], timeout_s: float, scale: float) -> tuple[list[str], float]:
    if scale >= 1.0:
        return list(cmd), timeout_s
    scaled_cmd: list[str] = []
    for tok in cmd:
        if isinstance(tok, str) and tok.startswith("--max-time="):
            raw_val = tok.split("=", 1)[1]
            try:
                scaled_val = max(1, round(float(raw_val) * scale))
                scaled_cmd.append(f"--max-time={scaled_val}")
                continue
            except ValueError:
                pass
        scaled_cmd.append(tok)
    return scaled_cmd, max(1.0, float(timeout_s) * scale)


class _FastRouteBudgetTracker:
    """Opt-in tracker for FastRoute timeout/stagnation early stopping."""

    def __init__(self, stagnation_limit: int | None = None) -> None:
        if stagnation_limit is not None:
            if isinstance(stagnation_limit, bool) or not isinstance(stagnation_limit, int) or stagnation_limit < 1:
                raise ValueError("fastroute_stagnation_limit must be a positive integer")
        self.stagnation_limit = stagnation_limit
        self.best_pair: tuple[int, int] | None = None
        self.consecutive_no_improve = 0
        self.primary_timed_out = False
        self.attempt_count = 0
        self.timeout_count = 0
        self.consecutive_timeouts = 0
        self.early_stop_reason: str | None = None
        self.history: list[dict[str, Any]] = []

    def record(
        self,
        mode: str,
        *,
        real_violations: int | None,
        unrouted: int | None,
        trace_length_mm: float | None,
        timed_out: bool,
    ) -> str | None:
        self.attempt_count += 1
        if timed_out:
            self.timeout_count += 1
            self.consecutive_timeouts += 1
        else:
            self.consecutive_timeouts = 0
        if self.attempt_count == 1 and timed_out:
            self.primary_timed_out = True
        improved = False
        if real_violations is not None and unrouted is not None:
            pair = (int(real_violations), int(unrouted))
            if self.best_pair is None or pair < self.best_pair:
                self.best_pair = pair
                self.consecutive_no_improve = 0
                improved = True
            else:
                self.consecutive_no_improve += 1
        elif self.attempt_count > 1 or timed_out:
            self.consecutive_no_improve += 1
        self.history.append(
            {
                "mode": mode,
                "real_violations": real_violations,
                "unrouted": unrouted,
                "trace_length_mm": trace_length_mm,
                "timed_out": timed_out,
                "improved": improved,
            }
        )
        if self.stagnation_limit is not None and self.early_stop_reason is None:
            if self.attempt_count >= 2 and self.primary_timed_out and self.consecutive_timeouts >= 2:
                self.early_stop_reason = "primary_and_first_alternate_timeout"
            elif self.consecutive_no_improve >= self.stagnation_limit:
                self.early_stop_reason = f"stagnation_limit_reached:{self.stagnation_limit}"
        return self.early_stop_reason

    def should_stop(self) -> bool:
        return self.stagnation_limit is not None and self.early_stop_reason is not None


def _run_fastroute_command(
    cmd: list[str],
    dsn_path: Path,
    ses_path: Path,
    rep_path: Path,
    *,
    timeout_s: float,
    cwd: Path = PROJECT_ROOT,
    router_cache_dir: Path | None = None,
    cache_events: list[dict[str, Any]] | None = None,
) -> tuple[int, str | None, str | None, bool, dict[str, Any] | None]:
    cache_key: str | None = None
    entry_dir: Path | None = None
    if router_cache_dir is not None:
        cache_root = Path(router_cache_dir)
        cache_key = _fastroute_cache_key(cmd, dsn_path)
        if cache_key is not None:
            entry_dir = cache_root / cache_key[:2] / cache_key
            meta_file = entry_dir / "meta.json"
            cached_ses = entry_dir / "board.ses"
            cached_rep = entry_dir / "fastroute_report.json"
            if meta_file.is_file() and cached_ses.is_file() and cached_rep.is_file():
                try:
                    meta = json.loads(meta_file.read_text(encoding="utf-8"))
                    json.loads(cached_rep.read_text(encoding="utf-8"))
                    if meta.get("cache_key") == cache_key and meta.get("returncode") == 0:
                        ses_path.parent.mkdir(parents=True, exist_ok=True)
                        rep_path.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(cached_ses, ses_path)
                        shutil.copyfile(cached_rep, rep_path)
                        event = {
                            "status": "hit",
                            "cache_key": cache_key,
                            "ses_path": str(ses_path),
                            "report_path": str(rep_path),
                        }
                        if cache_events is not None:
                            cache_events.append(event)
                        return 0, f"[router-cache] hit key={cache_key}\n", "", False, event
                except (OSError, ValueError, TypeError):
                    pass

    rc = -1
    stdout: str | None = None
    stderr: str | None = None
    timed_out = False
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout_s, check=False)
        rc, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as exc:
        rc = -1
        timed_out = True
        stdout, stderr = exc.stdout, exc.stderr

    event: dict[str, Any] | None = None
    if router_cache_dir is not None and cache_key is not None and entry_dir is not None:
        if rc == 0 and not timed_out and ses_path.is_file() and rep_path.is_file():
            try:
                entry_dir.parent.mkdir(parents=True, exist_ok=True)
                tmp_dir = entry_dir.parent / f".{cache_key}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copyfile(ses_path, tmp_dir / "board.ses")
                    shutil.copyfile(rep_path, tmp_dir / "fastroute_report.json")
                    meta_payload = {
                        "cache_key": cache_key,
                        "returncode": rc,
                        "fastroute_binary_sha256": _fastroute_binary_sha256(str(cmd[0])),
                        "dsn_bytes_sha256": hashlib.sha256(Path(dsn_path).read_bytes()).hexdigest(),
                        "normalized_cli_flags": _normalize_fastroute_flags(cmd),
                    }
                    (tmp_dir / "meta.json").write_text(json.dumps(meta_payload, indent=2), encoding="utf-8")
                    if not entry_dir.exists():
                        try:
                            os.replace(tmp_dir, entry_dir)
                        except OSError:
                            # Another worker populated entry_dir concurrently.
                            pass
                finally:
                    if tmp_dir.exists():
                        shutil.rmtree(tmp_dir, ignore_errors=True)
                event = {
                    "status": "miss_stored",
                    "cache_key": cache_key,
                    "ses_path": str(ses_path),
                    "report_path": str(rep_path),
                }
            except OSError:
                event = {
                    "status": "miss_store_failed",
                    "cache_key": cache_key,
                    "ses_path": str(ses_path),
                    "report_path": str(rep_path),
                }
        else:
            event = {
                "status": "miss_not_cached",
                "cache_key": cache_key,
                "returncode": rc,
                "timed_out": timed_out,
            }
        if cache_events is not None:
            cache_events.append(event)
    return rc, stdout, stderr, timed_out, event

def _run_dense_escape_pass(
    spec: dict[str, Any],
    placed: dict[str, tuple[float, float, float]],
    board_poly: ShpPolygon,
    corridors: Any,
    pairs_lines: list[str],
    pairs_path: Path,
    cand_dir: Path,
    root_outdir: Path,
    router_processes: list[dict[str, Any]],
    *,
    micro_escape: bool = False,
    guard_holes: bool = False,
    skip_coupled_pairs: bool = False,
    budget_tracker: _FastRouteBudgetTracker | None = None,
    retry_timeout_scale: float = 1.0,
    router_cache_dir: Path | None = None,
    cache_events: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute one dense-escape routing pass (standard or fine-pitch micro-escape)."""
    from copy import deepcopy
    from dataclasses import replace as _replace
    from cloud_pcb.general_solver.direct_repair import propose_direct_repairs
    from cloud_pcb.general_solver.direct_repair_replay import replay_fixed_wires
    from cloud_pcb.general_solver.exact_geometry_replay import has_non_rectangular_pads, replay_exact_pad_geometry
    from cloud_pcb.general_solver.router_logs import save_router_log
    from cloud_pcb.verify_gate.gerber_drc import audit_general_board, classify_router_violations

    if cand_dir.exists():
        shutil.rmtree(cand_dir)
    cand_dir.mkdir(parents=True, exist_ok=True)

    W = float(spec["board_outline_mm"]["width"])
    H = float(spec["board_outline_mm"]["height"])
    alt_board, alt_netclasses, alt_net_to_class, alt_keepouts, _ = _routing_board(spec, placed, guard_holes)
    default_rule = alt_netclasses["DEFAULT"]
    if micro_escape:
        # 0.42/0.20 mm via preserves 0.110 mm annular ring (>= 0.10 mm DFM gate) while
        # making 2x0.40 mm skip-1 escape feasible with 100 um neck-down (3.94 mil > 3.5 mil).
        rails_by_net = {
            r["net"]: r for r in spec.get("design_requirements", {}).get("power_rails", [])
        }
        unrated_power_classes: set[str] = set()
        for nname, cname in alt_net_to_class.items():
            if not cname.startswith("POWER"):
                continue
            req = rails_by_net.get(nname, {})
            if (
                req.get("current_a") is None
                and req.get("max_current_a") is None
                and req.get("min_trace_width_mm") is None
            ):
                unrated_power_classes.add(cname)
        for cname, rule in list(alt_netclasses.items()):
            upd_w = min(rule.trace_width_mm, 0.30) if cname in unrated_power_classes else rule.trace_width_mm
            alt_netclasses[cname] = _replace(
                rule,
                via_pad_mm=min(rule.via_pad_mm, 0.42),
                via_drill_mm=min(rule.via_drill_mm, 0.20),
                trace_width_mm=round(upd_w, 3),
            )
        default_rule = alt_netclasses["DEFAULT"]

    for cname, rule in list(alt_netclasses.items()):
        if cname.startswith("DIFF_PAIR"):
            alt_netclasses[cname] = _replace(rule, clearance_mm=min(rule.clearance_mm, default_rule.clearance_mm))

    ic_rings = _build_fine_ic_escape_rings(alt_board) if micro_escape else None
    alt_skip, alt_override, alt_fanout_stats = _add_gnd_fanout_vias(
        alt_board,
        board_poly,
        alt_keepouts,
        corridors,
        octagonal_keepouts=True,
        via_pad_d=default_rule.via_pad_mm,
        via_drill_d=default_rule.via_drill_mm,
        corridor_penalty=400.0,
        dense_escape_repair=True,
        smd_via_clearance=max(0.165, default_rule.clearance_mm + 0.02),
        use_smd_bbox_guard=True,
        register_intersecting_grounded=micro_escape,
        best_bridge_target=micro_escape,
        ic_escape_rings=ic_rings,
        ic_escape_penalty=4000.0 if micro_escape else 0.0,
    )
    alt_unrouted_path = cand_dir / "board_unrouted.kicad_pcb"
    alt_board.to_file(str(alt_unrouted_path))

    alt_dsn = cand_dir / "board.dsn"
    alt_routing_layers = {
        c: ("F.Cu", "B.Cu") if c.startswith("DIFF_PAIR") else ("F.Cu", "In2.Cu", "B.Cu")
        for c in alt_netclasses
    }
    dsn_antipad_clr = 0.160 if micro_escape else 0.25
    pour_antipad_clr = 0.160 if micro_escape else 0.221
    phys_plane = _build_physical_ground_plane_dsn_spec(
        alt_board, board_poly, alt_keepouts, inner_antipad_clearance=dsn_antipad_clr
    )
    dsn_keepouts = (
        [k for k in alt_keepouts if k.get("kind") not in ("fixed_ground_via", "fixed_ground_stub")]
        if phys_plane is not None
        else alt_keepouts
    )
    dsn_export_kwargs: dict[str, Any] = dict(
        netclasses=alt_netclasses,
        net_to_class=alt_net_to_class,
        board_bounds_mm=(0.0, 0.0, W, H),
        board_outline_mm=list(board_poly.exterior.coords),
        keepouts_mm=dsn_keepouts,
        skip_nets=None if phys_plane is not None else alt_skip,
        override_net_pins=None if phys_plane is not None else alt_override,
        routing_layers_by_class=alt_routing_layers,
        safe_pin_references=True,
        honor_rule_via_geometry=True,
        align_structure_clearance=True,
        physical_ground_plane=phys_plane,
    )
    board_to_dsn(alt_board, alt_dsn, **dsn_export_kwargs)

    no_neckdown = []
    for cname, rule in alt_netclasses.items():
        if not cname.startswith("DIFF_PAIR"):
            continue
        endpoint_pads = [p for c in spec["components"] for p in c["pads"] if alt_net_to_class.get(p.get("net")) == cname]
        if endpoint_pads and all(min(p["w_mm"], p["h_mm"]) >= rule.trace_width_mm for p in endpoint_pads):
            no_neckdown.append(cname)

    alt_ses = cand_dir / "board_fastroute.ses"
    alt_rep = cand_dir / "fastroute_report.json"
    min_trace_um = 100 if micro_escape else 125
    primary_neck_um = 100 if micro_escape else 160
    retry_neck_um = 100 if micro_escape else 125
    cmd = [
        "fastroute", "-de", str(alt_dsn), "-do", str(alt_ses),
        f"--report={alt_rep}",
        "--max-time=120" if micro_escape else "--max-time=110",
        "--multi-start=3" if (micro_escape and skip_coupled_pairs) else "--multi-start=2",
        "--router.autorouter.max_threads=2",
        f"--router.neck_width_um={primary_neck_um}",
        f"--router.min_trace_width_um={min_trace_um}",
        "--layer-heights=0.035,0.245,1.328,1.591",
        "--router.copper_to_edge_clearance_um=500",
    ]
    if no_neckdown:
        cmd.append("--no-neckdown-classes=" + ",".join(no_neckdown))
    if pairs_lines and not skip_coupled_pairs:
        cmd.append(f"--pairs={pairs_path}")
    elif pairs_lines and skip_coupled_pairs:
        tune = cand_dir / "pair_tuning.txt"
        lines = []
        for i, pair in enumerate(spec["design_requirements"]["differential_pairs"]):
            lines.extend([f"group pair_{i} tolerance={float(pair.get('max_skew_mm', .2))}", "  " + pair["pos_net"], "  " + pair["neg_net"]])
        tune.write_text("\n".join(lines) + "\n", encoding="utf-8")
        cmd.append(f"--tune={tune}")

    run_cmd, run_timeout = _scale_fastroute_retry_cmd(cmd, 160, retry_timeout_scale)
    t0 = time.perf_counter()
    rc, stdout, stderr, timed_out, cache_ev = _run_fastroute_command(
        run_cmd, alt_dsn, alt_ses, alt_rep,
        timeout_s=run_timeout, cwd=PROJECT_ROOT,
        router_cache_dir=router_cache_dir, cache_events=cache_events,
    )
    runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    rec_primary = save_router_log(cand_dir / "fastroute_primary.log", run_cmd, rc, stdout, stderr, timed_out=timed_out)
    rec_primary["log"] = str((cand_dir / "fastroute_primary.log").relative_to(root_outdir))
    if cache_ev is not None:
        rec_primary["router_cache"] = cache_ev
    router_processes.append(rec_primary)

    ok = rc == 0 and alt_ses.exists() and alt_rep.exists()
    rep = json.loads(alt_rep.read_text(encoding="utf-8")) if alt_rep.exists() else {}
    stats = rep.get("stats", {})
    spacing = classify_router_violations(rep, spec)
    prefix = "micro_escape" if micro_escape else "dense_escape"
    mode = (
        f"{prefix}_individual"
        if (pairs_lines and skip_coupled_pairs)
        else (f"{prefix}_coupled_pairs" if pairs_lines else f"{prefix}_standard")
    )
    used_cmd = run_cmd
    candidates_log = [dict(mode=mode, unrouted=stats.get("unrouted"), real_violations=spacing["real_count"])]
    if budget_tracker is not None:
        budget_tracker.record(
            mode,
            real_violations=spacing["real_count"] if alt_rep.exists() else None,
            unrouted=stats.get("unrouted") if alt_rep.exists() else None,
            trace_length_mm=stats.get("trace_length_mm") if alt_rep.exists() else None,
            timed_out=timed_out,
        )

    if (
        (not ok or stats.get("unrouted", 0) > 0)
        and not (micro_escape and skip_coupled_pairs)
        and not (budget_tracker is not None and budget_tracker.should_stop())
    ):
        ind_ses = cand_dir / "board_fastroute_individual.ses"
        ind_rep = cand_dir / "fastroute_individual_report.json"
        ind_cmd = [v for v in cmd if not v.startswith("--pairs=") and not v.startswith("--report=")]
        ind_cmd[ind_cmd.index("-do") + 1] = str(ind_ses)
        ind_cmd = [v.replace(f"--router.neck_width_um={primary_neck_um}", f"--router.neck_width_um={retry_neck_um}") for v in ind_cmd]
        ind_cmd.append(f"--report={ind_rep}")
        if pairs_lines:
            tune = cand_dir / "pair_tuning.txt"
            lines = []
            for i, pair in enumerate(spec["design_requirements"]["differential_pairs"]):
                lines.extend([f"group pair_{i} tolerance={float(pair.get('max_skew_mm', .2))}", "  " + pair["pos_net"], "  " + pair["neg_net"]])
            tune.write_text("\n".join(lines) + "\n", encoding="utf-8")
            ind_cmd.append(f"--tune={tune}")
        ind_run_cmd, ind_run_timeout = _scale_fastroute_retry_cmd(ind_cmd, 160, retry_timeout_scale)
        ta = time.perf_counter()
        ind_rc, ind_stdout, ind_stderr, ind_timed_out, ind_cache_ev = _run_fastroute_command(
            ind_run_cmd, alt_dsn, ind_ses, ind_rep,
            timeout_s=ind_run_timeout, cwd=PROJECT_ROOT,
            router_cache_dir=router_cache_dir, cache_events=cache_events,
        )
        runtime_ms += round((time.perf_counter() - ta) * 1000.0, 2)
        rec_ind = save_router_log(cand_dir / "fastroute_individual.log", ind_run_cmd, ind_rc, ind_stdout, ind_stderr, timed_out=ind_timed_out)
        rec_ind["log"] = str((cand_dir / "fastroute_individual.log").relative_to(root_outdir))
        if ind_cache_ev is not None:
            rec_ind["router_cache"] = ind_cache_ev
        router_processes.append(rec_ind)
        if ind_rc == 0 and ind_ses.exists() and ind_rep.exists():
            ind_report = json.loads(ind_rep.read_text(encoding="utf-8"))
            ind_spacing = classify_router_violations(ind_report, spec)
            ind_stats = ind_report.get("stats", {})
            candidates_log.append(dict(mode=f"{prefix}_individual", unrouted=ind_stats.get("unrouted"), real_violations=ind_spacing["real_count"]))
            if budget_tracker is not None:
                budget_tracker.record(
                    f"{prefix}_individual",
                    real_violations=ind_spacing["real_count"],
                    unrouted=ind_stats.get("unrouted"),
                    trace_length_mm=ind_stats.get("trace_length_mm"),
                    timed_out=ind_timed_out,
                )
            def _obj(st, sp):
                return (sp["real_count"], st.get("unrouted", 999), st.get("trace_length_mm", float("inf")))
            if not ok or _obj(ind_stats, ind_spacing) < _obj(stats, spacing):
                if alt_ses.exists():
                    shutil.copyfile(alt_ses, cand_dir / "board_fastroute_coupled.ses")
                if alt_rep.exists():
                    shutil.copyfile(alt_rep, cand_dir / "fastroute_coupled_report.json")
                shutil.copyfile(ind_ses, alt_ses)
                shutil.copyfile(ind_rep, alt_rep)
                rep, stats, spacing, rc, ok = ind_report, ind_stats, ind_spacing, ind_rc, True
                mode = f"{prefix}_individual"
                used_cmd = ind_run_cmd
        elif budget_tracker is not None:
            budget_tracker.record(
                f"{prefix}_individual",
                real_violations=None,
                unrouted=None,
                trace_length_mm=None,
                timed_out=ind_timed_out,
            )

    if not ok:
        return {"ok": False, "runtime_ms": runtime_ms, "candidates_log": candidates_log, "error": f"{prefix} fastroute rc={rc}"}

    alt_routed = Board.from_file(str(alt_unrouted_path))
    alt_routed, _ = merge_ses_into_board(alt_routed, alt_ses)
    alt_direct_evidence: dict[str, Any] = {"status": "no_eligible_link"}
    alt_repairs = []
    accepted_repairs: list[Any] | None = None
    if stats.get("unrouted", 0) > 0:
        alt_repairs = propose_direct_repairs(
            alt_routed, board_poly, alt_keepouts, alt_netclasses, alt_net_to_class,
            alt_routing_layers, rep, allow_power_classes=True,
            plane_ground_net=alt_fanout_stats.get("selected_ground_net"),
        )
    if alt_repairs:
        cand_board_dr = deepcopy(alt_routed)
    alt_islands = power_islands(alt_routed, board_poly, spec, alt_keepouts)
    alt_pours, alt_pour_stats = _build_4layer_pours_and_stitching(
        alt_routed, board_poly, keepouts=alt_keepouts, islands=alt_islands, inner_antipad_clearance=pour_antipad_clr
    )
    extra_len = 0.0
    if alt_repairs:
        replay_start = time.perf_counter()
        alt_direct_evidence["proposals"] = [asdict(r) for r in alt_repairs]
        try:
            validated_rep = replay_fixed_wires(
                alt_dsn, alt_ses, rep, alt_repairs, used_cmd, PROJECT_ROOT, cand_dir, router_processes,
            )
            validated_sp = classify_router_violations(validated_rep, spec)
            if validated_sp["real_count"] > spacing["real_count"]:
                raise ValueError("Replay increased the real spacing violation count")
            numbers = {net.name: net.number for net in alt_board.nets}
            for repair in alt_repairs:
                cand_board_dr.traceItems.append(Segment(
                    start=Position(X=repair.start_xy[0], Y=repair.start_xy[1]),
                    end=Position(X=repair.end_xy[0], Y=repair.end_xy[1]),
                    width=repair.width_mm, layer=repair.layer, net=numbers[repair.net],
                    tstamp=str(uuid.uuid4()),
                ))
            dr_islands = power_islands(cand_board_dr, board_poly, spec, alt_keepouts)
            dr_pours, dr_pour_stats = _build_4layer_pours_and_stitching(
                cand_board_dr, board_poly, keepouts=alt_keepouts, islands=dr_islands, inner_antipad_clearance=pour_antipad_clr
            )
            before_dr = audit_general_board(alt_routed, spec, placed, alt_keepouts)
            after_dr = audit_general_board(cand_board_dr, spec, placed, alt_keepouts)
            if not _direct_repair_lvs_improved(before_dr, after_dr, allow_partial_islands=True):
                raise ValueError("Independent four-layer audit did not confirm a safe LVS gain")
        except (OSError, ValueError, KeyError, IndexError) as exc:
            alt_direct_evidence.update(status="rejected", error=str(exc))
        else:
            alt_routed, alt_pours, alt_pour_stats = cand_board_dr, dr_pours, dr_pour_stats
            shutil.copyfile(alt_rep, cand_dir / "fastroute_before_direct_repair_report.json")
            shutil.copyfile(cand_dir / "direct_repair_replay/fixed.json", alt_rep)
            alt_direct_evidence.update(
                status="accepted",
                original_unrouted=stats["unrouted"],
                verified_unrouted=validated_rep["stats"]["unrouted"],
                original_lvs_opens=len(before_dr["lvs_opens"]),
                verified_lvs_opens=len(after_dr["lvs_opens"]),
            )
            rep, stats, spacing = validated_rep, validated_rep["stats"], validated_sp
            extra_len = sum(math.dist(r.start_xy, r.end_xy) for r in alt_repairs)
            accepted_repairs = alt_repairs
        runtime_ms += round((time.perf_counter() - replay_start) * 1000.0, 2)

    exact_geometry_evidence: dict[str, Any] | None = None
    if (
        spacing["real_count"] > 0
        and any(v.get("unfixable") for v in rep.get("clearance_violations", []))
        and has_non_rectangular_pads(alt_board)
    ):
        eg_start = time.perf_counter()
        control_dsn = (
            cand_dir / "direct_repair_replay/fixed.dsn"
            if accepted_repairs
            else alt_dsn
        )
        try:
            exact_rep = replay_exact_pad_geometry(
                alt_board,
                control_dsn,
                alt_ses,
                rep,
                used_cmd,
                PROJECT_ROOT,
                cand_dir,
                router_processes,
                dsn_export_kwargs=dsn_export_kwargs,
                repairs=accepted_repairs,
            )
            exact_sp = classify_router_violations(exact_rep, spec)
            if exact_sp["real_count"] < spacing["real_count"]:
                shutil.copyfile(alt_rep, cand_dir / "fastroute_45deg_report.json")
                shutil.copyfile(cand_dir / "exact_geometry_replay/exact.json", alt_rep)
                exact_geometry_evidence = {
                    "status": "accepted",
                    "original_real_spacing": spacing["real_count"],
                    "verified_real_spacing": exact_sp["real_count"],
                    "original_raw_violations": stats.get("violations"),
                    "verified_raw_violations": exact_rep["stats"].get("violations"),
                }
                rep, stats, spacing = exact_rep, exact_rep["stats"], exact_sp
            else:
                exact_geometry_evidence = {
                    "status": "unchanged",
                    "original_real_spacing": spacing["real_count"],
                    "verified_real_spacing": exact_sp["real_count"],
                }
        except (OSError, ValueError, KeyError, IndexError) as exc:
            exact_geometry_evidence = {"status": "rejected", "error": str(exc)}
        runtime_ms += round((time.perf_counter() - eg_start) * 1000.0, 2)

    cand_gerber_dir = cand_dir / "gerbers"
    _export_blind_gerbers(alt_routed, board_poly, alt_pours, H, cand_gerber_dir)
    cand_audit = _audit_blind_output(alt_routed, board_poly, alt_pours, cand_gerber_dir, H)
    cand_independent = audit_general_board(alt_routed, spec, placed, alt_keepouts)
    return {
        "ok": True,
        "cand_dir": cand_dir,
        "unrouted_path": alt_unrouted_path,
        "dsn_path": alt_dsn,
        "ses_path": alt_ses,
        "rep_path": alt_rep,
        "board": alt_board,
        "routed_board": alt_routed,
        "pours": alt_pours,
        "pour_stats": alt_pour_stats,
        "keepouts": alt_keepouts,
        "fanout_stats": alt_fanout_stats,
        "netclasses": alt_netclasses,
        "net_to_class": alt_net_to_class,
        "no_neckdown": no_neckdown,
        "fr_report": rep,
        "fr_stats": stats,
        "spacing": spacing,
        "route_mode": mode,
        "direct_evidence": alt_direct_evidence,
        "exact_geometry_evidence": exact_geometry_evidence,
        "extra_len": extra_len,
        "runtime_ms": runtime_ms,
        "candidates_log": candidates_log,
        "audit": cand_audit,
        "independent": cand_independent,
        "physical_ground_plane_used": phys_plane is not None,
    }


def _run_dense_escape_candidate(
    spec: dict[str, Any],
    placed: dict[str, tuple[float, float, float]],
    board_poly: ShpPolygon,
    corridors: Any,
    pairs_lines: list[str],
    pairs_path: Path,
    outdir: Path,
    router_processes: list[dict[str, Any]],
    *,
    guard_holes: bool = False,
    budget_tracker: _FastRouteBudgetTracker | None = None,
    retry_timeout_scale: float = 1.0,
    router_cache_dir: Path | None = None,
    cache_events: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run a uniform dense-escape routing candidate using rule-sized vias, octagonal guards,
    aligned structure clearance, decoupled differential-pair foreign clearance, conservative
    exact-pad-geometry verification, and fine-pitch micro-escape escalation when opens remain."""
    cand_dir = outdir / "dense_escape_candidate"
    pass1 = _run_dense_escape_pass(
        spec, placed, board_poly, corridors, pairs_lines, pairs_path,
        cand_dir, outdir, router_processes, micro_escape=False, guard_holes=guard_holes,
        budget_tracker=budget_tracker, retry_timeout_scale=retry_timeout_scale,
        router_cache_dir=router_cache_dir, cache_events=cache_events,
    )
    if not pass1.get("ok"):
        return pass1

    min_gaps = _compute_min_pad_gap_by_class(spec, pass1["net_to_class"])
    is_ultra_fine = min(min_gaps.values(), default=0.25) <= 0.22
    if (
        pass1["fr_stats"].get("unrouted", 0) > 0
        and is_ultra_fine
        and not (budget_tracker is not None and budget_tracker.should_stop())
    ):
        micro_dir = cand_dir / "micro_escape"
        pass2 = _run_dense_escape_pass(
            spec, placed, board_poly, corridors, pairs_lines, pairs_path,
            micro_dir, outdir, router_processes,
            micro_escape=True, guard_holes=guard_holes,
            skip_coupled_pairs=(pass1["route_mode"] == "dense_escape_individual"),
            budget_tracker=budget_tracker, retry_timeout_scale=retry_timeout_scale,
            router_cache_dir=router_cache_dir, cache_events=cache_events,
        )
        pass1["candidates_log"].extend(pass2.get("candidates_log", []))
        if pass2.get("ok"):
            def _edge_deficit(margins: dict[str, float]) -> float:
                if len(margins) < 4:
                    return 0.50
                return max((max(0.0, 0.50 - float(v)) for v in margins.values()), default=0.0)

            def _rf_fail_count(ind_audit: dict[str, Any]) -> int:
                return sum(1 for item in ind_audit.get("rf_keepout", []) if not item.get("passed"))

            def _rank(res: dict[str, Any]) -> tuple[int, int, int, int]:
                ind = res["independent"]
                return (
                    int(res["spacing"]["real_count"]),
                    len(ind["lvs_opens"]),
                    _open_island_excess(ind["lvs_opens"]),
                    int(res["fr_stats"].get("unrouted", 999)),
                )

            p1_ind, p2_ind = pass1["independent"], pass2["independent"]
            p1_aud, p2_aud = pass1["audit"], pass2["audit"]
            p1_fill_def = max(0.0, 0.85 - float(pass1["pour_stats"]["fill_ratio"]))
            p2_fill_def = max(0.0, 0.85 - float(pass2["pour_stats"]["fill_ratio"]))
            p2_non_regressing = (
                len(p2_ind["lvs_shorts"]) <= len(p1_ind["lvs_shorts"])
                and len(p2_ind["via_in_pad_violations"]) <= len(p1_ind["via_in_pad_violations"])
                and int(pass2["spacing"]["real_count"]) <= int(pass1["spacing"]["real_count"])
                and _rf_fail_count(p2_ind) <= _rf_fail_count(p1_ind)
                and int(p2_aud["annular_ring_violations"]) <= int(p1_aud["annular_ring_violations"])
                and (not p1_aud["pygerber_all_ok"] or bool(p2_aud["pygerber_all_ok"]))
                and float(p2_aud["silk_to_mask_overlap_mm2"]) <= float(p1_aud["silk_to_mask_overlap_mm2"]) + 1e-8
                and _edge_deficit(p2_aud["copper_edge_margins_mm"]) <= _edge_deficit(p1_aud["copper_edge_margins_mm"]) + 1e-8
                and p2_fill_def <= p1_fill_def + 1e-8
            )
            p2_improves = _rank(pass2) < _rank(pass1) or p2_fill_def < p1_fill_def - 1e-8
            if p2_non_regressing and p2_improves:
                pass2["runtime_ms"] = round(pass1["runtime_ms"] + pass2["runtime_ms"], 2)
                pass2["candidates_log"] = pass1["candidates_log"]
                return pass2
        pass1["runtime_ms"] = round(pass1["runtime_ms"] + pass2.get("runtime_ms", 0.0), 2)
    return pass1


def run_blind_solver(spec_path: Path = DEFAULT_BLIND_SPEC, outdir: Path = DEFAULT_OUTDIR, *, derive_power: bool = False, scoped_power: bool = False, external_placement: dict[str, Any] | None = None, octagonal_fanout: bool = False, value_normalize: bool = False, freerouting_jvm: bool = False, direct_repair: bool = False, placement_recovery: bool = False, two_sided_recovery: bool = False, dense_escape_repair: bool = False, guard_holes: bool = False, fastroute_stagnation_limit: int | None = None, fastroute_retry_timeout_scale: float = 1.0, router_cache_dir: Path | None = None) -> dict[str, Any]:
    """Execute end-to-end blind PCB build on any blind_spec.json."""
    from cloud_pcb.general_solver.electrical import derive_electrical_requirements

    if (
        isinstance(fastroute_retry_timeout_scale, bool)
        or not isinstance(fastroute_retry_timeout_scale, (int, float))
        or not math.isfinite(float(fastroute_retry_timeout_scale))
        or not (0.0 < float(fastroute_retry_timeout_scale) <= 1.0)
    ):
        raise ValueError("fastroute_retry_timeout_scale must be a finite float in (0, 1]")
    retry_timeout_scale = float(fastroute_retry_timeout_scale)
    budget_tracker = _FastRouteBudgetTracker(fastroute_stagnation_limit)
    cache_events: list[dict[str, Any]] = []
    cache_dir = Path(router_cache_dir) if router_cache_dir is not None else None

    raw_spec = json.loads(spec_path.read_text(encoding="utf-8"))
    for component in raw_spec.get("components", []):
        for pad in component.get("pads", []):
            offset = pad.get("drill_offset_mm", [0, 0])
            if (not isinstance(offset, list) or len(offset) != 2
                    or any(type(value) not in (int, float) or value != 0 for value in offset)):
                raise UnsupportedPadOffset(
                    f"{component['refdes']} pad {pad.get('num')!r}: "
                    f"unsupported drill_offset_mm {offset!r}"
                )
    secondary_runtime = None
    if freerouting_jvm:
        from cloud_pcb.layout_route.freerouting_runtime import resolve_freerouting_jvm
        secondary_runtime = resolve_freerouting_jvm(PROJECT_ROOT)
    spec, electrical_derivations = derive_electrical_requirements(raw_spec, scoped=scoped_power) if derive_power or scoped_power else (raw_spec, [])
    outdir.mkdir(parents=True, exist_ok=True)
    gerber_dir = outdir / "gerbers"
    save_json(outdir / 'effective_spec.json', spec)
    for stale in ('board_fastroute.ses','fastroute_report.json','board_freerouting.ses','blind_run_report.json',
                  'board_fastroute_initial.dsn', 'fastroute_initial_input.json',
                  'placement_side_decisions.json', 'placement_legacy_validation.json', 'dense_escape.json'):
        (outdir/stale).unlink(missing_ok=True)

    t_start = time.perf_counter()
    if two_sided_recovery and external_placement is not None:
        raise ValueError("Two-sided recovery is only supported with internal placement")
    input_sides = {part["refdes"]: part.get("side") for part in spec["components"]} if two_sided_recovery else None
    legacy_pose_validation = None
    if external_placement is None:
        if placement_recovery or two_sided_recovery:
            from copy import deepcopy
            from cloud_pcb.general_solver.two_side_packing import PlacementGeometryUnsupported

            pristine_spec = deepcopy(spec)
            try:
                placed, place_meta = _classify_components_and_place(
                    spec, value_normalize=value_normalize,
                )
                if two_sided_recovery:
                    from cloud_pcb.general_solver.two_side_packing import validate_legacy_placement
                    outline = pristine_spec["board_outline_mm"]
                    vertices = outline.get("vertices_mm") or _rounded_rect_points(
                        float(outline["width"]), float(outline["height"]), float(outline.get("corner_radius_mm", 0)),
                    )
                    legacy_pose_validation = validate_legacy_placement(
                        pristine_spec, placed, place_meta["component_sides"],
                        set(place_meta["groups"]["edge_connectors"]), ShpPolygon(vertices),
                    )
                    save_json(outdir / "placement_legacy_validation.json", legacy_pose_validation)
                    if legacy_pose_validation["status"] == "rejected":
                        raise PlacementExhausted("Legacy placement did not satisfy the original side/geometry contract")
            except (PlacementExhausted, PlacementGeometryUnsupported) as original:
                if two_sided_recovery and legacy_pose_validation is None:
                    legacy_pose_validation = {"status": "exhausted", "reason": str(original)}
                    save_json(outdir / "placement_legacy_validation.json", legacy_pose_validation)
                failures = []
                attempts = [("area", False, False), ("long-side", False, False),
                            ("area", True, False), ("long-side", True, False)]
                if two_sided_recovery:
                    attempts.extend((
                        ("area", False, True), ("long-side", False, True),
                        ("area", True, True), ("long-side", True, True),
                    ))
                for order, compact, both_sides in attempts:
                    recovery_spec = deepcopy(pristine_spec)
                    try:
                        placed, place_meta = _classify_components_and_place(
                            recovery_spec, value_normalize=value_normalize, packing_order=order,
                            packing_compact=compact, packing_two_sided=both_sides,
                            protect_sides=two_sided_recovery,
                        )
                    except (PlacementExhausted, PlacementGeometryUnsupported) as exhausted:
                        label = f"{order}, compact={compact}, two_sided={both_sides}" if two_sided_recovery else f"{order}, compact={compact}"
                        failures.append(f"{label}: {exhausted}")
                    else:
                        spec = recovery_spec
                        place_meta["placement_recovery"]["original_failure"] = str(original)
                        place_meta["placement_recovery"]["previous_attempts"] = failures
                        break
                else:
                    raise PlacementExhausted(
                        f"{original}; deterministic recovery attempts: {'; '.join(failures)}"
                    ) from original
        else:
            placed, place_meta = _classify_components_and_place(spec, value_normalize=value_normalize)
    else:
        from cloud_pcb.general_solver.placement_input import apply_external_placement
        placed, place_meta = apply_external_placement(spec, external_placement)
    if input_sides is not None:
        recovery = place_meta.get("placement_recovery")
        legacy_pose_validation["selected_path"] = (
            "legacy" if recovery is None else "typed_two_sided" if recovery.get("two_sided") else "ordinary_repack"
        )
        place_meta["legacy_pose_validation"] = legacy_pose_validation
        save_json(outdir / "placement_legacy_validation.json", legacy_pose_validation)
        fixed = set(place_meta.get("groups", {}).get("edge_connectors", []))
        side_decisions = {
            part["refdes"]: {
                "source_side": input_sides[part["refdes"]],
                "placed_side": part.get("side", "top"),
                "automatic_bottom": input_sides[part["refdes"]] is None and part.get("side") == "bottom",
                "fixed": part["refdes"] in fixed,
            }
            for part in spec["components"]
        }
        place_meta["side_decisions"] = side_decisions
        save_json(outdir / "placement_side_decisions.json", side_decisions)
    board, netclasses, net_to_class, keepouts, board_poly = _routing_board(spec, placed, guard_holes)
    W = float(spec["board_outline_mm"]["width"])
    H = float(spec["board_outline_mm"]["height"])

    # Pre-route SMD GND fanout vias to In1.Cu/In2.Cu
    corridor_lines=[]
    by_ref={c['refdes']:c for c in spec['components']}
    protected={n for p in spec.get('design_requirements',{}).get('differential_pairs',[]) for n in (p['pos_net'],p['neg_net'])}
    for net in protected:
        points=[]
        for ref,pnum in spec.get('nets',{}).get(net,[]):
            pad=next((p for p in by_ref[ref]['pads'] if p['num']==pnum),None)
            if pad:
                x,y,a=placed[ref]
                flip=-1 if by_ref[ref].get('side')=='bottom' else 1
                dx,dy=_rotate_kicad(flip*pad['x_rel_mm'],pad['y_rel_mm'],a); points.append((x+dx,y+dy))
        if len(points)>1: corridor_lines.append(ShpLineString(points).buffer(0.6))
    # Reserve radial escape corridors for every dense IC's non-ground pins,
    # not just already identified differential buses.
    for fp in board.footprints:
        copper_pads=[p for p in fp.pads if _is_copper_pad(p)]
        if len(copper_pads)<6: continue
        for p in copper_pads:
            if not p.net or _is_gnd_net(p.net.name): continue
            g=_pad_world_polygon_kicad(fp,p);x,y=g.centroid.x,g.centroid.y
            dx,dy=x-float(fp.position.X),y-float(fp.position.Y);norm=math.hypot(dx,dy)
            if norm<.2:continue
            corridor_lines.append(ShpLineString([(x,y),(x+2.5*dx/norm,y+2.5*dy/norm)]).buffer(.20))
    corridors=unary_union(corridor_lines) if corridor_lines else None
    skip_nets, override_net_pins, fanout_stats = _add_gnd_fanout_vias(
        board, board_poly, keepouts, corridors,
        octagonal_keepouts=octagonal_fanout,
        dense_escape_repair=dense_escape_repair,
    )

    unrouted_path = outdir / "board_unrouted.kicad_pcb"
    board.to_file(str(unrouted_path))

    dsn_path = outdir / "board.dsn"
    routing_layers={c:('F.Cu','B.Cu') if c.startswith('DIFF_PAIR') else ('F.Cu','In2.Cu','B.Cu') for c in netclasses}
    board_to_dsn(
        board,
        dsn_path,
        netclasses=netclasses,
        net_to_class=net_to_class,
        board_bounds_mm=(0.0, 0.0, W, H),
        board_outline_mm=list(board_poly.exterior.coords),
        keepouts_mm=keepouts,
        skip_nets=skip_nets,
        override_net_pins=override_net_pins,
        routing_layers_by_class=routing_layers,
        safe_pin_references=dense_escape_repair,
    )

    # A winning dense candidate may replace board.dsn later. Record the bytes
    # used by the initial coupled and individual attempts before either starts.
    initial_dsn_bytes = dsn_path.read_bytes()
    initial_dsn_path = outdir / "board_fastroute_initial.dsn"
    initial_dsn_path.write_bytes(initial_dsn_bytes)
    initial_dsn = dict(path=initial_dsn_path.name, sha256=hashlib.sha256(initial_dsn_bytes).hexdigest())
    save_json(outdir / "fastroute_initial_input.json", initial_dsn)

    pairs_lines = []
    for dp in spec.get("design_requirements", {}).get("differential_pairs", []):
        rule=netclasses[net_to_class[dp['pos_net']]]
        gap_mm=rule.diff_pair_gap_mm or rule.clearance_mm
        skew=float(dp.get('max_skew_mm',0.20))
        pairs_lines.append(f"pair {dp['pos_net']} {dp['neg_net']} gap={gap_mm} skew={skew}")
    pairs_path = outdir / "diff_pairs.txt"
    pairs_path.write_text("\n".join(pairs_lines) + ("\n" if pairs_lines else ""), encoding="utf-8")

    # 1. FastRoute v0.1.14
    fr_ses = outdir / "board_fastroute.ses"
    fr_rep_path = outdir / "fastroute_report.json"
    no_neckdown=[]
    for cname,rule in netclasses.items():
        if not cname.startswith('DIFF_PAIR'): continue
        endpoint_pads=[p for c in spec['components'] for p in c['pads'] if net_to_class.get(p.get('net'))==cname]
        if endpoint_pads and all(min(p['w_mm'],p['h_mm'])>=rule.trace_width_mm for p in endpoint_pads): no_neckdown.append(cname)
    fr_cmd = [
        "fastroute", "-de", str(dsn_path), "-do", str(fr_ses),
        f"--report={fr_rep_path}",
        "--max-time=110",
        "--multi-start=2",
        "--router.autorouter.max_threads=2",
        "--router.neck_width_um=160",
        "--router.min_trace_width_um=125",
        "--layer-heights=0.035,0.245,1.328,1.591",
        "--router.copper_to_edge_clearance_um=500",
    ]
    if no_neckdown: fr_cmd.append('--no-neckdown-classes='+','.join(no_neckdown))
    if pairs_lines:
        fr_cmd.append(f"--pairs={pairs_path}")
    t0 = time.perf_counter()
    from cloud_pcb.general_solver.router_logs import save_router_log
    router_processes=[]
    fr_rc, fr_stdout, fr_stderr, fr_timed_out, fr_cache_ev = _run_fastroute_command(
        fr_cmd, dsn_path, fr_ses, fr_rep_path,
        timeout_s=150, cwd=PROJECT_ROOT,
        router_cache_dir=cache_dir, cache_events=cache_events,
    )
    fr_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    fr_log_rec = save_router_log(
        outdir / 'fastroute_primary.log', fr_cmd, fr_rc, fr_stdout, fr_stderr,
        timed_out=fr_timed_out, input_dsn=initial_dsn,
    )
    if fr_cache_ev is not None:
        fr_log_rec["router_cache"] = fr_cache_ev
    router_processes.append(fr_log_rec)
    fr_ok = fr_rc == 0 and fr_ses.exists()
    fr_report=json.loads(fr_rep_path.read_text(encoding='utf-8')) if fr_rep_path.exists() else {}
    fr_stats = fr_report.get('stats',{})
    from cloud_pcb.verify_gate.gerber_drc import classify_router_violations
    spacing=classify_router_violations(fr_report,spec)
    route_mode='coupled_pairs' if pairs_lines else 'standard'
    route_candidates=[dict(mode=route_mode,unrouted=fr_stats.get('unrouted'),real_violations=spacing['real_count'])]
    budget_tracker.record(
        route_mode,
        real_violations=spacing['real_count'] if fr_rep_path.exists() else None,
        unrouted=fr_stats.get('unrouted') if fr_rep_path.exists() else None,
        trace_length_mm=fr_stats.get('trace_length_mm') if fr_rep_path.exists() else None,
        timed_out=fr_timed_out,
    )
    if pairs_lines and fr_stats.get('unrouted',0)>0 and not budget_tracker.should_stop():
        # Dense endpoints may not admit the coupled router's full-width entry.
        # Try independently routed controlled-width nets with length tuning;
        # keep the candidate only if its actual routing/DRC objective improves.
        tune=outdir/'pair_tuning.txt';lines=[]
        for i,pair in enumerate(spec['design_requirements']['differential_pairs']):
            lines.extend([f"group pair_{i} tolerance={float(pair.get('max_skew_mm',.2))}",'  '+pair['pos_net'],'  '+pair['neg_net']])
        tune.write_text('\n'.join(lines)+'\n')
        alt_ses=outdir/'board_fastroute_individual.ses';alt_rep=outdir/'fastroute_individual_report.json'
        alt_ses.unlink(missing_ok=True);alt_rep.unlink(missing_ok=True)
        alt_cmd=[v for v in fr_cmd if not v.startswith('--pairs=') and not v.startswith('--report=')]
        alt_cmd[alt_cmd.index('-do')+1]=str(alt_ses)
        alt_cmd=[v.replace('--router.neck_width_um=160','--router.neck_width_um=125') for v in alt_cmd]
        alt_cmd.extend([f'--report={alt_rep}',f'--tune={tune}'])
        alt_run_cmd, alt_run_timeout = _scale_fastroute_retry_cmd(alt_cmd, 150, retry_timeout_scale)
        ta=time.perf_counter()
        alt_rc, alt_stdout, alt_stderr, alt_timed_out, alt_cache_ev = _run_fastroute_command(
            alt_run_cmd, dsn_path, alt_ses, alt_rep,
            timeout_s=alt_run_timeout, cwd=PROJECT_ROOT,
            router_cache_dir=cache_dir, cache_events=cache_events,
        )
        fr_ms+=round((time.perf_counter()-ta)*1000,2)
        alt_log_rec = save_router_log(
            outdir / 'fastroute_individual.log', alt_run_cmd, alt_rc, alt_stdout, alt_stderr,
            timed_out=alt_timed_out, input_dsn=initial_dsn,
        )
        if alt_cache_ev is not None:
            alt_log_rec["router_cache"] = alt_cache_ev
        router_processes.append(alt_log_rec)
        if alt_rep.exists() and alt_ses.exists() and alt_rc==0:
            alt_report=json.loads(alt_rep.read_text());alt_spacing=classify_router_violations(alt_report,spec);alt_stats=alt_report.get('stats',{})
            route_candidates.append(dict(mode='individual_with_length_tuning',unrouted=alt_stats.get('unrouted'),real_violations=alt_spacing['real_count']))
            budget_tracker.record(
                'individual_with_length_tuning',
                real_violations=alt_spacing['real_count'],
                unrouted=alt_stats.get('unrouted'),
                trace_length_mm=alt_stats.get('trace_length_mm'),
                timed_out=alt_timed_out,
            )
        else:
            budget_tracker.record(
                'individual_with_length_tuning',
                real_violations=None,
                unrouted=None,
                trace_length_mm=None,
                timed_out=alt_timed_out,
            )
        if alt_rep.exists() and alt_ses.exists() and alt_rc==0:
            def objective(stats,spacing):return (spacing['real_count'],stats.get('unrouted',999),stats.get('trace_length_mm',float('inf')))
            if objective(alt_stats,alt_spacing)<objective(fr_stats,spacing):
                shutil.copyfile(fr_ses,outdir/'board_fastroute_coupled.ses');shutil.copyfile(fr_rep_path,outdir/'fastroute_coupled_report.json')
                shutil.copyfile(alt_ses,fr_ses);shutil.copyfile(alt_rep,fr_rep_path)
                fr_report,fr_stats,spacing,fr_rc,fr_ok=alt_report,alt_stats,alt_spacing,alt_rc,True
                route_mode='individual_with_length_tuning'
    fr_ses_info = parse_ses(fr_ses) if fr_ok else {"routed_nets": 0, "via_count": 0, "total_wirelength_mm": 0.0, "layers_used": []}
    fr_bench = RoutingBenchmark(
        engine="fastroute_v0.1.14",
        board_name=spec["project_name"],
        success=fr_ok and fr_stats.get("unrouted", 1) == 0 and spacing['real_count']==0,
        runtime_ms=fr_ms,
        total_nets=int(fr_stats.get("nets", fr_ses_info["routed_nets"])),
        routed_nets=_fastroute_connectivity(fr_report)["routed_nets"] if fr_stats else fr_ses_info["routed_nets"],
        unrouted_nets=int(fr_stats.get("unrouted", 99)),
        via_count=int(fr_stats.get("vias", fr_ses_info["via_count"])),
        total_wirelength_mm=float(fr_stats.get("trace_length_mm", fr_ses_info["total_wirelength_mm"])),
        notes=f"rc={fr_rc}, raw_violations={fr_stats.get('violations', 'NA')}, real_violations={spacing['real_count']}, layers={fr_ses_info.get('layers_used')}",
    )

    # 2. Freerouting CLI v2.5.0
    free_dsn = outdir / "board_freerouting.dsn"
    board_to_dsn(
        board,
        free_dsn,
        netclasses=netclasses,
        net_to_class=net_to_class,
        board_bounds_mm=(0.0, 0.0, W, H),
        board_outline_mm=list(board_poly.exterior.coords),
        keepouts_mm=keepouts,
        skip_nets=skip_nets,
        override_net_pins=override_net_pins,
        routing_layers_by_class=routing_layers,
        protect_mechanical_holes=freerouting_jvm,
        safe_pin_references=freerouting_jvm,
    )
    free_ses = outdir / "board_freerouting.ses"
    t1 = time.perf_counter()
    free_rc = -1
    free_out = ""
    free_stdout=free_stderr=None
    free_timed_out=False
    free_executable = secondary_runtime.command if secondary_runtime else ("freerouting-cli",)
    free_cmd=[*free_executable, "-de", str(free_dsn), "-do", str(free_ses),
              "--gui.enabled=false", "--router.copperToEdgeClearanceUm=500",
              "--router.autorouter.max_passes=1", "--router.optimizer.enabled=false"]
    try:
        free_proc = subprocess.run(
            free_cmd,
            cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=60, check=False,
        )
        free_rc = free_proc.returncode
        free_out = (free_proc.stdout or "") + "\n" + (free_proc.stderr or "")
        free_stdout,free_stderr=free_proc.stdout,free_proc.stderr
    except subprocess.TimeoutExpired as exc:
        free_out = "timeout_60s"
        free_timed_out=True
        free_stdout,free_stderr=exc.stdout,exc.stderr
    free_ms = round((time.perf_counter() - t1) * 1000.0, 2)
    router_processes.append(save_router_log(outdir/'freerouting.log',free_cmd,free_rc,free_stdout,free_stderr,timed_out=free_timed_out))
    save_json(outdir/'router_processes.json',router_processes)
    free_ses_info = {"routed_nets": 0, "via_count": 0, "total_wirelength_mm": 0.0, "layers_used": []}
    free_unr = fr_bench.total_nets
    free_success = False
    free_notes = "timeout_60s" if free_timed_out else f"rc={free_rc}, max_passes=1"
    secondary_comparison = None
    if secondary_runtime:
        from cloud_pcb.general_solver.freerouting_comparison import completed_session
        from cloud_pcb.verify_gate.gerber_drc import audit_general_board
        secondary_comparison = {"runtime": secondary_runtime.provenance, "status": "failed"}
        try:
            free_ses_info, router_counts = completed_session(
                free_ses, free_rc, free_out, {n.name for n in board.nets if n.name}
            )
        except (ValueError, OSError, IndexError) as exc:
            free_notes = str(exc)
            secondary_comparison["error"] = free_notes
        else:
            comparison_board = Board.from_file(str(unrouted_path))
            comparison_board, _ = merge_ses_into_board(comparison_board, free_ses)
            comparison_islands = power_islands(comparison_board, board_poly, spec, keepouts)
            _build_4layer_pours_and_stitching(
                comparison_board, board_poly, keepouts=keepouts, islands=comparison_islands
            )
            secondary_audit = audit_general_board(comparison_board, spec, placed, keepouts)
            disallowed_tracks = [
                {"net": segment["net"], "layer": segment["layer"]}
                for segment in free_ses_info["segments"]
                if segment["layer"] not in routing_layers.get(
                    net_to_class.get(segment["net"], "DEFAULT"), ("F.Cu", "In2.Cu", "B.Cu")
                )
            ]
            free_unr = len(secondary_audit["lvs_opens"])
            free_success = (
                not any(router_counts.values()) and secondary_audit["passed"] and not disallowed_tracks
            )
            free_notes = "LVS open-network count after pours; router counts and layer checks reported separately"
            secondary_comparison.update(
                status="completed", **router_counts, independent_4layer=secondary_audit,
                disallowed_track_count=len(disallowed_tracks),
                disallowed_net_layers=sorted({(t["net"], t["layer"]) for t in disallowed_tracks}),
            )
        save_json(outdir / "freerouting_comparison.json", secondary_comparison)
    else:
        free_ok = free_rc == 0 and free_ses.exists()
        if free_ok:
            free_ses_info = parse_ses(free_ses)
        free_unr = max(0, fr_bench.total_nets - free_ses_info["routed_nets"])
        for line in free_out.splitlines():
            if "final score:" in line and "unrouted" in line:
                match = re.search(r"\((\d+)\s+unrouted", line)
                if match:
                    free_unr = max(free_unr, int(match.group(1)))
        free_success = free_ok and free_unr == 0
    free_bench = RoutingBenchmark(
        engine="freerouting_jvm_v2.5.0" if secondary_runtime else "freerouting_cli_v2.5.0",
        board_name=spec["project_name"],
        success=free_success,
        runtime_ms=free_ms,
        total_nets=fr_bench.total_nets,
        routed_nets=free_ses_info["routed_nets"],
        unrouted_nets=free_unr,
        via_count=free_ses_info["via_count"],
        total_wirelength_mm=free_ses_info["total_wirelength_mm"],
        notes=free_notes,
    )

    chosen_ses = fr_ses if fr_ok else (free_ses if secondary_runtime is None else None)
    routed_board = Board.from_file(str(unrouted_path))
    if chosen_ses is not None and chosen_ses.exists():
        routed_board, _ = merge_ses_into_board(routed_board, chosen_ses)

    from cloud_pcb.verify_gate.gerber_drc import audit_general_board
    direct_evidence = None
    repairs = []
    if direct_repair:
        from cloud_pcb.general_solver.direct_repair import propose_direct_repairs
        from cloud_pcb.general_solver.direct_repair_replay import replay_fixed_wires
        direct_evidence = {"status": "no_eligible_link"}
        if fr_ok and fr_stats.get("unrouted", 0):
            repairs = propose_direct_repairs(
                routed_board, board_poly, keepouts, netclasses, net_to_class, routing_layers, fr_report,
                allow_power_classes=dense_escape_repair,
                plane_ground_net=fanout_stats.get("selected_ground_net") if dense_escape_repair else None,
            )
    if repairs:
        from copy import deepcopy
        candidate_board = deepcopy(routed_board)
    islands=power_islands(routed_board,board_poly,spec,keepouts)
    pours, pour_stats = _build_4layer_pours_and_stitching(routed_board, board_poly,keepouts=keepouts,islands=islands)
    if repairs:
        replay_start = time.perf_counter()
        direct_evidence["proposals"] = [asdict(repair) for repair in repairs]
        try:
            validated_report = replay_fixed_wires(
                dsn_path, fr_ses, fr_report, repairs, alt_cmd if route_mode == 'individual_with_length_tuning' else fr_cmd,
                PROJECT_ROOT, outdir, router_processes
            )
            validated_spacing = classify_router_violations(validated_report, spec)
            if validated_spacing['real_count'] > spacing['real_count']:
                raise ValueError("Replay increased the real spacing violation count")
            numbers = {net.name: net.number for net in board.nets}
            for repair in repairs:
                candidate_board.traceItems.append(Segment(
                    start=Position(X=repair.start_xy[0], Y=repair.start_xy[1]),
                    end=Position(X=repair.end_xy[0], Y=repair.end_xy[1]),
                    width=repair.width_mm, layer=repair.layer, net=numbers[repair.net],
                    tstamp=str(uuid.uuid4()),
                ))
            candidate_islands = power_islands(candidate_board, board_poly, spec, keepouts)
            candidate_pours, candidate_stats = _build_4layer_pours_and_stitching(
                candidate_board, board_poly, keepouts=keepouts, islands=candidate_islands,
            )
            before = audit_general_board(routed_board, spec, placed, keepouts)
            after = audit_general_board(candidate_board, spec, placed, keepouts)
            if not _direct_repair_lvs_improved(before, after, allow_partial_islands=dense_escape_repair):
                raise ValueError("Independent four-layer audit did not confirm a safe LVS gain")
        except (OSError, ValueError, KeyError, IndexError) as exc:
            direct_evidence.update(status="rejected", error=str(exc))
        else:
            routed_board, pours, pour_stats = candidate_board, candidate_pours, candidate_stats
            shutil.copyfile(fr_rep_path, outdir / "fastroute_before_direct_repair_report.json")
            shutil.copyfile(outdir / "direct_repair_replay/fixed.json", fr_rep_path)
            direct_evidence.update(
                status="accepted", original_unrouted=fr_stats['unrouted'],
                verified_unrouted=validated_report['stats']['unrouted'],
                original_lvs_opens=len(before['lvs_opens']), verified_lvs_opens=len(after['lvs_opens']),
            )
            fr_report, fr_stats, spacing = validated_report, validated_report['stats'], validated_spacing
            fr_bench = replace(
                fr_bench, success=fr_stats['unrouted'] == 0 and spacing['real_count'] == 0,
                total_wirelength_mm=round(
                    fr_bench.total_wirelength_mm + sum(math.dist(r.start_xy, r.end_xy) for r in repairs), 4
                ),
                routed_nets=_fastroute_connectivity(fr_report)["routed_nets"], unrouted_nets=fr_stats['unrouted'],
                notes=fr_bench.notes + "; fixed trace verified by matched fastroute replay and layered LVS",
            )
        fr_bench = replace(fr_bench, runtime_ms=round(fr_bench.runtime_ms + 1000 * (time.perf_counter() - replay_start), 2))
        save_json(outdir/'router_processes.json', router_processes)

    gerbers = _export_blind_gerbers(routed_board, board_poly, pours, H, gerber_dir)
    copper_parser = StrictCopperParser(reuse=True)
    audit = _audit_blind_output(routed_board, board_poly, pours, gerber_dir, H, copper_parser=copper_parser)
    independent = audit_general_board(routed_board, spec, placed, keepouts)

    dense_escape_evidence = None
    if dense_escape_repair and budget_tracker.should_stop():
        dense_escape_evidence = {"status": "skipped_early_stop", "reason": budget_tracker.early_stop_reason}
        save_json(outdir / "dense_escape.json", dense_escape_evidence)
    elif dense_escape_repair and (not fr_ok or fr_stats.get("unrouted", 0) > 0 or len(independent["lvs_opens"]) > 0 or spacing["real_count"] > 0):
        cand = _run_dense_escape_candidate(
            spec, placed, board_poly, corridors, pairs_lines, pairs_path, outdir, router_processes,
            guard_holes=guard_holes,
            budget_tracker=budget_tracker,
            retry_timeout_scale=retry_timeout_scale,
            router_cache_dir=cache_dir,
            cache_events=cache_events,
        )
        route_candidates.extend(cand.get("candidates_log", []))
        save_json(outdir / "router_processes.json", router_processes)
        if not cand.get("ok"):
            dense_escape_evidence = {"status": "failed", "error": cand.get("error")}
        else:
            def _edge_deficit(margins: dict[str, float]) -> float:
                if len(margins) < 4:
                    return 0.50
                return max((max(0.0, 0.50 - float(v)) for v in margins.values()), default=0.0)

            def _rf_fail_count(ind_audit: dict[str, Any]) -> int:
                return sum(1 for item in ind_audit.get("rf_keepout", []) if not item.get("passed"))

            inc_key = (
                int(spacing["real_count"]),
                len(independent["lvs_opens"]),
                _open_island_excess(independent["lvs_opens"]),
                int(fr_stats.get("unrouted", 999)) if fr_ok else 999,
            )
            cand_ind = cand["independent"]
            cand_aud = cand["audit"]
            cand_key = (
                int(cand["spacing"]["real_count"]),
                len(cand_ind["lvs_opens"]),
                _open_island_excess(cand_ind["lvs_opens"]),
                int(cand["fr_stats"].get("unrouted", 999)),
            )
            inc_fill_def = max(0.0, 0.85 - float(pour_stats["fill_ratio"]))
            cand_fill_def = max(0.0, 0.85 - float(cand["pour_stats"]["fill_ratio"]))
            non_regressing = (
                len(cand_ind["lvs_shorts"]) <= len(independent["lvs_shorts"])
                and len(cand_ind["via_in_pad_violations"]) <= len(independent["via_in_pad_violations"])
                and int(cand["spacing"]["real_count"]) <= int(spacing["real_count"])
                and _rf_fail_count(cand_ind) <= _rf_fail_count(independent)
                and int(cand_aud["annular_ring_violations"]) <= int(audit["annular_ring_violations"])
                and (not audit["pygerber_all_ok"] or bool(cand_aud["pygerber_all_ok"]))
                and float(cand_aud["silk_to_mask_overlap_mm2"]) <= float(audit["silk_to_mask_overlap_mm2"]) + 1e-8
                and _edge_deficit(cand_aud["copper_edge_margins_mm"]) <= _edge_deficit(audit["copper_edge_margins_mm"]) + 1e-8
                and cand_fill_def <= inc_fill_def + 1e-8
            )
            dense_escape_evidence = {
                "incumbent_key": list(inc_key),
                "candidate_key": list(cand_key),
                "incumbent_fill_ratio": pour_stats["fill_ratio"],
                "candidate_fill_ratio": cand["pour_stats"]["fill_ratio"],
                "non_regressing": non_regressing,
                "candidate_route_mode": cand["route_mode"],
                "candidate_direct_repair": cand["direct_evidence"],
                "candidate_exact_geometry": cand.get("exact_geometry_evidence"),
                "physical_ground_plane_used": bool(cand.get("physical_ground_plane_used")),
            }
            if non_regressing and cand_key < inc_key:
                board = cand["board"]
                routed_board = cand["routed_board"]
                pours = cand["pours"]
                pour_stats = cand["pour_stats"]
                keepouts = cand["keepouts"]
                fanout_stats = cand["fanout_stats"]
                netclasses = cand["netclasses"]
                net_to_class = cand["net_to_class"]
                no_neckdown = cand["no_neckdown"]
                fr_report = cand["fr_report"]
                fr_stats = cand["fr_stats"]
                spacing = cand["spacing"]
                fr_ok = True
                route_mode = cand["route_mode"]
                direct_evidence = cand["direct_evidence"]
                shutil.copyfile(cand["unrouted_path"], unrouted_path)
                shutil.copyfile(cand["dsn_path"], dsn_path)
                shutil.copyfile(cand["ses_path"], fr_ses)
                shutil.copyfile(cand["rep_path"], fr_rep_path)
                deg45_rep = cand["cand_dir"] / "fastroute_45deg_report.json"
                if deg45_rep.exists():
                    shutil.copyfile(deg45_rep, outdir / "fastroute_45deg_report.json")
                cand_ses_info = parse_ses(fr_ses)
                fr_bench = RoutingBenchmark(
                    engine="fastroute_v0.1.14",
                    board_name=spec["project_name"],
                    success=fr_stats.get("unrouted", 1) == 0 and spacing["real_count"] == 0,
                    runtime_ms=round(fr_bench.runtime_ms + cand["runtime_ms"], 2),
                    total_nets=int(fr_stats.get("nets", cand_ses_info["routed_nets"])),
                    routed_nets=_fastroute_connectivity(fr_report)["routed_nets"] if fr_stats else cand_ses_info["routed_nets"],
                    unrouted_nets=int(fr_stats.get("unrouted", 99)),
                    via_count=int(fr_stats.get("vias", cand_ses_info["via_count"])),
                    total_wirelength_mm=round(float(fr_stats.get("trace_length_mm", cand_ses_info["total_wirelength_mm"])) + cand["extra_len"], 4),
                    notes=f"rc=0, raw_violations={fr_stats.get('violations', 'NA')}, real_violations={spacing['real_count']}, layers={cand_ses_info.get('layers_used')}; dense_escape_repair candidate accepted",
                )
                gerbers = _export_blind_gerbers(routed_board, board_poly, pours, H, gerber_dir)
                audit = _audit_blind_output(routed_board, board_poly, pours, gerber_dir, H, copper_parser=copper_parser)
                independent = audit_general_board(routed_board, spec, placed, keepouts)
                dense_escape_evidence["status"] = "accepted"
            else:
                fr_bench = replace(fr_bench, runtime_ms=round(fr_bench.runtime_ms + cand["runtime_ms"], 2))
                dense_escape_evidence["status"] = "rejected"
        save_json(outdir / "dense_escape.json", dense_escape_evidence)

    if direct_evidence is not None:
        save_json(outdir / "direct_repair.json", direct_evidence)
    routed_pcb = outdir / "routed.kicad_pcb"
    routed_board.to_file(str(routed_pcb))
    audit['track_widths'] = audit_trace_width_file(routed_pcb, MINIMUM_TRACK_WIDTH_MM)
    audit['fabrication_lands'] = audit_fabrication_lands(routed_pcb, gerber_dir, y_flip_mm=H, copper_parser=copper_parser)

    from cloud_pcb.general_solver.assembly import export_assembly
    # Two-step #68 prep: emit both nominal (uncut) and drilled=True (post-NPTH-cut) opens,
    # keeping Epoch v1 nominal lvs_opens for serialized_electrical claim-vs-claim parity.
    audit['legacy_projected_lvs_opens']=audit['lvs_opens']
    audit['lvs_opens']=independent['lvs_opens']; audit['lvs_shorts']=independent['lvs_shorts']
    independent_report = dict(independent, nominal_lvs_opens=independent['lvs_opens'])
    try:
        drilled_audit = audit_general_board(routed_board, spec, placed, keepouts, drilled=True)
        independent_report['drilled_lvs_opens'] = drilled_audit['lvs_opens']
        independent_report['drilled_lvs_open_locations'] = drilled_audit['lvs_open_locations']
        audit['drilled_lvs_opens'] = drilled_audit['lvs_opens']
        audit['drilled_lvs_status'] = 'MEASURED'
    except (ValueError, KeyError) as exc:
        independent_report['drilled_lvs_opens'] = None
        audit['drilled_lvs_opens'] = None
        audit['drilled_lvs_status'] = 'UNKNOWN'
        audit['drilled_lvs_error'] = str(exc)
    audit['independent_4layer']=independent_report
    assembly=export_assembly(routed_board,spec,placed,outdir)
    rf_unknown=rf_keepouts(spec,placed)[1]
    hard_gates={
        'unrouted_zero':fr_ok and fr_stats.get('unrouted')==0,
        'router_spacing_zero':fr_ok and spacing['real_count']==0,
        'independent_lvs_opens_zero':not independent['lvs_opens'],
        'independent_lvs_shorts_zero':not independent['lvs_shorts'],
        'nonthermal_via_in_pad_zero':not independent['via_in_pad_violations'],
        TRACK_WIDTH_GATE:audit['track_widths']['passed'],
        PLATED_LANDS_GATE:audit['fabrication_lands']['passed'],
        'gerber_all_parsed':audit['pygerber_all_ok'],
        'annular_ring_ge_010':audit['min_annular_ring_mm'] is not None and audit['min_annular_ring_mm']>=.10 and audit['annular_ring_violations']==0,
        'silk_overlap_zero':audit['silk_to_mask_overlap_mm2']==0,
        'copper_edge_ge_050':all(d>=.50-1e-4 for d in audit['copper_edge_margins_mm'].values()) and len(audit['copper_edge_margins_mm'])==4,
        'rf_all_four_layers_clear':not rf_unknown and all(k['passed'] for k in independent['rf_keepout']),
        'mechanical_zero_with_verified_envelopes':independent['mechanical']['passed'],
    }

    summary = {
        "project_name": spec["project_name"],
        "electrical_derivations": electrical_derivations,
        "power_routing_intent": {
            net: dict(class_name=cls, target_width_mm=netclasses[cls].trace_width_mm,
                      routing_scope=next((r.get('routing_scope', 'board_distribution') for r in spec.get('design_requirements', {}).get('power_rails', []) if r['net'] == net), 'board_distribution'),
                      current_verified=any(r['net'] == net and (r.get('max_current_a') is not None or r.get('current_a') is not None) for r in spec.get('design_requirements', {}).get('power_rails', [])))
            for net, cls in net_to_class.items() if cls.startswith('POWER')
        },
        "repo_url": spec["repo_url"],
        "commit_sha": spec["commit_sha"],
        "total_runtime_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
        "placement_meta": place_meta,
        "placed_positions": placed,
        "gnd_fanout_stats": fanout_stats,
        "bakeoff": [fr_bench, free_bench],
        "gnd_pour_stats": pour_stats,
        "gerber_files": gerbers,
        "audit": audit,
        "hard_gates": hard_gates,
        "hard_gates_passed": all(hard_gates.values()),
        "router_spacing": spacing,
        "fastroute_connectivity": _fastroute_connectivity(fr_report),
        "routing_mode": route_mode,
        "router_processes": router_processes,
        "freerouting_comparison": secondary_comparison,
        "direct_repair": direct_evidence,
        "dense_escape": dense_escape_evidence,
        "routing_candidates": route_candidates,
        "early_stop_reason": budget_tracker.early_stop_reason,
        "full_width_at_pin_diff_classes": no_neckdown,
        "keepouts": keepouts,
        "rf_unresolved": rf_unknown,
        "power_width_distribution_mm": width_distribution(routed_board,{n for n,c in net_to_class.items() if c.startswith('POWER')}),
        "assembly": assembly,
    }
    if cache_dir is not None:
        summary["router_cache"] = {
            "dir": str(cache_dir),
            "hits": sum(1 for ev in cache_events if ev.get("status") == "hit"),
            "misses": sum(1 for ev in cache_events if ev.get("status") != "hit"),
            "events": cache_events,
        }
    save_json(outdir / "blind_run_report.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run board-agnostic blind PCB solver")
    parser.add_argument("--spec", type=Path, default=DEFAULT_BLIND_SPEC)
    parser.add_argument("--outdir", type=Path, default=DEFAULT_OUTDIR)
    parser.add_argument("--derive-power", action="store_true", help="Evaluate evidence-based supply inference as an experimental variant")
    parser.add_argument("--scoped-power", action="store_true", help="Experimental single-IC supply scope; implies supply inference")
    parser.add_argument("--octagonal-fanout", action="store_true", help="Use circumscribed via guards with unchanged circular protection radius")
    parser.add_argument("--value-normalize", action="store_true", help="Topology-only case-insensitive equivalence for value spellings that this spec itself uses inconsistently; raw values stay untouched")
    parser.add_argument("--freerouting-jvm", action="store_true", help="Compare the pinned Freerouting JVM release with independent copper validation")
    parser.add_argument("--direct-repair", action="store_true", help="Experimentally complete verified direct links between same-footprint through-hole pins")
    parser.add_argument("--placement-recovery", action="store_true", help="Retry exhausted placement with deterministic constrained packing")
    parser.add_argument("--two-sided-recovery", action="store_true", help="After ordinary placement fails, attempt typed two-sided occupancy recovery")
    parser.add_argument("--guard-holes", action="store_true", help="Use four-layer drill envelopes")
    parser.add_argument("--dense-escape-repair", action="store_true", help="Enable safe primary DSN pin quoting, touching-pad/EPAD ground propagation, generalized direct repair, and unrouted-incumbent dense-escape candidate")
    parser.add_argument("--fastroute-stagnation-limit", type=int, default=None, help="Opt-in: stop futile FastRoute retries after primary+first-alternate timeout or N non-improving candidates")
    parser.add_argument("--fastroute-retry-timeout-scale", type=float, default=1.0, help="Opt-in: scale retry FastRoute timeouts in (0, 1] (default 1.0 preserves timeouts)")
    parser.add_argument("--router-cache-dir", type=Path, default=None, help="Opt-in: directory for content-addressed FastRoute .ses/report cache")
    args = parser.parse_args()
    res = run_blind_solver(args.spec, args.outdir, derive_power=args.derive_power, scoped_power=args.scoped_power,octagonal_fanout=args.octagonal_fanout, value_normalize=args.value_normalize, freerouting_jvm=args.freerouting_jvm, direct_repair=args.direct_repair, placement_recovery=args.placement_recovery, two_sided_recovery=args.two_sided_recovery, dense_escape_repair=args.dense_escape_repair, guard_holes=args.guard_holes, fastroute_stagnation_limit=args.fastroute_stagnation_limit, fastroute_retry_timeout_scale=args.fastroute_retry_timeout_scale, router_cache_dir=args.router_cache_dir)
    print(json.dumps({
        "project": res["project_name"],
        "total_placed": res["placement_meta"]["total_placed"],
        "gnd_fanout_stats": res["gnd_fanout_stats"],
        "bakeoff": [
            {k: getattr(b, k) for k in ("engine", "success", "routed_nets", "total_nets", "unrouted_nets", "via_count", "total_wirelength_mm", "runtime_ms", "notes")}
            for b in res["bakeoff"]
        ],
        "gnd_pour_stats": res["gnd_pour_stats"],
        "audit": res["audit"],
    }, indent=2))
