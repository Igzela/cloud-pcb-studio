"""Necessary motion for a stitch center on a fixed island, never a placement approval."""
import json
from pathlib import Path
import sys

from shapely import get_parts
from shapely.geometry import Point, LineString
from shapely.ops import unary_union

from stitch_anchor import require
from stitch_binding import manifest, normalized
from stitch_blockers import constraints
from stitch_plan import artwork, digest, drills


def certify(target, items, movable, delta, depth=16):
    """Cover each intersecting box by one convex capsule, without polygon buffers."""
    import numpy as np
    import shapely as sh
    cells = np.array([target.bounds])
    checked = 0
    for _ in range(depth+1):
        x, y, a, b = cells.T
        active = sh.intersects(target, sh.box(x, y, a, b))
        cells = cells[active]
        checked += len(cells)
        for i, (_, axis, radius) in enumerate(items):
            if not len(cells):
                break
            limit = radius - (delta if i in movable else 0)
            if limit <= 0:
                continue
            x, y, a, b = cells.T
            corners = sh.points(np.stack([x, x, a, a]), np.stack([y, b, y, b]))
            cells = cells[sh.distance(axis, corners).max(axis=0) >= limit-1e-9]
        if not len(cells):
            return checked
        if len(cells) > 20000:
            break
        x, y, a, b = cells.T
        u, v = (x+a)/2, (y+b)/2
        cells = np.vstack([np.column_stack(row) for row in
                           ((x,y,u,v), (x,v,u,b), (u,y,a,v), (u,v,a,b))])
    return None


def bound(target, groups, q, radius):
    # Every retained axis point must still be within delta of some new axis
    # point of at least the same width. Shrinking exclusions by delta gives
    # an optimistic necessary condition, independent of the direction chosen.
    items = [(key, line, r) for key, values in sorted(groups.items()) for line, r in values]
    masks = [line.buffer(r, quad_segs=q) for _, line, r in items]
    def screen(indices):
        fixed = unary_union([mask for i, mask in enumerate(masks) if i not in indices])
        free = target.difference(fixed)
        result = dict(fixed_cover=fixed.covers(target), residual_mm2=free.area,
                      movable_count=len(indices))
        if result['fixed_cover']:
            return result

        def covered(delta):
            inner = [line.buffer(r-delta, quad_segs=q)
                     for i, (_, line, r) in enumerate(items) if i in indices and r > delta]
            return unary_union([fixed, *inner]).covers(target)

        if not indices or not covered(0):
            return result
        lo, hi = 0, 1 + int(1000 * max(items[i][2] for i in indices))
        while hi-lo > 1:
            mid = (lo+hi)//2
            if covered(mid/1000):
                lo = mid
            else:
                hi = mid
        result['still_covered_at_um'] = lo
        if q == 64:
            result["certified_cells"] = certify(target, items, indices, lo/1000)
            require(result["certified_cells"], "unconfirmed analytic bound")
        return result

    lines = {i for i, (key, geom, _) in enumerate(items)
             if key[0] != 'drill' and isinstance(geom, LineString)}
    by_net = []
    for net in sorted({items[i][0][1] for i in lines}):
        same = {i for i, (key, _, _) in enumerate(items) if key[0] != 'drill' and key[1] == net}
        layers = sorted({items[i][0][0] for i in lines & same})
        runs = {layer: screen({i for i in lines & same if items[i][0][0] == layer})
                for layer in layers}
        by_net.append(dict(net=net, lines=screen(lines & same), copper=screen(same), layers=runs))
    union = unary_union(masks)
    reach = {}
    if q == 64 and union.covers(target):
        # Expand beyond the land radius to absorb polygon chord error.
        reach = dict(radius=radius, cells=certify(target.buffer(radius + .001, quad_segs=64), items, set(), 0))
    # An exterior center closer than this to the island is also excluded.
    return dict(direct_overlap_check=reach, covered=union.covers(target),
                outside_margin_mm=target.distance(union.boundary) if union.covers(target) else None,
                all_lines=screen(lines), all_objects=screen(set(range(len(items)))), by_net=by_net)


def inputs(root, retained, neck):
    path = root/'plan.json'
    plan = json.loads(path.read_text())
    folder = root/'control/cam'
    require(manifest(folder) == plan['control_files'], 'wrong control')
    keep, = retained.glob('*.g2')
    require(digest(keep) == plan['retained'], 'wrong retained export')
    for _, drill in drills(retained, 'filled'):
        require(normalized(drill.read_bytes()) == normalized((folder/drill.name).read_bytes()), 'different drilling')
    x, y = json.loads(neck.read_text())['probe']
    islands = artwork(keep, drills(retained, 'filled'), plan['ground'])[3]
    target, = [p for p in get_parts(islands) if p.contains(Point(x, -y))]
    require(abs(target.area-plan['target']) < 1e-9, 'target mismatch')
    return plan, target, folder


def measure(root, retained, neck, evaluate=bound):
    path = root/"plan.json"
    plan, target, folder = inputs(root, retained, neck)
    rules = plan['limits']
    groups = constraints(folder, plan['ground'], target, rules, rules['size']/2)
    return dict(plan=digest(path), neck=digest(neck), diameter=rules['size'],
                offsets={q:evaluate(target, groups, q, rules["size"]/2) for q in (16, 64)})


if __name__ == '__main__':
    print(json.dumps(measure(*map(Path, sys.argv[1:])), indent=2, allow_nan=False))
