"""Verify that the Case 5 posture change introduced a different audited open."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile

from cloud_pcb.general_solver.optimization import compare_candidate, report_metrics

BASELINE_MANIFEST_SHA = '7309e96543ef15e2d5c2fa1afe3e53f37665e7d9bbe80f76fa3940542f46c418'
ROTATION_RECEIPT_SHA = '21cce21d512ff3e15c164bf1e9e67f8a4056dcdce2dff3e5ad386d8847ec1fe8'
ROTATION_SERIALIZED_SHA = 'ba4f6a692f647ccf54f829de53b09d626d874562e80d8f6c1384586b7f7db508'
ROTATION_ARCHIVE_SHA = 'c0c2da5e22840c778b934dfd775c4d0415c338cbd9cabb97a5daf6e3af131cad'


def verified_json(data, expected, label):
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f'Unexpected SHA-256 for {label}')
    return json.loads(data)


def restore_open_evidence(metrics, raw_report):
    reported = report_metrics(raw_report)
    if reported['values']['opens'] != metrics['values']['opens']:
        raise ValueError('Archived measurement and raw LVS open count differ')
    metrics['lvs_open_nets'] = reported['lvs_open_nets']
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path, help='active baseline run directory')
    parser.add_argument('diagnostic', type=Path, help='frozen Case 5 placement diagnostic directory')
    args = parser.parse_args()
    manifest = verified_json((args.baseline / 'manifest.json').read_bytes(), BASELINE_MANIFEST_SHA, 'baseline manifest')
    entry = next(case for case in manifest['cases'] if case['id'] == 'case5' and case['status'] == 'complete')
    prefix = f'artifacts/optimization/runs/{args.baseline.name}/case5'

    def baseline_json(name):
        return verified_json((args.baseline / 'case5' / name).read_bytes(), entry['artifacts'][f'{prefix}/{name}'], name)

    before = restore_open_evidence(baseline_json('metrics.json'), baseline_json('blind_run_report.json'))
    receipt = verified_json((args.diagnostic / 'rotation-receipt.json').read_bytes(), ROTATION_RECEIPT_SHA, 'rotation receipt')
    saved = verified_json((args.diagnostic / 'rotation-serialized-verification.json').read_bytes(),
                          ROTATION_SERIALIZED_SHA, 'serialized rotation verification')
    packet = args.diagnostic / 'rotation-boards-and-audit.tar.gz'
    with packet.open('rb') as handle:
        if hashlib.file_digest(handle, 'sha256').hexdigest() != ROTATION_ARCHIVE_SHA:
            raise ValueError('Unexpected SHA-256 for rotation packet')
    with tarfile.open(packet, 'r:gz') as archive:
        def rotation_json(name):
            handle = archive.extractfile(f'./{name}')
            if handle is None:
                raise ValueError(f'Missing archive member {name}')
            with handle:
                return verified_json(handle.read(), receipt['artifact_sha256'][name], name)

        after = restore_open_evidence(rotation_json('independent-metrics.json'), rotation_json('blind_run_report.json'))
    if after['lvs_open_nets'] != sorted(row['net'] for row in saved['independent_saved_lvs_opens']):
        raise ValueError('Serialized rotation and raw LVS identities differ')
    decision = compare_candidate({'case5': before}, {'case5': after}, full_suite=False, tests_passed=False,
                                 require_lvs_open_nets=True)
    net_regressions = [row for row in decision['regressions'] if row['metric'] == 'lvs_open_net']
    count_regressions = [row for row in decision['regressions'] if row['metric'] == 'opens']
    if before['values']['opens'] != after['values']['opens'] or count_regressions or len(net_regressions) != 1:
        raise ValueError('Expected one new open identity with the same total open count')
    print(json.dumps(dict(
        baseline_manifest_sha256=BASELINE_MANIFEST_SHA, rotation_receipt_sha256=ROTATION_RECEIPT_SHA,
        serialized_rotation_sha256=ROTATION_SERIALIZED_SHA, rotation_archive_sha256=ROTATION_ARCHIVE_SHA,
        baseline_open_nets=before['lvs_open_nets'], rotation_open_nets=after['lvs_open_nets'],
        baseline_open_count=before['values']['opens'], rotation_open_count=after['values']['opens'],
        net_regressions=net_regressions, count_regressions=count_regressions,
    ), indent=2))


if __name__ == '__main__':
    main()
