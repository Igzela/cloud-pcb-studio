"""Reintroduce an omitted via branch at both loose ends, inside unresolved dual boxes."""
from collections import Counter
from pathlib import Path
import json
import sys
from shapely.geometry import Point, Polygon
from open_dual import evaluate, extend, screen
from ownership import digest
from stitch_anchor import require


def branch(net,removed,front,via):
    center, = [g for g,r,l in removed if l=='*.Cu' and r==via]
    rear, = {l for g,r,l in removed}-{front,'*.Cu'}
    radius, = {r for g,r,l in removed if l!='*.Cu'}
    def terminal(layer):
        edges = [g for g,r,l in removed if l==layer]
        ends = Counter(p for edge in edges for p in edge.coords)
        require(ends[center.coords[0]]==1 and max(ends.values())<=2,'not an open chain')
        end, = [Point(p) for p,count in ends.items() if count==1 and p!=center.coords[0]]
        from shapely.ops import linemerge
        require(linemerge(edges).geom_type=='LineString','disconnected branch')
        return end
    return dict(front=(net,front,2*radius,terminal(front),center),rear=(rear,terminal(rear)))


def run(root,folder,q):
    spec = root/'effective_spec.json'
    outline = Polygon(json.loads(spec.read_text())['board_outline_mm']['vertices_mm'])
    require(outline.is_valid,'invalid outline')
    source = folder/f'open_dual_refine{q}.json'
    report = json.loads(source.read_text())
    release = folder/f'open_dual_release{q}.json'
    require(report['release']==digest(release),'release drift')
    edits = json.loads(release.read_text())
    def study(board,rows,jobs,work,before,rail,rule,origin,front,gap,q,middle,**kwargs):
        extension = extend(board,rows,jobs,work,before,rail,rule,origin,front,gap,q,middle)
        base = dict(rows)
        base[rail] = list(rows[rail])
        for m in extension['moves']:
            row, = [item for item in base[rail] if item[2]==front and
                    set(item[0].coords)=={tuple(m['start']),tuple(m['end'])}]
            base[rail].remove(row)
        saved, = [row for row in report['results'] if row['control']['middle']==middle]
        original, = [row for row in edits['results'] if row['control']['middle']==middle]
        trials = []
        for trial in saved['trials']:
            boxes = [r['bounds'] for r in trial['result']['records'] if r['reason']=='UNKNOWN']
            if not boxes:
                continue
            require(trial['index']=='all','unexpected partial deletion')
            net = trial['net']
            objects, = [t['reconnect'] for t in original['trials'] if t['net']==net]
            state = dict(base)
            state[net] = list(base[net])
            removed = []
            for obj in objects:
                row, = [(g,r,l) for g,r,l in state[net] if l==obj['layer'] and r==obj['radius']
                        and list(g.coords)==list(map(tuple,obj['coords']))]
                removed.append(row)
                state[net].remove(row)
            extra = branch(net,removed,front,rule['size']/2)
            for bounds in boxes:
                for span in (1,2,4):
                    extra_args = dict(**extra,boxes=bounds,outline=outline,span=span)
                    result = screen(board,state,jobs,rail,rule,origin,front,gap,q,middle,extension,
                                    depth=2,extra=extra_args)
                    trials.append(dict(net=net,boxes=bounds,span=span,result=result))
        require(trials,'no unresolved inputs')
        return dict(middle=middle,trials=trials)
    result = evaluate(root,folder,q,study)
    require(report['source']==result['source'],'different routes')
    return dict(**result,spec=digest(spec),refined=digest(source))


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3])),indent=2,allow_nan=False))
