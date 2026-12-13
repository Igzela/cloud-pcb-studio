"""Locate direct copper obstacles along a saved, rejected missing-net transfer."""
import json
from pathlib import Path
import sys

from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
from shapely.geometry import Point, LineString
from shapely.ops import unary_union

from ownership import digest, inventory
from stitch_anchor import require


def copper(obj, layer):
    if isinstance(obj, Segment):
        if obj.layer != layer:
            return None
        axis = LineString([(obj.start.X,obj.start.Y),(obj.end.X,obj.end.Y)])
        radius = obj.width/2
    elif isinstance(obj, Via):
        require(set(obj.layers)=={'F.Cu','B.Cu'}, 'unsupported span')
        axis = Point(obj.position.X,obj.position.Y)
        radius = obj.size/2
    else:
        raise ValueError('unsupported route')
    return axis.buffer(radius,quad_segs=16), dict(axis=list(axis.coords),radius=radius)


def measure(path, single, report, audit):
    data = json.loads(audit.read_text())['results']['stage0']
    record = json.loads(report.read_text())
    require(digest(path)==data['input'] and digest(single)==record['boards'][2], 'wrong stage')
    require(inventory(path)==inventory(single), 'different route inventory')
    board = Board.from_file(str(path))
    names = {n.number:n.name for n in board.nets}
    net = record['base']['lvs_opens'][0]['net']
    routes = [o for o in board.traceItems if names[o.net]==net]
    layer, = {o.layer for o in routes}
    route = unary_union([copper(o, layer)[0] for o in routes])
    hits = {}
    shapes = {}
    for obj in board.traceItems:
        name = names[obj.net]
        if name==net:
            continue
        result = copper(obj, layer)
        if result is None:
            continue
        shape, details = result
        area = shape.intersection(route).area
        if area > 0:
            hits.setdefault(name,[]).append(dict(**details, area=area))
            shapes.setdefault(name,[]).append(shape)
    expected = {}
    for row in data['audit']['lvs_shorts']:
        ends = {row['net1'], row['net2']}
        require(net in ends and layer==row['layer'], 'unrelated short')
        expected[(ends-{net}).pop()] = row['overlap_mm2']
    areas = {k:round(unary_union(v).intersection(route).area,5) for k,v in shapes.items()}
    require(areas==expected, 'unexplained overlap')
    return dict(board=digest(path), audit=digest(audit), report=digest(report),
                net=net, layer=layer, overlaps=areas, objects=hits)


if __name__=='__main__':
    print(json.dumps(measure(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
