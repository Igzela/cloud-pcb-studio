"""Advance a loose rail endpoint to the next junction. No copper is written."""
import json
from pathlib import Path
import sys
from shapely.geometry import Point, box
from open_feed import evaluate
from open_via_limits import study, rays
from stitch_anchor import require


def extend(board,rows,jobs,work,before,rail,rule,origin,front,gap,q,middle,**kwargs):
    key, = [k for k,(n,l,*_) in jobs.items() if n==rail and l==front]
    n,l,w,a,b = jobs[key]
    require(a.equals(origin),'wrong direction')
    state = dict(rows)
    state[rail] = list(rows[rail])
    moves = []
    pads = []
    from open_layers import _pad_world_polygon_kicad
    for fp in board.footprints:
        for pad in fp.pads:
            if pad.net and pad.net.name==n:
                pads.append(_pad_world_polygon_kicad(fp,pad))
    while True:
        incident = [(g,r) for g,r,layer in state[rail] if layer in (front,'*.Cu') and g.distance(b)<1e-8]
        if len(incident)!=1 or any(g.covers(b) for g in pads):
            break
        g,r = incident[0]
        if g.geom_type!='LineString' or not g.boundary.covers(b):
            break
        state[rail].remove((g,r,front))
        end, = [Point(p) for p in g.coords if not Point(p).equals(b)]
        moves.append(dict(start=b.coords[0],end=end.coords[0],width=2*r))
        b = end
        trial = dict(jobs)
        trial[key] = (n,l,w,a,b)
        result = study(board,state,trial,work,before,rail,rule,origin,front,gap,q,middle)
        moves[-1]['adjacent'] = result['results']['adjacent']
    return dict(middle=middle,moves=moves,remaining_incident=len(incident),target=b.coords[0])


if __name__=='__main__':
    p = Point(0,0)
    obstacles = [(box(1,-1,2,1),'a'),(box(3,-1,4,1),'b')]
    checks = {tuple(t['direction']):t for t in rays(p,5,obstacles)}
    assert checks[1,0]['distance_mm']==1 and checks[1,0]['gain_if_omitted_mm']==2
    assert checks[-1,0]['clear_to_mm']==5
    assert rays(p,5,obstacles[:1]*2)[-2]['gain_if_omitted_mm']==0
    root,folder,q = sys.argv[1:]
    print(json.dumps(evaluate(Path(root),Path(folder),int(q),extend),indent=2,allow_nan=False))
