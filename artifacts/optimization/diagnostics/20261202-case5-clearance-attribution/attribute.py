#!/usr/bin/env python3
"""Attribute independently measured reference-copper changes to trace/via cutouts."""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from importlib.metadata import version
import json
from math import isclose
from pathlib import Path
import re
from time import process_time

from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
from shapely import geos_version_string
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

from cloud_pcb.general_solver.direct_repair import COPPER_LAYERS
from cloud_pcb.general_solver.run_blind import _plane_ground_net
from cloud_pcb.verify_gate.reference_pours import _collect_fills


BASE = Path('artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape/case5')
CLOSED = Path('artifacts/optimization/diagnostics/20261127-case5-track-width-and-fill/width-corrected')
BYPASS = Path('artifacts/optimization/diagnostics/20261128-case5-led-bottom-bypass')
SOURCES = {
    'active_board': (BASE / 'routed.kicad_pcb', 'f4d871d0b12fc0bb23af9362f783f9c6ea98c7da3bf203af881646822edf1cfb'),
    'spec': (BASE / 'effective_spec.json', 'a063037c183e30022de603dbf52ee054ea3c72ced1ae79e95b19666c79a2c078'),
    'active_audit': (BASE / 'blind_run_report.json', '33b8ae86f45fd695928db844c03ef7c1fc13a499d515d94cdae444a2488638a0'),
    'dsn': (BASE / 'dense_escape_candidate/micro_escape/board.dsn', '2e481ff64d748c83d8db5396b1b00b1f2e2f186dee8123161d92b225e30e40ce'),
    'closed_board': (CLOSED / 'reconstructed-whole-case5.kicad_pcb', 'af5ba6f5c6c5246667015c0650d6a981978805497155b7d2ecfd3f08ede29718'),
    'closed_audit': (CLOSED / 'independent-audit.json', '4114a97106f6bd69a6a6c329938a49ae016786ee6fe48f87e8b22997a8139f96'),
    'bypass_board': (BYPASS / 'reconstructed-whole-case5.kicad_pcb', '104357ee28e08db8f0b293d9d3592ca524c66307420bac55bc3b61f55032d77b'),
}
CODE_PATHS = (
    'cloud_pcb/general_solver/direct_repair.py',
    'cloud_pcb/general_solver/run_blind.py',
    'cloud_pcb/verify_gate/reference_pours.py',
)
OUTER_LAYERS = {'F.Cu', 'B.Cu'}
INNER_ANTIPAD_MM = .160
EPSILON_MM2 = 1e-8


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def check_equal(actual, expected, label):
    if actual != expected:
        raise ValueError(f'{label}: {actual!r} differs from {expected!r}')


def check_area(actual, expected, label):
    if not isclose(actual, expected, rel_tol=0, abs_tol=EPSILON_MM2):
        raise ValueError(f'{label}: {actual:.12f} differs from {expected:.12f}')


def xy(position):
    return float(position.X), float(position.Y)


def route_inventory(board):
    """Count geometry, independent of generated UUIDs, net numbering and direction."""
    names = {net.number: net.name for net in board.nets}
    check_equal(len(names), len(board.nets), 'unique net numbers')
    check_equal(len(set(names.values())), len(names), 'unique net names')
    inventory = Counter()
    for item in board.traceItems:
        net = names[item.net]
        if isinstance(item, Segment):
            inventory[net, 'segment', item.layer, float(item.width), *sorted((xy(item.start), xy(item.end)))] += 1
        elif isinstance(item, Via):
            layers = tuple(sorted(item.layers, key=COPPER_LAYERS.index))
            check_equal(layers, ('F.Cu', 'B.Cu'), 'through-via span')
            inventory[net, 'via', layers, float(item.size), float(item.drill), xy(item.position)] += 1
        else:
            raise ValueError(f'Unsupported track type {type(item).__name__}')
    return inventory


def masks(inventory, ground):
    """Mirror the pinned pour algorithm only for signal track and via clearances."""
    groups = defaultdict(lambda: defaultdict(list))
    for net, kind, layer_or_span, width, a, b in inventory:
        if net == ground:
            continue
        key = net, kind
        if kind == 'via':
            for layer in COPPER_LAYERS:
                clearance = .250 if layer in OUTER_LAYERS else INNER_ANTIPAD_MM
                groups[layer][key].append(Point(b).buffer(width / 2 + clearance, quad_segs=24))
        elif layer_or_span in OUTER_LAYERS:
            groups[layer_or_span][key].append(LineString([a, b]).buffer(max(width / 2, .05) + .22, quad_segs=16))
        elif layer_or_span in COPPER_LAYERS:
            groups[layer_or_span][key].append(LineString([a, b]).buffer(width / 2 + .221, quad_segs=32))
        else:
            raise ValueError(f'Unexpected copper layer {layer_or_span}')
    return {layer: {key: unary_union(parts) for key, parts in groups[layer].items()} for layer in COPPER_LAYERS}


