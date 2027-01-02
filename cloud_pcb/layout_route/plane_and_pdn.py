"""Generic inner-plane pour, pure-LPD thermal relief, KiCad 8/9/10 zone serializer,
keyhole polygon bridging, PDN stitching-via placement, courtyard overlap, and
LVS/clearance self-checks.

Board-agnostic module (UP-010): zero hardcoded refdes, net names, or board dimensions.
"""

from __future__ import annotations

import math
import re
import uuid
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Mapping, Sequence

from gerbonara.apertures import CircleAperture, RectangleAperture
from gerbonara.graphic_objects import Flash, Line, Region
from gerbonara.utils import MM
from kiutils.board import Board
from kiutils.footprint import Footprint, Pad
from kiutils.items.brditems import Segment, Via
from kiutils.items.common import Coordinate, Position
from kiutils.items.fpitems import FpRect
from kiutils.items.zones import FillSettings, Zone, ZonePolygon
from shapely import affinity
from shapely.geometry import LineString as ShpLineString
from shapely.geometry import Point as ShpPoint
from shapely.geometry import Polygon as ShpPolygon
from shapely.ops import unary_union


def derive_board_bbox(board: Board) -> tuple[float, float, float, float]:
    """Derive ``(xmin, ymin, xmax, ymax)`` from ``Edge.Cuts`` graphic items.

    Falls back to footprint pad/courtyard bounds if no ``Edge.Cuts`` items exist.
    """
    xs: list[float] = []
    ys: list[float] = []
    for gi in getattr(board, "graphicItems", ()):
        if getattr(gi, "layer", None) != "Edge.Cuts":
            continue
        start = getattr(gi, "start", None)
        end = getattr(gi, "end", None)
        if start is not None:
            xs.append(float(start.X))
            ys.append(float(start.Y))
        if end is not None:
            xs.append(float(end.X))
            ys.append(float(end.Y))
        center = getattr(gi, "center", None)
        if center is not None and end is not None:
            cx, cy = float(center.X), float(center.Y)
            r = math.hypot(float(end.X) - cx, float(end.Y) - cy)
            xs.extend((cx - r, cx + r))
            ys.extend((cy - r, cy + r))
        mid = getattr(gi, "mid", None)
        if mid is not None:
            xs.append(float(mid.X))
            ys.append(float(mid.Y))
        pts = getattr(gi, "coords", None) or getattr(gi, "pts", None) or ()
        for pt in pts:
            xs.append(float(pt.X))
            ys.append(float(pt.Y))
    if xs and ys:
        xmin, xmax = min(xs), max(xs)
        ymin, ymax = min(ys), max(ys)
        if xmax > xmin and ymax > ymin:
            return (xmin, ymin, xmax, ymax)

    for fp in getattr(board, "footprints", ()):
        fx, fy = float(fp.position.X), float(fp.position.Y)
        for gi in getattr(fp, "graphicItems", ()):
            if isinstance(gi, FpRect) and gi.layer == "F.CrtYd":
                xs.extend((fx + float(gi.start.X), fx + float(gi.end.X)))
                ys.extend((fy + float(gi.start.Y), fy + float(gi.end.Y)))
        for pad in getattr(fp, "pads", ()):
            px, py = fx + float(pad.position.X), fy + float(pad.position.Y)
            hw, hh = float(pad.size.X) / 2.0, float(pad.size.Y) / 2.0
            xs.extend((px - hw, px + hw))
            ys.extend((py - hh, py + hh))
    if xs and ys:
        return (min(xs), min(ys), max(xs), max(ys))
    raise ValueError("Cannot derive board_bbox: no Edge.Cuts geometry or footprints found")


def pad_world_geom(fp: Footprint, pad: Pad) -> tuple[float, float, Any]:
    """Return ``(world_x, world_y, shapely_geom)`` for a footprint pad."""
    px = float(fp.position.X) + float(pad.position.X)
    py = float(fp.position.Y) + float(pad.position.Y)
    pw, ph = float(pad.size.X), float(pad.size.Y)
    if pad.shape == "circle":
        return px, py, ShpPoint(px, py).buffer(pw / 2.0, resolution=20)
    if pad.shape == "oval":
        if pw >= ph:
            r = ph / 2.0
            dx = max(0.0, pw / 2.0 - r)
            geom = ShpLineString([(px - dx, py), (px + dx, py)]).buffer(r, resolution=16)
        else:
            r = pw / 2.0
            dy = max(0.0, ph / 2.0 - r)
            geom = ShpLineString([(px, py - dy), (px, py + dy)]).buffer(r, resolution=16)
    else:
        geom = ShpPolygon([
            (px - pw / 2.0, py - ph / 2.0),
            (px + pw / 2.0, py - ph / 2.0),
            (px + pw / 2.0, py + ph / 2.0),
            (px - pw / 2.0, py + ph / 2.0),
        ])
    rot_deg = float(getattr(pad.position, "angle", 0.0) or 0.0)
    if abs(rot_deg) > 1e-6:
        geom = affinity.rotate(geom, rot_deg, origin=(px, py))
    return px, py, geom


def check_courtyard_overlaps(
    board: Board,
    *,
    board_bbox: tuple[float, float, float, float] | None = None,
    allowed_overhang_mm: Mapping[str, float | tuple[float, float, float, float]] | None = None,
) -> list[str]:
    """Verify zero courtyard overlaps and all footprints inside ``board_bbox``.

    ``allowed_overhang_mm`` maps a reference designator to either a single float
    (allowed min-X overhang, e.g. for an edge-mounted receptacle) or a 4-tuple
    ``(left, top, right, bottom)`` of positive overhang allowances in mm.
    """
    xmin, ymin, xmax, ymax = board_bbox if board_bbox is not None else derive_board_bbox(board)
    overhang = allowed_overhang_mm or {}
    boxes: list[tuple[str, ShpPolygon]] = []
    issues: list[str] = []
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        fx, fy = float(fp.position.X), float(fp.position.Y)
        cy = next((g for g in fp.graphicItems if isinstance(g, FpRect) and g.layer == "F.CrtYd"), None)
        if cy is None:
            continue
        x0, y0 = fx + float(cy.start.X), fy + float(cy.start.Y)
        x1, y1 = fx + float(cy.end.X), fy + float(cy.end.Y)
        if x0 > x1:
            x0, x1 = x1, x0
        if y0 > y1:
            y0, y1 = y1, y0
        ov = overhang.get(ref, 0.0)
        if isinstance(ov, (tuple, list)):
            ov_l, ov_t, ov_r, ov_b = (float(ov[0]), float(ov[1]), float(ov[2]), float(ov[3]))
        else:
            ov_l, ov_t, ov_r, ov_b = float(ov), 0.0, 0.0, 0.0
        if x0 < xmin - ov_l or y0 < ymin - ov_t or x1 > xmax + ov_r or y1 > ymax + ov_b:
            issues.append(f"OOB: {ref} ({x0:.2f},{y0:.2f})-({x1:.2f},{y1:.2f})")
        boxes.append((ref, ShpPolygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])))
    for i in range(len(boxes)):
        ra, pa = boxes[i]
        for j in range(i + 1, len(boxes)):
            rb, pb = boxes[j]
            inter = pa.intersection(pb)
            if inter.area > 1e-4:
                issues.append(f"OVERLAP: {ra} <-> {rb} ({inter.area:.2f} mm^2)")
    return issues


