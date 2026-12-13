"""Separate lack of via space from sampling failure using continuous offsets."""
import json
import sys
from pathlib import Path
from shapely import get_parts, maximum_inscribed_circle
from shapely.geometry import Point
from stitch_plan import drills, digest, plane, artwork, obstacles
from stitch_anchor import require


def spaces(island, anchor, fixed, radius, gap, q):
    inset = island.buffer(-radius,quad_segs=q)
    common = inset.intersection(anchor.buffer(-radius,quad_segs=q))
    available = common.difference(fixed.buffer(radius+gap,quad_segs=q))
    return dict(inset=inset.area, common=common.area, available=available.area)


def measure(root, retained, neck):
    plan=json.loads((root/'plan.json').read_text())
    ground=plan['ground']
    cam,=retained.glob('*.g2')
    require(digest(cam)==plan['retained'],'wrong retained export')
    p=Point(*[v*s for v,s in zip(json.loads(neck.read_text())['probe'],(1,-1))])
    island,=[g for g in get_parts(artwork(cam,drills(retained,'filled'),ground)[3]) if g.contains(p)]
    require(abs(island.area-plan['target'])<1e-9,'target mismatch')
    folder=root/'control/cam'
    g1,=folder.glob('*.g1')
    anchor=plane(g1,drills(folder,'filled'),ground)[1]
    fixed=obstacles(folder,ground)
    return dict(plan=digest(root/'plan.json'), neck=digest(neck), radius=plan['size']/2,
                inscribed_radius=maximum_inscribed_circle(island,tolerance=.0001).length,
                offsets={q:spaces(island,anchor,fixed,plan['size']/2,plan['clearance'],q)
                         for q in (16,64)})


if __name__=='__main__':
    print(json.dumps(measure(*map(Path,sys.argv[1:])),indent=2))
