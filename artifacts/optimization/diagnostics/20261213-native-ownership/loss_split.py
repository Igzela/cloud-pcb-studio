"""Partition lost projected contact by the stage where it disappears."""
import json
import sys
from pathlib import Path
from shapely.ops import unary_union
from shapely import get_parts
from planes import plane, traces, digest
from island import read

root, spec, evidence = map(Path, sys.argv[1:])
record = json.loads(evidence.read_text())
board = root / 'input.kicad_pcb'
mask = unary_union([layers['B.Cu'] for layers in traces(board, json.loads(spec.read_text())).values()
                    if 'B.Cu' in layers])
files = [spec, board]
ground = record['ground']


def stage(name):
    cam, = (root / name).glob('*.g2')
    holes = [(k == 'PTH', root / name / f'{name}-{k}.drl') for k in ('PTH', 'NPTH')]
    files.extend([cam] + [path for _, path in holes])
    return read(cam)[1][ground], *plane(cam, holes, ground)[:2]


_, _, old = stage('input')
full, drilled, anchored = stage('refilled')
assert record['files'] == {p.name:digest(p) for p in files}
lost = old.difference(anchored).intersection(mask)
assert abs(lost.area - record['measured']) < 1e-9
parts = dict(absent=lost.difference(full), drilled=lost.intersection(full).difference(drilled),
             unanchored=lost.intersection(drilled))
assert abs(sum(g.area for g in parts.values()) - lost.area) < 1e-9
rows = {}
for key, geom in parts.items():
    pieces = sorted((p for p in get_parts(geom) if p.area > 0), key=lambda g: -g.area)
    rows[key] = dict(area=geom.area, count=len(pieces))
    if pieces:
        p = pieces[0].representative_point()
        rows[key].update(largest=pieces[0].area, point_mm=[p.x, -p.y])
print(json.dumps(dict(source=digest(evidence), stages=rows), indent=2))
