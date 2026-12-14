import sys,json
from pathlib import Path
from scripts.optimize_pcb import round_reference_pours

base=Path(sys.argv[1])/'artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape'
out={}
for case in (1,2,3,4,5,10,11):
    path=base/f'case{case}'/'routed.kicad_pcb'
    report=round_reference_pours(path,path)
    for layer in report['layers'].values():
        if 'fill_topology' in layer:
            topology=layer['fill_topology']
            assert topology['baseline_regions']==topology['candidate_regions']
            assert not topology['splits'] and not topology['merged_regions']
    out[f'case{case}']=report
print(json.dumps(out,indent=2))