def _default_perimeter_points(
    board_bbox: tuple[float, float, float, float],
    edge_pullback_mm: float,
    spacing_mm: float = 16.0,
) -> list[tuple[float, float]]:
    """Generate evenly spaced perimeter stitching candidates inset from ``board_bbox``."""
    xmin, ymin, xmax, ymax = board_bbox
    inset = edge_pullback_mm + 1.5
    x0, y0, x1, y1 = xmin + inset, ymin + inset, xmax - inset, ymax - inset
    if x1 <= x0 or y1 <= y0:
        return []
    pts: list[tuple[float, float]] = []
    nx = max(2, int(round((x1 - x0) / spacing_mm)))
    ny = max(2, int(round((y1 - y0) / spacing_mm)))
    for i in range(1, nx):
        x = round(x0 + (x1 - x0) * (i / nx), 2)
        pts.append((x, round(y0, 2)))
        pts.append((x, round(y1, 2)))
    for j in range(1, ny):
        y = round(y0 + (y1 - y0) * (j / ny), 2)
        pts.append((round(x0, 2), y))
        pts.append((round(x1, 2), y))
    return pts


def add_pdn_stitching_vias(
    board: Board,
    *,
    plane_nets: Sequence[str] = ("GND", "3V3"),
    board_bbox: tuple[float, float, float, float] | None = None,
    edge_pullback_mm: float = 0.50,
    via_drill_mm: float = 0.30,
    via_pad_mm: float = 0.56,
    min_clearance_mm: float = 0.17,
    max_pad_dist_mm: float = 2.4,
    add_perimeter_ring: bool = True,
    perimeter_net: str = "GND",
    perimeter_pts: Sequence[tuple[float, float]] | None = None,
    perimeter_spacing_mm: float = 16.0,
    dual_via_refs: set[tuple[str, str]] | None = None,
    axial_fanout_refs: Sequence[str] | None = None,
    axial_fanout_min_smd_pads: int = 16,
    net_stub_widths_mm: Mapping[str, float] | None = None,
    default_stub_width_mm: float = 0.25,
    smd_pad_gap_mm: float = 0.08,
    npth_keepout_margin_mm: float = 0.55,
    default_npth_drill_mm: float = 3.2,
    radii_mm: Sequence[float] = (1.05, 1.25, 1.55, 1.85, 2.20, 2.60, 3.00, 3.50, 4.10),
    angles_deg: Sequence[float] = (
        0, 90, 180, 270, 45, 135, 225, 315,
        22.5, 67.5, 112.5, 157.5, 202.5, 247.5, 292.5, 337.5,
    ),
) -> dict[str, Any]:
    """Place DRC-clean stitching vias and short F.Cu stubs beside SMD pads on ``plane_nets``."""
    xmin, ymin, xmax, ymax = board_bbox if board_bbox is not None else derive_board_bbox(board)
    net_num_by_name = {n.name: n.number for n in board.nets if n.name}
    net_name_by_num = {n.number: n.name for n in board.nets if n.name}
    via_r = via_pad_mm / 2.0
    plane_net_list = [n for n in plane_nets if n in net_num_by_name]
    dual_set = dual_via_refs or set()
    stub_widths = dict(net_stub_widths_mm or {})

    obs_f: list[tuple[str, Any]] = []
    obs_b: list[tuple[str, Any]] = []
    npth_obs: list[Any] = []
    plane_smd_pads: dict[str, list[tuple[str, str, float, float, float, float]]] = {n: [] for n in plane_net_list}
    ties: dict[str, list[tuple[float, float]]] = {n: [] for n in plane_net_list}
    all_smd_pad_geoms: list[Any] = []

    auto_axial_refs: set[str] = set()
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        smd_count = 0
        for pad in fp.pads:
            px, py, g = pad_world_geom(fp, pad)
            if pad.type == "np_thru_hole":
                d = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else default_npth_drill_mm
                npth_obs.append(ShpPoint(px, py).buffer(d / 2.0 + npth_keepout_margin_mm, resolution=20))
                continue
            nn = pad.net.name if (pad.net and pad.net.name) else ""
            if pad.type == "thru_hole":
                obs_f.append((nn, g))
                obs_b.append((nn, g))
                if nn in ties:
                    ties[nn].append((px, py))
            else:
                smd_count += 1
                obs_f.append((nn, g))
                all_smd_pad_geoms.append(g)
                if nn in plane_smd_pads:
                    plane_smd_pads[nn].append((ref, str(pad.number), px, py, float(pad.size.X), float(pad.size.Y)))
        if smd_count >= axial_fanout_min_smd_pads:
            auto_axial_refs.add(ref)

    fanout_ref_set = set(axial_fanout_refs) if axial_fanout_refs is not None else auto_axial_refs

    for it in board.traceItems:
        if isinstance(it, Via):
            nn = net_name_by_num.get(int(it.net), "")
            g = ShpPoint(float(it.position.X), float(it.position.Y)).buffer(float(it.size) / 2.0, resolution=16)
            obs_f.append((nn, g))
            obs_b.append((nn, g))
            if nn in ties:
                ties[nn].append((float(it.position.X), float(it.position.Y)))
        elif isinstance(it, Segment):
            nn = net_name_by_num.get(int(it.net), "")
            g = ShpLineString([
                (float(it.start.X), float(it.start.Y)),
                (float(it.end.X), float(it.end.Y)),
            ]).buffer(float(it.width) / 2.0)
            if it.layer == "F.Cu":
                obs_f.append((nn, g))
            elif it.layer == "B.Cu":
                obs_b.append((nn, g))

    def _clears_all_smd_pads(vg: Any) -> bool:
        return not any(vg.distance(spg) < smd_pad_gap_mm for spg in all_smd_pad_geoms)

    def _is_clear(vx: float, vy: float, px: float, py: float, nname: str, stub_w: float) -> bool:
        if vx < xmin + edge_pullback_mm + via_r + 0.05 or vx > xmax - edge_pullback_mm - via_r - 0.05:
            return False
        if vy < ymin + edge_pullback_mm + via_r + 0.05 or vy > ymax - edge_pullback_mm - via_r - 0.05:
            return False
        vg = ShpPoint(vx, vy).buffer(via_r, resolution=14)
        if not _clears_all_smd_pads(vg):
            return False
        sg = ShpLineString([(px, py), (vx, vy)]).buffer(stub_w / 2.0)
        for ng in npth_obs:
            if vg.intersects(ng) or sg.intersects(ng):
                return False
        for on, og in obs_f:
            if on == nname:
                continue
            if vg.distance(og) < min_clearance_mm or sg.distance(og) < min_clearance_mm:
                return False
        for on, og in obs_b:
            if on == nname:
                continue
            if vg.distance(og) < min_clearance_mm:
                return False
        return True

    def _place_via(vx: float, vy: float, px: float, py: float, nname: str, stub_w: float) -> None:
        nn = net_num_by_name[nname]
        board.traceItems.append(
            Via(
                position=Position(X=round(vx, 3), Y=round(vy, 3)),
                size=via_pad_mm,
                drill=via_drill_mm,
                layers=["F.Cu", "B.Cu"],
                net=nn,
                tstamp=str(uuid.uuid4()),
            )
        )
        if math.hypot(vx - px, vy - py) > 0.05:
            board.traceItems.append(
                Segment(
                    start=Position(X=round(px, 3), Y=round(py, 3)),
                    end=Position(X=round(vx, 3), Y=round(vy, 3)),
                    width=stub_w,
                    layer="F.Cu",
                    net=nn,
                    tstamp=str(uuid.uuid4()),
                )
            )
        vg = ShpPoint(vx, vy).buffer(via_r, resolution=14)
        sg = ShpLineString([(px, py), (vx, vy)]).buffer(stub_w / 2.0)
        obs_f.append((nname, vg))
        obs_f.append((nname, sg))
        obs_b.append((nname, vg))
        ties[nname].append((vx, vy))

    added_by_net: dict[str, int] = {n: 0 for n in plane_net_list}
    failed_pads: list[str] = []

    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        if ref not in fanout_ref_set:
            continue
        cx_fp, cy_fp = float(fp.position.X), float(fp.position.Y)
        for nname in plane_net_list:
            for pad_ref, _pnum, px, py, _pw, _ph in plane_smd_pads[nname]:
                if pad_ref != ref:
                    continue
                dx_u, dy_u = px - cx_fp, py - cy_fp
                if abs(dx_u) > abs(dy_u):
                    step_x, step_y = (-1.0 if dx_u > 0 else 1.0), 0.0
                    perp_x, perp_y = 0.0, 1.0
                else:
                    step_x, step_y = 0.0, (-1.0 if dy_u > 0 else 1.0)
                    perp_x, perp_y = 1.0, 0.0
                placed_axial = False
                for r in (1.45, 1.75, 2.05, 2.35, 2.65, 3.00, 3.35, 3.70, -1.45, -1.75, -2.05):
                    vx, vy = px + step_x * r, py + step_y * r
                    if any(math.hypot(vx - tx, vy - ty) < 0.72 for tx, ty in ties[nname]):
                        continue
                    vg = ShpPoint(vx, vy).buffer(via_r, resolution=14)
                    if not _clears_all_smd_pads(vg):
                        continue
                    sg = ShpLineString([(px, py), (vx, vy)]).buffer(0.10)
                    if any(on != nname and (vg.distance(og) < 0.15 or sg.distance(og) < 0.145) for on, og in obs_f):
                        continue
                    if any(on != nname and vg.distance(og) < 0.15 for on, og in obs_b):
                        continue
                    _place_via(vx, vy, px, py, nname, 0.20)
                    added_by_net[nname] += 1
                    placed_axial = True
                    break
                if not placed_axial:
                    mid_x, mid_y = px + step_x * 1.45, py + step_y * 1.45
                    for lat in (-1.2, 1.2, -0.8, 0.8, -1.6, 1.6, -2.0, 2.0):
                        vx, vy = mid_x + perp_x * lat, mid_y + perp_y * lat
                        if any(math.hypot(vx - tx, vy - ty) < 0.72 for tx, ty in ties[nname]):
                            continue
                        vg = ShpPoint(vx, vy).buffer(via_r, resolution=14)
                        if not _clears_all_smd_pads(vg):
                            continue
                        s1 = ShpLineString([(px, py), (mid_x, mid_y)]).buffer(0.10)
                        s2 = ShpLineString([(mid_x, mid_y), (vx, vy)]).buffer(0.10)
                        if any(
                            on != nname and (vg.distance(og) < 0.15 or s1.distance(og) < 0.145 or s2.distance(og) < 0.145)
                            for on, og in obs_f
                        ):
                            continue
                        if any(on != nname and vg.distance(og) < 0.15 for on, og in obs_b):
                            continue
                        nn = net_num_by_name[nname]
                        board.traceItems.append(
                            Segment(
                                start=Position(X=round(px, 3), Y=round(py, 3)),
                                end=Position(X=round(mid_x, 3), Y=round(mid_y, 3)),
                                width=0.20,
                                layer="F.Cu",
                                net=nn,
                                tstamp=str(uuid.uuid4()),
                            )
                        )
                        board.traceItems.append(
                            Segment(
                                start=Position(X=round(mid_x, 3), Y=round(mid_y, 3)),
                                end=Position(X=round(vx, 3), Y=round(vy, 3)),
                                width=0.20,
                                layer="F.Cu",
                                net=nn,
                                tstamp=str(uuid.uuid4()),
                            )
                        )
                        board.traceItems.append(
                            Via(
                                position=Position(X=round(vx, 3), Y=round(vy, 3)),
                                size=via_pad_mm,
                                drill=via_drill_mm,
                                layers=["F.Cu", "B.Cu"],
                                net=nn,
                                tstamp=str(uuid.uuid4()),
                            )
                        )
                        obs_f.extend([(nname, s1), (nname, s2), (nname, vg)])
                        obs_b.append((nname, vg))
                        ties[nname].append((vx, vy))
                        added_by_net[nname] += 1
                        break

    for nname in plane_net_list:
        stub_w = float(stub_widths.get(nname, default_stub_width_mm))
        for ref, pnum, px, py, _pw, _ph in plane_smd_pads[nname]:
            need = 2 if (ref, pnum) in dual_set else 1
            max_reuse = 2.10 if ref in fanout_ref_set else 1.50
            close_count = sum(1 for tx, ty in ties[nname] if math.hypot(px - tx, py - ty) <= max_reuse)
            placed_here = 0
            if close_count >= need:
                continue
            to_place = need - close_count
            pad_stub_w = 0.35 if (ref, pnum) in dual_set else stub_w
            for r in radii_mm:
                if placed_here >= to_place:
                    break
                for ang in angles_deg:
                    if placed_here >= to_place:
                        break
                    vx = px + r * math.cos(math.radians(ang))
                    vy = py + r * math.sin(math.radians(ang))
                    if any(math.hypot(vx - tx, vy - ty) < 0.78 for tx, ty in ties[nname]):
                        continue
                    if _is_clear(vx, vy, px, py, nname, pad_stub_w):
                        _place_via(vx, vy, px, py, nname, pad_stub_w)
                        added_by_net[nname] += 1
                        placed_here += 1
            if placed_here == 0 and close_count == 0:
                best_d = min(math.hypot(px - tx, py - ty) for tx, ty in ties[nname]) if ties[nname] else 999.0
                if best_d > max_pad_dist_mm:
                    existing_segs = [
                        it for it in board.traceItems
                        if isinstance(it, Segment) and net_name_by_num.get(int(it.net), "") == nname
                    ]
                    cands: list[tuple[float, float, float]] = []
                    for seg in existing_segs:
                        sx1, sy1, sx2, sy2 = float(seg.start.X), float(seg.start.Y), float(seg.end.X), float(seg.end.Y)
                        for frac in (i / 20.0 for i in range(21)):
                            tx = sx1 + frac * (sx2 - sx1)
                            ty = sy1 + frac * (sy2 - sy1)
                            d_pad = math.hypot(tx - px, ty - py)
                            if 0.6 <= d_pad <= max(3.0, max_pad_dist_mm):
                                cands.append((d_pad, tx, ty))
                    cands.sort(key=lambda t: t[0])
                    placed_on_seg = False
                    for _d_pad, vx, vy in cands:
                        if any(math.hypot(vx - tx, vy - ty) < 0.72 for tx, ty in ties[nname]):
                            continue
                        vg = ShpPoint(vx, vy).buffer(via_r, resolution=14)
                        if not _clears_all_smd_pads(vg):
                            continue
                        if any(on != nname and vg.distance(og) < 0.16 for on, og in obs_f):
                            continue
                        if any(on != nname and vg.distance(og) < 0.16 for on, og in obs_b):
                            continue
                        board.traceItems.append(
                            Via(
                                position=Position(X=round(vx, 3), Y=round(vy, 3)),
                                size=via_pad_mm,
                                drill=via_drill_mm,
                                layers=["F.Cu", "B.Cu"],
                                net=net_num_by_name[nname],
                                tstamp=str(uuid.uuid4()),
                            )
                        )
                        obs_f.append((nname, vg))
                        obs_b.append((nname, vg))
                        ties[nname].append((vx, vy))
                        added_by_net[nname] += 1
                        placed_on_seg = True
                        break
                    if not placed_on_seg:
                        failed_pads.append(f"{ref}.{pnum}({nname}) d={best_d:.2f}mm")

    perim_added = 0
    if add_perimeter_ring and perimeter_net in net_num_by_name:
        if perimeter_net not in ties:
            ties[perimeter_net] = []
        pts_to_try = (
            list(perimeter_pts)
            if perimeter_pts is not None
            else _default_perimeter_points((xmin, ymin, xmax, ymax), edge_pullback_mm, spacing_mm=perimeter_spacing_mm)
        )
        for vx, vy in pts_to_try:
            if any(math.hypot(vx - tx, vy - ty) < 1.5 for tx, ty in ties[perimeter_net]):
                continue
            if _is_clear(vx, vy, vx, vy, perimeter_net, 0.20):
                board.traceItems.append(
                    Via(
                        position=Position(X=round(vx, 3), Y=round(vy, 3)),
                        size=via_pad_mm,
                        drill=via_drill_mm,
                        layers=["F.Cu", "B.Cu"],
                        net=net_num_by_name[perimeter_net],
                        tstamp=str(uuid.uuid4()),
                    )
                )
                vg = ShpPoint(vx, vy).buffer(via_r, resolution=14)
                obs_f.append((perimeter_net, vg))
                obs_b.append((perimeter_net, vg))
                ties[perimeter_net].append((vx, vy))
                perim_added += 1

    return {
        "added_by_net": added_by_net,
        "perimeter_net": perimeter_net if add_perimeter_ring else None,
        "perimeter_added": perim_added,
        "failed_pads": failed_pads,
    }


