from shapely.geometry import box, Point, LineString
from open_power import classify, chains

free = box(0,0,4,2)
ends = [Point(1,1),Point(3,1)]
assert classify(free,ends)['status']=='UNRESOLVED'
assert classify(free.difference(box(1.9,0,2.1,2)),ends)['status']=='SEPARATED'
assert classify(free.difference(box(1,0,2,2)),ends)['blocked']==[0]
rows = [(LineString(coords),.15,'outer') for coords in
        [[(0,0),(1,0)],[(2,0),(1,0)],[(1,0),(1,1)]]]
objects = {str(i):[dict(axis=g.coords[:],radius=r,layer=l)] for i,(g,r,l) in enumerate(rows)}
(l,points,w), = chains(objects,['1','0'],rows)
assert w==.3 and {p.x for p in points}=={0,2}
for omitted in (['0','1','2'], ['0','0']):
    try:
        list(chains(objects,omitted,rows))
    except ValueError:
        continue
    raise AssertionError('bad chain accepted')
print('power checks passed')
