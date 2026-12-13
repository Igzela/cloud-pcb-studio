"""Find straight sub-width strips under declared differential traces in actual inner Gerbers."""
from pathlib import Path
import json
import sys
from math import hypot
from shapely import get_parts,STRtree
from shapely.geometry import LineString,Point,box,Polygon
from shapely.affinity import rotate
from shapely.ops import unary_union
from kiutils.board import Board
from island import digest,read
from planes import traces


def witness(copper,mask,minimum):
    """Only report opposed parallel boundaries with at least minimum length of common run."""
    if minimum<=0 or not copper.is_valid or not mask.is_valid:
        raise ValueError('requires valid copper, mask and positive minimum')
    edges=[]
    for poly in get_parts(copper):
        for ring in [poly.exterior,*poly.interiors]:
            coords=list(ring.coords)
            for a,b in zip(coords,coords[1:]):
                if hypot(b[0]-a[0],b[1]-a[1])>=minimum:
                    edges.append(LineString([a,b]))
    tree=STRtree(edges)
    rows=[]
    for i,e in enumerate(edges):
        if e.distance(mask)>minimum:
            continue
        a,b=e.coords
        ux,uy=(b[0]-a[0])/e.length,(b[1]-a[1])/e.length
        def along(q):
            return (q[0]-a[0])*ux+(q[1]-a[1])*uy
        def normal(q):
            return (q[1]-a[1])*ux-(q[0]-a[0])*uy
        for j in tree.query(e,predicate='dwithin',distance=minimum):
            if j<=i:
                continue
            c,d=edges[j].coords
            if abs(normal(c)-normal(d))>1e-9:
                continue
            h=normal(c)
            if not 1e-9<abs(h)<minimum-1e-9:
                continue
            start=max(0,min(along(c),along(d)))
            end=min(e.length,max(along(c),along(d)))
            if end-start<minimum:
                continue
            def xy(t,s):
                return (a[0]+ux*t-uy*s,a[1]+uy*t+ux*s)
            # Test an inset rectangle to avoid floating-point boundary coincidences.
            strip=Polygon([xy(t+(1e-8 if t==start else -1e-8),h*f) for t,f in [(start,1e-6),(end,1e-6),(end,1-1e-6),(start,1-1e-6)]])
            patch=strip.intersection(mask)
            if patch.area<=1e-10 or not copper.covers(strip):
                continue
            mid=along(patch.representative_point().coords[0])
            endpoints=[xy(mid,s) for s in (0,h)]
            # Confirm this section exits actual copper on both sides, not just a void.
            if any(copper.covers(Point(xy(mid,h*f))) for f in (-.0001,1.0001)):
                continue
            rows.append(dict(width_mm=abs(h),parallel_run_mm=end-start,
                             section_board_mm=[[x,-y] for x,y in endpoints],
                             projected_patch_mm2=patch.area))
    return rows


def controls():
    for angle in (0,45,127):
        for width in (.19,.2,.21):
            strip=rotate(box(-2,0,2,width),angle,origin=(0,0))
            hits=witness(strip,box(-1,-1,1,1),.2)
            assert len(hits)==int(width<.2),(angle,width,hits)
            if hits:
                assert abs(hits[0]['width_mm']-width)<1e-10
    gap=unary_union([box(-2,-2,2,0),box(-2,.1,2,2)])
    assert not witness(gap,box(-1,-1,1,1),.2)
    assert not witness(box(0,0,1,.1),box(2,2,3,3),.2)


def check(root,base,i):
    folder=root/f'test{i}'
    source=folder/'input.kicad_pcb'
    board=Board.from_file(str(source))
    ground,={z.netName for z in board.zones if z.filledPolygons and z.netName.endswith('GND')}
    masks=traces(source,json.loads((base/f'case{i}/effective_spec.json').read_text()))
    rows={}
    for side,ext,layer in [('F.Cu','g1','In1.Cu'),('B.Cu','g2','In2.Cu')]:
        if not any(side in m for m in masks.values()):
            continue
        zone,=[z for z in board.zones if z.netName==ground and z.layers==[layer]]
        for stage in ('input','refilled'):
            path,=(folder/stage).glob('*.'+ext)
            _,full=read(path)
            hits={n:witness(full[ground],m[side],zone.minThickness) for n,m in masks.items() if side in m}
            rows[side+'-'+stage]=dict(sha256=digest(path),minimum_mm=zone.minThickness,sections=hits)
            print(i,side,stage,[(n,[round(h['width_mm'],7) for h in v]) for n,v in hits.items() if v],file=sys.stderr)
    return rows


if __name__=='__main__':
    controls()
    root,base=map(Path,sys.argv[1:])
    print(json.dumps({i:check(root,base,i) for i in (10,2,5,4,1)},indent=2))
