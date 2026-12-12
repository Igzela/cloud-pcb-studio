"""Run with a directory of fresh four-layer coupon exports and a scratch directory."""
from pathlib import Path
import json
import sys
from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drill_files as audit

root, tmp = map(Path, sys.argv[1:])
tmp.mkdir()
report = {}
for board in sorted(root.glob('*/board.kicad_pcb')):
    files = [board.with_name(f'board-{name}.drl') for name in ('PTH','NPTH')]
    original = audit(board, *files, y_flip_mm=0)
    if original['status'] != 'PASS':
        raise ValueError(original)
    row = report[board.parent.name] = {'original': original}
    for label, indices in [('PTH', [0]), ('NPTH', [1]), ('both', [0,1])]:
        changed = files.copy()
        for i in indices:
            raw = files[i].read_bytes()
            if raw.count(b',1,4,') != 1:
                raise ValueError('expected one four-layer span')
            changed[i] = tmp / files[i].name
            changed[i].write_bytes(raw.replace(b',1,4,', b',1,2,'))
        result = audit(board, *changed, y_flip_mm=0)
        row[label] = {k: result[k] for k in ('status','error') if k in result}
if not report:
    raise ValueError('no coupons')
print(json.dumps(report, indent=2))
