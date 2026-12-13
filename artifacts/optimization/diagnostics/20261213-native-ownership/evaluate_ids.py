"""Compare every net union using the same within-treatment reference; no best-case selection."""
from pathlib import Path
import json,sys
from island import digest,read
from ownership import inventory,compare
from kiutils.utils.sexpr import parse_sexp

root=Path(sys.argv[1])/(sys.argv[2] if len(sys.argv)>2 else 'permutations')
manifest=json.loads((root/'manifest.json').read_text())
before=inventory(root/'tied-0.kicad_pcb')
result={}
for mode in ('tied','power'):
    for i in range(len(manifest['variants'])//2):
        name=f'{mode}-{i}'
        folder=root/name
        saved=folder/'refilled.kicad_pcb'
        row=manifest['variants'][name]
        assert row['input']==digest(folder/'input.kicad_pcb')
        assert compare(before,inventory(saved))['status']=='MATCH'
        found={}
        for node in parse_sexp(saved.read_text())[1:]:
            if not isinstance(node,list) or node[0]!='zone':
                continue
            p={x[0]:x[1] for x in node if isinstance(x,list) and len(x)>1}
            if p.get('layer')=='In2.Cu':
                found[p['net_name']]=p['uuid']
                assert p.get('priority',0)==int(mode=='power' and p['net_name']!='GND')
        assert found==row['ids']
        path,=folder.glob('*.g2')
        regions,full=read(path)
        assert regions.keys()==found.keys()
        if i==0:
            ref=full
        result[name]=dict(cam=digest(path),saved=digest(saved),areas={k:g.area for k,g in regions.items()},
                          full_delta_mm2={k:g.symmetric_difference(ref[k]).area for k,g in full.items()},
                          overlap={a+' / '+b:full[a].intersection(full[b]).area for a in full for b in full if a<b})
        print(name,[round(regions[k].area,4) for k in sorted(regions)],file=sys.stderr)
print(json.dumps(dict(manifest=manifest,results=result),indent=2))
