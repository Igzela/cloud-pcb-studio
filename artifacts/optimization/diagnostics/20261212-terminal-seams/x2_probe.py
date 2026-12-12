"""Research control for KiCad X2 drill artwork, never a substitute for production XNC."""
from pathlib import Path
import sys
import warnings
import json
from dataclasses import replace

from gerbonara.apertures import CircleAperture, ExcellonTool
from gerbonara.excellon import ExcellonFile
from gerbonara.graphic_objects import Flash, Line
from gerbonara.rs274x import GerberFile
from gerbonara.utils import MM
from kiutils.board import Board
from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drills
from terminals import run


from x2_geometry import raw_hits, points, nm, mismatches


def read(path, plated, board):
    data = path.read_text(encoding='ascii')
    lines = data.splitlines()
    if not lines or lines[-1] != 'M02*':
        raise ValueError('invalid termination')
    copper = [layer.name for layer in board.layers if layer.name.endswith(".Cu")]
    hits = raw_hits(lines[:-1], plated, copper)
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        try:
            artwork = GerberFile.from_string(data)
        except (Warning, SyntaxError) as exc:
            raise ValueError('unconfirmed Gerber interpretation') from exc
    objects = []
    for obj, hit in zip(artwork.objects, hits, strict=True):
        coords = points(obj)
        ap = obj.aperture
        if (not obj.polarity_dark or type(ap) is not CircleAperture or ap.hole_dia
                or obj.unit != MM or ap.unit != MM
                or (nm(ap.diameter), *coords) != (hit[0], *hit[2:])
                or tuple(dict(ap.attrs).get('.AperFunction', ())) != (hit[1],)):
            raise ValueError('aperture or geometry disagreement')
        tool = ExcellonTool(ap.diameter, plated=plated, unit=ap.unit, attrs=ap.attrs)
        objects.append(replace(obj, aperture=tool))
    return ExcellonFile(objects=objects)


def audit_x2(board, p, n):
    result = audit_fabrication_drills(board, p, n, y_flip_mm=0)
    delta = mismatches(board, p, n)
    if delta:
        result['passed'] = False
        result['x2_delta_nm'] = delta
    return result


if __name__ == "__main__":
    root,out = map(Path,sys.argv[1:])
    out.mkdir()
    results = {}
    for path in sorted(root.glob('*/board.kicad_pcb')):
        folder = out/path.parent.name
        folder.mkdir()
        run('export','drill','--format','gerber','--gerber-precision','6','-o',str(folder)+'/',path)
        board = Board.from_file(str(path))
        p,n = [read(folder/f'board-{name}-drl.gbr',plated,board) for name,plated in [('PTH',True),('NPTH',False)]]
        result = audit_x2(board,p,n)
        print(path.parent.name,result['passed'],len(p.objects),len(n.objects),file=sys.stderr)
        assert result['passed'],result
        slot = next(o for o in p.objects if type(o) is Line)
        slot.x1 += .001
        changed = audit_x2(board,p,n)
        assert not changed['passed'] and changed['groups']['PTH']['missing']
        results[path.parent.name] = dict(measured=result,shifted_endpoint=changed)
    if not results:
        raise ValueError("missing board inputs")
    print(json.dumps(results,indent=2))
