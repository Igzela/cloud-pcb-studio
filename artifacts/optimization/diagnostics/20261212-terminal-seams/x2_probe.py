"""Research control for KiCad X2 drill artwork, never a substitute for production XNC."""
from pathlib import Path
import sys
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


def read(path,plated):
    lines = path.read_text().splitlines()
    if not lines or lines[-1] != "M02*" or sum("M02*" in line for line in lines)!=1:
        raise ValueError("invalid drill termination")
    for prefix,expected in [("%MO","%MOMM*%"),("%LP","%LPD*%"),("%FS","%FSLAX46Y46*%"),
                            ("%TF.FilePolarity,","%TF.FilePolarity,Positive*%")]:
        if [line for line in lines if line.startswith(prefix)] != [expected]:
            raise ValueError("unsupported or contradictory format")
    if sum(line.startswith("%TF.FileFunction,") for line in lines)!=1:
        raise ValueError("ambiguous file function")
    artwork = GerberFile.open(path)
    role = ('Plated','1','4','PTH') if plated else ('NonPlated','1','4','NPTH')
    if artwork.file_attrs['.FileFunction'][:4]!=role:
        raise ValueError('drill group mismatch')
    assert artwork.file_attrs['.FilePolarity']==('Positive',)
    objects = []
    for obj in artwork.objects:
        ap = obj.aperture
        assert type(obj) in (Flash,Line) and obj.polarity_dark and type(ap) is CircleAperture
        assert not ap.hole_dia and obj.unit==ap.unit==MM
        assert dict(ap.attrs)['.AperFunction'][0] in ('ViaDrill','ComponentDrill','Slot')
        tool = ExcellonTool(ap.diameter,plated=plated,unit=ap.unit)
        objects.append(replace(obj,aperture=tool))
    return ExcellonFile(objects=objects)


if __name__ == "__main__":
    root,out = map(Path,sys.argv[1:])
    out.mkdir()
    results = {}
    for path in sorted(root.glob('*/board.kicad_pcb')):
        folder = out/path.parent.name
        folder.mkdir()
        run('export','drill','--format','gerber','--gerber-precision','6','-o',str(folder)+'/',path)
        board = Board.from_file(str(path))
        p,n = [read(folder/f'board-{name}-drl.gbr',plated) for name,plated in [('PTH',True),('NPTH',False)]]
        result = audit_fabrication_drills(board,p,n,y_flip_mm=0)
        print(path.parent.name,result['passed'],len(p.objects),len(n.objects),file=sys.stderr)
        assert result['passed'],result
        slot = next(o for o in p.objects if type(o) is Line)
        slot.x1 += .001
        changed = audit_fabrication_drills(board,p,n,y_flip_mm=0)
        assert not changed['passed'] and changed['groups']['PTH']['missing']
        results[path.parent.name] = dict(measured=result,shifted_endpoint=changed)
    print(json.dumps(results,indent=2))
