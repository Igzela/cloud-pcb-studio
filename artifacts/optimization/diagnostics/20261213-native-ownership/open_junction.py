"""Test retained T junctions, endpoints and displaced via shadows on all survivors."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import sys

from kiutils.board import Board
from shapely.geometry import Point, box
from shapely.ops import unary_union

from open_layers import collect, regions, rules
from open_local import screen
from open_power import mask
from open_shadow import bound
from ownership import digest
from stitch_anchor import require


def anchors(removed, retained):
    degree = defaultdict(Counter)
    for g,r,layer in removed:
        require(g.geom_type=='LineString','unexpected via in power cut')
        degree[layer].update(g.coords)
    result = {}
    for layer, counts in degree.items():
        result[layer] = [Point(xy) for xy,n in counts.items() if n==1 or any(
            l in (layer,'*.Cu') and g.distance(Point(xy))<1e-8 for g,r,l in retained)]
    return result


def run(root,folder,q):
    paths = [folder/f'open_{s}{q}.json' for s in ('layers','packing','four')]
    layers, _, report = [json.loads(p.read_text()) for p in paths]
    require(report['source']==digest(paths[1]),'wrong four-object input')
    pcb = Board.from_file(str(root/'routed.kicad_pcb'))
    _,_,fixed,mobile = collect(pcb,layers['net'],set(layers['protected']),layers['rule']['layers'],True)
    dsn = (root/'board.dsn').read_text()
    trials = []
    def factory(power,keys,objects,gap,route,source,start,**kwargs):
        trial = report['results'][str(gap)]
        if list(keys) not in trial['tests']['4']['unresolved']:
            return lambda *_:None
        rail = rules(dsn,power)
        width = rail['width']
        rows = {k:list(v) for k,v in mobile.items()}
        rows[None] = fixed
        for row in objects['branch']:
            rows[trial['branch']].remove(row)
        rows[power] = [r for i,r in enumerate(mobile[power]) if str(i) not in keys]
        points = anchors([objects[k][0] for k in keys], rows[power])
        status = {}
        for layer,ends in points.items():
            blocked, retained = mask(pcb,rows,power,layer,width,gap,q)
            require(all(retained.covers(p) for p in ends),'unattached power endpoint')
            free = box(-1000,-1000,1000,1000).difference(blocked)
            parts = list(free.geoms) if hasattr(free,'geoms') else [free]
            status[layer] = dict(points=[list(p.coords)[0] for p in ends],
                                 blocked=[i for i,p in enumerate(ends) if blocked.covers(p)],
                                 common=any(all(part.contains(p) for p in ends) for part in parts))
        row = dict(keys=list(keys),gap=gap,rails=status,options=[])
        trials.append(row)
        avoid = unary_union([p.buffer((route['size']+width)/2+gap,quad_segs=q)
                             for group in points.values() for p in group])
        fixed_ends = unary_union([p.buffer((route['width']+width)/2+gap,quad_segs=q)
                                  for p in points[source[0]]])
        free = regions(source[2][source[0]],{'branch',*keys}).difference(fixed_ends)
        def evaluate(areas,required,middle=None):
            a,c,b = [g.difference(avoid) for g in areas]
            entry = dict(areas=[g.area for g in (a,c,b)])
            if min(entry['areas'])>0:
                entry['shadow'] = bound(free,start,a,b,(route['size']+route['width'])/2+gap,required,64)
            row['options'].append(entry)
        return evaluate
    screen(root,paths[0],paths[1],factory,sizes=(4,))
    expected = [(float(g),k) for g,v in report['results'].items() for k in v['tests']['4']['unresolved']]
    require([(r['gap'],r['keys']) for r in trials]==expected and trials,'missing cases')
    return dict(source=digest(paths[2]),trials=trials)


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3])),indent=2,allow_nan=False))
