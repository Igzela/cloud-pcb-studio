import sys
import json
from pathlib import Path
from collections import Counter
from kiutils.board import Board
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs
from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory
from ownership import digest

root,base=map(Path,sys.argv[1:])
results={}
for i in (5,1,2,3,4,10,11):
    folder=root/f'test{i}'
    source=base/f'case{i}'
    spec=json.loads((source/'effective_spec.json').read_text())
    original=source/'routed.kicad_pcb'
    row=results[f'case{i}']={'original_sha256':digest(original)}
    assert original.read_bytes().replace(b'(fill yes (mode solid)',b'(filled_areas_thickness no) (fill yes') == (folder/'input.kicad_pcb').read_bytes()
    for stage in ('input','refilled'):
        path=folder/(stage+'.kicad_pcb')
        pcb=Board.from_file(str(path))
        if stage=='input':
            before=pcb
        measured=measure_differential_paths(pcb,spec)
        saved=_check_kicad_drc_and_lvs(path)
        row[stage]=dict(pairs=measured,terminals=audit_terminal_inventory(pcb,spec),
                        opens=saved['lvs_opens'],shorts=saved['lvs_shorts'],vip=saved['via_in_pad_violations'])
        print(i,stage,len(saved['lvs_opens']),len(saved['lvs_shorts']),len(saved['via_in_pad_violations']),flush=True,file=sys.stderr)
    row['pairs_identical']=row['input']['pairs']==row['refilled']['pairs']
    delta=compare_reference_pours(before,pcb,'GND')
    row['ground']={layer:{k:v for k,v in item.items() if k in ('status','change_mm2','issues')} for layer,item in delta['layers'].items()}
    (folder/'replay.json').write_text(json.dumps(row,indent=2))
print(json.dumps(results,indent=2))
