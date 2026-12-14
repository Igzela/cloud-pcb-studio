"""Keep all original bytes except deterministic via insertions in a modern-fill projection."""
from pathlib import Path
import json
import sys
import subprocess
from collections import Counter


def measure(path):
    target = path.with_suffix('.json')
    subprocess.run(['kicad-cli','pcb','drc','--all-track-errors','--format','json','-o',
                    str(target),str(path)],check=True,timeout=60,stdout=sys.stderr)
    data = json.loads(target.read_text())
    return dict(unconnected=[[i['description'] for i in row['items']] for row in data['unconnected_items']],
                violations=Counter(v['type'] for v in data['violations']))


folder = Path(sys.argv[1])
original = (folder/'source.modern.kicad_pcb').read_bytes()
stitched = (folder/'stitched.modern.kicad_pcb').read_bytes()
count = len(json.loads(folder.with_suffix('.json').read_text())['points'])
rows = [line for line in stitched.splitlines(keepends=True) if line.startswith(b'  (via ')][-count:]
assert all(v not in original for v in rows)
start = original.rindex(b'  (via ')
end = original.index(b'\n',start)+1
variants = {'one_'+str(i):original[:end]+via+original[end:] for i,via in enumerate(rows)}
variants['all'] = original[:end]+b''.join(rows)+original[end:]
variants['reserialized'] = stitched.replace(b''.join(rows),b'')
assert variants['reserialized']!=stitched
results = {}
for key,raw in variants.items():
    path = folder/(key+'.kicad_pcb')
    path.write_bytes(raw)
    results[key] = measure(path)
    print(key,len(results[key]['unconnected']),file=sys.stderr)
print(json.dumps(results,indent=2,sort_keys=True))
