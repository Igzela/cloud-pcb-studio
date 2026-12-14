"""Identify further rip-up costs; removed nets remain outstanding obligations."""
import json
from pathlib import Path
import sys
from open_dual import evaluate, extend, screen
from stitch_anchor import require


def sweep(board,rows,jobs,work,before,rail,rule,origin,front,gap,q,middle,targets=None,**kwargs):
    extension = extend(board,rows,jobs,work,before,rail,rule,origin,front,gap,q,middle)
    state = dict(rows)
    state[rail] = list(rows[rail])
    for m in extension['moves']:
        row, = [item for item in state[rail] if item[2]==front and
                set(item[0].coords)=={tuple(m['start']),tuple(m['end'])}]
        state[rail].remove(row)
    def probe(trial,depth=0):
        return screen(board,trial,jobs,rail,rule,origin,front,gap,q,middle,extension,depth)
    trials = []
    protected = {n for n,*_ in jobs.values()} | {None}
    for net,group in state.items():
        if net in protected:
            continue
        removed = [(g,r,l) for g,r,l in group if g.distance(origin)<=4*rule['size']]
        if not removed:
            continue
        if targets is not None:
            if net not in targets:
                continue
            for i,obj in enumerate(removed):
                trial = dict(state)
                trial[net] = list(group)
                trial[net].remove(obj)
                trials.append(dict(net=net,index=i,result=probe(trial,4)))
            trials.append(dict(net=net,index="all",result=probe(
                {**state,net:[o for o in group if o not in removed]},4)))
            continue
        trial = dict(state)
        trial[net] = [obj for obj in group if obj not in removed]
        require(len(group)==len(trial[net])+len(removed),'ambiguous removal')
        edits = [dict(layer=l,radius=r,coords=list(g.coords)) for g,r,l in removed]
        trials.append(dict(net=net,reconnect=edits,result=probe(trial)))
    return dict(control=probe(state),trials=trials)


if __name__=='__main__':
    root,folder,q = sys.argv[1:]
    report = evaluate(Path(root),Path(folder),int(q),sweep)
    ref = json.loads((Path(folder)/f'open_dual{q}.json').read_text())
    require(ref['source']==report['source'] and ref['results']==json.loads(json.dumps(
        [r['control'] for r in report['results']])),'control drift')
    print(json.dumps(report,indent=2,allow_nan=False))
