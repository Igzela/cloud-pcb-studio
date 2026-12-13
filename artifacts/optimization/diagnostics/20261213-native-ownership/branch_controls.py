"""Enumerate all simple paths as a small-graph oracle independent of bridges."""
from collections import Counter
from itertools import combinations
import json
import networkx as nx
from branch_topology import topology

vertices = range(5)
edges = list(combinations(vertices,2))
anchors = {(str(v),'1'):[v] for v in vertices}
totals = Counter()
for mask in range(1<<len(edges)):
    graph = nx.Graph()
    graph.add_nodes_from(vertices)
    for i,(u,v) in enumerate(edges):
        if mask & (1<<i):
            graph.add_edge(u,v,length=i+1)
    for row in topology(graph,anchors):
        a,b = [int(key[0]) for key in row['endpoints']]
        paths = list(nx.all_simple_paths(graph,a,b))
        if not paths:
            expected = 'NO_CENTERLINE'
        elif len(paths)>1:
            expected = 'MULTIPLE'
        else:
            expected = 'UNIQUE_CENTERLINE'
            assert row['length_mm']==nx.path_weight(graph,paths[0],'length')
        assert row['state']==expected
        totals[expected]+=1

graph = nx.Graph()
graph.add_edge(0,1,hypothetical=True)
for u,v,expected in [([0],[1],'REQUIRES_PAD_TRANSITION'),([0,1],[1],'AMBIGUOUS_LAYER'),
                     ([],[1],'MISSING_ANCHOR'),([1],[1],'SAME_VERTEX')]:
    row, = topology(graph,{('a','1'):u,('b','1'):v})
    assert row['state']==expected and 'length_mm' not in row
    totals[expected]+=1
print(json.dumps(totals,indent=2))
