"""Separate lack of via space from sampling failure using continuous offsets."""
import json
import sys
from pathlib import Path
from shapely import get_parts, maximum_inscribed_circle
from shapely.geometry import Point
from stitch_plan import drills, digest, plane, artwork, obstacles
from stitch_anchor import require
from stitch_edges import outline
from stitch_binding import manifest


def spaces(island, anchor, fixed, material, rules, q):
    radius = rules["size"]/2
    inset = island.buffer(-radius,quad_segs=q)
    common = inset.intersection(anchor.buffer(-radius,quad_segs=q))
    inside = common.intersection(material.buffer(-rules["edge_radius"],quad_segs=q))
    available = inside.difference(fixed.buffer(rules["obstacle_radius"],quad_segs=q))
    return dict(inset=inset.area, common=common.area, inside=inside.area, available=available.area)


def measure(root, retained, neck):
    plan=json.loads((root/'plan.json').read_text())
    ground=plan['ground']
    cam,=retained.glob('*.g2')
    require(digest(cam)==plan['retained'],'wrong retained export')
    p=Point(*[v*s for v,s in zip(json.loads(neck.read_text())['probe'],(1,-1))])
    island,=[g for g in get_parts(artwork(cam,drills(retained,'filled'),ground)[3]) if g.contains(p)]
    require(abs(island.area-plan['target'])<1e-9,'target mismatch')
    folder=root/'control/cam'
    require(manifest(folder)==plan['control_files'],'stale control')
    material=outline(root/'control/filled.kicad_pcb')
    g1,=folder.glob('*.g1')
    anchor=plane(g1,drills(folder,'filled'),ground)[1]
    fixed=obstacles(folder,ground)
    return dict(plan=digest(root/'plan.json'), neck=digest(neck), radius=plan['size']/2,
                inscribed_radius=maximum_inscribed_circle(island,tolerance=.0001).length,
                offsets={q:spaces(island,anchor,fixed,material,plan['limits'],q)
                         for q in (16,64)})


if __name__=='__main__':
    print(json.dumps(measure(*map(Path,sys.argv[1:])),indent=2))
