"""Materialize mutually compatible recorded via moves and audit the saved PCB."""

from collections import Counter, defaultdict
from copy import copy
from hashlib import sha256
from itertools import combinations, product
import json
from pathlib import Path
import sys
from time import process_time
from uuid import NAMESPACE_URL, uuid5

from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
from kiutils.items.common import Position
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from cloud_pcb.general_solver.direct_repair import COPPER_LAYERS, _board_obstacles, _point
from cloud_pcb.general_solver.power import power_islands
from cloud_pcb.general_solver.run_blind import _build_4layer_pours_and_stitching, _plane_ground_net
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.trace_widths import MINIMUM_TRACK_WIDTH_MM, audit_trace_width_file
from scripts.verify_protected_routing import compare_protected_routing


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text())


def write(out, name, data):
    (out / name).write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def find_source_change(board, plan, names):
    center = tuple(plan["original_xy"])
    net = names[plan["net"]]
    [existing_via] = [item for item in board.traceItems if isinstance(item, Via)
                      and item.net == net and _point(item.position) == center]
    branches = []
    for branch in plan["branch_paths"]:
        a, b = center, tuple(branch["points"][-1])
        [old] = [item for item in board.traceItems if isinstance(item, Segment) and item.net == net
                 and item.layer == branch["layer"] and item.width == branch["width_mm"]
                 and {_point(item.start), _point(item.end)} == {a, b}]
        branches.append(old)
    assert len({id(item) for item in branches}) == 2
    return existing_via, branches


def get_pieces(via, branches):
    by_layer = {layer: [(Point(_point(via.position)), via.size / 2)] for layer in COPPER_LAYERS}
    for layer, width, vertices in branches:
        by_layer[layer].append((LineString(vertices), width / 2))
    return by_layer


def check_pair(a, b, gap, margin):
    # With original and new supports disjoint on the same net, one move cannot
    # remove or add a contact assumed by the other move.
    same_net = a["plan"]["net"] == b["plan"]["net"]
    old_shared = set(a["deleted_ids"]) & set(b["deleted_ids"])
    if old_shared:
        return dict(compatible=False, reason="shared_removed_primitives")
    classes = [("new", "new")]
    if same_net:
        classes += [("before", "new"), ("new", "before")]
    best = min(
        (ga.distance(gb) - ra - rb, layer, x, y)
        for x, y in classes for layer in COPPER_LAYERS
        for (ga, ra), (gb, rb) in product(a[x][layer], b[y][layer]))
    threshold = margin if same_net else gap + margin
    return dict(compatible=best[0] >= threshold,
                limiting_layer=best[1], compared_supports=best[2:], required_mm=threshold,
                minimum_changed_support_clearance_mm=round(best[0], 7))


def apply_plans(board, plans):
    deleted = {item for move in plans for item in move["deleted_ids"]}
    additions = [track for move in plans for track in move["added_primitives"]]
    board.traceItems = [track for track in board.traceItems if id(track) not in deleted] + additions


def rebuild_pours(board, outline, spec, keepouts, antipad):
    board.zones = []
    islands = power_islands(board, outline, spec, keepouts)
    _, stats = _build_4layer_pours_and_stitching(board, outline, keepouts=keepouts,
                                                islands=islands, inner_antipad_clearance=antipad)
    return stats


def measure_spacing(board, limit):
    """Independent distances between unions of actual saved copper per layer."""
    _, layers = _board_obstacles(board, ())
    report, violations = {}, {}
    for layer, obstacles in layers.items():
        by_net = defaultdict(list)
        for item in obstacles:
            if item.net:
                geometry = item.geometry.buffer(item.extra_radius_mm, quad_segs=24) if item.extra_radius_mm else item.geometry
                by_net[item.net].append(geometry)
        unions = {net: unary_union(shapes) for net, shapes in by_net.items()}
        values = [(unions[a].distance(unions[b]), a, b) for a, b in combinations(sorted(unions), 2)]
        distance, a, b = min(values)
        below = {key: delta for delta, *nets in values if delta < limit for key in [tuple(nets)]}
        violations.update({(layer, *key): delta for key, delta in below.items()})
        report[layer] = dict(minimum_mm=round(distance, 7), closest_pair=[a, b], measured_net_pairs=len(values),
                             below_limit=[dict(nets=key, clearance_mm=round(d, 7)) for key, d in below.items()])
    return report, violations


