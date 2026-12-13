"""Optimistic reachability for a single In2 lead to a new through via."""
import json
import sys
from pathlib import Path

from shapely import get_parts
from shapely.ops import unary_union

from stitch_anchor import require
from stitch_blockers import constraints
from stitch_edges import outline
from stitch_motion import inputs
from stitch_plan import digest, artwork, drills


def reach(material, island, via_free, blocked, width, radius, existing):
    # Use distances instead of buffering the island or component outwards.
    free = material.difference(blocked)
    parts = [p for p in get_parts(free) if p.distance(island) <= width/2]
    component = unary_union(parts)
    row = dict(components=len(parts), reachable_mm2=component.area,
               center_area_mm2=component.intersection(via_free).area)
    if parts and not existing.is_empty:
        row["existing_gap_mm"] = component.distance(existing)
        row["existing_separated"] = row["existing_gap_mm"] > width/2+1e-8
    if not parts or via_free.is_empty:
        return dict(row, status='NO_REGION')
    distance = component.distance(via_free)
    return dict(row, distance_mm=distance, status=(
        'SEPARATED' if distance > radius+width/2+1e-8 else 'UNRESOLVED'))


def trial(root, retained, neck, isolation):
    plan, island, folder = inputs(root, retained, neck)
    profile = root/'control/filled.kicad_pro'
    rules = plan['limits']
    require(digest(profile)==rules['project'], 'wrong project')
    width = json.loads(profile.read_text())['net_settings']['classes'][0]['track_width']
    require(type(width) in (int,float) and 0 < width < 10, 'unsupported track width')
    radius = rules['size']/2
    require(digest(isolation)==plan["isolation"], "wrong isolation")
    files = json.loads(isolation.read_text())["results"]["base"]["arms"]["remove"]["files"]
    pcb = root/"control/filled.kicad_pcb"
    require(digest(pcb)==files[pcb.name], "wrong board")
    copper, = folder.glob("*.g2")
    existing = artwork(copper, drills(folder, "filled"), plan["ground"])[1]
    material = outline(pcb)
    require(abs(material.area-plan['outline_area']) < 1e-8, 'outline mismatch')
    groups = constraints(folder, plan['ground'], material, rules, radius)
    # Convert copper exclusions back to track spacing. Deliberately omit holes
    # for the lead, nonround pads, other pours, edge offsets and via anchor.
    gap = max(rules['gap'], rules['hole_clearance']-(radius-rules['drill']/2))
    offsets = {}
    for q in (16,64):
        vias = unary_union([line.buffer(r,quad_segs=q) for group in groups.values()
                            for line,r in group])
        via_free = material.difference(vias)
        row = {}
        for w in (width, round(width*0.9, 6), round(width*0.8, 6), width/2):
            require(w/2 <= radius, 'lead wider than land')
            delta = radius+gap-(w/2+rules['gap'])
            blocked = unary_union([line.buffer(r-delta,quad_segs=q)
                                   for (ext,_), group in groups.items() if ext=='g2'
                                   for line,r in group])
            row[w] = reach(material, island, via_free, blocked, w, radius, existing)
        offsets[q] = row
    return dict(plan=digest(root/'plan.json'), neck=digest(neck), width=width,
                gap=rules['gap'], diameter=2*radius, offsets=offsets)


if __name__ == '__main__':
    print(json.dumps(trial(*map(Path,sys.argv[1:])), indent=2, allow_nan=False))
