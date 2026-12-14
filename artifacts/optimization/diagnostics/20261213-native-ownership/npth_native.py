"""Strip zones only in scratch copies, then compare native track/NPTH pairs by location."""
from pathlib import Path
from collections import Counter
import json
import re
import subprocess
import sys
from cloud_pcb.verify_gate.npth_tracks import audit_npth_tracks
from ownership import digest


def point(xy):
    return tuple(round(v, 4) for v in xy)


def check(src, tmp):
    text = src.read_text()
    stripped = re.sub(r'^  \(zone .*?^  \)\s*?$', '', text, flags=re.M | re.S)
    if '(zone ' in stripped:
        raise ValueError('unrecognized zone')
    tmp.write_text(stripped)
    expected = audit_npth_tracks(src, .25)
    actual = audit_npth_tracks(tmp, .25)
    for key in ('segments','holes','violations','measured_min_mm','issues'):
        if expected[key] != actual[key]:
            raise ValueError('geometry drift')
    out = tmp.with_suffix('.json')
    subprocess.run(['bash','-c','source scripts/env.sh && kicad-cli pcb drc --all-track-errors --format json -o "$1" "$2"',
                    'drc',str(out),str(tmp)], stdout=subprocess.DEVNULL, check=True, timeout=45)
    observed = []
    for v in json.loads(out.read_text())['violations']:
        if v['type'] != 'hole_clearance':
            continue
        items = {i['description'].split()[0]: i['pos'] for i in v['items']}
        if set(items)=={'Track','NPTH'}:
            observed.append(tuple(point([items[k]['x'],items[k]['y']]) for k in ('Track','NPTH')))
    pairs = [(point(r['start_mm']),point(r['drill_axis_mm'][0])) for r in actual['violations']]
    return dict(source=digest(src), scratch=digest(tmp), drc=digest(out), observed=observed,
                calculated=pairs, same=Counter(observed)==Counter(pairs))


base, dest = map(Path, sys.argv[1:])
dest.mkdir()
for i in (11,5,2,4,1):
    result = check(base/f'case{i}/routed.kicad_pcb',dest/f'{i}.kicad_pcb')
    (dest/f'{i}.result.json').write_text(json.dumps(result,indent=2))
    print(i, result['same'], len(result['observed']), flush=True)
