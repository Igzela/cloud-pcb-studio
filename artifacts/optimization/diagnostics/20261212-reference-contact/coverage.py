"""Saved-plane projection of unambiguous differential centerlines, including via approaches."""
from pathlib import Path
import sys
import json
import networkx as nx
from shapely import get_parts
from shapely.geometry import LineString
from shapely.ops import unary_union
from kiutils.board import Board
from cloud_pcb.verify_gate.reference_pours import _collect_fills
from cloud_pcb.verify_gate.differential_paths import _trace_graph, measure_differential_paths


def measure(board, spec, reference, layers):
    pieces, issues, invalid = _collect_fills(board,reference)
    planes = {}
    detached = {}
    retained = {}
    for layer, inner in [('F.Cu','In1.Cu'), ('B.Cu','In2.Cu')]:
        if invalid or issues.get(inner) or not pieces.get(inner):
            raise ValueError('unavailable saved reference copper')
        plane = unary_union(pieces[inner])
        planes[layer] = plane.buffer(-.1)
        regions = layers[inner]["isolated_regions"]
        fragments = []
        for row in regions:
            piece, = [p for p in get_parts(plane) if list(p.bounds)==row["bounds_xyxy_mm"]
                      and round(p.area,9)==row["area_mm2"]]
            fragments.append(piece)
        detached[layer] = unary_union(fragments).buffer(-.1)
        retained[layer] = unary_union([p for p in get_parts(plane) if p not in fragments]).buffer(-.1)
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
            outer = excluded = unsupported = missing = 0.
            spans = []
            for a,b in zip(path,path[1:]):
                if a[0] != b[0] or a[0] not in planes:
                    continue
                line = LineString([a[1:],b[1:]])
                outer += line.length
                missing += line.difference(planes[a[0]]).length
                overlap = line.intersection(detached[a[0]])
                unsupported += overlap.length
                excluded += line.difference(retained[a[0]]).length
                spans.extend(dict(layer=a[0],xy=list(part.coords)) for part in get_parts(overlap) if part.length>0)
            assert abs(excluded-missing-unsupported)<1e-6
            result[net] = (dict(status='MEASURED', outer_mm=outer, missing_mm=missing, detached_mm=unsupported,
                                missing_excluding_detached_mm=excluded,spans=spans)
                           if outer else dict(status='UNKNOWN'))
    return result


run = Path(sys.argv[1])
inventory = json.loads(Path(__file__).with_name('self-contact.json').read_text())
results = {}
for n in (1,2,3,4,5,10,11):
    case = f'case{n}'
    data = inventory[case]
    spec = json.loads((run/case/'effective_spec.json').read_text())
    board = Board.from_file(str(run/case/'routed.kicad_pcb'))
    rows = measure(board,spec,data['net'],data['layers'])
    results[case] = rows
    print(case,len(rows),sum(r['status']=='MEASURED' for r in rows.values()),
          {k:round(r['detached_mm'],5) for k,r in rows.items() if r.get('detached_mm',0)>0},file=sys.stderr)
print(json.dumps(results,indent=2,sort_keys=True))
