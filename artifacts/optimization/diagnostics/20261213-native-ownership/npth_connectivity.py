"""Compare both saved-board verification paths on public and local trial copper."""
import json
from pathlib import Path
import sys

from kiutils.board import Board
from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs
from cloud_pcb.verify_gate.serialized_electrical import recheck_electrical
from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory
from ownership import digest


def measure(case, path, claims):
    saved = Board.from_file(str(path))
    spec = case/'effective_spec.json'
    inventory = audit_terminal_inventory(saved, json.loads(spec.read_text()))
    if not inventory['passed']:
        raise ValueError(inventory)
    electrical = recheck_electrical(saved, claims)
    if electrical['status'] == 'UNKNOWN':
        raise ValueError(electrical)
    independent = _check_kicad_drc_and_lvs(path)
    def groups(rows):
        return sorted((v['net'],v['components'],v['pad_count']) for v in rows)
    if groups(independent['lvs_opens']) != groups(electrical['lvs_opens']):
        raise ValueError('terminal component counts disagree')
    return dict(board_sha256=digest(path), spec_sha256=digest(spec), terminals=inventory['status'],
                independent=independent['lvs_opens'], **electrical)


def replay(base, scratch, evidence):
    results = {}
    for i in (1,2,3,4,5,10,11):
        case = base/f'case{i}'
        report = case/'blind_run_report.json'
        claims = json.loads(report.read_text())['audit']['independent_4layer']
        results[str(i)] = dict(claim_source=digest(report), **measure(case,case/'routed.kicad_pcb',claims))
    trial = evidence/'npth/npth11-strict.json'
    for key, row in json.loads(trial.read_text()).items():
        claims = dict(lvs_opens=row['opens'],lvs_shorts=row['shorts'],via_in_pad_violations=row['via_in_pad'])
        path = scratch/key/'poured-strict.kicad_pcb'
        results[key] = dict(claim_source=digest(trial), **measure(base/'case11',path,claims))
    return results


if __name__ == '__main__':
    print(json.dumps(replay(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
