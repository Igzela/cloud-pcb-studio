"""Counterfactual area bounds only. Never emit a via or change the selected dimensions."""
import json
import sys
from pathlib import Path
from shapely import get_parts
from shapely.geometry import Point
from stitch_plan import drills, digest, plane, artwork, obstacles, outline
from stitch_anchor import require
from stitch_binding import manifest


def assess(root, retained, neck):
    plan = json.loads((root/'plan.json').read_text())
    limits = plan['limits']
    control = root/'control'
    folder = control/'cam'
    require(manifest(folder)==plan['control_files'], 'control changed')
    config = control/'filled.kicad_pro'
    require(digest(config)==limits['project'], 'profile changed')
    design = json.loads(config.read_text())['board']['design_settings']['rules']
    minimum = max(design['min_via_diameter'], limits['drill']+2*design['min_via_annular_width'])
    x,y = json.loads(neck.read_text())['probe']
    keep, = retained.glob('*.g2')
    require(digest(keep)==plan['retained'],'retained export changed')
    anonymous=artwork(keep,drills(retained,'filled'),plan['ground'])[3]
    island,=[p for p in get_parts(anonymous) if p.contains(Point(x,-y))]
    require(abs(island.area-plan['target'])<1e-9, 'target not found')
    cam, = folder.glob('*.g1')
    anchor=plane(cam,drills(folder,'filled'),plan['ground'])[1]
    blocked=obstacles(folder,plan['ground'])
    material=outline(control/'filled.kicad_pcb')
    result={}
    for name,size in [('default',limits['size']),('floor',minimum)]:
        r=size/2
        distance=max(r+max(limits['gap'],limits['hole_clearance']),
                     limits['drill']/2+limits['hole_to_hole'])
        row=result[name]=dict(diameter=size,annular=(size-limits['drill'])/2,offsets={})
        for q in (16,64):
            clear=material.buffer(-r-limits['edge'],quad_segs=q).difference(blocked.buffer(distance,quad_segs=q))
            common=clear.intersection(anchor.buffer(-r,quad_segs=q))
            projected=common.intersection(island)
            full=common.intersection(island.buffer(-r,quad_segs=q))
            row['offsets'][q]=dict(center_only=projected.area,full_land=full.area,
                                  no_anchor=island.intersection(clear).area,
                                  no_obstacles=island.intersection(anchor.buffer(-r,quad_segs=q)).area)
    return dict(plan=digest(root/'plan.json'),neck=digest(neck),variants=result)


if __name__=='__main__':
    print(json.dumps(assess(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
