"""Check hypothetical PTH endpoints against additive KiCad outer artwork and drill groups."""
import json
import math
from pathlib import Path
import sys

from gerbonara.apertures import CircleAperture, RectangleAperture, ObroundAperture
from gerbonara.graphic_objects import Flash, Line
from shapely.geometry import Point, LineString

from island import GerberFile, digest
from stitch_anchor import hits, require


def measure(folder, label, net, vertices):
    require(len(vertices)==2 and {v[0] for v in vertices}=={'F.Cu','B.Cu'}, 'unexpected layers')
    _,x,y=vertices[0]
    center=(x,-y)
    require(vertices[1][1:]==[x,y], 'different anchors')
    result=dict(pad=label,net=net,xy_mm=[x,y],layers={})
    for plated, suffix in [(True,'PTH'),(False,'NPTH')]:
        group=hits(plated,folder/f'board-{suffix}.drl')
        near=[(d,a) for (kind,d,a,b),count in group.items() for _ in range(count)
              if kind=='Flash' and math.dist(a,center)<=.00071]
        require(len(near)==int(plated), 'missing or ambiguous drill')
        if plated:
            diameter,point=near[0]
            result.update(drill_mm=diameter,offset_mm=math.dist(point,center))
        for (kind,d,a,b),count in group.items():
            if plated and kind=='Flash' and a==point:
                continue
            axis=Point(a) if kind=='Flash' else LineString([a,b])
            require(axis.distance(Point(point))>(diameter+d)/2,'intersecting drill')
    for side,ext in [('F','gtl'),('B','gbl')]:
        objects=GerberFile.open(folder/f'board-{side}_Cu.{ext}').objects
        require(all(o.polarity_dark and str(o.unit)=='mm' for o in objects),'unsupported artwork')
        named=[o for o in objects if type(o)==Flash and (o.x,o.y)==center]
        require(len(named)==1,'ambiguous pad')
        pad=named[0]
        require(pad.attrs.get('.N')==(net,) and '-'.join(pad.attrs.get('.P',())[:2])==label,
                'wrong pin or net')
        ap=pad.aperture
        require(type(ap) in (CircleAperture,RectangleAperture,ObroundAperture) and not ap.hole_dia
                and str(ap.unit)=='mm' and dict(ap.attrs).get('.AperFunction')==('ComponentPad',),
                'unsupported land')
        span=ap.diameter if type(ap)==CircleAperture else min(ap.w,ap.h)
        margin=(span-diameter)/2-math.dist(point,center)
        require(margin>0,'no annular margin')
        tracks=[o for o in objects if type(o)==Line and o.attrs.get('.N')==(net,)
                and center in ((o.x1,o.y1),(o.x2,o.y2))]
        require(tracks,'no same-net segment endpoint')
        result['layers'][side]=dict(min_span_mm=span,margin_lower_mm=margin,ends=len(tracks))
    return result


def run(base,root,replay,topology):
    data=json.loads(topology.read_text())
    require(data['source']==digest(replay),'wrong topology')
    source=json.loads(replay.read_text())
    results={}
    for case,nets in data['cases'].items():
        joins=[(label,name,vertices) for name,net in nets.items() for label,vertices in net['joins']]
        if not joins:
            continue
        folder=root/f'case{case}'
        board=base/f'case{case}/routed.kicad_pcb'
        require(digest(board)==source['cases'][case]['stages']['original']['board'],'wrong board')
        require(board.read_bytes().replace(b'(fill yes (mode solid)',b'(filled_areas_thickness no) (fill yes')
                ==(folder/'board.kicad_pcb').read_bytes(),'different scratch board')
        files={p.name:digest(p) for p in folder.glob('board*') if p.suffix in ('.kicad_pcb','.gtl','.gbl','.drl')}
        results[case]=dict(files=files,contacts=[measure(folder,*item) for item in joins])
    return dict(topology=digest(topology),cases=results)


if __name__=='__main__':
    print(json.dumps(run(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
