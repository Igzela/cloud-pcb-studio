"""Compare two saved Case 5 realizations after independent browser and board audit."""
import argparse
from collections import Counter
import json
from pathlib import Path

from kiutils.board import Board
from kiutils.items.brditems import Arc, Segment, Via

from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.verify_gate.fabrication_lands import audit_fabrication_lands
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours


def load(path):
    return json.loads(path.read_text())


def endpoint(position):
    return position.X, position.Y


def routes(board):
    names = {net.number: net.name for net in board.nets}
    features = []
    for item in board.traceItems:
        net = names[item.net]
        if isinstance(item, Via):
            features.append(('via', net, tuple(item.layers), endpoint(item.position), item.size, item.drill))
        elif isinstance(item, Segment):
            ends = tuple(sorted((endpoint(item.start), endpoint(item.end))))
            features.append(('segment', net, item.layer, ends, item.width))
        elif isinstance(item, Arc):
            ends = tuple(sorted((endpoint(item.start), endpoint(item.end))))
            features.append(('arc', net, item.layer, ends, endpoint(item.mid), item.width))
        else:
            raise ValueError(f'unsupported trace item: {type(item).__name__}')
    return Counter(features)


def review(path):
    pcb = path / 'routed.kicad_pcb'
    report = load(path / 'blind_run_report.json')
    independent = load(path / 'saved_board_review.json')
    if independent['browser']['passed'] is not True or independent['measurements']['evidence_errors']:
        raise ValueError('requires completed board independent recheck')
    height = load(path / 'effective_spec.json')['board_outline_mm']['height']
    lands = audit_fabrication_lands(pcb, path / 'gerbers', y_flip_mm=height)
    if lands['status'] == 'UNKNOWN':
        raise ValueError(f'could not read fabrication evidence: {lands["issues"]}')
    audit = report['audit']
    return Board.from_file(str(pcb)), {
        'board_sha256': digest(pcb),
        'placement_report': report['placement_meta'],
        'positions': report['placed_positions'],
        'router_mode': report['routing_mode'],
        'tried_modes': report['routing_candidates'],
        'router_processes': [dict(log=item['log'], returncode=item['returncode'], timed_out=item['timed_out'])
                             for item in report['router_processes']],
        'dense_selection': report.get('dense_escape'),
        'land_status': lands['status'],
        'land_counts': {layer: dict(matched=data['matched_count'], expected=data['expected_count'])
                        for layer, data in lands['layers'].items()},
        'raw_open_nets': audit['lvs_opens'],
        'legacy_projection': audit.get('legacy_projected_lvs_opens'),
        'edge_margins_mm': audit['copper_edge_margins_mm'],
        'measurements': independent['measurements'],
        'selected_input_dsn_sha256': digest(path / 'board.dsn'),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('experiment', type=Path)
    args = parser.parse_args()
    root = args.experiment
    old, before = review(root / 'control')
    new, after = review(root / 'plated-lands')
    old_copper, new_copper = routes(old), routes(new)
    removed = old_copper - new_copper
    added = new_copper - old_copper
    summary = {
        'same_reported_placement': before['positions'] == after['positions'],
        'same_final_route_mode': before['router_mode'] == after['router_mode'],
        'same_final_trace_and_via_geometry': old_copper == new_copper,
        'same_final_dsn_bytes': before['selected_input_dsn_sha256'] == after['selected_input_dsn_sha256'],
        'removed_objects': removed.total(), 'added_objects': added.total(),
        'nets_with_changed_objects': sorted({feature[1] for feature in (removed | added)}),
        'control_exit': (root / 'control-exit.txt').read_text().strip(),
        'candidate_exit': (root / 'plated-lands-exit.txt').read_text().strip(),
    }
    print(json.dumps(dict(summary=summary,control=before,candidate=after,
                          saved_ground_fill=compare_reference_pours(old, new, 'GND')),indent=2))


if __name__ == '__main__':
    main()
