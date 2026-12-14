"""Screen every newly occupied routed copper region against individual foreign obstacles."""
from collections import defaultdict
from pathlib import Path
import json
import sys
from kiutils.board import Board
from kiutils.items.brditems import Via
from cloud_pcb.verify_gate.gerber_drc import _via_copper_span
from shapely.geometry import Point, LineString, Polygon
from shapely.ops import unary_union
from cloud_pcb.general_solver.direct_repair import _board_obstacles
from ownership import digest, inventory


def trace_bounds(items):
    result = defaultdict(list)
    for shape,net in items.elements():
        kind,layer,width,a,b = shape
        if kind!='segment':
            raise ValueError('only straight segment edits supported')
        line = LineString([(x/1e6,y/1e6) for x,y in (a,b)])
        result[net,layer].append(line.buffer(width/2e6,quad_segs=128))
    return {key:unary_union(rows) for key,rows in result.items()}


def changes(old, new):
    # Subtract unchanged approaches exactly when collinear. Buffer only non-identical
    # segment records to avoid attributing unrelated same-net geometry to this edit.
    before,after = trace_bounds(old-new), trace_bounds(new-old)
    for key,geom in after.items():
        yield key,geom.difference(before.get(key,Polygon()))


def audit(case, first, second):
    old,new = inventory(first), inventory(second)
    board = Board.from_file(str(second))
    if any(zone.filledPolygons for zone in board.zones):
        raise ValueError('raw imports only')
    report = json.loads((case/'blind_run_report.json').read_text())
    _,obstacles = _board_obstacles(board,report['keepouts'])
    names = {n.number:n.name for n in board.nets}
    barrels = defaultdict(list)
    for via in board.traceItems:
        if isinstance(via,Via):
            for layer in _via_copper_span(via):
                barrels[layer,via.position.X,via.position.Y,via.drill/2].append(names[via.net])
    plated = {id(p):p.net.name for fp in board.footprints for p in fp.pads if p.type=='thru_hole' and p.net}
    unplated = {id(p) for fp in board.footprints for p in fp.pads if p.type=='np_thru_hole'}
    outline = Polygon(json.loads((case/'effective_spec.json').read_text())['board_outline_mm']['vertices_mm'])
    limits = dict(copper=.20,drill=.25,npth=.50,edge=.50)
    results = []
    for (net,layer),added in changes(old,new):
        if added.is_empty:
            continue
        if not outline.covers(added):
            raise ValueError('new copper outside outline')
        same_vias = []
        gaps = [('edge',-1,added.distance(outline.boundary),outline.boundary)]
        for j,o in enumerate(obstacles[layer]):
            if o.net==net or plated.get(o.drill_owner)==net:
                continue
            g = o.geometry
            if isinstance(g,Point) and barrels[layer,g.x,g.y,o.extra_radius_mm]==[net]:
                if added.distance(g)-o.extra_radius_mm<limits['drill']:
                    same_vias.append(dict(center_mm=list(g.coords[0]),net=net,drill_mm=o.extra_radius_mm*2))
                continue
            if o.drill_owner in unplated:
                kind='npth'
            elif o.drill_owner is not None or (isinstance(g,Point) and o.net is None):
                kind='drill'
            else:
                kind='copper'
            gaps.append((kind,j,added.distance(g)-o.extra_radius_mm,g))
        findings = [dict(kind=k,obstacle=j,gap_mm=round(value,8),bounds_mm=g.bounds)
                    for k,j,value,g in gaps if value<limits[k]-1e-9]
        results.append(dict(net=net,layer=layer,area_mm2=added.area,issues=findings,same_net_vias=same_vias,
                            minima={k:min((v for name,_,v,_ in gaps if name==k),default=None) for k in limits}))
    if not results:
        raise ValueError('no changed copper')
    return dict(before=digest(first),after=digest(second),limits=limits,results=results)


if __name__=='__main__':
    print(json.dumps(audit(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
