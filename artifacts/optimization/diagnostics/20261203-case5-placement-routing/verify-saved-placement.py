"""Independently verify physical footprint poses and LVS on the saved PCB."""
import argparse
import json
from pathlib import Path

from kiutils.board import Board

from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.general_solver.placement_input import apply_external_placement
from cloud_pcb.layout_route.dsn_ses_bridge import _footprint_ref
from cloud_pcb.verify_gate.gerber_drc import audit_general_board


def check(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('mode', choices=('original', 'rotation', 'rotation-shift'))
    parser.add_argument('screen', type=Path)
    args = parser.parse_args()
    root = args.run
    case = root / args.mode
    receipt = load(case / 'diagnostic-receipt.json')
    book = load(root / 'preflight.json')
    check(receipt['mode'] == args.mode and receipt['status'] == 'reviewed', 'candidate lacks a review')
    check(not receipt['evidence_errors'], 'primary audit contains evidence errors')
    for name in ('routed.kicad_pcb', 'blind_run_report.json', 'effective_spec.json'):
        check(digest(case / name) == receipt['artifact_sha256'][name], f'saved artifact changed: {name}')
    pose = root / f'{args.mode}.json'
    check(digest(pose) == book['placement_sha256'][args.mode], 'frozen placement changed')
    expected = load(pose)
    spec = load(case / 'effective_spec.json')
    positions, _ = apply_external_placement(spec, expected)
    pcb = Board.from_file(str(case / 'routed.kicad_pcb'))
    surveyed, extra_footprints = {}, []
    for index, fp in enumerate(pcb.footprints):
        ref = _footprint_ref(fp, index)
        if ref not in positions:
            extra_footprints.append(ref)
            continue
        check(ref not in surveyed, f'duplicated saved footprint: {ref}')
        measured_angle = float(fp.position.angle or 0) % 360
        actual = (float(fp.position.X), float(fp.position.Y), measured_angle)
        target_x, target_y, target_angle = positions[ref]
        check(abs(actual[0] - target_x) <= 1e-6 and abs(actual[1] - target_y) <= 1e-6
              and abs((actual[2] - target_angle + 180) % 360 - 180) <= 1e-6, f'wrong saved footprint pose: {ref}')
        side = {'F.Cu': 'top', 'B.Cu': 'bottom'}.get(fp.layer)
        check(side == expected['placements'][ref]['side'], f'wrong saved footprint side: {ref}')
        surveyed[ref] = dict(x_mm=actual[0], y_mm=actual[1], angle_deg=actual[2], side=side)
    check(set(surveyed) == set(positions), 'missing expected footprints')
    target = load(args.screen)['target']['component']
    check(digest(args.screen) in book['input_sha256'].values(), 'placement screen changed')
    original = load(root / 'original.json')['placements']
    changed = {ref for ref, data in surveyed.items()
               if any(abs(data[axis] - original[ref][axis]) > 1e-6 for axis in ('x_mm', 'y_mm'))
               or abs((data['angle_deg'] - original[ref]['angle_deg'] + 180) % 360 - 180) > 1e-6
               or data['side'] != original[ref]['side']}
    expected_changed = set() if args.mode == 'original' else {target}
    check(changed == expected_changed, f'unexpected positions changed: {changed}')
    report = load(case / 'blind_run_report.json')
    lvs = audit_general_board(pcb, spec, positions, report['keepouts'])
    check(len(lvs['lvs_opens']) == receipt['values']['opens']
          and len(lvs['lvs_shorts']) == receipt['values']['shorts'],
          'independent saved-board LVS differs from the original review')
    print(json.dumps({
        'mode': args.mode, 'board_sha256': receipt['artifact_sha256']['routed.kicad_pcb'],
        'verified_placements': len(surveyed), 'other_mechanical_footprints': extra_footprints,
        'changed_placement_refs': sorted(changed), 'measured_target_pose': surveyed[target],
        'independent_saved_lvs_opens': lvs['lvs_opens'], 'independent_saved_lvs_shorts': lvs['lvs_shorts'],
        'independent_nonthermal_via_in_pad': lvs['via_in_pad_violations'],
    }, indent=2))


if __name__ == '__main__':
    main()
