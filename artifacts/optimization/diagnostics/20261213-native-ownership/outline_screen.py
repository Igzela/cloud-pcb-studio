"""Ablation: derive available ground from declared zone boundaries, not saved fill edges."""
import json
from pathlib import Path
import sys
from kiutils.board import Board
from shapely.geometry import Polygon
from shapely.ops import unary_union
from contact_variants import (GerberFile, Region, _gerbonara_obj_to_shapely, traces, plane,
                              contact_copper, read, digest, score, compare, inventory, predict)
from spacing_rules import read_spacing


def border(zone):
    p,=zone.polygons
    shape=Polygon([(q.X,-q.Y) for q in p.coordinates])
    if not shape.is_valid or shape.is_empty:
        raise ValueError('requires simple polygon')
    return shape


def screen(board,zone,path,drills,spacing):
    ground=zone.netName
    layer,=zone.layers
    pours,_=read(path)
    obstacles=[]
    own=[]
    for obj in GerberFile.open(path).objects:
        if isinstance(obj,Region):
            continue
        name,=obj.attrs['.N']
        shape=_gerbonara_obj_to_shapely(obj)
        if not isinstance(name,str) or shape is None or shape.is_empty or not shape.is_valid:
            raise ValueError('unknown primitive')
        (own if name==ground else obstacles).append(shape)
    fixed=unary_union(own)
    available=border(zone).difference(unary_union(obstacles).buffer(spacing,quad_segs=32))
    for other in board.zones:
        if layer not in other.layers or other is zone:
            continue
        if other.keepoutSettings:
            available=available.difference(border(other))
        elif other.netName in pours and other.netName!=ground:
            available=available.difference(pours[other.netName].buffer(max(spacing,other.clearance),quad_segs=32))
        else:
            raise ValueError('ambiguous competing pour')
    r=zone.minThickness/2
    def opened(g):
        return g.buffer(-r,quad_segs=32).buffer(r,quad_segs=32)
    old=contact_copper(pours[ground].union(fixed),drills)[1]
    def lost(g):
        return old.difference(contact_copper(opened(g).union(fixed),drills)[1])
    # Contrast rebuilding the entire available surface with restoring local boundary concavities only.
    local=pours[ground].buffer(r,quad_segs=32).intersection(available)
    return old,dict(outline=lost(available),local=lost(local))


def evaluate(root,base,i):
    folder=root/f'test{i}'
    source=folder/'input.kicad_pcb'
    target=folder/'refilled.kicad_pcb'
    prior=json.loads((Path(__file__).parent/f'contact_results/case{i}.json').read_text())
    if digest(source)!=prior['before'] or compare(inventory(source),inventory(target))['status']!='MATCH':
        raise ValueError('source mismatch or changed inventory')
    board=Board.from_file(str(source))
    ground,={z.netName for z in board.zones if z.filledPolygons and z.netName.endswith('GND')}
    spec=base/f'case{i}/effective_spec.json'
    if digest(spec)!=prior['spec']:
        raise ValueError('spec mismatch')
    traces_by_net=traces(source,json.loads(spec.read_text()))
    result=dict(before=digest(source),after=digest(target))
    for side,ext,layer in [('F.Cu','g1','In1.Cu'),('B.Cu','g2','In2.Cu')]:
        masks=[p[side] for p in traces_by_net.values() if side in p]
        if not masks:
            continue
        def paths(stage):
            f=folder/stage
            gbr,=f.glob('*.'+ext)
            return gbr,[(t=='PTH',f/f'{stage}-{t}.drl') for t in ('PTH','NPTH')]
        path,drills=paths('input')
        zone,=[z for z in board.zones if z.netName==ground and z.layers==[layer]]
        rules=read_spacing(folder,zone.clearance)
        old,est=screen(board,zone,path,drills,rules['spacing_mm'])
        after,refilled=paths('refilled')
        new=plane(after,refilled,ground)[1]
        entry=result[side]=score(old,new,est,masks)
        entry['files']={f.name:digest(f) for f in [path,after,*[p for _,p in drills+refilled]]}
        entry['rules']=rules
        print(i,side,entry['variants'],file=sys.stderr,flush=True)
    return result


if __name__=='__main__':
    root,base,out=map(Path,sys.argv[1:])
    out.mkdir()
    for i in (10,2,5,1,4):
        row=evaluate(root,base,i)
        (out/f'case{i}.json').write_text(json.dumps(row,indent=2)+'\n')
