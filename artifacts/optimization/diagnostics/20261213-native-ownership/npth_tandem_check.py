"""Measure paired saved pours and independently rerun native DRC on raw route copies."""
from collections import Counter
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from ownership import digest, inventory, compare
from npth_connectivity import measure


def native(path):
    sha = digest(path)
    with TemporaryDirectory() as scratch:
        out = Path(scratch)/'drc.json'
        subprocess.run(['bash','-c','source scripts/env.sh && kicad-cli pcb drc --all-track-errors --format json -o "$1" "$2"',
                        'native',str(out),str(path)], check=True, stdout=subprocess.DEVNULL)
        report = json.loads(out.read_text())
        if report['source'] != path.name or digest(path) != sha:
            raise ValueError('DRC input drift')
        hits = [v for v in report['violations'] if v['type']=='hole_clearance' and
                sorted(i['description'].split()[0] for i in v['items']) == ['NPTH','Track']]
        return dict(board=sha, report=digest(out), version=report['kicad_version'],
                    counts=Counter(v['type'] for v in report['violations']),
                    unconnected=len(report['unconnected_items']),npth_track=len(hits))


def evaluate(case, root, arm):
    baseline = inventory(case/'routed.kicad_pcb')
    if inventory(root/'control/routed.kicad_pcb') != baseline:
        raise ValueError('control lost routed objects')
    fills = json.loads((root/f'{arm}-fill.json').read_text())
    result = {}
    for name in ('control', arm):
        row = fills[name]
        raw = root/name/'routed.kicad_pcb'
        path = root/name/f'poured-{arm}.kicad_pcb'
        trial = json.loads((root/name/'trial.json').read_text())
        if (digest(raw) != row['input'] or digest(path) != row['board']
                or digest(raw) != trial['npth']['board_sha256'] or inventory(raw)!=inventory(path)):
            raise ValueError('route or pour mismatch')
        claims = dict(lvs_opens=row['opens'],lvs_shorts=row['shorts'],via_in_pad_violations=row['via_in_pad'])
        audit = measure(case,path,claims)
        if audit['mismatches']:
            raise ValueError('contradictory report')
        result[name] = dict(native_raw=native(raw), nominal=row, drilled=audit,
                            routes=compare(baseline,inventory(path)))
    return result


if __name__=='__main__':
    print(json.dumps(evaluate(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3]),indent=2,allow_nan=False))
