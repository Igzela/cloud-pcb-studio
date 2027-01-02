"""Board-agnostic PDN, inner-plane fill, stitching-via, thermal, and coupling auditor.

Parses ``.kicad_pcb`` S-expressions directly (so unfilled zones or dropped
interior antipad cutouts are never masked by library defaults) and checks:
1. Inner copper zone ``filled_polygon`` presence (``filledPolys > 0``) and
   antipad cutout integrity (no foreign-net via/PTH inside filled copper).
2. Ground/power return-path via count and max SMD-pad-to-plane-via distance
   (both Euclidean and Manhattan) for every pad on a plane net.
3. High-current trace widths against rated currents (IPC-2221 1 oz curve or
   explicit minimum width floor).
4. THT thermal-relief policy on inner planes.
5. Fastener / mounting-hole keepout radius vs metric screw-head OD.
6. Optional analog-to-power/clock parallel coupling clearance.
"""

from __future__ import annotations

from collections import defaultdict
import math
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from kiutils.board import Board
from kiutils.items.brditems import Arc, Segment, Via
from kiutils.utils.sexpr import parse_sexp
from shapely.geometry import LineString, Point, Polygon


def _find_children(node: Sequence[Any], head: str) -> list[list[Any]]:
    return [item for item in node[1:] if isinstance(item, list) and item and item[0] == head]


def _find_child(node: Sequence[Any], head: str) -> list[Any] | None:
    for item in node[1:]:
        if isinstance(item, list) and item and item[0] == head:
            return item
    return None


def _parse_xy_pts(pts_node: Sequence[Any]) -> list[tuple[float, float]]:
    coords: list[tuple[float, float]] = []
    for item in _find_children(pts_node, "xy"):
        if len(item) >= 3:
            coords.append((float(item[1]), float(item[2])))
    return coords


def ipc2221_min_width_mm(
    current_a: float,
    *,
    copper_oz: float = 1.0,
    delta_t_c: float = 10.0,
    internal: bool = False,
) -> float:
    """Estimate minimum trace width (mm) from IPC-2221 ampacity equation."""
    if current_a <= 0:
        return 0.0
    k = 0.024 if internal else 0.048
    area_mil2 = (current_a / (k * (delta_t_c ** 0.44))) ** (1.0 / 0.725)
    thickness_mil = 1.378 * copper_oz
    width_mil = area_mil2 / thickness_mil
    return round(width_mil * 0.0254, 4)


def _pad_world_xy(fp_x: float, fp_y: float, fp_rot_deg: float, pad_x: float, pad_y: float) -> tuple[float, float]:
    # KiCad footprint rotation is CCW in Y-down PCB coordinates (standard: x' = x cos + y sin, y' = -x sin + y cos).
    rad = math.radians(fp_rot_deg)
    c, s = math.cos(rad), math.sin(rad)
    return (round(fp_x + pad_x * c + pad_y * s, 4), round(fp_y - pad_x * s + pad_y * c, 4))


def _extract_raw_zones(root: Sequence[Any]) -> list[dict[str, Any]]:
    zones: list[dict[str, Any]] = []
    for znode in _find_children(root, "zone"):
        net_name_node = _find_child(znode, "net_name")
        net_node = _find_child(znode, "net")
        layer_node = _find_child(znode, "layer")
        layers_node = _find_child(znode, "layers")
        connect_node = _find_child(znode, "connect_pads")

        net_name = str(net_name_node[1]) if net_name_node and len(net_name_node) >= 2 else ""
        net_num = int(net_node[1]) if net_node and len(net_node) >= 2 else 0
        layers: list[str] = []
        if layer_node and len(layer_node) >= 2:
            layers.append(str(layer_node[1]))
        if layers_node:
            layers.extend(str(v) for v in layers_node[1:])

        connect_mode = "thermal"
        if connect_node:
            # (connect_pads yes ...) or (connect_pads (clearance ...))
            if len(connect_node) >= 2 and isinstance(connect_node[1], str):
                connect_mode = connect_node[1].lower()
            elif len(connect_node) >= 2 and isinstance(connect_node[1], list):
                connect_mode = "thermal"

        filled_polys: list[Polygon] = []
        for fp_node in _find_children(znode, "filled_polygon"):
            pts_node = _find_child(fp_node, "pts")
            if pts_node is None:
                continue
            coords = _parse_xy_pts(pts_node)
            if len(coords) >= 3:
                poly = Polygon(coords)
                if not poly.is_valid:
                    poly = poly.buffer(0)
                if not poly.is_empty:
                    filled_polys.append(poly)

        zones.append(
            {
                "net": net_num,
                "net_name": net_name,
                "layers": layers,
                "is_inner": any(ly.startswith("In") and ly.endswith(".Cu") for ly in layers),
                "connect_mode": connect_mode,
                "filled_polygon_count": len(filled_polys),
                "filled_polygons": filled_polys,
            }
        )
    return zones


