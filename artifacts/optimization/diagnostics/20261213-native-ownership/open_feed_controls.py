from shapely.geometry import box, Point, LineString
from open_feed import unavoidable

for q in (16,64):
    for vertical in (True, False):
        def p(x,y):
            return Point(y,x) if vertical else Point(x,y)
        a,b = p(0,0),p(3,0)
        narrow = LineString([a,b]).buffer(.1)
        shadow = unavoidable(narrow,a,b,.35,q)
        assert shadow.contains(p(1.5,.2))
        assert not shadow.contains(p(1.5,.26))
        assert shadow.equals(unavoidable(narrow,b,a,.35,q)) or shadow.symmetric_difference(
            unavoidable(narrow,b,a,.35,q)).area < 1e-10
        assert unavoidable(box(-1,-1,4,4),a,b,.35,q).is_empty
print('feed geometry controls passed')
