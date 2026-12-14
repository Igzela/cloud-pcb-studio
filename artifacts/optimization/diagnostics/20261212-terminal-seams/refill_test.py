"""Challenge an existing trace against new obstacles after native KiCad zone refill."""
from pathlib import Path
from collections import Counter
from uuid import uuid5, NAMESPACE_URL
import json
import sys
from kiutils.board import Board
from shapely.ops import unary_union
from cloud_pcb.verify_gate.reference_pours import _collect_fills
from contained_path import search
from terminals import run, cam_connected, _gerber_layer_union, audit_fabrication_drill_files

mode, source, out = sys.argv[1:]
source, out = Path(source), Path(out)
if mode in ('prepare','anchored'):
    out.mkdir()
    for name in ('plain','automatic','straight','around'):
        raw = (source/name/'board.kicad_pcb').read_text()
        for obstacle in (False,True):
            folder = out/(name+('-guard' if obstacle else ''))
            folder.mkdir()
            guarded = raw.replace('(net 1 "GND")','(net 1 "GND") (net 2 "guard")',1)
            guarded = guarded.rstrip()[:-1]+'''(segment (start 10 1) (end 10 4)
                (width 0.2) (layer "In1.Cu") (net 2)
                (tstamp 07355073-489e-4234-b97a-d79a99d44081)))'''
            if mode == 'anchored':
                for j, y in enumerate((1,4)):
                    guarded = guarded.rstrip()[:-1]+f'''(footprint "Guard" (layer "F.Cu") (at 10 {y})
                        (property "Reference" "P{j+1}" (at 0 0) (layer "F.SilkS") hide)
                        (pad "1" thru_hole circle (at 0 0) (size 0.8 0.8) (drill 0.4)
                        (layers "*.Cu" "*.Mask") (net 2 "guard"))))'''
            (folder/'input.kicad_pcb').write_text(guarded if obstacle else raw)
elif mode == 'reroute':
    folder = out/'plain-guard'
    board = Board.from_file(str(folder/'board.kicad_pcb'))
    pieces, issues, invalid = _collect_fills(board,'GND')
    assert not issues and not invalid
    a,b = [(v.position.X,v.position.Y) for v in board.traceItems if hasattr(v,'drill')]
    points = search(unary_union(pieces['In1.Cu']),a,b,.2)
    assert points
    raw = (folder/'input.kicad_pcb').read_text().rstrip()[:-1]
    for i, (a,b) in enumerate(zip(points,points[1:])):
        stamp = uuid5(NAMESPACE_URL,f'refill:{i}')
        raw += f'''(segment (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (width 0.2)
                   (layer "In1.Cu") (net 1) (tstamp {stamp}))'''
    target = out/'replanned-guard'
    target.mkdir()
    (target/'input.kicad_pcb').write_text(raw+')')
    (target/'path.json').write_text(json.dumps(points))
elif mode == 'check':
    rows = {}
    def copper(folder):
        return {layer:_gerber_layer_union(next(folder.glob(f'board-{layer}_Cu.g*')))[0]
                for layer in ('F','In1','In2','B')}
    for folder in sorted(out.iterdir()):
        path = folder/'board.kicad_pcb'
        runs = []
        for i in range(2):
            report = folder/f'drc{i}.json'
            run('drc','--all-track-errors','--format','json','-o',report,path)
            drc = json.loads(report.read_text())
            runs.append(dict(opens=len(drc['unconnected_items']),
                             violations=Counter((v['severity']+':'+v['type']) for v in drc['violations'])))
        run('export','gerbers','-l','F.Cu,In1.Cu,In2.Cu,B.Cu','-o',str(folder)+'/',path)
        run('export','drill','--excellon-separate-th','-o',str(folder)+'/',path)
        p,n = [folder/f'board-{role}.drl' for role in ('PTH','NPTH')]
        drills = audit_fabrication_drill_files(path,p,n,y_flip_mm=0)
        assert drills['passed'],drills
        rows[folder.name] = dict(drc=runs, connected=cam_connected(copper(folder),p))
        if folder.name.endswith('-guard'):
            board = Board.from_file(str(path))
            names = {net.number:net.name for net in board.nets}
            from kiutils.utils.sexpr import parse_sexp
            guard = [s for s in parse_sexp(path.read_text()) if isinstance(s,list) and s[0]=='segment' and ['uuid','07355073-489e-4234-b97a-d79a99d44081'] in s]
            assert len(guard) == 1
            rows[folder.name]['guard_net'] = names[next(x[1] for x in guard[0] if isinstance(x,list) and x[0]=='net')]
    for name,row in rows.items():
        ref = copper(out/('plain-guard' if name.endswith('-guard') else 'plain'))
        row['delta_mm2'] = {k:round(g.symmetric_difference(ref[k]).area,8)
                            for k,g in copper(out/name).items()}
    rows['replanned-guard']['path'] = json.loads((out/'replanned-guard/path.json').read_text())
    print(json.dumps(rows,indent=2))
else:
    raise ValueError(mode)
