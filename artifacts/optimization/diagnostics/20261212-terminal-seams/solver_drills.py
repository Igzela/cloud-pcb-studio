"""Re-export the identical saved boards through the solver; inspect drills only."""
from pathlib import Path
import json
import sys

from kiutils.board import Board
from cloud_pcb.general_solver.run_blind import _build_blind_kicad_board, _export_blind_gerbers
from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drill_files, read_fabrication_drill_file


def test_drills(path, folder, spec):
    board = Board.from_file(str(path))
    poses = {fp.properties['Reference']:(fp.position.X,fp.position.Y,fp.position.angle or 0)
             for fp in board.footprints}
    _,_,_,_,outline = _build_blind_kicad_board(spec,poses)
    height = spec['board_outline_mm']['height']
    # Fills do not participate in hole generation. Discard the incomplete artwork.
    _export_blind_gerbers(board,outline,{},height,folder)
    for layer in folder.glob('*.gbr'):
        layer.unlink()
    pth,npth = folder/'PTH.drl',folder/'NPTH.drl'
    native = audit_fabrication_drill_files(path,pth,npth,y_flip_mm=height)
    kicad = audit_fabrication_drill_files(path,path.parent/'board-PTH.drl',path.parent/'board-NPTH.drl',y_flip_mm=0)
    assert native['input_sha256']['board']==kicad['input_sha256']['board']
    hits = read_fabrication_drill_file(pth)
    from gerbonara.graphic_objects import Line
    slot = next(item for item in hits.objects if type(item) is Line)
    slot.x1 += .001
    damaged = folder/'shifted.drl'
    hits.save(damaged)
    negative = audit_fabrication_drill_files(path,damaged,npth,y_flip_mm=height)
    assert negative['status']=='FAIL' and negative['groups']['PTH']['missing']
    return dict(native=native,kicad=kicad['status'],damaged=negative['status'],
                missing=negative['groups']['PTH']['missing'],unexpected=negative['groups']['PTH']['unexpected'])


specfile,root,out = map(Path,sys.argv[1:])
out.mkdir()
results = {}
for path in sorted(root.glob('*/board.kicad_pcb')):
    row = test_drills(path,out/path.parent.name,json.loads(specfile.read_text()))
    results[path.parent.name] = row
    print(path.parent.name,row['native']['status'],row['kicad'],row['damaged'],file=sys.stderr)
print(json.dumps(results,indent=2))
