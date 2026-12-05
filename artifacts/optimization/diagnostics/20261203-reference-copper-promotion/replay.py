"""Re-measure the seven frozen exposed board pairs without changing old decisions."""
import argparse
import json
from pathlib import Path

from cloud_pcb.general_solver.optimization import compare_candidate, digest
from scripts.optimize_pcb import round_reference_pours

BASELINE = '20261122T134458373666Z-exact-geometry-and-micro-escape'
CANDIDATE = '20261202T171538050000Z-primary-micro-budget-full'
CASES = ('case1', 'case2', 'case3', 'case4', 'case5', 'case10', 'case11')
MANIFEST_HASHES = {
    BASELINE: '7309e96543ef15e2d5c2fa1afe3e53f37665e7d9bbe80f76fa3940542f46c418',
    CANDIDATE: 'c2affa4a4a7c5857a64d3e98941e1e8e219149e70cce180356ccc0400b91e43b',
}


def verified_artifact(root, run, case, name):
    directory = root / 'artifacts/optimization/runs' / run
    manifest_path = directory / 'manifest.json'
    if digest(manifest_path) != MANIFEST_HASHES[run]:
        raise ValueError(f'Frozen manifest changed: {manifest_path}')
    manifest = json.loads(manifest_path.read_text())
    entry = next(row for row in manifest['cases'] if row['id'] == case and row['status'] == 'complete')
    artifact = directory / case / name
    actual = digest(artifact)
    if entry['artifacts'][str(artifact.relative_to(root))] != actual:
        raise ValueError(f'Artifact hash mismatch for {artifact}')
    return artifact, actual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, help='repository checkout containing the frozen rounds')
    args = parser.parse_args()

    baseline_metrics = {}
    candidate_metrics = {}
    reference_pours = {}
    input_sha256 = {}
    for case in CASES:
        paths = []
        for run, metrics in ((BASELINE, baseline_metrics), (CANDIDATE, candidate_metrics)):
            board_path, board_sha256 = verified_artifact(args.root, run, case, 'routed.kicad_pcb')
            metrics_path, metrics_sha256 = verified_artifact(args.root, run, case, 'metrics.json')
            paths.append(board_path)
            metrics[case] = json.loads(metrics_path.read_text())
            input_sha256[str(board_path.relative_to(args.root))] = board_sha256
            input_sha256[str(metrics_path.relative_to(args.root))] = metrics_sha256
        reference_pours[case] = round_reference_pours(*paths)

    historical = reference_pours['case11']['layers']['F.Cu']
    diagnostic = compare_candidate(baseline_metrics, candidate_metrics, full_suite=False, tests_passed=False,
                                   reference_pours=reference_pours)
    losses = [
        row for row in diagnostic['regressions']
        if row['metric'] == 'reference_copper_area_mm2'
    ]
    if not {('case3', 'F.Cu', -14.346093), ('case10', 'In2.Cu', -1.459022)} <= {
        (row['case'], row['layer'], row['change_mm2']) for row in losses
    }:
        raise ValueError('Expected archived layer regressions are missing')
    if (historical['status'], historical['baseline_status'], historical['candidate_status']) != (
        'UNKNOWN', 'UNKNOWN', 'MEASURED'
    ):
        raise ValueError('Unexpected archived Case 11 top-layer provenance')
    print(json.dumps(dict(input_sha256=input_sha256, manifest_sha256=MANIFEST_HASHES, losses=losses,
                          unknown=diagnostic['reference_copper_unknown'], reference_pours=reference_pours), indent=2))


if __name__ == '__main__':
    main()
