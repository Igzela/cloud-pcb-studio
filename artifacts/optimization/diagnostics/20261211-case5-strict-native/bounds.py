"""Screen a via-free /U2D corridor and fresh layer transitions on fixed saved copper."""
import argparse
import hashlib
import json
import math
from collections import defaultdict
from copy import copy
from itertools import combinations
from pathlib import Path

import networkx as nx
from kiutils.board import Board
from kiutils.items.brditems import Via
from kiutils.items.gritems import GrLine
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polygonize, unary_union

from cloud_pcb.general_solver.direct_repair import _board_obstacles, _keepout_polygon
from cloud_pcb.general_solver.geometry import via_barrel_length_mm
from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad
from cloud_pcb.verify_gate.differential_paths import _trace_graph, measure_differential_paths
from cloud_pcb.verify_gate.reference_pours import _collect_fills

POS = "/U2D_P"
NEG = "/U2D_N"
GAP = .20
EXTRA = .001
WIDTH = .28
REFERENCE = .10
VIA_RADIUS = .25
EDGE = .5


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def polygons(geometry):
    if geometry.is_empty:
        return []
    if geometry.geom_type == "Polygon":
        return [geometry]
    if hasattr(geometry, "geoms"):
        return [polygon for part in geometry.geoms for polygon in polygons(part)]
    return []


def lines(geometry):
    if geometry.is_empty:
        return []
    if geometry.geom_type == "LineString":
        return [geometry]
    if hasattr(geometry, "geoms"):
        return [line for part in geometry.geoms for line in lines(part)]
    return []


def centerline(board, pair, net):
    entry = pair["paths"][net]
    graph = _trace_graph(board, next(item.number for item in board.nets if item.name == net))
    start, end = (tuple(row["route_vertex"]) for row in entry["terminals"])
    path = nx.shortest_path(graph, start, end)
    return path


def terminal_land(board, reference, pin):
    footprint, pad = [(fp, p) for fp in board.footprints if fp.properties.get("Reference") == reference
                      for p in fp.pads if p.number == pin][0]
    return _pad_world_polygon_kicad(footprint, pad)


def vector_clearance(items, net, radius, clip, extra=EXTRA):
    blocks = defaultdict(list)
    for item in items:
        if item.net == net:
            continue
        distance = (radius + GAP + extra + item.extra_radius_mm) / math.cos(math.pi / 128)
        if not item.geometry.envelope.buffer(distance, quad_segs=4).envelope.intersects(clip):
            continue
        grown = item.geometry.buffer(distance, quad_segs=32)
        if grown.intersects(clip):
            blocks[item.net or "<drill or keepout>"].append(grown)
    return {name: unary_union(geometries) for name, geometries in blocks.items()}


def component_analysis(free, left, right):
    indexed = []
    for polygon in polygons(free):
        a, b = polygon.intersection(left).length, polygon.intersection(right).length
        if a > 1e-8 or b > 1e-8:
            indexed.append(dict(left_mm=a, right_mm=b, area_mm2=polygon.area, bounds_mm=polygon.bounds))
    return dict(number_components=len(polygons(free)),
                route_exists_in_model=any(row["left_mm"] > 1e-8 and row["right_mm"] > 1e-8 for row in indexed),
                launch_components=indexed)


def real_reference(board, layer):
    fills, issues, global_errors = _collect_fills(board, "GND")
    if issues.get(layer) or global_errors or not fills.get(layer):
        raise ValueError("missing saved GND identity on " + layer)
    return unary_union(fills[layer])


def without_saved_ground_fill(board, report, layers):
    stripped = copy(board)
    stripped.zones = []
    for original in board.zones:
        zone = copy(original)
        if not zone.keepoutSettings and zone.netName == "GND":
            zone.filledPolygons = [fill for fill in zone.filledPolygons if fill.layer not in layers]
        stripped.zones.append(zone)
    _, obstacles = _board_obstacles(stripped, report["keepouts"])
    return obstacles


