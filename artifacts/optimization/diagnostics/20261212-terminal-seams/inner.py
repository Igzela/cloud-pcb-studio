"""Compare original and explicit paths across a partitioned internal plane."""
from pathlib import Path
from collections import Counter
from contained_path import search
from kiutils.board import Board
from cloud_pcb.verify_gate.reference_pours import _collect_fills
import json
import sys
from uuid import NAMESPACE_URL, uuid5

from shapely.geometry import LineString, box
from shapely.ops import unary_union
from terminals import (fixture,zone,run,cam_connected,_gerber_layer_union,
                       _check_kicad_drc_and_lvs,audit_fabrication_drill_files)


parts = [(1,1,9,9),(9,1,11,4),(9,6,11,9),(11,1,19,9)]
plane = unary_union([box(*part) for part in parts])


def coupon(points):
    raw = fixture([(1,19)],False).replace('(31 "B.Cu"', '(1 "In1.Cu" power) (2 "In2.Cu" power) (31 "B.Cu"')
    replacement = zone('In1.Cu',1,19,[])
    fills = ''
    for a,b,c,d in parts:
        fills += f'(filled_polygon (layer "In1.Cu") (pts (xy {a} {b})(xy {c} {b})(xy {c} {d})(xy {a} {d})))'
    # Preserve the central void in the zone definition and the saved copper.
    hole = '(polygon (pts (xy 9 4)(xy 9 6)(xy 11 6)(xy 11 4)))'
    raw = raw.replace(zone('F.Cu',1,19,[(1,19)]),replacement[:-1]+hole+fills+')')
    extra = ''
    for a,b in zip(points,points[1:]):
        stamp = uuid5(NAMESPACE_URL,str((a,b)))
        extra += f'''(segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width 0.2)
                      (layer "In1.Cu") (net 1) (tstamp {stamp}))'''
    return raw[:-1]+extra+')'


root = Path(sys.argv[1])
root.mkdir()
results = {}
for name,points in [('plain',[]),('straight',[(3,5),(17,5)]),
                    ('around',[(3,5),(5,3),(15,3),(17,5)]),
                    ('tangent',[(3,5),(4,4),(16,4),(17,5)]),('automatic',None)]:
    out = root/name
    out.mkdir()
    path = out/'board.kicad_pcb'
    if points is None:
        base = Board.from_file(str(root/'plain'/'board.kicad_pcb'))
        pieces,issues,invalid = _collect_fills(base,'GND')
        assert not issues and not invalid
        fill = unary_union(pieces['In1.Cu'])
        a,b = [(v.position.X,v.position.Y) for v in base.traceItems]
        points = search(fill,a,b,.2)
        assert points and search(fill.difference(box(9.99,0,10.01,10)),a,b,.2) is None
        narrow = fill.difference(box(9.99,0,10.01,8.85))
        assert narrow.geom_type=='Polygon' and search(narrow,a,b,.2) is None
    path.write_text(coupon(points))
    contained = plane.covers(LineString(points).buffer(.1)) if points else None
    runs = []
    for i in range(2):
        report = out/f'drc{i}.json'
        run('drc','--all-track-errors','--format','json','-o',report,path)
        native = json.loads(report.read_text())
        runs.append(dict(unconnected=len(native['unconnected_items']),
                         violations=Counter(v['type'] for v in native['violations'])))
    assert runs[0]==runs[1]
    run('export','gerbers','-l','F.Cu,In1.Cu,In2.Cu,B.Cu','-o',str(out)+'/',path)
    run('export','drill','--excellon-separate-th','-o',str(out)+'/',path)
    pth,npth = (out/('board-'+s+'.drl') for s in ('PTH','NPTH'))
    check = audit_fabrication_drill_files(path,pth,npth,y_flip_mm=0)
    assert check['passed'],check
    copper = {layer:_gerber_layer_union(next(out.glob(f'board-{layer}_Cu.g*')))[0]
              for layer in ('F','In1','In2','B')}
    if name=='plain':
        reference = copper
        assert abs(copper['In1'].area-140)<1e-6
    delta = {layer:round(g.symmetric_difference(reference[layer]).area,8) for layer,g in copper.items()}
    saved = _check_kicad_drc_and_lvs(path)
    assert not saved['lvs_opens'] and cam_connected(copper,pth)
    assert (not any(delta.values())) == (name in ('plain','around','automatic'))
    results[name] = dict(path=points,native=runs,delta_mm2=delta,contained=contained,drills=check['groups'],
                         cam_connected=True,lvs_opens=saved['lvs_opens'])
    print(name,runs[0],delta,contained,file=sys.stderr)
print(json.dumps(results,indent=2))
