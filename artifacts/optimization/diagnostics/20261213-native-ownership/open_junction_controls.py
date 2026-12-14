from shapely.geometry import LineString, Point
from open_junction import anchors

def segment(a,b,layer='inner'):
    return LineString([a,b]),.15,layer

cut = [segment((0,0),(1,0)), segment((2,0),(1,0))]
for retained,count in (([],2),([segment((1,0),(1,2))],3),
                       ([segment((1,0),(1,2),'top')],2),
                       ([(Point(1,0),.21,'*.Cu')],3),
                       ([segment((1,-1),(1,1))],3)):
    assert len(anchors(cut,retained)['inner'])==count
print('junction controls passed')
