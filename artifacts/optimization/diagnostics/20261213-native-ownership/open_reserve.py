"""Reserve the power endpoints before selecting barrels. Check all seven links separately."""
from collections import Counter
from pathlib import Path
import json
import sys

from shapely.geometry import Point, box
from shapely.ops import unary_union
from kiutils.board import Board
from open_power import classify, mask
from open_layers import collect, rules, _pad_world_polygon_kicad
from open_local import centers, screen
from ownership import digest
from stitch_anchor import require


def cuts(keys, objects):
    ends = {}
    for key in keys:
        obj, = objects[key]
        ends.setdefault(obj['layer'],Counter()).update(map(tuple,obj['axis']))
    for layer, degree in ends.items():
        a,b = [Point(p) for p,count in degree.items() if count==1]
        yield layer,[a,b]


def policy(text,q):
    def factory(power,keys,objects,gap,route,source=None,start=None,**kwargs):
        objects = {k:[dict(layer=l,axis=list(g.coords)) for g,r,l in objects[k]] for k in keys}
        width = rules(text,power)['width']
        r = width/2+gap+route['size']/2
        avoid = unary_union([p.buffer(r+.001,quad_segs=q)
                             for _,ends in cuts(keys,objects) for p in ends])
        def choose(areas,required,middle=None):
            reduced = [g.difference(avoid) for g in areas]
            return dict(areas=[g.area for g in reduced],
                        trial=centers(reduced,required) if min(g.area for g in reduced)>0 else None)
        return choose
    return factory


def run(root,folder,q):
    layers,packing,local = [folder/f'open_{name}{q}.json' for name in ('layers','packing','local')]
    base = json.loads(layers.read_text())
    old = json.loads(local.read_text())
    require(old['source']==digest(packing),'wrong local report')
    text = (root/'board.dsn').read_text()
    new = screen(root,layers,packing,policy(text,q))
    board = Board.from_file(str(root/'routed.kicad_pcb'))
    route = base['rule']
    net = base['net']
    pads,ends,fixed,mobile = collect(board,net,set(base['protected']),route['layers'],True)
    pins = {fp.properties['Reference']+'-'+str(p.number):(p.net.name,_pad_world_polygon_kicad(fp,p).centroid)
            for fp in board.footprints for p in fp.pads if p.net}
    out = []
    for gap,data in old['results'].items():
        other, power = data['branch'],data['second']
        rail = rules(text,power)
        choice, = [row for row in json.loads(packing.read_text())['results'][gap]
                   if row['margin']==0 and row['separation']['status']=='UNRESOLVED']
        start,adjacent = choice['pins']
        far, = set(base['ends'])-{start}
        require([pins[k][0] for k in (start,far,adjacent)]==[net,net,other],'incorrect terminals')
        for size,group in data['tests'].items():
            for a,b in zip(group['hits'],new['results'][gap]['tests'][int(size)]['hits'],strict=True):
                keys = a['omitted']
                require(keys==b['omitted'],'different candidate')
                rows = {k:list(v) for k,v in mobile.items()}
                rows[None] = fixed
                for obj in data['objects']['branch']:
                    row, = [row for row in rows[other] if row[2]==obj['layer'] and
                            row[1]==obj['radius'] and list(row[0].coords)==list(map(tuple,obj['axis']))]
                    rows[other].remove(row)
                rows[power] = [v for i,v in enumerate(rows[power]) if str(i) not in keys]
                cache = {}
                def check(name,layer,width,points,vs):
                    key = (name,layer,width)
                    if key not in cache:
                        block,_ = mask(board,rows,name,layer,width,float(gap),q)
                        cache[key] = box(-1000,-1000,1000,1000).difference(block)
                    r = route['size']/2+float(gap)+width/2
                    holes = unary_union([p.buffer(r,quad_segs=q) for owner,p in zip((net,net,other),vs) if owner!=name])
                    return classify(cache[key].difference(holes),points)
                def evaluate(witness):
                    if witness is None:
                        return None
                    vs = list(map(Point,witness['centers']))
                    links = {f'power_{l}':check(power,l,rail['width'],pts,vs)
                             for l,pts in cuts(keys,data['objects'])}
                    for k,v in zip((start,far,adjacent),vs):
                        links[k] = check(pins[k][0],ends[0][0],route['width'],[pins[k][1],v],vs)
                    links['middle'] = check(net,middle,route['width'],vs[:2],vs)
                    ret = a['return_check']
                    links['return'] = check(other,ret['layer'],route['width'],[vs[2],Point(ret['anchor'])],vs)
                    return links
                for middle,options in a['return_check']['options'].items():
                    for before,after in zip(options,b['return_check']['options'][middle],strict=True):
                        selection = after['witness']
                        out.append(dict(gap=float(gap),keys=keys,middle=middle,selection=selection,
                                        baseline=evaluate(before['witness']),reserved=evaluate(selection['trial'])))
    require(out,'no tests')
    return dict(source=digest(local),trials=out)


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3])),indent=2,allow_nan=False))
