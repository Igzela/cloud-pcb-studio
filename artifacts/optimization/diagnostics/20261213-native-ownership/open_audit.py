"""Cross-check route ownership before comparing saved and native-refilled shorts."""
import json
from pathlib import Path
import sys

from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs
from ownership import digest, inventory
from stitch_anchor import require

base, donor, stages, evidence, closure, root = map(Path,sys.argv[1:])
data = json.loads(closure.read_text())
require(data['source']==digest(evidence), 'wrong evidence')
expected = json.loads(evidence.read_text())['boards'][:2]+[s['board'] for s in data['stages']]
results = {}
for name, source, sha in zip(['base','donor','stage0','stage1'],
                             [base,donor,stages/'stage0.kicad_pcb',stages/'stage1.kicad_pcb'],
                             expected,strict=True):
    require(digest(source)==sha, 'wrong source')
    dest = root/name/'base-remove'
    modern = dest/'input.kicad_pcb'
    require(source.read_bytes().replace(b'(fill yes (mode solid)',
            b'(filled_areas_thickness no) (fill yes')==modern.read_bytes(), 'wrong conversion')
    board = dest/'filled.kicad_pcb'
    require(inventory(source)==inventory(board), 'changed trace geometry or net')
    results[name] = dict(input=sha, modern=digest(modern), filled=digest(board),
                         audit=_check_kicad_drc_and_lvs(board))
print(json.dumps(dict(closure=digest(closure), results=results), indent=2, allow_nan=False))
