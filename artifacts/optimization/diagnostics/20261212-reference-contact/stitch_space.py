"""Geometric screen for a single 0.60/0.30 mm stitch. No board mutations."""
from pathlib import Path
import json
import sys

import numpy as np
from kiutils.board import Board
from kiutils.items.brditems import Via
from shapely import contains_xy, get_parts, prepare, STRtree
from shapely.geometry import Point
from shapely.ops import unary_union
from cloud_pcb.general_solver.direct_repair import _board_obstacles, _keepout_polygon
from cloud_pcb.general_solver.run_blind import _build_blind_kicad_board, _pad_world_polygon_kicad
from cloud_pcb.verify_gate.reference_pours import _collect_fills


def screen(folder, entry):
    board = Board.from_file(str(folder/'routed.kicad_pcb'))
    spec = json.loads((folder/'effective_spec.json').read_text())
    poses = {fp.properties['Reference']:(fp.position.X, fp.position.Y, fp.position.angle or 0)
             for fp in board.footprints}
    _, rules, _, keepouts, outline = _build_blind_kicad_board(spec,poses)
    net = entry['net']
    pieces, issues, invalid = _collect_fills(board,net)
    if invalid or issues:
        return dict(status='UNKNOWN',issues=[invalid,dict(issues)])
    _, layers = _board_obstacles(board,keepouts)
    shapes, gaps, kinds = [], [], []
    clearance = max(.65, .301+max(r.clearance_mm for r in rules.values()))
    for items in layers.values():
        for item in items:
            if item.net!=net:
                kinds.append('zone' if item.zone_clearance_mm else 'other_copper_or_drill')
                shapes.append(item.geometry)
                gaps.append(max(clearance,.301+item.zone_clearance_mm)+item.extra_radius_mm)
    for fp in board.footprints:
        for pad in fp.pads:
            if pad.net and pad.net.name==net:
                kinds.append("pad")
                shapes.append(_pad_world_polygon_kicad(fp,pad))
                gaps.append(.65)
    blockers = {}
    names = {n.number:n.name for n in board.nets}
    for item in board.traceItems:
        if isinstance(item,Via):
            blockers[len(shapes)] = names[item.net]
            kinds.append("via_spacing")
            shapes.append(Point(item.position.X,item.position.Y))
            gaps.append(2.5)
    for k in keepouts:
        kinds.append("keepout")
        shapes.append(_keepout_polygon(k))
        gaps.append(.65)
    tree = STRtree(shapes)
    distance = max(gaps)
    inner = {layer:get_parts(unary_union(pieces[layer])) for layer in ('In1.Cu','In2.Cu')}
    outer = [unary_union(pieces[layer]) for layer in ('F.Cu','B.Cu')]
    safe = outline.buffer(-1.25)
    records = []
    for layer,parts in inner.items():
        opposite = max(inner['In1.Cu' if layer=='In2.Cu' else 'In2.Cu'],key=lambda p:p.area)
        for row in entry['layers'][layer]['isolated_regions']:
            piece, = [p for p in parts if list(p.bounds)==row['bounds_xyxy_mm']
                      and round(p.area,9)==row['area_mm2']]
            core = piece.buffer(-.302).intersection(opposite.buffer(-.302)).intersection(safe)
            rec = dict(layer=layer,**row,inner=0,clear=0,both_outer=0,blocked_by={})
            records.append(rec)
            if core.is_empty:
                continue
            prepare(core)
            x,y,u,v = core.bounds
            xs = np.arange(np.ceil(x*10),np.floor(u*10)+1)/10
            ys = np.arange(np.ceil(y*10),np.floor(v*10)+1)/10
            nearby = tree.query(core,predicate='dwithin',distance=distance)
            for j,i in zip(*np.where(contains_xy(core,xs[None,:],ys[:,None]))):
                p = Point(xs[i],ys[j])
                rec['inner'] += 1
                reasons = sorted({kinds[index] for index in nearby if p.distance(shapes[index])<gaps[index]})
                if reasons:
                    if reasons == ['via_spacing']:
                        blocking = sorted({blockers[i] for i in nearby if i in blockers and p.distance(shapes[i])<gaps[i]})
                        rec.setdefault('spacing_only',[]).append(dict(xy=list(p.coords[0]),nets=blocking))
                    label = '+'.join(reasons)
                    rec['blocked_by'][label] = rec['blocked_by'].get(label,0)+1
                    continue
                rec['clear'] += 1
                rec.setdefault('first_clear',list(p.coords[0]))
                if all(poly.contains(p) for poly in outer):
                    rec['both_outer'] += 1
                    rec.setdefault('first_both',list(p.coords[0]))
            if rec['clear']==0:
                # Inscribed chord buffers leave an optimistic superset of free space.
                forbidden = unary_union([shapes[index].buffer(gaps[index]-.0001,quad_segs=32)
                                         for index in nearby])
                free = core.difference(forbidden)
                rec['residual_mm2'] = free.area
                if not free.is_empty:
                    p = max(get_parts(free),key=lambda g:g.area).representative_point()
                    if all(p.distance(shapes[index])>=gaps[index] for index in nearby):
                        rec['off_grid_xy'] = list(p.coords[0])
                        rec['off_grid_outer'] = all(poly.contains(p) for poly in outer)
    return dict(status='SCREENED',records=records)


root = Path(sys.argv[1])
inventory = json.loads(Path(__file__).with_name('self-contact.json').read_text())
results = {}
for n in (1,2,3,4,5,10,11):
    case = f'case{n}'
    report = screen(root/case,inventory[case])
    results[case] = report
    print(case,report['status'],[sum(row[k]>0 for row in report.get('records',[]))
          for k in ('inner','clear','both_outer')],file=sys.stderr,flush=True)
print(json.dumps(results,indent=2))
