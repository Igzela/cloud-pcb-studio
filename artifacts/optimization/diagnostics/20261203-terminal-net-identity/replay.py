"""Recheck assigned terminal identities on two immutable exposed board archives."""
import argparse
import hashlib
import json
from pathlib import Path

from cloud_pcb.verify_gate.terminal_nets import audit_terminal_nets, read_terminal_board

MANIFEST_HASHES = {
    '20261122T134458373666Z-exact-geometry-and-micro-escape':
        '7309e96543ef15e2d5c2fa1afe3e53f37665e7d9bbe80f76fa3940542f46c418',
    '20261202T171538050000Z-primary-micro-budget-full':
        'c2affa4a4a7c5857a64d3e98941e1e8e219149e70cce180356ccc0400b91e43b',
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive_root', type=Path)
    args = parser.parse_args()
    root = args.archive_root
    suite = root / 'benchmark_case/optimization_suite.json'
    selected = [(item['id'], item) for item in json.loads(suite.read_text())['cases'] if item['split'] == 'regression']
    assert {case for case, _ in selected} == {'case1', 'case2', 'case3', 'case4', 'case5', 'case10', 'case11'}

    result = {'suite_sha256': digest(suite), 'rounds': {}}
    for run, expected_manifest in MANIFEST_HASHES.items():
        manifest_path = root / 'artifacts/optimization/runs' / run / 'manifest.json'
        assert digest(manifest_path) == expected_manifest, (run, 'frozen manifest changed')
        manifest = json.loads(manifest_path.read_text())
        entries = {item['id']: item for item in manifest['cases']}
        rows = {}
        for case, dataset in selected:
            entry = entries[case]
            board = manifest_path.parent / case / 'routed.kicad_pcb'
            spec = root / dataset['spec']
            board_sha, spec_sha = digest(board), digest(spec)
            assert board_sha == entry['artifacts'][str(board.relative_to(root))]
            assert spec_sha == dataset['spec_sha256'] == entry['spec_sha256']
            spec_data = json.loads(spec.read_text())
            parsed_board = read_terminal_board(board)
            measured = audit_terminal_nets(parsed_board, spec_data)
            assert measured['status'] == 'PASS', (run, case, measured)
            rows[case] = {'board_sha256': board_sha, 'spec_sha256': spec_sha, **measured}
            if case == 'case1':
                footprint = next(item for item in parsed_board.footprints
                                 if any(pad.net and pad.net.number > 0 for pad in item.pads))
                pad = next(item for item in footprint.pads if item.net and item.net.number > 0)
                omitted = {'ref': footprint.properties['Reference'], 'pin': pad.number,
                           'net': pad.net.name, 'count': 1}
                pad.net = None
                negative = audit_terminal_nets(parsed_board, spec_data)
                assert negative['status'] == 'FAIL' and negative['missing'] == [omitted] and not negative['unexpected']
                assert digest(board) == board_sha
                rows[case]['omitted_pad_negative_control'] = negative
        result['rounds'][run] = {'manifest_sha256': digest(manifest_path), 'cases': rows}
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