def _pad_hole_geom(fp: Footprint, pad: Pad, *, default_npth_drill_mm: float = 3.2) -> Any:
    """Return Shapely geometry for a THT/NPTH drill hole (supporting oval slots)."""
    px = float(fp.position.X) + float(pad.position.X)
    py = float(fp.position.Y) + float(pad.position.Y)
    drill = getattr(pad, "drill", None)
    d = float(drill.diameter) if (drill and drill.diameter) else default_npth_drill_mm
    if drill and getattr(drill, "oval", False) and getattr(drill, "width", None):
        d_wid = float(drill.width)
        half = max(0.0, (d - d_wid) / 2.0)
        geom = ShpLineString([(px - half, py), (px + half, py)]).buffer(d_wid / 2.0, resolution=16)
        rot_deg = float(getattr(pad.position, "angle", 0.0) or 0.0)
        if abs(rot_deg) > 1e-6:
            geom = affinity.rotate(geom, rot_deg, origin=(px, py))
        return geom
    return ShpPoint(px, py).buffer(d / 2.0, resolution=24)


def build_plane_pour_geometry(
    board: Board,
    net_name: str,
    *,
    board_bbox: tuple[float, float, float, float] | None = None,
    edge_pullback_mm: float = 0.50,
    npth_clearance_mm: float = 0.30,
    pth_clearance_mm: float = 0.35,
    antipad_clearance_mm: float | None = None,
    via_antipad_clearance_mm: float | None = None,
    thermal_gap_mm: float = 0.25,
    thermal_spoke_width_mm: float = 0.35,
    spoke_angles_deg: Sequence[float] = (0, 90, 180, 270),
    include_thermal_reliefs: bool = True,
    default_npth_drill_mm: float = 3.2,
) -> tuple[Any, dict[str, Any]]:
    """Build **pure dark-polarity (LPD)** positive copper geometry for an inner plane.

    P0-2 fix: geometrically subtracts ALL NPTH hole keepouts (``>= npth_clearance_mm``)
    and ALL foreign-net PTH / via keepouts (``>= pth_clearance_mm``), and merges
    4-spoke thermal reliefs for same-net THT pads **clipped against those hard hole
    keepouts** so zero Gerber ``LPC`` clear-flash hacks are needed.
    """
    xmin, ymin, xmax, ymax = board_bbox if board_bbox is not None else derive_board_bbox(board)
    edge = float(edge_pullback_mm)
    npth_clr = float(npth_clearance_mm)
    pth_clr = float(pth_clearance_mm if antipad_clearance_mm is None else max(pth_clearance_mm, antipad_clearance_mm))
    via_clr = float(pth_clr if via_antipad_clearance_mm is None else via_antipad_clearance_mm)
    board_area = (xmax - xmin) * (ymax - ymin)
    base = ShpPolygon([
        (xmin + edge, ymin + edge),
        (xmax - edge, ymin + edge),
        (xmax - edge, ymax - edge),
        (xmin + edge, ymax - edge),
    ])
    net_num = next((n.number for n in board.nets if n.name == net_name), -1)

    hard_keepouts: list[Any] = []
    thermal_gaps: list[Any] = []
    thermal_positive: list[Any] = []
    thermal_pad_count = 0

    for fp in board.footprints:
        for pad in fp.pads:
            px, py, pad_geom = pad_world_geom(fp, pad)
            if pad.type == "np_thru_hole":
                hole_g = _pad_hole_geom(fp, pad, default_npth_drill_mm=default_npth_drill_mm)
                hard_keepouts.append(hole_g.buffer(npth_clr, resolution=24))
            elif pad.type == "thru_hole":
                pnet = pad.net.number if pad.net else 0
                if pnet != net_num:
                    hole_g = _pad_hole_geom(fp, pad, default_npth_drill_mm=default_npth_drill_mm)
                    # Clear both drill hole and pad land by >= pth_clr
                    hard_keepouts.append(
                        unary_union([
                            hole_g.buffer(pth_clr, resolution=20),
                            pad_geom.buffer(pth_clr, resolution=16),
                        ])
                    )
                elif include_thermal_reliefs:
                    thermal_pad_count += 1
                    gap_g = pad_geom.buffer(thermal_gap_mm, resolution=20)
                    thermal_gaps.append(gap_g)
                    pw, ph = float(pad.size.X), float(pad.size.Y)
                    spoke_len = max(pw, ph) / 2.0 + thermal_gap_mm + 0.15
                    if pad.shape != "circle":
                        spoke_len = math.hypot(pw, ph) / 2.0 + thermal_gap_mm + 0.15
                    spokes = []
                    for ang_deg in spoke_angles_deg:
                        rad = math.radians(ang_deg)
                        x2 = px + spoke_len * math.cos(rad)
                        y2 = py + spoke_len * math.sin(rad)
                        spokes.append(
                            ShpLineString([(px, py), (x2, y2)]).buffer(
                                thermal_spoke_width_mm / 2.0, cap_style=2, resolution=8
                            )
                        )
                    thermal_positive.append(unary_union([pad_geom, *spokes]))

    for item in board.traceItems:
        if isinstance(item, Via) and int(item.net) != net_num:
            vx, vy = float(item.position.X), float(item.position.Y)
            v_pad_r = float(item.size) / 2.0
            v_drill_r = float(item.drill) / 2.0 if getattr(item, "drill", None) else v_pad_r
            hard_keepouts.append(ShpPoint(vx, vy).buffer(max(v_pad_r, v_drill_r) + via_clr, resolution=16))

    hard_union = unary_union(hard_keepouts) if hard_keepouts else ShpPolygon()
    all_cutouts = hard_keepouts + thermal_gaps
    poured = base.difference(unary_union(all_cutouts)) if all_cutouts else base

    if thermal_positive:
        thermals_union = unary_union(thermal_positive).intersection(base)
        if not hard_union.is_empty:
            thermals_union = thermals_union.difference(hard_union)
        poured = poured.union(thermals_union)

    if not hard_union.is_empty:
        poured = poured.difference(hard_union)

    poured = poured.buffer(0)
    area = float(poured.area)
    return poured, {
        "net": net_name,
        "polarity": "LPD_PURE_POSITIVE",
        "pour_area_mm2": round(area, 3),
        "board_area_mm2": round(board_area, 3),
        "fill_ratio": round(area / board_area, 4) if board_area > 0 else 0.0,
        "antipad_cutouts": len(hard_keepouts),
        "thermal_relief_pads": thermal_pad_count,
        "npth_clearance_mm": npth_clr,
        "pth_clearance_mm": pth_clr,
        "thermal_gap_mm": float(thermal_gap_mm),
        "thermal_spoke_width_mm": float(thermal_spoke_width_mm),
        "edge_pullback_mm": edge,
        "is_empty": bool(poured.is_empty),
    }


