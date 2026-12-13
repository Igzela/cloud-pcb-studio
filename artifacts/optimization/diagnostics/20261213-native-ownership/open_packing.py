"""Can the old and new escape vias even coexist in the two terminal regions?"""
import json
from pathlib import Path
import sys
from itertools import product
from math import dist

from kiutils.board import Board
from shapely import get_parts
from shapely.geometry import box, Point

from open_layers import collect, rules, masks, regions, inspect, _pad_world_polygon_kicad
from ownership import digest
from stitch_anchor import require


def sites(model, removed, p):
    source, _, layers, vias = model
    parts = [part for part in get_parts(regions(layers[source],removed)) if part.contains(p)]
    if not parts:
        return Point().buffer(0)
    part, = parts
    return part.intersection(regions(vias,removed))


def packing(a,b,need):
    if min(a.area,b.area)<=0:
        return dict(status='NO_SITE')
    # Maximum separation of two polygonal sets occurs at hull vertices.
    x,y = max(product(a.convex_hull.exterior.coords,b.convex_hull.exterior.coords),
              key=lambda pair:dist(*pair))
    upper = dist(x,y)
    return dict(status='TOO_CLOSE' if upper<need else 'UNRESOLVED',
                maximum_mm=upper, required_mm=need, bounds=[a.bounds,b.bounds])


def run(root, report):
    evidence = json.loads(report.read_text())
    for filename, sha in evidence['files'].items():
        require(digest(root/filename)==sha, 'source mismatch')
    board = Board.from_file(str(root/'routed.kicad_pcb'))
    net = evidence['net']
    route = evidence['rule']
    window = box(*evidence['window'])
    data = collect(board,net,set(evidence['protected']),route['layers'],True)
    layer = data[1][0][0]
    results = {}
    for gap, summary in evidence['results'].items():
        rows = results[gap] = []
        for hit in summary['move_vias']['trials']['1']['hits']:
            if hit['status']!='TWO_VIA_REGION':
                continue
            other, = hit['nets']
            require(route==rules((root/'board.dsn').read_text(),other), 'different net rules')
            _, start, pin = data[1][hit['sites'].index(min(hit['sites']))]
            via = min((axis for axis,r,l in data[3][other] if l=='*.Cu'), key=start.distance)
            terminals = []
            other_pads = []
            for fp in board.footprints:
                for pad in fp.pads:
                    geom = _pad_world_polygon_kicad(fp,pad)
                    own = bool(pad.net and pad.net.name==other)
                    other_pads.append((geom,set(pad.layers),own))
                    if own and layer in pad.layers:
                        terminals.append((layer,geom.centroid,fp.properties['Reference']+'-'+str(pad.number)))
            adjacent = min(terminals,key=lambda t:via.distance(t[1]))
            alt = (other_pads,[adjacent],data[2],data[3])
            for margin in (0,.001):
                clearance = float(gap)+margin
                first = masks(data,window,route,clearance,evidence['q'])
                second = masks(alt,window,route,clearance,evidence['q'])
                variants = [{other}] + [set(h["nets"]) for h in summary["move_vias"]["trials"]["2"]["hits"] if other in h["nets"]]
                for removed in variants:
                    a = sites(first,removed,start)
                    b = sites(second,removed,adjacent[1])
                    rows.append(dict(removed=sorted(removed), moved=other, old_via=list(via.coords)[0], pins=[pin,adjacent[2]],
                                     margin=margin, areas=[a.area,b.area], escape=inspect(first,removed),
                                     separation=packing(a,b,route['size']+clearance)))
    return dict(source=digest(report),results=results)


if __name__=='__main__':
    print(json.dumps(run(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
