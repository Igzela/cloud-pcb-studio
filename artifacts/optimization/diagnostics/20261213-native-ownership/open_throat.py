"""Necessary crossing of a signal centerline and obstruction of an adjacent rail."""
from shapely.geometry import Point, LineString, box
from shapely.ops import unary_union
from open_shadow import core
from open_pair import component
from stitch_anchor import require


def throat(signal, rail, start, target, ends, separation, q, count=100):
    reachable = component(signal,start)
    if not reachable.intersects(target):
        return dict(status='NO_ESCAPE')
    if not component(rail,ends[0]).covers(ends[1]):
        return dict(status='NO_RAIL')
    # Every centerline from start to the target box must cross each slice.
    stop = min(max(start.x,target.bounds[0]),target.bounds[2])
    if stop==start.x:
        return dict(status='UNKNOWN')
    cuts = []
    for i in range(1,count):
        x = start.x+(stop-start.x)*i/count
        y0,y1 = reachable.bounds[1::2]
        section = reachable.intersection(LineString([(x,y0-1),(x,y1+1)]))
        require(not section.is_empty,'missing mandatory section')
        lo,hi = section.bounds[1::2]
        if hi-lo>=2*separation:
            continue
        # The intersection of end disks is forbidden for every possible
        # crossing, including disjoint intervals inside the extreme span.
        disk = Point(x,lo).buffer(separation,quad_segs=q).intersection(
               Point(x,hi).buffer(separation,quad_segs=q))
        cuts.append((hi-lo,x,lo,hi,disk))
    cuts.sort(key=lambda c:c[:2])
    for _,x,lo,hi,disk in cuts:
        if not component(rail.difference(disk),ends[0]).covers(ends[1]):
            return dict(status='CUT',x=x,y=[lo,hi],required=separation)
    remainder = rail.difference(unary_union([c[-1] for c in cuts]))
    ok = component(remainder,ends[0]).covers(ends[1])
    return dict(status='UNKNOWN' if ok else 'MULTIPLE_CUTS',count=len(cuts))


def envelope(jobs,blocked,via_radius,gap,boxes,q):
    net,front,w,start,_ = jobs['near']
    rail, = [name for name,row in jobs.items() if row[1]==front and
             row[0] not in {net,jobs['adjacent'][0]}]
    areas = []
    for key in ('near',rail):
        n,l,width,a,b = jobs[key]
        avoid = [core(bounds,via_radius+width/2+gap,q) for owner,bounds in boxes if owner!=n]
        for name in ('near','adjacent',rail):
            owner,_,t,p,r = jobs[name]
            if owner!=n:
                for point in ([p,r] if name==rail else [p]):
                    avoid.append(point.buffer((width+t)/2+gap,quad_segs=q))
        areas.append(blocked[n,l,width,0].difference(unary_union(avoid)))
    return throat(*areas,start,box(*boxes[0][1]),jobs[rail][3:],(w+jobs[rail][2])/2+gap,q)