def keyhole_polygon_coords(poly: ShpPolygon) -> list[tuple[float, float]]:
    """Bridge interior hole rings into the exterior ring with zero-width keyhole slits.

    Both KiCad 8/9/10 and Shapely ``Polygon(coords).buffer(0)`` preserve every
    antipad cutout accurately so zero foreign-net vias or PTH centers fall inside
    filled copper.
    """
    ring = list(poly.exterior.coords)[:-1]
    if ShpPolygon(ring).exterior.is_ccw is False:
        ring.reverse()
    holes = []
    for interior in poly.interiors:
        h = list(interior.coords)[:-1]
        if ShpPolygon(h).exterior.is_ccw is True:
            h.reverse()
        mx = max(p[0] for p in h)
        holes.append((mx, h))
    holes.sort(key=lambda item: -item[0])

    for _, hole in holes:
        h_idx = max(range(len(hole)), key=lambda i: (hole[i][0], -hole[i][1]))
        hx, hy = hole[h_idx]
        best_e_idx = None
        best_dist = float("inf")
        for i in range(len(ring)):
            ex, ey = ring[i]
            if ex >= hx - 1e-6:
                d = math.hypot(ex - hx, ey - hy)
                if d < best_dist:
                    best_dist = d
                    best_e_idx = i
        if best_e_idx is None:
            best_e_idx = min(range(len(ring)), key=lambda i: math.hypot(ring[i][0] - hx, ring[i][1] - hy))
        h_rot = hole[h_idx:] + hole[:h_idx] + [hole[h_idx]]
        ring = ring[: best_e_idx + 1] + h_rot + ring[best_e_idx:]
    ring.append(ring[0])
    return [(round(float(x), 4), round(float(y), 4)) for x, y in ring]