def ground_unions(board, ground):
    by_layer, layer_issues, issues = _collect_fills(board, ground)
    check_equal(issues, [], 'saved fill issues')
    check_equal(dict(layer_issues), {}, 'saved per-layer fill issues')
    check_equal(set(by_layer), set(COPPER_LAYERS), 'four measurement layers')
    result = {layer: unary_union(parts) for layer, parts in by_layer.items()}
    if not all(geometry.is_valid and geometry.area > 0 for geometry in result.values()):
        raise ValueError('non-positive or invalid saved copper area')
    return result


def rounded(value):
    return round(float(value), 8)


def region_summary(geometry):
    def polygons(shape):
        if shape.geom_type == 'Polygon':
            if shape.area > EPSILON_MM2:
                yield shape
        elif hasattr(shape, 'geoms'):
            for child in shape.geoms:
                yield from polygons(child)

    return [dict(area_mm2=rounded(polygon.area), bounds_xyxy_mm=[rounded(v) for v in polygon.bounds])
            for polygon in sorted(polygons(geometry), key=lambda part: (-part.area, part.bounds))[:5]]


def attribute(changed_copper, groups):
    covered = changed_copper.intersection(unary_union(list(groups.values())))
    outside = changed_copper.difference(covered)
    check_area(covered.area + outside.area, changed_copper.area, 'attribution partitions copper')
    grouped = []
    for (net, kind), mask in sorted(groups.items()):
        overlap = changed_copper.intersection(mask)
        if overlap.area > EPSILON_MM2:
            other_groups = unary_union([item for key, item in groups.items() if key != (net, kind)])
            exclusive_area = overlap.difference(other_groups).area
            grouped.append(dict(net=net, kind=kind, inclusive_intersection_mm2=rounded(overlap.area),
                                exclusive_intersection_mm2=rounded(exclusive_area),
                                overlap_bounds_xyxy_mm=[rounded(v) for v in overlap.bounds]))
    return dict(covered_mm2=rounded(covered.area), residual_mm2=rounded(outside.area), groups=grouped,
                largest_residual_regions=region_summary(outside))


def summarize_changes(changes):
    totals = defaultdict(Counter)
    for (net, kind, *_), count in changes.items():
        totals[net][kind] += count
    return {net: dict(sorted(by_kind.items())) for net, by_kind in sorted(totals.items())}


def area_change(before, after, ground, *, saved_candidate=None):
    old_fill = ground_unions(before, ground)
    new_fill = ground_unions(saved_candidate if saved_candidate is not None else after, ground)
    old_routes = route_inventory(before)
    new_routes = route_inventory(after)
    removed_routes = old_routes - new_routes
    added_routes = new_routes - old_routes
    old_masks = masks(removed_routes, ground)
    new_masks = masks(added_routes, ground)
    by_layer = {}
    for layer in COPPER_LAYERS:
        before_area = old_fill[layer].area
        after_area = new_fill[layer].area
        lost = old_fill[layer].difference(new_fill[layer])
        gained = new_fill[layer].difference(old_fill[layer])
        check_area(after_area - before_area, gained.area - lost.area, f'{layer} saved geometry delta')
        by_layer[layer] = dict(
            before_mm2=rounded(before_area), after_mm2=rounded(after_area), net_change_mm2=rounded(after_area-before_area),
            removed_mm2=rounded(lost.area), added_mm2=rounded(gained.area),
            largest_removed_regions=region_summary(lost),
            removed_vs_new_track_via_cutouts=attribute(lost, new_masks[layer]),
            added_vs_old_track_via_cutouts=attribute(gained, old_masks[layer]),
        )
    return dict(layers=by_layer, new_trace_via_records=summarize_changes(added_routes),
                old_trace_via_records=summarize_changes(removed_routes))


