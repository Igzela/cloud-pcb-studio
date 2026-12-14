"""Measure both recovered and newly lost reference area, and compare DRC item multisets."""
from collections import Counter
import json
from pathlib import Path
import sys
from math import dist
from shapely.ops import unary_union
from planes import digest, plane, traces, delta
from ownership import inventory, compare

src, control, trial, spec, evidence = map(Path, sys.argv[1:])
record = json.loads(evidence.read_text())
change = json.loads(trial.with_suffix('.json').read_text())
assert record['files'][spec.name] == digest(spec)
assert change['input'] == digest(src/'loaded.kicad_pcb')
assert change['output'] == digest(trial/'base-remove/input.kicad_pcb')
assert inventory(control/'filled.kicad_pcb') == inventory(src/'loaded.kicad_pcb')
assert inventory(trial/'base-remove/filled.kicad_pcb') == inventory(trial/'base-remove/input.kicad_pcb')
diff = compare(inventory(control/'filled.kicad_pcb'), inventory(trial/'base-remove/filled.kicad_pcb'))
assert len(diff['lost']) == 1 and len(diff['added']) == 5
assert all(item['net'] == change['net'] and item['count'] == 1 for item in diff['lost'] + diff['added'])
masks = traces(src/'input.kicad_pcb', json.loads(spec.read_text()))
assert change['net'] not in masks
mask = unary_union([s['B.Cu'] for s in masks.values() if 'B.Cu' in s])
files = {}


def measure(folder, name):
    cam, = folder.glob('*.g2')
    drills = [(k == 'PTH', folder / f'{name}-{k}.drl') for k in ('PTH', 'NPTH')]
    files["control" if folder == control else name] = {p.name:digest(p) for p in [cam, *(p for _,p in drills)]}
    return plane(cam, drills, record['ground'])[1]


def drc(key):
    path = trial / (key+'.json')
    report = json.loads(path.read_text())
    items = report['violations'] + report['unconnected_items']
    entries = Counter(json.dumps(v, sort_keys=True) for v in items)
    return dict(sha256=digest(path), unconnected=len(report['unconnected_items']),
                counts=Counter(v['severity']+':'+v['type'] for v in report['violations'])), entries


original = measure(src/'input', 'input')
before = measure(control, 'filled')
after = measure(trial/'base-remove', 'filled')
a, checks = drc('control')
b, updated = drc('arm')
def descriptions(counts):
    return Counter((v["severity"], v["type"], v["description"]) for v in map(json.loads, counts.elements()))


pts = change['points']
extra = sum(dist(p,q) for p,q in zip(pts,pts[1:])) - dist(pts[0],pts[-1])
print(json.dumps(dict(edit=change, added_length_mm=extra, files=files, before=a, after=b,
                      new_entries=[json.loads(v) for v in (updated-checks).elements()],
                      removed_count=sum((checks-updated).values()),
                      added_descriptions=list((descriptions(updated)-descriptions(checks)).elements()),
                      removed_descriptions=list((descriptions(checks)-descriptions(updated)).elements()),
                      projection=delta(before,after,mask),
                      original_loss_recovered=original.difference(before).intersection(mask).intersection(after).area,
                      entire_plane_lost=before.difference(after).area, entire_plane_gained=after.difference(before).area,
                      per_net={net:delta(before,after,s['B.Cu']) for net,s in masks.items() if 'B.Cu' in s}), indent=2))
