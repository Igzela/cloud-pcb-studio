"""Try the same contained-path screen on the previously rejected single-via input."""
import json
from pathlib import Path
import sys
from uuid import NAMESPACE_URL, uuid5

from shapely import Point, get_parts
from shapely.ops import unary_union
from kiutils.board import Board
from kiutils.items.brditems import Via
from cloud_pcb.general_solver.run_blind import _plane_ground_net, _build_blind_kicad_board
from cloud_pcb.verify_gate.reference_pours import _collect_fills
from cloud_pcb.verify_gate.gerber_drc import _gerber_layer_union
from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drill_files
from contained_path import search
from terminals import run


def evaluate(folder, raw, points=(), layer=None):
    folder.mkdir()
    path = folder/'board.kicad_pcb'
    segments = []
    for a,b in zip(points,points[1:]):
        uid = uuid5(NAMESPACE_URL,str((a,b,layer)))
        segments.append(f'(segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width {width}) '
                        f'(layer "{layer}") (net {ground.number}) (tstamp {uid}))')
    path.write_bytes(raw if not segments else raw.rstrip()[:-1]+('\n'.join(segments)+')').encode())
    run('export','gerbers','-l','F.Cu,In1.Cu,In2.Cu,B.Cu','-o',str(folder)+'/',path)
    run('export','drill','--excellon-separate-th','-o',str(folder)+'/',path)
    holes = audit_fabrication_drill_files(path,folder/'board-PTH.drl',folder/'board-NPTH.drl',y_flip_mm=0)
    copper = {side:_gerber_layer_union(next(folder.glob(f'board-{side}_Cu.g*')))[0]
              for side in ('F','In1','In2','B')}
    reports = []
    for n in range(2):
        report = folder/f'drc{n}.json'
        run('drc','--all-track-errors','--format','json','-o',report,path)
        data = json.loads(report.read_text())
        reports.append(dict(opens=[[i['description'] for i in v['items']] for v in data['unconnected_items']],
                            errors=sum(v['severity']=='error' for v in data['violations']),
                            warnings=sum(v['severity']=='warning' for v in data['violations'])))
    return copper,dict(drills=holes['status'],drill_issues=holes.get('error'),native=reports,path=points)


specfile,original,modified,out = map(Path,sys.argv[1:5])
out.mkdir()
board = Board.from_file(str(modified))
ground = _plane_ground_net(board)
def vias(pcb):
    return {(t.position.X,t.position.Y):t for t in pcb.traceItems
            if isinstance(t,Via) and t.net==ground.number}
prior = vias(Board.from_file(str(original)))
start, = set(vias(board))-set(prior)
poses = {fp.properties['Reference']:(fp.position.X,fp.position.Y,fp.position.angle or 0)
         for fp in board.footprints}
_,rules,classes,_,_ = _build_blind_kicad_board(json.loads(specfile.read_text()),poses)
width = rules[classes.get(ground.name,'DEFAULT')].trace_width_mm
fills,issues,invalid = _collect_fills(board,ground.name)
assert not issues and not invalid
raw = modified.read_bytes()
results = dict(width_mm=width,start=start)
base,results['control'] = evaluate(out/'control',raw)
for layer,polys in fills.items():
    point = Point(start)
    region, = [p for p in get_parts(unary_union(polys)) if p.contains(point)]
    local = [p for p in polys if p.contains(point)]
    targets = [xy for xy in prior if region.contains(Point(xy)) and
               not any(p.contains(Point(xy)) for p in local)]
    if not targets:
        results[layer] = dict(status='NO_ANCHOR')
        continue
    nearest = min(targets,key=lambda xy:(point.distance(Point(xy)),xy))
    target = tuple(round(x,1) for x in nearest)
    assert Point(nearest).distance(Point(target))<prior[nearest].size/2
    window = Point(start).union(Point(target)).envelope.buffer(6)
    points = search(region.intersection(window),start,target,width,step=.1,minimize_turns='--fewest-turns' in sys.argv)
    if not points:
        results[layer] = dict(status='NO_GRID_PATH',nearest=nearest)
    else:
        copper,row = evaluate(out/layer,raw,points,layer)
        row['delta_mm2'] = {key:g.symmetric_difference(base[key]).area for key,g in copper.items()}
        results[layer] = row
    print(layer,width,results[layer].get('status'),results[layer].get('delta_mm2'),file=sys.stderr,flush=True)
    (out/'checkpoint.json').write_text(json.dumps(results,indent=2))
print(json.dumps(results,indent=2))
