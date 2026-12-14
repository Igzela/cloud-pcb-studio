"""Bound same-topology via movement against frozen route copper. No board writes."""

import argparse
from collections import Counter
from copy import copy
import hashlib
from itertools import product
import json
import math
from pathlib import Path
import re
from time import process_time

from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

from cloud_pcb.general_solver.direct_repair import (
    BOARD_EDGE_CLEARANCE_MM, COPPER_LAYERS, _board_obstacles, _keepout_polygon, _point,
)
from cloud_pcb.general_solver.geometry import drill_geometry
from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad, _plane_ground_net
from cloud_pcb.verify_gate.gerber_drc import audit_general_board

MARGIN = .002
STEP = .05
MAX_MOVE = .60
MAX_BRANCH = 2.25
QUAD_SEGS = 24


def load(path):
    return json.loads(path.read_text())


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def octilinear_paths(start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    if min(abs(dx), abs(dy)) < 1e-7 or abs(abs(dx) - abs(dy)) < 1e-7:
        if start != end:
            yield LineString([start, end])
        return
    k = min(abs(dx), abs(dy))
    sx, sy = math.copysign(k, dx), math.copysign(k, dy)
    bends = ((start[0] + sx, start[1] + sy), (end[0] - sx, end[1] - sy))
    for bend in bends:
        yield LineString([start, tuple(round(v, 4) for v in bend), end])


def branch_clear(line, anchor, radius, net, nearby, boundary, gap):
    if not boundary.buffer(-(BOARD_EDGE_CLEARANCE_MM + radius + MARGIN)).covers(line):
        return False
    for obstacle in nearby:
        extra = obstacle.extra_radius_mm
        if obstacle.net == net:
            safe_tip = Point(anchor).buffer(radius + extra + MARGIN + .006)
            if line.difference(safe_tip).distance(obstacle.geometry) < radius + extra + MARGIN:
                return False
        elif line.distance(obstacle.geometry) < radius + extra + gap + MARGIN:
            return False
    return True


def via_removal_control(board, via):
    """Reuse the independent layer-resolved LVS on a lossless one-net view."""
    view = copy(board)
    view.footprints = []
    for footprint in board.footprints:
        net_pads = [pad for pad in footprint.pads if pad.net and pad.net.number == via.net]
        if net_pads:
            component = copy(footprint)
            component.pads = net_pads
            view.footprints.append(component)
    view.zones = [zone for zone in board.zones if zone.net == via.net]
    view.traceItems = [track for track in board.traceItems if track.net == via.net]
    assert not audit_general_board(view, {"components": []}, {}, [])["lvs_opens"]
    view.traceItems = [track for track in view.traceItems if track is not via]
    return audit_general_board(view, {"components": []}, {}, [])["lvs_opens"]


def blocker(layer, obstacle, new_site, radius, gap, own_net):
    actual = new_site.distance(obstacle.geometry) - radius - obstacle.extra_radius_mm
    required = (gap if obstacle.net != own_net else 0.) + MARGIN
    if actual >= required:
        return None
    if obstacle.drill_owner is not None:
        kind = "footprint_drill"
    else:
        kind = {"Point": "via_land" if obstacle.net else "via_drill",
                "LineString": "routed_copper",
                "Polygon": "pad_or_fill" if obstacle.net else "fixed_keepout"}.get(
                    obstacle.geometry.geom_type, obstacle.geometry.geom_type)
    return {"layer": layer, "kind": kind, "net": obstacle.net,
            "gap_mm": round(actual, 7), "required_mm": round(required, 7),
            "bounds_mm": tuple(round(x, 5) for x in obstacle.geometry.bounds)}


def run(args):
    started = process_time()
    board = Board.from_file(str(args.board))
    metrics = load(args.closed)
    assert sha256(args.board) == metrics["board_sha256"]
    assert not any(metrics[key] for key in
                   ("independent_lvs_opens", "independent_lvs_shorts", "nonthermal_via_in_pad"))
    assert all(metrics[key]["passed"] for key in ("protected_geometry", "target_geometry"))
    protected = set(metrics["protected_geometry"]["protected_nets"])
    protected.update(metrics["target_geometry"]["protected_nets"])
    screen = load(args.necessary)
    assert not screen["remaining_closed_if_individually_removed"]
    protected.update(screen["fixed_nets"])
    named = {item.number: item.name for item in board.nets}
    necessary = {(row["net"], *row["xy_mm"], row["pad_mm"], row["drill_mm"])
                 for row in screen["tested"] if row["independent_lvs_open"]}
    available = [(i, item, named[item.net]) for i, item in enumerate(board.traceItems) if isinstance(item, Via)]
    assert len(necessary) == screen["eligible_vias"]
    historical_location_matches = sum((net, *_point(item.position), item.size, item.drill) in necessary
                                      for _, item, net in available)

    dsn = args.dsn.read_text()
    assert re.search(r"\(resolution\s+um\s+\d+\)", dsn)
    regular_gaps = re.findall(r"\(clearance\s+(\d+(?:\.\d+)?)\s*\)", dsn)
    assert regular_gaps, "DSN has no unqualified clearance"
    gap = max(map(float, regular_gaps)) / 1000
    report = load(args.routing)
    keepouts = report["keepouts"]
    boundary = Polygon(load(args.spec)["board_outline_mm"]["vertices_mm"])
    blocked_rf = [_keepout_polygon(row) for row in keepouts if row["kind"] == "rf"]
    pour_base = boundary.buffer(-BOARD_EDGE_CLEARANCE_MM).difference(unary_union(blocked_rf))

    ground = _plane_ground_net(board).number
    board.zones = [zone for zone in board.zones if zone.net != ground or zone.keepoutSettings]
    _, obstacles = _board_obstacles(board, keepouts)
    trees = {layer: STRtree([obstacle.geometry for obstacle in items]) for layer, items in obstacles.items()}
    via_exclusions = [_keepout_polygon(row) for row in keepouts if row.get("dsn_kind") == "via_keepout"]

    cutouts = []
    for footprint in board.footprints:
        for pad in footprint.pads:
            if pad.type == "np_thru_hole":
                cutouts.append((None, drill_geometry(footprint, pad).buffer(.50)))
            elif pad.type == "thru_hole" and (not pad.net or pad.net.number != ground):
                pad_polygon = _pad_world_polygon_kicad(footprint, pad)
                cutouts.append((None, pad_polygon.buffer(args.antipad_mm)))
    for index, item in enumerate(board.traceItems):
        if item.net == ground:
            continue
        if isinstance(item, Via):
            cutouts.append((index, Point(_point(item.position)).buffer(item.size / 2 + args.antipad_mm, QUAD_SEGS)))
        if isinstance(item, Segment) and item.layer == COPPER_LAYERS[1]:
            shape = LineString([_point(item.start), _point(item.end)])
            cutouts.append((index, shape.buffer(item.width / 2 + .221, 32)))
    cut_tree = STRtree([shape for _, shape in cutouts])
    offsets = [(x * STEP, y * STEP) for x, y in product(range(-12, 13), repeat=2)
               if 0 < math.hypot(x * STEP, y * STEP) <= MAX_MOVE + 1e-9]
    status = Counter()
    results = []
    selected_nets = Counter()
    screened_centers = []
    source_topology_exclusions = []
    blockers_by_kind = Counter()
    blockers_by_net = Counter()
    highest_blocked_gain = None

    for via_index, via, net in available:
        if net in protected:
            status["protected_vias"] += 1
            continue
        selected_nets[net] += 1
        center = _point(via.position)
        incident = []
        for track in board.traceItems:
            if not isinstance(track, Segment) or track.net != via.net:
                continue
            ends = (_point(track.start), _point(track.end))
            if center in ends:
                incident.append((track.layer, ends[1] if center == ends[0] else ends[0], track.width, ends))
        if (len(incident) != 2 or len({branch[0] for branch in incident}) != 2 or
                COPPER_LAYERS[1] in {branch[0] for branch in incident} or
                set(via.layers) != {COPPER_LAYERS[0], COPPER_LAYERS[-1]} or
                any(not 0 < math.dist(center, branch[1]) <= MAX_BRANCH for branch in incident)):
            status["unsupported_local_topology"] += 1
            source_topology_exclusions.append(dict(net=net, xy=center, incident_branch_count=len(incident),
                                                   layers=[branch[0] for branch in incident],
                                                   reason="unsupported_layer_degree_or_branch_extent"))
            continue

        via_point = Point(center)
        radius = via.size / 2
        old_antipad = via_point.buffer(radius + args.antipad_mm, QUAD_SEGS)
        search = via_point.buffer(MAX_MOVE + radius + args.antipad_mm + .01)
        cut_neighbors = [(i, cutouts[i]) for i in cut_tree.query(search, predicate="intersects")
                         if cutouts[i][0] != via_index]
        other_cutouts = unary_union([shape for _, (_, shape) in cut_neighbors])
        if not cut_neighbors:
            status["no_nearby_antipad"] += 1
            continue
        old_loss = old_antipad.intersection(pour_base).difference(other_cutouts).area
        if old_loss < .0001:
            status["no_recoverable_antipad"] += 1
            continue
        search_keepouts = [shape for shape in via_exclusions if search.intersects(shape)]

        vicinity = {}
        for layer, items in obstacles.items():
            branch_anchors = [anchor for name, anchor, _, _ in incident if name == layer]
            query = via_point.buffer(MAX_MOVE + radius + gap + .6)
            if branch_anchors:
                query = query.union(LineString([center, branch_anchors[0]]).buffer(MAX_MOVE + gap + .8))
            obsolete = [set(ends) for name, _, _, ends in incident if name == layer]
            vicinity[layer] = [items[i] for i in trees[layer].query(query, predicate="intersects")
                               if not (
                                   items[i].geometry.geom_type == "Point" and items[i].geometry.equals(via_point)
                                   or items[i].net == net and items[i].geometry.geom_type == "LineString"
                                   and set(items[i].geometry.coords) in obsolete
                               )]
        via_vicinity = [(layer, obstacle) for layer in COPPER_LAYERS for obstacle in vicinity[layer]]
        extra_via_contacts = any(obstacle.net == net and via_point.distance(obstacle.geometry)
                                 <= radius + obstacle.extra_radius_mm + MARGIN
                                 for _, obstacle in via_vicinity)
        extra_branch_contacts = any(not branch_clear(
            LineString(ends), anchor, width / 2, net,
            [obstacle for obstacle in vicinity[layer] if obstacle.net == net], boundary, gap)
            for layer, anchor, width, ends in incident)
        if extra_via_contacts or extra_branch_contacts:
            status["other_same_net_source_contacts"] += 1
            source_topology_exclusions.append(dict(
                net=net, xy=center, reason="contact_or_clearance_outside_expected_anchors",
                other_via_contacts=extra_via_contacts, other_branch_contacts_or_edge=extra_branch_contacts))
            continue
        via_boundary = boundary.buffer(-(BOARD_EDGE_CLEARANCE_MM + radius + MARGIN))
        removal = via_removal_control(board, via)
        if not removal:
            status["not_necessary_on_exact_source"] += 1
            continue
        screened_centers.append(dict(net=net, xy=center, incident_layers=[x[0] for x in incident],
                                     recoverable_old_antipad_mm2=round(old_loss, 7),
                                     local_lvs_removal_control=removal))

        best = None
        for offset in offsets:
            xy = tuple(round(a + b, 4) for a, b in zip(center, offset))
            new_site = Point(xy)
            antipad = new_site.buffer(radius + args.antipad_mm, QUAD_SEGS)
            gain = old_loss - antipad.intersection(pour_base).difference(other_cutouts).area
            status["grid_sites_measured"] += 1
            if gain <= .0001:
                continue
            status["positive_area_sites"] += 1
            blockers = [item for layer, obstacle in via_vicinity
                        if (item := blocker(layer, obstacle, new_site, radius, gap, net))]
            if not via_boundary.covers(new_site):
                blockers.append(dict(kind="board_edge", net=None))
            if any(shape.distance(new_site) < radius + MARGIN for shape in search_keepouts):
                blockers.append(dict(kind="via_only_keepout", net=None))
            if blockers:
                status["positive_sites_blocked_at_via"] += 1
                blockers_by_kind.update({item["kind"] for item in blockers})
                blockers_by_net.update({item["net"] or "<unassigned>" for item in blockers})
                if highest_blocked_gain is None or gain > highest_blocked_gain["predicted_in1_gain_mm2"]:
                    highest_blocked_gain = dict(net=net, original_xy=center, candidate_xy=xy,
                                                predicted_in1_gain_mm2=round(gain, 7), blockers=blockers)
                continue

            branches = []
            for layer, anchor, width, _ in incident:
                choices = (line for line in octilinear_paths(xy, anchor)
                           if branch_clear(line, anchor, width / 2, net, vicinity[layer], boundary, gap))
                line = min(choices, key=lambda shape: shape.length, default=None)
                if line is None:
                    break
                branches.append(dict(layer=layer, width_mm=width, points=list(line.coords)))
            if len(branches) != len(incident):
                status["positive_sites_blocked_at_branch"] += 1
                continue
            status["positive_sites_geometrically_feasible"] += 1
            candidate = dict(net=net, original_xy=center, candidate_xy=xy, branch_paths=branches,
                             predicted_in1_gain_mm2=round(gain, 7), move_mm=round(math.hypot(*offset), 7),
                             old_marginal_cutout_mm2=round(old_loss, 7), nearby_antipads=len(cut_neighbors))
            if best is None or (candidate["predicted_in1_gain_mm2"], -candidate["move_mm"]) > (
                    best["predicted_in1_gain_mm2"], -best["move_mm"]):
                best = candidate
        if best:
            results.append(best)

    return {
        "inputs": {key: {"path": str(path), "sha256": sha256(path)}
                   for key, path in vars(args).items() if isinstance(path, Path) and key != "output"},
        "design_scope": "Physical In1 clearance cutout union, new drill/land and two same-net branches only",
        "protected_net_count_including_target": len(protected),
        "screened_editable_vias_by_net": dict(selected_nets),
        "historical_removal_control": {
            "source": screen["source"], "measured_necessary_count": len(necessary),
            "via_location_matches_only": historical_location_matches,
            "necessity_checked_on_exact_source_for_each_grid_searched_via": True,
        },
        "counts": dict(status),
        "editable_via_topology_exclusions": source_topology_exclusions,
        "grid_search_centers": screened_centers,
        "positive_blocked_site_counts_by_kind": dict(blockers_by_kind),
        "positive_blocked_site_counts_by_net": dict(blockers_by_net),
        "largest_predicted_gain_with_disallowed_via_placement": highest_blocked_gain,
        "parameters": {
            "dsn_clearance_mm": gap, "geometry_margin_mm": MARGIN,
            "inner_antipad_mm": args.antipad_mm, "max_move_mm": MAX_MOVE,
            "grid_mm": STEP, "max_replaced_branch_length_mm": MAX_BRANCH,
        },
        "ranked_one_move_per_via": sorted(results, key=lambda row: -row["predicted_in1_gain_mm2"]),
        "independent_acceptance": "Candidate geometry was not materialized or audited. "
                                  "No candidate DRC, CAM, pour rebuild or continuity audit.",
        "elapsed_cpu_s_after_imports": round(process_time() - started, 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("board", "closed", "necessary", "dsn", "routing", "spec", "output"):
        parser.add_argument("--" + arg, required=True, type=Path)
    parser.add_argument("--antipad-mm", required=True, type=float)
    args = parser.parse_args()
    result = run(args)
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
