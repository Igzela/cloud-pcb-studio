import json
from collections import Counter
from pathlib import Path
import sys
root=Path(sys.argv[1])
reports={}
for idx in (1,2,3,4,5,10,11):
    folder=root/f'test{idx}'
    replay=json.loads((folder/'replay.json').read_text())
    row=reports[folder.name]={}
    for stage in ['input','refilled']:
        runs=[]
        for i in (1,2):
            path=folder/f'{stage}-{i}.json'
            if not path.exists():
                runs.append({'status':'NOT_TESTED'})
                continue
            data=json.loads(path.read_text())
            runs.append(dict(violations=Counter(v['severity'] for v in data['violations']),
                             opens=[[item['description'] for item in r['items']] for r in data['unconnected_items']]))
        row[stage]=dict(runs=runs,skew=Counter(p['status'] for p in replay[stage]['pairs']['pairs']))
    print(idx,[(s,[(r.get('violations'),len(r.get('opens',[]))) for r in row[s]['runs']],row[s]['skew']) for s in row],file=sys.stderr)
print(json.dumps(reports,indent=2))