def _seg_distance(s1: tuple[tuple[float, float], tuple[float, float]], w1: float,
                  s2: tuple[tuple[float, float], tuple[float, float]], w2: float) -> float:
    d = LineString(s1).distance(LineString(s2))
    return max(0.0, d - (w1 + w2) / 2.0)


def audit_pdn_and_planes(
    pcb_path: str | Path,
    *,
    max_pad_via_dist_mm: float = 5.0,
    warn_pad_via_dist_mm: float = 2.5,
    net_currents_a: Mapping[str, float] | None = None,
    copper_oz: float = 1.0,
    delta_t_c: float = 10.0,
    min_trace_width_per_amp_mm: float | None = None,
    thermal_relief_check: bool = True,
    mounting_hole_min_keepout_radius_mm: float = 3.0,
    analog_nets: Iterable[str] | None = None,
    power_or_clock_nets: Iterable[str] | None = None,
    min_analog_power_clearance_mm: float = 0.40,
    plane_net_names: Iterable[str] | None = None,
    require_filled_outer_zones: bool = False,
) -> dict[str, Any]:
    """Audit ``.kicad_pcb`` inner planes, stitching vias, high-current traces, and keepouts."""
    path = Path(pcb_path)
    issues: list[str] = []
    findings: list[dict[str, Any]] = []

    def _add(severity: str, code: str, message: str, **detail: Any) -> None:
        rec: dict[str, Any] = {"severity": severity, "code": code, "message": message}
        if detail:
            rec["detail"] = detail
        findings.append(rec)

    if not path.exists():
        return {
            "status": "UNKNOWN",
            "passed": False,
            "path": str(path),
            "zones": [],
            "plane_stitching": {},
            "trace_current_violations": [],
            "thermal_relief_issues": [],
            "mounting_hole_issues": [],
            "analog_clearance_issues": [],
            "findings": [],
            "issues": [f"PCB file not found: {path}"],
        }

    try:
        root = parse_sexp(path.read_text(encoding="utf-8"))
        if not isinstance(root, list) or not root or root[0] != "kicad_pcb":
            raise ValueError("Root S-expression is not (kicad_pcb ...)")
        board = Board.from_sexpr(root)
    except Exception as exc:
        return {
            "status": "UNKNOWN",
            "passed": False,
            "path": str(path),
            "zones": [],
            "plane_stitching": {},
            "trace_current_violations": [],
            "thermal_relief_issues": [],
            "mounting_hole_issues": [],
            "analog_clearance_issues": [],
            "findings": [],
            "issues": [f"Failed to parse PCB: {exc}"],
        }

    net_id_to_name = {n.number: n.name for n in board.nets}
    raw_zones = _extract_raw_zones(root)

    # Collect pads (SMD, THT, NPTH) and vias in world coordinates.
    smd_pads_by_net: dict[str, list[dict[str, Any]]] = defaultdict(list)
    tht_pads_by_net: dict[str, list[dict[str, Any]]] = defaultdict(list)
    all_plated_holes: list[dict[str, Any]] = []
    mounting_holes: list[dict[str, Any]] = []

    for fp in board.footprints:
        fx = float(fp.position.X)
        fy = float(fp.position.Y)
        frot = float(fp.position.angle or 0.0)
        ref = ""
        props = getattr(fp, "properties", None)
        if isinstance(props, Mapping):
            ref = str(props.get("Reference") or "")
        elif props:
            for prop in props:
                if getattr(prop, "key", None) == "Reference":
                    ref = str(prop.value)
                    break
        if not ref:
            for item in getattr(fp, "graphicItems", []):
                if getattr(item, "type", None) == "reference":
                    ref = str(item.text)
                    break

        # Measure courtyard bbox radius if present on F.CrtYd / B.CrtYd.
        crtyd_xs: list[float] = []
        crtyd_ys: list[float] = []
        for gi in getattr(fp, "graphicItems", []):
            ly = str(getattr(gi, "layer", ""))
            if "CrtYd" not in ly:
                continue
            for attr in ("start", "end", "center"):
                pt = getattr(gi, attr, None)
                if pt is not None:
                    wx, wy = _pad_world_xy(fx, fy, frot, float(pt.X), float(pt.Y))
                    crtyd_xs.append(wx)
                    crtyd_ys.append(wy)

        for pad in fp.pads:
            wx, wy = _pad_world_xy(fx, fy, frot, float(pad.position.X), float(pad.position.Y))
            pnet = pad.net.name if pad.net and pad.net.name else (net_id_to_name.get(pad.net.number, "") if pad.net else "")
            drill_dia = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else 0.0
            rec = {
                "refdes": ref,
                "pad": str(pad.number),
                "type": str(pad.type),
                "net": pnet,
                "x": wx,
                "y": wy,
                "drill_mm": drill_dia,
            }
            if pad.type == "np_thru_hole":
                if drill_dia >= 2.0:
                    cy_r = None
                    if crtyd_xs and crtyd_ys:
                        cy_r = min(wx - min(crtyd_xs), max(crtyd_xs) - wx, wy - min(crtyd_ys), max(crtyd_ys) - wy)
                    mounting_holes.append({**rec, "courtyard_radius_mm": round(cy_r, 3) if cy_r is not None else None})
            elif pad.type == "thru_hole":
                all_plated_holes.append(rec)
                if pnet:
                    tht_pads_by_net[pnet].append(rec)
            elif pad.type == "smd":
                if pnet:
                    smd_pads_by_net[pnet].append(rec)

    vias_by_net: dict[str, list[dict[str, Any]]] = defaultdict(list)
    all_vias: list[dict[str, Any]] = []
    segments_by_net: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for tr in board.traceItems:
        if isinstance(tr, Via):
            nname = net_id_to_name.get(tr.net, "") if isinstance(tr.net, int) else str(tr.net or "")
            vrec = {"x": float(tr.position.X), "y": float(tr.position.Y), "net": nname, "drill_mm": float(tr.drill or 0.0)}
            all_vias.append(vrec)
            if nname:
                vias_by_net[nname].append(vrec)
        elif isinstance(tr, (Segment, Arc)):
            nname = net_id_to_name.get(tr.net, "") if isinstance(tr.net, int) else str(tr.net or "")
            if nname:
                segments_by_net[nname].append(
                    {
                        "layer": str(tr.layer),
                        "width_mm": float(tr.width),
                        "start": (float(tr.start.X), float(tr.start.Y)),
                        "end": (float(tr.end.X), float(tr.end.Y)),
                    }
                )

    # 1. Zone fill presence + interior-hole (antipad) integrity.
    zone_reports: list[dict[str, Any]] = []
    thermal_relief_issues: list[dict[str, Any]] = []
    inferred_plane_nets: set[str] = set(plane_net_names or ())

    for z in raw_zones:
        is_checked = z["is_inner"] or require_filled_outer_zones
        if z["is_inner"] and z["net_name"]:
            inferred_plane_nets.add(z["net_name"])

        shorted_holes: list[dict[str, Any]] = []
        if z["filled_polygon_count"] == 0 and is_checked:
            _add(
                "HIGH",
                "ZONE_UNFILLED",
                f"Zone {z['net_name']!r} on layer(s) {z['layers']} has 0 filled_polygon entries "
                f"(unfilled plane drops serialized antipads until manually refilled)",
                net=z["net_name"],
                layers=z["layers"],
            )
        elif z["filled_polygon_count"] > 0 and z["is_inner"]:
            # Verify no foreign-net via or PTH center falls inside filled copper (missing antipad cutout).
            znet = z["net_name"]
            for poly in z["filled_polygons"]:
                for obj in (*all_vias, *all_plated_holes):
                    if obj["net"] == znet:
                        continue
                    pt = Point(obj["x"], obj["y"])
                    if poly.contains(pt):
                        shorted_holes.append(
                            {
                                "net": obj["net"],
                                "x": obj["x"],
                                "y": obj["y"],
                                "refdes": obj.get("refdes"),
                                "pad": obj.get("pad"),
                            }
                        )
            if shorted_holes:
                _add(
                    "CRITICAL",
                    "ZONE_ANTIPAD_MISSING",
                    f"Inner zone {znet!r} on {z['layers']} filled copper overlaps "
                    f"{len(shorted_holes)} foreign-net via/PTH center(s) (dropped antipad cutouts)",
                    net=znet,
                    layers=z["layers"],
                    samples=shorted_holes[:10],
                )

        if thermal_relief_check and z["is_inner"] and z["connect_mode"] == "yes":
            matching_tht = tht_pads_by_net.get(z["net_name"], [])
            if matching_tht:
                issue = {
                    "net": z["net_name"],
                    "layers": z["layers"],
                    "tht_pad_count": len(matching_tht),
                    "connect_mode": z["connect_mode"],
                }
                thermal_relief_issues.append(issue)
                _add(
                    "MEDIUM",
                    "INNER_PLANE_NO_THERMAL_RELIEF",
                    f"Inner zone {z['net_name']!r} on {z['layers']} connects solidly to "
                    f"{len(matching_tht)} THT pad(s) without thermal reliefs",
                    **issue,
                )

        zone_reports.append(
            {
                "net_name": z["net_name"],
                "layers": z["layers"],
                "is_inner": z["is_inner"],
                "connect_mode": z["connect_mode"],
                "filled_polygon_count": z["filled_polygon_count"],
                "antipad_short_count": len(shorted_holes),
            }
        )

    # 2. Plane stitching-via count and max SMD-pad-to-plane-via distance.
    plane_stitching: dict[str, Any] = {}
    for pnet in sorted(inferred_plane_nets):
        ties = [(v["x"], v["y"], "via") for v in vias_by_net.get(pnet, [])] + [
            (p["x"], p["y"], f"pth:{p['refdes']}.{p['pad']}") for p in tht_pads_by_net.get(pnet, [])
        ]
        smd_pads = smd_pads_by_net.get(pnet, [])
        worst_euclid = 0.0
        worst_manhattan = 0.0
        worst_pad: dict[str, Any] | None = None
        far_pads: list[dict[str, Any]] = []
        warn_pads: list[dict[str, Any]] = []

        if smd_pads and not ties:
            _add(
                "HIGH",
                "PLANE_NO_STITCHING_VIAS",
                f"Plane net {pnet!r} has {len(smd_pads)} SMD pad(s) but 0 vias or PTH plane ties",
                net=pnet,
                smd_pad_count=len(smd_pads),
            )
        else:
            for pad in smd_pads:
                best_e = float("inf")
                best_m = float("inf")
                nearest_tie = None
                for tx, ty, tlabel in ties:
                    dx = abs(pad["x"] - tx)
                    dy = abs(pad["y"] - ty)
                    ed = math.hypot(dx, dy)
                    if ed < best_e:
                        best_e = ed
                        best_m = dx + dy
                        nearest_tie = (tx, ty, tlabel)
                if best_e > worst_euclid:
                    worst_euclid = best_e
                    worst_manhattan = best_m
                    worst_pad = {
                        "refdes": pad["refdes"],
                        "pad": pad["pad"],
                        "x": pad["x"],
                        "y": pad["y"],
                        "euclidean_mm": round(best_e, 3),
                        "manhattan_mm": round(best_m, 3),
                        "nearest_tie": nearest_tie,
                    }
                if best_e > max_pad_via_dist_mm:
                    far_pads.append(
                        {
                            "refdes": pad["refdes"],
                            "pad": pad["pad"],
                            "euclidean_mm": round(best_e, 3),
                            "manhattan_mm": round(best_m, 3),
                        }
                    )
                elif best_e > warn_pad_via_dist_mm:
                    warn_pads.append(
                        {
                            "refdes": pad["refdes"],
                            "pad": pad["pad"],
                            "euclidean_mm": round(best_e, 3),
                            "manhattan_mm": round(best_m, 3),
                        }
                    )

            if far_pads:
                _add(
                    "HIGH",
                    "PLANE_STITCH_DISTANCE_FAIL",
                    f"Plane net {pnet!r} has {len(far_pads)} SMD pad(s) farther than "
                    f"{max_pad_via_dist_mm:.2f} mm from nearest plane tie "
                    f"(worst: {worst_pad['refdes']}.{worst_pad['pad']} at {worst_euclid:.2f} mm)",
                    net=pnet,
                    worst_pad=worst_pad,
                    far_pads=far_pads[:20],
                )
            elif warn_pads:
                _add(
                    "MEDIUM",
                    "PLANE_STITCH_DISTANCE_WARN",
                    f"Plane net {pnet!r} has {len(warn_pads)} SMD pad(s) between "
                    f"{warn_pad_via_dist_mm:.2f} and {max_pad_via_dist_mm:.2f} mm from nearest plane tie",
                    net=pnet,
                    warn_pads=warn_pads[:20],
                )

        plane_stitching[pnet] = {
            "via_count": len(vias_by_net.get(pnet, [])),
            "pth_tie_count": len(tht_pads_by_net.get(pnet, [])),
            "total_tie_count": len(ties),
            "smd_pad_count": len(smd_pads),
            "max_euclidean_mm": round(worst_euclid, 3) if smd_pads and ties else None,
            "max_manhattan_mm": round(worst_manhattan, 3) if smd_pads and ties else None,
            "worst_pad": worst_pad,
            "fail_pad_count": len(far_pads),
            "warn_pad_count": len(warn_pads),
        }

    # 3. High-current trace width check.
    trace_current_violations: list[dict[str, Any]] = []
    if net_currents_a:
        for nname, current_a in sorted(net_currents_a.items()):
            cur = float(current_a)
            if cur <= 0:
                continue
            segs = segments_by_net.get(nname, [])
            if not segs:
                continue
            if min_trace_width_per_amp_mm is not None:
                req_w = round(cur * float(min_trace_width_per_amp_mm), 4)
            else:
                req_w = ipc2221_min_width_mm(cur, copper_oz=copper_oz, delta_t_c=delta_t_c)
            narrow = [s for s in segs if s["width_mm"] < req_w - 1e-6]
            if narrow:
                obs_min = min(s["width_mm"] for s in narrow)
                viol = {
                    "net": nname,
                    "current_a": cur,
                    "required_min_width_mm": req_w,
                    "observed_min_width_mm": round(obs_min, 4),
                    "narrow_segment_count": len(narrow),
                }
                trace_current_violations.append(viol)
                _add(
                    "HIGH",
                    "TRACE_TOO_NARROW_FOR_CURRENT",
                    f"Net {nname!r} rated {cur:.2f} A has {len(narrow)} segment(s) below "
                    f"{req_w:.3f} mm (min={obs_min:.3f} mm)",
                    **viol,
                )

    # 4. Mounting-hole courtyard keepout radius.
    mounting_hole_issues: list[dict[str, Any]] = []
    for mh in mounting_holes:
        cy_r = mh.get("courtyard_radius_mm")
        if cy_r is not None and cy_r < mounting_hole_min_keepout_radius_mm:
            issue = {
                "refdes": mh["refdes"],
                "drill_mm": mh["drill_mm"],
                "courtyard_radius_mm": cy_r,
                "required_radius_mm": mounting_hole_min_keepout_radius_mm,
            }
            mounting_hole_issues.append(issue)
            _add(
                "MEDIUM",
                "MOUNTING_HOLE_KEEPOUT_SMALL",
                f"Mounting hole {mh['refdes']!r} courtyard radius {cy_r:.2f} mm < "
                f"{mounting_hole_min_keepout_radius_mm:.2f} mm fastener-head clearance",
                **issue,
            )

    # 5. Analog-to-power/clock parallel clearance check.
    analog_clearance_issues: list[dict[str, Any]] = []
    if analog_nets and power_or_clock_nets:
        a_set = set(analog_nets)
        p_set = set(power_or_clock_nets) - a_set
        for anet in sorted(a_set):
            for aseg in segments_by_net.get(anet, []):
                for pnet in sorted(p_set):
                    for pseg in segments_by_net.get(pnet, []):
                        if aseg["layer"] != pseg["layer"]:
                            continue
                        clr = _seg_distance(
                            (aseg["start"], aseg["end"]),
                            aseg["width_mm"],
                            (pseg["start"], pseg["end"]),
                            pseg["width_mm"],
                        )
                        if clr < min_analog_power_clearance_mm:
                            analog_clearance_issues.append(
                                {
                                    "layer": aseg["layer"],
                                    "analog_net": anet,
                                    "aggressor_net": pnet,
                                    "clearance_mm": round(clr, 4),
                                    "required_mm": min_analog_power_clearance_mm,
                                }
                            )
        if analog_clearance_issues:
            worst = min(analog_clearance_issues, key=lambda x: x["clearance_mm"])
            _add(
                "MEDIUM",
                "ANALOG_COUPLING_CLEARANCE_LOW",
                f"Analog net {worst['analog_net']!r} sits {worst['clearance_mm']:.3f} mm from "
                f"{worst['aggressor_net']!r} on {worst['layer']} (< {min_analog_power_clearance_mm:.2f} mm)",
                worst=worst,
                violation_count=len(analog_clearance_issues),
            )

    has_fail = any(f["severity"] in ("CRITICAL", "HIGH") for f in findings)
    return {
        "status": "FAIL" if has_fail else "PASS",
        "passed": not has_fail,
        "path": str(path),
        "zones": zone_reports,
        "plane_stitching": plane_stitching,
        "trace_current_violations": trace_current_violations,
        "thermal_relief_issues": thermal_relief_issues,
        "mounting_hole_issues": mounting_hole_issues,
        "analog_clearance_issues": analog_clearance_issues,
        "findings": findings,
        "issues": issues,
    }
