"""Blind screening of monotone two-bend routes. No routed board is read."""
from collections import defaultdict
from hashlib import sha256
import json
from math import copysign
from pathlib import Path
import sys

from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
from shapely import STRtree
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union, polygonize

from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad


def paths(a,b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    limit = min(abs(dx), abs(dy))
    seen = set()
    for length in [limit] + [i*.025 for i in range(1, int(limit/.025)+1) if i*.025 < limit]:
        x, y = copysign(length, dx), copysign(length, dy)
        for c,d in [((b[0]-x,a[1]), (b[0],a[1]+y)), ((a[0],b[1]-y), (a[0]+x,b[1]))]:
            pts = []
            for p in (a,c,d,b):
                p = tuple(round(v,6) for v in p)
                if not pts or p != pts[-1]:
                    pts.append(p)
            if len(pts) >= 2 and tuple(pts) not in seen:
                seen.add(tuple(pts))
                yield LineString(pts)


def screen(folder):
    source = folder/'board_unrouted.kicad_pcb'
    spec = folder/'effective_spec.json'
    board = Board.from_file(str(source))
    data = json.loads(spec.read_text())
    requirements = data['design_requirements']
    excluded = {p[k] for p in requirements['differential_pairs'] for k in ('pos_net','neg_net')}
    names = {n.number:n.name for n in board.nets}
    excluded.update(names[t.net] for t in board.traceItems)
    edges = [item for item in board.graphicItems if item.layer == 'Edge.Cuts']
    boundary = unary_union([LineString([(e.start.X,e.start.Y),(e.end.X,e.end.Y)]) for e in edges])
    outline, = polygonize(boundary)
    if not outline.is_valid or not outline.boundary.equals(boundary):
        raise ValueError('Invalid outline')
    results = []
    for layer in ('F.Cu', 'B.Cu'):
        copper, labels = [], []
        ends = defaultdict(list)
        def add(net, shape):
            if not shape.is_valid or shape.is_empty:
                raise ValueError('Invalid saved copper')
            labels.append(net)
            copper.append(shape)
        for fp in board.footprints:
            for pad in fp.pads:
                name = pad.net.name if pad.net else ''
                if layer in pad.layers or '*.Cu' in pad.layers:
                    shape = _pad_world_polygon_kicad(fp,pad)
                    add(name,shape)
                    if name:
                        ends[name].append(shape)
        for t in board.traceItems:
            if isinstance(t,Via):
                if layer in t.layers:
                    add(names[t.net], Point(t.position.X,t.position.Y).buffer(t.size/2))
            elif isinstance(t,Segment):
                if t.layer == layer:
                    add(names[t.net], LineString([(t.start.X,t.start.Y),(t.end.X,t.end.Y)]).buffer(t.width/2))
            else:
                raise ValueError('Unsupported track')
        for z in board.zones:
            for fill in z.filledPolygons:
                if fill.layer == layer:
                    add(z.netName, Polygon([(p.X,p.Y) for p in fill.coordinates]))
        tree = STRtree(copper)
        for net, pads in sorted(ends.items()):
            if net in excluded or len(pads) != 2 or len(data['nets'].get(net, [])) != 2:
                continue
            a,b = [p.centroid.coords[0] for p in pads]
            if Point(a).distance(Point(b)) > 6:
                continue
            options = []
            for line in paths(a,b):
                if line.distance(boundary) < .58 or not outline.contains(line):
                    continue
                neighbors = tree.query(line, predicate='dwithin', distance=1)
                clearance = min([line.distance(copper[i]) for i in neighbors if labels[i]!=net]+[1])
                if clearance >= .25:
                    options.append((line,clearance))
            row = dict(net=net,layer=layer)
            for width in (.16,.10):
                valid = [(line, gap) for line,gap in options if gap >= .20+width/2]
                record = dict(count=len(valid), one_bend=sum(len(line.coords)<=3 for line,_ in valid))
                if valid:
                    line,gap = min(valid,key=lambda p:(p[0].length, -p[1], list(p[0].coords)))
                    record.update(points=list(line.coords), clearance_lower_bound=gap-width/2)
                row[str(width)] = record
            results.append(row)
    return dict(source=sha256(source.read_bytes()).hexdigest(), spec=sha256(spec.read_bytes()).hexdigest(),
                candidates=results)


if __name__ == '__main__':
    print(json.dumps({p.name:screen(p) for p in map(Path,sys.argv[1:])},indent=2,sort_keys=True))
