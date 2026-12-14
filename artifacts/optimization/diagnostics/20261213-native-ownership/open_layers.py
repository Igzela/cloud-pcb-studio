"""Fixed-via escape screen on saved boards. Regions are not routed paths."""
from collections import defaultdict
from itertools import combinations
import json
from pathlib import Path
import re
import shlex
import sys

from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
from shapely import get_parts
from shapely.geometry import box, LineString, Point
from shapely.ops import unary_union

from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad
from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs
from ownership import digest
from stitch_anchor import require


def rules(text, net):
    require('(unit um)' in text, 'expected micrometres')
    blocks = re.findall(r'^    \(class (.+)\n      \(circuit \(use_via (\S+)\) \(use_layer ([^)]+)\)\)\n      \(rule \(width (\d+)\) \(clearance (\d+)\)\)', text, re.M)
    match, = [b for b in blocks if net in shlex.split(b[0])[1:]]
    _, via, layers, width, gap = match
    size, drill = map(int,re.fullmatch(r'Via\[0-3\]_(\d+):(\d+)_um',via).groups())
    require(size > drill > 0 and size >= int(width) > 0 and int(gap)>0, 'bad dimensions')
    require(len(set(layers.split()))>=2, 'expected multiple layers')
    return dict(width=int(width)/1000, gap=int(gap)/1000, size=size/1000,
                drill=drill/1000, layers=layers.split())


def collect(board, net, protected, allowed, move=False):
    pads, ends, fixed, mobile = [], [], [], defaultdict(list)
    names = {n.number:n.name for n in board.nets}
    for fp in board.footprints:
        for pad in fp.pads:
            require(pad.shape in ('rect','oval','circle','roundrect'), 'unsupported pad')
            geom = _pad_world_polygon_kicad(fp,pad)
            layers = set(pad.layers)
            own = pad.net and pad.net.name==net
            pads.append((geom,layers,own))
            if own:
                layer, = layers.intersection(allowed)
                ends.append((layer,geom.centroid,fp.properties["Reference"]+"-"+str(pad.number)))
    require(len(ends)==2 and ends[0][0]==ends[1][0], 'require two same-layer ends')
    for obj in board.traceItems:
        name = names[obj.net]
        require(name!=net, 'existing partial route')
        if isinstance(obj,Via):
            require(set(obj.layers)=={'F.Cu','B.Cu'}, 'unsupported via')
            row = (Point(obj.position.X,obj.position.Y),obj.size/2,"*.Cu")
            if move and name and name not in protected:
                mobile[name].append(row)
            else:
                fixed.append(row)
        elif isinstance(obj,Segment):
            row = (LineString([(obj.start.X,obj.start.Y),(obj.end.X,obj.end.Y)]),obj.width/2,obj.layer)
            if name in protected or not name:
                fixed.append(row)
            else:
                mobile[name].append(row)
        else:
            raise ValueError('unsupported route')
    return pads, ends, fixed, mobile


def masks(data, area, rule, gap, q, own_gap=True):
    pads, ends, fixed, mobile = data
    source = ends[0][0]
    # Use a common local window for all arms. Require the via land to miss
    # every pad including its own, and all through holes stay in place.
    def make(layer, radius):
        shapes = [g.buffer(radius+(gap if not own or own_gap else 0),quad_segs=q) for g,layers,own in pads
                  if (not layer or (not own and (layer in layers or '*.Cu' in layers)))
                  and area.distance(g)<=radius+gap]
        def expand(rows):
            return [axis.buffer(r+radius+gap,quad_segs=q) for axis,r,l in rows
                    if (not layer or l in (layer,'*.Cu')) and area.distance(axis)<=r+radius+gap]
        base = area.difference(unary_union(shapes+expand(fixed)))
        parts = {k:unary_union(expand(rows)) for k,rows in mobile.items()}
        return base,{k:v for k,v in parts.items() if v.intersects(base)}
    routes = {l:make(l,rule['width']/2) for l in rule['layers']}
    vias = make(None,rule['size']/2)
    return source, [p for _,p,_ in ends], routes, vias


