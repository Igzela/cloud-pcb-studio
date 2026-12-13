"""Locate reference loss from declared differential-pair segment projections."""
from pathlib import Path
import sys
import json
from shapely import get_parts
from shapely.geometry import box
from planes import traces,plane,delta
from island import read

root,spec=map(Path,sys.argv[1:])
masks=traces(root/'test11/input.kicad_pcb',json.loads(spec.read_text()))
checks={}
for side,ext in [('F.Cu','g1'),('B.Cu','g2')]:
    def load(arm):
        folder=root/'planes'/arm
        stage=arm.rsplit('-',1)[1]
        path,=folder.glob('*.'+ext)
        nominal,connected,_=plane(path,[(label=='PTH',folder/f'{stage}-{label}.drl') for label in ('PTH','NPTH')])
        return nominal,connected,read(path)[1]
    initial,contact,_=load('test11-input')
    new,anchored,artwork=load('holes-priority1-refilled')
    other=[g for n,g in artwork.items() if n!='GND']
    for net,projections in masks.items():
        if side not in projections:
            continue
        poly=projections[side]
        losses=contact.intersection(poly).difference(anchored)
        detached=initial.difference(contact).intersection(poly)
        row=checks[side+'/'+net]=dict(
            lost_contact_mm2=losses.area,initial_no_contact_mm2=detached.area,
            no_contact_removed_mm2=detached.difference(new).area,
            no_contact_over_other_pours_mm2=sum(detached.intersection(g).area for g in other),
            largest_losses=[])
        for part in sorted(get_parts(losses),key=lambda g:-g.area)[:3]:
            x,y,u,v=part.bounds
            row['largest_losses'].append(dict(area_mm2=part.area,bounds_board_mm=[x,-v,u,-y]))
        print(side,net,[round(v,6) for v in list(row.values())[:4]],file=sys.stderr)
# Equal-area shifts must not cancel.
assert delta(box(0,0,2,1),box(1,0,3,1),box(0,0,3,1))==dict(
    area=3,before=2,after=2,lost=1,gained=1)
print(json.dumps(checks,indent=2))
