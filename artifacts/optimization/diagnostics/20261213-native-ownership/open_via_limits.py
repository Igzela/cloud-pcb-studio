"""Measure single-object sensitivity of straight via moves, not routing feasibility."""
import json
from itertools import product
from pathlib import Path
import sys

from shapely.geometry import LineString, Point
from open_feed import evaluate
from open_layers import _pad_world_polygon_kicad
from stitch_anchor import require


def rays(center, reach, objects):
    trials = []
    for x,y in product((-1,0,1),repeat=2):
        if not x and not y:
            continue
        scale = reach/(x*x+y*y)**.5
        ray = LineString([center,(center.x+x*scale,center.y+y*scale)])
        hits = []
        for index,(geom,record) in enumerate(objects):
            if not geom.intersects(ray):
                continue
            hit = geom.intersection(ray)
            hits.append((center.distance(hit),index))
        hits.sort()
        if hits:
            first,index = hits[0]
            second = hits[1][0] if len(hits)>1 else reach
            trials.append(dict(direction=[x,y],distance_mm=first,obstacle=objects[index][1],
                               gain_if_omitted_mm=second-first))
        else:
            trials.append(dict(direction=[x,y],clear_to_mm=reach))
    return trials


def study(board,rows,jobs,work,before,rail,rule,origin,front,gap,q,middle,**kwargs):
    radius = rule['size']/2
    reach = 2*radius
    results = {}
    for key in ('near','adjacent'):
        name,_,_,_,center = jobs[key]
        require(any(l=='*.Cu' and r==radius and g.equals(center) for g,r,l in before[name]),
                'wrong via diameter')
        objects = []
        def add(g,r,**record):
            margin = g.distance(center)-radius-gap-r
            if margin<=reach:
                objects.append((g.buffer(radius+gap+r,quad_segs=q),dict(**record,margin_mm=margin)))
        for fp in board.footprints:
            for pad in fp.pads:
                add(_pad_world_polygon_kicad(fp,pad),0,kind='pad',
                    ref=fp.properties['Reference'],number=pad.number)
        for net,group in rows.items():
            for g,r,l in group:
                add(g,r,kind='fixed' if net is None else 'route',net=net,layer=l,
                    endpoints=list(g.coords),radius_mm=r)
        anchors = {p.coords[0] for n,_,_,a,b in jobs.values() if n==rail for p in (a,b)}
        for p in sorted(anchors):
            add(Point(p),rule['width']/2,kind='rail_anchor',xy=p)
        results[key] = dict(center=center.coords[0],rays=rays(center,reach,objects))
    return dict(middle=middle,results=results)


if __name__=='__main__':
    root,folder,q = sys.argv[1:]
    print(json.dumps(evaluate(Path(root),Path(folder),int(q),study),indent=2,allow_nan=False))
