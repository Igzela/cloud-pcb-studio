"""Disaggregate whole-net relaxation into local segment and via witnesses."""
from itertools import combinations
import json
from pathlib import Path
import sys
from kiutils.board import Board
from shapely import get_parts, maximum_inscribed_circle
from shapely.geometry import box, Point

from open_layers import collect, masks, inspect, regions, _pad_world_polygon_kicad
from open_packing import sites, packing
from stitch_anchor import require
from ownership import digest


def centers(areas, required, middle=None):
    """Fixed order, smallest area first. Never classify greedy failure as infeasible."""
    selected = {}
    for i in sorted(range(len(areas)),key=lambda j:areas[j].area):
        remaining = areas[i]
        for p in selected.values():
            remaining = remaining.difference(p.buffer(required+.001,quad_segs=64))
        if remaining.area<=0:
            return None
        circle = maximum_inscribed_circle(remaining,tolerance=.0001)
        point = Point(circle.coords[0])
        if not areas[i].contains(point) or areas[i].boundary.distance(point)<=.001:
            return None
        selected[i] = point
    minimum = min(a.distance(b) for a,b in combinations(selected.values(),2))
    if minimum<=required+.001:
        return None
    return dict(centers=[list(selected[i].coords)[0] for i in range(len(areas))],
                minimum_mm=minimum, margin_mm=min(areas[i].boundary.distance(p)
                                                   for i,p in selected.items()))


def reconnect(source, alt, start, adjacent, omit, branch, old, required, selector=centers):
    """Require a common middle component and a return to the severed inner stub."""
    layer, ends, layers, _ = source
    far, = [p for p in ends if not p.equals(start)]
    inner, = [(g,l) for g,r,l in branch if l not in (layer,'*.Cu')]
    axis, return_layer = inner
    anchor, = [Point(c) for c in axis.coords if not Point(c).equals(old)]
    a = sites(source,omit,start)
    b = sites(alt,omit,adjacent)
    c = sites(source,omit,far)
    options = {}
    for part in get_parts(regions(alt[2][return_layer],omit)):
        if not part.contains(anchor):
            continue
        available = part.intersection(b)
        for middle, mask in layers.items():
            if middle==layer:
                continue
            for section in get_parts(regions(mask,omit)):
                near = section.intersection(a)
                distant = section.intersection(c)
                if min(near.area,distant.area,available.area)<=0:
                    continue
                fits = [packing(x,y,required) for x,y in combinations([near,distant,available],2)]
                options.setdefault(middle,[]).append(dict(areas=[near.area,distant.area,available.area],
                    witness=selector([near,distant,available],required,middle),
                    upper_mm=[p['maximum_mm'] for p in fits],
                    pairwise_possible=all(p['status']=='UNRESOLVED' for p in fits)))
    return dict(anchor=list(anchor.coords)[0],layer=return_layer,options=options)


def screen(root, layers, joint, policy=None, sizes=range(4), subset=None):
    saved = json.loads(layers.read_text())
    report = json.loads(joint.read_text())
    require(report['source']==digest(layers),'wrong packing source')
    for name,sha in saved['files'].items():
        require(digest(root/name)==sha,'different input')
    board = Board.from_file(str(root/'routed.kicad_pcb'))
    window = box(*saved['window'])
    rule = saved['rule']
    data = collect(board,saved['net'],set(saved['protected']),rule['layers'],True)
    pads,ends,fixed,mobile = data
    layer = ends[0][0]
    result = {}
    for gap,rows in report['results'].items():
        candidate, = [r for r in rows if r['margin']==0 and r['separation']['status']=='UNRESOLVED']
        first = candidate['moved']
        second, = set(candidate['removed'])-{first}
        start, = [p for _,p,pin in ends if pin==candidate['pins'][0]]
        old = Point(candidate['old_via'])
        altpads = []
        terminals = []
        for fp in board.footprints:
            for pad in fp.pads:
                own = bool(pad.net and pad.net.name==first)
                g = _pad_world_polygon_kicad(fp,pad)
                altpads.append((g,set(pad.layers),own))
                if own and fp.properties['Reference']+'-'+str(pad.number)==candidate['pins'][1]:
                    terminals.append(g.centroid)
        adjacent, = terminals
        # Limit the first relaxation to one via, its surface branch and
        # the incident inner segment. Deliberately leave remote copper fixed.
        branch = []
        for i,(axis,r,l) in enumerate(mobile[first]):
            if axis.distance(old)<1e-7 or (l==layer and axis.distance(start)<old.distance(start)+r):
                branch.append(i)
        objects = {}
        other = list(fixed)
        foreign = list(fixed)
        for net,group in mobile.items():
            for i,item in enumerate(group):
                axis,r,l = item
                if net==first and i in branch:
                    objects.setdefault('branch',[]).append(item)
                elif net==second and axis.distance(start) <= 2:
                    objects[str(i)] = [item]
                else:
                    other.append(item)
                    if net!=first:
                        foreign.append(item)
        require(sum(l=='*.Cu' for _,_,l in objects['branch'])==1,'expected one via')
        gap_mm = float(gap)
        source = masks((pads,ends,other,objects),window,rule,gap_mm,saved['q'])
        alt = masks((altpads,ends,foreign,objects),window,rule,gap_mm,saved["q"])
        # The old stub can join its own traces. New barrels still clear all saved tracks.
        alt = (*alt[:3], source[3])
        def trial(keys):
            omit = {'branch',*keys}
            a,b = sites(source,omit,start),sites(alt,omit,adjacent)
            fit = packing(a,b,rule['size']+gap_mm)
            route = inspect(source,omit)
            return dict(omitted=sorted(keys), packing=fit, escape=route['status'],
                        layers=sorted(route.get('links',{})))
        pool = sorted(set(objects)-{'branch'})
        tests = {}
        for size in sizes:
            hits = []
            count = 0
            for keys in combinations(pool,size):
                if subset is not None and (gap_mm,keys) not in subset:
                    continue
                row = trial(keys)
                count += 1
                if row['packing']['status']=='UNRESOLVED' and row['escape']=='TWO_VIA_REGION':
                    selector = centers if policy is None else policy(second,keys,objects,gap_mm,rule,source,start,alt=alt,adjacent=adjacent)
                    row["return_check"] = reconnect(source,alt,start,adjacent,{"branch",*keys},
                                                    objects["branch"],old,rule["size"]+gap_mm,selector)
                    hits.append(row)
            tests[size] = dict(tested=count,hits=hits)
            if hits:
                break
        result[gap] = dict(branch=first, second=second, tests=tests, all_local=trial(pool),
                           objects={k:[dict(axis=list(g.coords),layer=l,radius=r) for g,r,l in v]
                                    for k,v in objects.items()})
    return dict(source=digest(joint),results=result)


if __name__=='__main__':
    print(json.dumps(screen(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
