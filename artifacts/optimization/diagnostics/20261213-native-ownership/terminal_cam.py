"""Test secondary layer attachment at component lands with actual Gerber/Excellon exports."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

from kiutils.board import Board
from shapely import get_parts
from shapely.ops import unary_union
from cloud_pcb.verify_gate import differential_paths
from span_cam import fixture
from island import digest, GerberFile, _gerbonara_obj_to_shapely
from planes import contact_copper
from stitch_anchor import hits, require


def coupon(offset, split):
    prefix=fixture(0,False).split('(footprint',1)[0]
    chunks=[prefix]
    for label,x,y,net,name in [('A',10,10,1,'P'),('B',14,10,1,'P'),
                               ('C',10,13,2,'N'),('D',20,13,2,'N')]:
        chunks.append(f'''(footprint "terminal" (layer "F.Cu") (at {x} {y})
            (property "Reference" "{label}" (at 0 0) (layer "F.SilkS"))
            (pad "1" thru_hole circle (at 0 0) (size 0.6 0.6)
            (drill 0.3) (layers "*.Cu" "*.Mask") (net {net} "{name}")))''')
    def route(points,layer,net):
        for (x,y),(u,v) in zip(points,points[1:]):
            chunks.append(f'(segment (start {x} {y}) (end {u} {v}) (width 0.2) (layer "{layer}") (net {net}))')
    route([(10,10),(10,7),(14,7),(14,10)],'F.Cu',1)
    route([(10,13),(20,13)],'F.Cu',2)
    xs=[9,10,14,15] if split else [9,15]
    route([(x,round(10+offset,6)) for x in xs],'B.Cu',1)
    return '\n'.join(chunks)+')\n'


def run(root, old_path):
    loader=importlib.util.spec_from_file_location('old',old_path)
    old=importlib.util.module_from_spec(loader)
    loader.loader.exec_module(old)
    spec=dict(nets={'P':[['A','1'],['B','1']], 'N':[['C','1'],['D','1']]},
              design_requirements=dict(differential_pairs=[dict(pos_net='P',neg_net='N',max_skew_mm=.1)]))
    root.mkdir()
    rows={}
    for offset in (0,.35,.4,.401):
        for split in (False,True):
            key=f'{offset}-{int(split)}'
            folder=root/key
            folder.mkdir()
            path=folder/'terminal.kicad_pcb'
            path.write_text(coupon(offset,split))
            pcb=Board.from_file(str(path))
            checks=[mod.measure_differential_paths(pcb,spec)['pairs'][0] for mod in (old,differential_paths)]
            for args in [('gerbers','-l','F.Cu,B.Cu'),('drill','--excellon-separate-th')]:
                subprocess.run(['kicad-cli','pcb','export',*args,'-o',str(folder)+'/',str(path)],
                               check=True,stdout=sys.stderr,timeout=30)
            drills=[(k=='PTH',folder/f'terminal-{k}.drl') for k in ('PTH','NPTH')]
            require(hits(True,drills[0][1]).total()==4 and not hits(False,drills[1][1]),'unexpected hits')
            counts=[]
            for ext in ('gtl','gbl'):
                cam,=folder.glob('*.'+ext)
                objects=GerberFile.open(cam).objects
                require(all(o.polarity_dark and o.attrs.get('.N') in [('P',),('N',)] for o in objects),
                        'ambiguous copper')
                metal=unary_union([_gerbonara_obj_to_shapely(o) for o in objects if o.attrs['.N']==('P',)])
                drilled,contact,count=contact_copper(metal,drills)
                require(count==2,'missing terminal')
                counts.append(len(get_parts(contact)))
            if not split:
                reference=drilled
            delta=reference.symmetric_difference(drilled).area
            require(delta<1e-10 and counts==[1,1 if offset<.4 else 2],'unexpected geometry')
            require(checks[1]['status']==('UNKNOWN' if offset<=.4 else 'PASS'),'unexpected skew')
            rows[key]=dict(before=checks[0]['status'],after=checks[1]['status'],
                           reason=checks[1]['paths']['P'].get('reason'),contacts=counts,delta=delta,
                           hashes={f.name:digest(f) for f in folder.iterdir()
                                   if f.suffix in ('.gtl','.gbl','.drl','.kicad_pcb')})
    return rows


if __name__=='__main__':
    print(json.dumps(run(*map(Path,sys.argv[1:])),indent=2))
