"""Check whether the conflicting flashed lands persist after nominal round drilling."""
from pathlib import Path
from math import pi,hypot
import json
import sys
from shapely.geometry import Point
from gerbonara.graphic_objects import Flash
from gerbonara.apertures import CircleAperture
from cloud_pcb.verify_gate.fabrication_drills import read_fabrication_drill_file
from island import read,GerberFile,digest

root=Path(sys.argv[1])
cam,=root.glob('*.g2')
p,n=[root/('refilled-'+label+'.drl') for label in ('PTH','NPTH')]
holes=[(path==p,o) for path in (p,n) for o in read_fabrication_drill_file(path).objects]
assert all(type(o) is Flash and str(o.unit)=='mm' for _,o in holes)
regions,_=read(cam)
found=[]
for flash in GerberFile.open(cam).objects:
    if not isinstance(flash,Flash) or not isinstance(flash.aperture,CircleAperture):
        continue
    net,=flash.attrs['.N']
    center=Point(flash.x,flash.y)
    r=flash.aperture.diameter/2
    for other,g in regions.items():
        if net==other or not g.contains(center) or center.distance(g.boundary)<=r:
            continue
        hits=[(plated,o) for plated,o in holes if hypot(o.x-flash.x,o.y-flash.y)<r+o.aperture.diameter/2]
        (plated,drill),=hits
        h=drill.aperture.diameter/2
        assert plated and 0<h<r and (drill.x,drill.y)==(flash.x,flash.y)
        found.append(dict(center_mm=[flash.x,flash.y],net=net,opposing_region=other,
                          land_diameter_mm=2*r,drill_mm=2*h,nominal_ring_area_mm2=pi*(r*r-h*h)))
assert found
print(json.dumps(dict(sha256={f.name:digest(f) for f in (cam,p,n)},conflicts=found),indent=2))
