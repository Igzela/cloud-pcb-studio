"""Separate what-if test under explicit modern fill semantics, never a legacy DRC pass."""
from pathlib import Path
import json
import sys
import subprocess
from collections import Counter


def run(path):
    raw = path.read_bytes()
    assert b'filled_areas_thickness' not in raw and b'(fill yes (mode solid)' in raw
    target = path.with_suffix('.modern.kicad_pcb')
    target.write_bytes(raw.replace(b'(fill yes (mode solid)',b'(filled_areas_thickness no) (fill yes'))
    report = target.with_suffix('.json')
    subprocess.run(['kicad-cli','pcb','drc','--all-track-errors','--format','json','-o',
                    str(report),str(target)],check=True,timeout=45,stdout=sys.stderr)
    d = json.loads(report.read_text())
    def key(v):
        return v['type'],v['description'],tuple(sorted((i['description'],i['pos']['x'],i['pos']['y'])
                                                     for i in v['items']))
    return (Counter(key(v) for v in d['violations'] if v['severity']=='error'),
            Counter(v['type'] for v in d['violations'] if v['severity']=='warning'),
            len(d['unconnected_items']))


data = {}
for folder in sorted(Path(sys.argv[1]).glob('case*')):
    if not folder.is_dir():
        continue
    try:
        (a,wa,ua),(b,wb,ub) = [run(folder/(name+'.kicad_pcb')) for name in ('source','stitched')]
        data[folder.name] = dict(errors=[sum(a.values()),sum(b.values())],added=list((b-a).elements()),
                                 removed=list((a-b).elements()),warnings=[wa,wb],unconnected=[ua,ub])
    except (subprocess.TimeoutExpired,subprocess.CalledProcessError) as exc:
        data[folder.name] = dict(status='UNKNOWN',error=str(exc))
print(json.dumps(data,indent=2,sort_keys=True))
