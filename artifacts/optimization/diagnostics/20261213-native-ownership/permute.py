"""Freeze a single KiCad save and exhaust the six assignments of three inner-zone IDs."""
import itertools,json,sys
from pathlib import Path
from kiutils.utils.sexpr import parse_sexp
from island import digest

root=Path(sys.argv[1])
source=root/(sys.argv[2] if len(sys.argv)>2 else "test2")/"loaded.kicad_pcb"
raw=source.read_text()
ids={}
for node in parse_sexp(raw)[1:]:
    if not isinstance(node,list) or node[0]!='zone':
        continue
    prop={x[0]:x[1] for x in node if isinstance(x,list) and len(x)>1}
    if prop.get('layer')=='In2.Cu':
        assert not prop.get('priority')
        ids[prop['net_name']]=prop['uuid']
assert len(ids)==len(set(ids.values())) and len(ids) in (2,3)
out=root/(sys.argv[3] if len(sys.argv)>3 else "permutations")
out.mkdir()
manifest={'source':digest(source),'source_ids':ids,'variants':{}}
for pos,values in enumerate(itertools.permutations(sorted(ids.values()))):
    for mode in ('tied','power'):
        text=raw
        for j,old in enumerate(ids.values()):
            assert text.count(old)==1
            text=text.replace(old,f'__ZONE_{j}__')
        for j,new in enumerate(values):
            text=text.replace(f'__ZONE_{j}__',new)
        if mode=='power':
            name='(name "POWER_island")'
            assert text.count(name)==len(ids)-1
            text=text.replace(name,name+'\n\t\t(priority 1)')
        control=text.replace('\n\t\t(priority 1)','')
        for old in ids.values():
            control=control.replace(old,'ID')
        ref=raw
        for old in ids.values():
            ref=ref.replace(old,'ID')
        assert control==ref
        key=f'{mode}-{pos}'
        path=out/(key+'.kicad_pcb')
        path.write_text(text)
        manifest['variants'][key]=dict(input=digest(path),ids=dict(zip(ids,values,strict=True)))
(out/'manifest.json').write_text(json.dumps(manifest,indent=2))
