from shapely.geometry import box, Point
from open_shadow import bound, core

free = box(0,0,6,1)
start = Point(.5,.5)
goal = box(4,.4,4.1,.6)
block = box(1.95,.45,2.05,.55)
assert bound(free,start,goal,block,.65,.8,64)['severed']==1
assert bound(free,start,goal,block,.4,.8,64)['unresolved']>0
assert bound(free,start,goal,box(4.4,.45,4.5,.55),.1,.7,64)['too_close']==1
assert core((0,0,4,4),1,64).is_empty
assert bound(free,start,goal,box(2,.1,2.1,.9),.65,.8,64)['unresolved']>0
try:
    bound(free,start,goal,Point(),.5,.7,64)
except ValueError:
    pass
else:
    raise AssertionError('missing barrel accepted')
print('shadow controls passed')