def local_clearance(board, plans):
    _, obstacles = _board_obstacles(board, ())
    actual_trace_tstamps = {track.tstamp for track in board.traceItems}
    checks = []
    for move in plans:
        plan = move["plan"]
        via = move["added_primitives"][0]
        xy = Point(_point(via.position))
        assert all(track.tstamp in actual_trace_tstamps for track in move["added_primitives"])
        gaps = []
        for layer, own_parts in move["new"].items():
            other_parts = [item for item in obstacles[layer] if item.net != plan["net"]
                           and not (item.net is None and item.geometry.equals(xy))]
            gaps.extend((geom.distance(other.geometry) - radius - other.extra_radius_mm,
                         layer, other.net or "<drill_or_neutral>", tuple(other.geometry.bounds))
                        for (geom, radius), other in product(own_parts, other_parts))
        clearance, layer, other, bounds = min(gaps, key=lambda row: row[0])
        checks.append(dict(net=plan["net"], original_xy=plan["original_xy"], candidate_xy=plan["candidate_xy"],
                           min_copper_or_drill_clearance_mm=round(clearance, 7), layer=layer,
                           closest_obstacle_net=other, closest_obstacle_bounds=bounds))
    return checks


def compact_lvs(data):
    return {key: data[key] for key in ("lvs_opens", "lvs_shorts", "rf_keepout", "via_in_pad_violations")}


