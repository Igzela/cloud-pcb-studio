"""Check local copper loss without using polygonal approximations of circles for the witness."""
from pathlib import Path
import json
import sys

from gerbonara.apertures import CircleAperture, RectangleAperture, ObroundAperture
from gerbonara.graphic_objects import Flash, Line, Region
from kiutils.board import Board
from kiutils.items.brditems import Segment
from shapely import get_parts
from shapely.geometry import Point, LineString, box
from shapely.ops import unary_union

from island import GerberFile, read, digest
from planes import plane, traces, read_fabrication_drill_file


def margin(point, obj, drill=False):
    if str(obj.unit) != 'mm':
        raise ValueError('metric primitives required')
    ap = obj.aperture
    if not drill and type(obj) == Flash and type(ap) in (RectangleAperture, ObroundAperture):
        # Conservative enclosure, including any aperture hole.
        lo, hi = obj.bounding_box()
        return point.distance(box(*lo, *hi))
    if not drill and type(ap) != CircleAperture:
        raise ValueError('unsupported stroke aperture')
    if type(obj) == Flash:
        axis = Point(obj.x, obj.y)
    elif type(obj) == Line:
        axis = LineString([(obj.x1, obj.y1), (obj.x2, obj.y2)])
    else:
        raise ValueError('unsupported axis')
    return point.distance(axis) - ap.diameter / 2


def witness(part, axes, original, updated, fixed, holes):
    p = part.representative_point()
    limits = dict(trace=max(r - p.distance(axis) for axis, r in axes),
                  input_region=p.distance(original.boundary) if original.contains(p) else 0,
                  refill_regions=p.distance(updated),
                  refill_fixed=min(margin(p, obj) for obj in fixed),
                  drill=min(margin(p, obj, True) for obj in holes))
    radius = min(limits.values())
    return dict(point_mm=[p.x, -p.y], margins_mm=limits, area_mm2=part.area,
                status='WITNESS' if radius > 1e-9 else 'UNKNOWN')


def run(root, spec, cam, proof, variant):
    before, = (root / 'input').glob('*.g2')
    board = root / 'input.kicad_pcb'
    drills = [(k == 'PTH', root / 'input' / f'input-{k}.drl') for k in ('PTH', 'NPTH')]
    prior = json.loads(proof.read_text())
    assert prior['board'] == digest(board) and prior['spec'] == digest(spec)
    assert prior['cam'] == digest(before) and prior['proof'] == digest(variant)
    assert prior['drills'] == {p.name: digest(p) for _, p in drills}
    assert json.loads(variant.read_text())['results'][cam.parent.name]['cam'] == digest(cam)
    holes = [o for _, path in drills for o in read_fabrication_drill_file(path).objects]
    fixed = [o for o in GerberFile.open(cam).objects if not isinstance(o, Region)]
    original = read(before)[0]['GND']
    updated = unary_union(list(read(cam)[0].values()))
    old, new = [plane(path, drills)[1] for path in (before, cam)]
    pcb = Board.from_file(str(board))
    nets = {n.number: n.name for n in pcb.nets}
    result = {}
    crosscheck = {}
    for name, layers in traces(board, json.loads(spec.read_text())).items():
        if 'B.Cu' not in layers:
            continue
        axes = [(LineString([(t.start.X, -t.start.Y), (t.end.X, -t.end.Y)]), t.width/2)
                for t in pcb.traceItems if isinstance(t, Segment) and t.layer == 'B.Cu' and nets[t.net] == name]
        mask = layers['B.Cu']
        lost = old.intersection(mask).difference(new.intersection(mask))
        assert abs(lost.area - prior['results'][cam.parent.name]['tracks'][name]['lost']) < 1e-10
        alternate = old.difference(new).intersection(mask)
        fine = unary_union([axis.buffer(r, quad_segs=128) for axis, r in axes])
        refined = old.difference(new).intersection(fine)
        crosscheck[name] = dict(reordered=[g.area for g in get_parts(alternate) if g.area > 0],
                                refined=[g.area for g in get_parts(refined) if g.area > 0])
        result[name] = [witness(g, axes, original, updated, fixed, holes)
                        for g in get_parts(lost) if g.area > 0]
    return dict(cam=digest(cam), proof=digest(proof), losses=result, crosscheck=crosscheck)


if __name__ == '__main__':
    print(json.dumps(run(*map(Path, sys.argv[1:])), indent=2, allow_nan=False))
