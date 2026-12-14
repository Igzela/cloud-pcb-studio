"""Check mandatory slices, motion bounds and the saved single-object counterexamples."""
import json
from pathlib import Path
from shapely.geometry import Point
from open_feed_boxes import crossing, core

folder = Path(__file__).parent
for q in (16,64):
    bounds = (-1,-2,1,2)
    for start,expected in [((0,0),(0,0)),((3,1),(1,1)),((-4,4),(-1,2)),((0,-4),(0,-2))]:
        assert crossing(Point(start),bounds).equals(Point(expected))
    assert core(bounds,2,q).is_empty
    shadow = core(bounds,3,q)
    assert shadow.contains(Point(0,0))
    assert not shadow.contains(Point(1,1))
    for x in (-1,0,1):
        for y in (-2,0,2):
            assert shadow.difference(Point(x,y).buffer(3,quad_segs=q)).area < 1e-12
    ablation = json.loads((folder/f'open_feed_ablation{q}.json').read_text())
    motion = json.loads((folder/f'open_feed_boxes{q}.json').read_text())
    assert ablation['source']==motion['source']
    for a,m in zip(ablation['results'],motion['results'],strict=True):
        assert a['middle']==m['middle']
        t = {r['mode']:r for r in a['trials']}
        assert t['full']['forced']==t['surface+return+barrel']['forced']
        for name in ('none','return'):
            assert t[name]['forced']['via_area']>0 and not t[name]['forced']['edge']
        for name in ('surface','barrel','full'):
            assert t[name]['reserved']['via_area']>0
            assert t[name]['forced']['distance_to_other']>m['copper_contact_mm']
            assert t[name]['forced']['distance_to_via']>m['via_contact_mm']
        assert m['remaining']
        for case in [m['fixed'],m['coarse'],m['pad_overlap'],*m['remaining']]:
            assert not case['rail']['edge']
            assert case['rail']['distance_to_other']>m['copper_contact_mm']
            assert case['rail']['distance_to_via']>m['via_contact_mm']
print('motion and ablation controls passed')
