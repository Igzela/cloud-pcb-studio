"""Remeasure layered LVS from the saved KiCad board of a documented pilot arm."""
from argparse import ArgumentParser
import json
from pathlib import Path

from kiutils.board import Board

from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.layout_route.dsn_ses_bridge import _footprint_ref
from cloud_pcb.verify_gate.gerber_drc import audit_general_board


def load(path):
    return json.loads(path.read_text())


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('case_directory', type=Path)
    args = parser.parse_args()
    directory = args.case_directory
    pcb = directory / 'routed.kicad_pcb'
    report_path = directory / 'blind_run_report.json'
    spec_path = directory / 'effective_spec.json'
    report = load(report_path)
    spec = load(spec_path)
    board = Board.from_file(str(pcb))

    expected = report['placed_positions']
    poses = {}
    pose_differences = []
    for index, footprint in enumerate(board.footprints):
        ref = _footprint_ref(footprint, index)
        if ref not in expected:
            continue
        if ref in poses:
            raise ValueError(f'duplicate saved component: {ref}')
        own = [float(footprint.position.X), float(footprint.position.Y), float(footprint.position.angle or 0)]
        poses[ref] = own
        published = expected[ref]
        if (abs(own[0] - published[0]) > 1e-6 or abs(own[1] - published[1]) > 1e-6
                or abs((own[2] - published[2] + 180) % 360 - 180) > 1e-6):
            pose_differences.append(ref)
    missing = sorted(expected.keys() - poses.keys())
    if missing:
        raise ValueError(f'missing saved components: {missing}')
    audited = audit_general_board(board, spec, poses, report['keepouts'])
    keys = ('lvs_opens', 'lvs_shorts', 'via_in_pad_violations')
    saved = {key: audited[key] for key in keys}
    claims = {key: report['audit']['independent_4layer'][key] for key in keys}
    # Open-group IDs are internal union-find roots. Compare electrical identity.
    signature = lambda rows: sorted((row['net'], row['components'], row['pad_count']) for row in rows)
    matched = (signature(saved['lvs_opens']) == signature(claims['lvs_opens'])
               and saved['lvs_shorts'] == claims['lvs_shorts']
               and saved['via_in_pad_violations'] == claims['via_in_pad_violations'])
    print(json.dumps(dict(input_sha256={p.name: digest(p) for p in (pcb, report_path, spec_path)},
                          verified_poses=len(poses), reported_pose_differences=pose_differences,
                          matches_solver_lvs=matched, saved_lvs=saved, solver_report_lvs=claims), indent=2))


if __name__ == '__main__':
    main()
