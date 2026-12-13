"""Experimental split of disconnected same-zone outlines, retaining every saved fragment."""
from copy import deepcopy
from pathlib import Path
import sys
import uuid
import re
from shapely.geometry import Polygon
from shapely.ops import unary_union
from kiutils.board import Board
from kiutils.items.common import Coordinate
from kiutils.items.zones import ZonePolygon


def polygon(obj):
    p=Polygon([(a.X,a.Y) for a in obj.coordinates])
    if not p.is_valid or p.is_empty:
        raise ValueError('invalid contour')
    return p


def split(zone, holes):
    if (len(zone.layers)!=1 or not re.fullmatch(r'(F|B|In[1-9][0-9]*)\.Cu',zone.layers[0])
            or any(f.layer!=zone.layers[0] for f in zone.filledPolygons)):
        raise ValueError('expected one explicit matching copper layer')
    outlines=list(map(polygon,zone.polygons))
    if len(outlines)<2 or any(a.intersects(b) for i,a in enumerate(outlines) for b in outlines[:i]):
        raise ValueError('require disjoint exteriors')
    pieces=list(map(polygon,zone.filledPolygons))
    groups=[[] for _ in outlines]
    for f,g in zip(zone.filledPolygons,pieces,strict=True):
        matches=[i for i,p in enumerate(outlines) if p.buffer(1e-8).covers(g)]
        if len(matches)!=1:
            raise ValueError('unassigned or ambiguous fragment')
        groups[matches[0]].append(f)
    result=[]
    for i,group in enumerate(groups):
        union=unary_union(list(map(polygon,group)))
        if union.geom_type!='Polygon' or union.is_empty:
            raise ValueError('disconnected fill')
        part=deepcopy(zone)
        key = (zone.tstamp, zone.name, zone.net, zone.layers[0], outlines[i].normalize().wkb_hex)
        part.tstamp=str(uuid.uuid5(uuid.NAMESPACE_URL,repr(key)))
        part.polygons=[deepcopy(zone.polygons[i])]
        if holes:
            for ring in union.interiors:
                part.polygons.append(ZonePolygon(coordinates=[Coordinate(X=x,Y=y) for x,y in ring.coords]))
        part.filledPolygons=deepcopy(group)
        result.append(part)
    return result


if __name__=='__main__':
    root=Path(sys.argv[1])
    source=root/'test11/input.kicad_pcb'
    raw=source.read_text()
    zones=Board.from_file(str(source)).zones
    zone,=[z for z in zones if len(z.polygons)>1 and z.filledPolygons]
    start=raw.index('  (zone ',raw.rindex('\n  (zone ',0,raw.index(f'(name "{zone.name}")')))
    stop=raw.index('\n  )',start)+4
    for arm,holes in [('separate',False),('holes',True)]:
        parts=split(zone,holes)
        replacement=''.join(p.to_sexpr() for p in parts)
        out=root/(arm+'.kicad_pcb')
        out.write_text(raw[:start]+replacement+raw[stop:])
        assert len(Board.from_file(str(out)).zones)==len(zones)+len(parts)-1