def run(receipt, out):
    process_start = process_time()
    receipt_data = load(receipt)
    inputs = {key: Path(row["path"]) for key, row in receipt_data["inputs"].items()}
    for key, path in inputs.items():
        assert digest(path) == receipt_data["inputs"][key]["sha256"]
    source_board = Board.from_file(str(inputs["board"]))
    source_audit = load(inputs["closed"])
    assert digest(inputs["board"]) == source_audit["board_sha256"]
    rules = receipt_data["parameters"]
    gap, margin = rules["dsn_clearance_mm"], rules["geometry_margin_mm"]
    spec, routing = load(inputs["spec"]), load(inputs["routing"])
    keepouts = routing["keepouts"]
    outline = Polygon(spec["board_outline_mm"]["vertices_mm"])
    protected = (set(source_audit["protected_geometry"]["protected_nets"])
                 | set(source_audit["target_geometry"]["protected_nets"])
                 | set(load(inputs["necessary"])["fixed_nets"]))
    names = {net.name: net.number for net in source_board.nets}
    candidates = []
    for plan in receipt_data["ranked_one_move_per_via"]:
        assert plan["net"] not in protected
        assert not plan["lvs"]["source_open_groups"] and not plan["lvs"]["reconnected_open_groups"]
        assert plan["lvs"]["via_removal_open_groups"]
        old_via, old_segments = find_source_change(source_board, plan, names)
        moved = copy(old_via)
        moved.position = Position(X=plan["candidate_xy"][0], Y=plan["candidate_xy"][1])
        traces = []
        for branch in plan["branch_paths"]:
            layer, width = branch["layer"], branch["width_mm"]
            for start, end in zip(branch["points"], branch["points"][1:]):
                stable = f"{moved.tstamp}:{layer}:{width}:{start}:{end}"
                traces.append(Segment(start=Position(X=start[0], Y=start[1]),
                                      end=Position(X=end[0], Y=end[1]), width=width, layer=layer,
                                      net=old_via.net, tstamp=str(uuid5(NAMESPACE_URL, stable))))
        candidates.append(dict(
            plan=plan,
            deleted_ids=[id(item) for item in [old_via, *old_segments]],
            added_primitives=[moved, *traces],
            before=get_pieces(old_via, ((track.layer, track.width, [_point(track.start), _point(track.end)])
                                       for track in old_segments)),
            new=get_pieces(moved, ((branch["layer"], branch["width_mm"], branch["points"])
                                   for branch in plan["branch_paths"])),
        ))

    pair_checks = {(x, y): check_pair(candidates[x], candidates[y], gap, margin)
                   for x, y in combinations(range(len(candidates)), 2)}
    possible = (subset for count in range(1, len(candidates) + 1)
                for subset in combinations(range(len(candidates)), count)
                if all(pair_checks[pair]["compatible"] for pair in combinations(subset, 2)))
    chosen = max(possible, key=lambda subset: (sum(candidates[i]["plan"]["predicted_in1_gain_mm2"]
                                                   for i in subset), len(subset)))
    moves = [candidates[i] for i in chosen]
    changed_nets = {move["plan"]["net"] for move in moves}
    net_names = {net.number: net.name for net in source_board.nets}
    unchanged = {net_names[track.net] for track in source_board.traceItems} - changed_nets
    assert protected <= unchanged

    metadata = dict(proposal_receipt={"path": str(receipt), "sha256": digest(receipt)},
                    frozen_inputs=receipt_data["inputs"], minimum_dsn_clearance_mm=gap, approach=(
                        "Highest summed predicted In1 gain among pairwise compatible isolated-source witnesses."),
                    selected_indices=list(chosen), witness_plans=[move["plan"] for move in moves],
                    pair_checks=[dict(index_pair=pair, **check) for pair, check in pair_checks.items()],
                    number_of_mandatory_protected_nets=len(protected),
                    all_unchanged_routed_nets=sorted(unchanged))
    write(out, "selection.json", metadata)
    control = copy(source_board)
    control.zones = []
    control.traceItems = source_board.traceItems.copy()
    source_rebuild = rebuild_pours(control, outline, spec, keepouts, rules["inner_antipad_mm"])
    source_control_path = out / "repoured-source-control.kicad_pcb"
    control.to_file(str(source_control_path))
    saved_control = Board.from_file(str(source_control_path))
    ground = _plane_ground_net(source_board).name
    repour_control = compare_reference_pours(source_board, saved_control, ground)
    control_protected = compare_protected_routing(source_board, saved_control, unchanged | changed_nets)
    write(out, "repour-control.json", {"ground": repour_control, "unchanged_routes": control_protected,
                                      "raw_pours": source_rebuild, "board_sha256": digest(source_control_path)})
    control_equivalent = (repour_control["status"] == "MEASURED" and control_protected["passed"]
                          and all(row["added_area_mm2"] <= .00001 and row["removed_area_mm2"] <= .00001
                                  for row in repour_control["layers"].values()))
    candidate = copy(source_board)
    candidate.traceItems = source_board.traceItems.copy()
    candidate.zones = []
    apply_plans(candidate, moves)
    candidate_pours = rebuild_pours(candidate, outline, spec, keepouts, rules["inner_antipad_mm"])
    destination = out / "combined-case5.kicad_pcb"
    candidate.to_file(str(destination))
    saved = Board.from_file(str(destination))

    source_widths = audit_trace_width_file(inputs["board"], MINIMUM_TRACK_WIDTH_MM)
    saved_widths = audit_trace_width_file(destination, MINIMUM_TRACK_WIDTH_MM)
    source_lvs = compact_lvs(audit_general_board(source_board, spec, routing["placed_positions"], keepouts))
    saved_lvs = compact_lvs(audit_general_board(saved, spec, routing["placed_positions"], keepouts))
    exact = compare_protected_routing(source_board, saved, unchanged)
    same_diff = measure_differential_paths(source_board, spec) == measure_differential_paths(saved, spec)
    spacing_limit = gap - .0001
    source_spacing, existing = measure_spacing(source_board, spacing_limit)
    saved_spacing, current = measure_spacing(saved, spacing_limit)
    worsened = [dict(layer=key[0], nets=key[1:], current_mm=round(delta, 7),
                     source_mm=round(existing[key], 7) if key in existing else None)
                for key, delta in current.items() if delta < existing.get(key, spacing_limit) - .000001]
    changed_clearance = local_clearance(saved, moves)
    spacing_pass = not worsened and all(
        row["min_copper_or_drill_clearance_mm"] >= spacing_limit for row in changed_clearance)
    compare_saved = compare_reference_pours(source_board, saved, ground)
    compare_control = compare_reference_pours(saved_control, saved, ground)
    write(out, "saved-pour-comparison.json", compare_saved)
    write(out, "repour-to-repour-comparison.json", compare_control)
    write(out, "independent-audit.json", dict(
        serialized_board={"path": str(destination), "sha256": digest(destination)},
        source_board={"path": str(inputs["board"]), "sha256": digest(inputs["board"])},
        selected_indices=list(chosen), protected_geometry=exact,
        differential_paths_unchanged=same_diff,
        source_track_widths=source_widths, candidate_track_widths=saved_widths,
        source_lvs=source_lvs, candidate_lvs=saved_lvs, measured_net_pair_spacing_limit_mm=spacing_limit,
        source_all_layer_copper_spacing=source_spacing, candidate_all_layer_copper_spacing=saved_spacing,
        new_or_worsened_spacing_below_limit=worsened, changed_copper_local_spacing=changed_clearance,
        independent_spacing_pass=spacing_pass, source_repour_equivalent=control_equivalent,
        raw_candidate_pours=candidate_pours,
        accepted_routing_geometry=(exact["passed"] and same_diff and spacing_pass and saved_widths["passed"]
                                   and all(not saved_lvs[key] for key in
                                           ("lvs_opens", "lvs_shorts", "via_in_pad_violations"))
                                   and all(row["passed"] for row in saved_lvs["rf_keepout"])),
        cpu_seconds_after_imports=round(process_time() - process_start, 3)))


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(__file__).resolve().parent)
