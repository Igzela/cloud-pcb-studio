"""Relax foreign routing groups around a displaced rail. Never treat access as a repair."""
from pathlib import Path
import json
import sys

from shapely.geometry import box
from open_feed import assess, component, evaluate, mask, unavoidable
from ownership import digest
from stitch_anchor import require


def study(board, rows, jobs, work, before, rail, rule, origin, front, gap, q, middle, **kwargs):
    signal,_,width,start,end = jobs['near']
    adjacent = jobs['adjacent'][0]
    trials = []
    parts = before[adjacent][len(rows[adjacent]):]
    require([p[2] for p in parts]==[front,jobs["back"][1],"*.Cu"],"unexpected branch")
    labels = ("surface","return","barrel")
    variants = []
    for bits in range(8):
        indices = [i for i in range(3) if bits & (1<<i)]
        label = "+".join(labels[i] for i in indices) or "none"
        variants.append((label,dict(before,**{adjacent:rows[adjacent]+[parts[i] for i in indices]})))
    for mode,names in [('rail_only',{rail}), ('protected',{None,rail}),
                       ('adjacent',{None,rail,adjacent}), ('other',set(before)-{adjacent}),
                       ('full',set(before))]:
        state = {k:v for k,v in before.items() if k in names}
        variants.append((mode,state))
    for mode,state in variants:
        obstacles,_ = mask(board,state,signal,front,width,gap,q)
        region = component(box(-100,-100,100,100).difference(obstacles),start)
        require(region.contains(end),'lost signal endpoint')
        def forced(r):
            return unavoidable(region,start,end,r+width/2+gap,q)
        def probe(force):
            result = assess(board,state,rail,rule['width'],front,origin,gap,rule['size'],q,force)
            return result['overlap']
        trials.append(dict(mode=mode,objects=sum(map(len,state.values())),
                           reserved=probe(None),forced=probe(forced)))
    return dict(middle=middle,signal=signal,adjacent=adjacent,rail=rail,trials=trials)


if __name__=='__main__':
    root,folder,q = sys.argv[1:]
    folder = Path(folder)
    report = evaluate(Path(root),folder,int(q),study)
    ref = folder/f'open_feed{q}.json'
    prior = json.loads(ref.read_text())
    require(prior['source']==report['source'],'different path source')
    for row,base in zip(report['results'],prior['results'],strict=True):
        full = json.loads(json.dumps(row['trials'][-1]))
        require(row['middle']==base['middle'] and full['forced']==base['simultaneous']['overlap']
                and full['reserved']==base['reserved']['overlap'],'control mismatch')
    print(json.dumps(dict(**report,feed=digest(ref)),indent=2,allow_nan=False))
