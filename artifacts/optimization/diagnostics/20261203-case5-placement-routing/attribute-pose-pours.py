"""Attribute measured copper changes on Case 5 to routed geometry, with frozen inputs."""
import argparse
import importlib.util
import json
from pathlib import Path

from kiutils.board import Board


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('helper', type=Path)
    parser.add_argument('candidate', nargs='+', help='label,board path,receipt path')
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('diagnostic', args.helper)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    check(module.digest(args.baseline) == 'f4d871d0b12fc0bb23af9362f783f9c6ea98c7da3bf203af881646822edf1cfb',
          'baseline board changed')
    check(module.digest(args.helper) == '7d52fd444539ae6015c329ee21d922f8d49f5c72ae565b710c79ad4bca184311',
          'archived geometric helper changed')
    check(module.INNER_ANTIPAD_MM == .16, 'unexpected micro-escape antipad')
    before = Board.from_file(str(args.baseline))
    ground = module._plane_ground_net(before).name
    check(ground == 'GND', 'reference copper net changed')
    control = module.area_change(before, before, ground)['layers']
    check(all(row['added_mm2'] == row['removed_mm2'] == 0 for row in control.values()),
          'same-board copper control disagreed')
    rows = {}
    for descriptor in args.candidate:
        label, location, packet = descriptor.split(',', 2)
        check(label not in rows, 'duplicate candidate')
        board, receipt = Path(location), Path(packet)
        accepted = json.loads(receipt.read_text())
        check(accepted['status'] == 'reviewed' and accepted['mode'] == label and not accepted['evidence_errors'],
              'candidate lacks clean independent evidence')
        board_sha256 = module.digest(board)
        check(board_sha256 == accepted['artifact_sha256']['routed.kicad_pcb'], 'candidate board changed')
        geometry = Board.from_file(str(board))
        check(ground == module._plane_ground_net(geometry).name, 'candidate reference copper net changed')
        result = module.area_change(before, geometry, ground)
        for layer, evidence in result['layers'].items():
            check(abs(evidence['net_change_mm2'] - accepted['reference_copper_mm2'][layer]) <= 1e-6,
                  f'saved copper report changed on {layer}')
        rows[label] = dict(board_sha256=board_sha256, receipt_sha256=module.digest(receipt), measurement=result)
    print(json.dumps(dict(baseline_sha256=module.digest(args.baseline), helper_sha256=module.digest(args.helper),
                          same_board_control={layer: row['net_change_mm2'] for layer, row in control.items()},
                          candidates=rows), indent=2))


if __name__ == '__main__':
    main()
