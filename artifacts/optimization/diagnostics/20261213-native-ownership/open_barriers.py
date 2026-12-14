"""Remove obstacle classes only to attribute a cross-section cut, never to route a candidate."""
import json
from pathlib import Path
import sys
from shapely.geometry import box, LineString
from open_paths import run, mask, envelope
from ownership import digest


def study(board,rows,jobs,radius,gap,boxes,q,middle,keys):
    front = jobs['near'][1]
    net = jobs['near'][0]
    other = jobs['adjacent'][0]
    power, = {n for n,l,*_ in jobs.values() if n not in (net,other)}
    # Include board exterior to avoid a cut created solely by local clipping.
    domain = box(-1000,-1000,1000,1000)
    def evaluate(traces,via_boxes,clearance):
        free = {}
        for n,l,w,_,_ in jobs.values():
            if l==front and n in (net,power):
                blocked,_ = mask(board,traces,n,l,w,clearance,q)
                free[n,l,w,0] = domain.difference(blocked)
        return envelope(jobs,free,radius,clearance,via_boxes,q)
    def select(kind):
        return {n:[o for o in group if o[2]==kind] for n,group in rows.items()}
    arms = dict(full=evaluate(rows,boxes,gap),
                no_adjacent_barrel=evaluate(rows,boxes[:1],gap),
                no_saved_traces=evaluate(select('*.Cu'),boxes,gap),
                no_saved_vias=evaluate(select(front),boxes,gap),
                pads_and_new_barrels=evaluate({},boxes,gap),
                relaxed_by_one_um=evaluate(rows,boxes,gap-.001))
    cut = arms["full"]
    candidates = []
    if cut["status"]=="CUT":
        probe = LineString([(cut["x"],y) for y in cut["y"]])
        for owner,group in rows.items():
            if owner is None:
                continue
            for i,(g,r,layer) in enumerate(group):
                if layer!=front or probe.distance(g)>r+gap+max(w for _,_,w,_,_ in jobs.values())/2+0.5:
                    continue
                changed = dict(rows)
                changed[owner] = group[:i]+group[i+1:]
                candidates.append(dict(net=owner,axis=list(g.coords),width=2*r,
                                       outcome=evaluate(changed,boxes,gap)))
    grouped = {n:evaluate({k:v if k!=n else [r for r in v if r[2]!=front] for k,v in rows.items()},boxes,gap)
               for n in sorted({item["net"] for item in candidates})}
    return dict(keys=keys,middle=middle,arms=arms,individual=candidates,whole_surface=grouped)


if __name__=='__main__':
    root,folder,q = sys.argv[1:]
    result = run(Path(root),Path(folder),int(q),study)
    result['paths'] = digest(Path(folder)/f'open_paths{q}.json')
    print(json.dumps(result,indent=2,allow_nan=False))
