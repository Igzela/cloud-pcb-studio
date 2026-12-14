"""Verify the local lead translation against the raw control and prior bypass."""
from collections import Counter
from pathlib import Path
import json
import sys

from npth_reference import compare
from npth_connectivity import measure
from ownership import digest


def check(case, root, audit):
    arm = root/'lead'
    path = arm/'poured-lead.kicad_pcb'
    saved = json.loads(audit.read_text())['lead']
    edit = json.loads((arm/'trial.json').read_text())
    if saved['board'] != digest(path) or edit['npth']['board_sha256'] != digest(arm/'routed.kicad_pcb'):
        raise ValueError('lead trial drift')
    native = json.loads((arm/'native.json').read_text())
    claims = dict(lvs_opens=saved['opens'], lvs_shorts=saved['shorts'], via_in_pad_violations=saved['via_in_pad'])
    return dict(edit=edit, native_unfilled=dict(sha256=digest(arm/'native.json'),
                violations=Counter(v['type'] for v in native['violations']),missing=len(native['unconnected_items'])),
                lvs=measure(case,path,claims), fill=saved,
                from_control=compare(root/'control/poured-lead.kicad_pcb',path),
                from_bypass=compare(root/'reserve-505/poured-reserve-505.kicad_pcb',path))


if __name__=='__main__':
    print(json.dumps(check(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
