"""Saved-plane projection of unambiguous differential centerlines, including via approaches."""
from pathlib import Path
import sys
import json
import networkx as nx
from shapely.geometry import LineString
from shapely.ops import unary_union
from kiutils.board import Board
from cloud_pcb.verify_gate.reference_pours import _collect_fills
from cloud_pcb.verify_gate.differential_paths import _trace_graph, measure_differential_paths


def measure(board, spec, reference):
    pieces, issues, invalid = _collect_fills(board,reference)
    planes = {}
    for layer, inner in [('F.Cu','In1.Cu'), ('B.Cu','In2.Cu')]:
        if invalid or issues.get(inner) or not pieces.get(inner):
            raise ValueError('unavailable saved reference copper')
        planes[layer] = unary_union(pieces[inner]).buffer(-.1)
    result = {}
    for pair in measure_differential_paths(board,spec)['pairs']:
        for net, evidence in pair['paths'].items():
            if evidence['length_mm'] is None or evidence.get('terminal_shortcuts'):
                result[net] = dict(status='UNKNOWN')
                continue
            number, = [item.number for item in board.nets if item.name == net]
            graph = _trace_graph(board,number)
            start, end = (tuple(row['route_vertex']) for row in evidence['terminals'])
            path = nx.shortest_path(graph, start, end)
            outer = missing = 0.
            for a,b in zip(path,path[1:]):
                if a[0] != b[0] or a[0] not in planes:
                    continue
                line = LineString([a[1:],b[1:]])
                outer += line.length
                missing += line.difference(planes[a[0]]).length
            result[net] = (dict(status='MEASURED', outer_mm=outer, missing_mm=missing)
                           if outer else dict(status='UNKNOWN'))
    return result


run, out = map(Path,sys.argv[1:])
results = {}
for case in ('case1','case4','case5'):
    audit = json.loads((out/case/'audit.json').read_text())
    spec = json.loads((run/case/'effective_spec.json').read_text())
    arms = [measure(Board.from_file(str(out/case/arm/'result.kicad_pcb')),spec,audit['reference']['net'])
            for arm in ('source','locked')]
    results[case] = {net:[arm[net] for arm in arms] for net in arms[0]}
print(json.dumps(results,indent=2,sort_keys=True))
