"""Scratch only. Probe the shortest reachable pad chord per saved board."""
from collections import defaultdict
from pathlib import Path
import json
import math
import sys
from uuid import NAMESPACE_URL, uuid5

from kiutils.board import Board
from kiutils.items.brditems import Segment
from kiutils.items.common import Position
from kiutils.items.zones import FilledPolygon
from shapely import STRtree
from shapely.geometry import Polygon, Point

from local_screen import paths
from grid_probe import grid_path
from cloud_pcb.general_solver.direct_repair import _board_obstacles, _can_fit
from cloud_pcb.general_solver.optimization import _compare_open_nets
from cloud_pcb.general_solver.run_blind import (
    _build_blind_kicad_board, _pad_world_polygon_kicad, _plane_ground_net,
    _slit_polygon_no_holes)
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory
from scripts.verify_protected_routing import compare_protected_routing


def retreat(board, ground, layer, cut):
    for zone in board.zones:
        if zone.keepoutSettings or zone.net != ground.number:
            continue
        saved = []
        for fill in zone.filledPolygons:
            if fill.layer != layer:
                saved.append(fill)
                continue
            poly = Polygon([(p.X,p.Y) for p in fill.coordinates])
            if not poly.intersects(cut):
                saved.append(fill)
                continue
            remain = poly.difference(cut)
            for part in getattr(remain,'geoms',[remain]):
                for piece in _slit_polygon_no_holes(part):
                    saved.append(FilledPolygon(layer=layer, coordinates=[
                        Position(X=x,Y=y) for x,y in piece.exterior.coords]))
        zone.filledPolygons = saved


def probe(folder,spec,reach,control=False,weighted=False):
    _, net, choice = min((math.dist(*v['points']),n,v) for n,row in reach.items()
                         if (v:=row.get('nearest')) and v['without_ground']=='SAME_REGION')
    layer,width = choice['layer'],choice['width_mm']
    board = Board.from_file(str(folder/'result.kicad_pcb'))
    gnd = _plane_ground_net(board)
    poses = {fp.properties['Reference']:(fp.position.X,fp.position.Y,fp.position.angle or 0)
             for fp in board.footprints}
    _, rules, mapping, keepouts, outline = _build_blind_kicad_board(spec,poses)
    base = max(.2,rules['DEFAULT'].clearance_mm)
    limits = defaultdict(lambda:base,{n:max(base,rules[c].clearance_mm) for n,c in mapping.items()})
    def owners(pcb):
        ids = set()
        for xy in choice['points']:
            pad, = [p for fp in pcb.footprints for p in fp.pads if p.net and p.net.name==net
                    and {layer,'*.Cu'}.intersection(p.layers)
                    and _pad_world_polygon_kicad(fp,p).centroid.distance(Point(xy))<1e-6]
            ids.add(id(pad))
        assert len(ids)==2
        return ids
    def fits(line,obs,ids):
        return _can_fit(line,layer,net,width,ids,outline,obs,limits)
    original = board.zones
    board.zones = [z for z in original if z.keepoutSettings or z.net!=gnd.number]
    _, obs = _board_obstacles(board,keepouts)
    board.zones = original
    ids = owners(board)
    tree = STRtree([o.geometry for o in obs[layer]])
    margin = max([base,*limits.values()])+max(o.extra_radius_mm+o.zone_clearance_mm for o in obs[layer])+width/2+.01
    def clear(line):
        nearby = tree.query(line,predicate='dwithin',distance=margin)
        return fits(line,{layer:[obs[layer][i] for i in nearby]},ids)
    options = list(paths(*choice['points']))
    best = min(filter(clear,options),key=lambda l:(round(l.length,6),len(l.coords),list(l.coords)),default=None)
    result = dict(net=net,layer=layer,width_mm=width,attempts=len(options))
    if best is None:
        ground = [Polygon([(p.X,p.Y) for p in f.coordinates]) for z in original
                  if z.net==gnd.number and not z.keepoutSettings
                  for f in z.filledPolygons if f.layer==layer] if weighted else []
        best = grid_path(choice['points'],outline,obs[layer],ids,net,limits,width,clear,ground)
        result['grid'] = True
        if best is None:
            return dict(result,status='NO_PATH_FOUND')
    assert fits(best,obs,ids)
    assert not fits(best,_board_obstacles(board,keepouts)[1],ids)
    before = Board.from_file(str(folder/'result.kicad_pcb'))
    gap = max(limits[net],limits[gnd.name])
    if not control:
        gap = max([gap]+[z.clearance for z in board.zones if z.net==gnd.number
                         and not z.keepoutSettings and layer in z.layers])
    retreat(board,gnd,layer,best.buffer(width/2+gap+.005,quad_segs=32))
    number, = [n.number for n in board.nets if n.name==net]
    points = list(best.coords)
    for a,b in zip(points,points[1:]):
        board.traceItems.append(Segment(start=Position(X=a[0],Y=a[1]),end=Position(X=b[0],Y=b[1]),
            layer=layer,width=width,net=number,tstamp=str(uuid5(NAMESPACE_URL,str((net,layer,a,b))))))
    path = folder/('weighted.kicad_pcb' if weighted else 'control.kicad_pcb' if control else 'probe.kicad_pcb')
    board.to_file(str(path))
    after = Board.from_file(str(path))
    req = spec['design_requirements']
    protected = set(req.get('high_speed_or_clock_nets',[]))
    protected.update(pair[k] for pair in req['differential_pairs'] for k in ('pos_net','neg_net'))
    assert net not in protected and net!=gnd.name
    checks = [audit_general_board(pcb,spec,poses,keepouts) for pcb in (before,after)]
    def snapshot(row):
        opens = row['lvs_opens']
        return dict(values=dict(opens=len(opens)),serialized_electrical=dict(
            status='FAIL' if opens else 'PASS',lvs_opens=opens))
    regressions, invalid = [], []
    _compare_open_nets(folder.parent.name,*map(snapshot,checks),regressions,invalid)
    return dict(result,status='MEASURED',points=points,length_mm=best.length,
        clearance=fits(best,_board_obstacles(after,keepouts)[1],owners(after)),
        inventory=audit_terminal_inventory(after,spec)['status'],
        protected=compare_protected_routing(before,after,protected)['passed'],
        differential_unchanged=measure_differential_paths(before,spec)==measure_differential_paths(after,spec),
        reference=compare_reference_pours(before,after,gnd.name),
        opens=[len(c['lvs_opens']) for c in checks],
        target=[next((r for r in c['lvs_opens'] if r['net']==net),None) for c in checks],
        regressions=regressions,invalid=invalid,
        **{k:[c[k] for c in checks] for k in ('lvs_shorts','via_in_pad_violations','rf_keepout')})


if __name__=='__main__':
    run,out = map(Path,sys.argv[1:3])
    results = {}
    for case in ('case1','case4','case5'):
        spec = json.loads((run/case/'effective_spec.json').read_text())
        for arm in ('source','locked'):
            folder = out/case/arm
            data = probe(folder,spec,json.loads((folder/'reach.json').read_text()),'--control' in sys.argv,'--weighted' in sys.argv)
            print(case,arm,data['net'],data['status'],data.get('opens'),file=sys.stderr,flush=True)
            results[case+'/'+arm] = data
    print(json.dumps(results,indent=2,sort_keys=True))
