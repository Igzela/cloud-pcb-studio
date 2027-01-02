"""Repeatable optimization rounds. Always invoke after source scripts/env.sh.

Each round evaluates a concrete source revision and hypothesis, not an automatic
self-modifying loop. Existing baselines and sealed references remain untouched.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from importlib.metadata import distributions
from pathlib import Path

from cloud_pcb.general_solver.optimization import GERBER_LAYERS,atomic_json,compare_candidate,digest,input_conflicts,report_metrics,triage,write_review
from cloud_pcb.verify_gate.fabrication_drills import FABRICATION_DRILL_ARTIFACTS
from cloud_pcb.verify_gate.gerber_drc import COPPER_LAYERS
from scripts.run_blind_v3 import code_fingerprint

ROOT=Path(__file__).resolve().parents[1]
DEFAULT_SUITE=ROOT/'benchmark_case/optimization_suite.json'
STATE=ROOT/'artifacts/optimization/state.json'
PENDING_REVIEW = 'solver_complete_review_pending'
FAILURE_REPORT = 'execution_failure.json'
SOLVER_OUTPUTS = {'solver.log', 'blind_run_report.json', 'routed.kicad_pcb', 'assembly.html'} | {
    'gerbers/' + name for name in GERBER_LAYERS | {'PTH.drl', 'NPTH.drl'}}
REVIEW_OUTPUTS = {'browser.log', 'assembly_oblique.png', 'assembly_top.png', 'assembly_side.png', 'assembly_black.png',
                  'assembly_browser_report.json', 'metrics.json', 'reference_pour_comparison.json', FAILURE_REPORT}
REVIEW_OUTPUTS.update(name + '.tmp' for name in tuple(REVIEW_OUTPUTS) if name.endswith('.json'))
REFRESHED_CASE_ARTIFACTS = frozenset((
    'browser.log', 'assembly_browser_report.json', 'assembly_oblique.png',
    'assembly_top.png', 'assembly_side.png', 'assembly_black.png',
    'reference_pour_comparison.json', 'metrics.json',
))


def now():return datetime.now(timezone.utc).isoformat()


def local_path(name):
    path=(ROOT/name).resolve()
    if not path.is_relative_to(ROOT):raise ValueError('path outside project: '+str(name))
    return path


def read_suite(path):
    suite=json.loads(Path(path).read_text())
    if suite.get('schema_version')!=1:raise ValueError('unsupported optimization suite schema')
    ids=[c['id'] for c in suite['cases']]
    if len(ids)!=len(set(ids)) or not ids:raise ValueError('dataset IDs must be unique and nonempty')
    for case in suite['cases']:
        if not re.fullmatch(r'[a-zA-Z0-9_-]+',case['id']):raise ValueError('unsafe dataset ID')
        if case['split'] not in ('regression','sealed_holdout'):raise ValueError('unknown dataset split')
        if digest(local_path(case['spec']))!=case['spec_sha256']:raise ValueError('blind input hash changed: '+case['id'])
        if case.get('exposure_manifest'):
            exposure=json.loads(local_path(case['exposure_manifest']).read_text())
            if exposure['status']=='unsealed' and case['split']!='regression':raise ValueError('exposed case cannot be a holdout: '+case['id'])
            if exposure['status']=='sealed' and case['split']!='sealed_holdout':raise ValueError('sealed case cannot be used for optimization: '+case['id'])
        elif case['split']=='sealed_holdout':raise ValueError('holdout requires explicit sealing metadata')
    return suite


def verify_manifest(pointer, *, require_complete=True):
    path=local_path(pointer['manifest'])
    if digest(path)!=pointer['sha256']:raise ValueError('baseline manifest hash changed')
    manifest=json.loads(path.read_text())
    accepted_statuses={'frozen','complete'}
    if not require_complete:
        accepted_statuses.update(('incomplete', 'invalidated'))
    if manifest.get('status') not in accepted_statuses:raise ValueError('manifest is not a finalized eligible record')
    if pointer.get('source_archive') and digest(local_path(pointer['source_archive']))!=pointer['source_archive_sha256']:raise ValueError('baseline source archive changed')
    for entry in manifest['cases']:
        if entry['status']!='complete' and (require_complete or entry['status']!='failed'):
            raise ValueError('manifest has an ineligible case status')
        for name,sha in entry['artifacts'].items():
            if digest(local_path(name))!=sha:raise ValueError('baseline artifact changed: '+name)
        directory=local_path(entry['outdir'])
        if {str(p.relative_to(ROOT)) for p in directory.rglob('*') if p.is_file()}!=set(entry['artifacts']):raise ValueError('baseline artifact file set changed')
    for group in ('evidence','inputs'):
        for name,sha in manifest.get(group,{}).items():
            if digest(local_path(name))!=sha:raise ValueError('baseline evidence changed: '+name)
    return manifest


def case_artifacts(directory):
    return {name: digest(path) for name, path in resume_inventory(directory).items()}


def solver_artifacts(directory, files):
    review = {str((directory / name).relative_to(ROOT)) for name in REVIEW_OUTPUTS}
    return {name: value for name, value in files.items() if name not in review}


def verify_checkpoint_copper(directory, audit, artifacts):
    copper = [directory / 'gerbers' / (layer.replace('.', '_') + '.gbr') for layer in COPPER_LAYERS]
    paths = [directory / 'routed.kicad_pcb', *copper]
    measured = audit['sha256']
    if set(measured) != {str(path) for path in paths}:
        raise ValueError('fabrication land audit must cover the candidate board and all four copper Gerbers')
    for path in paths:
        key = str(path.relative_to(ROOT))
        if key not in artifacts or artifacts[key] != measured[str(path)]:
            raise ValueError('candidate copper changed after the fabrication land audit: ' + key)


def active_pointer(suite):
    return json.loads(STATE.read_text())['active_baseline'] if STATE.exists() else suite['baseline']


def latest_round_status():
    """Check the published round separately from the active baseline."""
    pointer_path = ROOT / 'artifacts/optimization/last_run.json'
    if not pointer_path.is_file():
        return None
    details = {}
    try:
        latest = json.loads(pointer_path.read_text())
        path = local_path(latest['directory']) / 'manifest.json'
        pointer = {'manifest': str(path.relative_to(ROOT)), 'sha256': latest['manifest_sha256']}
        details = {'directory': latest['directory'], 'promoted': latest['promoted']}
        details['recorded_status'] = json.loads(path.read_text()).get('status')
        verify_manifest(pointer, require_complete=False)
        return dict(details, integrity='verified')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return dict(details, integrity='unverified', error=str(exc))


def _read_unfinalized_attempts(directory, activity):
    attempts = []
    for path in sorted((directory / 'runs').glob('*/manifest.json'), reverse=True):
        relative = str(path.parent.relative_to(ROOT))
        try:
            manifest = json.loads(path.read_text())
            if manifest['status'] != 'running':
                continue
            cases = manifest['cases']
            if not isinstance(cases, list):
                raise ValueError('manifest cases must be a list')
            attempt = dict(
                directory=relative, recorded_status='running', activity=activity,
                started_at=manifest.get('started_at'), variant=manifest.get('variant'),
                complete_cases=[case['id'] for case in cases if case['status'] == 'complete'],
                failed_cases=[case['id'] for case in cases if case['status'] == 'failed'],
            )
            pending = [case['id'] for case in cases if case['status'] == PENDING_REVIEW]
            if pending:
                attempt['pending_review_cases'] = pending
            attempts.append(attempt)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            attempts.append(dict(directory=relative, recorded_status=None, activity='unknown', error=str(exc)))
    return attempts


def unfinalized_attempts():
    """Read committed case entries and observe the existing writer lock."""
    directory = ROOT / 'artifacts/optimization'
    try:
        with (directory / '.run.lock').open('rb') as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return _read_unfinalized_attempts(directory, 'possibly_active')
            return _read_unfinalized_attempts(directory, 'abandoned')
    except OSError:
        return _read_unfinalized_attempts(directory, 'unknown')


def verify_measured_drill_artifacts(entry, metrics):
    """Ensure the archived digests describe the exact bytes used for measurement."""
    measured = metrics.get('fabrication_drills', {}).get('input_sha256')
    if measured is None:
        return
    for name, filename in FABRICATION_DRILL_ARTIFACTS.items():
        relative = str(Path(entry['outdir']) / filename)
        if entry['artifacts'].get(relative) != measured[name]:
            raise ValueError('measured fabrication artifact differs from archive: ' + relative)


def _resolve_workers(value, num_cases):
    if value is None:
        return 1
    if isinstance(value, bool):
        raise ValueError('workers must be a positive integer or "auto"')
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw == 'auto':
            return min(max(1, num_cases), max(1, (os.cpu_count() or 2) // 2))
        if not raw.isdigit():
            raise ValueError('workers must be a positive integer or "auto"')
        parsed = int(raw)
    elif isinstance(value, int):
        parsed = value
    else:
        raise ValueError('workers must be a positive integer or "auto"')
    if parsed < 1:
        raise ValueError('workers must be a positive integer or "auto"')
    return min(parsed, max(1, num_cases))


def baseline_measurements(suite, pointer, *, workers=None):
    manifest = verify_manifest(pointer)
    entries = {str(c.get('id', c.get('case'))): c for c in manifest['cases']}
    work = []
    for case in suite['cases']:
        if case['split'] != 'regression':
            continue
        key = str(case['legacy_case']) if pointer['format'] == 'v3_freeze' else case['id']
        if key not in entries:
            raise ValueError('baseline does not cover regression dataset: ' + case['id'])
        entry = entries[key]
        if entry['spec_sha256'] != case['spec_sha256']:
            raise ValueError('baseline input differs from suite: ' + case['id'])
        work.append((case, entry))

    def _audit_case(item):
        case, entry = item
        directory = local_path(entry['outdir'])
        report = json.loads((directory / 'blind_run_report.json').read_text())
        spec = json.loads(local_path(case['spec']).read_text())
        measured = report_metrics(
            report,
            directory / 'routed.kicad_pcb',
            spec,
            verify_drills=True,
            verify_lands=True,
            verify_npth_tracks=True,
        )
        verify_measured_drill_artifacts(entry, measured)
        detail = dict(
            ground_fill_ratio=report['gnd_pour_stats']['fill_ratio'],
            artifact_directory=str(directory.relative_to(ROOT)),
        )
        return case['id'], measured, report, detail

    if workers is None:
        max_workers = min(len(work), max(1, (os.cpu_count() or 2) // 2)) if len(work) > 1 else 1
    else:
        max_workers = _resolve_workers(workers, len(work))
    if max_workers > 1:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            outputs = list(pool.map(_audit_case, work))
    else:
        outputs = [_audit_case(item) for item in work]

    result = {}
    reports = {}
    details = {}
    for case_id, measured, report, detail in outputs:
        result[case_id] = measured
        reports[case_id] = report
        details[case_id] = detail
    return result, reports, details


def round_reference_pours(baseline_board, candidate_board):
    from kiutils.board import Board
    from cloud_pcb.general_solver.run_blind import _plane_ground_net
    from cloud_pcb.verify_gate.reference_pours import compare_reference_pours

    def read_board(path):
        try:
            return Board.from_file(str(path)), []
        except Exception as exc:
            # KiUtils raises bare Exception for some malformed saved boards.
            return None, [str(exc) or 'Could not read the board']

    before, baseline_issues = read_board(baseline_board)
    after, candidate_issues = read_board(candidate_board)
    net = _plane_ground_net(before) if before is not None else None
    if net is None:
        if not baseline_issues:
            baseline_issues = ['No saved reference ground net']
        # Check the candidate's own geometry even if the historical board is unreadable.
        net = _plane_ground_net(after) if after is not None else None
    return compare_reference_pours(before, after, net.name if net else None,
                                   baseline_issues=baseline_issues, candidate_issues=candidate_issues)


def source_snapshot(suite_path):
    result=code_fingerprint();result[str(Path(suite_path).resolve().relative_to(ROOT))]=digest(suite_path)
    return result


def assert_unchanged(snapshot,suite):
    if source_snapshot(suite)!=snapshot:raise RuntimeError('source or suite changed during round; outputs cannot be promoted')
    read_suite(suite)


def read_copied_input(name, expected_sha):
    path = local_path(name)
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != expected_sha:
        raise ValueError('copied blind input hash changed: ' + str(path.relative_to(ROOT)))
    return content


def sourced_process(argv,log,timeout):
    """A sourced shell precedes every new Python/router toolchain process."""
    with Path(log).open('w') as stream:
        process=subprocess.Popen(['bash','-lc','source scripts/env.sh && exec '+shlex.join([str(v) for v in argv])],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
        try:return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:os.killpg(process.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:os.killpg(process.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                process.wait()
            return 124


def inspect_browser(directory):
    from PIL import Image
    import numpy as np
    path=directory/'assembly_browser_report.json'
    path.unlink(missing_ok=True)
    for view in ('oblique', 'top', 'side', 'black'):
        (directory / f'assembly_{view}.png').unlink(missing_ok=True)
    rc=sourced_process(['node','scripts/inspect_assembly.mjs',directory],directory/'browser.log',180)
    report=json.loads(path.read_text()) if path.exists() else dict(passed=False,error='browser report missing')
    for view in ('oblique','top','side'):
        image=directory/f'assembly_{view}.png';report[view+'_pixel_std']=float(np.asarray(Image.open(image).convert('RGB'),dtype=float).std()) if image.exists() else 0.
    report['passed']=rc==0 and report.get('passed') is True and all(report[v+'_pixel_std']>10 for v in ('oblique','top','side'))
    atomic_json(path,report)
    return report


def diagnose(suite,pointer):
    measurements,reports,details=baseline_measurements(suite,pointer);tasks=[]
    for case in suite['cases']:
        if case['id'] not in measurements:continue
        conflicts=input_conflicts(json.loads(local_path(case['spec']).read_text()))
        tasks.extend(triage(case['id'],reports[case['id']],measurements[case['id']],conflicts))
    return dict(status='baseline_diagnosed',created_at=now(),baseline=pointer,measurements=measurements,case_details=details,tasks=tasks,decision=dict(eligible_for_baseline=False,engineering_pass=None,reason='diagnosis only'))


def write_round_record(directory, manifest, result, source_archive):
    atomic_json(directory / 'result.json', result)
    write_review(directory, result)
    manifest['evidence'] = {
        str(path.relative_to(ROOT)): digest(path)
        for path in (directory / 'result.json', directory / 'review.md', directory / 'review.html')
    }
    manifest['evidence'][str((directory / 'pytest.log').relative_to(ROOT))] = manifest['tests']['sha256']
    manifest['evidence'][str(source_archive.relative_to(ROOT))] = manifest['source_archive_sha256']
    path = directory / 'manifest.json'
    atomic_json(path, manifest)
    return dict(format='optimization_round', manifest=str(path.relative_to(ROOT)), sha256=digest(path))


def _probe_tool_runtime(executable, version_args=('--version',)):
    if not executable:
        return dict(present=False, path=None, version=None, sha256=None)
    path = Path(executable)
    version = None
    try:
        completed = subprocess.run(
            [str(path), *version_args],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        output = (completed.stdout or '') + '\n' + (completed.stderr or '')
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        version = next((line for line in lines if any(ch.isalnum() for ch in line)), None)
    except (OSError, subprocess.SubprocessError):
        version = None
    sha256 = None
    try:
        if path.is_file():
            sha256 = digest(path)
    except OSError:
        sha256 = None
    return dict(present=True, path=str(path), version=version, sha256=sha256)


def _resolve_chromium_binary():
    """Mirror bin/chromium search order so toolchain hashes the real browser binary."""
    search_roots = []
    explicit = os.environ.get('PLAYWRIGHT_BROWSERS_PATH')
    if explicit:
        search_roots.append(Path(explicit))
    search_roots.append(ROOT / '.run/cache/ms-playwright')
    for base in search_roots:
        for candidate in sorted(base.glob('chromium_headless_shell-*/chrome-linux/headless_shell')):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    if Path('/usr/bin/chromium').is_file() and os.access('/usr/bin/chromium', os.X_OK):
        return '/usr/bin/chromium'
    wrapper = ROOT / 'bin/chromium'
    if wrapper.is_file() and os.access(wrapper, os.X_OK):
        return str(wrapper)
    return shutil.which('chromium')


def round_runtime():
    packages = sorted((dist.metadata.get('Name', ''), str(dist.version), dist.read_text('RECORD') or '')
                      for dist in distributions())
    tools = {}
    for name in ('python', 'fastroute', 'freerouting-cli'):
        executable = shutil.which(name)
        tools[name] = digest(executable) if executable else None
    toolchain = {
        'node': _probe_tool_runtime(shutil.which('node')),
        'chromium': _probe_tool_runtime(_resolve_chromium_binary()),
        'ngspice': _probe_tool_runtime(shutil.which('ngspice')),
        'kicad-cli': _probe_tool_runtime(shutil.which('kicad-cli')),
    }
    return dict(python=sys.version, platform=platform.platform(),
                python_executable_sha256=digest(sys.executable), python_packages_sha256=digest_bytes(packages),
                solver_executables_sha256=tools, toolchain=toolchain)


def resume_file(path):
    if path.resolve() != path or not path.is_file():
        raise ValueError(f'resume evidence must be a regular file inside the donor: {path}')
    return path


def resume_inventory(directory):
    if directory.resolve() != directory or not directory.is_dir():
        raise ValueError(f'resume case directory is missing or linked: {directory}')
    files = {}
    for path in directory.rglob('*'):
        if path.is_symlink():
            raise ValueError(f'resume case contains a linked artifact: {path}')
        if not path.is_dir():
            files[str(path.relative_to(ROOT))] = resume_file(path)
    return files


def donor_case_files(directory, entry):
    files = resume_inventory(directory)
    if entry['status'] == PENDING_REVIEW:
        files = solver_artifacts(directory, files)
    if set(files) != set(entry['artifacts']):
        raise ValueError('resume donor case artifact file set changed: ' + entry['id'])
    if (entry['status'] == 'failed'
            and entry['solver_artifacts'] != solver_artifacts(directory, entry['artifacts'])):
        raise ValueError('resume donor raw solver checkpoint differs from the failed case archive: ' + entry['id'])
    return files


def read_resume_donor(name, runs, experiment, pointer, runtime):
    donor = ROOT / name
    if donor.parent != runs or donor.resolve() != donor:
        raise ValueError('resume donor must be a direct run directory in artifacts/optimization/runs')
    path = resume_file(donor / 'manifest.json')
    content = path.read_bytes()
    manifest = json.loads(content)
    if manifest.get('status') not in ('running', 'incomplete'):
        raise ValueError('resume donor must be running or incomplete')
    if (manifest.get('experiment_key') != digest_bytes(experiment)
            or manifest.get('code') != experiment['code'] or manifest.get('variant') != experiment['variant']
            or manifest.get('case_timeout_s') != experiment['case_timeout_s']
            or manifest.get('selected_inputs') != experiment['inputs']):
        raise ValueError('resume donor experiment does not match source, selected inputs or settings')
    if manifest.get('baseline') != pointer:
        raise ValueError('resume donor baseline does not match the active baseline')
    if (any(manifest.get(key) != value for key, value in runtime.items())
            or manifest.get('freerouting_runtime') != experiment.get('freerouting_runtime')):
        raise ValueError('resume donor runtime does not match the current toolchain')
    if digest(resume_file(donor / 'source.tar.gz')) != manifest['source_archive_sha256']:
        raise ValueError('resume donor source archive hash changed')
    tests = manifest.get('tests', {})
    if tests.get('passed') is not True or tests.get('returncode') != 0:
        raise ValueError('resume donor lacks a successful pytest checkpoint')
    if digest(resume_file(donor / 'pytest.log')) != tests['sha256']:
        raise ValueError('resume donor pytest log hash changed')

    cases = {}
    seen = set()
    for entry in manifest['cases']:
        case_id = entry['id']
        if case_id not in experiment['inputs'] or case_id in seen:
            raise ValueError('resume donor has an unexpected or duplicate case: ' + case_id)
        seen.add(case_id)
        status = entry['status']
        if status == 'failed' and 'solver_artifacts' not in entry:
            continue
        if status not in ('complete', PENDING_REVIEW, 'failed'):
            raise ValueError('resume donor has an invalid case checkpoint: ' + case_id)
        directory = donor / case_id
        expected_sha = experiment['inputs'][case_id]
        copied = resume_file(donor / 'inputs' / (case_id + '.json'))
        if (entry['spec_sha256'] != expected_sha
                or manifest['inputs'].get(str(copied.relative_to(ROOT))) != expected_sha):
            raise ValueError('resume donor case input does not match the suite: ' + case_id)
        read_copied_input(copied, expected_sha)
        files = donor_case_files(directory, entry)
        if status != 'complete' or 'solver_returncode' in entry:
            if type(entry.get('solver_returncode')) is not int or entry['solver_returncode'] != 0:
                raise ValueError('resume donor lacks successful solver exit: ' + case_id)
        if status == 'failed':
            expected_files = SOLVER_OUTPUTS | {FAILURE_REPORT}
        elif status == PENDING_REVIEW:
            expected_files = SOLVER_OUTPUTS
        else:
            expected_files = {'solver.log', 'blind_run_report.json', 'routed.kicad_pcb', 'assembly.html',
                              'assembly_browser_report.json', 'metrics.json'}
        if (entry['outdir'] != str(directory.relative_to(ROOT))
                or not expected_files.issubset(str(file.relative_to(directory)) for file in files.values())):
            raise ValueError('resume donor case artifact file set changed: ' + case_id)
        for key, file in files.items():
            if digest(file) != entry['artifacts'][key]:
                raise ValueError('resume donor case artifact hash changed: ' + key)
        cases[case_id] = entry
    if manifest['cases'] and not cases:
        raise ValueError('resume donor has no reusable solver or complete case checkpoint')
    return dict(directory=str(donor.relative_to(ROOT)), manifest_sha256=hashlib.sha256(content).hexdigest()), cases


def copy_resume_case(resumed_from, case_id, entry, out, expected_sha):
    donor = ROOT / resumed_from['directory']
    if digest(resume_file(donor / 'manifest.json')) != resumed_from['manifest_sha256']:
        raise ValueError('resume donor manifest changed during the round')
    read_copied_input(resume_file(donor / 'inputs' / (case_id + '.json')), expected_sha)
    directory = donor / case_id
    files = donor_case_files(directory, entry)
    raw_files = solver_artifacts(directory, files)
    copied = {}
    for key, source in files.items():
        if key not in raw_files:
            if digest(source) != entry['artifacts'][key]:
                raise ValueError('resume donor case artifact hash changed: ' + key)
            continue
        target = out / source.relative_to(directory)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(resume_file(source), target)
        value = digest(target)
        if value != entry['artifacts'][key]:
            raise ValueError('resume donor case artifact hash changed: ' + key)
        copied[str(target.relative_to(ROOT))] = value
    return copied


def verify_reused_artifacts(entry, donor_artifacts):
    """Bind reviewed solver output to the copied donor, excluding refreshed review files."""
    def solver_artifacts(files, directory):
        return {
            str(Path(name).relative_to(directory)): sha
            for name, sha in files.items()
            if str(Path(name).relative_to(directory)) not in REFRESHED_CASE_ARTIFACTS
        }

    before = solver_artifacts(donor_artifacts, entry['reused_from'])
    after = solver_artifacts(entry['artifacts'], entry['outdir'])
    if before != after:
        changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
        raise ValueError('reused solver artifacts changed during review: ' + ', '.join(changed))


def run_round(args):
    case_timeout = getattr(args, 'case_timeout', None)
    if not isinstance(case_timeout, int) or isinstance(case_timeout, bool) or case_timeout < 1:
        raise ValueError('case timeout must be a positive integer')
    no_promote = bool(getattr(args, 'no_promote', False))
    suite=read_suite(args.suite);pointer=active_pointer(suite)
    all_ids={c['id'] for c in suite['cases'] if c['split']=='regression'}
    selected=all_ids if args.cases=='all' else set(args.cases.split(','))
    if not selected or not selected.issubset(all_ids):raise ValueError('run accepts exposed regression IDs only; sealed holdouts cannot be optimization cases')
    selected_cases = [case for case in suite['cases'] if case['id'] in selected]
    resolved_workers = _resolve_workers(getattr(args, 'workers', 1), len(selected_cases))
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,47}',args.label):raise ValueError('label must be a short lowercase filename token')
    snapshot=source_snapshot(args.suite)
    experiment = dict(code=snapshot, variant=args.variant, inputs={c['id']:c['spec_sha256'] for c in suite['cases'] if c['id'] in selected}, case_timeout_s=case_timeout)
    jvm_runtime = None
    if args.variant in ('freerouting-jvm', 'direct-repair', 'placement-recovery', 'two-sided-recovery', 'dense-escape-repair', 'guard-holes'):
        from cloud_pcb.layout_route.freerouting_runtime import resolve_freerouting_jvm
        jvm_runtime = resolve_freerouting_jvm(ROOT).provenance
        experiment['freerouting_runtime'] = jvm_runtime
    experiment_key = digest_bytes(experiment)
    runtime = round_runtime()
    runs=ROOT/'artifacts/optimization/runs';runs.mkdir(parents=True,exist_ok=True)
    resume_from = getattr(args, 'resume_from', None)
    resumed_from, reusable = read_resume_donor(resume_from, runs, experiment, pointer, runtime) if resume_from else (None, {})
    for previous in runs.glob('*/manifest.json'):
        record=json.loads(previous.read_text())
        if record.get('experiment_key')==experiment_key and record.get('status')=='complete':raise ValueError('identical experiment already completed: '+str(previous.parent.relative_to(ROOT))+'; edit a concrete hypothesis implementation before starting another round')
    directory=runs/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'-'+args.label);directory.mkdir()
    (directory/'inputs').mkdir()
    source_archive=directory/'source.tar.gz'
    with tarfile.open(source_archive,'w:gz') as archive:
        for name in sorted(snapshot):archive.add(ROOT/name,arcname=name,recursive=False)
    manifest=dict(schema_version=1,status='running',started_at=now(),hypothesis=args.hypothesis,variant=args.variant,experiment_key=experiment_key,code=snapshot,source_archive_sha256=digest(source_archive),baseline=pointer,cases=[],case_timeout_s=args.case_timeout,workers=resolved_workers,selected_inputs=experiment['inputs'],**runtime)
    if jvm_runtime is not None:
        manifest['freerouting_runtime'] = jvm_runtime
    if resumed_from is not None:
        manifest['resumed_from'] = resumed_from
    atomic_json(directory/'manifest.json',manifest)
    baseline, _, baseline_details = baseline_measurements(suite,pointer)
    result=dict(status='running',hypothesis=args.hypothesis,baseline=pointer,measurements={},case_details={},tasks=[],failures=[])
    if resumed_from is not None:
        result['resumed_from'] = resumed_from
    print(json.dumps(dict(event='round_start',directory=str(directory.relative_to(ROOT)),cases=sorted(selected))),flush=True)
    start=time.monotonic()
    tests_rc=sourced_process(['python','-m','pytest','-v'],directory/'pytest.log',600)
    tests_log=(directory/'pytest.log').read_text()
    manifest['tests']=dict(returncode=tests_rc,passed=tests_rc==0,summary=next((line for line in reversed(tests_log.splitlines()) if re.search(r'\d+ passed',line)),tests_log[-800:]),sha256=digest(directory/'pytest.log'))
    try:
        assert_unchanged(snapshot,args.suite)
        if tests_rc!=0:raise RuntimeError('pytest failed; no expensive board runs started')
        state_lock = threading.Lock()
        selected_ids = [case['id'] for case in selected_cases]
        manifest_entries = {}
        copied_inputs = {}
        case_outs = {}
        manifest.setdefault('inputs', {})
        for case in selected_cases:
            case_id = case['id']
            out = directory / case_id
            out.mkdir()
            copied = directory / 'inputs' / (case_id + '.json')
            expected_sha = case['spec_sha256']
            manifest['inputs'][str(copied.relative_to(ROOT))] = expected_sha
            copied.write_bytes(local_path(case['spec']).read_bytes())
            entry = dict(id=case_id, outdir=str(out.relative_to(ROOT)), spec_sha256=expected_sha, status='pending')
            manifest_entries[case_id] = entry
            copied_inputs[case_id] = copied
            case_outs[case_id] = out
            manifest['cases'].append(entry)
        atomic_json(directory / 'manifest.json', manifest)

        def _execute_case(case):
            case_id = case['id']
            out = case_outs[case_id]
            copied = copied_inputs[case_id]
            expected_sha = case['spec_sha256']
            entry = manifest_entries[case_id]
            t0 = time.monotonic()
            with state_lock:
                assert_unchanged(snapshot, args.suite)
                entry['status'] = 'running'
                print(json.dumps(dict(event='case_start', case=case_id)), flush=True)
            solver_checkpoint = None
            measured = None
            detail = None
            case_tasks = []
            case_failure = None
            try:
                command = ['python', '-m', 'cloud_pcb.general_solver.run_blind', '--spec', copied, '--outdir', out]
                if args.variant in ('supply-semantics', 'scoped-supply'):
                    command.append('--derive-power')
                if args.variant == 'scoped-supply':
                    command.append('--scoped-power')
                if args.variant == 'octagonal-fanout':
                    command.append('--octagonal-fanout')
                if args.variant == 'value-normalize':
                    command.append('--value-normalize')
                if jvm_runtime is not None:
                    command.append('--freerouting-jvm')
                if args.variant in ('direct-repair', 'placement-recovery', 'two-sided-recovery', 'dense-escape-repair', 'guard-holes'):
                    command.append('--direct-repair')
                if args.variant in ('placement-recovery', 'dense-escape-repair', 'guard-holes'):
                    command.append('--placement-recovery')
                if args.variant == 'two-sided-recovery':
                    command.append('--two-sided-recovery')
                if args.variant == 'guard-holes':
                    command.append('--guard-holes')
                if args.variant in ('dense-escape-repair', 'guard-holes'):
                    command.append('--dense-escape-repair')
                read_copied_input(copied, expected_sha)
                if case_id in reusable:
                    raw = copy_resume_case(resumed_from, case_id, reusable[case_id], out, expected_sha)
                    with state_lock:
                        entry['reused_from'] = str(Path(resumed_from['directory']) / case_id)
                    # Legacy complete cases have no recorded solver exit. Review them directly.
                    rc = reusable[case_id].get('solver_returncode')
                else:
                    rc = sourced_process(command, out / 'solver.log', args.case_timeout)
                    if type(rc) is not int or rc != 0:
                        raise RuntimeError('solver process exit ' + str(rc))
                    raw = case_artifacts(out)
                if rc is not None:
                    required = {str((out / name).relative_to(ROOT)) for name in SOLVER_OUTPUTS}
                    if raw != solver_artifacts(out, raw) or not required.issubset(raw):
                        raise ValueError('solver output set is incomplete or contains review files')
                    with state_lock:
                        assert_unchanged(snapshot, args.suite)
                    if (round_runtime() != runtime or
                            (jvm_runtime is not None and resolve_freerouting_jvm(ROOT).provenance != jvm_runtime)):
                        raise ValueError('runtime changed during solver execution')
                    read_copied_input(copied, expected_sha)
                    with state_lock:
                        entry.update(status=PENDING_REVIEW, solver_returncode=rc, artifacts=raw)
                        atomic_json(directory / 'manifest.json', manifest)
                    solver_checkpoint = raw
                spec_bytes = read_copied_input(copied, expected_sha)
                report = json.loads((out / 'blind_run_report.json').read_text())
                spec = json.loads(spec_bytes)
                browser = inspect_browser(out)
                metrics = report_metrics(report, out / 'routed.kicad_pcb', spec, verify_drills=True, require_land_report=True, verify_npth_tracks=True)
                if not browser['passed']:
                    metrics['evidence_errors'].append('browser assembly verification failed')
                if jvm_runtime is not None:
                    comparison = report.get('freerouting_comparison') or {}
                    if comparison.get('runtime') != jvm_runtime:
                        metrics['evidence_errors'].append('Freerouting JVM runtime differs from the frozen provenance')
                    if comparison.get('status') != 'completed':
                        metrics['evidence_errors'].append('Freerouting comparison did not complete: ' + comparison.get('error', 'missing comparison'))
                conflicts = input_conflicts(spec)
                detail = dict(
                    ground_fill_ratio=report['gnd_pour_stats']['fill_ratio'],
                    artifact_directory=str(out.relative_to(ROOT)),
                    electrical_derivations=report.get('electrical_derivations', []),
                    input_conflicts=conflicts,
                )
                baseline_board = local_path(baseline_details[case_id]['artifact_directory']) / 'routed.kicad_pcb'
                pour_comparison = round_reference_pours(baseline_board, out / 'routed.kicad_pcb')
                comparison_file = out / 'reference_pour_comparison.json'
                atomic_json(comparison_file, pour_comparison)
                detail['reference_pour_comparison'] = dict(
                    status=pour_comparison['status'],
                    net=pour_comparison['net'],
                    issues=pour_comparison['issues'],
                    baseline_issues=pour_comparison['baseline_issues'],
                    candidate_issues=pour_comparison['candidate_issues'],
                    file=str(comparison_file.relative_to(ROOT)),
                    layers={layer: {name: value for name, value in row.items() if not name.startswith('largest_')}
                            for layer, row in pour_comparison['layers'].items()},
                )
                if 'reused_from' in entry:
                    detail['reused_from'] = entry['reused_from']
                atomic_json(out / 'metrics.json', metrics)
                artifacts = case_artifacts(out)
                verify_checkpoint_copper(out, metrics['fabrication_lands'], artifacts)
                if rc is not None and solver_artifacts(out, artifacts) != raw:
                    raise ValueError('solver output bytes or file set changed during review: ' + case_id)
                measured = metrics
                case_tasks = triage(case_id, report, metrics, conflicts)
                with state_lock:
                    entry['artifacts'] = artifacts
                    entry.update(status='complete', browser_passed=browser['passed'])
            except Exception as exc:
                case_failure = dict(case=case_id, error=str(exc), traceback=traceback.format_exc())
                atomic_json(out / FAILURE_REPORT, case_failure)
                try:
                    artifacts = case_artifacts(out)
                    inv_error = None
                except (OSError, ValueError) as inventory_error:
                    artifacts = {}
                    inv_error = str(inventory_error)
                with state_lock:
                    entry.update(status='failed', error=str(exc))
                    if solver_checkpoint is not None:
                        entry['solver_artifacts'] = solver_checkpoint
                    entry['artifacts'] = artifacts
                    if inv_error is not None:
                        entry['artifact_error'] = inv_error
            with state_lock:
                assert_unchanged(snapshot, args.suite)
                entry['runtime_s'] = round(time.monotonic() - t0, 3)
                atomic_json(directory / 'manifest.json', manifest)
                print(json.dumps(dict(event='case_finish', case=case_id, status=entry['status'], runtime_s=entry['runtime_s'])), flush=True)
            return case_id, measured, detail, case_tasks, case_failure

        if resolved_workers > 1:
            with ThreadPoolExecutor(max_workers=resolved_workers) as pool:
                futures = [pool.submit(_execute_case, case) for case in selected_cases]
                case_results = [fut.result() for fut in futures]
        else:
            case_results = [_execute_case(case) for case in selected_cases]

        by_id = {case_id: (measured, detail, case_tasks, case_failure)
                 for case_id, measured, detail, case_tasks, case_failure in case_results}
        manifest['cases'] = [manifest_entries[case_id] for case_id in selected_ids]
        result['measurements'] = {}
        result['case_details'] = {}
        result['tasks'] = []
        result['failures'] = []
        for case_id in selected_ids:
            measured, detail, case_tasks, case_failure = by_id[case_id]
            if measured is not None:
                result['measurements'][case_id] = measured
            if detail is not None:
                result['case_details'][case_id] = detail
            result['tasks'].extend(case_tasks)
            if case_failure is not None:
                result['failures'].append(case_failure)
        reference_pours = {case: details['reference_pour_comparison'] for case, details in result['case_details'].items()
                           if 'reference_pour_comparison' in details}
        result['decision']=compare_candidate(
            baseline, result['measurements'], full_suite=selected==all_ids and not result['failures'],
            tests_passed=tests_rc==0, reference_pours=reference_pours,
        )
        manifest['status']='complete' if not result['failures'] else 'incomplete'
    except Exception as exc:
        manifest['status']='invalidated';result['failures'].append(dict(error=str(exc),traceback=traceback.format_exc()));result['decision']=dict(eligible_for_baseline=False,engineering_pass=None,reason=str(exc))
    result['status']=manifest['status'];result['runtime_s']=round(time.monotonic()-start,3);manifest['finished_at']=now();manifest['runtime_s']=result['runtime_s'];manifest['decision']=result['decision']
    try:
        verify_manifest(pointer)
        assert_unchanged(snapshot,args.suite)
        for name, expected_sha in manifest.get('inputs', {}).items():
            read_copied_input(name, expected_sha)
        for entry in manifest['cases']:
            if entry['status'] == 'complete':
                verify_measured_drill_artifacts(entry, result['measurements'][entry['id']])
                if 'reused_from' in entry:
                    donor_entry = reusable[entry['id']]
                    verify_reused_artifacts(entry, donor_entry.get('solver_artifacts', donor_entry['artifacts']))
    except Exception as exc:
        manifest['status']=result['status']='invalidated'
        result['decision']=manifest['decision']=dict(eligible_for_baseline=False,engineering_pass=None,reason=str(exc))
        result['failures'].append(dict(error=str(exc)))
    promotion_skipped_reason = 'no_promote' if no_promote else None
    if no_promote:
        manifest['promoted'] = result['promoted'] = False
        manifest['promotion_skipped_reason'] = result['promotion_skipped_reason'] = promotion_skipped_reason
    new_pointer = write_round_record(directory, manifest, result, source_archive)
    promoted=False
    if result['decision'].get('eligible_for_baseline'):
        try:
            verify_manifest(new_pointer)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            reason = 'candidate integrity check failed: ' + str(exc)
            manifest['status'] = result['status'] = 'invalidated'
            result['decision'] = manifest['decision'] = dict(eligible_for_baseline=False, engineering_pass=None, reason=reason)
            result['failures'].append(dict(error=reason))
            if no_promote:
                promotion_skipped_reason = 'invalidated'
                manifest['promotion_skipped_reason'] = result['promotion_skipped_reason'] = promotion_skipped_reason
            new_pointer = write_round_record(directory, manifest, result, source_archive)
        else:
            if not no_promote:
                state=json.loads(STATE.read_text()) if STATE.exists() else dict(history=[],active_baseline=pointer)
                if state['active_baseline']!=pointer:raise RuntimeError('baseline changed concurrently')
                state['history'].append(dict(at=now(),previous=pointer,new=new_pointer));state['active_baseline']=new_pointer;atomic_json(STATE,state);promoted=True
    if not no_promote:
        atomic_json(ROOT/'artifacts/optimization/last_run.json',dict(directory=str(directory.relative_to(ROOT)),manifest_sha256=new_pointer['sha256'],promoted=promoted))
    finish_event = dict(event='round_finish',status=manifest['status'],promoted=promoted,regressions=len(result['decision'].get('regressions',[])),improvements=len(result['decision'].get('improvements',[])),directory=str(directory.relative_to(ROOT)))
    if no_promote:
        finish_event['promotion_skipped_reason'] = promotion_skipped_reason
    print(json.dumps(finish_event),flush=True)
    return 0 if manifest['status']=='complete' else 1


def digest_bytes(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--suite',type=Path,default=DEFAULT_SUITE)
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('status');sub.add_parser('history')
    run=sub.add_parser('run');run.add_argument('--label',required=True);run.add_argument('--hypothesis',required=True);run.add_argument('--cases',default='all');run.add_argument('--case-timeout',type=int,default=900);run.add_argument('--variant',choices=('stable','supply-semantics','scoped-supply','octagonal-fanout','value-normalize','freerouting-jvm','direct-repair','placement-recovery','two-sided-recovery','dense-escape-repair', 'guard-holes'),default='stable')
    run.add_argument('--resume-from', type=Path, help='reuse verified case checkpoints from an unfinalized run directory')
    run.add_argument('--no-promote', action='store_true', help='evaluate and write round records without updating state.json or last_run.json')
    run.add_argument('-j', '--workers', default='1', help='number of concurrent case workers (positive integer or "auto", default 1)')
    args=parser.parse_args()
    if os.environ.get('PCB_STUDIO_ROOT')!=str(ROOT):parser.error('run source scripts/env.sh before invoking Python')
    if args.command=='history':
        for path in sorted((ROOT/'artifacts/optimization/runs').glob('*/manifest.json')):
            m=json.loads(path.read_text());print(json.dumps(dict(path=str(path.relative_to(ROOT)),status=m['status'],hypothesis=m['hypothesis'],decision=m.get('decision')),ensure_ascii=False))
        return 0
    suite=read_suite(args.suite)
    if args.command=='status':
        result=diagnose(suite,active_pointer(suite));target=ROOT/'artifacts/optimization/status';target.mkdir(parents=True,exist_ok=True)
        result['last_round'] = latest_round_status()
        result['unfinalized_attempts'] = unfinalized_attempts()
        atomic_json(target/'result.json',result);write_review(target,result)
        print(json.dumps(dict(cases=len(result['measurements']), tasks=len(result['tasks']),
                              report=str((target/'review.md').relative_to(ROOT)), last_round=result['last_round'],
                              unfinalized_attempts=result['unfinalized_attempts']), ensure_ascii=False))
        return 0
    lock=ROOT/'artifacts/optimization/.run.lock';lock.parent.mkdir(parents=True,exist_ok=True)
    with lock.open('w') as handle:
        try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:parser.error('another optimization round is already running')
        if args.case_timeout<1:parser.error('case timeout must be positive')
        try:_resolve_workers(args.workers,1)
        except ValueError as exc:parser.error(str(exc))
        return run_round(args)


if __name__=='__main__':raise SystemExit(main())
