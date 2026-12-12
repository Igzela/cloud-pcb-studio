"""Mutate exported bytes in scratch files, keeping the board and the other drill group unchanged."""
from pathlib import Path
import json
import sys
import re
from x2_probe import read
from kiutils.board import Board
from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drills

source,drills,target = map(Path,sys.argv[1:])
target.mkdir()
results = {}
for path in sorted(source.glob('*/board.kicad_pcb')):
    board = Board.from_file(str(path))
    folder = drills/path.parent.name
    pth = folder/'board-PTH-drl.gbr'
    raw = pth.read_text()
    other = read(folder/'board-NPTH-drl.gbr',False)
    def measure(file):
        try:
            plated = read(file,True)
        except ValueError:
            return 'UNKNOWN'
        return 'MATCH' if audit_fabrication_drills(board,plated,other,y_flip_mm=0)['passed'] else 'FAIL'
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
print(json.dumps(results,indent=2))
