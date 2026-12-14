"""Necessary surface access for sampled moves. No simultaneous path claim."""
from pathlib import Path
import json
import sys
from shapely.geometry import Point, box
from shapely.ops import unary_union
from open_feed import component, evaluate, mask
from open_via_extension import extend
from stitch_anchor import require


def study(board,rows,jobs,work,before,rail,rule,origin,front,gap,q,middle,**kwargs):
    result = extend(board,rows,jobs,work,before,rail,rule,origin,front,gap,q,middle)
    state = dict(rows)
    state[rail] = list(rows[rail])
    for m in result['moves']:
        row, = [item for item in state[rail] if item[2]==front and
                set(item[0].coords)=={tuple(m['start']),tuple(m['end'])}]
        state[rail].remove(row)
    radius = rule['size']/2
    zone = box(-100,-100,100,100)
    def free(key):
        n,_,w,start,end = jobs[key]
        blocked,_ = mask(board,state,n,front,w,gap,q)
        limit = gap+(w+rule['width'])/2
        anchors = [p.buffer(limit,quad_segs=q) for p in (origin,Point(result['target']))]
        return zone.difference(unary_union([blocked,*anchors])),start,end,gap+w/2+radius
    area,a,target,r = free('near')
    other,b,center,s = free('adjacent')
    base = component(other.difference(target.buffer(s,quad_segs=q)),b)
    trials = []
    from shapely import get_parts
    from open_feed import unavoidable
    from open_layers import _pad_world_polygon_kicad
    half = rule['width']/2
    fixed,copper = mask(board,state,rail,front,2*half,gap,q)
    own = component(copper,origin)
    require(not own.is_empty,'missing rail origin')
    others = copper.difference(own)
    holes = [_pad_world_polygon_kicad(fp,pad).buffer(radius,quad_segs=q)
             for fp in board.footprints for pad in fp.pads]
    holes.extend(g.buffer(rad+radius+gap,quad_segs=q) for n,group in state.items()
                 for g,rad,layer in group if n!=rail or layer=='*.Cu')
    sites = zone.difference(unary_union(holes))
    def rail_access(near,p):
        def mandatory(rad):
            return unary_union([unavoidable(near,a,target,rad+r-radius,q),
                                target.buffer(rad+radius+gap,quad_segs=q),
                                p.buffer(rad+radius+gap,quad_segs=q)])
        region = zone.difference(fixed).difference(mandatory(half))
        access = unary_union([g for g in get_parts(region) if g.distance(own)<=half])
        require(not access.is_empty and not access.intersects(zone.boundary),'invalid rail window')
        available = sites.difference(mandatory(radius))
        return dict(other_mm=access.distance(others),via_mm=access.distance(available),
                    target=access.contains(Point(result['target'])))
    for ray in result['moves'][-1]['adjacent']['rays']:
        x,y = ray['direction']
        maximum = ray.get('distance_mm',ray.get('clear_to_mm'))
        for i in range(1,int(maximum/.01)+1):
            scale = i*.01/(x*x+y*y)**.5
            p = Point(center.x+x*scale,center.y+y*scale)
            if p.distance(target)<=2*radius+gap:
                continue
            near = component(area.difference(p.buffer(r,quad_segs=q)),a)
            require(not near.intersects(zone.boundary) and not base.intersects(zone.boundary),
                    'unbounded surface component')
            trials.append(dict(direction=[x,y],mm=i*.01,signal=near.contains(target),
                               adjacent=base.contains(p),rail=rail_access(near,p)
                               if near.contains(target) and base.contains(p) else None))
    return dict(middle=middle,target=result['target'],trials=trials)


if __name__=='__main__':
    root,folder,q = sys.argv[1:]
    print(json.dumps(evaluate(Path(root),Path(folder),int(q),study),indent=2,allow_nan=False))
