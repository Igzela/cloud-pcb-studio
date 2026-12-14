"""Test a width-based erosion/dilation screen against actual reference loss."""
import json
import sys
from pathlib import Path
from shapely import get_parts
from shapely.geometry import Point
from shapely.ops import unary_union
from cloud_pcb.verify_gate.fabrication_drills import read_fabrication_drill_file
from gerbonara.graphic_objects import Region
from kiutils.board import Board
from cloud_pcb.verify_gate.gerber_drc import _gerbonara_obj_to_shapely
from island import GerberFile,read
from planes import plane,traces

def predictions(region,points,radius):
    if radius<=0 or not region.is_valid:
        raise ValueError('positive radius and valid region required')
    core=region.buffer(-radius,quad_segs=32)
    opened=core.buffer(radius,quad_segs=32)
    retained=unary_union([g for g in get_parts(core) if g.intersects(points)]).buffer(radius,quad_segs=32)
    return region.difference(opened),region.difference(retained)


def controls():
    from shapely.geometry import box
    probe=Point(4,1)
    for width in (0.19,0.21):
        plane=unary_union([box(0,0,2,2),box(3,0,5,2),box(2,1-width/2,3,1+width/2)])
        for both in (False,True):
            points=unary_union([Point(1,1),probe] if both else [Point(1,1)])
            simple,anchored=predictions(plane,points,0.1)
            assert not simple.covers(probe)
            assert anchored.covers(probe)==(width<0.2 and not both)


if __name__=="__main__":
    controls()
    root,spec=map(Path,sys.argv[1:])
    source=root/'test11/input.kicad_pcb'
    board=Board.from_file(str(source))
    masks=traces(source,json.loads(spec.read_text()))
    rows={}
    for side,ext,layer in [('F.Cu','g1','In1.Cu'),('B.Cu','g2','In2.Cu')]:
        def measure(arm):
            folder=root/'planes'/arm
            path,=folder.glob('*.'+ext)
            stage=arm.rsplit('-',1)[1]
            holes=[(t=='PTH',folder/f'{stage}-{t}.drl') for t in ('PTH','NPTH')]
            return path,plane(path,holes)[1]
        path,old=measure('test11-input')
        _,new=measure('holes-priority1-refilled')
        zone,=[z for z in board.zones if z.netName=='GND' and z.layers==[layer]]
        radius=zone.minThickness/2
        region=read(path)[0]['GND']
        plated=read_fabrication_drill_file(path.parent/"input-PTH.drl")
        points=unary_union([Point(o.x,o.y) for o in plated.objects if region.contains(Point(o.x,o.y))])
        narrow,disconnected=predictions(region,points,radius)
        objects=[]
        for o in GerberFile.open(path).objects:
            if isinstance(o,Region) or o.attrs['.N'][0]=='GND':
                continue
            objects.append((o.attrs['.N'][0],_gerbonara_obj_to_shapely(o)))
        for net,layers in masks.items():
            if side not in layers:
                continue
            mask=layers[side]
            loss=old.intersection(mask).difference(new)
            predicted=narrow.intersection(mask).intersection(old)
            common=predicted.intersection(loss)
            row=rows[f'{side}:{net}']=dict(min_width=zone.minThickness,clearance=zone.clearance,
                lost=loss.area,predicted=predicted.area,common=common.area,
                missed=loss.difference(predicted).area,false_alarm=predicted.difference(loss).area)
            combined=disconnected.intersection(mask).intersection(old)
            row["with_contact"]=dict(predicted=combined.area,common=combined.intersection(loss).area,
                                     missed=loss.difference(combined).area,false_alarm=combined.difference(loss).area)
            if loss.area:
                biggest=max(get_parts(loss),key=lambda p:p.area)
                row['largest_area']=biggest.area
                row['largest_common']=biggest.intersection(predicted).area
                row["largest_with_contact"]=biggest.intersection(combined).area
                row['nearby'] = sorted([(g.distance(biggest),n) for n,g in objects])[:3]
            print(net,side,*(round(row[k],6) for k in ['lost','predicted','common','missed']),file=sys.stderr)
    print(json.dumps(rows,indent=2))
