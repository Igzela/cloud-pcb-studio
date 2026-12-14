"""Find conservative direct through-via witnesses from each split to one inner fill."""
import json
from pathlib import Path
import sys
from kiutils.board import Board
from kiutils.items.brditems import Via
from shapely import get_parts
from shapely.geometry import Point
from shapely.ops import unary_union
from cloud_pcb.general_solver.direct_repair import _board_obstacles
from cloud_pcb.verify_gate.reference_pours import _collect_fills


def regions(board, net, layer):
    pieces, issues, invalid = _collect_fills(board,net)
    if issues or invalid or not pieces[layer]:
        raise ValueError((issues,invalid,layer))
    return sorted(get_parts(unary_union(pieces[layer])),key=lambda p:-p.area)


def examine(folder,row,arm):
    layer = row['layer']
    inner = {'F.Cu':'In1.Cu','B.Cu':'In2.Cu'}[layer]
    net = row['reference']['net']
    before, after = [Board.from_file(str(folder/(name+'.kicad_pcb'))) for name in ('result',arm)]
    base = regions(before,net,layer)
    now = regions(after,net,layer)
    plane = regions(after,net,inner)[0]
    number, = [n.number for n in after.nets if n.name==net]
    anchors = []
    for via in after.traceItems:
        if not isinstance(via,Via) or via.net!=number or set(via.layers)!={'F.Cu','B.Cu'}:
            continue
        point = Point(via.position.X,via.position.Y)
        if not 0<via.drill<via.size:
            raise ValueError('invalid via')
        ring = point.buffer(via.size/2,quad_segs=64).difference(point.buffer(via.drill/2+.001,quad_segs=64))
        if ring.area>0 and plane.covers(ring):
            anchors.append((point.coords[0],ring))
    after.zones = []  # Exclude the fills themselves when testing for other copper.
    objects = [o for o in _board_obstacles(after,[])[1][layer] if o.net==net]
    result = []
    for old in base:
        descendants = [piece for piece in now if old.covers(piece.representative_point())]
        if len(descendants)<2:
            continue
        result.append([dict(area_mm2=round(piece.area,6),
                            nearest_other_fill_mm=round(min(piece.distance(q) for q in now if q is not piece),6),
                            nearest_object_gap_mm=round(max(0.,min(piece.distance(o.geometry)-o.extra_radius_mm
                                                                   for o in objects)),6),
                            possible_contacts=sum(piece.distance(o.geometry)<=o.extra_radius_mm+.001
                                                  for o in objects),
                            via_xy=[xy for xy,ring in anchors if piece.covers(ring)])
                       for piece in descendants])
    return dict(layer=layer,inner=inner,inner_area_mm2=round(plane.area,6),splits=result)


root = Path(sys.argv[1])
results = {}
for arm,filename in [('probe','probes.json'),('weighted','weighted.json')]:
    data = json.loads(Path(__file__).with_name(filename).read_text())
    results[arm] = {key:examine(root/key,row,arm) for key,row in data.items() if row['status']=='MEASURED'}
print(json.dumps(results,indent=2,sort_keys=True))
