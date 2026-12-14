"""Run local visibility and reference projection controls."""
from itertools import pairwise

from shapely.geometry import LineString, box
from shapely.affinity import rotate

from npth_octilinear import grid, octilinear, nm
from npth_stack_reference import coverage


def check_grid():
    free = box(0,0,12,10).difference(box(5,3,7,6))
    old = LineString([(2,4),(4,7),(8,7),(10,4)])
    for angle in (0,90):
        region = rotate(free,angle,origin=(0,0))
        for src in (old,old.reverse()):
            path = rotate(src,angle,origin=(0,0))
            route = grid(region,path,.16)
            assert route is not None and region.covers(route)
            assert route.boundary.equals(path.boundary)
            coords = [tuple(map(nm,p)) for p in route.coords]
            assert all(octilinear(a,b) for a,b in pairwise(coords))
            assert all((b[0]-a[0])*(c[0]-b[0])+(b[1]-a[1])*(c[1]-b[1])>0
                       for a,b,c in zip(coords,coords[1:],coords[2:]))
    assert grid(free.difference(box(5,-1,7,11)),old,.16) is None
    direct = LineString([(1,1),(10,1)])
    assert grid(free,direct,.16).equals(direct)


def check_reference():
    line = LineString([(0,0),(10,0)])
    strip = line.buffer(.1)
    left,right = box(-1,-1,5,1),box(5,-1,11,1)
    for plane in (left,right):
        assert coverage(line,strip,plane)['unsupported_axis_mm']==5
    assert coverage(line,strip,left.union(right))['single_fill_component']
    nick = coverage(line,strip,box(-1,-1,11,.05))
    assert nick['unsupported_axis_mm']==0 and nick['unsupported_trace_mm2']>0
    assert coverage(line,strip,None)==dict(status='UNKNOWN')


if __name__=='__main__':
    check_grid()
    check_reference()
    print('grid and projection controls passed')
