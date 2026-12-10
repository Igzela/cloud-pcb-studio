"""Digest complete LVS reports of the seven hash-pinned exposed boards."""
import hashlib
import json
from pathlib import Path
import sys

from kiutils.board import Board
from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs, audit_general_board


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def audit_digest(report):
    return hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()


root = Path(sys.argv[1])
manifest = root / 'artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape/manifest.json'
expected = '7309e96543ef15e2d5c2fa1afe3e53f37665e7d9bbe80f76fa3940542f46c418'
if sha(manifest) != expected:
    raise ValueError('frozen manifest changed')
records = read(manifest)['cases']
if {row['id'] for row in records} != {'case1', 'case2', 'case3', 'case4', 'case5', 'case10', 'case11'}:
    raise ValueError('unexpected exposed case set')
output = {}
for case in records:
    entry = Path(case['outdir'])
    pcb, spec, report = (root / entry / name for name in
                         ('routed.kicad_pcb', 'effective_spec.json', 'blind_run_report.json'))
    for path in (pcb, spec, report):
        if sha(path) != case['artifacts'][str(path.relative_to(root))]:
            raise ValueError(f'frozen evidence mismatch: {path}')
    source = read(report)
    board = Board.from_file(str(pcb))
    offset_count = sum(
        1 for footprint in board.footprints for pad in footprint.pads
        if pad.drill is not None and pad.drill.offset is not None
        and (pad.drill.offset.X != 0 or pad.drill.offset.Y != 0)
    )
    legacy = _check_kicad_drc_and_lvs(pcb)
    general = audit_general_board(board, read(spec), source['placed_positions'], source['keepouts'])
    output[case['id']] = dict(pcb_sha256=sha(pcb), nonzero_pad_offsets=offset_count,
                              legacy_lvs_sha256=audit_digest(legacy), general_lvs_sha256=audit_digest(general),
                              lvs_opens=len(general['lvs_opens']), lvs_shorts=len(general['lvs_shorts']))
print(json.dumps(dict(manifest_sha256=expected, cases=output), indent=2))
