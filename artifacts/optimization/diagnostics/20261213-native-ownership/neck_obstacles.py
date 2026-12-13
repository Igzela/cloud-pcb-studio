"""Rank nearby fixed copper at each inferred throat."""
from pathlib import Path
import json
import sys
from shapely.geometry import Point, box
from island import GerberFile, Region, digest
from loss_witness import margin, CircleAperture, Flash, Line


def closest(path, ground, point):
    rows = []
    for obj in GerberFile.open(path).objects:
        if isinstance(obj, Region):
            continue
        net, = obj.attrs['.N']
        if net == ground:
            continue
        if not obj.polarity_dark:
            raise ValueError('clear primitive')
        lo, hi = obj.bounding_box()
        row = dict(net=net, kind=type(obj).__name__, gap=box(*lo, *hi).distance(point), method="bbox lower bound")
        if type(obj.aperture) == CircleAperture and type(obj) in (Flash, Line):
            row.update(gap=margin(point, obj), method="circle sweep", diameter=obj.aperture.diameter)
            row['axis'] = ([[obj.x, -obj.y]] if type(obj) == Flash else
                           [[obj.x1, -obj.y1], [obj.x2, -obj.y2]])
        rows.append(row)
    return sorted(rows, key=lambda r:r['gap'])[:3]


if __name__ == '__main__':
    folder, proof, split, result = map(Path, sys.argv[1:])
    record = json.loads(proof.read_text())
    data = json.loads(result.read_text())
    assert data['source'] == digest(split) and json.loads(split.read_text())['source'] == digest(proof)
    cam, = (folder/'input').glob('*.g2')
    assert digest(cam) == record['files'][cam.name]
    rows = {}
    for key, sample in data['results'].items():
        x, y = sample['midpoint_mm']
        rows[key] = closest(cam, record['ground'], Point(x, -y))
    print(json.dumps(dict(source=digest(result), candidates=rows), indent=2))
