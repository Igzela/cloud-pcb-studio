"""Independent saved-board checks for the same CAM-scored trials."""
import json
import sys
from pathlib import Path
from kiutils.board import Board
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs
from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory
from ownership import digest
from stitch_anchor import require

root, spec, evidence = map(Path,sys.argv[1:])
score = json.loads((root/'score.json').read_text())
require(digest(evidence)==score['plan']['source'], 'wrong source')
require(digest(spec)==json.loads(evidence.read_text())['files'][spec.name], 'wrong spec')
requirements = json.loads(spec.read_text())
rows = {}
for key,folder in [('control','control'),('trial','base-remove')]:
    board = root/folder/'filled.kicad_pcb'
    require(digest(board)==score['files'][key][board.name], 'board changed')
    pcb = Board.from_file(str(board))
    saved = _check_kicad_drc_and_lvs(board)
    rows[key] = dict(board=digest(board),pairs=measure_differential_paths(pcb, requirements),
                     terminals=audit_terminal_inventory(pcb, requirements),
                     opens=saved['lvs_opens'], shorts=saved['lvs_shorts'], vip=saved['via_in_pad_violations'])
print(json.dumps(dict(score=digest(root/'score.json'),same={k:rows['control'][k]==rows['trial'][k]
                 for k in rows['control'] if k!='board'},results=rows),indent=2,allow_nan=False))
