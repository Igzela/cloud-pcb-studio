"""Attribute opposing-pour intersections to actual plotted primitives."""
import json
from collections import Counter
from pathlib import Path
import sys
from island import read,GerberFile,Region,_gerbonara_obj_to_shapely
from ownership import digest

root=Path(sys.argv[1])
results={}
for arm in ['test11','separate-priority1','separate-priority2','holes-priority1','holes-priority2']:
    folder=root/arm
    drc=folder/('refilled-1.json' if arm=='test11' else 'drc.json')
    report=json.loads(drc.read_text())
    path,=(folder/'refilled').glob('*.g2')
    regions,full=read(path)
    hits=[]
    for obj in GerberFile.open(path).objects:
        if isinstance(obj,Region):
            continue
        net,=obj.attrs['.N']
        for other,area in regions.items():
            if net==other:
                continue
            overlap=_gerbonara_obj_to_shapely(obj).intersection(area)
            if not overlap.is_empty and overlap.area>1e-8:
                hits.append(dict(net=net,pour=other,kind=type(obj).__name__,area=overlap.area,
                                 bounds=overlap.bounds))
    row=results[arm]=dict(drc_sha256=digest(drc),opens=len(report['unconnected_items']),
                          violations=Counter((v['severity']+':'+v['type']) for v in report['violations']),
                          hits=hits)
    print(arm,Counter((h['net'],h['pour'],h['kind']) for h in hits),file=sys.stderr)
print(json.dumps(results,indent=2))
