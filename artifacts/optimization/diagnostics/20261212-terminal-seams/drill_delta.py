"""Compare alternate Excellon dialects. Distances explain failures but never waive them."""
import json
import sys
from pathlib import Path
from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drill_files
from terminals import run


def max_shift(a,b):
    return max(abs(x-y) for key in ('start_mm','end_mm') for x,y in zip(a[key],b[key]))


def shifts(group):
    remaining = [v['drill'] for v in group['unexpected'] for _ in range(v['count'])]
    measured = []
    for v in group['missing']:
        for _ in range(v['count']):
            a = v['drill']
            choices = sorted((max_shift(a,b),i) for i,b in enumerate(remaining)
                             if a['diameter_mm']==b['diameter_mm'] and
                             (a['start_mm']==a['end_mm'])==(b['start_mm']==b['end_mm']))
            assert choices and (len(choices)==1 or choices[1][0]>choices[0][0])
            gap,index = choices[0]
            b = remaining.pop(index)
            measured.append(dict(expected=a,observed=b,coordinate_delta_mm=round(gap,8)))
    assert not remaining
    return measured


root = Path(sys.argv[1])
reports = {}
for folder in sorted(root.iterdir()):
    if not folder.is_dir():
        continue
    board = folder/'board.kicad_pcb'
    route = folder/'route'
    route.mkdir()
    run('export','drill','--excellon-separate-th','--excellon-oval-format','route','-o',str(route)+'/',board)
    first,second = [audit_fabrication_drill_files(board,f/'board-PTH.drl',f/'board-NPTH.drl',y_flip_mm=0)
                    for f in (folder,route)]
    assert first['status']==second['status']=='FAIL' and first['groups']==second['groups']
    reports[folder.name] = dict(status=first['status'],alternate=first['input_sha256'],route=second['input_sha256'])
    if folder.name=='control':
        groups = first['groups']
        for k,g in groups.items():
            delta = shifts(g)
            reports['control'][k] = delta
            print(k,len(delta),max(v['coordinate_delta_mm'] for v in delta),file=sys.stderr)
    else:
        reports[folder.name]['groups'] = first['groups']
for name,row in reports.items():
    if name!='control':
        assert row.pop('groups')==groups
print(json.dumps(reports,indent=2,sort_keys=True))