def export_pure_lpd_plane_gerber_objects(
    plane_geom: Any,
    *,
    flip_y_height_mm: float | None = None,
    min_area_mm2: float = 0.05,
) -> list[Region]:
    """Export a Shapely copper plane geometry as **pure dark-polarity (LPD)** ``Region`` objects.

    Interior antipads and thermal gaps are encoded via keyhole slits rather than
    Gerber ``LPC`` clear-polarity overlays, maximizing CAM/DFM parser compatibility.
    """
    if plane_geom is None or getattr(plane_geom, "is_empty", True):
        return []
    geoms = list(plane_geom.geoms) if plane_geom.geom_type == "MultiPolygon" else [plane_geom]
    regions: list[Region] = []
    for gp in geoms:
        if gp.geom_type != "Polygon" or gp.area < min_area_mm2:
            continue
        coords = keyhole_polygon_coords(gp) if gp.interiors else list(gp.exterior.coords)
        if flip_y_height_mm is not None:
            coords = [(float(x), float(flip_y_height_mm) - float(y)) for x, y in coords]
        else:
            coords = [(float(x), float(y)) for x, y in coords]
        regions.append(Region(coords, unit=MM, polarity_dark=True))
    return regions


def build_kicad_zone(
    net_num: int,
    net_name: str,
    layer: str,
    board_bbox: tuple[float, float, float, float],
    *,
    edge_pullback_mm: float = 0.50,
    clearance_mm: float = 0.30,
    min_thickness_mm: float = 0.25,
    thermal_gap_mm: float = 0.25,
    thermal_bridge_width_mm: float = 0.35,
    name: str | None = None,
) -> Zone:
    """Create a KiCad 8/9/10 compliant thermal-relief copper zone definition.

    P0-1 fix: sets ``FillSettings(yes=True, mode=None, ...)`` so serialized S-expr
    emits ``(fill yes (thermal_gap ...) (thermal_bridge_width ...))`` and NEVER
    the invalid ``(mode solid)`` token rejected by KiCad 9/10 parsers.
    """
    xmin, ymin, xmax, ymax = board_bbox
    e = float(edge_pullback_mm)
    z = Zone()
    z.net = int(net_num)
    z.netName = net_name
    z.layers = [layer]
    z.name = name or f"{net_name}_{layer.replace('.', '_')}"
    z.clearance = float(clearance_mm)
    z.minThickness = float(min_thickness_mm)
    z.connectPads = None
    z.fillSettings = FillSettings(
        yes=True,
        mode=None,
        thermalGap=float(thermal_gap_mm),
        thermalBridgeWidth=float(thermal_bridge_width_mm),
    )
    z.polygons = [
        ZonePolygon(coordinates=[
            Coordinate(X=xmin + e, Y=ymin + e),
            Coordinate(X=xmax - e, Y=ymin + e),
            Coordinate(X=xmax - e, Y=ymax - e),
            Coordinate(X=xmin + e, Y=ymax - e),
        ])
    ]
    return z


