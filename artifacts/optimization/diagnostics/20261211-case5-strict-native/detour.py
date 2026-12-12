"""Screen an off-axis /U2D_N two-via detour using the frozen geometry order."""
import argparse
import json
import math
from collections import Counter
from itertools import combinations
from pathlib import Path

from kiutils.board import Board
from kiutils.items.gritems import GrLine
from shapely import prepare
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polygonize, substring, unary_union

from bounds import (
    EDGE, EXTRA, GAP, NEG, POS, REFERENCE, VIA_RADIUS, WIDTH, centerline,
    measure_differential_paths, real_reference, sha, terminal_land,
    vector_clearance, without_saved_ground_fill, _keepout_polygon,
)


GRID = .1
MIN_LEAD = .38
MAX_LEAD = .85
VIA_GAP = max(2 * VIA_RADIUS + GAP, .30 + .25) + EXTRA
VIA_REFERENCE_MARGIN = .55
DRILL = .30
LAYERS = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
EXPECTED = [
    "5acb14e3494330346c1dcb4b5612bda4b1b086e11e59e433f8acb5783a316ab6",
    "a063037c183e30022de603dbf52ee054ea3c72ced1ae79e95b19666c79a2c078",
    "da5c2ccfcd187f20b17b5f553b3732b7d555b5decb7446ed0992b9aa24c4dc32",
]


def free_region(obstacles, radius, clip):
    return clip.difference(unary_union(list(vector_clearance(obstacles, NEG, radius, clip).values())))


def via_explicit_keepouts(board, report):
    zones = [Polygon([(pos.X, pos.Y) for pos in polygon.coordinates])
             for zone in board.zones if zone.keepoutSettings and zone.keepoutSettings.vias == "not_allowed"
             for polygon in zone.polygons]
    zones.extend(_keepout_polygon(row) for row in report["keepouts"] if row.get("dsn_kind") == "via_keepout")
    return unary_union(zones)


def original_anchor_positions(trace):
    positions = [trace.project(Point(xy)) for xy in trace.coords]
    positions.extend(index * GRID for index in range(1, math.floor(trace.length / GRID)))
    return [(t, trace.interpolate(t)) for t in sorted(set(positions)) if EXTRA < t < trace.length - EXTRA]


def centers(region):
    x0, y0, x1, y1 = region.bounds
    prepare(region)
    return [point for ix in range(math.ceil(x0 / GRID), math.floor(x1 / GRID) + 1)
            for iy in range(math.ceil(y0 / GRID), math.floor(y1 / GRID) + 1)
            if region.covers(point := Point(round(ix * GRID, 6), round(iy * GRID, 6)))]


def top_leads(vias, anchors, available, reference):
    prepare(available)
    leads = []
    for i, via in enumerate(vias):
        via_moat = via.buffer(VIA_REFERENCE_MARGIN)
        for chainage, anchor in anchors:
            length = via.distance(anchor)
            if not MIN_LEAD <= length <= MAX_LEAD:
                continue
            wire = LineString([anchor, via])
            if available.covers(wire):
                lead_loss = wire.difference(via_moat).difference(reference).length
                leads.append((chainage, i, wire, lead_loss))
    return sorted(leads, key=lambda row: (row[0], row[1]))


def ellipse_bends(a, b, length):
    spacing = a.distance(b)
    if length <= spacing:
        return
    cosine, sine = (b.x - a.x) / spacing, (b.y - a.y) / spacing
    semi_major, semi_minor = length / 2, math.sqrt(length * length - spacing * spacing) / 2
    cx, cy = (a.x + b.x) / 2, (a.y + b.y) / 2
    for j in range(32):
        theta = j * math.tau / 32
        h, v = semi_major * math.cos(theta), semi_minor * math.sin(theta)
        cross = Point(round(cx + h * cosine - v * sine, 6), round(cy + h * sine + v * cosine, 6))
        one, two = a.distance(cross), b.distance(cross)
        if min(one, two) >= .40 and one * one + two * two <= spacing * spacing + 1e-8:
            yield cross


def disturbed_old_track(trace, first, last, via1, via2):
    untouched = unary_union([substring(trace, 0, first), substring(trace, last, trace.length)])
    away_from_splices = unary_union([substring(trace, 0, max(0, first - .45)),
                                      substring(trace, min(trace.length, last + .45), trace.length)])
    return untouched, away_from_splices


