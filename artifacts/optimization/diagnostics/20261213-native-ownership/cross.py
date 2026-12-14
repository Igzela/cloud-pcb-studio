"""Apply both frozen projection screens to the other exposed pair-bearing boards."""
from pathlib import Path
import sys
import json
from kiutils.board import Board
from shapely.geometry import Point
from shapely.ops import unary_union
from cloud_pcb.verify_gate.fabrication_drills import read_fabrication_drill_file
from gerbonara.graphic_objects import Flash
from planes import traces,plane
from island import read,inventory,compare,digest
from necks import predictions,controls
from island import GerberFile,Region,_gerbonara_obj_to_shapely

controls()
root,base=map(Path,sys.argv[1:])
rows={}
for i in (1,2,4,5,10):
    folder=root/f'test{i}'
    source=folder/'input.kicad_pcb'
    refilled=folder/'refilled.kicad_pcb'
    row=rows[str(i)]={'before':digest(source),'after':digest(refilled)}
    try:
        if compare(inventory(source),inventory(refilled))['status']!='MATCH':
            raise ValueError('trace ownership changed')
        spec=json.loads((base/f'case{i}/effective_spec.json').read_text())
        masks=traces(source,spec)
        board=Board.from_file(str(source))
        ground,={z.netName for z in board.zones if z.filledPolygons and z.netName.endswith('GND')}
        for side,ext,layer in [('F.Cu','g1','In1.Cu'),('B.Cu','g2','In2.Cu')]:
            if not any(side in p for p in masks.values()):
                continue
            def measure(stage):
                path,=(folder/stage).glob('*.'+ext)
                holes=[(t=='PTH',folder/stage/f'{stage}-{t}.drl') for t in ('PTH','NPTH')]
                return path,plane(path,holes,ground)[1]
            path,old=measure('input')
            after,new=measure('refilled')
            zone,=[z for z in board.zones if z.netName==ground and z.layers==[layer]]
            region=read(path)[0][ground]
            plated=read_fabrication_drill_file(path.parent/'input-PTH.drl')
            def center(o):
                if type(o)==Flash:
                    return Point(o.x,o.y)
                return Point((o.x1+o.x2)/2,(o.y1+o.y2)/2)
            points=unary_union([center(o) for o in plated.objects if region.contains(center(o))])
            estimates=predictions(region,points,zone.minThickness/2)
            config=folder/'refilled.kicad_pro'
            default,=json.loads(config.read_text())['net_settings']['classes']
            if default['name']!='Default':
                raise ValueError('requires one default net class')
            spacing=max(default['clearance'],zone.clearance)
            adjusted=region
            if spacing>zone.clearance:
                obstacles=[]
                for obj in GerberFile.open(path).objects:
                    if isinstance(obj,Region):
                        continue
                    if obj.attrs['.N'][0]!=ground:
                        obstacles.append(_gerbonara_obj_to_shapely(obj))
                adjusted=region.difference(unary_union(obstacles).buffer(spacing,quad_segs=32))
            corrected=region.difference(adjusted).union(predictions(adjusted,points,zone.minThickness/2)[1])
            estimates=(*estimates,corrected)
            stats=row[side]=dict(input_cam=digest(path),refilled_cam=digest(after),lost=0.,config=digest(config),zone_mm=zone.clearance,class_mm=default["clearance"],adjusted=dict(common=0.,false_alarm=0.),
                                 width=dict(common=0.,false_alarm=0.),anchored=dict(common=0.,false_alarm=0.))
            for p in masks.values():
                if side not in p:
                    continue
                start=old.intersection(p[side])
                lost=start.difference(new)
                stats['lost']+=lost.area
                for label,pred in zip(("width","anchored","adjusted"),estimates,strict=True):
                    guess=start.intersection(pred)
                    stats[label]['common']+=guess.intersection(lost).area
                    stats[label]['false_alarm']+=guess.difference(lost).area
            print(i,side,stats['lost'],stats["anchored"],stats["adjusted"],file=sys.stderr,flush=True)
    except ValueError as exc:
        row['unknown']=str(exc)
        print(i,exc,file=sys.stderr)
print(json.dumps(rows,indent=2))
