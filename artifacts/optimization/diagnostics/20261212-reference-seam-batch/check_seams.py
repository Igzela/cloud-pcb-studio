"""Synthetic controls for the experimental fill screening."""
from pathlib import Path
from tempfile import TemporaryDirectory
from kiutils.board import Board
from kiutils.items.common import Net, Position
from kiutils.items.brditems import Via
from kiutils.items.zones import Zone, FilledPolygon
from seams import screen


def square(x,y):
    return FilledPolygon(layer='F.Cu', coordinates=[
        Position(X=x+dx,Y=y+dy) for dx,dy in ((0,0),(1,0),(1,1),(0,1))])


def sample(path, x, y, net=1):
    pcb = Board(version='20240108', generator='seam_control',
                nets=[Net(number=1, name='GND'),Net(number=2,name='OTHER')])
    pcb.zones=[Zone(net=1, netName='GND', layers=['F.Cu'],
                    filledPolygons=[square(0,0), square(x,y)])]
    pcb.traceItems=[Via(position=Position(X=.5,Y=.5), size=.4, drill=.2,
                        layers=['F.Cu','B.Cu'], net=net, tstamp='b21a4bda-d502-43cd-872c-36cf5001dc21')]
    pcb.to_file(str(path))
    return len(screen(path)['candidates'])


with TemporaryDirectory() as tmp:
    path=Path(tmp)/'fixture.kicad_pcb'
    assert sample(path,1,0)==1
    assert sample(path,1.000001,0)==0
    assert sample(path,1,1)==0
    assert sample(path,1,0,2)==0
    assert sample(path,.99,0)==0
    print('Five seam controls passed')
