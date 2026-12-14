from shapely.geometry import box, Point
from open_pair import pair, refine

area = box(0,0,6,1)
side = box(0,0,6,3)
a,b = box(4,.4,4.1,.6),box(2,.45,2.05,.55)
ends = [Point(.5,.5),Point(5,.5)]
assert pair(a,b,[area,side],ends,.7,.8,64)=='BLOCKED_0'
assert pair(a,b,[side,area],ends,.7,.8,64)=='BLOCKED_1'
assert pair(a,b,[side,side],ends,.7,.8,64)=='UNRESOLVED'
assert pair(a,a,[side,side],ends,.01,.8,64)=='SPACING'
assert not refine(a,b,[area,side],ends,.7,.8,64)['unknown']
assert refine(a,b,[side,side],ends,.7,.8,64,depth=2)['unknown']
print('pair controls passed')
