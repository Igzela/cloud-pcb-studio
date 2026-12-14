"""Synthetic window controls. Preserve same-net branches, clearance and width."""
from kiutils.board import Board
from kiutils.items.brditems import Segment
from kiutils.items.common import Net, Position
from kiutils.footprint import Footprint, Pad, DrillDefinition
from shapely.geometry import box, Point
from npth_window import window

def p(x,y):
    return Position(X=x,Y=y)


def track(a,b,net):
    return Segment(start=p(*a),end=p(*b),net=net,width=.16,layer='In2.Cu')


for mode in ('clear','blocked','branch','endpoint','other_layer'):
    board = Board.create_new()
    board.nets = [Net(0,''),Net(1,'signal'),Net(2,'foreign')]
    target = track((2,5),(10,5),1)
    hole = Footprint(entryName='mount',position=p(6,5),properties={'Reference':'H'})
    hole.pads.append(Pad(number='',type='np_thru_hole',shape='circle',position=p(0,0),
                         size=p(2,2),layers=['*.Cu'],drill=DrillDefinition(diameter=2)))
    board.footprints = [hole]
    board.traceItems = [target]
    if mode in ('blocked','other_layer'):
        crossing = track((5,0),(5,10),2)
        if mode=='other_layer':
            crossing.layer='B.Cu'
        board.traceItems.append(crossing)
    if mode=='branch':
        board.traceItems.append(track((5,5),(5,8),1))
    if mode=='endpoint':
        board.traceItems.append(track((1,5),(2,5),2))
    result,route = window(board,[target],box(0,0,12,10),[],{1:'signal',2:'foreign'},.20)
    if mode in ('clear','other_layer'):
        assert route and route.distance(Point(6,5)) >= 1.585
    elif mode=='endpoint':
        assert route is None and not result['start_free']
    else:
        assert route is None
        assert result['reason']==('contact change' if mode=='branch' else 'disconnected window')
    print(mode, result.get('reason','checked'))
