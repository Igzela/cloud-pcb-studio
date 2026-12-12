"""Optimistic outer-layer reachability for measured open nets. No trace generation."""
import json
from collections import defaultdict, Counter
from itertools import combinations, product
from pathlib import Path
import sys
from shapely.geometry import Point
from shapely.ops import unary_union
from kiutils.board import Board
from kiutils.items.brditems import Via
from cloud_pcb.general_solver.direct_repair import (
    _board_obstacles, BOARD_EDGE_CLEARANCE_MM, GRID_MARGIN_MM)
from cloud_pcb.general_solver.run_blind import (
    _build_blind_kicad_board, _pad_world_polygon_kicad, _plane_ground_net)


def classify(outline, obstacles, net, layer, width, limits, ends):
    radius = width/2 + GRID_MARGIN_MM
    bounds = outline.buffer(-BOARD_EDGE_CLEARANCE_MM-radius)
    exclusions = []
    for p, owner, via in ends:
        if owner is not None:
            exclusions.append(owner)
    shapes = []
    for obstacle in obstacles[layer]:
        if obstacle.net == net or obstacle.drill_owner in exclusions:
            continue
        if any(via is not None and obstacle.net is None and obstacle.geometry.geom_type == 'Point'
               and obstacle.geometry.equals(p) and obstacle.extra_radius_mm == via.drill/2
               for p, _, via in ends):
            continue
        margin = max(limits[net],limits[obstacle.net])+radius+obstacle.extra_radius_mm
        shapes.append(obstacle.geometry.buffer(margin,quad_segs=16))
    free = bounds.difference(unary_union(shapes))
    pieces = list(free.geoms) if hasattr(free,'geoms') else [free]
    ids = [[i for i,part in enumerate(pieces) if part.contains(p)] for p,_,_ in ends]
    if any(not item for item in ids):
        return 'ENDPOINT_BLOCKED'
    return 'SAME_REGION' if set(ids[0]) & set(ids[1]) else 'SEPARATED'


def screen(board,spec,report,evidence):
    poses = {fp.properties['Reference']:(fp.position.X,fp.position.Y,fp.position.angle or 0)
             for fp in board.footprints}
    _, rules, mapping, keepouts, outline = _build_blind_kicad_board(spec,poses)
    base = max(.20, rules['DEFAULT'].clearance_mm)
    limits = defaultdict(lambda:base, {n:max(base,rules[c].clearance_mm) for n,c in mapping.items()})
    req = spec['design_requirements']
    protected = set(req.get('high_speed_or_clock_nets',[]))
    protected.update(p[k] for p in req['differential_pairs'] for k in ('pos_net','neg_net'))
    _, saved = _board_obstacles(board,keepouts)
    gnd = _plane_ground_net(board)
    if not gnd:
        raise ValueError('ambiguous ground')
    board.zones = [z for z in board.zones if z.keepoutSettings or z.net != gnd.number]
    _, relaxed = _board_obstacles(board,keepouts)
    pads = defaultdict(list)
    for fp in board.footprints:
        for pad in fp.pads:
            if pad.net and pad.net.name:
                pads[pad.net.name, fp.properties['Reference']+'-'+pad.number].append((fp,pad))
    names = {n.number:n.name for n in board.nets}
    result = {}
    for opened in evidence['lvs_opens']:
        net = opened['net']
        if net in protected:
            continue
        rule = rules[mapping.get(net,'DEFAULT')]
        width = rule.trace_width_mm
        layers = ['F.Cu','B.Cu'] if rule.zero_via_allowed else ['F.Cu']
        def resolve(label,layer):
            if len(pads[net,label]) != 1:
                return
            fp,pad = pads[net,label][0]
            if not {layer,'*.Cu'}.intersection(pad.layers):
                return
            if pad.type not in ('thru_hole','smd') or min(pad.size.X,pad.size.Y)<width:
                return
            if pad.drill and (pad.drill.oval or pad.drill.offset or
                              min(pad.size.X,pad.size.Y)<pad.drill.diameter+GRID_MARGIN_MM):
                return
            return _pad_world_polygon_kicad(fp,pad).centroid,id(pad),None
        options = {}
        for layer in layers:
            for left,right in combinations(opened['pad_groups'].values(),2):
                for a,b in product(sorted(set(left)),sorted(set(right))):
                    p,q = resolve(a,layer),resolve(b,layer)
                    if p and q and p[0].distance(q[0])>0:
                        options[layer,a,b] = (p,q)
        choices = {}
        if options:
            key = min(options,key=lambda k:(options[k][0][0].distance(options[k][1][0]),k))
            choices['nearest'] = (key[0],options[key])
        native = []
        for entry in report['unrouted']:
            if entry['net'] != net:
                continue
            for layer in layers:
                ends = []
                for key in ('from','to'):
                    meta,xy = entry[key], Point(entry[key+'_xy'])
                    if meta['kind']=='pin':
                        anchor = resolve(meta['component']+'-'+meta['pin'],layer)
                    elif meta['kind']=='via':
                        vias = [t for t in board.traceItems if isinstance(t,Via) and names[t.net]==net
                                and layer in t.layers and t.size>=width and
                                Point(t.position.X,t.position.Y).distance(xy)<.0001]
                        anchor = (xy,None,vias[0]) if len(vias)==1 else None
                    else:
                        anchor = None
                    if anchor and anchor[0].distance(xy)<=.001:
                        ends.append(anchor)
                if len(ends)==2:
                    native.append((layer,ends))
        if native:
            choices['native'] = min(native,key=lambda x:(x[1][0][0].distance(x[1][1][0]),x[0]))
        result[net] = {}
        cache = {}
        for mode,(layer,ends) in choices.items():
            points = [tuple(v[0].coords[0]) for v in ends]
            key = layer,tuple(sorted(points))
            if key not in cache:
                cache[key] = dict(layer=layer,points=points,width_mm=width,
                    via_ends=sum(t is not None for _,_,t in ends),
                    **{name:classify(outline,obs,net,layer,width,limits,ends)
                       for name,obs in [('saved',saved),('without_ground',relaxed)]})
            result[net][mode] = cache[key]
    return result


if __name__ == '__main__':
    run,out = map(Path,sys.argv[1:])
    for case in ('case1','case4','case5'):
        spec = json.loads((run/case/'effective_spec.json').read_text())
        audit = json.loads((out/case/'audit.json').read_text())
        for arm in ('source','locked'):
            folder = out/case/arm
            board = Board.from_file(str(folder/'result.kicad_pcb'))
            report = json.loads((folder/'report.json').read_text())
            data = screen(board,spec,report,audit[arm])
            (folder/'reach.json').write_text(json.dumps(data,indent=2)+'\n')
            print(case,arm,len(data),Counter((kind,r['saved'],r['without_ground'])
                  for item in data.values() for kind,r in item.items()),flush=True)
