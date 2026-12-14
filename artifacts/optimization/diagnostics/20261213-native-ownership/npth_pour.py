"""Apply the same solver pours to both archived raw imports. No direct repair."""
from pathlib import Path
import json
import sys

from shapely.geometry import Polygon
from cloud_pcb.general_solver.run_blind import _build_4layer_pours_and_stitching, power_islands
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from npth_evaluate import (Board, audit_general_board, audit_terminal_inventory,
                           measure_differential_paths, audit_npth_tracks, digest)


def pour(case, root):
    spec = json.loads((case/'effective_spec.json').read_text())
    report = json.loads((case/'blind_run_report.json').read_text())
    outline = Polygon(spec['board_outline_mm']['vertices_mm'])
    results = {}
    for arm in ('control', sys.argv[3] if len(sys.argv) == 4 else 'protected'):
        folder = root/arm
        raw = folder/'routed.kicad_pcb'
        trial = json.loads((folder/'trial.json').read_text())
        if trial['npth']['board_sha256'] != digest(raw):
            raise ValueError('input drift')
        board = Board.from_file(str(raw))
        keepouts = report['keepouts']
        islands = power_islands(board, outline, spec, keepouts)
        _, stats = _build_4layer_pours_and_stitching(board, outline, keepouts=keepouts, islands=islands)
        output = folder/('poured-' + (sys.argv[3] if len(sys.argv)==4 else 'protected') + '.kicad_pcb')
        board.to_file(str(output))
        saved = Board.from_file(str(output))
        if arm == 'control':
            control = saved
        audit = audit_general_board(saved,spec,report['placed_positions'],keepouts)
        pairs = measure_differential_paths(saved,spec)
        delta = compare_reference_pours(control,saved,'GND')
        results[arm] = dict(input=digest(raw), board=digest(output), fill_ratio=stats['fill_ratio'],
            ground_delta_mm2={k:v.get('change_mm2') for k,v in delta['layers'].items()},
            terminals=audit_terminal_inventory(saved,spec), npth=audit_npth_tracks(output,.5),
            opens=audit['lvs_opens'], shorts=audit['lvs_shorts'], via_in_pad=audit['via_in_pad_violations'],
            pairs=[{k:v for k,v in p.items() if k!='paths'} for p in pairs['pairs']])
    return results


if __name__ == '__main__':
    print(json.dumps(pour(*map(Path, sys.argv[1:3])), indent=2, allow_nan=False))
