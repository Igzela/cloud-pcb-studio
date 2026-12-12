"""Mutate exported bytes in scratch files, keeping the board and the other drill group unchanged."""
from pathlib import Path
import json
import sys
import re
from x2_probe import read, audit_x2
from kiutils.board import Board

source,drills,target = map(Path,sys.argv[1:])
target.mkdir()
results = {}
for path in sorted(source.glob('*/board.kicad_pcb')):
    board = Board.from_file(str(path))
    folder = drills/path.parent.name
    pth = folder/'board-PTH-drl.gbr'
    raw = pth.read_text()
    other = read(folder/'board-NPTH-drl.gbr',False,board)
    def measure(file):
        try:
            plated = read(file,True,board)
        except ValueError:
            return 'UNKNOWN'
        return 'MATCH' if audit_x2(board,plated,other)['passed'] else 'FAIL'
    assert measure(pth)=='MATCH'
    results[path.parent.name] = row = {}
    for name,old,new in [('span',',1,4,PTH',',1,2,PTH'), ('plating','Plated,1','NonPlated,1'),
                         ('file_polarity','Positive','Negative'),('image_polarity','%LPD','%LPC'),
                         ('units','%MOMM','%MOIN'),('truncation','M02*',''),
                         ('duplicate_role','%TF.FileFunction','%TF.FileFunction,NonPlated,1,4,NPTH,Drill*%\n%TF.FileFunction')]:
        assert raw.count(old)==1
        file = target/(path.parent.name+'-'+name+'.gbr')
        file.write_text(raw.replace(old,new))
        row[name] = measure(file)
        assert row[name]=='UNKNOWN'
    changed,count = re.subn(r'X(-?\d+)(Y-?\d+D01\*)',
                            lambda m:f'X{int(m[1])+1000}{m[2]}',raw,count=1)
    assert count==1
    file = target/(path.parent.name+'-endpoint.gbr')
    file.write_text(changed)
    row['endpoint'] = measure(file)
    assert row['endpoint']=='FAIL'
    flash = re.search(r'X(-?\d+)Y-?\d+D03\*', raw)
    slot = re.search(r'X-?\d+Y-?\d+D02\*\nX-?\d+Y-?\d+D01\*', raw)[0]
    declaration = re.search(r'%ADD10C,\d+\.\d{6}\*%', raw)[0]
    for name, old, new, expected in [
        ('aperture_scale', 'D10*', 'D10*\n%LS2*%', 'UNKNOWN'),
        ('early_stop', 'D10*', 'D10*\nM00*', 'UNKNOWN'),
        ('wrong_mode', 'PTH,Mixed', 'PTH,Drill', 'UNKNOWN'),
        ('duplicate_tool', declaration, declaration+'\n%TD*%\n%TA.AperFunction,ViaDrill*%\n'+declaration, 'UNKNOWN'),
        ('undefined_tool', 'D10*', 'D999*', 'UNKNOWN'),
        ('unpaired_move', slot, slot.splitlines()[0], 'UNKNOWN'),
        ('diameter_nm', declaration, declaration[:-3]+'1*%', 'FAIL'),
        ('position_nm', flash[0], flash[0].replace(flash[1], str(int(flash[1])+1), 1), 'FAIL'),
        ('wrong_role', 'ViaDrill', 'ComponentDrill', 'FAIL'),
        ('wrong_tool', 'D10*', 'D11*', 'FAIL'),
        ('duplicate_hit', flash[0], flash[0]+'\n'+flash[0], 'FAIL'),
        ('duplicate_slot', slot, slot+'\n'+slot, 'FAIL'),
        ('reverse_slot', slot, slot.splitlines()[1][:-4]+'D02*\n'+slot.splitlines()[0][:-4]+'D01*', 'MATCH'),
    ]:
        assert old in raw and old != new
        file = target/(path.parent.name+'-'+name+'.gbr')
        file.write_text(raw.replace(old,new,1))
        row[name] = measure(file)
        assert row[name] == expected, (name, row[name])
    file = target/(path.parent.name+'-nonplated_via.gbr')
    file.write_text((folder/'board-NPTH-drl.gbr').read_text().replace('ComponentDrill','ViaDrill',1))
    try:
        read(file,False,board)
    except ValueError:
        row['nonplated_via'] = 'UNKNOWN'
    else:
        raise AssertionError('nonplated via accepted')
if not results:
    raise ValueError('missing controls')
print(json.dumps(results,indent=2))
