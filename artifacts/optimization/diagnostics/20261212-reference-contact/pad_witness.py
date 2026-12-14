"""Find a geometric path via saved ground fills and barrel rings to a pad."""
import json
from pathlib import Path
import sys
from kiutils.board import Board
from kiutils.items.brditems import Via
from shapely import get_parts
from shapely.geometry import Point
from shapely.ops import unary_union
import networkx as nx
from cloud_pcb.general_solver.run_blind import _plane_ground_net, _pad_world_polygon_kicad
from cloud_pcb.verify_gate.reference_pours import _collect_fills


def witnesses(pcb,points):
    net = _plane_ground_net(pcb)
    parts,issues,invalid = _collect_fills(pcb,net.name)
    assert not (issues or invalid)
    regions = {(layer,i):part for layer,shapes in sorted(parts.items())
               for i,part in enumerate(sorted(get_parts(unary_union(shapes)),key=lambda p:-p.area))}
    graph = nx.Graph()
    for via in pcb.traceItems:
        if not isinstance(via,Via) or via.net!=net.number or set(via.layers)!={'F.Cu','B.Cu'}:
            continue
        xy = (via.position.X,via.position.Y)
        point = Point(xy)
        annulus = point.buffer(via.size/2-.002,quad_segs=64).difference(
            point.buffer(via.drill/2+.002,quad_segs=64))
        if annulus.is_empty:
            continue
        for key,region in regions.items():
            if region.covers(annulus):
                graph.add_edge(xy,key)
    for fp in pcb.footprints:
        for pad in fp.pads:
            if not pad.net or pad.net.name!=net.name or pad.type!='smd':
                continue
            area = _pad_world_polygon_kicad(fp,pad).buffer(-.01)
            for key,region in regions.items():
                if key[0] in pad.layers and area.intersection(region).area>.01:
                    name = fp.properties['Reference']+'-'+pad.number
                    graph.add_edge(key,'pad',name=name)
    rows = []
    for xy in points:
        node = tuple(xy)
        path = nx.shortest_path(graph,node,'pad') if node in graph and 'pad' in graph and nx.has_path(graph,node,'pad') else []
        if path:
            path[-1] = graph.edges[path[-2],'pad']['name']
        rows.append(dict(point=xy,full_ring_regions=list(graph.neighbors(node)) if node in graph else [],
                         pad_path=path))
    return rows


root = Path(sys.argv[1])
results = {}
for path in sorted(root.glob('case*.json')):
    pcb = Board.from_file(str(root/path.stem/'stitched.kicad_pcb'))
    results[path.stem] = witnesses(pcb,json.loads(path.read_text())['points'])
print(json.dumps(results,indent=2))
