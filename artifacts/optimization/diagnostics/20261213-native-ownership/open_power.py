"""Screen rejoining both displaced power chains with the proposed barrels fixed."""
from collections import defaultdict
from pathlib import Path
import json
import sys

from kiutils.board import Board
from shapely import get_parts
from shapely.geometry import Point, LineString, box
from shapely.ops import unary_union, linemerge

from open_layers import collect, rules, _pad_world_polygon_kicad
from ownership import digest
from stitch_anchor import require


def chains(objects, omitted, actual):
    groups = defaultdict(list)
    for key in omitted:
        item, = objects[key]
        line,r,layer = actual[int(key)]
        require(layer==item['layer'] and r==item['radius'] and
                list(line.coords)==list(map(tuple,item['axis'])), 'changed cut')
        groups[layer].append((line,r))
    for layer, group in groups.items():
        line = linemerge([g for g,_ in group])
        require(line.geom_type=='LineString' and line.is_simple and not line.is_ring,
                'expected one open chain per layer')
        radius, = {r for _,r in group}
        yield layer, [Point(line.coords[i]) for i in (0,-1)], 2*radius


def classify(free, ends):
    regions = list(get_parts(free))
    ids = [[i for i,g in enumerate(regions) if g.contains(p)] for p in ends]
    if not all(ids):
        return dict(status='END_BLOCKED', blocked=[i for i,row in enumerate(ids) if not row])
    if set(ids[0]) & set(ids[1]):
        return dict(status='UNRESOLVED')
    return dict(status='SEPARATED')


def mask(board, rows, net, layer, width, gap, q):
    foreign = []
    same = []
    for fp in board.footprints:
        for pad in fp.pads:
            if not {layer,'*.Cu'}.intersection(pad.layers):
                continue
            geom = _pad_world_polygon_kicad(fp,pad)
            if pad.net and pad.net.name==net:
                same.append(geom)
            else:
                foreign.append(geom.buffer(gap+width/2,quad_segs=q))
    for name, group in rows.items():
        for g,r,l in group:
            if l not in (layer,'*.Cu'):
                continue
            if name==net:
                same.append(g.buffer(r,quad_segs=q))
            else:
                foreign.append(g.buffer(r+gap+width/2,quad_segs=q))
    return unary_union(foreign), unary_union(same)


def run(root, folder, q):
    paths = [folder/f'open_{name}{q}.json' for name in ('layers','packing','local')]
    layers, packing, local = [json.loads(p.read_text()) for p in paths]
    require(local['source']==digest(paths[1]) and packing['source']==digest(paths[0]), 'broken chain')
    for name,sha in layers['files'].items():
        require(digest(root/name)==sha, 'different input')
    board = Board.from_file(str(root/'routed.kicad_pcb'))
    route = layers['rule']
    _,_,fixed,mobile = collect(board,layers['net'],set(layers['protected']),route['layers'],True)
    # Use a superset of the board to avoid artificial cuts at the old window boundary.
    border = box(-1000,-1000,1000,1000)
    result = []
    for gap, data in local['results'].items():
        power = data['second']
        rule = rules((root/'board.dsn').read_text(),power)
        require(rule['gap']<=float(gap), 'clearance below class minimum')
        objects = data['objects']
        for test in data['tests'].values():
            for hit in test['hits']:
                rows = {k:list(v) for k,v in mobile.items()}
                rows[None] = fixed
                for obj in objects['branch']:
                    points = obj['axis']
                    axis = Point(points[0]) if len(points)==1 else LineString(points)
                    rows[data['branch']].remove((axis,obj['radius'],obj['layer']))
                rows[power] = [v for i,v in enumerate(rows[power]) if str(i) not in hit['omitted']]
                for layer,ends,original in chains(objects,hit['omitted'],mobile[power]):
                    require(layer in rule['layers'], 'not allowed')
                    for width in sorted({original,rule['width']}):
                        blocked, copper = mask(board,rows,power,layer,width,float(gap),q)
                        require(all(copper.covers(p) for p in ends), 'detached endpoint')
                        free = border.difference(blocked)
                        baseline = classify(free,ends)
                        for middle, options in hit['return_check']['options'].items():
                            for opt in options:
                                witness = opt['witness']
                                require(witness and len(witness['centers'])==3, 'no centers')
                                centers = list(map(Point,witness['centers']))
                                r = route['size']/2+float(gap)+width/2
                                barrels = [pt.buffer(r,quad_segs=q) for pt in centers]
                                control = classify(free.difference(unary_union(barrels)),ends)
                                result.append(dict(removed=hit['omitted'],middle=middle,layer=layer,
                                    width=width,class_width=rule['width'],saved_width=original,gap=float(gap),
                                    ends=[list(p.coords)[0] for p in ends], without=baseline, with_vias=control,
                                    singles=[classify(free.difference(g),ends)['status'] for g in barrels]))
    require(result, 'no trials')
    return dict(source=digest(paths[-1]),cases=result)


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3])),indent=2,allow_nan=False))
