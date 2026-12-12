"""Replay exposed boards and remove exactly one declared pad net on temporary copies."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from kiutils.board import Board
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def audit(board):
    result = audit_general_board(board, {'components': []}, {}, [])
    return {key: result[key] for key in ('lvs_opens', 'lvs_shorts', 'via_in_pad_violations')}, result['lvs_open_locations']


def replay(case):
    pcb = case/'routed.kicad_pcb'
    spec_path = case/'effective_spec.json'
    spec = json.loads(spec_path.read_text())
    board = Board.from_file(str(pcb))
    inventory = audit_terminal_inventory(board, spec)
    evidence, locations = audit(board)
    frozen = Path(__file__).parent.parent/'20261212-seam-export-guard/results'/case.name
    if digest(pcb) != json.loads((frozen/'report.json').read_text())['control']['source']:
        raise ValueError('Source mismatch')
    if not inventory['passed'] or evidence != json.loads((frozen/'electrical.json').read_text())['original']:
        raise ValueError('Unmodified control mismatch')

    # Prefer the first open, otherwise the first declared net. No search for a favorable result.
    net = locations[0]['net'] if locations else next(iter(spec['nets']))
    ref, number = spec['nets'][net][0]
    pad = next(p for fp in board.footprints if fp.properties.get('Reference') == ref
               for p in fp.pads if p.number == number and p.net and p.net.name == net)
    pad.net = None
    with TemporaryDirectory() as tmp:
        candidate = Path(tmp)/'missing.kicad_pcb'
        board.to_file(str(candidate))
        changed = Board.from_file(str(candidate))
        check = audit_terminal_inventory(changed, spec)
        after, _ = audit(changed)
    if check['status'] != 'FAIL' or check['observed'] != check['declared'] - 1:
        raise ValueError('Missing terminal escaped detection')
    return dict(pcb_sha256=digest(pcb), spec_sha256=digest(spec_path), inventory=inventory,
                locations=locations, original=evidence, missing_terminal=dict(inventory=check, electrical=after))


if __name__ == '__main__':
    run = Path(sys.argv[1])
    results = {case: replay(run/case) for case in ('case1','case2','case3','case4','case5','case10','case11')}
    print(json.dumps(results, indent=2, sort_keys=True, allow_nan=False))
