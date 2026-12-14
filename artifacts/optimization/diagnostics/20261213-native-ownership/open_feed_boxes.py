"""Relax new tracks and let both signal barrels move within prior unresolved boxes."""
from pathlib import Path
import json
import sys

from shapely import get_parts
from shapely.geometry import Point, box
from open_layers import _pad_world_polygon_kicad
from shapely.ops import unary_union
from open_feed import assess, component, evaluate, mask, unavoidable
from open_shadow import core
from ownership import digest
from stitch_anchor import require


def crossing(start, bounds):
    # Only slices between start and the closest edge are mandatory.
    x,y,u,v = bounds
    return Point(min(max(x,start.x),u),min(max(y,start.y),v))


def run(root,folder,q):
    source = folder/f'open_pair{q}.json'
    data = json.loads(source.read_text())
    def study(board,rows,jobs,work,before,rail,rule,origin,front,gap,q,middle,case,**kwargs):
        signal,_,width,start,end = jobs['near']
        adjacent = jobs['adjacent'][-1]
        hints = [h for row in data['results'] if row['keys']==case['keys'] and row['gap']==gap
                 for group in row['options'] for h in group if h['unknown']
                 and box(*h['a']).covers(end) and box(*h['b']).covers(adjacent)]
        require(hints and all(h==hints[0] for h in hints),"ambiguous box family")
        hint = hints[0]
        require(any(box(*b).covers(adjacent) for b in hint['unknown']),'via outside unresolved set')
        radius, = {r for g,r,l in before[signal] if l=='*.Cu' and g.equals(end)}
        state = dict(rows)
        state[rail] = before[rail]
        obstacles,_ = mask(board,state,signal,front,width,gap,q)
        free = box(-100,-100,100,100).difference(obstacles)
        pad, = [_pad_world_polygon_kicad(fp,p) for fp in board.footprints for p in fp.pads
                if p.net and p.net.name==signal and _pad_world_polygon_kicad(fp,p).covers(start)]
        contact = box(*pad.bounds).buffer(width/2,join_style="mitre")
        def probe(a,b,edge=False):
            space = free.difference(core(b,radius+width/2+gap,q))
            if edge:
                region = unary_union([g for g in get_parts(space) if g.intersects(contact)])
                entry = crossing(box(*a).centroid,contact.bounds)
            else:
                region = component(space,start)
                entry = start
            if not region.intersects(box(*a)):
                return dict(a=a,b=b,signal_disconnected=True)
            def force(r):
                return unary_union([core(bounds,radius+r+gap,q) for bounds in (a,b)] + [
                    unavoidable(region,entry,crossing(entry,a),r+width/2+gap,q)])
            result = assess(board,state,rail,rule['width'],front,origin,gap,rule['size'],q,force,False)
            return dict(a=a,b=b,rail=result['overlap'])
        return dict(middle=middle,via_contact_mm=(rule['width']+rule['size'])/2,
                    copper_contact_mm=rule['width']/2,
                    fixed=probe(end.bounds,adjacent.bounds),
                    coarse=probe(hint['a'],hint['b']),
                    pad_overlap=probe(hint["a"],hint["b"],True),
                    remaining=[probe(hint['a'],b) for b in hint['unknown']])
    result = evaluate(root,folder,q,study)
    result['pair'] = digest(source)
    return result


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3])),indent=2,allow_nan=False))
