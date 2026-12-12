"""Replay only independent connectivity and via-in-pad checks on both boards."""
from pathlib import Path
import json
import sys

from control import Board, CASES, digest
from cloud_pcb.verify_gate.gerber_drc import audit_general_board


def audit(path):
    data = audit_general_board(Board.from_file(str(path)), {'components': []}, {}, [])
    return {k: data[k] for k in ('lvs_opens', 'lvs_shorts', 'via_in_pad_violations')}


run, out = map(Path, sys.argv[1:])
for case in CASES:
    folder = out/case
    if not (folder/'report.json').exists():
        continue
    destination = folder/'electrical.json'
    if destination.exists():
        continue
    result = json.loads((folder/'report.json').read_text())
    before = run/case/'routed.kicad_pcb'
    after = folder/'final.kicad_pcb'
    if digest(before) != result['control']['source'] or digest(after) != result['trials'][-1]['sha256']:
        raise ValueError('Board mismatch')
    pair = dict(original=audit(before), final=audit(after))
    destination.write_text(json.dumps(pair, indent=2)+'\n')
    print(case, pair['original'] == pair['final'], [len(v) for v in pair['final'].values()], flush=True)
