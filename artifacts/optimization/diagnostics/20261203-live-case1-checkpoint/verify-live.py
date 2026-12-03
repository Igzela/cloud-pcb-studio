"""Independently check the real Case 1 interrupted solver and resumed review."""
import argparse
import json
from pathlib import Path

from cloud_pcb.general_solver.optimization import digest
from scripts import optimize_pcb as workflow


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('proof', type=Path)
    parser.add_argument('--pointer', type=Path)
    args = parser.parse_args()
    root = workflow.ROOT
    donor_dir = root / (args.proof / 'donor-directory.txt').read_text().strip()
    donor_path = donor_dir / 'manifest.json'
    donor = read(donor_path)
    pending = donor['cases'][0]
    check(donor['status'] == 'running' and pending['id'] == 'case1', 'wrong donor round')
    check(pending['status'] == workflow.PENDING_REVIEW, 'missing pending checkpoint')
    check(type(pending['solver_returncode']) is int and pending['solver_returncode'] == 0, 'missing successful solver result')
    check((args.proof / 'donor-exit.txt').read_text().strip() == '143', 'interrupt was not observed')
    check(digest(donor_path) == digest(args.proof / 'pending-manifest.json'), 'donor manifest changed')
    check(digest(donor_dir / 'source.tar.gz') == donor['source_archive_sha256'], 'donor source archive changed')
    check(digest(donor_dir / 'pytest.log') == donor['tests']['sha256'] and donor['tests']['passed'], 'donor tests did not pass')
    raw_source = {
        str((root / name).relative_to(root / pending['outdir'])): expected
        for name, expected in pending['artifacts'].items()
    }
    for name, expected in pending['artifacts'].items():
        check(digest(root / name) == expected, f'donor artifact changed: {name}')
    check(workflow.SOLVER_OUTPUTS <= set(raw_source), 'incomplete donor raw inventory')
    check(not (workflow.REVIEW_OUTPUTS & set(raw_source)), 'donor included review artifacts')

    pointer = read(args.pointer or root / 'artifacts/optimization/last_run.json')
    resumed_dir = root / pointer['directory']
    resumed_file = resumed_dir / 'manifest.json'
    resumed = workflow.verify_manifest({
        'manifest': str(resumed_file.relative_to(root)), 'sha256': pointer['manifest_sha256'],
        'source_archive': str((resumed_dir / 'source.tar.gz').relative_to(root)),
        'source_archive_sha256': read(resumed_file)['source_archive_sha256'],
    })
    check(resumed['status'] == 'complete' and not pointer['promoted'], 'resume completion or promotion inconsistent')
    check(resumed['tests']['passed'] and resumed['tests']['returncode'] == 0, 'fresh full tests not proven')
    check(resumed['experiment_key'] == donor['experiment_key'] and resumed['code'] == donor['code'], 'experiment changed')
    check(resumed['resumed_from']['manifest_sha256'] == digest(donor_path), 'donor provenance differs')
    check(resumed['baseline'] == donor['baseline'] == read(workflow.STATE)['active_baseline'], 'active baseline changed')
    check(len(resumed['cases']) == 1, 'unexpected selected cases')
    entry = resumed['cases'][0]
    check(entry['id'] == 'case1' and entry['status'] == 'complete', 'Case 1 did not complete')
    check(entry['reused_from'] == pending['outdir'] and entry['solver_returncode'] == 0, 'raw solver reuse not proven')
    destination = root / entry['outdir']
    final_files = {str((root / path).relative_to(destination)): sha for path, sha in entry['artifacts'].items()}
    check(all(final_files.get(path) == wanted for path, wanted in raw_source.items()), 'a recovered file differs')
    review = set(final_files) - set(raw_source)
    check({'browser.log', 'assembly_browser_report.json', 'metrics.json', 'reference_pour_comparison.json'} <= review,
          'fresh independent evidence incomplete')
    browser = read(destination / 'assembly_browser_report.json')
    metrics = read(destination / 'metrics.json')
    check(browser['passed'] is True and entry['browser_passed'] is True, 'browser check failed')
    check(metrics['evidence_errors'] == [] and metrics['values']['opens'] == metrics['values']['shorts'] == 0,
          'independent saved-board audit failed')
    land = metrics['fabrication_lands']
    check(land['status'] == 'PASS', 'independent copper land audit failed')
    workflow.verify_checkpoint_copper(destination, land, entry['artifacts'])
    print(json.dumps({
        'status': 'verified', 'donor_process_exit': 143,
        'donor_manifest': str(donor_path.relative_to(root)), 'donor_manifest_sha256': digest(donor_path),
        'resume_manifest': str(resumed_file.relative_to(root)), 'resume_manifest_sha256': digest(resumed_file),
        'experiment_key': resumed['experiment_key'],
        'donor_tests': donor['tests'], 'fresh_resume_tests': resumed['tests'],
        'reused_raw_files': len(raw_source), 'fresh_review_artifacts': sorted(review),
        'board_and_four_copper_bound': True, 'passed_copper_lands': sum(row['matched_count'] for row in land['layers'].values()),
        'independent_opens': metrics['values']['opens'], 'independent_shorts': metrics['values']['shorts'],
        'resume_case_runtime_s': entry['runtime_s'], 'promoted': pointer['promoted'],
    }, indent=2))


if __name__ == '__main__':
    main()
