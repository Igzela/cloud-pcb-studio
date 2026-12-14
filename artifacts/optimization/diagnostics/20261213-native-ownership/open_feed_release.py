"""Locate foreign branches whose removal changes access. No removed net is counted as repaired."""
import json
import sys
from pathlib import Path
from shapely.geometry import box
from open_feed import evaluate, assess, unavoidable, component, mask
from ownership import digest
from stitch_anchor import require


def study(board,rows,jobs,work,before,rail,rule,origin,front,gap,q,middle,**kwargs):
    signal,_,w,start,end = jobs['near']
    reach = 4*rule['size']
    trials = []
    for name,group in rows.items():
        if not name or name in (rail,signal,jobs['adjacent'][0]):
            continue
        for mode in ('surface','barrel','all'):
            removed = [row for row in group if row[0].distance(origin)<=reach and
                       (mode=='all' or row[2]==(front if mode=='surface' else '*.Cu'))]
            if not removed:
                continue
            state = dict(before)
            state[name] = list(before[name])
            for obj in removed:
                state[name].remove(obj)
            obstacles,_ = mask(board,state,signal,front,w,gap,q)
            region = component(box(-100,-100,100,100).difference(obstacles),start)
            require(region.contains(end),'lost escape')
            def forced(r):
                return unavoidable(region,start,end,r+w/2+gap,q)
            result = assess(board,state,rail,rule['width'],front,origin,gap,rule['size'],q,forced)
            trials.append(dict(name=name,mode=mode,count=len(removed),access=result['overlap']))
    return dict(middle=middle,radius=reach,trials=trials)


if __name__=='__main__':
    root,folder,q = sys.argv[1:]
    report = evaluate(Path(root),Path(folder),int(q),study)
    report['feed'] = digest(Path(folder)/f'open_feed{q}.json')
    print(json.dumps(report,indent=2,allow_nan=False))
