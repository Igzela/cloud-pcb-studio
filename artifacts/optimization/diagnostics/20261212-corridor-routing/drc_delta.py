"""Compare error multisets, ignoring volatile UUIDs on KiCad re-import."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys


def read(path):
    subprocess.run(['kicad-cli','pcb','drc','--severity-error','--all-track-errors',
                    '--format','json','-o',str(path.with_suffix('.drc.json')),str(path)],
                   check=True,stdout=sys.stderr)
    d = json.loads(path.with_suffix('.drc.json').read_text())
    def key(row):
        items = tuple(sorted((item['description'],item['pos']['x'],item['pos']['y'])
                             for item in row['items']))
        return row['type'],row['description'],items
    return {section:Counter(map(key,d[section])) for section in ('violations','unconnected_items')}


def compare(folder):
    original = read(folder/'result.kicad_pcb')
    results = {}
    for arm in sys.argv[3:] or ('control','probe'):
        candidate = read(folder/(arm+'.kicad_pcb'))
        results[arm] = {}
        for section, prior in original.items():
            after = candidate[section]
            results[arm][section] = dict(before=sum(prior.values()),after=sum(after.values()),
                added=sorted((after-prior).elements()),removed=sorted((prior-after).elements()))
    return results


root = Path(sys.argv[1])
measured = json.loads(Path(sys.argv[2]).read_text())
print(json.dumps({case:compare(root/case) for case,v in measured.items() if v['status']=='MEASURED'},
                 indent=2,sort_keys=True))
