"""Validate two-bend-only candidates on temporary copies, with fixed copper in place."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid5, NAMESPACE_URL
from kiutils.board import Board
from kiutils.items.brditems import Segment
from kiutils.items.common import Position
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory


def audit(board):
    return audit_general_board(board, {'components': []}, {}, [])


def verify(folder, result):
    source = folder/'board_unrouted.kicad_pcb'
    spec_path = folder/'effective_spec.json'
    for key, path in [('source',source), ('spec',spec_path)]:
        if sha256(path.read_bytes()).hexdigest() != result[key]:
            raise ValueError('input drift')
    spec = json.loads(spec_path.read_text())
    board = Board.from_file(str(source))
    before = audit(board)
    names = {n.name:n.number for n in board.nets}
    added = []
    for row in result['candidates']:
        route = row['0.16']
        if route['one_bend'] or not route['count']:
            continue
        net = row['net']
        points = route['points']
        added.append(net)
        for i,(p,q) in enumerate(zip(points,points[1:])):
            board.traceItems.append(Segment(start=Position(X=p[0],Y=p[1]), end=Position(X=q[0],Y=q[1]),
                width=.16, layer=row['layer'], net=names[net],
                tstamp=str(uuid5(NAMESPACE_URL,f'candidate/{net}/{i}'))))
    with TemporaryDirectory() as tmp:
        candidate = Path(tmp)/'candidate.kicad_pcb'
        board.to_file(str(candidate))
        saved = Board.from_file(str(candidate))
        digest = sha256(candidate.read_bytes()).hexdigest()
        after = audit(saved)
        inventory = audit_terminal_inventory(saved,spec)
    opens = lambda result: {v['net'] for v in result['lvs_opens']}
    closed = sorted(opens(before)-opens(after))
    extra = sorted(opens(after)-opens(before))
    if (closed != sorted(added) or extra or not inventory['passed'] or
            any(before[k] != after[k] for k in ('lvs_shorts','via_in_pad_violations'))):
        raise ValueError(f'Unexpected electrical change in {folder.name}')
    return dict(added=added, closed=closed, extra=extra, sha256=digest,
                opens=[len(opens(before)),len(opens(after))], terminal_count=inventory['observed'],
                shorts=after['lvs_shorts'], via_in_pad=after['via_in_pad_violations'])


if __name__ == '__main__':
    data = json.loads(Path(__file__).with_name('screen.json').read_text())
    print(json.dumps({case:verify(Path(sys.argv[1])/case, row) for case,row in data.items()},indent=2))
