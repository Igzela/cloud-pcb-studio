"""Synthetic single vs joint access and via-blockage controls."""
from shapely.geometry import Point, LineString, box
from open_dual import surface, unavoidable, component


def corridor(width,q):
    gap,w = .125,.16
    # Between two copper walls. Each individual trace has free space.
    h = (width-w-2*gap)/2
    region = box(-2,-h,2,h)
    start,end = Point(-1,0),Point(1,0)
    assert region.covers(LineString([start,end]))
    shadow = unavoidable(region,start,end,w+gap,q)
    if width < 2*w+3*gap:
        assert not component(region.difference(shadow),start).covers(end)
    else:
        offset = (w+gap)/2+.001
        a,b = [LineString([(-1,y),(1,y)]) for y in (-offset,offset)]
        assert region.covers(a) and region.covers(b) and a.distance(b)>w+gap


def vias(q):
    a,b = Point(-1,0),Point(-1,1)
    left,right = box(-2,-.2,2,.2),box(-2,-2,2,2)
    paths = [(left,a,.16,None),(right,b,.16,None)]
    def trial(x,y):
        return surface([Point(1,0).buffer(.01),Point(x,y).buffer(.01)],paths,.21,.125,q)
    assert trial(0,0) is None
    assert trial(1,.5) is None
    assert trial(0,.8) is not None


if __name__=='__main__':
    for q in (16,64):
        corridor(.60,q)
        corridor(.70,q)
        vias(q)
    print('dual geometry controls passed')
