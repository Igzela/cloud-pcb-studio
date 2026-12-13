"""Export matched four-layer controls and compare the drilled In1 conductors with skew evidence."""
from pathlib import Path
import json
import subprocess
import sys

from shapely import get_parts
from shapely.ops import unary_union
from kiutils.board import Board
from gerbonara.graphic_objects import Flash, Line
from cloud_pcb.verify_gate import differential_paths
from island import digest, GerberFile, _gerbonara_obj_to_shapely
from planes import contact_copper
from stitch_anchor import hits, require


def fixture(offset, split):
    items = ['''(kicad_pcb (version 20241229) (generator pcbnew)
      (general (thickness 1.535))
      (layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal) (2 "B.Cu" signal) (5 "F.SilkS" user "F.Silkscreen"))
      (setup (stackup
        (layer "F.Cu" (type "copper") (thickness 0.035))
        (layer "dielectric 1" (type "prepreg") (thickness 0.165))
        (layer "In1.Cu" (type "copper") (thickness 0.035))
        (layer "dielectric 2" (type "core") (thickness 0.615))
        (layer "In2.Cu" (type "copper") (thickness 0.035))
        (layer "dielectric 3" (type "prepreg") (thickness 0.615))
        (layer "B.Cu" (type "copper") (thickness 0.035))))
      (net 0 "") (net 1 "P") (net 2 "N")''']
    for ref,x,y,net,name in [('A',10,10,1,'P'),('B',14,10,1,'P'),('C',10,13,2,'N'),('D',17,13,2,'N')]:
        items.append(f'''(footprint "endpoint" (layer "F.Cu") (at {x} {y})
          (property "Reference" "{ref}" (at 0 0) (layer "F.SilkS"))
          (pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "F.Cu") (net {net} "{name}")))''')
    for x in (11,13):
        items.append(f'(via (at {x} 10) (size 0.5) (drill 0.25) (layers "F.Cu" "B.Cu") (net 1))')
    segments = [(10,11,10,'F.Cu',1),(11,13,10,'B.Cu',1),(13,14,10,'F.Cu',1),(10,17,13,'F.Cu',2)]
    xs = [10.5,11,13,13.5] if split else [10.5,13.5]
    segments.extend((a,b,round(10+offset,6),'In1.Cu',1) for a,b in zip(xs,xs[1:]))
    for a,b,y,layer,net in segments:
        items.append(f'(segment (start {a} {y}) (end {b} {y}) (width 0.2) (layer "{layer}") (net {net}))')
    return '\n'.join(items)+')\n'


def run(out, old_path):
    import importlib.util
    loader = importlib.util.spec_from_file_location('old',old_path)
    old = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(old)
    spec = dict(nets={'P':[['A','1'],['B','1']], 'N':[['C','1'],['D','1']]},
                design_requirements=dict(differential_pairs=[dict(pos_net='P',neg_net='N',max_skew_mm=.1)]))
    out.mkdir()
    rows = {}
    for offset in (0,.30,.35,.351):
        for split in (False, True):
            key = f'{offset}-{int(split)}'
            folder = out/key
            folder.mkdir()
            board = folder/'span.kicad_pcb'
            board.write_text(fixture(offset,split))
            for args in [('gerbers','-l','In1.Cu'),('drill','--excellon-separate-th')]:
                subprocess.run(['kicad-cli','pcb','export',*args,'-o',str(folder)+'/',str(board)],
                               check=True,stdout=sys.stderr,timeout=30)
            pcb = Board.from_file(str(board))
            pair = [mod.measure_differential_paths(pcb,spec)['pairs'][0] for mod in (old,differential_paths)]
            cam, = folder.glob('*.g1')
            holes = [(kind=='PTH',folder/f'span-{kind}.drl') for kind in ('PTH','NPTH')]
            require(hits(True,holes[0][1]).total()==2 and not hits(False,holes[1][1]),'unexpected drill inventory')
            objects = GerberFile.open(cam).objects
            require(all(type(o) in (Flash,Line) and o.polarity_dark and o.attrs.get('.N')==('P',)
                        for o in objects),'expected positive P traces and pads')
            copper = unary_union([_gerbonara_obj_to_shapely(o) for o in objects])
            drilled,connected,count = contact_copper(copper,holes)
            require(count==2,'missing annular copper')
            if not split:
                reference = drilled
            rows[key] = dict(before=pair[0]['status'],after=pair[1]['status'],
                             reason=pair[1]['paths']['P'].get('reason'),
                             contact_components=len(get_parts(connected)),drilled_area=drilled.area,
                             split_delta_mm2=reference.symmetric_difference(drilled).area,
                             hashes={p.name:digest(p) for p in [board,cam,*(f for _,f in holes)]})
    return rows


if __name__=='__main__':
    print(json.dumps(run(*map(Path,sys.argv[1:])),indent=2))
