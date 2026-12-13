"""Compare saved KiCad ground contours with independently polygonized Gerber regions."""
from pathlib import Path
import json
import sys
from shapely.affinity import scale
from shapely.ops import unary_union
from kiutils.board import Board
from cloud_pcb.verify_gate.reference_pours import _collect_fills
from island import read,digest

root=Path(sys.argv[1])
rows={}
for folder in sorted((root/'planes').iterdir()):
    name,stage=folder.name.rsplit('-',1)
    path=root/name/(stage+'.kicad_pcb')
    board=Board.from_file(str(path))
    _,prior,_=_collect_fills(board,'GND')
    saved,issues,bad=_collect_fills(board,'GND',read_bridges=True)
    assert not bad
    for layer,ext in [('In1.Cu','g1'),('In2.Cu','g2')]:
        gbr,=folder.glob('*.'+ext)
        key=folder.name+'-'+layer
        row=rows[key]=dict(board=digest(path),gerber=digest(gbr),previous_issues=len(prior.get(layer,[])))
        if issues.get(layer):
            row['unknown']=issues[layer]
        else:
            region=read(gbr)[0]['GND']
            actual=scale(unary_union(saved[layer]),xfact=1,yfact=-1,origin=(0,0))
            row.update(saved_mm2=actual.area,cam_mm2=region.area,delta_mm2=actual.symmetric_difference(region).area)
        print(key,row.get('delta_mm2','UNKNOWN'),file=sys.stderr)
for i in (1,2,3,4,5,10,11):
    pcb=Board.from_file(str(root/f'test{i}/refilled.kicad_pcb'))
    row=rows[f'case{i}']={}
    ground,={z.netName for z in pcb.zones if z.filledPolygons and z.netName.endswith("GND")}
    row["net"]=ground
    for flag in (False,True):
        pieces,issues,bad=_collect_fills(pcb,ground,read_bridges=flag)
        assert not bad
        row['new' if flag else 'old']=sorted(k for k in pieces if not issues.get(k))
    print(i,row,file=sys.stderr)
print(json.dumps(rows,indent=2))
