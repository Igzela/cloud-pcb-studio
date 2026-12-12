"""Deterministic 0.1 mm octile A* probe, followed by exact clearance screening."""
import heapq
import math
import numpy as np
import shapely
from shapely.geometry import LineString, box
from shapely.ops import unary_union
from cloud_pcb.general_solver.direct_repair import BOARD_EDGE_CLEARANCE_MM
from local_screen import paths


def grid_path(points, outline, obs, ids, net, limits, width, clear, ground=()):
    a,b = [tuple(round(x,6) for x in point) for point in points]
    step = .1
    x0,y0 = [int(min(0,round((q-p)/step)))-50 for p,q in zip(a,b)]
    x1,y1 = [int(max(0,round((q-p)/step)))+50 for p,q in zip(a,b)]
    xs = np.round(a[0]+np.arange(x0,x1+1)*step,6)
    ys = np.round(a[1]+np.arange(y0,y1+1)*step,6)
    clip = box(xs[0],ys[0],xs[-1],ys[-1])
    radius = width/2+.012
    shapes = []
    for o in obs:
        if o.net == net or o.drill_owner in ids:
            continue
        margin = radius + max(limits[net],limits[o.net],o.zone_clearance_mm) + o.extra_radius_mm
        if clip.distance(o.geometry)<=margin:
            shapes.append(o.geometry.buffer(margin,quad_segs=24))
    free = outline.buffer(-BOARD_EDGE_CLEARANCE_MM-radius).intersection(clip.buffer(.01)).difference(unary_union(shapes))
    shapely.prepare(free)
    valid = shapely.contains_xy(free,xs[None,:],ys[:,None])
    penalty = np.zeros_like(valid, dtype=float)
    if ground:
        fills = unary_union(ground).intersection(clip.buffer(1.))
        for offset in (0.,.15,.30):
            shape = fills.buffer(width/2+offset)
            shapely.prepare(shape)
            penalty += shapely.contains_xy(shape,xs[None,:],ys[:,None])
    start = (-x0,-y0)
    if not valid[start[1],start[0]]:
        return
    def xy(node):
        return (float(xs[node[0]]),float(ys[node[1]]))
    def h(node):
        x,y = xy(node)
        u,v = sorted((abs(x-b[0]),abs(y-b[1])))
        return v + (math.sqrt(2)-1)*u
    dist = {start:0.}
    prev = {}
    queue = [(h(start),0.,start)]
    while queue:
        _,cost,node = heapq.heappop(queue)
        if cost!=dist[node]:
            continue
        if h(node)<=.3:
            p = xy(node)
            tail = [p] if p==b else next((list(line.coords) for line in paths(p,b) if clear(line)),None)
            if tail:
                chain = [node]
                while chain[-1]!=start:
                    chain.append(prev[chain[-1]])
                chain.reverse()
                route = [a]
                for left,mid,right in zip(chain,chain[1:],chain[2:]):
                    if any(l+r!=2*m for l,m,r in zip(left,mid,right)):
                        route.append(xy(mid))
                line = LineString(route+tail)
                if line.is_simple and clear(line):
                    return line
        for dx,dy in ((1,0),(0,1),(-1,0),(0,-1),(1,1),(-1,1),(1,-1),(-1,-1)):
            i,j = nxt = (node[0]+dx,node[1]+dy)
            if not (0<=i<len(xs) and 0<=j<len(ys) and valid[j,i]):
                continue
            value = cost+step*math.hypot(dx,dy)*(1+penalty[j,i])
            if value+1e-9>=dist.get(nxt,math.inf):
                continue
            if not free.contains(LineString([xy(node),xy(nxt)])):
                continue
            prev[nxt] = node
            dist[nxt] = value
            heapq.heappush(queue,(value+h(nxt),value,nxt))
