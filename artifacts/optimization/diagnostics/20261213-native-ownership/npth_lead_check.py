"""Verify the local lead translation against the raw control and prior bypass."""
from collections import Counter
from pathlib import Path
import json
import sys
import subprocess
import tempfile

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
    raw = arm/'routed.kicad_pcb'
    parent = root/'reserve-505'/'routed.kicad_pcb'
    if edit['source'] != digest(parent) or saved['input'] != digest(raw):
        raise ValueError('lead source or pour input drift')
    # Older directories may contain a DRC report for a different board of the same name.
    with tempfile.TemporaryDirectory() as scratch:
        out = Path(scratch)/'native.json'
        subprocess.run(['bash','-c','source scripts/env.sh && kicad-cli pcb drc --all-track-errors --format json -o "$1" "$2"',
                        'native',str(out),str(raw)], check=True, stdout=subprocess.DEVNULL)
        native = json.loads(out.read_text())
        if native['source'] != raw.name or digest(raw) != saved['input']:
            raise ValueError('DRC source drift')
        (arm/'native-lead.json').write_bytes(out.read_bytes())
    claims = dict(lvs_opens=saved['opens'], lvs_shorts=saved['shorts'], via_in_pad_violations=saved['via_in_pad'])
    return dict(edit=edit, native_unfilled=dict(sha256=digest(arm/'native-lead.json'), board=saved['input'],
                violations=Counter(v['type'] for v in native['violations']),missing=len(native['unconnected_items'])),
                lvs=measure(case,path,claims), fill=saved,
                from_control=compare(root/'control/poured-lead.kicad_pcb',path),
                from_bypass=compare(root/'reserve-505/poured-reserve-505.kicad_pcb',path))


if __name__=='__main__':
    print(json.dumps(check(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
