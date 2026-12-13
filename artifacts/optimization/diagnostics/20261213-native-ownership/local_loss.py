"""Locate lost contact coverage in board coordinates, keeping every component."""
import json
import sys
from pathlib import Path

from shapely import get_parts
from planes import digest, plane, traces

source, spec, cam, proof, variant = sys.argv[1:]
root = Path(source)
expected = json.loads(Path(proof).read_text())
board = root / 'input.kicad_pcb'
before, = (root / 'input').glob('*.g2')
assert expected['board'] == digest(board) and expected['spec'] == digest(Path(spec))
assert expected['cam'] == digest(before)
drills = [(k == 'PTH', root / 'input' / f'input-{k}.drl') for k in ('PTH', 'NPTH')]
assert expected['drills'] == {p.name: digest(p) for _, p in drills}
assert expected['proof'] == digest(Path(variant))
manifest = json.loads(Path(variant).read_text())
assert manifest['results'][Path(cam).parent.name]['cam'] == digest(Path(cam))
old, new = [plane(path, drills)[1] for path in (before, Path(cam))]
rows = {}
for net, sides in traces(board, json.loads(Path(spec).read_text())).items():
    if 'B.Cu' not in sides:
        continue
    mask = sides['B.Cu']
    loss = old.intersection(mask).difference(new.intersection(mask))
    target = expected['results'][Path(cam).parent.name]['tracks'][net]['lost']
    assert abs(loss.area - target) < 1e-10
    rows[net] = []
    for part in get_parts(loss):
        if part.area > 0:
            x0, y0, x1, y1 = part.bounds
            rows[net].append(dict(area_mm2=part.area, bounds_mm=[x0, -y1, x1, -y0]))
print(json.dumps(dict(cam=digest(Path(cam)), losses=rows), indent=2))
