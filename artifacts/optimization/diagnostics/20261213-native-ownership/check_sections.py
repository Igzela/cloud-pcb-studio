"""Intersect long probe lines with independent saved GND polygons and drilled Gerbers."""
import sys,json
from pathlib import Path
from shapely.geometry import Point,LineString
from shapely.ops import unary_union
from shapely import get_parts
from shapely.affinity import scale
from kiutils.board import Board
from cloud_pcb.verify_gate.reference_pours import _collect_fills
from planes import plane,digest


def section(geom,a,b):
    mid=Point((a[0]+b[0])/2,(a[1]+b[1])/2)
    probe=scale(LineString([a,b]),xfact=10,yfact=10,origin=mid)
    parts=[g for g in get_parts(geom.intersection(probe)) if g.distance(mid)<1e-8]
    if len(parts)!=1 or parts[0].length>=probe.length-1e-8:
        return None
    return parts[0].length


root,file=map(Path,sys.argv[1:])
rows=[]
for num,board in json.loads(file.read_text()).items():
    for name,row in board.items():
        side,stage=name.split('-')
        layer,ext={'F.Cu':('In1.Cu','g1'),'B.Cu':('In2.Cu','g2')}[side]
        for signal,hits in row['sections'].items():
            for h in hits:
                folder=root/f'test{num}'
                path,=(folder/stage).glob('*.'+ext)
                assert digest(path)==row['sha256']
                pcb=Board.from_file(str(folder/(stage+'.kicad_pcb')))
                ground,={z.netName for z in pcb.zones if z.filledPolygons and z.netName.endswith('GND')}
                pieces,issues,bad=_collect_fills(pcb,ground,read_bridges=True)
                assert not bad and not issues.get(layer)
                holes=[(t=='PTH',folder/stage/f'{stage}-{t}.drl') for t in ('PTH','NPTH')]
                drilled,contact,_=plane(path,holes,ground)
                a,b=h['section_board_mm']
                saved=section(unary_union(pieces[layer]),a,b)
                pts=[(x,-y) for x,y in (a,b)]
                actual=section(drilled,*pts)
                anchored=section(contact,*pts)
                rows.append(dict(case=num,stage=stage,layer=layer,signal=signal,saved_mm=saved,
                                 drilled_mm=actual,contact_mm=anchored,reported_mm=h['width_mm']))
                assert abs(actual-h['width_mm'])<1e-8
print(json.dumps(rows,indent=2))