def inject_inner_zones(
    board: Board,
    layer_net_pairs: Sequence[tuple[str, str]],
    *,
    board_bbox: tuple[float, float, float, float] | None = None,
    edge_pullback_mm: float = 0.50,
    clearance_mm: float = 0.30,
    min_thickness_mm: float = 0.25,
    thermal_gap_mm: float = 0.25,
    thermal_bridge_width_mm: float = 0.35,
) -> None:
    """Attach KiCad 8/9/10 compliant thermal-relief zone definitions for inner layers."""
    bbox = board_bbox if board_bbox is not None else derive_board_bbox(board)
    for layer, net_name in layer_net_pairs:
        net_num = next((n.number for n in board.nets if n.name == net_name), 1)
        board.zones.append(
            build_kicad_zone(
                net_num,
                net_name,
                layer,
                bbox,
                edge_pullback_mm=edge_pullback_mm,
                clearance_mm=clearance_mm,
                min_thickness_mm=min_thickness_mm,
                thermal_gap_mm=thermal_gap_mm,
                thermal_bridge_width_mm=thermal_bridge_width_mm,
            )
        )


def serialize_zone_filled_polygons(
    pcb_path: Path | str,
    layer_polys: Sequence[tuple[str, str, Any]] | Mapping[str, tuple[str, Any]],
) -> None:
    """Inject authoritative KiCad 8/9/10 ``(filled_polygon (layer "...") (pts ...))`` S-exprs.

    Also sanitizes any invalid ``(mode solid)`` or empty ``(mode )`` tokens inside
    zone ``(fill ...)`` blocks so KiCad 9/10 loads the PCB cleanly without error.
    """
    path = Path(pcb_path)
    txt = path.read_text(encoding="utf-8")

    # P0-1 sanitization: strip invalid (mode solid) / (mode ) inside (fill ...) blocks
    txt = re.sub(r"\s*\(mode\s+solid\)", "", txt)
    txt = re.sub(r"\s*\(mode\s*\)", "", txt)

    entries: list[tuple[str, str, Any]]
    if isinstance(layer_polys, Mapping):
        entries = [(layer, zname, pgeom) for zname, (layer, pgeom) in layer_polys.items()]
    else:
        entries = list(layer_polys)

    def _build_filled_blocks(layer: str, poly_geom: Any) -> str:
        geoms = list(poly_geom.geoms) if poly_geom.geom_type == "MultiPolygon" else [poly_geom]
        blocks = []
        for gp in geoms:
            if gp.area < 0.1:
                continue
            coords = keyhole_polygon_coords(gp) if gp.interiors else list(gp.exterior.coords)
            pts_str = " ".join(f"(xy {float(x):.4f} {float(y):.4f})" for x, y in coords)
            blocks.append(f'    (filled_polygon\n      (layer "{layer}")\n      (pts {pts_str})\n    )')
        return "\n".join(blocks)

    for layer, zname, pgeom in entries:
        marker = f'(name "{zname}")'
        idx = txt.find(marker)
        if idx < 0:
            raise RuntimeError(f"Zone {zname} missing from {path}")
        z_start = txt.rfind("(zone", 0, idx)
        depth = 0
        z_end = -1
        for k in range(z_start, len(txt)):
            if txt[k] == "(":
                depth += 1
            elif txt[k] == ")":
                depth -= 1
                if depth == 0:
                    z_end = k
                    break
        if z_end < 0:
            raise RuntimeError(f"Unbalanced zone {zname}")
        filled_block = _build_filled_blocks(layer, pgeom)
        txt = txt[:z_end] + "\n" + filled_block + "\n  " + txt[z_end:]
    path.write_text(txt, encoding="utf-8")


