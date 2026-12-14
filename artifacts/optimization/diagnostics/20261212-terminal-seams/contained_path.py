"""Experimental fixed-grid route fully contained in an existing same-net fill."""
import math

import networkx as nx
import numpy as np
from shapely import contains_xy, prepare
from shapely.geometry import LineString, Point


def search(plane, start, end, width, step=.2, margin=.002, minimize_turns=False):
    if not plane.is_valid or plane.is_empty or width <= 0 or step <= 0 or margin < 0:
        raise ValueError('invalid geometry or grid')
    radius = width/2 + margin
    free = plane.buffer(-radius,quad_segs=32)
    if free.is_empty or not all(free.contains(Point(p)) for p in [start,end]):
        return None
    target = tuple(round((v-u)/step) for u,v in zip(start,end))
    def xy(node):
        return tuple(round(p+i*step,6) for p,i in zip(start,node))
    if xy(target)!=end or xy((0,0))!=start:
        raise ValueError('grid does not represent both endpoints')
    x,y,u,v = free.bounds
    xs = np.arange(math.floor((x-start[0])/step),math.ceil((u-start[0])/step)+1)
    ys = np.arange(math.floor((y-start[1])/step),math.ceil((v-start[1])/step)+1)
    prepare(free)
    rows,cols = np.where(contains_xy(free,start[0]+xs[None,:]*step,start[1]+ys[:,None]*step))
    graph = nx.Graph()
    for row,col in zip(rows,cols):
        node = (int(xs[col]),int(ys[row]))
        graph.add_node(node)
        for dx,dy in [(-1,0),(0,-1),(-1,-1),(1,-1)]:
            prev = (node[0]+dx,node[1]+dy)
            if prev in graph and free.covers(LineString([xy(prev),xy(node)])):
                graph.add_edge(prev,node,weight=math.hypot(dx,dy))
    try:
        nodes = (fewest_turns(graph,(0,0),target) if minimize_turns else
                 nx.astar_path(graph,(0,0),target,heuristic=math.dist))
    except nx.NetworkXNoPath:
        return None
    points = [start]
    for a,b,c in zip(nodes,nodes[1:],nodes[2:]):
        if any(i+k!=2*j for i,j,k in zip(a,b,c)):
            points.append(xy(b))
    points.append(end)
    line = LineString(points)
    if not plane.covers(line.buffer(radius,quad_segs=32)) or line.distance(plane.boundary)<width/2:
        return None
    return points


def fewest_turns(graph, start, target):
    """Among shortest octile paths, minimize changes in heading."""
    distances = nx.single_source_dijkstra_path_length(graph,start)
    if target not in distances:
        raise nx.NetworkXNoPath
    costs = {start:{None:0}}
    parent = {}
    for node in sorted(distances,key=lambda p:(distances[p],p)):
        if node == start:
            continue
        incoming = {}
        for prev,edge in graph[node].items():
            if prev not in costs or not math.isclose(distances[prev]+edge['weight'],distances[node],
                                                      abs_tol=1e-9,rel_tol=0):
                continue
            heading = tuple(b-a for a,b in zip(prev,node))
            prior = min(costs[prev],key=lambda h:costs[prev][h]+int(h not in (None,heading)))
            incoming[heading] = costs[prev][prior]+int(prior not in (None,heading))
            parent[node,heading] = (prev,prior)
        costs[node] = incoming
        if node==target:
            break
    state = (target,min(costs[target],key=costs[target].get))
    result = [target]
    while state[0]!=start:
        state = parent[state]
        result.append(state[0])
    return result[::-1]
