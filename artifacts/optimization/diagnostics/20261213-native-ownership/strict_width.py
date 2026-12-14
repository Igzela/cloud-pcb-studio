"""Compare both direct contact area and diagnostic counts when requiring wider copper."""
from pathlib import Path
from collections import Counter
import json,sys
from kiutils.board import Board
from planes import traces,plane,delta,digest
from ownership import compare,inventory
from width_witness import witness

root,base=map(Path,sys.argv[1:])
rows={}
for n in (2,5,10):
    original=root/f'test{n}'
    modified=root/f'strict/test{n}'
    def measure(folder):
        pcb=folder/'refilled.kicad_pcb'
        board=Board.from_file(str(pcb))
        zone,=[z for z in board.zones if z.netName.endswith('GND') and z.layers==['In2.Cu']]
        gbr,=(folder/'refilled').glob('*.g2')
        drills=[(t=='PTH',folder/f'refilled/refilled-{t}.drl') for t in ('PTH','NPTH')]
        full,connected,hits=plane(gbr,drills,zone.netName)
        return dict(board=digest(pcb),cam=digest(gbr),minimum=zone.minThickness,area=full.area,
                    contact_area=connected.area,contacts=hits),full,connected
    a,old,prior=measure(original)
    b,new,updated=measure(modified)
    assert (a['minimum'],b['minimum'])==(.2,.21)
    ownership=compare(inventory(original/'refilled.kicad_pcb'),inventory(modified/'refilled.kicad_pcb'))
    assert ownership['status']=='MATCH'
    masks=traces(original/'input.kicad_pcb',json.loads((base/f'case{n}/effective_spec.json').read_text()))
    dic=rows[n]=dict(before=a,after=b,ownership=ownership,tracks={})
    for name,sides in masks.items():
        if 'B.Cu' not in sides:
            continue
        mask=sides['B.Cu']
        dic['tracks'][name]=dict(contact=delta(prior,updated,mask),
                                narrow_before=witness(old,mask,a['minimum']),
                                narrow_after=witness(new,mask,b['minimum']))
    for folder,label in ((original,'old'),(modified,'new')):
        drc=json.loads((folder/'check.json').read_text())
        dic[label]=dict(opens=len(drc['unconnected_items']),
                        counts=Counter(v['severity']+':'+v['type'] for v in drc['violations']))
    print(n,[sum(t['contact'][k] for t in dic['tracks'].values()) for k in ('lost','gained')],
          a['contact_area'],b['contact_area'],dic['old']['opens'],dic['new']['opens'],file=sys.stderr)
print(json.dumps(rows,indent=2))