def direct_via_pair_span(bottom_free, via_region, track):
    """Measure how far two direct F.Cu landing centers can share one B.Cu pocket."""
    rows = []
    for component in polygons(bottom_free):
        landings = via_region.intersection(component).intersection(track)
        segments = lines(landings)
        if not segments:
            continue
        vertices = list(dict.fromkeys(point for segment in segments for point in segment.coords))
        candidates = combinations(vertices, 2)
        outermost = max(candidates, key=lambda pair: math.dist(*pair), default=None)
        if outermost:
            rows.append({
                "direct_landing_span_mm": math.dist(*outermost),
                "outermost_xy_mm": outermost,
                "direct_landing_length_mm": landings.length,
                "bottom_component_area_mm2": component.area,
                "arc_substitution_length_mm": abs(track.project(Point(outermost[0])) - track.project(Point(outermost[1]))),
            })
    return sorted(rows, key=lambda row: -row["direct_landing_span_mm"])


def reachable_via_pair_span(bottom_free, via_region):
    """Upper bound on pair separation after adding front-layer branches."""
    spans = []
    for component in polygons(bottom_free):
        hull = via_region.intersection(component).convex_hull
        if hull.geom_type != "Polygon" or hull.is_empty:
            continue
        vertices = list(hull.exterior.coords)[:-1]
        spans.append(max((math.dist(*pair) for pair in combinations(vertices, 2)), default=0.))
    return max(spans, default=0.)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("spec", type=Path)
    parser.add_argument("original_report", type=Path)
    args = parser.parse_args()

    input_hashes = {"board_sha256": sha(args.board), "spec_sha256": sha(args.spec),
                    "router_report_sha256": sha(args.original_report)}
    expected = {
        "board_sha256": "5acb14e3494330346c1dcb4b5612bda4b1b086e11e59e433f8acb5783a316ab6",
        "spec_sha256": "a063037c183e30022de603dbf52ee054ea3c72ced1ae79e95b19666c79a2c078",
        "router_report_sha256": "da5c2ccfcd187f20b17b5f553b3732b7d555b5decb7446ed0992b9aa24c4dc32",
    }
    if input_hashes != expected:
        raise ValueError("saved board, spec or router report does not match the frozen input manifest")
    board = Board.from_file(str(args.board))
    spec = json.loads(args.spec.read_text())
    report = json.loads(args.original_report.read_text())
    pair, = [item for item in measure_differential_paths(board, spec)["pairs"] if item["pos_net"] == POS]
    path = centerline(board, pair, POS)
    copper_outline, = list(polygonize([
        LineString([(item.start.X, item.start.Y), (item.end.X, item.end.Y)])
        for item in board.graphicItems if isinstance(item, GrLine) and item.layer == "Edge.Cuts"
    ]))
    bounds = copper_outline.buffer(-EDGE - WIDTH / 2 - EXTRA)
    terminal_copper = unary_union([terminal_land(board, ref, pin)
                                   for net in (POS, NEG) for ref, pin in spec["nets"][net]])
    lands = terminal_copper.buffer(WIDTH / 2 + EXTRA)
    left_points = [row[1:] for row in path[:next(i for i, row in enumerate(path) if row[0] != "F.Cu")]]
    right_points = [row[1:] for row in path[1 + max(i for i, row in enumerate(path) if row[0] != "F.Cu"):]]
    left, right = LineString(left_points), LineString(right_points)
    first_anchor, last_anchor = Point(left.coords[-1]), Point(right.coords[0])
    original_turns = [via for via in board.traceItems if isinstance(via, Via)
                      and via.net == next(n.number for n in board.nets if n.name == POS)]
    barrels = [via_barrel_length_mm(board, via) for via in original_turns]
    both_front_minimum = Point(path[0][1:]).distance(Point(path[-1][1:]))
    preserved_negative = pair["paths"][NEG]["length_mm"]
    released_ground_all = without_saved_ground_fill(board, report, ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"])
    _, obstacles = _board_obstacles(board, report["keepouts"])
    board.traceItems = [item for item in board.traceItems if item not in original_turns]
    _, without_pos_vias = _board_obstacles(board, report["keepouts"])
    released_ground_front = without_saved_ground_fill(board, report, ["F.Cu"])
    reference = real_reference(board, "In1.Cu").buffer(-REFERENCE)
    study = {
        **input_hashes,
        "configuration": {"added_trace_width_mm": WIDTH, "fixed_copper_keepout_mm": GAP,
                          "manufacturing_edge_mm": EDGE, "new_reference_projection_inset_mm": REFERENCE,
                          "centerline_extra_mm": EXTRA, "fresh_via_diameter_mm": 2 * VIA_RADIUS},
        "path_lengths_mm": {"positive_centerline": pair["paths"][POS]["length_mm"], "negative_centerline": preserved_negative,
                            "allowed_skew": pair["max_skew_mm"], "two_barrels": barrels,
                            "via_free_positive_euclidean_lower_bound": both_front_minimum,
                            "unavoidable_skew_lower_bound_if_negative_fixed": both_front_minimum - preserved_negative,
                            "minimum_negative_extension_even_with_ideal_positive_mm":
                                max(0., both_front_minimum - preserved_negative - pair["max_skew_mm"]),
                            "required_N_planar_extension_with_two_new_vias_if_P_fixed_mm":
                                [pair["paths"][POS]["length_mm"] - preserved_negative - sum(barrels)
                                 + tolerance * pair["max_skew_mm"] for tolerance in (-1, 1)]},
        "via_removal_route_anchors_mm": {"left_landing": left_points, "right_landing": right_points},
        "front_corridor": {},
    }
    clips = {
        "wide_connector_corridor": box(37.75, 6.5, 47.0, 13.8),
        "entire_board": bounds,
    }
    for name, clip in clips.items():
        clip = clip.intersection(bounds).difference(lands)
        foreign = vector_clearance(without_pos_vias["F.Cu"], POS, WIDTH / 2, clip)
        free = clip.difference(unary_union(list(foreign.values())))
        ref = free.intersection(reference)
        conditional_foreign = vector_clearance(released_ground_front["F.Cu"], POS, WIDTH / 2, clip)
        conditional_f = clip.difference(unary_union(list(conditional_foreign.values())))
        study["front_corridor"][name] = {
            "unrestricted_reference": component_analysis(free, left, right),
            "continuous_reference": component_analysis(ref, left, right),
            "conditional_front_ground_refill": {
                "unrestricted_reference": component_analysis(conditional_f, left, right),
                "existing_adjacent_reference": component_analysis(conditional_f.intersection(reference), left, right),
            },
            "straight_landing_blockers": [
                dict(net=net, blocked_length_mm=LineString([first_anchor, last_anchor]).intersection(blocker).length)
                for net, blocker in sorted(foreign.items())
                if blocker.intersects(LineString([first_anchor, last_anchor]))
            ],
        }
    # New vias on the entirely top-layer mate are a separate hypothesis. Test
    # unused F→B via landing area while retaining all saved copper and holes.
    clip = box(37.75, 6.5, 47.0, 13.8).intersection(copper_outline.buffer(-EDGE - VIA_RADIUS - EXTRA))
    explicit_via_keepouts = [_keepout_polygon(row) for row in report["keepouts"] if row.get("dsn_kind") == "via_keepout"]
    explicit_via_keepouts.extend(Polygon([(pos.X, pos.Y) for pos in polygon.coordinates])
                                 for zone in board.zones if zone.keepoutSettings and zone.keepoutSettings.vias == "not_allowed"
                                 for polygon in zone.polygons)
    via_exclusions = unary_union([terminal_copper.buffer(VIA_RADIUS + EXTRA), *explicit_via_keepouts])
    via_forbidden = {}
    all_blockers = {}
    for layer, items in obstacles.items():
        copper = vector_clearance(items, NEG, VIA_RADIUS, clip)
        via_forbidden[layer] = {net: item.intersection(clip).area for net, item in copper.items()}
        all_blockers[layer] = unary_union(list(copper.values()))
    via_free = clip.difference(unary_union(list(all_blockers.values()))).difference(via_exclusions)
    top = clips["wide_connector_corridor"].intersection(bounds)
    top_forbidden = vector_clearance(obstacles["F.Cu"], NEG, WIDTH / 2, top)
    top_free = top.difference(unary_union(list(top_forbidden.values()))).difference(lands)
    bottom_forbidden = vector_clearance(obstacles["B.Cu"], NEG, WIDTH / 2, top)
    bottom_free = top.difference(unary_union(list(bottom_forbidden.values()))).difference(lands)
    neg_path = centerline(board, pair, NEG)
    source_on_top = LineString([row[1:] for row in neg_path])
    top_connected = unary_union([piece for piece in polygons(top_free)
                                 if piece.intersection(source_on_top).length > 1e-8])
    ref_bottom = real_reference(board, "In2.Cu").buffer(-REFERENCE)
    zones = via_free.intersection(top_connected).intersection(bottom_free)
    ref_zones = zones.intersection(ref_bottom)
    conditional_via_blockers = [unary_union(list(vector_clearance(items, NEG, VIA_RADIUS, clip).values()))
                                for items in released_ground_all.values()]
    conditional_via_free = clip.difference(unary_union(conditional_via_blockers)).difference(via_exclusions)
    conditional_top_blockers = vector_clearance(released_ground_all["F.Cu"], NEG, WIDTH / 2, top)
    conditional_top = top.difference(unary_union(list(conditional_top_blockers.values()))).difference(lands)
    conditional_top_reachable = unary_union([piece for piece in polygons(conditional_top)
                                             if piece.intersection(source_on_top).length > 1e-8])
    conditional_bottom_blockers = vector_clearance(released_ground_all["B.Cu"], NEG, WIDTH / 2, top)
    conditional_bottom = top.difference(unary_union(list(conditional_bottom_blockers.values()))).difference(lands)
    conditional_zones = conditional_via_free.intersection(conditional_top_reachable).intersection(conditional_bottom)
    direct_sites = direct_via_pair_span(conditional_bottom, conditional_zones, source_on_top)
    # Directly over continuous GND on adjacent In2 cannot coexist with the
    # via antipad; separate a transition from the start of a projected route.
    study["new_negative_through_vias"] = {
        "scope_mm": clip.bounds, "clip_mm2": clip.area,
        "fixed_GND_blocked_area_mm2": {layer: row.get("GND", 0.) for layer, row in via_forbidden.items()},
        "raw_via_legal_area_mm2": via_free.area, "reachable_from_existing_F_track_with_B_access_mm2": zones.area,
        "strict_same_point_via_and_In2_projection_mm2": ref_zones.area,
        "conditional_without_saved_GND_fills": {
            "raw_via_legal_area_mm2": conditional_via_free.area,
            "reachable_from_existing_F_track_with_B_access_mm2": conditional_zones.area,
            "eligible_existing_track_length_for_direct_via_landing_mm": conditional_zones.intersection(source_on_top).length,
            "explicit_via_keepout_count": len(explicit_via_keepouts),
            "minimum_pair_center_distance_mm": 2 * VIA_RADIUS + GAP + EXTRA,
            "direct_landing_spans_by_bottom_component": direct_sites,
            "reachable_pair_span_with_top_branches_mm": reachable_via_pair_span(conditional_bottom, conditional_zones),
        },
        "reachable_components": [{"area_mm2": p.area, "bounds_mm": p.bounds,
                                  "sample_xy_mm": list(p.representative_point().coords[0])}
                                 for p in sorted(polygons(zones), key=lambda p: -p.area)[:20]],
    }
    print(json.dumps(study, indent=2))


if __name__ == "__main__":
    main()
