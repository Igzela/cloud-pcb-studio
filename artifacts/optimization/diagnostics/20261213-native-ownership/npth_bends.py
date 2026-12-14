"""Screen new straight runs including retained collinear extensions, without crossing forks."""
from collections import defaultdict
from math import dist
from pathlib import Path
import json
import sys

from ownership import inventory


def inspect(before, after):
    edges = defaultdict(list)
    for shape,net in after.elements():
        if shape[0]=='segment':
            _,layer,w,a,b = shape
            edges[net,layer,a].append((b,w))
            edges[net,layer,b].append((a,w))
    def extend(a,b):
        while len(edges[net,layer,b])==2:
            options = [(c,w) for c,w in edges[net,layer,b] if c!=a]
            if len(options)!=1:
                break
            c,w = options[0]
            u,v = (b[0]-a[0],b[1]-a[1]),(c[0]-b[0],c[1]-b[1])
            if u[0]*v[0]+u[1]*v[1]<=0:
                sharp.add((net,layer,b))
                break
            if w!=width or u[0]*v[1]!=u[1]*v[0]:
                break
            a,b = b,c
        return b
    sharp,short = set(),set()
    for shape,net in (after-before).elements():
        if shape[0]!='segment':
            raise ValueError('expected only new straight traces')
        _,layer,width,a,b = shape
        p,q = sorted([extend(a,b),extend(b,a)])
        if dist(p,q)<width:
            short.add((net,layer,width,p,q))
    return dict(shorter_than_width_nm=sorted(short),turn_at_least_90_deg_nm=sorted(sharp))


def controls():
    from collections import Counter
    def edge(a,b,w=100):
        return Counter({(('segment','L',w,a,b),'N'):1})
    left = edge((0,0),(200,0))
    stub = edge((200,0),(220,0))
    assert not any(inspect(left,left+stub).values())
    assert inspect(left,left+edge((200,0),(220,0),80))['shorter_than_width_nm']
    assert inspect(left,left+edge((200,0),(200,200)))['turn_at_least_90_deg_nm']
    assert not any(inspect(left,left+edge((200,0),(300,100))).values())


if __name__=='__main__':
    controls()
    root = Path(sys.argv[1])
    original = inventory(root/'joint/routed.kicad_pcb')
    print(json.dumps({arm:inspect(original,inventory(root/arm/'routed.kicad_pcb'))
                      for arm in sys.argv[2:]},indent=2))