def regions(mask, removed):
    base, obstacles = mask
    return base.difference(unary_union([g for k,g in obstacles.items() if k not in removed]))


def inspect(model, removed):
    source, ends, routes, vias = model
    free = list(get_parts(regions(routes[source], removed)))
    parts = [[i for i,g in enumerate(free) if g.contains(p)] for p in ends]
    if not all(parts):
        return dict(status='BLOCKED',blocked=[not p for p in parts])
    a,b = [p[0] for p in parts]
    if a==b:
        return dict(status='PLANAR')
    holes = regions(vias, removed)
    sites = [free[i].intersection(holes) for i in (a,b)]
    areas = [s.area for s in sites]
    links = {}
    if min(areas)>0:
        for layer, mask in routes.items():
            if layer==source:
                continue
            for part in get_parts(regions(mask, removed)):
                common = [part.intersection(s) for s in sites]
                if min(g.area for g in common)>0:
                    links.setdefault(layer,[]).append([g.area for g in common])
    return dict(status="TWO_VIA_REGION" if links else "SEPARATED", sites=areas, links=links,
                bounds=[free[i].bounds for i in (a,b)])


def sweep(arm,pool):
    rows = {}
    for size in (1,2):
        counts = defaultdict(int)
        hits = []
        for group in combinations(pool,size):
            row = inspect(arm,set(group))
            counts[row["status"]] += 1
            if row["status"] in ("PLANAR","TWO_VIA_REGION") or min(row.get("sites",[0]))>0:
                hits.append(dict(nets=group, **row))
        rows[size] = dict(counts=dict(counts), hits=hits)
    return dict(pool=pool, all_removed=inspect(arm,set(pool)), trials=rows)


def run(root, q):
    path = root/'routed.kicad_pcb'
    dsn = root/'board.dsn'
    spec = root/'effective_spec.json'
    audit = _check_kicad_drc_and_lvs(path)
    require(not audit['lvs_shorts'], 'existing shorts')
    missing, = audit['lvs_opens']
    net = missing['net']
    rule = rules(dsn.read_text(),net)
    req = json.loads(spec.read_text())['design_requirements']
    protected = {p[k] for p in req['differential_pairs'] for k in ('pos_net','neg_net')}
    board = Board.from_file(str(path))
    data = collect(board,net,protected,rule['layers'])
    ends = [p for _,p,_ in data[1]]
    x,y,u,v = LineString(ends).bounds
    area = box(x-3,y-3,u+3,v+3)
    results = {}
    for gap in sorted({rule['gap'], max(rule['gap'],.15)}):
        model = masks(data,area,rule,gap,q)
        names = sorted(set().union(*(set(mask[1]) for mask in [*model[2].values(),model[3]])))
        results[gap] = dict(control=inspect(model,set()), all_removed=inspect(model,set(names)),
                            singles={n:inspect(model,{n}) for n in names})
        for own_gap in (True, False):
            if not own_gap:
                model = masks(data,area,rule,gap,q,False)
            counts = defaultdict(int)
            hits = []
            for pair in combinations(names,2):
                row = inspect(model,set(pair))
                counts[row["status"]] += 1
                if row["status"] in ("PLANAR","TWO_VIA_REGION") or min(row.get("sites",[0]))>0:
                    hits.append(dict(pair=pair, **row))
            results[gap]["full_gap" if own_gap else "no_own_gap"] = dict(counts=dict(counts), hits=hits, control=inspect(model,set()), all_removed=inspect(model,set(names)))
        movable = collect(board,net,protected,rule["layers"],True)
        arm = masks(movable,area,rule,gap,q)
        pool = sorted(set().union(*(set(m[1]) for m in [*arm[2].values(),arm[3]])))
        results[gap]["move_vias"] = sweep(arm,pool)
    return dict(ends=[e[2] for e in data[1]],files={p.name:digest(p) for p in (path,dsn,spec)},net=net, rule=rule,
                protected=sorted(protected), window=area.bounds, q=q, results=results)


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]),int(sys.argv[2])),indent=2,allow_nan=False))
