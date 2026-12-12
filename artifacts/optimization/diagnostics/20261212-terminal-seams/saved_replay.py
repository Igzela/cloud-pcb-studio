"""Compare both board gates and verify archived drill hits without running a router."""
from pathlib import Path
import sys
import json

from kiutils.board import Board
from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drill_files
from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs, audit_general_board

root = Path(sys.argv[1])
results = {}
for number in (1,2,3,4,5,10,11):
    folder = root/f'case{number}'
    path = folder/'routed.kicad_pcb'
    spec = json.loads((folder/'effective_spec.json').read_text())
    pcb = Board.from_file(str(path))
    drills = audit_fabrication_drill_files(path,folder/'gerbers/PTH.drl',folder/'gerbers/NPTH.drl',
                                           y_flip_mm=spec['board_outline_mm']['height'])
    legacy = _check_kicad_drc_and_lvs(path)
    general = audit_general_board(pcb,{'components':[]},{},[])
    result = dict(drills=drills['status'])
    for label,row in [('saved',legacy),('general',general)]:
        result[label] = dict(opens=sorted(r['net'] for r in row['lvs_opens']),
                             shorts=row['lvs_shorts'],vip_count=len(row['via_in_pad_violations']))
    results[folder.name] = result
    print(folder.name,drills['status'],[(result[n]['opens'],len(result[n]['shorts'])) for n in ('saved','general')],file=sys.stderr)
print(json.dumps(results,indent=2))
