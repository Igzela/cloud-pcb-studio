"""Materialize and reject the best geometric USB differential shortcut."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

from gerbonara.graphic_objects import Line
from gerbonara.rs274x import GerberFile
from kiutils.items.brditems import Segment, Via
from kiutils.utils.sexpr import parse_sexp
from shapely.geometry import LineString
from shapely.ops import polygonize

from cloud_pcb.general_solver.run_blind import _plane_ground_net
from cloud_pcb.verify_gate.gerber_drc import COPPER_LAYERS, _gerber_layer_union, audit_general_board
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.trace_widths import MINIMUM_TRACK_WIDTH_MM, audit_trace_width_file

from screen import STRICT_GAP_MM, state
from shortcuts import closest_blockers, zones_from


def require(result, reason):
    if not result:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def point(position):
    return (position.X, position.Y)


def patch_board(before, output, target, board):
    # Only the two source tracks and two route vias are replaced.  Matching
    # coordinates/nets are explicit and do not require a random UUID on replay.
    net = next(item.number for item in board.nets if item.name == target['net'])
    points = [tuple(xy) for xy in target['points']]
    pairs = {frozenset((a, b)) for a, b in zip(points, points[1:])}
    vias = {tuple(xy) for xy in target['removed_via_sites']}
    tracks = [item for item in board.traceItems
              if isinstance(item, Segment) and item.net == net and item.layer == 'B.Cu'
              and frozenset((point(item.start), point(item.end))) in pairs]
    removed = [item for item in board.traceItems if isinstance(item, Via)
               and item.net == net and point(item.position) in vias]
    require(len(tracks) == len(removed) == 2 and target['layer'] == 'F.Cu', 'unexpected scope')
    draw, bore = {str(item.tstamp) for item in tracks}, {str(item.tstamp) for item in removed}
    raw = before.read_text()
    patched = []
    for line in raw.splitlines(keepends=True):
        if any(key in line for key in bore):
            continue
        if any(key in line for key in draw):
            require('(layer "B.Cu")' in line and line.count('(layer') == 1, 'ambiguous trace item')
            line = line.replace('(layer "B.Cu")', '(layer "F.Cu")')
        patched.append(line)
    candidate = ''.join(patched)
    restored_tree = parse_sexp(candidate)
    original_tree = parse_sexp(raw)
    expected = []
    for row in original_tree:
        if not isinstance(row, list) or not row or row[0] not in ('segment', 'via'):
            expected.append(row)
            continue
        matches = [entry[1] for entry in row[1:] if entry[0] == 'tstamp']
        require(len(matches) == 1, 'missing original UUID')
        key = matches[0]
        if key in bore:
            continue
        if key in draw:
            for entry in row[1:]:
                if entry == ['layer', 'B.Cu']:
                    entry[1] = 'F.Cu'
        expected.append(row)
    require(restored_tree == expected, 'other native board fields changed')
    output.write_text(candidate)
    return dict(net=target['net'], moved_track_uuids=sorted(draw), removed_via_uuids=sorted(bore))


def native_edge(board, directory):
    directory.mkdir()
    command = ['kicad-cli', 'pcb', 'export', 'gerbers', '-l', ','.join((*COPPER_LAYERS, 'Edge.Cuts')),
               '-o', str(directory) + '/', str(board)]
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    (directory / 'stdout.txt').write_text(result.stdout)
    edge, = directory.glob('*-Edge_Cuts.gm1')
    edges = GerberFile.open(edge).objects
    require(edges and all(isinstance(line, Line) for line in edges), 'unexpected edge artwork')
    outline, = polygonize([LineString([(line.x1,line.y1), (line.x2,line.y2)]) for line in edges])
    layer_map = {'F.Cu':'F_Cu.gtl', 'In1.Cu':'In1_Cu.g1', 'In2.Cu':'In2_Cu.g2', 'B.Cu':'B_Cu.gbl'}
    margins = {}
    for layer, ending in layer_map.items():
        path, = directory.glob(f'*-{ending}')
        copper, _, _ = _gerber_layer_union(path)
        require(outline.covers(copper), 'off-board native copper')
        margins[layer] = round(outline.boundary.distance(copper), 6)
    return margins


def audit_spacing(board, relocated, obstacles, target):
    points = target['points']
    before_without_move = [obstacle for obstacle in obstacles['F.Cu'] if obstacle.net != target['net']]
    line = LineString(points)
    blockers = closest_blockers(line, before_without_move, target['net'], .28, zones_from(board)['F.Cu'])
    return dict(required_mm=STRICT_GAP_MM, violations=[item for item in blockers if item['gap_mm'] < STRICT_GAP_MM],
                minimum_gap_mm=blockers[0]['gap_mm'], changed_track_uuids=relocated['moved_track_uuids'])


def statuses(diff):
    return {row['pos_net'] + '/' + row['neg_net']: row['status'] for row in diff['pairs']}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('original', type=Path)
    cli.add_argument('board', type=Path)
    cli.add_argument('source_receipt', type=Path)
    cli.add_argument('shortcuts', type=Path)
    cli.add_argument('experiment', type=Path)
    args = cli.parse_args()
    raw_source = json.loads(args.source_receipt.read_text())
    expected_hashes = raw_source['output_sha256']
    require(digest(args.board) == expected_hashes['routed.kicad_pcb'], 'USB prototype source mismatch')
    original_receipt = json.loads((args.original/'diagnostic-receipt.json').read_text())['artifact_sha256']
    for name in ('effective_spec.json', 'blind_run_report.json'):
        require(digest(args.original/name) == original_receipt[name], 'input hash mismatch')
    old_board, spec, old_report, _, _, old_pairs = state(args.original, args.board)
    target = json.loads(args.shortcuts.read_text())[0]['shortcuts']['best_clearance_for_target'][0]
    args.experiment.mkdir()
    saved = args.experiment / 'rejected-shortcut.kicad_pcb'
    relocated = patch_board(args.board, saved, target, old_board)
    board, _, _, _, obstacles, measured_pairs = state(args.original, saved)
    width = [audit_trace_width_file(path, MINIMUM_TRACK_WIDTH_MM) for path in (args.board, saved)]
    native_edges = [native_edge(path, args.experiment / label) for path, label in
                    ((args.board, 'baseline-native'), (saved, 'rejected-native'))]
    ground = _plane_ground_net(old_board)
    reference = compare_reference_pours(old_board, board, ground.name)
    placements = old_report['placed_positions']
    for part in spec['components']:
        part['side'] = old_report['placement_meta']['component_sides'][part['refdes']]
    all_lvs = [audit_general_board(pcb, deepcopy(spec), placements, old_report['keepouts'])
               for pcb in (old_board, board)]
    changed_spacings = audit_spacing(board, relocated, obstacles, target)
    summary = dict(disposition='REJECTED', source_file_sha256=digest(args.board),
                   source_receipt_sha256=digest(args.source_receipt),
                   source_original_receipt_sha256=digest(args.original/'diagnostic-receipt.json'),
                   rejected_board_sha256=digest(saved), changed_geometry=relocated,
                   spacing=changed_spacings, minimum_track_width=width, native_gerber_edge_clearances_mm=native_edges,
                   reference_pours=reference, differential_statuses_before_after=[statuses(item) for item in (old_pairs, measured_pairs)],
                   differential_details_after=[row for row in measured_pairs['pairs']
                                               if row['pos_net'] in ('/U2_P', '/U2D_P')],
                   lvs=[{label: audit[label] for label in ('lvs_opens', 'lvs_shorts', 'via_in_pad_violations')}
                        for audit in all_lvs],
                   not_assessed=['post-refill geometry', '3D or electrical certification', 'manufacture or assembly'])
    (args.experiment/'rejection.json').write_text(json.dumps(summary, indent=2) + '\n')
    require(changed_spacings['minimum_gap_mm'] < 0 and all_lvs[1]['lvs_shorts'], 'negative control unexpectedly passed')
    require(statuses(measured_pairs)['/U2D_P//U2D_N'] == 'PASS', 'counterexample did not hit the skew limit')
    print('Rejected by spacing and LVS after saving, despite passing the /U2D pair skew limit.')


if __name__ == '__main__':
    main()
