"""Joint escape screening across connected via regions. No board changes."""
from itertools import product
from pathlib import Path
import json
import sys

from shapely import get_parts
from shapely.geometry import Point, box
from shapely.ops import unary_union

from open_layers import regions, rules
from open_local import screen
from open_shadow import core
from stitch_anchor import require
from ownership import digest


def component(free,point):
    return unary_union([p for p in get_parts(free) if p.covers(point)])


def pair(a,b,free,ends,track,spacing,q):
    # Both terminals must reach their respective via areas after subtracting
    # the unavoidable forbidden disk core belonging to the opposite barrel.
    for i,(own,other) in enumerate(((a,b),(b,a))):
        accessible = component(free[i].difference(core(other.bounds,track,q)),ends[i])
        dest = accessible.intersection(own)
        if dest.is_empty:
            return 'BLOCKED_'+str(i)
        if core(other.bounds,spacing,q).covers(dest):
            return 'SPACING'
    return 'UNRESOLVED'


def refine(a,b,free,ends,track,spacing,q,depth=10):
    counts = {}
    pending = [(b,0)]
    remaining = []
    while pending:
        g,level = pending.pop()
        status = pair(a,g,free,ends,track,spacing,q)
        if status=='UNRESOLVED' and level<depth:
            x,y,u,v = g.bounds
            cells = ([box(x,y,(x+u)/2,v),box((x+u)/2,y,u,v)] if u-x>v-y
                     else [box(x,y,u,(y+v)/2),box(x,(y+v)/2,u,v)])
            for cell in cells:
                piece = g.intersection(cell)
                if not piece.is_empty:
                    pending.append((piece,level+1))
            continue
        counts[status] = counts.get(status,0)+1
        if status=='UNRESOLVED':
            remaining.append(g)
    return dict(a=a.bounds,b=b.bounds,counts=counts,unknown=[p.bounds for p in get_parts(unary_union(remaining))])


def run(root,folder,q):
    paths = [folder/f'open_{s}{q}.json' for s in ('layers','packing','four','junction')]
    layers,packed,four,junction = [json.loads(p.read_text()) for p in paths]
    for path,report in zip(paths,[packed,four,junction]):
        require(digest(path)==report['source'],'broken source chain')
    cases = {(r['gap'],tuple(r['keys'])):r for r in junction['trials']
             if all(t['common'] for t in r['rails'].values()) and
             any(o.get('shadow',{}).get('unresolved') for o in r['options'])}
    results = []
    def factory(power,keys,objects,gap,route,source,start,alt,adjacent):
        case = cases[gap,keys]
        rail = rules((root/'board.dsn').read_text(),power)
        width = rail['width']
        ends = [Point(xy) for row in case['rails'].values() for xy in row['points']]
        avoid = unary_union([p.buffer((route['size']+width)/2+gap,quad_segs=q) for p in ends])
        fixed = unary_union([Point(xy).buffer((width+route["width"])/2+gap,quad_segs=q)
                             for xy in case["rails"][source[0]]["points"]])
        free = [regions(m[2][source[0]],{"branch",*keys}).difference(fixed) for m in (source,alt)]
        track = (route["size"]+route["width"])/2+gap
        opts = []
        results.append(dict(gap=gap,keys=keys,options=opts))
        def evaluate(areas,required,middle=None):
            a,c,b = [g.difference(avoid) for g in areas]
            require(all(abs(x-y)<1e-9 for x,y in zip((a.area,c.area,b.area),
                    case['options'][len(opts)]['areas'],strict=True)), 'region drift')
            opts.append([refine(x,y,free,[start,adjacent],track,required,q)
                         for x,y in product(get_parts(a),get_parts(b))])
            return None
        return evaluate
    replay = screen(root,paths[0],paths[1],factory,sizes=(4,),subset=set(cases))
    require(len(results)==len(cases)>0,'missing trials')
    return dict(source=digest(paths[-1]),results=results)


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3])),indent=2,allow_nan=False))
