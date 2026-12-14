"""Route centerlines inside clearance polygons. Scratch evidence only."""
from itertools import pairwise
import json
from pathlib import Path
import sys

import networkx as nx
from kiutils.board import Board
from shapely import constrained_delaunay_triangles, get_parts, maximum_inscribed_circle, prepare
from shapely.geometry import Point, LineString, box
from shapely.ops import unary_union

from open_layers import collect, rules
from open_local import screen
from open_power import mask
from open_throat import envelope
from ownership import digest
from stitch_anchor import require


def path(free, start, end):
    line = LineString([start,end])
    if free.covers(line):
        return line
    for part in get_parts(free):
        if not (part.contains(start) and part.contains(end)):
            continue
        prepare(part)
        graph = nx.Graph()
        boundary = {}
        points = [start,end]
        for i,t in enumerate(get_parts(constrained_delaunay_triangles(part))):
            for j,p in enumerate(points):
                if t.covers(p):
                    graph.add_edge(-1-j,i,mid=p,cost=0)
            for a,b in pairwise(t.exterior.coords):
                edge = tuple(sorted((a,b)))
                if edge in boundary:
                    graph.add_edge(i,boundary[edge],mid=Point((a[0]+b[0])/2,(a[1]+b[1])/2),cost=1)
                else:
                    boundary[edge] = i
        if -1 not in graph or -2 not in graph or not nx.has_path(graph,-1,-2):
            continue
        nodes = nx.shortest_path(graph,-1,-2)
        pts = [graph[i][j]['mid'] for i,j in pairwise(nodes)]
        route = [start]
        index = 0
        while index<len(pts)-1:
            for j in range(len(pts)-1,index,-1):
                if part.covers(LineString([route[-1],pts[j]])):
                    route.append(pts[j])
                    index = j
                    break
            else:
                return None
        trace = LineString(route)
        require(part.covers(trace),'outside region')
        return trace
    return None


def solve(jobs, barrels, blocked, radius, gap, order, margin):
    traces = []
    records = {}
    for key in order:
        name,layer,width,start,end = jobs[key]
        free = blocked[name,layer,width,margin]
        extra = [(g,radius) for n,g in barrels if n!=name]
        extra += [(g,w/2) for n,l,w,g in traces if n!=name and l==layer]
        for n,l,w,a,b in jobs.values():
            if l==layer and n!=name:
                extra.extend([(a,w/2),(b,w/2)])
        region = free.difference(unary_union([g.buffer(r+width/2+gap+margin,quad_segs=64)
                                             for g,r in extra]))
        line = path(region,start,end)
        if line is None:
            records[key] = None
            continue
        traces.append((name,layer,width,line))
        records[key] = list(line.coords)
    return records


def run(root,folder,q,study=None):
    files = [folder/f'open_{s}{q}.json' for s in ('layers','packing','four','junction','pair')]
    base,packing,four,junction,pairs = [json.loads(p.read_text()) for p in files]
    for prev,new in zip(files,[packing,four,junction,pairs]):
        require(digest(prev)==new['source'],'broken chain')
    board = Board.from_file(str(root/'routed.kicad_pcb'))
    net = base['net']
    _,ends,fixed,mobile = collect(board,net,set(base['protected']),base['rule']['layers'],True)
    selected = {(r['gap'],tuple(r['keys'])):r for r in pairs['results']
                if any(p['unknown'] for group in r['options'] for p in group)}
    results = []
    def factory(rail,keys,objects,gap,route,source,start,alt,adjacent):
        data = four['results'][str(gap)]
        other = data['branch']
        trial, = [r for r in junction['trials'] if tuple(r['keys'])==keys and r['gap']==gap]
        hints = iter(selected[gap,keys]['options'])
        rows = {k:list(v) for k,v in mobile.items()}
        rows[None] = fixed
        for obj in objects['branch']:
            rows[other].remove(obj)
        rows[rail] = [v for i,v in enumerate(rows[rail]) if str(i) not in keys]
        front = source[0]
        far, = [p for _,p,_ in ends if not p.equals(start)]
        ref, = [r for r in packing['results'][str(gap)] if r['margin']==0 and r['separation']['status']=='UNRESOLVED']
        old = Point(ref['old_via'])
        inner, = [(g,l) for g,_,l in objects['branch'] if l not in ('*.Cu',front)]
        anchor, = [Point(c) for c in inner[0].coords if not Point(c).equals(old)]
        width = rules((root/'board.dsn').read_text(),rail)['width']
        rail_jobs = {}
        for layer,item in trial['rails'].items():
            a,*rest = map(Point,item['points'])
            for i,p in enumerate(rest):
                rail_jobs[f'{layer}_{i}'] = (rail,layer,width,a,p)
        radius = route['size']/2
        avoid = unary_union([p.buffer(radius+width/2+gap,quad_segs=q)
                             for job in rail_jobs.values() for p in job[-2:]])
        window = box(*unary_union([box(*base['window']),*[p for job in rail_jobs.values()
                             for p in job[-2:]]]).buffer(2).bounds)
        cache = {}
        def evaluate(areas,required,middle):
            for hint in next(hints):
                if not hint['unknown']:
                    continue
                limits = [box(*hint['a']),window,unary_union([box(*r) for r in hint['unknown']])]
                sites = [area.difference(avoid).intersection(limit) for area,limit in zip(areas,limits)]
                vs = [Point(maximum_inscribed_circle(g,tolerance=.0001).coords[0]) for g in sites]
                require(all(g.contains(p) for g,p in zip(sites,vs)), 'invalid site')
                require(min(p.distance(r) for i,p in enumerate(vs) for r in vs[i+1:])>required,'via spacing')
                barrels = list(zip((net,net,other),vs))
                w = route['width']
                jobs = dict(near=(net,front,w,start,vs[0]),far=(net,front,w,far,vs[1]),
                            adjacent=(other,front,w,adjacent,vs[2]),back=(other,inner[1],w,anchor,vs[2]),
                            middle=(net,middle,w,vs[0],vs[1]),**rail_jobs)
                if study is not None:
                    results.append(study(board,rows,jobs,radius,gap,[(net,hint["a"]),(other,hint["b"])],q,middle,keys))
                    continue
                trials = {}
                for margin in (.001,0):
                    for n,l,t,_,_ in jobs.values():
                        if (n,l,t,margin) not in cache:
                            obs,_ = mask(board,rows,n,l,t,gap+margin,q)
                            cache[n,l,t,margin] = window.difference(obs)
                    for mode,order in [('escape',list(jobs)),('rail',list(reversed(jobs)))]:
                        trials[f'{mode}_{margin}'] = solve(jobs,barrels,cache,radius,gap,order,margin)
                results.append(dict(keys=keys,middle=middle,section=envelope(jobs,cache,radius,gap,[(net,hint["a"]),(other,hint["b"])],q),centers=[list(p.coords)[0] for p in vs],trials=trials))
        return evaluate
    screen(root,files[0],files[1],factory,sizes=(4,),subset=set(selected))
    require(len(results)==sum(bool(p['unknown']) for r in selected.values()
                              for group in r['options'] for p in group)>0,'missing trials')
    return dict(source=digest(files[-1]),results=results)


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3])),indent=2,allow_nan=False))