def run(args):
    start = process_time()
    inputs = {**SOURCES,
              'combined_board': (args.combined, '27b3fb0f444326c041024c6f5d5243b28c360148e17811caaf497730b9b3e2fc'),
              'closed_noop_shell': (args.noop_shell, '600571cc8df65cb72d03ef733a3b05e237c296454fa2c2d62d1903519885cd36')}
    provenance = {}
    for name, (path, expected) in inputs.items():
        actual = digest(path)
        check_equal(actual, expected, name)
        provenance[name] = dict(path=str(path), sha256=actual)
    dsn = inputs['dsn'][0].read_text()
    if not re.search(r'\(resolution\s+um\s+\d+\)', dsn):
        raise ValueError('unrecognized DSN units')
    rule_clearances = sorted({float(clearance) / 1000 for clearance in re.findall(r'\(clearance\s+(\d+(?:\.\d+)?)\s*\)', dsn)})
    check_equal(rule_clearances, [.125], 'reference unqualified clearance')
    active_opens = json.loads(inputs['active_audit'][0].read_text())['audit']['independent_4layer']['lvs_opens']
    existing_closed_audit = json.loads(inputs['closed_audit'][0].read_text())
    check_equal(existing_closed_audit['board_sha256'], provenance['closed_board']['sha256'], 'closed independent audit board binding')
    check_equal(len(active_opens), 1, 'frozen archived active LVS open count')
    check_equal(existing_closed_audit['independent_lvs_opens'], [], 'frozen archived closed LVS open count')
    check_equal(existing_closed_audit['independent_lvs_shorts'], [], 'frozen archived closed LVS short count')
    if existing_closed_audit['protected_geometry']['passed'] is not True:
        raise ValueError('frozen archived closed protected geometry prerequisite failed')
    boards = {name: Board.from_file(str(path)) for name, (path, _) in inputs.items() if name.endswith(('board', 'shell'))}
    ground = _plane_ground_net(boards['active_board']).name
    for name, board in boards.items():
        check_equal(_plane_ground_net(board).name, ground, f'{name} ground identity')
    check_equal(len(boards['closed_noop_shell'].traceItems), 0, 'matched repour shell only contains zone evidence')
    noop = area_change(boards['closed_board'], boards['closed_board'], ground, saved_candidate=boards['closed_noop_shell'])
    for layer, row in noop['layers'].items():
        check_equal([row['removed_mm2'], row['added_mm2']], [0., 0.], f'{layer} no-op saved geometry')
    negative = area_change(boards['active_board'], boards['active_board'], ground, saved_candidate=boards['closed_board'])
    for layer, row in negative['layers'].items():
        check_equal(row['removed_vs_new_track_via_cutouts']['covered_mm2'], 0., f'{layer} absent candidate tracks cannot explain loss')
        check_equal(row['added_vs_old_track_via_cutouts']['covered_mm2'], 0., f'{layer} absent removed tracks cannot explain gain')
        check_equal(row['removed_vs_new_track_via_cutouts']['residual_mm2'], row['removed_mm2'], f'{layer} negative control retains all loss')
    synthetic = attribute(box(0, 0, 2, 1), {('test', 'segment'): box(1, -.5, 3, 1.5)})
    check_equal([synthetic['covered_mm2'], synthetic['residual_mm2']], [1., 1.], 'known synthetic intersection')
    synthetic_overlap = attribute(box(0, 0, 3, 1), {
        ('net1', 'segment'): box(0, 0, 2, 1), ('net2', 'via'): box(1, 0, 3, 1)})
    check_equal(synthetic_overlap['covered_mm2'], 3., 'overlapping masks are counted once')
    check_equal([row['exclusive_intersection_mm2'] for row in synthetic_overlap['groups']],
                [1., 1.], 'overlapping area excluded from individual groups')
    results = {}
    for label, before, after in (
        ('active_to_closed', 'active_board', 'closed_board'),
        ('closed_to_combined_five_vias', 'closed_board', 'combined_board'),
        ('closed_to_through_pad_bypass', 'closed_board', 'bypass_board'),
    ):
        results[label] = area_change(boards[before], boards[after], ground)
    report = dict(
        status='MEASURED', scope='Saved zone area and geometric overlap with changed trace/via clearance masks',
        limitations=['Inclusive per-group areas can overlap. Exclusive areas omit copper shared with any other changed-net or primitive-kind group.',
                     'Residual includes connectivity-driven fill and changes outside direct track/via clearance. Its causes are unclassified.',
                     'This diagnostic does not establish clearance, net connectivity, impedance or return-path acceptance.'],
        code_sha256={str(path): digest(path) for path in (*CODE_PATHS, Path(__file__))},
        input_sha256=provenance, tooling=dict(kiutils=version('kiutils'), shapely=version('shapely'), geos=geos_version_string),
        rules=dict(dsn_clearance_mm=rule_clearances, inner_via_clearance_mm=INNER_ANTIPAD_MM,
                   outer_via_clearance_mm=.250, inner_segment_clearance_mm=.221,
                   outer_segment_clearance_mm=.220, outer_minimum_segment_half_width_mm=.050),
        control=dict(exact_noop_repour=noop, route_delta_absent_negative=negative, synthetic_equal_split=synthetic,
                     synthetic_overlap=synthetic_overlap,
                     frozen_active_lvs_opens=active_opens, frozen_closed_lvs_opens=existing_closed_audit['independent_lvs_opens']),
        comparisons=results, cpu_seconds=round(process_time()-start, 3),
    )
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--combined', type=Path, required=True)
    parser.add_argument('--noop-shell', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args())
