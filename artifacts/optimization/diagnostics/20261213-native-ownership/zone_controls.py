"""Synthetic split-zone controls. Pass the directory containing split.py as argv[1]."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import sys

from kiutils.items.common import Coordinate, Position
from kiutils.items.zones import FilledPolygon, Zone, ZonePolygon
from kiutils.utils.sexpr import parse_sexp
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

sys.path.insert(0, str(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent))
from split import split


def geom(obj):
    return Polygon([(p.X, p.Y) for p in obj.coordinates])


def zone(outlines, fills):
    return Zone(net=1, netName='VCC', layers=['In2.Cu'], name='power', priority=2,
                tstamp='6f1df95d-4919-46e0-ae5a-c3e63e5c672a',
                polygons=[ZonePolygon(coordinates=[Coordinate(X=x, Y=y) for x,y in p.exterior.coords])
                          for p in outlines],
                filledPolygons=[FilledPolygon(layer='In2.Cu',
                                 coordinates=[Position(X=x, Y=y) for x,y in p.exterior.coords])
                                for p in fills])


def inventory(zones):
    return Counter((p.layer, p.island, geom(p).normalize().wkb_hex)
                   for z in zones for p in z.filledPolygons)


a, b, c = box(0,0,10,6), box(12,0,18,6), box(20,1,22,3)
holes = [box(1,1,3,5), box(5,1,9,5)]
ring = [box(0,0,10,1), box(0,5,10,6), box(0,1,1,5), box(3,1,5,5), box(9,1,10,5)]
source = zone([c,a,b], [*ring,box(12,0,15,6),c,box(15,0,18,6)])
source.filledPolygons[6].island = True
initial = deepcopy(source)
results = dict(valid={}, rejected={}, probes={})
for restore in (False,True):
    parts = split(source,restore)
    assert source == initial and len(parts)==3
    assert len({p.tstamp for p in parts})==3
    assert [p.tstamp for p in parts]==[p.tstamp for p in split(source,restore)]
    saved = [Zone.from_sexpr(parse_sexp(p.to_sexpr())) for p in parts]
    assert inventory(saved)==inventory([source])
    assert [len(p.polygons)-1 for p in saved]==[0,2 if restore else 0,0]
    for p,outer in zip(saved,[c,a,b],strict=True):
        assert (p.net,p.netName,p.priority,p.layers)==(1,'VCC',2,['In2.Cu'])
        assert geom(p.polygons[0]).equals(outer)
        expected = outer.difference(unary_union(holes)) if outer==a else outer
        assert unary_union([geom(f) for f in p.filledPolygons]).equals(expected)
        boundary = outer.difference(unary_union([geom(o) for o in p.polygons[1:]]))
        assert boundary.equals(expected if restore else outer)
    results['valid']['with_holes' if restore else 'without_holes'] = dict(
        outlines=len(saved),fragments=sum(inventory(saved).values()),
        holes=sum(len(p.polygons)-1 for p in saved))

cases = {
    'single': zone([a],[a]),
    'nested': zone([a,holes[0]],[a]),
    'overlapping': zone([a,box(9,0,13,2)],[a]),
    'edge_touch': zone([a,box(10,0,12,4)],[a]),
    'point_touch': zone([a,box(10,6,12,8)],[a]),
    'straddling': zone([a,b],[a,b,box(9,1,13,2)]),
    'outside': zone([a,b],[a,b,c]),
    'one_nm_outside': zone([a,b],[box(0,0,10.000001,6),b]),
    'empty_group': zone([a,b],[a]),
    'disconnected': zone([a,b],[box(0,0,1,1),box(2,0,3,1),b]),
    'point_touch_fragments': zone([a,b],[box(0,0,1,1),box(1,1,2,2),b]),
    'invalid_outline': zone([Polygon([(0,0),(2,2),(0,2),(2,0)]),b],[a,b]),
    'invalid_fill': zone([a,b],[Polygon([(0,0),(2,2),(0,2),(2,0)]),b]),
}
for label,invalid in cases.items():
    for restore in (False,True):
        try:
            split(invalid,restore)
        except ValueError as exc:
            results['rejected'].setdefault(label,[]).append(str(exc))
        else:
            raise AssertionError(f'{label}: unexpectedly accepted (holes={restore})')

# Explicit findings are separate from the passing controls.
wrong = zone([a,b],[a,b])
wrong.filledPolygons[0].layer = 'F.Cu'
mixed = deepcopy(source)
mixed.layers.append('F.Cu')
mixed.filledPolygons[0].layer = 'F.Cu'
for label,probe in [('wrong_layer',wrong), ('mixed_layer_union',mixed)]:
    try:
        parts = split(probe,True)
    except ValueError as exc:
        results['probes'][label] = dict(status='REJECTED',reason=str(exc))
    else:
        results['probes'][label] = dict(status='UNSAFE_ACCEPT',holes=sum(len(p.polygons)-1 for p in parts))

other = zone([box(30,0,31,1),box(32,0,33,1)],[box(30,0,31,1),box(32,0,33,1)])
other.tstamp = 'b4ea4d37-ef1b-4437-ac0b-9cbe73b1a4e3'
ids = [z.tstamp for src in (source,other) for z in split(src,True)]
results['probes']['duplicate_child_ids'] = len(ids)-len(set(ids))
assert len(ids)==len(set(ids))
assert all(results["probes"][key]["status"]=="REJECTED" for key in ("wrong_layer","mixed_layer_union"))
for layer in ("*.Cu","F&B.Cu","F.Mask"):
    invalid=deepcopy(source)
    invalid.layers=[layer]
    for f in invalid.filledPolygons:
        f.layer=layer
    try:
        split(invalid,False)
    except ValueError:
        continue
    raise AssertionError(layer)
for item in (source,other):
    item.tstamp=None
assert len({p.tstamp for item in (source,other) for p in split(item,True)})==5
print(json.dumps(results,indent=2,sort_keys=True))
