"""Check all peers and validate branch endpoint extraction before trusting motion studies."""
from shapely.geometry import Point, LineString, box
from open_dual import surface
from open_triple import branch


def check_surface(q):
    starts = [Point(-1,i) for i in range(3)]
    paths = [(box(-2,i-.2,2,i+.2),p,.16,None) for i,p in enumerate(starts)]
    sites = [Point(1,i).buffer(.01) for i in range(3)]
    assert surface(sites,paths,.21,.125,q) is not None
    sites[-1] = Point(0,0).buffer(.01)
    paths[-1] = (box(-2,-2,2,3),starts[-1],.16,None)
    assert surface(sites[:2],paths[:2],.21,.125,q) is not None
    assert surface(sites,paths,.21,.125,q) is None
    assert surface(sites[::-1],paths[::-1],.21,.125,q) is None


def check_branch():
    def line(a,b,l):
        return LineString([(a,0),(b,0)]),.08,l
    rows = [(Point(0,0),.21,'*.Cu'),line(0,1,'F'),line(2,1,'F'),line(-1,0,'B')]
    data = branch('test',rows,'F',.21)
    assert data['front'][3].equals(Point(2,0))
    assert data['rear'][1].equals(Point(-1,0))
    for extra in ([line(1,4,'F')],[line(5,6,'F')],[rows[0]]):
        try:
            branch('test',rows+extra,'F',.21)
        except ValueError:
            continue
        raise AssertionError('accepted a fork, disconnected segment or second via')


if __name__=='__main__':
    for q in (16,64):
        check_surface(q)
    check_branch()
    print('triple geometry controls passed')
