"""Measure per-net regions from the two preserved native serializations, without assuming order."""
import sys,json
from pathlib import Path
from kiutils.utils.sexpr import parse_sexp
from island import read,digest
from ownership import compare,inventory

def zones(p):
    rows={}
    for obj in parse_sexp(p.read_text())[1:]:
        if not isinstance(obj,list) or obj[0]!='zone':
            continue
        props={e[0]:e[1] for e in obj[1:] if isinstance(e,list) and len(e)>1}
        if props.get('layer')=='In2.Cu':
            rows[props['net_name']]=dict(id=props['uuid'],width=props['min_thickness'],priority=props.get('priority',0))
    assert len(rows)==3 and len({r['id'] for r in rows.values()})==3
    return rows


root=Path(sys.argv[1])
original=inventory(root/'test2/input.kicad_pcb')
results={}
for src in ('test2','strict-test2'):
    initial=zones(root/src.replace('strict-','strict/')/'loaded.kicad_pcb')
    for mode in ('tied','power'):
        for width in (.2,.21):
            key=f'{src}-{mode}-{width}'
            folder=root/'identity'/key
            saved=folder/'refilled.kicad_pcb'
            metadata=zones(saved)
            for name,v in metadata.items():
                assert v['id']==initial[name]['id']
                assert v['width']==(width if name=='GND' else .2)
                assert v['priority']==int(mode=='power' and name!='GND')
            assert compare(original,inventory(saved))['status']=='MATCH'
            cam,=folder.glob('*.g2')
            pours,full=read(cam)
            row=results[key]=dict(board_sha256=digest(saved),cam_sha256=digest(cam),zones=metadata,
                                  areas={n:g.area for n,g in pours.items()},
                                  overlap={a+' / '+b:full[a].intersection(full[b]).area
                                           for a in full for b in full if a<b})
            print(key,{n:round(g.area,4) for n,g in pours.items()},row['overlap'],file=sys.stderr)
print(json.dumps(results,indent=2))
