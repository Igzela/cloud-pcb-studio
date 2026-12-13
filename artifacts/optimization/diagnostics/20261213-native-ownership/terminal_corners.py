"""Quantify conservative corner flags against an analytic rounded-rectangle distance."""
from collections import Counter
import json
import math
from types import SimpleNamespace
from kiutils.items.brditems import Segment
from kiutils.items.common import Position
from cloud_pcb.verify_gate.differential_paths import _other_pad_contacts


def sweep(shape,w,h,r):
    counts=Counter()
    for angle in range(0,360,15):
        pad=SimpleNamespace(type='thru_hole',shape=shape,roundrectRatio=.25,position=Position(angle=angle),
                            size=Position(X=w,Y=h), net=SimpleNamespace(number=1))
        # In the pad-local first quadrant, the nearest trace point is its
        # start. The local trace extends horizontally away from the pad.
        def position(x,y):
            c,s=math.cos(math.radians(angle)),math.sin(math.radians(angle))
            return Position(X=c*x+s*y,Y=-s*x+c*y)
        for i in range(1,17):
            for j in range(1,11):
                x,y=i*.05,j*.05
                distance=math.hypot(max(0,x-w/2+r),max(0,y-h/2+r))-r
                actual=distance<=.1+1e-9
                trace=Segment(start=position(x,y),end=position(x+1,y),width=.2,layer='B.Cu',net=1)
                guard=_other_pad_contacts(SimpleNamespace(traceItems=[trace]),pad,(0,0),'F.Cu')
                if actual and not guard:
                    raise AssertionError((angle,shape,x,y))
                counts['contact' if actual else 'extra_unknown' if guard else 'separate']+=1
    return counts


if __name__=='__main__':
    print(json.dumps({name:sweep(name,*dims) for name,dims in {
        'circle':(.6,.6,.3),'rect':(1.2,.6,0),'oval':(1.2,.6,.3),
        'roundrect':(1.2,.6,.15)}.items()},indent=2))
