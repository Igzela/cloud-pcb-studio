"""Compare layer-contact verdicts with additive, decomposed KiCad aperture artwork."""
from pathlib import Path
import sys
import json
from gerbonara import graphic_primitives as gp
from shapely.geometry import LineString, Point, Polygon, box
from shapely.affinity import rotate
from shapely.ops import unary_union
from corner_cam import Flash, GerberFile, Line, Board, digest, require, differential_paths


def area(item, q):
    require(item.polarity_dark,'clear primitive')
    if isinstance(item,gp.Line):
        return LineString([(item.x1,item.y1),(item.x2,item.y2)]).buffer(item.width/2,quad_segs=q)
    if isinstance(item,gp.Circle):
        return Point(item.x,item.y).buffer(item.r,quad_segs=q)
    if isinstance(item,gp.ArcPoly) and not any(item.arc_centers):
        return Polygon(item.outline)
    if isinstance(item,gp.Rectangle):
        rect=box(item.x-item.w/2,item.y-item.h/2,item.x+item.w/2,item.y+item.h/2)
        return rotate(rect,item.rotation,origin=(item.x,item.y),use_radians=True)
    raise ValueError('unsupported aperture primitive')


def compare(folder):
    cam,=folder.glob('*.gbl')
    path=folder/'corner.kicad_pcb'
    spec=dict(nets={'P':[['A','1'],['B','1']], 'N':[['C','1'],['D','1']]},
              design_requirements=dict(differential_pairs=[dict(pos_net='P',neg_net='N',max_skew_mm=.1)]))
    row=differential_paths.measure_differential_paths(Board.from_file(str(path)),spec)['pairs'][0]
    objects=GerberFile.open(cam).objects
    require(all(o.polarity_dark and str(o.unit)=='mm' for o in objects),'ambiguous units or polarity')
    pad,=[o for o in objects if type(o)==Flash and o.attrs.get('.P',())[:2]==('A','1')]
    line,=[o for o in objects if type(o)==Line]
    require(pad.attrs['.N']==line.attrs['.N']==('P',),'net mismatch')
    measurements={}
    for q in (32,128):
        land,trace=[unary_union([area(primitive,q) for primitive in obj.to_primitives()]) for obj in (pad,line)]
        overlap=land.intersection(trace).area
        gap=land.distance(trace)
        require(overlap>1e-7 or gap>1e-4,'inconclusive boundary')
        require(row['status']==('UNKNOWN' if overlap>0 else 'PASS'),'unexpected classification')
        measurements[q]=dict(overlap_mm2=overlap,gap_mm=gap)
    return dict(board=digest(path),cam=digest(cam),status=row['status'],measurements=measurements)


if __name__=='__main__':
    folders=sorted(Path(sys.argv[1]).iterdir())
    require(len(folders)==4,'missing cases')
    print(json.dumps({f.name:compare(f) for f in folders},indent=2))
