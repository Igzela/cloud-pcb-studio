"""Materialize two saved-board lobe controls using the independent native KiCad plot and LVS."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from uuid import UUID, uuid5

from kiutils.items.brditems import Segment
from kiutils.utils.sexpr import parse_sexp
from shapely.geometry import LineString
from shapely.ops import unary_union

from cloud_pcb.general_solver.run_blind import _plane_ground_net
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.trace_widths import MINIMUM_TRACK_WIDTH_MM, audit_trace_width_file

from replay_shortcut import digest, native_edge, point, require, statuses
from screen import STRICT_GAP_MM, state
from shortcuts import closest_blockers, zones_from


def patch_lobe(source, destination, board, lobe):
    net = next(item.number for item in board.nets if item.name == lobe['net'])
    start, end = [tuple(xy) for xy in lobe['old_segment']]
    matches = [item for item in board.traceItems
               if isinstance(item, Segment) and item.net == net and item.layer == lobe['layer']
               and {point(item.start), point(item.end)} == {start, end}]
    require(len(matches) == 1 and matches[0].width == lobe['width_mm'], 'ambiguous original trace')
    original = matches[0]
    points = [start, *[tuple(pt) for pt in lobe['points']], end]
    replacement = []
    source_uuid = str(original.tstamp)
    for index, (a,b) in enumerate(zip(points, points[1:])):
        require(a != b, 'degenerate trace segment')
        trace_uuid = uuid5(UUID(source_uuid), f'diagnostic-lobe-{index}')
        replacement.append(f'  (segment (start {a[0]:.4f} {a[1]:.4f}) (end {b[0]:.4f} {b[1]:.4f}) '
                           f'(width {lobe["width_mm"]}) (layer "{lobe["layer"]}") (net {net}) '
                           f'(tstamp {trace_uuid}))\n')
    old = source.read_text()
    matched_lines = [line for line in old.splitlines(keepends=True) if source_uuid in line]
    require(len(matched_lines) == 1, 'ambiguous raw source line')
    patched = old.replace(matched_lines[0], ''.join(replacement))
    before_tree = parse_sexp(old)
    after_tree = parse_sexp(patched)
    parsed_replacement = parse_sexp('(replacement ' + ''.join(replacement) + ')')[1:]
    expected_tree = []
    for item in before_tree:
        selected = isinstance(item, list) and item and item[0] == 'segment' and ['tstamp', source_uuid] in item
        expected_tree.extend(parsed_replacement if selected else [item])
    require(after_tree == expected_tree, 'other board fields changed')
    destination.write_text(patched)
    return dict(original_uuid=source_uuid, candidate_uuids=[row[-1][1] for row in parsed_replacement],
                unchanged_route_endpoints=[start, end], unchanged_width_mm=lobe['width_mm'], lobe=lobe)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('original', type=Path)
    cli.add_argument('board', type=Path)
    cli.add_argument('source_receipt', type=Path)
    cli.add_argument('screen', type=Path)
    cli.add_argument('experiment', type=Path)
    args = cli.parse_args()
    raw_source = json.loads(args.source_receipt.read_text())
    require(digest(args.board) == raw_source['output_sha256']['routed.kicad_pcb'], 'USB prototype source mismatch')
    original_receipt = json.loads((args.original/'diagnostic-receipt.json').read_text())['artifact_sha256']
    for name in ('effective_spec.json', 'blind_run_report.json'):
        require(digest(args.original/name) == original_receipt[name], 'input hash mismatch')
    old_board, spec, original_report, _, _, old_pairs = state(args.original, args.board)
    selected = json.loads(args.screen.read_text())
    row = next(item for item in selected['failures'] if item['shorter'] == '/U2_P')
    lobe, = row['best_proposals'][0]
    args.experiment.mkdir()
    saved = args.experiment/'lobe-control.kicad_pcb'
    applied = patch_lobe(args.board, saved, old_board, lobe)
    board, _, _, outline, obstacles, new_pairs = state(args.original, saved)
    width = [audit_trace_width_file(path, MINIMUM_TRACK_WIDTH_MM) for path in (args.board, saved)]
    native_edges = [native_edge(path, args.experiment / label) for path, label in
                    ((args.board, 'baseline-native'), (saved, 'candidate-native'))]
    ground = _plane_ground_net(old_board)
    reference = compare_reference_pours(old_board, board, ground.name)
    placements = original_report['placed_positions']
    for part in spec['components']:
        part['side'] = original_report['placement_meta']['component_sides'][part['refdes']]
    all_lvs = [audit_general_board(pcb, deepcopy(spec), placements, original_report['keepouts'])
               for pcb in (old_board, board)]

    layer = lobe['layer']
    centerline = LineString(lobe['points'])
    tagged = zones_from(board)[layer]
    nearest = closest_blockers(centerline, obstacles[layer], lobe['net'], lobe['width_mm'], tagged)
    copper_keepaway = centerline.buffer(lobe['width_mm']/2 + STRICT_GAP_MM, quad_segs=32)
    affected = unary_union([obstacle.geometry for obstacle in obstacles[layer]
                            if tagged.get(obstacle.geometry.wkb) == ground.name])
    removed_area_lower_bound = copper_keepaway.intersection(affected).area
    relevant = [item for item in nearest if item['gap_mm'] < STRICT_GAP_MM]
    measured_pair = next(row for row in new_pairs['pairs'] if row['pos_net'] == lobe['net'])
    verified_geometry = selected['saved_fills_enforced']
    disposition = 'CONTROL_GEOMETRY_IMPROVED_PAIR_STILL_FAILS' if verified_geometry else 'REJECTED_SHORT_TO_SAVED_FILL'
    data = dict(disposition=disposition, source_file_sha256=digest(args.board),
                source_receipt_sha256=digest(args.source_receipt),
                source_original_receipt_sha256=digest(args.original/'diagnostic-receipt.json'),
                board_sha256=digest(saved), changed_geometry=applied, minimum_track_width=width,
                native_gerber_edge_clearances_mm=native_edges, reference_pours=reference,
                differential_statuses_before_after=[statuses(res) for res in (old_pairs, new_pairs)],
                differential_pair_after=measured_pair,
                lvs=[{label: audit[label] for label in ('lvs_opens', 'lvs_shorts', 'via_in_pad_violations')}
                     for audit in all_lvs],
                spacing=dict(required_mm=STRICT_GAP_MM, nearest_copper=nearest,
                             violations=relevant, actual_local_edge_clearance_mm=round(outline.boundary.distance(centerline)-lobe['width_mm']/2, 6),
                             reference_area_conflict_mm2=round(removed_area_lower_bound, 6)),
                not_assessed=['post-refill geometry', '3D or electrical certification', 'manufacture or assembly'])
    (args.experiment/'measurement.json').write_text(json.dumps(data, indent=2) + '\n')
    if verified_geometry:
        require(not relevant and all_lvs[0] == all_lvs[1] and measured_pair['status'] == 'FAIL',
                'short lobe changed independent checks unexpectedly')
    else:
        require(removed_area_lower_bound > 0 and all_lvs[1]['lvs_shorts'] and measured_pair['status'] == 'PASS',
                'large lobe is not the expected conflict')
    require(native_edges[0] == native_edges[1], 'native edge clearance changed')
    print(disposition)


if __name__ == '__main__':
    main()
