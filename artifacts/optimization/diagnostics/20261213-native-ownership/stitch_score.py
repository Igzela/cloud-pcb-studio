"""Check the exact via delta, item-level DRC regression and both reference projections."""
from collections import Counter
from pathlib import Path
import json
import sys

from shapely.ops import unary_union
from planes import plane, traces, digest, delta
from ownership import inventory, nm
from stitch_binding import manifest, verify
from stitch_edges import outline
from shapely.geometry import Point
from stitch_anchor import check, drills, pads, require


def report(src, root, spec, proof):
    plan = json.loads((root/'plan.json').read_text())
    case = json.loads(proof.read_text())
    require(plan['source'] == digest(proof) and digest(spec) == case['files'][spec.name], 'wrong inputs')
    co, tr = root/'control', root/'base-remove'
    ground = plan['ground']
    x,y = plan['site']['x'], plan['site']['y']
    require(digest(src/'loaded.kicad_pcb') == plan['input'], 'changed source')
    require(digest(tr/'input.kicad_pcb') == plan['output'], 'changed edit')
    require(manifest(co/'cam')==plan['control_files'], 'control artwork changed')
    require(digest(tr/'filled.kicad_pro')==plan['limits']['project'], 'trial rules changed')
    material=outline(tr/'filled.kicad_pcb')
    require(material.equals(outline(co/'filled.kicad_pcb')), 'outline changed')
    point=Point(x,-y)
    require(material.contains(point) and point.distance(material.boundary)>plan['limits']['edge_radius'],
            'trial land violates edge limit')
    verify(tr)
    before, after = [inventory(f/'filled.kicad_pcb') for f in (co,tr)]
    require(before == inventory(src/'loaded.kicad_pcb'), 'control reassignment')
    via = ('via', (nm(x),nm(y)),nm(plan['size']),nm(plan['drill']),('B.Cu','F.Cu'))
    require(after == before+Counter({(via,ground):1}), 'unexpected route change')
    witness = check(co/'cam',tr/'cam',x,y,ground)
    require(witness['diameter_mm'] == plan['drill'], 'unexpected hole diameter')
    for ext in ('gtl','g1','g2','gbl'):
        old,new = [pads(next((f/'cam').glob('*.'+ext)), ground) for f in (co,tr)]
        require((x,-y) not in old and new == {**old,(x,-y):(plan['size'],('ViaPad',))}, 'unexpected ground flashes')
    result = dict(plan=plan, anchor=witness, files={}, layers={})
    checks = []
    for label,folder in [('control',co),('trial',tr)]:
        files = [folder/'filled.kicad_pcb', folder/'filled.kicad_pro', folder/'drc.json', *(folder/'cam').glob('*')]
        result['files'][label] = {p.name:digest(p) for p in files}
        drc = json.loads((folder/'drc.json').read_text())
        result[label] = dict(unconnected=len(drc['unconnected_items']),
                             violations=Counter(v['severity']+':'+v['type'] for v in drc['violations']))
        checks.append(Counter(json.dumps([k,v],sort_keys=True) for k in
                              ('violations','unconnected_items','schematic_parity') for v in drc[k]))
    result['added_drc'] = [json.loads(v) for v in (checks[1]-checks[0]).elements()]
    result['removed_drc'] = [json.loads(v) for v in (checks[0]-checks[1]).elements()]
    paths = traces(src/'loaded.kicad_pcb',json.loads(spec.read_text()))
    for side,ext in [('F.Cu','g1'),('B.Cu','g2')]:
        a,b = [plane(next((f/'cam').glob('*.'+ext)), drills(f/'cam'),ground)[1] for f in (co,tr)]
        masks = {n:p[side] for n,p in paths.items() if side in p}
        mask = unary_union(list(masks.values()))
        layer = result['layers'][side] = dict(projection=delta(a,b,mask), lost_plane=a.difference(b).area,
                        gained_plane=b.difference(a).area, nets={n:delta(a,b,p) for n,p in masks.items()})
        if side == 'B.Cu':
            files = [(k=='PTH',src/'input'/f'input-{k}.drl') for k in ('PTH','NPTH')]
            cam, = (src/'input').glob('*.g2')
            require(all(digest(p)==case['files'][p.name] for p in [cam,*(f for _,f in files)]), 'wrong original CAM')
            initial = plane(cam, files, ground)[1]
            lost = initial.difference(a).intersection(mask)
            require(abs(lost.area-plan['lost'])<1e-9,'loss mismatch')
            layer.update(recovered=lost.intersection(b).area,remaining=lost.difference(b).area)
    return result


if __name__ == '__main__':
    print(json.dumps(report(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
