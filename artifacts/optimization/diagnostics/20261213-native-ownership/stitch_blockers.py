"""Attribute exclusion within the island using fixed copper strokes and drills only."""
from collections import defaultdict
from itertools import combinations
import json
import sys
from pathlib import Path

from shapely.geometry import Point, LineString
from shapely.ops import unary_union
from shapely import get_parts
from gerbonara.apertures import CircleAperture
from gerbonara.graphic_objects import Flash, Line
from stitch_plan import drills, artwork, digest, GerberFile, read_fabrication_drill_file
from stitch_binding import manifest
from stitch_anchor import require


def axis(obj):
    require(str(obj.unit)=='mm', 'unit')
    if type(obj)==Flash:
        return Point(obj.x,obj.y)
    if type(obj)==Line:
        return LineString([(obj.x1,obj.y1),(obj.x2,obj.y2)])
    raise ValueError('unsupported object')


def constraints(folder, ground, target, rules, radius):
    gap=max(rules['gap'],rules['hole_clearance']-(radius-rules['drill']/2))
    drill_gap=max(radius+rules['hole_clearance'],rules['drill']/2+rules['hole_to_hole'])
    groups=defaultdict(list)
    for ext in ('gtl','g1','g2','gbl'):
        path,=folder.glob('*.'+ext)
        for obj in GerberFile.open(path).objects:
            if type(obj) not in (Flash,Line) or type(obj.aperture)!=CircleAperture:
                continue
            net,=obj.attrs['.N']
            if not net or net==ground or not obj.polarity_dark or obj.aperture.hole_dia:
                continue
            stroke=axis(obj)
            limit=radius+gap+obj.aperture.diameter/2-0.001
            if stroke.distance(target)<limit:
                groups[(ext,net)].append((stroke,limit))
    for _,path in drills(folder,'filled'):
        for obj in read_fabrication_drill_file(path).objects:
            stroke=axis(obj)
            limit=drill_gap+obj.aperture.diameter/2-0.001
            if stroke.distance(target)<limit:
                groups[('drill',path.name)].append((stroke,limit))
    return groups


def analyze(target, groups, q):
    # Inscribed buffers and omitted non-circular pads make this a subset of exclusions.
    masks={key:unary_union([line.buffer(r,quad_segs=q) for line,r in values])
           for key,values in groups.items()}
    def uncovered(keys):
        return target.difference(unary_union([masks[k] for k in keys])).area
    least=None
    for i in range(1,min(4,len(masks))+1):
        for keys in combinations(sorted(masks),i):
            if unary_union([masks[k] for k in keys]).covers(target):
                least=keys
                break
        if least:
            break
    contributors=[]
    for k in sorted(masks):
        region=target.difference(unary_union([masks[j] for j in sorted(masks) if j!=k]))
        if region.is_empty:
            continue
        for i,(line,r) in enumerate(groups[k]):
            others=unary_union([geom.buffer(limit,quad_segs=q)
                                for j,(geom,limit) in enumerate(groups[k]) if i!=j])
            unique=region.difference(others).intersection(masks[k]).area
            contributors.append(dict(group=k,axis_mm=list(line.coords),radius_mm=r,unique_area=unique))
    return dict(contributors=contributors,uncovered=uncovered(masks), covering_subset=least,
                groups=[dict(group=k,count=len(groups[k]),excluded=masks[k].intersection(target).area,
                             remaining_without=uncovered(sorted(set(masks)-{k}))) for k in sorted(masks)])


def report(root,retained,neck):
    plan=json.loads((root/'plan.json').read_text())
    folder=root/'control/cam'
    require(manifest(folder)==plan['control_files'],'wrong control')
    x,y=json.loads(neck.read_text())['probe']
    keep,=retained.glob('*.g2')
    require(digest(keep)==plan['retained'],'wrong retained export')
    anonymous=artwork(keep,drills(retained,'filled'),plan['ground'])[3]
    target,=[p for p in get_parts(anonymous) if p.contains(Point(x,-y))]
    require(abs(target.area-plan['target'])<1e-9,'target mismatch')
    rules=plan['limits']
    profile=root/'control/filled.kicad_pro'
    require(digest(profile)==rules['project'],'wrong project')
    minimum=json.loads(profile.read_text())['board']['design_settings']['rules']
    floor=max(minimum['min_via_diameter'],rules['drill']+2*minimum['min_via_annular_width'])
    result={}
    for size in (rules['size'],floor):
        groups=constraints(folder,plan['ground'],target,rules,size/2)
        result[size]={q:analyze(target,groups,q) for q in (16,64)}
    return dict(inset_mm=0.001,neck=digest(neck),source=digest(root/'plan.json'),target=target.area,screens=result)


if __name__=='__main__':
    print(json.dumps(report(*map(Path,sys.argv[1:])),indent=2))
