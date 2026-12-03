"""Cross-check the saved scratch candidate and the generated native drill files."""
import json
from pathlib import Path

from kiutils.board import Board

from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drills, read_fabrication_drill_file
from screen import ACTIVE, load_json, digest

here = Path(__file__).parent
pcb = here / 'in2-corridor.kicad_pcb'
pth, npth = (here / 'gerbers' / f'{group}.drl' for group in ('PTH', 'NPTH'))
outline = load_json(ACTIVE / 'effective_spec.json')['board_outline_mm']
dump = audit_fabrication_drills(Board.from_file(str(pcb)), read_fabrication_drill_file(pth),
                                read_fabrication_drill_file(npth), y_flip_mm=outline['height'])
dump['input_sha256'] = {str(path.relative_to(here)): digest(path) for path in (pcb, pth, npth)}
print(json.dumps(dump, indent=2))
