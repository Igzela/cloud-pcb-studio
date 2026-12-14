"""Bracket loss of a path to plated centers under uniform erosion of the input pour."""
import json
from pathlib import Path
import sys

from gerbonara.graphic_objects import Flash, Line
from shapely import get_parts
from shapely.geometry import Point
from shapely.ops import nearest_points
from island import read, digest
from planes import read_fabrication_drill_file


def bracket(region, centers, probe, width, q):
    from shapely.geometry import MultiPoint
    points = MultiPoint(centers)
    def components(r):
        core = region.buffer(-r, quad_segs=q) if r else region
        parts = list(get_parts(core))
        target = next((g for g in parts if g.contains(probe)), None)
        attached = [g for g in parts if g.intersects(points)]
        return target, attached

    lo, hi = 0., width/2
    initial, attached = components(lo)
    if initial is None or initial not in attached:
        return dict(status='NO_INITIAL_PATH')
    target, attached = components(hi)
    if target is None:
        return dict(status='PROBE_ERODED')
    if target in attached:
        return dict(status='PATH_REMAINS')
    while hi - lo > .00001:
        mid = (lo + hi)/2
        target, attached = components(mid)
        if target is None:
            raise ValueError('nonmonotone probe')
        if target in attached:
            lo = mid
        else:
            hi = mid
    target, attached = components(hi)
    result = dict(status='DISCONNECTED', width_mm=[2*lo, 2*hi], isolated_mm2=target.area)
    if attached:
        other = min(attached, key=target.distance)
        a, b = nearest_points(target, other)
        result.update(nearest_gap_mm=a.distance(b), midpoint_mm=[(a.x+b.x)/2, -(a.y+b.y)/2])
    return result


def run(folder, record, split):
    proof = json.loads(record.read_text())
    prior = json.loads(split.read_text())
    assert prior['source'] == digest(record)
    cam, = (folder / 'input').glob('*.g2')
    pth = folder / 'input/input-PTH.drl'
    for path in (cam, pth):
        assert digest(path) == proof['files'][path.name]
    x, y = prior['stages']['absent']['point_mm']
    region = read(cam)[0][proof['ground']]
    holes = read_fabrication_drill_file(pth).objects
    centers = [Point(o.x, o.y) for o in holes if type(o) == Flash and str(o.unit) == 'mm']
    centers.extend(Point((o.x1+o.x2)/2, (o.y1+o.y2)/2) for o in holes if type(o) == Line and str(o.unit) == "mm")
    if len(centers) != len(holes):
        raise ValueError('only metric hits and straight slots supported')
    return dict(source=digest(split), probe=[x, y], width_mm=proof['width'],
                results={q:bracket(region, centers, Point(x, -y), proof['width'], q) for q in (16, 64)})


if __name__ == '__main__':
    print(json.dumps(run(*map(Path, sys.argv[1:])), indent=2))
