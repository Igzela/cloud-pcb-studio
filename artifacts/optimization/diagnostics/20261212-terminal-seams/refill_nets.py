"""Compare synthetic coupon track and via ownership across native load/fill/save."""
from collections import Counter
import json
from pathlib import Path
import sys
from kiutils.board import Board
from kiutils.items.brditems import Via, Segment


def inventory(path):
    board = Board.from_file(str(path))
    names = {n.number:n.name for n in board.nets}
    items = Counter()
    for obj in board.traceItems:
        if isinstance(obj, Via):
            key = ('via', obj.position.X, obj.position.Y, obj.size, obj.drill, tuple(sorted(obj.layers)))
        elif isinstance(obj, Segment):
            ends = sorted((p.X,p.Y) for p in (obj.start,obj.end))
            key = ('segment', obj.layer, obj.width, *ends)
        else:
            raise ValueError(type(obj))
        items[key, names[obj.net]] += 1
    return items


root, report = map(Path,sys.argv[1:])
rows = json.loads(report.read_text())
for name, row in rows.items():
    before, after = [inventory(root/name/(f+'.kicad_pcb')) for f in ('input','board')]
    def delta(items):
        return [{'geometry':g, 'net':n, 'count':c} for (g,n),c in sorted(items.items())]
    row['lost'] = delta(before-after)
    row['added'] = delta(after-before)
    assert row['drc'][0] == row['drc'][1]
    assert (before != after) == (name in ('automatic-guard','around-guard'))
    if name == 'replanned-guard':
        assert row['connected'] and not any(row['delta_mm2'].values()) and row['guard_net']=='guard'
    if name.startswith('straight'):
        assert row['delta_mm2']['In1'] > .39
print(json.dumps(rows,indent=2))
