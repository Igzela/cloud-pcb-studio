"""Use only input artwork for prediction. Score against independent refill exports."""
import json
from pathlib import Path
import sys
from kiutils.board import Board
from shapely.geometry import Point
from shapely.ops import unary_union
from gerbonara.graphic_objects import Flash,Region
from cloud_pcb.verify_gate.fabrication_drills import read_fabrication_drill_file
from island import GerberFile,read,digest,_gerbonara_obj_to_shapely
from ownership import compare,inventory
from necks import predictions
from spacing_rules import read_spacing
from shapely.errors import GEOSException
from planes import traces,plane,contact_copper


def candidate_losses(region,fixed,obstacles,drills,width,zone_mm,class_mm):
    if width<=0 or not region.is_valid or region.is_empty:
        raise ValueError('invalid input region or minimum width')
    copper=region.union(fixed)
    old=contact_copper(copper,drills)[1]
    adjusted=region
    if class_mm>zone_mm:
        adjusted=region.difference(obstacles.buffer(class_mm,quad_segs=32))
    points=[]
    for plated,f in drills:
        if not plated:
            continue
        for o in read_fabrication_drill_file(f).objects:
            p=Point(o.x,o.y) if type(o)==Flash else Point((o.x1+o.x2)/2,(o.y1+o.y2)/2)
            if region.contains(p):
                points.append(p)
    radius=width/2
    narrow,orphan=predictions(adjusted,unary_union(points),radius)
    prev=region.difference(adjusted).union(orphan)
    def lost(shape):
        return old.difference(contact_copper(shape.union(fixed),drills)[1])
    opened=adjusted.difference(narrow)
    joint=adjusted.union(fixed).buffer(-radius,quad_segs=32).buffer(radius,quad_segs=32)
    return old,dict(previous=prev,exclude_fixed=prev.difference(fixed),
                    reconnect=lost(opened),open_all=lost(joint))


def predict(path,ground,drills,zone,default):
    region=read(path)[0][ground]
    fixed,other=[],[]
    for o in GerberFile.open(path).objects:
        if isinstance(o,Region):
            continue
        net,=o.attrs['.N']
        g=_gerbonara_obj_to_shapely(o)
        if not isinstance(net,str) or g is None or not g.is_valid or g.is_empty:
            raise ValueError('unsupported copper object')
        # An explicit empty X2 net denotes unconnected metal. Never count it as ground.
        (fixed if net==ground else other).append(g)
    return candidate_losses(region,unary_union(fixed),unary_union(other),drills,
                            zone.minThickness,zone.clearance,default)


def area_only(g):
    """Shared edges and point contacts have zero area. Preserve every polygon."""
    if g.geom_type in ("Polygon","MultiPolygon"):
        return g
    if g.geom_type=="GeometryCollection":
        return unary_union([area_only(part) for part in g.geoms])
    return Point().buffer(0)


def score(start,after,estimates,tracks):
    summary={key:dict(common=0.,false_alarm=0.,missed=0.) for key in estimates}
    total=0.
    for mask in tracks:
        initial=start.intersection(mask)
        lost=area_only(initial.difference(after))
        total+=lost.area
        for key,estimate in estimates.items():
            guess=area_only(initial.intersection(estimate))
            summary[key]['common']+=guess.intersection(lost).area
            summary[key]['false_alarm']+=guess.difference(lost).area
            summary[key]['missed']+=lost.difference(guess).area
    return dict(lost=total,variants=summary)


def run(folder,spec):
    source=folder/'input.kicad_pcb'
    target=folder/'refilled.kicad_pcb'
    if compare(inventory(source),inventory(target))['status']!='MATCH':
        raise ValueError('changed trace inventory')
    masks=traces(source,json.loads(spec.read_text()))
    board=Board.from_file(str(source))
    ground,={z.netName for z in board.zones if z.filledPolygons and z.netName.endswith('GND')}
    row=dict(spec=digest(spec),before=digest(source),after=digest(target))
    for side,ext,layer in [('F.Cu','g1','In1.Cu'),('B.Cu','g2','In2.Cu')]:
        tracks=[p[side] for p in masks.values() if side in p]
        if not tracks:
            continue
        def paths(stage):
            f=folder/stage
            gbr,=f.glob('*.'+ext)
            return gbr,[(t=='PTH',f/f'{stage}-{t}.drl') for t in ('PTH','NPTH')]
        path,drills=paths('input')
        zone,=[z for z in board.zones if z.netName==ground and z.layers==[layer]]
        rules=read_spacing(folder,zone.clearance)
        old,estimates=predict(path,ground,drills,zone,rules['class_mm'])
        after,refilled=paths('refilled')
        new=plane(after,refilled,ground)[1]
        stats=score(old,new,estimates,tracks)
        stats['rules']=rules
        stats['files']={f.name:digest(f) for f in [path,after,*[p for _,p in drills+refilled]]}
        row[side]=stats
        print(folder.name,side,round(stats['lost'],6),
              [(k,round(v['false_alarm'],6),round(v['missed'],6)) for k,v in stats['variants'].items()],
              file=sys.stderr,flush=True)
    return row


if __name__=='__main__':
    root,base,out=map(Path,sys.argv[1:])
    out.mkdir()
    for i in (1,2,4,5,10):
        try:
            row=run(root/f'test{i}',base/f'case{i}/effective_spec.json')
        except (ValueError,KeyError,OSError,GEOSException) as exc:
            row=dict(status='UNKNOWN',error=str(exc))
        (out/f'case{i}.json').write_text(json.dumps(row,indent=2)+'\n')
