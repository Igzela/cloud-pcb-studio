"""Extract the pre-export FastRoute timing and work counts from saved Case 5 files."""
import argparse
import hashlib
import json
from pathlib import Path
import re


PASS = re.compile(
    r'^\s*(\d+\.\d+) INFO +Auto-routing pass #(\d+) was completed in (\d+\.\d+) seconds '
    r'with score (\S+) \((\d+) unrouted and (\d+) violations?\) '
    r'\(routed (\d+), failed (\d+), ripped (\d+)\)\.', re.MULTILINE
)
DEADLINE = re.compile(r'^\s*(\d+\.\d+) WARN +--max-time \((\d+) s\) reached:', re.MULTILINE)
PAIR_SETUP = re.compile(r'diff pairs pre-routed in (\d+\.\d+) s \((\d+) items fixed during routing\)')
FANOUT = re.compile(r'Fanout stage completed: (\d+) passes, completed in (\d+\.\d+) seconds\.')
STAGES = {
    'coupled': ('fastroute_primary.log', 'fastroute_coupled_report.json', 'board_fastroute_coupled.ses'),
    'individual': ('fastroute_individual.log', 'fastroute_individual_report.json',
                   'board_fastroute_individual.ses'),
}
ARMS = ('control', 'plated-lands')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def hashes(root, paths):
    return {name: sha(root / name) for name in paths}


def records(root, arm):
    directory = root / arm
    processes = {row['log']: row for row in read(directory / 'router_processes.json')}
    features = {}
    for stage, (log_name, report_name, ses_name) in STAGES.items():
        log = (directory / log_name).read_text()
        report = read(directory / report_name)
        process = processes[log_name]
        if report['input'] != process['command'][process['command'].index('-de') + 1]:
            raise ValueError(f'{arm} {stage} does not record the same logical DSN input')
        time, budget = DEADLINE.search(log).groups()
        passes = [
            dict(number=int(number), elapsed_s=float(elapsed), duration_s=float(duration),
                 work=dict(score=float(score), unrouted=int(unrouted), violations=int(violations),
                           routed=int(routed), failed=int(failed), ripped=int(ripped)))
            for elapsed, number, duration, score, unrouted, violations, routed, failed, ripped in PASS.findall(log)
        ]
        if [row['number'] for row in passes] != list(range(1, len(passes) + 1)):
            raise ValueError(f'{arm} {stage} contains nonsequential pass IDs')
        fanout_count, fanout_s = FANOUT.search(log).groups()
        pair_setup = PAIR_SETUP.search(log)
        features[stage] = dict(
            command=[argument.replace(f'/{arm}/', '/{arm}/') for argument in process['command']],
            returncode=process['returncode'], wrapper_timed_out=process['timed_out'],
            router_version=report['fastroute'], time_report_s=report['time_s'],
            deadline_s=int(budget), deadline_warning_elapsed_s=float(time),
            pair_setup_s=float(pair_setup[1]) if pair_setup else None,
            pair_setup_fixed_items=int(pair_setup[2]) if pair_setup else None,
            fanout_passes=int(fanout_count), fanout_s=float(fanout_s),
            passes=passes, report_stats=report['stats'],
            artifacts_sha256=hashes(directory, (log_name, report_name, ses_name)),
        )
    free = processes['freerouting.log']
    return dict(
        primary=features,
        freerouting=dict(returncode=free['returncode'], wrapper_timed_out=free['timed_out'],
                         log_sha256=sha(directory / 'freerouting.log')),
        entire_solver_exit=(root / f'{arm}-exit.txt').read_text().strip(),
        frozen_toolchain_and_spec_digests=(root / f'{arm}-recovered-input-digests.txt').read_text().splitlines(),
        shared_input_artifact_sha256=hashes(directory, (
            'effective_spec.json', 'diff_pairs.txt', 'pair_tuning.txt', 'board_freerouting.dsn',
            'board.dsn', 'dense_escape_candidate/micro_escape/board.dsn',
        )),
        selected_dense_result=read(directory / 'dense_escape.json')['status'],
        process_log_sha256=sha(directory / 'router_processes.json'),
    )


def summary(arms, stage):
    control, trial = (arms[arm]['primary'][stage] for arm in ARMS)
    control_passes, trial_passes = (row['passes'] for row in (control, trial))
    equal_work_prefix = []
    for before, after in zip(control_passes, trial_passes):
        if before['work'] != after['work']:
            break
        equal_work_prefix.append(before['number'])
    warning_in_last_pass = [
        row['passes'][-2]['elapsed_s'] < row['deadline_warning_elapsed_s'] < row['passes'][-1]['elapsed_s']
        for row in (control, trial)
    ]
    return dict(
        same_normalized_command=control['command'] == trial['command'],
        recorded_pass_count=[len(row['passes']) for row in (control, trial)],
        fully_matching_logged_work_prefix=len(equal_work_prefix),
        deadline_warning_during_last_reported_pass=warning_in_last_pass,
        achieved_unrouted_connections=[row['report_stats']['unrouted'] for row in (control, trial)],
        elapsed_to_last_matching_pass_s=[row['passes'][len(equal_work_prefix) - 1]['elapsed_s']
                                         for row in (control, trial)],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    root = parser.parse_args().archive
    arms = {arm: records(root, arm) for arm in ARMS}
    similarities = {stage: summary(arms, stage) for stage in STAGES}
    if not all(row['same_normalized_command'] and all(row['deadline_warning_during_last_reported_pass'])
               for row in similarities.values()):
        raise ValueError('router command or deadline behavior changed')
    controls, trial = (arms[arm] for arm in ARMS)
    for arm in arms.values():
        files = arm['shared_input_artifact_sha256']
        if arm['selected_dense_result'] != 'accepted' or files['board.dsn'] != files['dense_escape_candidate/micro_escape/board.dsn']:
            raise ValueError('unexpected early DSN retention')
    print(json.dumps(dict(
        arm_order=list(ARMS), summary=similarities,
        same_saved_input_hashes=controls['shared_input_artifact_sha256'] == trial['shared_input_artifact_sha256'],
        same_toolchain_digests=controls['frozen_toolchain_and_spec_digests'] == trial['frozen_toolchain_and_spec_digests'],
        first_primary_dsn_bytes='UNAVAILABLE_OVERWRITTEN_BY_SELECTED_DENSE_DSN',
        arms=arms,
    ), indent=2))


if __name__ == '__main__':
    main()
