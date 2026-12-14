from shapely.geometry import Point, box
from open_paths import path
from open_throat import throat

whole = box(0,0,5,5)
start,end = Point(1,2.5),Point(4,2.5)
target = box(3.9,2.4,4.1,2.6)
barrier = box(2,0,3,5)
assert path(whole,start,end).length==3
assert path(whole.difference(barrier),start,end) is None
detour = whole.difference(box(2,0,3,3))
route = path(detour,start,end)
assert route.length>3 and detour.covers(route)
for q in (16,64):
    rail = box(2.4,0,2.6,5)
    pins = (Point(2.5,1),Point(2.5,4))
    narrow = box(0,2.4,5,2.6)
    assert throat(narrow,rail,start,target,pins,.35,q)['status']=='CUT'
    assert throat(narrow,rail,start,target,pins,.05,q)['status']=='UNKNOWN'
    assert throat(whole,rail,start,target,pins,.35,q)['status']=='UNKNOWN'
    assert throat(narrow,rail,start,target,(pins[0],Point(2.5,1.5)),.35,q)['status']=='UNKNOWN'
    assert throat(narrow.difference(barrier),rail,start,target,pins,.35,q)['status']=='NO_ESCAPE'
print('path and cross-section controls passed')
