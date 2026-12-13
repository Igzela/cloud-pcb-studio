"""Case-independent screen of outer trace corridors over adjacent ground on four-layer exports."""
from pathlib import Path
import sys
import json
from shapely import get_parts
from shapely.geometry import LineString,Point
from shapely.ops import unary_union
from gerbonara.graphic_objects import Flash,Line
from kiutils.board import Board
from kiutils.items.brditems import Segment,Via
from cloud_pcb.verify_gate.fabrication_drills import read_fabrication_drill_file
from island import read,digest
from ownership import compare,inventory


def traces(pcb,spec):
    board=Board.from_file(str(pcb))
    if [l.name for l in board.layers if l.name.endswith('.Cu')]!=['F.Cu','In1.Cu','In2.Cu','B.Cu']:
        raise ValueError('requires four ordered copper layers')
    nets={n.number:n.name for n in board.nets}
    paths={}
    for pair in spec['design_requirements']['differential_pairs']:
        for name in (pair['pos_net'],pair['neg_net']):
            parts={'F.Cu':[],'B.Cu':[]}
            for t in board.traceItems:
                if nets[t.net]!=name or isinstance(t,Via):
                    continue
                if not isinstance(t,Segment) or t.layer not in parts:
                    raise ValueError('unsupported pair geometry')
                line=LineString([(p.X,-p.Y) for p in (t.start,t.end)])
                parts[t.layer].append(line.buffer(t.width/2,quad_segs=32))
            if not any(parts.values()):
                raise ValueError('missing pair member')
            paths[name]={layer:unary_union(gs) for layer,gs in parts.items() if gs}
    if not paths:
        raise ValueError('no pairs')
    return paths


def plane(path,drills,ground="GND"):
    _,full=read(path)
    return contact_copper(full[ground],drills)


def contact_copper(cu,drills):
    holes=[]
    lands=[]
    for plated,f in drills:
        for o in read_fabrication_drill_file(f).objects:
            if type(o) not in (Flash,Line) or str(o.unit)!='mm':
                raise ValueError('expected metric hits or straight slots')
            p=Point(o.x,o.y) if type(o)==Flash else LineString([(o.x1,o.y1),(o.x2,o.y2)])
            radius=o.aperture.diameter/2
            holes.append(p.buffer(radius,quad_segs=32))
            if plated and cu.contains(p) and cu.boundary.distance(p)>radius:
                lands.append(p.buffer(radius,quad_segs=32))
    drilled=cu.difference(unary_union(holes))
    boundaries=unary_union([g.boundary for g in lands])
    anchored=[part for part in get_parts(drilled) if part.intersection(boundaries).length>1e-6]
    return drilled,unary_union(anchored),len(lands)


def delta(old,new,mask):
    a,b=old.intersection(mask),new.intersection(mask)
    return dict(area=mask.area,before=a.area,after=b.area,lost=a.difference(b).area,gained=b.difference(a).area)


def measure(root,spec):
    source=root/'test11/input.kicad_pcb'
    pairs=traces(source,spec)
    original=inventory(source)
    baseline={}
    results={}
    for arm in ('test11-input','test11-refilled','separate-priority1-refilled','separate-priority2-refilled',
                'holes-priority1-refilled','holes-priority2-refilled'):
        name,stage=arm.rsplit('-',1)
        pcb=root/name/(stage+'.kicad_pcb')
        if compare(original,inventory(pcb))['status']!='MATCH':
            raise ValueError('trace changes prevent same-path comparison')
        folder=root/'planes'/arm
        drills=[(p,folder/f'{stage}-{s}.drl') for p,s in [(True,'PTH'),(False,'NPTH')]]
        row=results[arm]=dict(board=digest(pcb),drills=[digest(p) for _,p in drills],layers={})
        for side,ext in [('F.Cu','g1'),('B.Cu','g2')]:
            path,=folder.glob('*.'+ext)
            copper,contact,count=plane(path,drills)
            entry=row['layers'][side]=dict(sha256=digest(path),plated_contacts=count,
                copper_mm2=copper.area,without_contact_mm2=copper.difference(contact).area)
            for label,geom in [('all',copper),('contact',contact)]:
                ref=baseline.setdefault((side,label),geom)
                entry[label]={net:delta(ref,geom,masks[side]) for net,masks in pairs.items() if side in masks}
            print(arm,side,count,round(entry['without_contact_mm2'],5),
                  [round(sum(x[k] for x in entry['contact'].values()),6) for k in ('lost','gained')],file=sys.stderr)
    return results


if __name__=='__main__':
    print(json.dumps(measure(Path(sys.argv[1]),json.loads(Path(sys.argv[2]).read_text())),indent=2))
