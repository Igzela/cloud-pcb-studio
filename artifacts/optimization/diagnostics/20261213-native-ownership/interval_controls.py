from shapely.geometry import Point, box
from shapely.ops import unary_union
from neck_interval import bracket

for q in (16, 64):
    centers = [Point(1, 1)]
    probe = Point(4, 1)
    def sample(w):
        return unary_union([box(0, 0, 2, 2), box(2, 1-w/2, 3, 1+w/2), box(3, 0, 5, 2)])
    thin = sample(.12)
    row = bracket(thin, centers, probe, .2, q)
    assert row['status'] == 'DISCONNECTED'
    a, b = row['width_mm']
    assert a <= .12 <= b
    assert bracket(thin, centers+[probe], probe, .2, q)['status'] == 'PATH_REMAINS'
    assert bracket(sample(.25), centers, probe, .2, q)['status'] == 'PATH_REMAINS'
    assert bracket(thin, [], probe, .2, q)['status'] == 'NO_INITIAL_PATH'
    assert bracket(thin, centers, Point(4, .01), .2, q)['status'] == 'PROBE_ERODED'
print('10 interval controls passed')
