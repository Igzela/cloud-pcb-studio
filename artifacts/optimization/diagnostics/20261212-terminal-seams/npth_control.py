"""Add one mechanical hole, then challenge the file grouping and hole count."""
import json
from pathlib import Path
import subprocess
import sys

from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drill_files

root = Path(sys.argv[1])
out = root/'mechanical'
out.mkdir()
board = out/'test.kicad_pcb'
raw = (root/'whole/board.kicad_pcb').read_text()
board.write_text(raw.rstrip()[:-1]+'''
 (footprint "Mount" (layer "F.Cu") (at 10 0.5)
   (property "Reference" "H1" (at 0 2) (layer "F.SilkS") hide)
   (pad "" np_thru_hole circle (at 0 0) (size 0.4 0.4) (drill 0.4) (layers "*.Cu" "*.Mask"))))''')
subprocess.run(['kicad-cli','pcb','export','drill','--excellon-separate-th','-o',str(out)+'/',str(board)],
               check=True,timeout=20,stdout=subprocess.DEVNULL)
pth,npth = out/'test-PTH.drl',out/'test-NPTH.drl'
empty = root/'whole/board-NPTH.drl'
results = {}
for name,a,b in [('native',pth,npth),('swapped',npth,pth),('missing',pth,empty)]:
    results[name] = audit_fabrication_drill_files(board,a,b,y_flip_mm=0)
print(json.dumps(results,indent=2))
assert [r['status'] for r in results.values()]==['PASS','UNKNOWN','FAIL']
