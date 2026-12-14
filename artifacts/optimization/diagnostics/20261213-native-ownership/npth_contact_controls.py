"""Contact preservation controls on synthetic KiCad objects."""
from kiutils.board import Board
from kiutils.footprint import Footprint, Pad
from kiutils.items.brditems import Segment, Via
from kiutils.items.common import Net, Position
from shapely.geometry import LineString
from npth_contacts import filter_paths

p = lambda x,y: Position(X=x,Y=y)
pcb = Board.create_new()
pcb.nets = [Net(0,''),Net(1,'return')]
target = Segment(start=p(0,0), end=p(8,0), width=.2, layer='F.Cu', net=1)
bypass = LineString([(0,0),(1,0),(3,2),(5,2),(7,0),(8,0)])
original = LineString([(0,0),(8,0)])
for kind, x, y, expected in [
        ('trace',4,0,'lost_or_tangent'), ('trace',4,2,'new'),
        ('via',4,0,'lost_or_tangent'), ('via',4,2,'new'),
        ('pad',4,0,'lost_or_tangent'), ('pad',4,2,'new'),
        ('trace',0,0,None), ('via',8,0,None), ('pad',0,0,None),
        ('other_layer',4,0,None)]:
    pcb.traceItems = [target]
    pcb.footprints = []
    if kind == 'pad':
        fp = Footprint(entryName='test',position=p(x,y),properties={'Reference':'X'})
        fp.pads.append(Pad(number='1',type='smd',shape='rect',position=p(0,0),
                           size=p(.5,.5),layers=['F.Cu'],net=pcb.nets[1]))
        pcb.footprints.append(fp)
    elif kind == 'via':
        pcb.traceItems.append(Via(position=p(x,y),size=.5,drill=.25,net=1,layers=['F.Cu','B.Cu']))
    else:
        pcb.traceItems.append(Segment(start=p(x,y),end=p(x,y-.5),width=.15,
                                      layer='B.Cu' if kind=='other_layer' else 'F.Cu',net=1))
    accepted, issues = filter_paths(pcb,target,[original,bypass])
    if original not in accepted or (issues[0][0][1] if issues else None) != expected:
        raise AssertionError((kind,x,y,issues))
    print(kind,x,y,expected)

# One peer can be touched multiple times. Preserving the first junction is insufficient.
from npth_contacts import changes
from shapely.geometry import box

branch = LineString([(0,0),(6,2)]).buffer(.05)
straight = original.buffer(.05)
bent = bypass.buffer(.05)
for old, new, expected in [(straight, bent, 'new'), (bent, straight, 'lost_or_tangent'),
                            (bent, bent, None)]:
    issues = list(changes(old, new, [('branch',branch)]))
    if (issues[0][1] if issues else None) != expected:
        raise AssertionError((expected, issues))
    print('three contacts',expected)

whole = box(0,0,3,1)
halves = box(0,0,1,1).union(box(2,0,3,1))
for a,b in [(whole,halves),(halves,whole)]:
    if not list(changes(a,b,[('branch',whole)])):
        raise AssertionError('split or merged contact accepted')
print('split and merge blocked')
