from shapely.geometry import Point
from via_corners import corners

for q in (32, 128):
    a = (Point(0, 0), .3)
    gap = .2
    radius = .1
    single = corners([a], gap, radius, q)
    apart = corners([a, (Point(2, 0), .3)], gap, radius, q)
    joined = corners([a, (Point(1.05, 0), .3)], gap, radius, q)
    assert not single.contains(Point(.525, 0))
    assert not apart.contains(Point(1, 0))
    assert joined.contains(Point(.525, 0))
    assert not joined.contains(Point(.4, 0))
    assert not joined.contains(Point(.525, .4))
print('2 joined-gap checks and 8 exclusions')
