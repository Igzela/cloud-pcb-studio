"""Metamorphic checks for center, tangency, near misses and rotated subdivisions."""
import json
import math
from collections import Counter
from shapely.geometry import LineString, Point
from cloud_pcb.verify_gate.differential_paths import _unmodeled_contact

counts = Counter()
for degrees in range(0,360,5):
    c,s = math.cos(math.radians(degrees)),math.sin(math.radians(degrees))
    def xy(x,y):
        return (c*x-s*y,s*x+c*y)
    for r in (.15,.25,.35):
        for w in (.08,.16,.2):
            for gap in (-.01,0,.001):
                distance=r+w/2+gap
                for cuts in ([-1,1],[-1,0,1],[-1,-.1,.1,1]):
                    lines=[(LineString([xy(a,distance),xy(b,distance)]),w) for a,b in zip(cuts,cuts[1:])]
                    for anchored in (False,True):
                        if anchored:
                            lines.append((LineString([xy(-1,0),(0,0)]),w))
                        expected = gap<=0
                        actual = _unmodeled_contact(lines,Point(0,0),2*r,anchored)
                        if actual!=expected:
                            raise AssertionError((degrees,r,w,gap,cuts,anchored))
                        counts['possible_contact' if actual else 'separated']+=1
    for direction in (-1,1):
        offsets=[0,.02,.07,.14,.21,.25,1][::direction]
        parts=[(LineString([xy(a,0),xy(b,0)]),.16) for a,b in zip(offsets,offsets[1:])]
        if _unmodeled_contact(parts,Point(0,0),.5,True):
            raise AssertionError((degrees,direction))
        counts['local_subdivision']+=1
print(json.dumps(counts,indent=2))
