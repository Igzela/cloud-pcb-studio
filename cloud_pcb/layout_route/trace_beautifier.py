"""Post-route DRC-guarded trace beautifier and routing aesthetics metrics.

Board-agnostic module (UP-008): zero hardcoded refdes, net names, or board dimensions.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from typing import Any, Callable, Mapping, Sequence

from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
from kiutils.items.common import Position
from shapely.geometry import LineString as ShpLineString
from shapely.geometry import Point as ShpPoint

from cloud_pcb.layout_route.plane_and_pdn import (
    derive_board_bbox,
    pad_world_geom,
    self_check_board,
)


def measure_routing_aesthetics(board: Board) -> dict[str, Any]:
    """Measure trace corner angles, non-45° segments, foldbacks, and wirelength."""
    net_by_num = {n.number: n.name for n in board.nets if n.name}
    segs = [it for it in board.traceItems if isinstance(it, Segment)]
    by_nl: dict[tuple[str, int], list[tuple[tuple[float, float], tuple[float, float], float]]] = defaultdict(list)
    non_45 = 0
    wl = 0.0
    for s in segs:
        x1, y1, x2, y2 = float(s.start.X), float(s.start.Y), float(s.end.X), float(s.end.Y)
        dx, dy = x2 - x1, y2 - y1
        ln = math.hypot(dx, dy)
        if ln < 1e-6:
            continue
        wl += ln
        ang = math.degrees(math.atan2(abs(dy), abs(dx)))
        if min(abs(ang - 0.0), abs(ang - 45.0), abs(ang - 90.0)) > 1.5:
            non_45 += 1
        by_nl[(s.layer, int(s.net))].append(((round(x1, 4), round(y1, 4)), (round(x2, 4), round(y2, 4)), ln))

    zero_fb = acute = right = obtuse = straight = 0
    right_locs: list[dict[str, Any]] = []
    acute_locs: list[dict[str, Any]] = []
    for (lyr, nid), lst in by_nl.items():
        deg: dict[tuple[float, float], list[tuple[tuple[float, float], float]]] = defaultdict(list)
        for p1, p2, ln in lst:
            deg[p1].append((p2, ln))
            deg[p2].append((p1, ln))
        for pt, nbrs in deg.items():
            if len(nbrs) != 2:
                continue
            (a, la), (c, lc) = nbrs
            ux, uy = (a[0] - pt[0]) / la, (a[1] - pt[1]) / la
            vx, vy = (c[0] - pt[0]) / lc, (c[1] - pt[1]) / lc
            dot = max(-1.0, min(1.0, ux * vx + uy * vy))
            ang = math.degrees(math.acos(dot))
            if ang < 1.0:
                zero_fb += 1
                acute_locs.append({"layer": lyr, "net": net_by_num.get(nid, str(nid)), "x": pt[0], "y": pt[1], "angle": round(ang, 1)})
            elif ang < 85.0:
                acute += 1
                acute_locs.append({"layer": lyr, "net": net_by_num.get(nid, str(nid)), "x": pt[0], "y": pt[1], "angle": round(ang, 1)})
            elif ang <= 95.0:
                right += 1
                right_locs.append({"layer": lyr, "net": net_by_num.get(nid, str(nid)), "x": pt[0], "y": pt[1], "angle": round(ang, 1)})
            elif ang < 179.0:
                obtuse += 1
            else:
                straight += 1

    return {
        "segment_count": len(segs),
        "total_wirelength_mm": round(wl, 3),
        "non_45_segs": non_45,
        "zero_foldbacks": zero_fb,
        "acute_lt85": acute,
        "acute_total": zero_fb + acute,
        "right_angles_85_95": right,
        "obtuse_95_179": obtuse,
        "straight_180": straight,
        "remaining_acute_locs": acute_locs[:15],
        "remaining_right_locs": right_locs[:20],
    }


def beautify_board_traces(
    board: Board,
    *,
    board_bbox: tuple[float, float, float, float] | None = None,
    min_clearance_mm: float = 0.155,
    edge_pullback_mm: float = 0.45,
    net_clearances_mm: Mapping[str, float] | None = None,
    spur_max_len_mm: float = 0.05,
    miter_candidates_mm: Sequence[float] = (0.45, 0.40, 0.35, 0.28, 0.22, 0.15, 0.10, 0.08),
    npth_clearance_mm: float = 0.45,
    default_npth_drill_mm: float = 3.2,
    lvs_check_fn: Callable[[Board], Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Post-route DRC-guarded trace beautifier:

    1. Snap SES micro-gap vertices, drop zero-length segments, collapse collinear
       0° foldbacks, and merge 180° collinear splits.
    2. Prune non-pad dangling spurs shorter than ``spur_max_len_mm`` and clean up
       acute bends (<85°) when H/V/45° geometry and clearance permit.
    3. Miter 90° two-segment corners on copper layers into 45° chamfers guarded by
       ``min_clearance_mm`` (plus per-net ``net_clearances_mm``) and ``edge_pullback_mm``.
    4. Guard against LVS open/short regressions, reverting ``board.traceItems`` on failure.
    """
    bbox = board_bbox if board_bbox is not None else derive_board_bbox(board)
    xmin, ymin, xmax, ymax = bbox
    before = measure_routing_aesthetics(board)
    net_by_num = {n.number: n.name for n in board.nets if n.name}
    board_edge_clr = float(edge_pullback_mm)
    net_clr_map = dict(net_clearances_mm or {})

    # Snapshot baseline LVS state when using the built-in connectivity guard
    baseline_lvs: Mapping[str, Any] | None = None
    if lvs_check_fn is None:
        baseline_lvs = self_check_board(board, board_bbox=bbox)

    fixed_obstacles: dict[str, list[tuple[int, Any]]] = defaultdict(list)
    npth_obstacles: list[Any] = []
    anchored_geoms: dict[tuple[str, int], list[Any]] = defaultdict(list)
    anchored_centers: dict[tuple[str, int], set[tuple[float, float]]] = defaultdict(set)

    for fp in board.footprints:
        for p in fp.pads:
            px, py, pg = pad_world_geom(fp, p)
            if p.type == "np_thru_hole":
                d = float(p.drill.diameter) if p.drill and p.drill.diameter else default_npth_drill_mm
                npth_obstacles.append(ShpPoint(px, py).buffer(d / 2.0, resolution=20))
                continue
            nid = int(p.net.number) if (p.net and p.net.name) else 0
            if p.type == "thru_hole":
                for lyr in ("F.Cu", "B.Cu"):
                    fixed_obstacles[lyr].append((nid, pg))
                    if nid:
                        anchored_geoms[(lyr, nid)].append(pg.buffer(0.02))
                        anchored_centers[(lyr, nid)].add((round(px, 3), round(py, 3)))
            else:
                fixed_obstacles["F.Cu"].append((nid, pg))
                if nid:
                    anchored_geoms[("F.Cu", nid)].append(pg.buffer(0.02))
                    anchored_centers[("F.Cu", nid)].add((round(px, 3), round(py, 3)))

    vias: list[Via] = [it for it in board.traceItems if isinstance(it, Via)]
    for v in vias:
        vx, vy, vr = float(v.position.X), float(v.position.Y), float(v.size) / 2.0
        vg = ShpPoint(vx, vy).buffer(vr, resolution=20)
        nid = int(v.net)
        for lyr in ("F.Cu", "B.Cu"):
            fixed_obstacles[lyr].append((nid, vg))
            if nid:
                anchored_geoms[(lyr, nid)].append(vg.buffer(0.02))
                anchored_centers[(lyr, nid)].add((round(vx, 3), round(vy, 3)))

    recs: list[list[Any]] = []
    for it in board.traceItems:
        if isinstance(it, Segment):
            x1, y1 = float(it.start.X), float(it.start.Y)
            x2, y2 = float(it.end.X), float(it.end.Y)
            if math.hypot(x2 - x1, y2 - y1) >= 1e-4:
                recs.append([it.layer, int(it.net), float(it.width), x1, y1, x2, y2])

    def _pt_key(x: float, y: float) -> tuple[float, float]:
        return (round(x, 4), round(y, 4))

    def _snap_micro_vertices() -> None:
        canon: dict[tuple[str, int, tuple[float, float]], tuple[float, float]] = {}
        by_ln: dict[tuple[str, int], list[tuple[float, float]]] = defaultdict(list)
        for r in recs:
            by_ln[(r[0], r[1])].append((r[3], r[4]))
            by_ln[(r[0], r[1])].append((r[5], r[6]))
        for (lyr, nid), pts in by_ln.items():
            anchors = list(anchored_centers.get((lyr, nid), ()))
            reps: list[tuple[float, float]] = list(anchors)
            for px, py in pts:
                k = (lyr, nid, _pt_key(px, py))
                if k in canon:
                    continue
                found = None
                for rx, ry in reps:
                    if math.hypot(px - rx, py - ry) <= 0.0025:
                        found = (rx, ry)
                        break
                if found is None:
                    found = (round(px, 4), round(py, 4))
                    reps.append(found)
                canon[k] = found
        new_recs: list[list[Any]] = []
        for r in recs:
            x1, y1 = canon.get((r[0], r[1], _pt_key(r[3], r[4])), (r[3], r[4]))
            x2, y2 = canon.get((r[0], r[1], _pt_key(r[5], r[6])), (r[5], r[6]))
            if math.hypot(x2 - x1, y2 - y1) >= 0.0025:
                new_recs.append([r[0], r[1], r[2], x1, y1, x2, y2])
        recs[:] = new_recs

    _snap_micro_vertices()

    def _is_anchored(lyr: str, nid: int, x: float, y: float) -> bool:
        pt = ShpPoint(x, y)
        return any(g.contains(pt) or g.distance(pt) <= 0.01 for g in anchored_geoms.get((lyr, nid), ()))

    def _req_clr_for_net(nid: int) -> float:
        nname = net_by_num.get(nid, "")
        if nname in net_clr_map:
            return max(float(min_clearance_mm), float(net_clr_map[nname]) + 0.001)
        return float(min_clearance_mm)

    def _seg_geom(r: list[Any]) -> Any:
        return ShpLineString([(r[3], r[4]), (r[5], r[6])]).buffer(r[2] / 2.0, cap_style=1, resolution=12)

    def _seg_is_clear(
        lyr: str,
        nid: int,
        w: float,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        ignore_indices: set[int],
    ) -> bool:
        if math.hypot(x2 - x1, y2 - y1) < 1e-4:
            return False
        hw = w / 2.0
        if min(x1, x2) - hw < xmin + board_edge_clr or max(x1, x2) + hw > xmax - board_edge_clr:
            return False
        if min(y1, y2) - hw < ymin + board_edge_clr or max(y1, y2) + hw > ymax - board_edge_clr:
            return False
        req_clr = _req_clr_for_net(nid)
        g = ShpLineString([(x1, y1), (x2, y2)]).buffer(hw, cap_style=1, resolution=12)
        bx0, by0, bx1, by1 = g.bounds
        pad_b = req_clr + 0.25
        for obs_nid, obs_g in fixed_obstacles.get(lyr, ()):
            if obs_nid == nid:
                continue
            ox0, oy0, ox1, oy1 = obs_g.bounds
            if ox1 < bx0 - pad_b or ox0 > bx1 + pad_b or oy1 < by0 - pad_b or oy0 > by1 + pad_b:
                continue
            if float(g.distance(obs_g)) < req_clr:
                return False
        for np_g in npth_obstacles:
            ox0, oy0, ox1, oy1 = np_g.bounds
            if ox1 < bx0 - (npth_clearance_mm + 0.1) or ox0 > bx1 + (npth_clearance_mm + 0.1):
                continue
            if oy1 < by0 - (npth_clearance_mm + 0.1) or oy0 > by1 + (npth_clearance_mm + 0.1):
                continue
            if float(g.distance(np_g)) < npth_clearance_mm:
                return False
        for j, other in enumerate(recs):
            if other is None or j in ignore_indices or other[0] != lyr or other[1] == nid:
                continue
            ow = other[2] / 2.0
            ox0 = min(other[3], other[5]) - ow
            ox1 = max(other[3], other[5]) + ow
            oy0 = min(other[4], other[6]) - ow
            oy1 = max(other[4], other[6]) + ow
            other_req = max(req_clr, _req_clr_for_net(other[1]))
            pb = other_req + 0.05
            if ox1 < bx0 - pb or ox0 > bx1 + pb or oy1 < by0 - pb or oy0 > by1 + pb:
                continue
            if float(g.distance(_seg_geom(other))) < other_req:
                return False
        return True

    def _is_45_grid(x1: float, y1: float, x2: float, y2: float) -> bool:
        ang = math.degrees(math.atan2(abs(y2 - y1), abs(x2 - x1)))
        return min(abs(ang - 0.0), abs(ang - 45.0), abs(ang - 90.0)) <= 1.2

    def _build_adj() -> dict[tuple[str, int, tuple[float, float]], list[tuple[int, tuple[float, float]]]]:
        adj: dict[tuple[str, int, tuple[float, float]], list[tuple[int, tuple[float, float]]]] = defaultdict(list)
        for i, r in enumerate(recs):
            p1, p2 = _pt_key(r[3], r[4]), _pt_key(r[5], r[6])
            adj[(r[0], r[1], p1)].append((i, p2))
            adj[(r[0], r[1], p2)].append((i, p1))
        return adj

    def _dedup_exact() -> int:
        seen: set[tuple[Any, ...]] = set()
        kept: list[list[Any]] = []
        removed = 0
        for r in recs:
            p1, p2 = _pt_key(r[3], r[4]), _pt_key(r[5], r[6])
            if p1 == p2:
                removed += 1
                continue
            a, b = (p1, p2) if p1 <= p2 else (p2, p1)
            k = (r[0], r[1], round(r[2], 4), a, b)
            if k in seen:
                removed += 1
                continue
            seen.add(k)
            kept.append(r)
        recs[:] = kept
        return removed

    foldbacks_collapsed = 0
    collinear_merged = 0
    spurs_pruned = 0
    acutes_fixed = 0
    miters_applied = 0
    miters_skipped = 0

    def _run_cleanup_fixed_point() -> None:
        nonlocal foldbacks_collapsed, collinear_merged, spurs_pruned
        for _ in range(12):
            changed = False
            if _dedup_exact():
                changed = True
            adj = _build_adj()
            drop_idx: set[int] = set()
            add_recs: list[list[Any]] = []
            for (lyr, nid, pt), nbrs in adj.items():
                if len(nbrs) == 1:
                    si, other_pt = nbrs[0]
                    seg_len = math.hypot(other_pt[0] - pt[0], other_pt[1] - pt[1])
                    if si not in drop_idx and seg_len < spur_max_len_mm and not _is_anchored(lyr, nid, pt[0], pt[1]):
                        drop_idx.add(si)
                        spurs_pruned += 1
                        changed = True
                elif len(nbrs) == 2:
                    (i1, a), (i2, c) = nbrs
                    if i1 in drop_idx or i2 in drop_idx or i1 == i2:
                        continue
                    r1, r2 = recs[i1], recs[i2]
                    if abs(r1[2] - r2[2]) > 1e-4:
                        continue
                    la = math.hypot(a[0] - pt[0], a[1] - pt[1])
                    lc = math.hypot(c[0] - pt[0], c[1] - pt[1])
                    if la < 1e-5 or lc < 1e-5:
                        continue
                    ux, uy = (a[0] - pt[0]) / la, (a[1] - pt[1]) / la
                    vx, vy = (c[0] - pt[0]) / lc, (c[1] - pt[1]) / lc
                    dot = max(-1.0, min(1.0, ux * vx + uy * vy))
                    ang = math.degrees(math.acos(dot))
                    if ang > 179.0 and not _is_anchored(lyr, nid, pt[0], pt[1]):
                        drop_idx.update((i1, i2))
                        if math.hypot(c[0] - a[0], c[1] - a[1]) >= 1e-4:
                            add_recs.append([lyr, nid, r1[2], a[0], a[1], c[0], c[1]])
                        collinear_merged += 1
                        changed = True
                    elif ang < 1.0 and not _is_anchored(lyr, nid, pt[0], pt[1]):
                        drop_idx.update((i1, i2))
                        if math.hypot(c[0] - a[0], c[1] - a[1]) >= 1e-4:
                            add_recs.append([lyr, nid, r1[2], a[0], a[1], c[0], c[1]])
                        foldbacks_collapsed += 1
                        changed = True
                    elif ang < 1.0 and _is_anchored(lyr, nid, pt[0], pt[1]):
                        if abs(la - lc) < 1e-4:
                            drop_idx.add(i2)
                            foldbacks_collapsed += 1
                            changed = True
                        elif la > lc:
                            drop_idx.update((i1, i2))
                            add_recs.append([lyr, nid, r1[2], pt[0], pt[1], c[0], c[1]])
                            add_recs.append([lyr, nid, r1[2], c[0], c[1], a[0], a[1]])
                            foldbacks_collapsed += 1
                            changed = True
                        else:
                            drop_idx.update((i1, i2))
                            add_recs.append([lyr, nid, r1[2], pt[0], pt[1], a[0], a[1]])
                            add_recs.append([lyr, nid, r1[2], a[0], a[1], c[0], c[1]])
                            foldbacks_collapsed += 1
                            changed = True
            if not changed:
                break
            recs[:] = [r for i, r in enumerate(recs) if i not in drop_idx] + add_recs

    # Pass 1: Cleanup foldbacks, collinear splits & dangling spurs
    _run_cleanup_fixed_point()

    # Pass 2: Handle remaining acute (<85°) corners by shortcutting or beveling
    for _ in range(3):
        adj = _build_adj()
        did_any = False
        for (lyr, nid, pt), nbrs in list(adj.items()):
            if len(nbrs) != 2:
                continue
            (i1, a), (i2, c) = nbrs
            if i1 >= len(recs) or i2 >= len(recs) or i1 == i2:
                continue
            r1, r2 = recs[i1], recs[i2]
            if r1 is None or r2 is None or abs(r1[2] - r2[2]) > 1e-4:
                continue
            if _is_anchored(lyr, nid, pt[0], pt[1]):
                continue
            la = math.hypot(a[0] - pt[0], a[1] - pt[1])
            lc = math.hypot(c[0] - pt[0], c[1] - pt[1])
            if la < 1e-5 or lc < 1e-5:
                continue
            ux, uy = (a[0] - pt[0]) / la, (a[1] - pt[1]) / la
            vx, vy = (c[0] - pt[0]) / lc, (c[1] - pt[1]) / lc
            ang = math.degrees(math.acos(max(-1.0, min(1.0, ux * vx + uy * vy))))
            if not (1.0 <= ang < 85.0):
                continue
            w = r1[2]
            if _is_45_grid(a[0], a[1], c[0], c[1]) and _seg_is_clear(lyr, nid, w, a[0], a[1], c[0], c[1], {i1, i2}):
                recs[i1] = [lyr, nid, w, a[0], a[1], c[0], c[1]]
                recs[i2] = None
                acutes_fixed += 1
                did_any = True
                continue
            max_d = 0.48 * min(la, lc)
            for cand in [0.45, 0.35, 0.25, 0.15, 0.10]:
                d = min(cand, max_d)
                if d < 0.08:
                    continue
                q1 = (pt[0] + ux * d, pt[1] + uy * d)
                q2 = (pt[0] + vx * d, pt[1] + vy * d)
                if _is_45_grid(q1[0], q1[1], q2[0], q2[1]) and _seg_is_clear(lyr, nid, w, q1[0], q1[1], q2[0], q2[1], {i1, i2}):
                    recs[i1] = [lyr, nid, w, a[0], a[1], q1[0], q1[1]]
                    recs[i2] = [lyr, nid, w, q2[0], q2[1], c[0], c[1]]
                    recs.append([lyr, nid, w, q1[0], q1[1], q2[0], q2[1]])
                    acutes_fixed += 1
                    did_any = True
                    break
        recs[:] = [r for r in recs if r is not None]
        if not did_any:
            break
        _run_cleanup_fixed_point()

    # Pass 3: Miter 90° free-routing corners into DRC-clean 45° chamfers
    for _pass in range(2):
        adj = _build_adj()
        used_idx: set[int] = set()
        drop_list: set[int] = set()
        add_list: list[list[Any]] = []
        did_miter = False
        for (lyr, nid, pt), nbrs in adj.items():
            if len(nbrs) != 2:
                continue
            (i1, a), (i2, c) = nbrs
            if i1 in used_idx or i2 in used_idx or i1 == i2:
                continue
            r1, r2 = recs[i1], recs[i2]
            if abs(r1[2] - r2[2]) > 1e-4:
                continue
            la = math.hypot(a[0] - pt[0], a[1] - pt[1])
            lc = math.hypot(c[0] - pt[0], c[1] - pt[1])
            if la < 1e-4 or lc < 1e-4:
                continue
            ux, uy = (a[0] - pt[0]) / la, (a[1] - pt[1]) / la
            vx, vy = (c[0] - pt[0]) / lc, (c[1] - pt[1]) / lc
            ang = math.degrees(math.acos(max(-1.0, min(1.0, ux * vx + uy * vy))))
            if not (85.0 <= ang <= 95.0):
                continue
            if _is_anchored(lyr, nid, pt[0], pt[1]):
                miters_skipped += 1
                continue
            w = r1[2]
            max_d = 0.45 * min(la, lc)
            cands: list[float] = []
            for base in miter_candidates_mm:
                d = min(float(base), max_d)
                if d >= 0.06 and (not cands or abs(d - cands[-1]) > 1e-3):
                    cands.append(d)
            if not cands:
                miters_skipped += 1
                continue
            accepted = False
            for d in cands:
                q1 = (round(pt[0] + ux * d, 4), round(pt[1] + uy * d, 4))
                q2 = (round(pt[0] + vx * d, 4), round(pt[1] + vy * d, 4))
                if not _is_45_grid(q1[0], q1[1], q2[0], q2[1]):
                    continue
                if not _seg_is_clear(lyr, nid, w, q1[0], q1[1], q2[0], q2[1], {i1, i2}):
                    continue
                drop_list.update((i1, i2))
                used_idx.update((i1, i2))
                add_list.append([lyr, nid, w, a[0], a[1], q1[0], q1[1]])
                add_list.append([lyr, nid, w, q1[0], q1[1], q2[0], q2[1]])
                add_list.append([lyr, nid, w, q2[0], q2[1], c[0], c[1]])
                miters_applied += 1
                did_miter = True
                accepted = True
                break
            if not accepted:
                miters_skipped += 1
        if not did_miter:
            break
        recs[:] = [r for i, r in enumerate(recs) if i not in drop_list] + add_list
        _run_cleanup_fixed_point()

    _run_cleanup_fixed_point()

    orig_traces = list(board.traceItems)
    new_traces: list[Any] = [it for it in board.traceItems if not isinstance(it, Segment)]
    for lyr, nid, w, x1, y1, x2, y2 in recs:
        new_traces.append(
            Segment(
                start=Position(X=round(x1, 4), Y=round(y1, 4)),
                end=Position(X=round(x2, 4), Y=round(y2, 4)),
                width=w,
                layer=lyr,
                net=nid,
                tstamp=str(uuid.uuid4()),
            )
        )
    board.traceItems = new_traces
    after = measure_routing_aesthetics(board)

    pad_exit_90 = 0
    free_route_90 = 0
    name_to_nid = {n.name: n.number for n in board.nets if n.name}
    for loc in after["remaining_right_locs"]:
        nid = name_to_nid.get(loc["net"], 0)
        if _is_anchored(loc["layer"], nid, loc["x"], loc["y"]):
            pad_exit_90 += 1
        else:
            free_route_90 += 1
    after["right_angles_on_pad_centers"] = pad_exit_90
    after["right_angles_free_routing"] = free_route_90

    if lvs_check_fn is not None:
        lvs_chk = lvs_check_fn(board)
        if lvs_chk.get("lvs_opens", 0) > 0 or lvs_chk.get("short_violations", 0) > 0:
            board.traceItems = orig_traces
            raise RuntimeError(
                f"beautify_board_traces caused LVS regression: opens={lvs_chk.get('open_nets')}, shorts={lvs_chk.get('short_violations')}"
            )
    else:
        assert baseline_lvs is not None
        lvs_chk = self_check_board(board, board_bbox=bbox)
        if (
            lvs_chk["lvs_opens"] > baseline_lvs["lvs_opens"]
            or lvs_chk["short_violations"] > baseline_lvs["short_violations"]
        ):
            board.traceItems = orig_traces
            raise RuntimeError(
                f"beautify_board_traces caused LVS regression: opens={lvs_chk['open_nets']}, shorts={lvs_chk['short_violations']}"
            )

    return {
        "before": before,
        "after": after,
        "operations": {
            "foldbacks_collapsed": foldbacks_collapsed,
            "collinear_merged": collinear_merged,
            "spurs_pruned": spurs_pruned,
            "acutes_fixed": acutes_fixed,
            "miters_applied": miters_applied,
            "miters_skipped": miters_skipped,
        },
    }
