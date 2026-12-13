"""Negative controls on scratch copies of the exported drill and copper groups."""
import json
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory

from branch_cam import measure


def rejects(reason, *args):
    try:
        measure(*args)
    except ValueError as exc:
        assert str(exc)==reason, str(exc)
        return
    raise AssertionError('ambiguous CAM accepted')


root, topology = map(Path,sys.argv[1:])
count = 0
for case, nets in json.loads(topology.read_text())['cases'].items():
    for net,row in nets.items():
        for label,vertices in row['joins']:
            folder = root/f'case{case}'
            rejects('wrong pin or net',folder,label,net+'-other',vertices)
            rejects('wrong pin or net',folder,label+'-other',net,vertices)
            rejects('unexpected layers',folder,label,net,[vertices[0]]*2)
            with TemporaryDirectory() as temp:
                dest = Path(temp)
                for file in folder.glob('board*'):
                    if file.suffix in ('.gtl','.gbl','.drl'):
                        copyfile(file,dest/file.name)
                plated = dest/'board-PTH.drl'
                original = plated.read_bytes()
                plated.write_bytes((dest/'board-NPTH.drl').read_bytes())
                rejects('unsupported drill group',dest,label,net,vertices)
                plated.write_bytes(original)
                back = dest/'board-B_Cu.gbl'
                back.write_text(back.read_text().replace('%TO.N,'+net+'*%', '%TO.N,MISMATCH*%'))
                rejects('wrong pin or net',dest,label,net,vertices)
            count += 5
assert count>0
print(count,'CAM negative controls rejected')
