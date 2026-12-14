"""An old worst gap must not hide a second problem on the same two nets."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
from kiutils.items.common import Net,Position
from npth_new_copper import audit


def fixture(path, y, via_net):
    pcb = Board.create_new()
    pcb.nets = [Net(0,''), Net(1,'a'), Net(2,'b')]
    def wire(x1,x2,height,number):
        return Segment(start=Position(X=x1,Y=height),end=Position(X=x2,Y=height),
                       width=.2,layer='F.Cu',net=number,tstamp=f'seg-{number}-{x1}')
    pcb.traceItems = [wire(1,9,2,2),wire(1,2,2.25,1),wire(5,7,y,1)]
    if via_net:
        pcb.traceItems.append(Via(position=Position(X=6,Y=4),net=via_net,size=.55,drill=.3,
                                  layers=['F.Cu','B.Cu'],tstamp='via'))
    pcb.to_file(str(path))


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root/'blind_run_report.json').write_text(json.dumps(dict(keepouts=[])))
    (root/'effective_spec.json').write_text(json.dumps(dict(board_outline_mm=dict(
        vertices_mm=[[0,0],[10,0],[10,10],[0,10]]))))
    for y,via,expected in [(2.4,0,set()),(2.35,0,{'copper'}),(4,1,set()),(4,2,{'copper','drill'})]:
        fixture(root/'a',5,via)
        fixture(root/'b',y,via)
        row, = audit(root,root/'a',root/'b')['results']
        detected = {v['kind'] for v in row['issues']}
        if detected != expected:
            raise AssertionError((via,expected,detected))
        print(y,via,sorted(detected))
