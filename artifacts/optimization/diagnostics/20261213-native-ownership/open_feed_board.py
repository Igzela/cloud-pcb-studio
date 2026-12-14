"""Write incomplete diagnostic arms to new scratch directories only."""
from collections import Counter
from itertools import pairwise
import json
from pathlib import Path
import sys
from uuid import uuid5,NAMESPACE_URL

from kiutils.items.brditems import Segment,Via
from open_feed import evaluate
from ownership import inventory,digest
from stitch_anchor import require


def generate(root,folder,q,out):
    out.mkdir()
    src = root/'routed.kicad_pcb'
    raw = src.read_text()
    modern = raw.replace('(fill yes (mode solid)','(filled_areas_thickness no) (fill yes')
    (out/'control.kicad_pcb').write_text(modern)
    require(inventory(src)==inventory(out/'control.kicad_pcb'),'conversion drift')
    def write(board,rows,jobs,work,before,rail,rule,origin,front,gap,res,middle,case,lines):
        names = {n.number:n.name for n in board.nets}
        ids = {v:k for k,v in names.items()}
        def canonical(points,layer,r):
            return (tuple(sorted(tuple(round(c,6) for c in p) for p in points)),layer,round(r,6))
        keep = {n:Counter(canonical(g.coords,l,r) for g,r,l in group)
                for n,group in rows.items() if n}
        drop = set()
        for item in board.traceItems:
            name = names[item.net]
            if name not in keep:
                continue
            if isinstance(item,Segment):
                key = canonical([(item.start.X,item.start.Y),(item.end.X,item.end.Y)],item.layer,item.width/2)
            elif isinstance(item,Via):
                key = canonical([(item.position.X,item.position.Y)],'*.Cu',item.size/2)
            else:
                raise ValueError('unsupported route')
            if keep[name][key]:
                keep[name][key]-=1
            else:
                drop.add(item.tstamp)
        require(not any(+v for v in keep.values()), 'unmatched retained copper')
        removed = [l for l in modern.splitlines() if l.startswith(('  (segment ','  (via '))
                   and any(f'(tstamp {t})' in l for t in drop)]
        require(len(removed)==len(drop)==len(case['keys'])+5, 'unexpected edit scope')
        base = '\n'.join(l for l in modern.splitlines() if l not in removed).rstrip()
        require(base.endswith(')'), 'bad source')
        added = []
        def add(text):
            uid = uuid5(NAMESPACE_URL,text)
            added.append(f'  ({text} (tstamp {uid}))')
        def xy(p):
            return ' '.join(f'{c:.6f}' for c in p)
        for key,points in lines.items():
            if points is None:
                continue
            name,l,w,_,_ = jobs[key]
            for a,b in pairwise(points):
                require(xy(a)!=xy(b),'zero length')
                add(f'segment (start {xy(a)}) (end {xy(b)}) (width {w}) (layer "{l}") (net {ids[name]})')
        for k,p in zip(('near','far','adjacent'),case['centers'],strict=True):
            name = jobs[k][0]
            add(f'via (at {xy(p)}) (size {rule["size"]}) (drill {rule["drill"]}) (layers "F.Cu" "B.Cu") (net {ids[name]})')
        dest = out/(middle+'.kicad_pcb')
        with dest.open('x') as f:
            f.write(base[:-1]+'\n'.join(added)+'\n)\n')
        previous,current = inventory(src),inventory(dest)
        require((previous-current).total()==len(drop) and (current-previous).total()==len(added),
                'unexpected trace delta')
        return dict(layer=middle,source=digest(dest),removed=len(drop),added=len(added),missing=rail)
    result = evaluate(root,folder,q,write)
    result['control'] = digest(out/'control.kicad_pcb')
    return result


if __name__=='__main__':
    print(json.dumps(generate(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3]),Path(sys.argv[4])),indent=2))
