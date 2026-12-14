"""Octilinear visibility search on endpoint and bend offsets. Diagnostic only."""
from collections import defaultdict
from heapq import heappop, heappush
from itertools import combinations, pairwise
import json
from math import dist
from pathlib import Path
import sys

from kiutils.board import Board
from kiutils.items.brditems import Segment
from shapely import prepare
from shapely.geometry import LineString, Point, Polygon

from npth_contacts import axis
from npth_joint import replace
from npth_window import window
from cloud_pcb.verify_gate.npth_tracks import audit_npth_tracks
from ownership import digest, inventory, nm


def octilinear(a, b):
    dx,dy = abs(a[0]-b[0]),abs(a[1]-b[1])
    return dx == 0 or dy == 0 or dx == dy


def grid(free, old, width, offsets=(0,), divisions=1):
    # Lines ax + by = c evaluated in integer nm. Skip half-grid intersections.
    dirs = [(1,0),(0,1),(1,1),(1,-1)]
    coords = [(nm(x),nm(y)) for x,y in old.coords]
    seeds = coords + [tuple(round((x*(divisions-i)+y*i)/divisions) for x,y in zip(a,b))
                      for a,b in pairwise(coords) for i in range(1,divisions)]
    lines = {d:sorted({d[0]*x+d[1]*y+nm(k*width) for x,y in seeds for k in offsets}) for d in dirs}
    prepare(free)
    nodes = defaultdict(set)
    def mm(p):
        return p[0]/1e6,p[1]/1e6
    for (a,b),(c,d) in combinations(dirs,2):
        det = a*d-b*c
        for v in lines[a,b]:
            for w in lines[c,d]:
                x,y = v*d-b*w,a*w-v*c
                if x%det or y%det:
                    continue
                p = x//det,y//det
                if free.covers(Point(mm(p))):
                    nodes[a,b,v].add(p)
                    nodes[c,d,w].add(p)
    graph = defaultdict(list)
    for group in nodes.values():
        for a,b in pairwise(sorted(group)):
            if free.covers(LineString([mm(a),mm(b)])):
                graph[a].append(b)
                graph[b].append(a)
    start,end = coords[0],coords[-1]
    queue = [(0.,start,(0,0))]
    parents = {(start,(0,0)):None}
    costs = {(start,(0,0)):0.}
    while queue:
        cost,here,prev = heappop(queue)
        key = here,prev
        if costs[key] < cost:
            continue
        if here==end:
            route = []
            while key:
                p,direction = key
                parent = parents[key]
                if not route or not parent or direction != parents_dir:
                    route.append(mm(p))
                parents_dir = direction
                key = parent
            return LineString(route[::-1])
        for there in graph[here]:
            direction = tuple((x>y)-(x<y) for x,y in zip(there,here))
            turn = prev!=(0,0) and direction!=prev
            if turn and sum(x*y for x,y in zip(direction,prev))<=0:
                continue
            score = cost + dist(here,there) + (nm(width) if turn else 0)
            state = there,direction
            if score < costs.get(state,float('inf')):
                costs[state] = score
                parents[state] = key
                heappush(queue,(score,there,direction))
    return None


def run(case,root,arm,offsets,divisions=1):
    src = root/'joint/routed.kicad_pcb'
    base = root/'control/routed.kicad_pcb'
    spec = json.loads((case/'effective_spec.json').read_text())
    outline = Polygon(spec['board_outline_mm']['vertices_mm'])
    keepouts = json.loads((case/'blind_run_report.json').read_text())['keepouts']
    protected = {p[k] for p in spec['design_requirements']['differential_pairs'] for k in ('pos_net','neg_net')}
    board = Board.from_file(str(src))
    names = {n.number:n.name for n in board.nets}
    changed = inventory(src)-inventory(base)
    groups = defaultdict(list)
    for s in board.traceItems:
        if not isinstance(s,Segment):
            continue
        a,b = [tuple(map(nm,p)) for p in axis(s).coords]
        net = names[s.net]
        if not octilinear(a,b) and (('segment',s.layer,nm(s.width),*sorted((a,b))),net) in changed:
            if not net or net in protected:
                raise ValueError('unexpected protected edit')
            groups[net,s.layer,s.width].append(s)
    edits = []
    for (net,layer,width),group in groups.items():
        if any(a.end!=b.start for a,b in pairwise(group)):
            raise ValueError('disjoint edits')
        record,route = window(board,group,outline,keepouts,names,.20,
                              search=lambda free,old,w:grid(free,old,w,offsets,divisions))
        edits.append(record)
        if route is not None:
            replace(board,group,route)
    folder = root/arm
    folder.mkdir()
    path = folder/'routed.kicad_pcb'
    board.to_file(str(path))
    delta = inventory(path)-inventory(base)
    remaining = sum(n for (shape,net),n in delta.items() if not octilinear(*shape[3:]))
    evidence = dict(source=digest(src),divisions=divisions,offsets=offsets,edits=edits,remaining=remaining,npth=audit_npth_tracks(path,.5))
    (folder/'trial.json').write_text(json.dumps(evidence,indent=2))
    print(arm,remaining,[(e['net'],e.get('reason'),len(e.get('new',[]))) for e in edits])


if __name__=='__main__':
    case,root = map(Path,sys.argv[1:])
    for name,offsets in [('bend',(0,)),('offset45',(-1,-.5,0,.5,1))]:
        run(case,root,name,offsets)
    run(case,root,'quarter45',tuple(i/4 for i in range(-5,6)))
    for k in (8,16):
        run(case,root,f'split{k}',(0,),k)
