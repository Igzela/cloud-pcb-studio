"""Analytic checks for collinear round-hole candidates."""
from shapely.geometry import Point, LineString
from npth_tandem import candidates


def rows(a,b,holes):
    return [dict(start_mm=a,end_mm=b,width_mm=.2,drill_axis_mm=[xy],diameter_mm=diameter)
            for xy,diameter in holes]


for rotate in (False,True):
    def p(x,y):
        return (y,x) if rotate else (x,y)
    start,end = p(0,0),p(12,0)
    holes = [(p(3,0),1.),(p(8,0),.8)]
    for a,b in ((start,end),(end,start)):
        paths = list(candidates(rows(a,b,holes)))
        assert len(paths)==8
        for path in paths:
            assert path.is_simple and path.coords[0]==a and path.coords[-1]==b
            assert all(path.distance(Point(xy)) - diameter/2 - .1 >= .504999 for xy,diameter in holes)
            for first,last in ((0,1),(-2,-1)):
                assert LineString([a,b]).covers(LineString([path.coords[first],path.coords[last]]))
    assert not list(candidates(rows(start,end,holes[:1])))
    assert not list(candidates(rows(start,end,holes+[(p(6,.1),1.)])))
    assert not list(candidates(rows(start,end,holes+[(p(.1,0),1.)])))
    slot = rows(start,end,holes)
    slot[0]['drill_axis_mm'].append(p(3,1))
    assert not list(candidates(slot))
print('round-hole approach, reversal, rotation, offset, slot, short-span controls passed')
