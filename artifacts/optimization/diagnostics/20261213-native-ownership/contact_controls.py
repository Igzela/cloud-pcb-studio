"""Synthetic neck, assigned metal, drill and shared-edge controls."""
from pathlib import Path
import tempfile
from shapely.geometry import box, GeometryCollection, Point, LineString
from contact_variants import candidate_losses,area_only,score

with tempfile.TemporaryDirectory() as tmp:
    f=Path(tmp)/'plate.drl'
    f.write_text('M48\nMETRIC\nT1C0.300\n%\nT1\nX1.0Y1.0\nM30\n')
    left,right=box(0,0,2,2),box(3,0,5,2)
    trace=box(1.9,.85,3.1,1.15)
    probe=Point(4,1)
    for w in (.19,.21):
        plane=left.union(right).union(box(2,1-w/2,3,1+w/2))
        for fixed in (Point().buffer(0),trace):
            for plated in (False,True):
                before,variants=candidate_losses(plane,fixed,Point().buffer(0),[(plated,f)],.2,.22,.2)
                assert before.contains(probe)==plated
                for key in ('reconnect','open_all'):
                    assert variants[key].covers(probe)==(plated and fixed.is_empty and w<.2)
                if plated and not fixed.is_empty and w<.2:
                    assert variants['previous'].covers(probe)
    for end in (2.99,3.01):
        bridge=box(1.9,.85,end,1.15)
        start,loss=candidate_losses(left.union(right),bridge,Point().buffer(0),[(True,f)],.2,.22,.2)
        assert start.contains(probe)==(end>3)
    mixed=GeometryCollection([left,LineString([(2,0),(3,0)]),Point(4,1)])
    assert area_only(mixed).equals(left)
    stats=score(left,right,{'hit':mixed},[box(-1,-1,6,3)])
    assert stats['variants']['hit']==dict(common=4.,missed=0.,false_alarm=0.)
print('contact controls passed')
