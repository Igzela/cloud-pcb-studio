"""Independent outer copper check with and without a second contact at two anchored vias."""
from pathlib import Path
import importlib.util
import json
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


def run(out, prior):
    loader=importlib.util.spec_from_file_location('old',prior)
    old=importlib.util.module_from_spec(loader)
    loader.loader.exec_module(old)
    spec=dict(nets={'P':[['A','1'],['B','1']], 'N':[['C','1'],['D','1']]},
              design_requirements=dict(differential_pairs=[dict(pos_net='P',neg_net='N',max_skew_mm=.1)]))
    out.mkdir()
    results={}
    for offset in (.30,.351):
        for split in (False,True):
            key=f'{offset}-{int(split)}'
            folder=out/key
            folder.mkdir()
            pcb=folder/'ends.kicad_pcb'
            text=fixture(offset,split)
            marker='(layer "In1.Cu") (net 1)'
            require(text.count(marker)==(3 if split else 1),'unexpected inner traces')
            pcb.write_text(text.replace(marker,'(layer "F.Cu") (net 1)'))
            board=Board.from_file(str(pcb))
            status=[m.measure_differential_paths(board,spec)['pairs'][0]['status'] for m in (old,differential_paths)]
            for args in [('gerbers','-l','F.Cu'),('drill','--excellon-separate-th')]:
                subprocess.run(['kicad-cli','pcb','export',*args,'-o',str(folder)+'/',str(pcb)],
                               check=True,stdout=sys.stderr,timeout=30)
            cam,=folder.glob('*.gtl')
            drills=[(k=='PTH',folder/f'ends-{k}.drl') for k in ('PTH','NPTH')]
            require(hits(True,drills[0][1]).total()==2 and not hits(False,drills[1][1]),'unexpected hits')
            objects=GerberFile.open(cam).objects
            require(all(o.polarity_dark and o.attrs.get('.N') in [('P',),('N',)] for o in objects),'ambiguous copper')
            metal=unary_union([_gerbonara_obj_to_shapely(o) for o in objects if o.attrs['.N']==('P',)])
            drilled,contact,count=contact_copper(metal,drills)
            require(count==2,'missing via')
            if not split:
                reference=drilled
            delta=reference.symmetric_difference(drilled).area
            components=len(get_parts(contact))
            require(delta<1e-10 and components==(1 if offset==.30 else 2),'physical control mismatch')
            require(status==['PASS','UNKNOWN' if offset==.30 else 'PASS'],'unexpected classification')
            results[key]=dict(before=status[0],after=status[1],contact_components=components,split_delta_mm2=delta,
                              hashes={p.name:digest(p) for p in [pcb,cam,*(f for _,f in drills)]})
    return results


if __name__=='__main__':
    print(json.dumps(run(*map(Path,sys.argv[1:])),indent=2))
