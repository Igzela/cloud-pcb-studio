"""Cross-check one new ground barrel in exported four-layer copper and drill files."""
from collections import Counter
from pathlib import Path
import json
import math
import sys

from gerbonara.apertures import CircleAperture
from gerbonara.graphic_objects import Flash, Line
from shapely import get_parts
from shapely.geometry import Point
from island import read, digest, GerberFile
from planes import contact_copper, read_fabrication_drill_file


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def drills(folder):
    return [(group == 'PTH', folder/f'filled-{group}.drl') for group in ('PTH','NPTH')]


def hits(plated, path):
    label = 'Plated,1,4,PTH' if plated else 'NonPlated,1,4,NPTH'
    require([s for s in path.read_text().splitlines() if 'TF.FileFunction' in s] ==
            ['; #@! TF.FileFunction,'+label], 'unsupported drill group')
    counts = Counter()
    for o in read_fabrication_drill_file(path).objects:
        require(type(o) in (Flash,Line) and str(o.unit)=='mm','unsupported drill object')
        a,b = ((o.x,o.y),)*2 if type(o)==Flash else ((o.x1,o.y1),(o.x2,o.y2))
        counts[type(o).__name__,o.aperture.diameter,*sorted((a,b))] += 1
    return counts


def pads(path, ground):
    rows = {}
    for obj in GerberFile.open(path).objects:
        if type(obj)!=Flash or obj.attrs.get('.N')!=(ground,):
            continue
        ap = obj.aperture
        if type(ap)!=CircleAperture or ap.hole_dia:
            continue
        require(obj.polarity_dark and str(obj.unit)=='mm' and str(ap.unit)=='mm','invalid land')
        key = obj.x,obj.y
        require(key not in rows,'duplicate ground flash')
        rows[key] = (ap.diameter,dict(ap.attrs).get('.AperFunction'))
    return rows


def check(control, trial, x, y, ground):
    added_at = (x,-y)
    records = [dict(hashes={}) for _ in range(2)]
    groups = []
    for row,folder in zip(records,(control,trial)):
        groups.append([hits(plated,path) for plated,path in drills(folder)])
        row['hashes'] = {p.name:digest(p) for _,p in drills(folder)}
    (old,npth),(new,new_npth) = groups
    require(npth==new_npth and not old-new and (new-old).total()==1,'expected one extra PTH only')
    kind,diameter,hit,end = next(iter(new-old))
    require(kind=='Flash' and diameter>0 and hit==end,'extra hit is not a round PTH')
    require(all(abs(a-b)<=.00050001 for a,b in zip(hit,added_at)),'unexpected extra hole position')
    require(not any(hit in k[2:] for k in old+npth),'hole already present')
    evidence = dict(control=records[0],trial=records[1],ground=ground,
                    hit_mm=[hit[0],-hit[1]],diameter_mm=diameter)
    land = None
    for layer in (1,2):
        filename = f'filled-In{layer}_Cu.g{layer}'
        path = trial/filename
        records[0]['hashes'][filename] = digest(control/filename)
        records[1]['hashes'][filename] = digest(path)
        prior,after = [pads(folder/filename,ground) for folder in (control,trial)]
        require(added_at not in prior and added_at in after,'missing or pre-existing new ground pad')
        size,role = after[added_at]
        require(role==('ViaPad',) and (land is None or size==land),'unexpected via land')
        land = size
        regions,full = read(path)
        copper = full[ground]
        drilled,_,_ = contact_copper(copper,drills(trial))
        def contact(p, d, region):
            center = Point(p)
            hole = center.buffer(d/2,quad_segs=32)
            return (copper.contains(center) and copper.boundary.distance(center)>d/2
                    and region.intersection(hole.boundary).length>=hole.length-1e-7)
        require(size/2 > diameter/2+math.dist(hit,added_at),'no annular margin')
        touching = [p for p in get_parts(drilled) if p.distance(Point(hit))<=diameter/2+1e-7
                    and contact(hit,diameter,p)]
        require(len(touching)==1,'new barrel lacks complete perimeter contact')
        part = touching[0]
        row = evidence[f'In{layer}.Cu'] = dict(component_mm2=part.area,land_mm=size)
        if layer==1:
            witnesses=[]
            for k,count in old.items():
                kind,d,point,_ = k
                if kind!='Flash' or count!=1 or point not in prior or prior[point]!=after.get(point):
                    continue
                if after[point][0]>d and contact(point,d,part):
                    witnesses.append([point[0],-point[1]])
            row['other_ground_hits_mm'] = sorted(witnesses)
            require(witnesses,'no existing ground hit on In1 component')
        else:
            guard = Point(added_at).buffer(size/2+.001,quad_segs=64)
            reach = part.intersection(regions[ground]).difference(guard)
            row['pour_outside_land_mm2'] = reach.area
            require(reach.area>1e-6,'In2 component has no ground pour beyond via land')
    return evidence


if __name__=='__main__':
    control,trial,x,y,ground=sys.argv[1:]
    try:
        report = check(Path(control),Path(trial),float(x),float(y),ground)
    except Exception as exc:
        print(json.dumps(dict(status='UNKNOWN',error=f'{type(exc).__name__}: {exc}')))
        raise SystemExit(2)
    print(json.dumps(dict(status='WITNESSED',**report),indent=2,allow_nan=False))