def export_thermal_relief_pad(
    layer_objs: list[Any],
    px: float,
    py: float,
    pw: float,
    ph: float,
    is_circle: bool,
    *,
    antipad_margin_mm: float = 0.30,
    spoke_width_mm: float = 0.35,
    spoke_extension_mm: float = 0.10,
    spoke_angles_deg: Sequence[float] = (0, 90, 180, 270),
) -> None:
    """Append a 4-spoke thermal relief using Gerber clear/dark primitives (legacy helper).

    Prefer ``build_plane_pour_geometry(..., include_thermal_reliefs=True)`` together
    with ``export_pure_lpd_plane_gerber_objects()`` for pure dark-polarity (LPD)
    inner planes free of ``LPC`` clear-flash hacks.
    """
    r_outer = (pw / 2.0 + antipad_margin_mm) if is_circle else (math.hypot(pw, ph) / 2.0 + antipad_margin_mm)
    layer_objs.append(Flash(px, py, CircleAperture(r_outer * 2.0, unit=MM), unit=MM, polarity_dark=False))
    spoke_ap = CircleAperture(spoke_width_mm, unit=MM)
    for ang_deg in spoke_angles_deg:
        rad = math.radians(ang_deg)
        x2 = px + (r_outer + spoke_extension_mm) * math.cos(rad)
        y2 = py + (r_outer + spoke_extension_mm) * math.sin(rad)
        layer_objs.append(Line(px, py, x2, y2, aperture=spoke_ap, unit=MM, polarity_dark=True))
    ap_in = CircleAperture(pw, unit=MM) if is_circle else RectangleAperture(pw, ph, unit=MM)
    layer_objs.append(Flash(px, py, ap_in, unit=MM, polarity_dark=True))


def _infer_plane_layers(board: Board) -> dict[str, str]:
    """Infer inner-layer plane net -> layer mapping from board zone definitions."""
    mapping: dict[str, str] = {}
    for z in getattr(board, "zones", ()):
        nname = getattr(z, "netName", "") or ""
        if not nname:
            continue
        for lyr in getattr(z, "layers", ()):
            if lyr.startswith("In") and lyr.endswith(".Cu"):
                mapping[nname] = lyr
                break
    return mapping


