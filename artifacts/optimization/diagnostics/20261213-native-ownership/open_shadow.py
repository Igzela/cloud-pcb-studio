"""Optimistic continuous bound for an adjacent barrel blocking a terminal escape."""
from pathlib import Path
import json
import sys

from shapely import get_parts
from shapely.geometry import Point, box
from shapely.ops import unary_union

from open_layers import regions
from open_local import screen
from ownership import digest


def core(bounds, radius, q):
    # Each disk is convex. If all four corners are within radius of x,
    # so is every possible barrel center inside this bounding box.
    x,y,u,v = bounds
    out = None
    for a,b in ((x,y),(x,v),(u,y),(u,v)):
        disk = Point(a,b).buffer(radius,quad_segs=q)
        out = disk if out is None else out.intersection(disk)
    return out


def bound(free, start, targets, barrels, track_gap, via_gap, q, depth=5):
    if targets.is_empty or barrels.is_empty:
        raise ValueError('expected nonempty regions')
    counts = {'severed':0,'too_close':0,'unresolved':0}
    pending = [(barrels,0)]
    while pending:
        region, level = pending.pop()
        reachable = unary_union([part for part in get_parts(
            free.difference(core(region.bounds,track_gap,q))) if part.covers(start)])
        destinations = reachable.intersection(targets)
        if destinations.is_empty:
            counts['severed'] += 1
        elif core(region.bounds,via_gap,q).covers(destinations):
            counts['too_close'] += 1
        elif level==depth:
            counts['unresolved'] += 1
        else:
            x,y,u,v = region.bounds
            children = ([box(x,y,(x+u)/2,v),box((x+u)/2,y,u,v)] if u-x>=v-y
                        else [box(x,y,u,(y+v)/2),box(x,(y+v)/2,u,v)])
            for child in children:
                piece = child.intersection(region)
                if not piece.is_empty:
                    pending.append((piece,level+1))
    return counts


def factory(power,keys,objects,gap,route,source,start,**kwargs):
    free = regions(source[2][source[0]],{'branch',*keys})
    rg = (route['size']+route['width'])/2+gap
    def evaluate(areas,required,middle=None):
        a,_,b = areas
        return dict(bounds=b.bounds,track_gap=rg,via_gap=required,
                    counts=bound(free,start,a,b,rg,required,64))
    return evaluate


def run(root,folder,q):
    layers,packing,local = [folder/f'open_{s}{q}.json' for s in ('layers','packing','local')]
    raw = screen(root,layers,packing,factory)
    old = json.loads(local.read_text())
    rows = []
    for gap,data in raw['results'].items():
        for size,test in data['tests'].items():
            before = old['results'][gap]['tests'][str(size)]
            for hit,prev in zip(test['hits'],before['hits'],strict=True):
                for layer,options in hit['return_check']['options'].items():
                    for opt in options:
                        rows.append(dict(gap=gap,keys=hit['omitted'],layer=layer,**opt['witness']))
                        del opt['witness']
                for options in prev['return_check']['options'].values():
                    for opt in options:
                        del opt['witness']
    if not rows or json.loads(json.dumps(raw))!=old:
        raise ValueError('screen drift')
    return dict(source=digest(local),trials=rows)


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3])),indent=2,allow_nan=False))
