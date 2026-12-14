import json
from pathlib import Path
import sys
from scripts.optimize_pcb import round_reference_pours
results = {}
for n in (1,2,3,4,5,10,11):
    path = Path(sys.argv[1])/f'case{n}'/'routed.kicad_pcb'
    result = round_reference_pours(path,path)
    if result['issues']:
        raise ValueError(result['issues'])
    rows = {}
    for layer,data in result['layers'].items():
        if data['status'] == 'UNKNOWN':
            rows[layer] = data
            continue
        screen = data['contact_screen']
        assert screen['baseline']==screen['candidate']
        assert not any(data['fill_topology'][k] for k in ('splits','disappeared_regions','new_regions','merged_regions'))
        rows[layer] = screen['candidate']
    results[path.parent.name] = dict(net=result['net'],layers=rows)
    print(n,{k:len(v['isolated_regions']) if 'isolated_regions' in v else v for k,v in rows.items()},file=sys.stderr)
print(json.dumps(results,indent=2))
