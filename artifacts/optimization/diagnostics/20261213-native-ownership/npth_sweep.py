"""Predeclared sensitivity screen. No per-board selection or baseline promotion."""
from contextlib import redirect_stdout
from pathlib import Path
import json
import sys

from npth_detour import bypass
from npth_pour import pour
from npth_reference import compare
from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs


def sweep(case, root):
    results = {}
    for microns in (505, 525, 550, 600):
        key = f'reserve-{microns}'
        trial = root/key
        with redirect_stdout(sys.stderr):
            bypass(case, root/'control/routed.kicad_pcb', trial, .20, microns/1000)
        data = json.loads((trial/'trial.json').read_text())
        outcomes = pour(case,root,key)
        name = f'poured-{key}.kicad_pcb'
        row = outcomes[key]
        record = dict(edits=data['edits'],npth=row['npth'], ground=row['ground_delta_mm2'],
                      terminals=row['terminals']['status'], pairs=[p['status'] for p in row['pairs']],
                      nominal_opens=row['opens'], shorts=row['shorts'], via_in_pad=row['via_in_pad'],
                      drilled_opens=_check_kicad_drc_and_lvs(trial/name)['lvs_opens'])
        if all(e['feasible'] for e in data['edits']) and data['edits']:
            record['projection'] = compare(root/'control'/name,trial/name)
        results[key] = record
        print(key,record['npth']['status'],len(record['drilled_opens']),file=sys.stderr,flush=True)
    return results


if __name__ == '__main__':
    print(json.dumps(sweep(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
