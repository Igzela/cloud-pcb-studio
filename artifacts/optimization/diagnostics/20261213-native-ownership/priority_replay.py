"""Replay reference-zone reports on saved exposed boards and native ID controls."""
from pathlib import Path
import json
import sys
from kiutils.board import Board
from cloud_pcb.general_solver.run_blind import _plane_ground_net
from cloud_pcb.verify_gate.reference_pours import _refill_priority,compare_reference_pours
from island import digest

root,base=map(Path,sys.argv[1:])
report={'permutations':{},'boards':{}}
for mode in ('tied','power'):
    for index in range(6):
        arm=f'{mode}-{index}'
        path=root/'permutations'/arm/'refilled.kicad_pcb'
        pcb=Board.from_file(str(path))
        result=_refill_priority(pcb,'GND','In2.Cu')
        assert result['status']==('TIED' if mode=='tied' else 'NO_TIES')
        assert len(result['ties'])==(2 if mode=='tied' else 0)
        report['permutations'][arm]=dict(board=digest(path),screen=result)
for number in (1,2,3,4,5,10,11):
    path=base/f'case{number}/routed.kicad_pcb'
    board=Board.from_file(str(path))
    name=_plane_ground_net(board).name
    result=compare_reference_pours(board,board,name)
    rows=report['boards'][number]=dict(board=digest(path),ground=name,layers={})
    for layer,metrics in result['layers'].items():
        screen=metrics['refill_priority']['baseline']
        assert screen==metrics['refill_priority']['candidate']
        rows['layers'][layer]=dict(saved_status=metrics['status'],screen=screen)
        if screen['status']!='NO_TIES':
            print(number,layer,screen,file=sys.stderr)
print(json.dumps(report,indent=2))
