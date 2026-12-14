"""Check region-only saved copper reconstruction on all four exported layers."""
import json
from pathlib import Path
import sys
from shapely.affinity import scale
from shapely.ops import unary_union
from kiutils.board import Board
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from island import digest,GerberFile,Region,region_geometry


def artwork(path,ground):
    names=[]
    net=None
    for cmd in path.read_text().splitlines():
        if cmd.startswith('%TO.N,'):
            net=cmd[6:-2]
        elif cmd in ('%TD*%','%TD.N*%'):
            net=None
        elif cmd=='G36*':
            names.append(net)
    objects=[o for o in GerberFile.open(path).objects if isinstance(o,Region)]
    selected=[]
    for name,obj in zip(names,objects,strict=True):
        if not obj.polarity_dark or not name:
            raise ValueError('unsupported region')
        if name==ground:
            selected.append(region_geometry(obj))
    if not selected:
        raise ValueError('no regions')
    return unary_union(selected)


def verify(root):
    from cloud_pcb.verify_gate.reference_pours import _collect_fills
    rows={}
    for num in (1,2,3,4,5,10,11):
        folder=root/f'test{num}'
        path=folder/'refilled.kicad_pcb'
        pcb=Board.from_file(str(path))
        old=Board.from_file(str(folder/'input.kicad_pcb'))
        ground,={z.netName for z in pcb.zones if z.filledPolygons and z.netName.endswith('GND')}
        pours,issues,bad=_collect_fills(pcb,ground,read_bridges=True)
        if issues or bad:
            raise ValueError((issues,bad))
        before=compare_reference_pours(old,pcb,ground)
        for layer,ext in [('F.Cu','gtl'),('B.Cu','gbl'),('In1.Cu','g1'),('In2.Cu','g2')]:
            gbr,=(folder/'regions').glob('*.'+ext)
            row=rows[f'{num}-{layer}']=dict(board=digest(path),cam=digest(gbr),
                comparison=before['layers'][layer]['status'])
            saved=scale(unary_union(pours[layer]),xfact=1,yfact=-1,origin=(0,0))
            try:
                cam=artwork(gbr,ground)
                delta=cam.symmetric_difference(saved)
                row.update(saved_mm2=saved.area,cam_mm2=cam.area,delta_mm2=delta.area)
            except ValueError as error:
                row['unknown']=str(error)
            print(num,layer,row.get('delta_mm2','UNKNOWN'),row['comparison'],file=sys.stderr,flush=True)
    return rows


if __name__=='__main__':
    print(json.dumps(verify(Path(sys.argv[1])),indent=2))
