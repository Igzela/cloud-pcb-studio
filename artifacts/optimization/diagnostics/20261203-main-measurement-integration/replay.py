"""Re-read frozen, exposed boards with the integrated differential and width validators."""
import argparse
import json
from collections import Counter
from pathlib import Path

from kiutils.board import Board

from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.trace_widths import MINIMUM_TRACK_WIDTH_MM, audit_trace_width_file

RUNS = {
    '20261122T134458373666Z-exact-geometry-and-micro-escape':
        '7309e96543ef15e2d5c2fa1afe3e53f37665e7d9bbe80f76fa3940542f46c418',
    '20261202T171538050000Z-primary-micro-budget-full':
        'c2affa4a4a7c5857a64d3e98941e1e8e219149e70cce180356ccc0400b91e43b',
}
EXPOSED = {'case1', 'case2', 'case3', 'case4', 'case5', 'case10', 'case11'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive_root', type=Path)
    root = parser.parse_args().archive_root
    suite_path = root / 'benchmark_case/optimization_suite.json'
    suite = json.loads(suite_path.read_text())
    cases = {entry['id']: entry for entry in suite['cases'] if entry['split'] == 'regression'}
    if cases.keys() != EXPOSED:
        raise ValueError('Unexpected exposed cases')
    result = dict(suite_sha256=digest(suite_path), runs={})
    for run, expected_digest in RUNS.items():
        directory = root / 'artifacts/optimization/runs' / run
        manifest_file = directory / 'manifest.json'
        if digest(manifest_file) != expected_digest:
            raise ValueError('Frozen manifest changed: ' + str(manifest_file))
        manifest = json.loads(manifest_file.read_text())
        by_case = {entry['id']: entry for entry in manifest['cases']}
        rows = {}
        for case, dataset in cases.items():
            record = by_case[case]
            board_file = directory / case / 'routed.kicad_pcb'
            spec_file = root / dataset['spec']
            board_digest = digest(board_file)
            spec_digest = digest(spec_file)
            if board_digest != record['artifacts'][str(board_file.relative_to(root))]:
                raise ValueError('Frozen PCB changed: ' + str(board_file))
            if spec_digest != dataset['spec_sha256'] or spec_digest != record['spec_sha256']:
                raise ValueError('Frozen blind specification changed: ' + str(spec_file))
            spec = json.loads(spec_file.read_text())
            widths = audit_trace_width_file(board_file, MINIMUM_TRACK_WIDTH_MM)
            differential = measure_differential_paths(Board.from_file(str(board_file)), spec)
            rows[case] = dict(
                board_sha256=board_digest,
                spec_sha256=spec_digest,
                trace_width_status=widths['status'],
                minimum_mm=widths['observed_min_width_mm'],
                differential_pair_statuses=dict(Counter(pair['status'] for pair in differential['pairs'])),
            )
        result['runs'][run] = dict(manifest_sha256=expected_digest, cases=rows)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
