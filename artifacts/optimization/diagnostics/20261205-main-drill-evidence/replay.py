"""Recheck narrow release metrics and route geometry against frozen main and archives."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from kiutils.board import Board

from cloud_pcb.general_solver.geometry import drill_geometry
from cloud_pcb.general_solver.optimization import report_metrics
from scripts.optimize_pcb import verify_measured_drill_artifacts

RUNS = {
    '20261122T134458373666Z-exact-geometry-and-micro-escape':
        '7309e96543ef15e2d5c2fa1afe3e53f37665e7d9bbe80f76fa3940542f46c418',
    '20261202T171538050000Z-primary-micro-budget-full':
        'c2affa4a4a7c5857a64d3e98941e1e8e219149e70cce180356ccc0400b91e43b',
}
CASES = {'case1', 'case2', 'case3', 'case4', 'case5', 'case10', 'case11'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def verify(root, entry, path):
    actual = digest(path)
    require(actual == entry['artifacts'][str(path.relative_to(root))], f'frozen artifact changed: {path}')
    return actual


MAIN = '0a05ff96b652adcfae841bf46866ed184bd8a090'


def historical_function(root, filename, name):
    source = subprocess.check_output(['git', '-C', root, 'show', f'{MAIN}:{filename}'], text=True)
    namespace = {'__name__': '__historical_pcb_measurement__'}
    exec(compile(source, filename, 'exec'), namespace)
    return namespace[name]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    root = parser.parse_args().root.resolve()
    main_report = historical_function(root, 'cloud_pcb/general_solver/optimization.py', 'report_metrics')
    main_drill = historical_function(root, 'cloud_pcb/general_solver/geometry.py', 'drill_geometry')
    rounds = {}
    for run, expected in RUNS.items():
        manifest = root / 'artifacts/optimization/runs' / run / 'manifest.json'
        require(digest(manifest) == expected, f'frozen manifest changed: {run}')
        entries = {entry['id']: entry for entry in read(manifest)['cases']}
        require(set(entries) == CASES, f'wrong exposed case set: {run}')
        cases = rounds[run] = {}
        for case, entry in entries.items():
            directory = root / entry['outdir']
            board_path = directory / 'routed.kicad_pcb'
            spec_path = directory / 'effective_spec.json'
            report_path = directory / 'blind_run_report.json'
            for path in (board_path, spec_path, report_path):
                verify(root, entry, path)
            report, spec = read(report_path), read(spec_path)
            baseline_metrics = main_report(report, board_path, spec)
            release_metrics = report_metrics(report, board_path, spec, verify_drills=True)
            verify_measured_drill_artifacts(entry, release_metrics)
            drills = release_metrics.pop('fabrication_drills')
            require(drills['status'] == 'PASS', f'failed drill evidence in {run} {case}')
            require(release_metrics == baseline_metrics, f'prior optimization metrics changed in {run} {case}')
            board = Board.from_file(str(board_path))
            pads = [(footprint, pad) for footprint in board.footprints for pad in footprint.pads if pad.drill]
            for footprint, pad in pads:
                require(main_drill(footprint, pad).wkb == drill_geometry(footprint, pad).wkb,
                        f'changed hole keepout geometry in {run} {case}')
            cases[case] = dict(old_metrics_equal=True, hole_shapes_with_identical_wkb=len(pads),
                               input_sha256=drills['input_sha256'], drill_groups={
                                   name: group['observed_count'] for name, group in drills['groups'].items()})
    print(json.dumps(dict(main=MAIN, rounds=rounds), indent=2))


if __name__ == '__main__':
    main()