def mk_candidates(vias, leads, trace, bottom, reference, wanted, barrel):
    counts = Counter()
    prepare(bottom)
    best = []
    for (t1, i, front1, loss1), (t2, j, front2, loss2) in combinations(leads, 2):
        if t2 - t1 < VIA_GAP:
            continue
        new_top_length = front1.length + front2.length
        wanted_bottom = wanted - barrel - (trace.length - (t2 - t1)) - new_top_length
        if wanted_bottom < .80:
            continue
        via1, via2 = vias[i], vias[j]
        separation = via1.distance(via2)
        if separation < VIA_GAP or wanted_bottom <= separation:
            continue
        if front1.distance(front2) < WIDTH + .10 or front1.distance(via2) < WIDTH / 2 + VIA_RADIUS + .10 or front2.distance(via1) < WIDTH / 2 + VIA_RADIUS + .10:
            continue
        untouched, outside_splices = disturbed_old_track(trace, t1, t2, via1, via2)
        if min(via1.distance(untouched), via2.distance(untouched)) < VIA_RADIUS + WIDTH / 2 + .02:
            continue
        if min(front1.distance(outside_splices), front2.distance(outside_splices)) < WIDTH + .02:
            continue
        counts["eligible_distinct_via_pairs_with_leads"] += 1
        exclusion = unary_union([via1.buffer(VIA_REFERENCE_MARGIN), via2.buffer(VIA_REFERENCE_MARGIN)])
        for bend in ellipse_bends(via1, via2, wanted_bottom):
            counts["tested_ellipse_bends"] += 1
            b_line = LineString([via1, bend, via2])
            if not bottom.covers(b_line):
                continue
            counts["geometrically_feasible"] += 1
            bottom_loss = b_line.difference(exclusion).difference(reference).length
            if loss1 + loss2 + bottom_loss < 1e-7:
                counts["no_saved_reference_gap_outside_transition"] += 1
            order = (round(loss1 + loss2 + bottom_loss, 9), round(new_top_length, 9), -round(separation, 9),
                     tuple(front1.coords[0]), tuple(via1.coords[0]), tuple(bend.coords[0]),
                     tuple(via2.coords[0]), tuple(front2.coords[0]))
            if len(best) >= 5 and order >= best[-1][0]:
                continue
            route = {"first_chainage_mm": t1, "last_chainage_mm": t2,
                     "front_leads_xy_mm": [list(front1.coords), list(front2.coords)],
                     "bottom_xy_mm": list(b_line.coords), "via_spacing_mm": separation,
                     "prior_replaced_path_mm": t2 - t1, "new_top_leads_mm": new_top_length,
                     "new_bottom_path_mm": b_line.length,
                     "candidate_nominal_n_length_mm": trace.length - (t2 - t1) + new_top_length + b_line.length + barrel,
                     "missing_saved_reference_mm": {"F.Cu": loss1 + loss2, "B.Cu": bottom_loss}}
            best.append((order, route))
            best.sort(key=lambda row: row[0])
            del best[5:]
    return counts, [route for _, route in best]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("spec", type=Path)
    parser.add_argument("original_report", type=Path)
    args = parser.parse_args()
    inputs = [sha(path) for path in (args.board, args.spec, args.original_report)]
    if inputs != EXPECTED:
        raise ValueError("inputs do not match frozen Case 5 manifests")
    board = Board.from_file(str(args.board))
    spec = json.loads(args.spec.read_text())
    report = json.loads(args.original_report.read_text())
    pair, = [item for item in measure_differential_paths(board, spec)["pairs"] if item["pos_net"] == POS]
    source = LineString([entry[1:] for entry in centerline(board, pair, NEG)])
    path = centerline(board, pair, POS)
    barrel = pair["paths"][POS]["length_mm"] - sum(
        math.dist(a[1:], b[1:]) for a, b in zip(path, path[1:]))
    outline, = list(polygonize([
        LineString([(item.start.X, item.start.Y), (item.end.X, item.end.Y)])
        for item in board.graphicItems if isinstance(item, GrLine) and item.layer == "Edge.Cuts"
    ]))
    lands = unary_union([terminal_land(board, ref, pin) for net in (POS, NEG) for ref, pin in spec["nets"][net]])
    windows = box(40.0, 10.0, 42.4, 11.5)
    trace_domain = windows.intersection(outline.buffer(-EDGE - WIDTH / 2 - EXTRA)).difference(lands.buffer(WIDTH / 2 + EXTRA))
    via_domain = windows.intersection(outline.buffer(-EDGE - VIA_RADIUS - EXTRA)).difference(lands.buffer(VIA_RADIUS + EXTRA))
    via_domain = via_domain.difference(via_explicit_keepouts(board, report))
    ordinary = without_saved_ground_fill(board, report, LAYERS)
    top = free_region(ordinary["F.Cu"], WIDTH / 2, trace_domain)
    bottom = free_region(ordinary["B.Cu"], WIDTH / 2, trace_domain)
    via_region = via_domain
    for layer in LAYERS:
        via_region = free_region(ordinary[layer], VIA_RADIUS, via_region)
    via_region = via_region.intersection(top).intersection(bottom)
    vias = centers(via_region)
    anchors = original_anchor_positions(source)
    leads = top_leads(vias, anchors, top, real_reference(board, "In1.Cu").buffer(-REFERENCE))
    counts, top_candidates = mk_candidates(vias, leads, source, bottom, real_reference(board, "In2.Cu").buffer(-REFERENCE),
                                           pair["paths"][POS]["length_mm"], barrel)
    print(json.dumps({"inputs": inputs, "eligible_via_centers": len(vias), "split_points": len(anchors),
                      "viable_top_leads": len(leads), "original_positive_mm": pair["paths"][POS]["length_mm"],
                      "original_negative_mm": source.length, "via_barrel_total_mm": barrel,
                      "allowed_nominal_skew_mm": pair["max_skew_mm"], "counts": counts,
                      "top_candidates": top_candidates}, indent=2))


if __name__ == "__main__":
    main()
