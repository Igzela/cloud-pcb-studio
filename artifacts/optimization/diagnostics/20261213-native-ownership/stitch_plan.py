"""Screen one through-via per board in anonymous In2 artwork overlapping a lost projection."""
import json
import sys
import uuid
from pathlib import Path
from math import ceil, floor

from shapely import get_parts
from shapely.geometry import Point, box, LineString
from shapely.ops import unary_union
from gerbonara.graphic_objects import Line, Flash
from gerbonara.apertures import CircleAperture
from kiutils.board import Board

from planes import plane, traces, read_fabrication_drill_file, digest
from isolation_cam import artwork, GerberFile, labels, Region, region_geometry


def obstacles(folder, ground):
    shapes = []
    for ext in ('gtl', 'g1', 'g2', 'gbl'):
        cam, = folder.glob('*.'+ext)
        names = iter(labels(cam.read_text().splitlines()))
        for obj in GerberFile.open(cam).objects:
            if not obj.polarity_dark or str(obj.unit) != 'mm':
                raise ValueError('expected additive metric copper')
            if isinstance(obj, Region):
                if next(names) != ground:
                    shapes.append(region_geometry(obj))
            elif type(obj) == Line and type(obj.aperture) == CircleAperture:
                axis = LineString([(obj.x1, obj.y1), (obj.x2, obj.y2)])
                shapes.append(axis.buffer(obj.aperture.diameter/2 + .001, quad_segs=32))
            elif type(obj) == Flash:
                a, b = obj.bounding_box()
                shapes.append(box(*a, *b))
            else:
                raise ValueError('unsupported primitive')
        assert not list(names)
    for path in folder.glob('*.drl'):
        for o in read_fabrication_drill_file(path).objects:
            if type(o) not in (Flash, Line) or str(o.unit) != "mm":
                raise ValueError("unsupported drill")
            axis = Point(o.x,o.y) if type(o) == Flash else LineString([(o.x1,o.y1),(o.x2,o.y2)])
            x,y,u,v = axis.bounds
            r = o.aperture.diameter/2
            shapes.append(box(x-r,y-r,u+r,v+r))
    return unary_union(shapes)


def choose(region, anchor, blocked, radius, clearance):
    # Uniform 0.05 mm grid. Prefer maximum worst margin, then lexicographic board coordinates.
    from shapely import prepare
    prepare(region)
    prepare(anchor)
    border, other = region.boundary, anchor.boundary
    bounds = region.bounds
    a, b, c, d = bounds
    best = None
    count = 0
    for i in range(ceil(a*20), floor(c*20)+1):
        for j in range(ceil(-d*20), floor(-b*20)+1):
            p = Point(i/20, -j/20)
            if not region.contains(p) or not anchor.contains(p):
                continue
            slack = min(p.distance(border)-radius, p.distance(other)-radius,
                        p.distance(blocked)-radius-clearance)
            if slack > .005:
                count += 1
                if best is None or slack > best['margin']:
                    best = dict(x=p.x, y=-p.y, margin=slack)
    return count, best


def drills(folder, stem):
    return [(k == 'PTH', folder/f'{stem}-{k}.drl') for k in ('PTH','NPTH')]


def plan(src, control, kept, spec, evidence, out):
    prior = json.loads(evidence.read_text())
    ground = prior['ground']
    pcb = src/'loaded.kicad_pcb'
    assert digest(spec) == prior['files'][spec.name]
    board = Board.from_file(str(pcb))
    net, = [n.number for n in board.nets if n.name == ground]
    profile, = json.loads((control/'filled.kicad_pro').read_text())['net_settings']['classes']
    size, drill = profile['via_diameter'], profile['via_drill']
    gap = max(profile['clearance'], prior['gap'])
    masks = traces(pcb, json.loads(spec.read_text()))
    mask = unary_union([s['B.Cu'] for s in masks.values() if 'B.Cu' in s])
    folder = control/'cam'
    g2, = folder.glob('*.g2')
    old, = (src/'input').glob('*.g2')
    keep, = kept.glob('*.g2')
    g1, = folder.glob('*.g1')
    previous = plane(old, drills(src/'input','input'), ground)[1]
    current = plane(g2, drills(folder,'filled'), ground)[1]
    lost = previous.difference(current).intersection(mask)
    anonymous = artwork(keep, drills(kept,'filled'), ground)[3]
    parts = sorted(((p.intersection(lost).area,p) for p in get_parts(anonymous)),
                   key=lambda pair:-pair[0])
    result = dict(ground=ground, input=digest(pcb), size=size, drill=drill, clearance=gap,
                  source=digest(evidence), retained=digest(keep), lost=lost.area,
                  candidate_count=0, status='NO_OVERLAP')
    if not parts or parts[0][0] <= 1e-9:
        return result
    overlap, target = parts[0]
    anchor = plane(g1, drills(folder,'filled'), ground)[1]
    blocked = obstacles(folder, ground)
    count, best = choose(target, anchor, blocked, size/2, gap)
    result.update(candidate_count=count, overlap=overlap, target=target.area, status='NO_SITE')
    if not best:
        return result
    x,y = best['x'], best['y']
    uid = uuid.uuid5(uuid.NAMESPACE_URL, f'{digest(pcb)}:{net}:{x}:{y}')
    via = f'(via (at {x} {y}) (size {size}) (drill {drill}) (layers "F.Cu" "B.Cu") (net {net}) (uuid "{uid}"))'
    text = pcb.read_text().rstrip()
    assert text.endswith(')')
    with out.open('x') as f:
        f.write(text[:-1]+via+'\n)\n')
    return dict(result, status='TRIAL', site=best, output=digest(out))


if __name__ == '__main__':
    print(json.dumps(plan(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
