"""Test alternate rail access after missing-link escape, without changing any source board."""
import json
import sys
from pathlib import Path
from shapely import get_parts
from shapely.geometry import Point,LineString,box
from shapely.ops import unary_union
from open_paths import run, mask
from open_layers import rules, _pad_world_polygon_kicad
from open_pair import component
from ownership import digest
from stitch_anchor import require


def unavoidable(region,start,end,radius,q):
    """A line from start to end must cross each intervening axis slice."""
    cuts = []
    for axis in (0,1):
        a,b = start.coords[0][axis],end.coords[0][axis]
        if abs(a-b)<1e-8:
            continue
        for i in range(1,100):
            t = a+(b-a)*i/100
            def point(v):
                return (t,v) if axis==0 else (v,t)
            section = region.intersection(LineString([point(-100),point(100)]))
            require(not section.is_empty,'missing crossing')
            low,high = section.bounds[1-axis::2]
            if high-low<2*radius:
                cuts.append(Point(point(low)).buffer(radius,quad_segs=q).intersection(
                    Point(point(high)).buffer(radius,quad_segs=q)))
    return unary_union(cuts)


def assess(board, rows, rail, width, front, origin, gap, via, q, forced=None, own_gap=True):
    fixed, copper = mask(board,rows,rail,front,width,gap,q)
    own = component(copper,origin)
    require(not own.is_empty,'no source copper')
    others = copper.difference(own)
    pads = []
    for fp in board.footprints:
        for p in fp.pads:
            if p.net and p.net.name==rail and front in p.layers and own.intersects(_pad_world_polygon_kicad(fp,p)):
                pads.append([fp.properties['Reference'],p.number])
    area = box(-100,-100,100,100)
    free = area.difference(fixed)
    if forced is not None:
        free = free.difference(forced(width/2))
    source = component(free,origin)
    all_contacts = unary_union([g for g in get_parts(free) if g.distance(own)<width/2])
    obstacles = []
    for fp in board.footprints:
        for p in fp.pads:
            extra = gap if own_gap or not p.net or p.net.name!=rail else 0
            obstacles.append(_pad_world_polygon_kicad(fp,p).buffer(via/2+extra,quad_segs=q))
    for name,group in rows.items():
        for g,r,l in group:
            if name!=rail or l=='*.Cu':
                obstacles.append(g.buffer(r+via/2+gap,quad_segs=q))
    available = area.difference(unary_union(obstacles))
    if forced is not None:
        available = available.difference(forced(via/2))
    def measure(region):
        if region.is_empty:
            return None
        return dict(bounds=region.bounds,area=region.area,edge=region.intersects(area.boundary),
                    distance_to_other=region.distance(others),via_area=region.intersection(available).area,
                    distance_to_via=region.distance(available))
    return dict(pads=pads,origin=list(origin.coords)[0],center=measure(source),overlap=measure(all_contacts))


def evaluate(root,folder,q,experiment=None):
    source = folder/f'open_paths{q}.json'
    saved = json.loads(source.read_text())
    def study(board,rows,jobs,radius,gap,boxes,res,middle,keys):
        case, = [r for r in saved['results'] if r['keys']==list(keys) and r['middle']==middle]
        lines = case['trials']['escape_0.001']
        key, = [k for k,v in lines.items() if v is None]
        rail,front,width,origin,_ = jobs[key]
        rule = rules((root/'board.dsn').read_text(),rail)
        require(width==rule['width'] and rule['gap']==gap, 'rail rule mismatch')
        work = {k:list(v) for k,v in rows.items()}
        for k,xy in lines.items():
            if xy:
                n,l,w,a,b = jobs[k]
                require(Point(xy[0]).equals(a) and Point(xy[-1]).equals(b),'wrong endpoints')
                work.setdefault(n,[]).append((LineString(xy),w/2,l))
        for k,xy in zip(('near','far','adjacent'),case['centers'],strict=True):
            require(jobs[k][-1].equals(Point(xy)), 'wrong via')
            work[jobs[k][0]].append((Point(xy),radius,'*.Cu'))
        def probe(state):
            return assess(board,state,rail,width,front,origin,gap,rule['size'],res)
        before = {k:list(v) for k,v in work.items()}
        near = jobs['near'][0]
        before[near] = [row for row in before[near] if not (
            row[2]==front and row[0].equals(LineString(lines['near'])))]
        require(len(before[near])+1==len(work[near]),'missing escape segment')
        if experiment is not None:
            return experiment(board,rows,jobs,work,before,rail,rule,origin,front,gap,res,middle,case=case,lines=lines)
        signal,_,w,start,end = jobs['near']
        obstacle,_ = mask(board,before,signal,front,w,gap,res)
        region = component(box(-100,-100,100,100).difference(obstacle),start)
        require(region.contains(end),'missing reachable escape')
        def forced(r):
            return unavoidable(region,start,end,r+w/2+gap,res)
        simultaneous = assess(board,before,rail,width,front,origin,gap,rule['size'],res,forced)
        optimistic = assess(board,before,rail,width,front,origin,gap,rule["size"],res,forced,False)
        return dict(middle=middle,rail=rail,width=width,gap=gap,access=probe(work),reserved=probe(before),simultaneous=simultaneous,optimistic=optimistic)
    report = run(root,folder,q,study)
    require(report['source']==saved['source'],'wrong path source')
    return dict(source=digest(source),results=report['results'])


if __name__=='__main__':
    print(json.dumps(evaluate(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3])),indent=2,allow_nan=False))
