"""Diagnostic follow-up retaining the two points without an individual open-count increase."""
from pathlib import Path
from collections import Counter
import subprocess
import sys
import json


folder = Path(sys.argv[1])
base = folder/'source.modern.kicad_pcb'
raw = base.read_bytes()
added = [v for v in (folder/'all.kicad_pcb').read_bytes().splitlines(keepends=True)
         if v.startswith(b'  (via ') and v not in raw]
assert len(added)==3
ablation = json.loads(Path(__file__).with_name('ablation.json').read_text())
before = json.loads(base.with_suffix('.json').read_text())
keep = [i for i in range(len(added)) if len(ablation['one_'+str(i)]['unconnected'])<=len(before['unconnected_items'])]
assert len(keep)==2
idx = raw.index(b'\n',raw.rindex(b'  (via '))+1
path = folder/'pair.kicad_pcb'
path.write_bytes(raw[:idx]+b''.join(added[i] for i in keep)+raw[idx:])
report = path.with_suffix('.json')
subprocess.run(['kicad-cli','pcb','drc','--all-track-errors','--format','json','-o',str(report),
                str(path)],check=True,timeout=60,stdout=sys.stderr)
after = json.loads(report.read_text())


def errors(data):
    return Counter((v['type'],v['description'],tuple(sorted((item['description'],item['pos']['x'],item['pos']['y'])
                   for item in v['items']))) for v in data['violations'] if v['severity']=='error')


a,b = errors(before),errors(after)
repeat = folder/'unchanged.json'
subprocess.run(['kicad-cli','pcb','drc','--all-track-errors','--format','json','-o',str(repeat),
                str(base)],check=True,timeout=60,stdout=sys.stderr)
control = json.loads(repeat.read_text())
c = errors(control)
print(json.dumps(dict(indices=keep,unchanged_control=dict(added=len(list((c-a).elements())),
                      removed=len(list((a-c).elements())),opens=len(control['unconnected_items'])),errors=[sum(a.values()),sum(b.values())],
                      added=list((b-a).elements()),removed=list((a-b).elements()),
                      opens=[[[item['description'] for item in v['items']] for v in d['unconnected_items']]
                             for d in (before,after)]),indent=2))
