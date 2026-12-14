"""A stub may join its own net, but never cross an unrelated barrier."""
from shapely.geometry import Point, LineString, box
from open_local import reconnect

area = box(0,0,8,3)
top = (area,{'split':box(3,0,4,3)})
free = (area,{})
start, far, adjacent, old = [Point(x,1) for x in (1,7,2,2.5)]
branch = [(LineString([(2.5,1),(5,1)]),.1,'inner')]
model = ('top',[start,far],{'top':top,'inner':free},free)


def options(inner, gap):
    alt = ('top',[adjacent,far],{'top':top,'inner':inner},free)
    return reconnect(model,alt,start,adjacent,set(),branch,old,gap)['options']


assert options(free,.6)['inner'][0]['pairwise_possible']
assert not options(free,10)['inner'][0]['pairwise_possible']
assert not options(top,.6)
print('return controls passed')
assert options(free,.6)['inner'][0]['witness'] is not None
assert options(free,10)['inner'][0]['witness'] is None
