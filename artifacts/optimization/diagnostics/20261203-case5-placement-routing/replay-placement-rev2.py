"""Three controlled external placements from the exposed Case 5 evidence."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from shutil import copyfile
import subprocess
from time import monotonic

from cloud_pcb.general_solver.optimization import atomic_json, digest, report_metrics
from cloud_pcb.general_solver.placement_input import apply_external_placement
from cloud_pcb.general_solver.run_blind import run_blind_solver
from cloud_pcb.layout_route.freerouting_runtime import resolve_freerouting_jvm
from scripts import optimize_pcb as workflow

BASELINE = Path('artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape')
SUITE = Path('benchmark_case/optimization_suite.json')
MODES = ('original', 'rotation', 'rotation-shift')
OPTIONS = {
    'freerouting_jvm': True,
    'direct_repair': True,
    'dense_escape_repair': True,
    'local_output_preroute': True,
    'extended_primary_optimizer_budget': True,
    'extended_micro_escape_budget': True,
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_text())


def frozen_inputs(screen):
    manifest = load(BASELINE / 'manifest.json')
    check(digest(BASELINE / 'manifest.json') == '7309e96543ef15e2d5c2fa1afe3e53f37665e7d9bbe80f76fa3940542f46c418',
          'active reference manifest hash differs')
    check(digest(screen) == 'b1a195c6312aa04090769491dcf2f6c8ab563b8cb14c46f3ee7b1585ed2aca85',
          'placement screen hash differs')
    dataset = next(case for case in load(SUITE)['cases'] if case['id'] == 'case5')
    check(dataset['split'] == 'regression', 'Case 5 is not exposed')
    entry = next(case for case in manifest['cases'] if case['id'] == 'case5')
    spec = BASELINE / 'inputs/case5.json'
    check(digest(spec) == dataset['spec_sha256'] == entry['spec_sha256'], 'input spec differs')
    report = BASELINE / 'case5/blind_run_report.json'
    board = BASELINE / 'case5/routed.kicad_pcb'
    for source in (report, board):
        check(digest(source) == entry['artifacts'][str(source)], f'frozen file differs: {source}')
    return spec, report, board


def placements(spec, frozen_report, measured):
    positions = frozen_report['placed_positions']
    sides = frozen_report['placement_meta']['component_sides']
    target = measured['target']['component']
    original = measured['target']['original_pose']
    check(positions[target] == original, 'screen target pose differs')
    result = {}
    scope = measured['strategies']['unrouted_ground_skeleton']['best']
    for mode, pose in (
        ('original', original),
        ('rotation', next(row['pose_xy_angle'] for row in scope
                          if row['displacement_mm'] == 0 and row['pose_xy_angle'][2] != original[2])),
        ('rotation-shift', next(row['pose_xy_angle'] for row in scope if row['displacement_mm'] > 0)),
    ):
        mapping = dict(positions)
        mapping[target] = pose
        doc = {'placements': {
            ref: dict(x_mm=point[0], y_mm=point[1], angle_deg=point[2] % 360, side=sides[ref])
            for ref, point in mapping.items()
        }}
        validated, _ = apply_external_placement(deepcopy(spec), doc)
        check(all(validated[ref] == (point[0], point[1], point[2] % 360) for ref, point in mapping.items()),
              'resolved poses differ from the frozen document')
        result[mode] = doc
    check(set(result) == set(MODES), 'incomplete placement matrix')
    return result


def reuse_original(donor, output, probe):
    previous = load(donor / 'preflight.json')
    for field in ('code', 'runtime', 'freerouting_jvm', 'options', 'placement_sha256'):
        check(previous[field] == probe[field], f'original run differs: {field}')
    check(sorted(previous['input_sha256'].values()) == sorted(probe['input_sha256'].values()),
          'original run input changed')
    check((donor / 'original-exit.txt').read_text().strip() == '0', 'original execution did not finish')
    receipt = load(donor / 'original/diagnostic-receipt.json')
    check(receipt['mode'] == 'original' and receipt['status'] == 'reviewed', 'invalid original completion record')
    for relative, expected in receipt['artifact_sha256'].items():
        source = donor / 'original' / relative
        check(source.is_file() and source.resolve().is_relative_to((donor / 'original').resolve())
              and digest(source) == expected, f'original artifact hash differs: {relative}')
        if relative in {'independent-metrics.json', 'reference-pour-comparison.json'}:
            continue
        target = output / relative
        target.parent.mkdir(exist_ok=True, parents=True)
        copyfile(source, target)
    return digest(donor / 'original/diagnostic-receipt.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screen', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--mode', choices=(*MODES, 'preflight'), required=True)
    parser.add_argument('--reuse-original', type=Path)
    args = parser.parse_args()
    if args.mode != 'preflight':
        check(args.out.is_dir(), 'preflight output directory is required')
    spec_path, frozen_report, baseline_board = frozen_inputs(args.screen)
    spec = load(spec_path)
    docs = placements(spec, load(frozen_report), load(args.screen))

    if args.mode == 'preflight':
        args.out.mkdir(parents=True, exist_ok=False)
        root = Path.cwd()
        frozen = workflow.source_snapshot(SUITE)
        source = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
        modifier = subprocess.check_output(
            ['git', 'status', '--porcelain', '--', 'cloud_pcb', 'scripts', 'contracts', 'tests', str(SUITE)], text=True)
        check(not modifier, 'source files modified outside Git revision')
        for mode, pose in docs.items():
            atomic_json(args.out / f'{mode}.json', pose)
        atomic_json(args.out / 'preflight.json', {
            'source_commit': source, 'code': frozen, 'runtime': workflow.round_runtime(),
            'freerouting_jvm': resolve_freerouting_jvm(root).provenance, 'options': OPTIONS,
            'input_sha256': {str(path): digest(path) for path in (spec_path, frozen_report, baseline_board, args.screen)},
            'script_sha256': digest(Path(__file__)),
            'placement_sha256': {mode: digest(args.out / f'{mode}.json') for mode in MODES},
        })
        print(json.dumps({'status': 'preflight', 'component_count': len(docs['original']['placements'])}))
        return

    probe = load(args.out / 'preflight.json')
    check(probe['code'] == workflow.source_snapshot(SUITE), 'source fingerprint changed')
    check(probe['runtime'] == workflow.round_runtime() and
          probe['freerouting_jvm'] == resolve_freerouting_jvm(Path.cwd()).provenance, 'toolchain changed')
    check(probe['script_sha256'] == digest(Path(__file__)) and probe['options'] == OPTIONS, 'runner changed')
    for path, expected in probe['input_sha256'].items():
        check(digest(Path(path)) == expected, f'input changed: {path}')
    pose = args.out / f'{args.mode}.json'
    check(digest(pose) == probe['placement_sha256'][args.mode] and load(pose) == docs[args.mode], 'placement changed')
    out = args.out / args.mode
    out.mkdir()
    started = monotonic()
    donor_receipt = None
    if args.reuse_original:
        check(args.mode == 'original', 'only the completed original pose may be reused')
        donor_receipt = reuse_original(args.reuse_original, out, probe)
    else:
        run_blind_solver(spec_path, out, external_placement=load(pose), **OPTIONS)
    report = load(out / 'blind_run_report.json')
    board = out / 'routed.kicad_pcb'
    check(board.is_file(), 'missing saved board')
    check({ref: list(point) for ref, point in report['placed_positions'].items()} ==
          {ref: [item[key] for key in ('x_mm', 'y_mm', 'angle_deg')]
           for ref, item in docs[args.mode]['placements'].items()}, 'reported placements changed')
    check(report['placement_meta']['component_sides'] ==
          {ref: item['side'] for ref, item in docs[args.mode]['placements'].items()}, 'reported placement sides changed')
    metrics = report_metrics(report, board, load(out / 'effective_spec.json'), require_land_report=True)
    browser = workflow.inspect_browser(out)
    pours = workflow.round_reference_pours(baseline_board, board)
    workflow.assert_unchanged(probe['code'], SUITE)
    check(probe['runtime'] == workflow.round_runtime(), 'toolchain changed during review')
    atomic_json(out / 'independent-metrics.json', metrics)
    atomic_json(out / 'reference-pour-comparison.json', pours)
    inventory = {str(path.relative_to(out)): digest(path) for path in sorted(out.rglob('*')) if path.is_file()}
    atomic_json(out / 'diagnostic-receipt.json', {
        'status': 'reviewed', 'promoted': False, 'mode': args.mode,
        'runtime_seconds': round(monotonic() - started, 3), 'browser_passed': browser['passed'],
        'reused_solver_receipt_sha256': donor_receipt,
        'values': metrics['values'], 'failed_gates': metrics['failed_gates'],
        'evidence_errors': metrics['evidence_errors'], 'copper_lands': metrics['fabrication_lands']['status'],
        'differential': [{'pos_net': pair['pos_net'], 'neg_net': pair['neg_net'], 'status': pair['status']}
                         for pair in metrics.get('differential_paths', {}).get('pairs', [])],
        'reference_copper_mm2': {layer: info.get('change_mm2') for layer, info in pours['layers'].items()},
        'artifact_sha256': inventory,
    })


if __name__ == '__main__':
    main()
