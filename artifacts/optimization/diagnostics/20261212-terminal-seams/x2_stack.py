"""Check fresh X2 drill exports of two- and four-layer KiCad coupons."""
from pathlib import Path
import json
import sys
from kiutils.board import Board
from x2_probe import read, audit_x2
from terminals import run

two, four, out = map(Path, sys.argv[1:])
out.mkdir()
rows = {}
for layers, root in [(2, two), (4, four)]:
    for pcb in sorted(root.glob('*/board.kicad_pcb')):
        key = f'{layers}-{pcb.parent.name}'
        folder = out/key
        folder.mkdir()
        run('export','drill','--format','gerber','--gerber-precision','6','-o',str(folder)+'/',pcb)
        board = Board.from_file(str(pcb))
        paths = [folder/f'board-{name}-drl.gbr' for name in ('PTH','NPTH')]
        p, n = [read(path, i == 0, board) for i, path in enumerate(paths)]
        result = audit_x2(board,p,n)
        assert result['passed'] and p.objects and not n.objects, result
        row = rows[key] = {'original':'MATCH'}
        for i, path in enumerate(paths):
            changed = folder/'wrong-span.gbr'
            changed.write_text(path.read_text().replace(f',1,{layers},', f',1,{6-layers},'))
            try:
                read(changed,i == 0,board)
            except ValueError as exc:
                row['NPTH' if i else 'PTH'] = 'UNKNOWN'
            else:
                raise AssertionError('wrong span accepted')
        missing = folder/'missing.gbr'
        raw = paths[0].read_text().splitlines()
        del raw[next(i for i, line in enumerate(raw) if line.endswith('D03*'))]
        missing.write_text('\n'.join(raw)+'\n')
        bad = audit_x2(board,read(missing,True,board),n)
        assert not bad['passed'] and bad['x2_delta_nm']['missing']
        row['missing'] = 'FAIL'
    assert any(key.startswith(str(layers)+'-') for key in rows)
print(json.dumps(rows,indent=2))
