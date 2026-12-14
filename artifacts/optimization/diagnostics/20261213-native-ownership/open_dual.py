"""Bound joint displacement of both signal vias after extending the loose rail."""
import json
from pathlib import Path
import sys
from itertools import product

from shapely import get_parts
from shapely.geometry import Point, box
from shapely.ops import unary_union

from open_feed import component, evaluate, mask, unavoidable
from open_feed_boxes import crossing
from open_layers import _pad_world_polygon_kicad
from open_shadow import core
from open_via_extension import extend
from stitch_anchor import require


def surface(parts, paths, via, gap, q):
    result = []
    for i,(region,start,w,_) in enumerate(paths):
        peers = [p for j,p in enumerate(parts) if j!=i]
        blocked = unary_union([core(p.bounds,via+w/2+gap,q) for p in peers])
        free = component(region.difference(blocked),start)
        reach = parts[i].intersection(free).difference(
            unary_union([core(p.bounds,2*via+gap,q) for p in peers]))
        if reach.is_empty:
            return None
        result.append((free,reach))
    return result


def study(board,rows,jobs,work,before,rail,rule,origin,front,gap,q,middle,**kwargs):
    extension = extend(board,rows,jobs,work,before,rail,rule,origin,front,gap,q,middle)
    state = dict(rows)
    state[rail] = list(rows[rail])
    for m in extension['moves']:
        row, = [item for item in state[rail] if item[2]==front and
                set(item[0].coords)=={tuple(m['start']),tuple(m['end'])}]
        state[rail].remove(row)
    return screen(board,state,jobs,rail,rule,origin,front,gap,q,middle,extension)


def screen(board,state,jobs,rail,rule,origin,front,gap,q,middle,extension,depth=0,extra=None):
    via = rule['size']/2
    half = rule['width']/2
    zone = box(-100,-100,100,100)
    anchors = [origin,Point(extension['target'])]
    pads = [_pad_world_polygon_kicad(fp,pad) for fp in board.footprints for pad in fp.pads]
    objects = [(g,r,n,l) for n,group in state.items() for g,r,l in group]
    forbidden = [g.buffer(via+gap,quad_segs=q) for g in pads]
    forbidden.extend(g.buffer(via+r+gap,quad_segs=q) for g,r,n,l in objects)
    forbidden.extend(g.buffer(via+half+gap,quad_segs=q) for g in anchors)
    sites = zone.difference(unary_union(forbidden))
    paths,groups = [],[]
    signals = [jobs[key] for key in ('near','adjacent')]
    if extra:
        signals.append(extra['front'])
    for i,(n,_,w,start,end) in enumerate(signals):
        fixed,_ = mask(board,state,n,front,w,gap,q)
        area = zone.difference(fixed).difference(unary_union([
            g.buffer(half+gap+w/2,quad_segs=q) for g in anchors]))
        region = component(area,start)
        require(not region.intersects(zone.boundary),'unbounded terminal region')
        paths.append((region,start,w,end))
        window = end.buffer(2*via*(extra['span'] if i==2 else 1),quad_segs=q)
        allowed = region.intersection(sites).intersection(window)
        if extra and i<2:
            allowed = allowed.intersection(box(*extra['boxes'][i]))
        if extra and i==2:
            rear,anchor = extra['rear']
            walls,_ = mask(board,state,n,rear,w,gap,q)
            back = component(extra['outline'].buffer(-w/2).difference(walls),anchor)
            require(not back.intersects(zone.boundary),'unbounded return region')
            allowed = allowed.intersection(back)
        groups.append([g for g in get_parts(allowed) if g.area>0])
    fixed,copper = mask(board,state,rail,front,2*half,gap,q)
    own = component(copper,origin)
    others = copper.difference(own)
    require(not own.is_empty and not others.is_empty,'missing rail contacts')
    rail_free = zone.difference(fixed)
    # Optimistic for the rail: no pad halo, omit its own tracks.
    holes = [g.buffer(via,quad_segs=q) for g in pads]
    holes.extend(g.buffer(via+r+gap,quad_segs=q) for g,r,n,l in objects if n!=rail or l=='*.Cu')
    choices = zone.difference(unary_union(holes))
    def test(parts):
        pair = surface(parts,paths,via,gap,q)
        if pair is None:
            return dict(reason='surface')
        def excluded(rad):
            cuts = []
            for (free,reach),(_,start,w,_) in zip(pair,paths,strict=True):
                cuts.append(core(reach.bounds,via+gap+rad,q))
                cuts.append(unavoidable(free,start,crossing(start,reach.bounds),w/2+gap+rad,q))
            return unary_union(cuts)
        space = rail_free.difference(excluded(half))
        access = unary_union([g for g in get_parts(space) if g.distance(own)<=half])
        if access.is_empty:
            return dict(reason='rail_start')
        require(not access.intersects(zone.boundary),'unbounded rail')
        old = access.distance(others)
        new = access.distance(choices.difference(excluded(via)))
        return dict(reason='rail' if old>half and new>half+via else 'UNKNOWN',
                    old_mm=old,via_mm=new)
    records = []
    def visit(parts,level):
        result = test(parts)
        if result['reason']=='UNKNOWN' and level<depth:
            _,i,axis = max((p.bounds[k+2]-p.bounds[k],i,k)
                           for i,p in enumerate(parts) for k in (0,1))
            bounds = list(parts[i].bounds)
            mid = (bounds[axis]+bounds[axis+2])/2
            for edge in (axis,axis+2):
                side = bounds.copy()
                side[edge] = mid
                split = list(parts)
                split[i] = parts[i].intersection(box(*side))
                if not split[i].is_empty:
                    visit(split,level+1)
            return
        records.append(dict(bounds=[p.bounds for p in parts],**result))
    for parts in product(*groups):
        visit(parts,0)
    return dict(middle=middle,sites=[[g.area for g in group] for group in groups],records=records)


if __name__=='__main__':
    root,folder,q = sys.argv[1:]
    print(json.dumps(evaluate(Path(root),Path(folder),int(q),study),indent=2,allow_nan=False))
