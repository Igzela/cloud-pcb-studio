"""Probe unique centerline routes and possible PTH transitions. No skew decisions."""
from itertools import combinations
import json
import math
from pathlib import Path
import sys

import networkx as nx
from kiutils.board import Board
from cloud_pcb.verify_gate.differential_paths import _trace_graph, _terminals
from ownership import digest


def topology(graph, anchors):
    # Every simple path between two vertices is unique iff a path of bridges joins them.
    bridges = nx.Graph()
    bridges.add_nodes_from(graph)
    bridges.add_edges_from(nx.bridges(graph))
    rows = []
    for a,b in combinations(sorted(anchors), 2):
        row = dict(endpoints=[list(a),list(b)])
        rows.append(row)
        if not anchors[a] or not anchors[b]:
            row['state'] = 'MISSING_ANCHOR'
            continue
        if len(anchors[a]) != 1 or len(anchors[b]) != 1:
            row['state'] = 'AMBIGUOUS_LAYER'
            continue
        u,v = anchors[a][0],anchors[b][0]
        if u == v:
            row['state'] = 'SAME_VERTEX'
        elif not nx.has_path(graph,u,v):
            row['state'] = 'NO_CENTERLINE'
        elif not nx.has_path(bridges,u,v):
            row['state'] = 'MULTIPLE'
        else:
            route = nx.shortest_path(bridges,u,v)
            edges = [graph[p][q] for p,q in zip(route,route[1:])]
            if any(e.get('hypothetical') for e in edges):
                row['state'] = 'REQUIRES_PAD_TRANSITION'
            else:
                row.update(state='UNIQUE_CENTERLINE', length_mm=math.fsum(e['length'] for e in edges))
    return rows


def probe(board, name, pins):
    number, = [n.number for n in board.nets if n.name == name]
    graph = _trace_graph(board,number)
    anchors = {}
    joins = []
    for pin in pins:
        other = next(p for p in pins if p!=pin)
        label, xy, layers, tolerance, *_ = _terminals(board,name,[pin,other])[0]
        matches = sorted(v for v in graph if (v[0] in layers or '*.Cu' in layers)
                         and math.dist(v[1:],xy)<=tolerance)
        anchors[tuple(pin)] = matches
        pad, = [p for fp in board.footprints if fp.properties['Reference']==pin[0]
                for p in fp.pads if str(p.number)==str(pin[1])]
        if (pad.type=='thru_hole' and '*.Cu' in layers and pad.drill is not None
                and pad.drill.diameter>0 and len(matches)==2
                and {v[0] for v in matches}=={'F.Cu','B.Cu'} and not graph.has_edge(*matches)):
            joins.append((label,matches))
    prior = topology(graph,anchors)
    before = nx.number_connected_components(graph)
    for _, edge in joins:
        graph.add_edge(*edge,hypothetical=True)
    return dict(prior=prior, joins=joins, after=topology(graph,anchors),
                components=[before,nx.number_connected_components(graph)])


def run(base, replay):
    results = {}
    records = json.loads(replay.read_text())
    for case, item in records['cases'].items():
        folder = base / f'case{case}'
        spec = folder / 'effective_spec.json'
        path = folder / 'routed.kicad_pcb'
        if digest(path)!=item['stages']['original']['board'] or digest(spec)!=item['spec']:
            raise ValueError('board or spec changed')
        nets = json.loads(spec.read_text())['nets']
        names = {name for row in item['stages']['original']['changed']
                 for name,data in row['after']['paths'].items() if 'terminal_paths' in data}
        if names:
            board = Board.from_file(str(path))
            results[case] = {name:probe(board,name,nets[name]) for name in sorted(names)}
    return dict(source=digest(replay),cases=results)


if __name__ == '__main__':
    print(json.dumps(run(*map(Path,sys.argv[1:])),indent=2))
