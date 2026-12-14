"""Boundary controls for the diagnostic only."""
from shapely.geometry import box, Point
from free_space import connected
from planar import paths

outline = box(0, 0, 8, 8)
ends = [Point(1, 4), Point(7, 4)]
assert connected(outline, box(3,0,5,8), ends) == 'SEPARATED'
assert connected(outline, box(3,0,5,7.999), ends) == 'SAME_REGION'
assert connected(outline, box(1,2,4,6), ends) == 'ENDPOINT_BLOCKED'
assert connected(outline, box(.5,3,2,5), ends) == 'ENDPOINT_BLOCKED'
for end in ((1, 2), (-2, 1), (-3, -1), (2, -4)):
    for name, points in paths((0, 0), end).items():
        assert points[0] == (0, 0) and points[-1] == end
        if name != 'direct':
            for (x, y), (u, v) in zip(points, points[1:]):
                assert x == u or y == v or abs(x-u) == abs(y-v)
print('Free-space and bend controls passed')