def self_check_board(
    board: Board,
    *,
    board_bbox: tuple[float, float, float, float] | None = None,
    power_nets: Sequence[str] | None = None,
    plane_layer_by_net: Mapping[str, str] | None = None,
    min_clearance_mm: float = 0.125,
    touch_tol_mm: float = 0.05,
) -> dict[str, Any]:
    """Run LVS connectivity, inter-net clearance, annular ring, and edge-distance checks."""
    xmin, ymin, xmax, ymax = board_bbox if board_bbox is not None else derive_board_bbox(board)
    net_by_num = {n.number: n.name for n in board.nets if n.name}
    plane_map = dict(plane_layer_by_net) if plane_layer_by_net is not None else _infer_plane_layers(board)

    pads_by_net: dict[str, list[tuple[str, float, float, str, float, float, str]]] = defaultdict(list)
    all_pads: list[tuple[str, str, float, float, float, float, str, str, Any]] = []
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        for p in fp.pads:
            if p.type == "np_thru_hole":
                continue
            px, py, pg = pad_world_geom(fp, p)
            nname = p.net.name if p.net else ""
            all_pads.append((f"{ref}.{p.number}", nname, px, py, float(p.size.X), float(p.size.Y), p.type, p.shape, pg))
            if nname:
                pads_by_net[nname].append((f"{ref}.{p.number}", px, py, p.type, float(p.size.X), float(p.size.Y), p.shape))

    segs_by_net: dict[str, list[Segment]] = defaultdict(list)
    vias_by_net: dict[str, list[Via]] = defaultdict(list)
    min_annular = 999.0
    min_edge = 999.0
    trace_widths_by_net: dict[str, list[float]] = defaultdict(list)
    for it in board.traceItems:
        if isinstance(it, Via):
            nname = net_by_num.get(int(it.net), "")
            vias_by_net[nname].append(it)
            min_annular = min(min_annular, (float(it.size) - float(it.drill)) / 2.0)
            vx, vy, vr = float(it.position.X), float(it.position.Y), float(it.size) / 2.0
            min_edge = min(min_edge, vx - xmin - vr, vy - ymin - vr, xmax - vx - vr, ymax - vy - vr)
        elif isinstance(it, Segment):
            nname = net_by_num.get(int(it.net), "")
            segs_by_net[nname].append(it)
            trace_widths_by_net[nname].append(float(it.width))
            hw = float(it.width) / 2.0
            for x, y in [(float(it.start.X), float(it.start.Y)), (float(it.end.X), float(it.end.Y))]:
                min_edge = min(min_edge, x - xmin - hw, y - ymin - hw, xmax - x - hw, ymax - y - hw)

    all_plane_layers = {"F.Cu", "B.Cu"} | set(plane_map.values())
    pad_geom_by_label = {lbl: pg for lbl, *_rest, pg in all_pads}

    open_nets: list[str] = []
    for nname, plist in sorted(pads_by_net.items()):
        if len(plist) < 2:
            continue
        nodes: list[tuple[str, Any]] = (
            [("pad", p) for p in plist]
            + [("seg", s) for s in segs_by_net[nname]]
            + [("via", v) for v in vias_by_net[nname]]
        )
        adj: dict[int, list[int]] = defaultdict(list)

        def _geom_layer_and_shape(node: tuple[str, Any]) -> tuple[set[str], Any]:
            kind, obj = node
            if kind == "pad":
                lbl, _px, _py, ptype, _pw, _ph, _pshape = obj
                layers = set(all_plane_layers) if ptype == "thru_hole" else {"F.Cu"}
                return layers, pad_geom_by_label[lbl]
            if kind == "via":
                return set(all_plane_layers), ShpPoint(float(obj.position.X), float(obj.position.Y)).buffer(float(obj.size) / 2.0)
            return {obj.layer}, ShpLineString([
                (float(obj.start.X), float(obj.start.Y)),
                (float(obj.end.X), float(obj.end.Y)),
            ]).buffer(float(obj.width) / 2.0)

        shapes = [_geom_layer_and_shape(nd) for nd in nodes]
        for i in range(len(nodes)):
            li, si = shapes[i]
            for j in range(i + 1, len(nodes)):
                lj, sj = shapes[j]
                if (li & lj) and si.distance(sj) <= touch_tol_mm:
                    adj[i].append(j)
                    adj[j].append(i)
        if nname in plane_map:
            plane_layer = plane_map[nname]
            plane_nodes = [idx for idx, (lyrs, _) in enumerate(shapes) if plane_layer in lyrs]
            for a, b in zip(plane_nodes, plane_nodes[1:]):
                adj[a].append(b)
                adj[b].append(a)
        visited = {0}
        q = deque([0])
        while q:
            u = q.popleft()
            for v in adj[u]:
                if v not in visited:
                    visited.add(v)
                    q.append(v)
        if not all(i in visited for i in range(len(plist))):
            open_nets.append(nname)

    min_clr = 999.0
    clr_violations: list[str] = []
    cu_items: list[tuple[str, str, str, Any]] = []
    for label, nname, _px, _py, _pw, _ph, ptype, _pshape, poly in all_pads:
        if not nname:
            continue
        if ptype == "thru_hole":
            cu_items.append(("F.Cu", nname, label, poly))
            cu_items.append(("B.Cu", nname, label, poly))
        else:
            cu_items.append(("F.Cu", nname, label, poly))
    for nname, slist in segs_by_net.items():
        for k, s in enumerate(slist):
            g = ShpLineString([
                (float(s.start.X), float(s.start.Y)),
                (float(s.end.X), float(s.end.Y)),
            ]).buffer(float(s.width) / 2.0)
            cu_items.append((s.layer, nname, f"seg:{nname}:{k}", g))
    for nname, vlist in vias_by_net.items():
        for k, v in enumerate(vlist):
            g = ShpPoint(float(v.position.X), float(v.position.Y)).buffer(float(v.size) / 2.0)
            cu_items.append(("F.Cu", nname, f"via:{nname}:{k}", g))
            cu_items.append(("B.Cu", nname, f"via:{nname}:{k}", g))

    by_layer: dict[str, list[tuple[str, str, Any]]] = defaultdict(list)
    for lyr, nname, lbl, g in cu_items:
        by_layer[lyr].append((nname, lbl, g))
    for lyr, items in by_layer.items():
        bboxes = [g.bounds for _, _, g in items]
        for i in range(len(items)):
            ni, li, gi = items[i]
            bx0, by0, bx1, by1 = bboxes[i]
            for j in range(i + 1, len(items)):
                nj, lj, gj = items[j]
                if ni == nj:
                    continue
                cx0, cy0, cx1, cy1 = bboxes[j]
                if cx1 < bx0 - 0.5 or cx0 > bx1 + 0.5 or cy1 < by0 - 0.5 or cy0 > by1 + 0.5:
                    continue
                d = float(gi.distance(gj))
                if d < min_clr:
                    min_clr = d
                if d < min_clearance_mm:
                    clr_violations.append(f"{lyr}: {li}({ni}) <-> {lj}({nj}) = {d:.4f} mm")

    power_widths: dict[str, list[float]] = {}
    for pn in (power_nets or ()):
        ws = trace_widths_by_net.get(pn, [0.0])
        power_widths[pn] = [round(min(ws), 3), round(max(ws), 3)]

    return {
        "total_nets_with_pads": len([n for n, p in pads_by_net.items() if len(p) >= 2]),
        "open_nets": open_nets,
        "lvs_opens": len(open_nets),
        "short_violations": sum(1 for v in clr_violations if "= 0.0000" in v),
        "min_inter_net_clearance_mm": round(min_clr if min_clr < 900 else 0.0, 4),
        "clearance_violations": clr_violations[:20],
        "clearance_violation_count": len(clr_violations),
        "min_annular_ring_mm": round(min_annular if min_annular < 900 else 0.0, 4),
        "min_copper_to_edge_mm": round(min_edge if min_edge < 900 else 0.0, 4),
        "trace_widths_by_net": power_widths,
        "segment_count": sum(len(v) for v in segs_by_net.values()),
        "via_count": sum(len(v) for v in vias_by_net.values()),
    }
