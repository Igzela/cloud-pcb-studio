"""Recheck exposed Case 1 from the historical restart receipt on current code."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from cloud_pcb.general_solver.optimization import digest, report_metrics
from scripts import optimize_pcb as workflow

DONOR = Path('artifacts/optimization/runs/20261129T022547620582Z-native-serialized-zones')
DONOR_SHA = '38cb6e035fa951d319828f68059df875c6ca72bb829e89d7a067f99dedda63aa'


def expect_rejection(operation, message):
    try:
        operation()
    except ValueError as exc:
        if message not in str(exc):
            raise
        return str(exc)
    raise RuntimeError(f'expected rejection containing {message!r}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive_checkout', type=Path)
    args = parser.parse_args()
    archive = args.archive_checkout.resolve()
    manifest_path = archive / DONOR / 'manifest.json'
    if digest(manifest_path) != DONOR_SHA:
        raise ValueError('historical checkpoint manifest hash differs from the restart receipt')
    manifest = json.loads(manifest_path.read_bytes())
    historical_experiment = {
        'code': manifest['code'], 'variant': manifest['variant'],
        'case_timeout_s': manifest['case_timeout_s'], 'inputs': manifest['selected_inputs'],
        'freerouting_runtime': manifest['freerouting_runtime'],
    }
    runtime = workflow.round_runtime()
    historical_runtime = {key: manifest[key] for key in runtime}
    release_root = workflow.ROOT
    release_experiment = {**historical_experiment, 'code': workflow.code_fingerprint()}
    with TemporaryDirectory(prefix='resume-audit-', dir=release_root / '.run') as tmp:
        out = Path(tmp) / 'case1'
        out.mkdir()
        try:
            workflow.ROOT = archive
            incompatible_source = expect_rejection(
                lambda: workflow.read_resume_donor(DONOR, archive / DONOR.parent, release_experiment,
                                                   manifest['baseline'], runtime),
                'resume donor experiment does not match',
            )
            resumed_from, inventories = workflow.read_resume_donor(
                DONOR, archive / DONOR.parent, historical_experiment, manifest['baseline'], historical_runtime,
            )
            workflow.copy_resume_case(resumed_from, 'case1', inventories['case1'], out,
                                      historical_experiment['inputs']['case1'])
        finally:
            workflow.ROOT = release_root

        spec = json.loads((archive / DONOR / 'inputs/case1.json').read_bytes())
        report = json.loads((out / 'blind_run_report.json').read_bytes())
        browser = workflow.inspect_browser(out)
        metrics = report_metrics(report, out / 'routed.kicad_pcb', spec, verify_drills=True)
        if not browser['passed'] or metrics['evidence_errors'] or metrics['fabrication_drills']['status'] != 'PASS':
            raise RuntimeError(f'archive replay failed: {browser}, {metrics["evidence_errors"]}, '
                               f'{metrics["fabrication_drills"]["status"]}')

        def checkpoint():
            return {'outdir': str(out.relative_to(release_root)), 'reused_from': str(DONOR / 'case1'),
                    'artifacts': {key: digest(path) for key, path in workflow.resume_inventory(out).items()}}

        entry = checkpoint()
        workflow.verify_measured_drill_artifacts(entry, metrics)
        workflow.verify_reused_artifacts(entry, inventories['case1'])

        pth = out / 'gerbers/PTH.drl'
        pth.write_bytes(pth.read_bytes().replace(b'M30', b'; verification comment\nM30'))
        mutated_entry = checkpoint()
        measured_hash_rejection = expect_rejection(
            lambda: workflow.verify_measured_drill_artifacts(mutated_entry, metrics),
            'measured fabrication artifact differs from archive',
        )
        remeasured = report_metrics(report, out / 'routed.kicad_pcb', spec, verify_drills=True)
        if remeasured['fabrication_drills']['status'] != 'PASS':
            raise RuntimeError('comment-only replacement changed physical drill verification')
        workflow.verify_measured_drill_artifacts(mutated_entry, remeasured)
        donor_hash_rejection = expect_rejection(
            lambda: workflow.verify_reused_artifacts(mutated_entry, inventories['case1']),
            'reused solver artifacts changed during review: gerbers/PTH.drl',
        )

    print(json.dumps({
        'scope': 'historical Case 1 copy and current re-audit; no routing or promotion',
        'donor_manifest_sha256': DONOR_SHA,
        'historical_checkpoints_verified': {case: len(files) for case, files in inventories.items()},
        'new_release_rejects_historical_resume': incompatible_source,
        'browser_passed': browser['passed'],
        'fabrication_drills': metrics['fabrication_drills'],
        'post_measurement_rejection': measured_hash_rejection.replace(entry['outdir'], '<replayed-case>'),
        'remeasured_replacement_status': remeasured['fabrication_drills']['status'],
        'donor_hash_rejection': donor_hash_rejection,
    }, indent=2))


if __name__ == '__main__':
    main()
