"""Read-only same-side output-cap pose/return screen on a frozen exposed board."""
from collections import Counter
import argparse
from hashlib import sha256
from itertools import product
from math import dist, hypot
from pathlib import Path
import json
import re

from kiutils.board import Board
from kiutils.items.brditems import Arc, Segment, Via
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from cloud_pcb.general_solver.direct_repair import (
    BOARD_COPPER_CLEARANCE_MM, BOARD_EDGE_CLEARANCE_MM, GRID_MARGIN_MM,
)
from cloud_pcb.general_solver.electrical import local_output_decoupler_targets
from cloud_pcb.general_solver.geometry import copper_arc_points, drill_geometry
from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad, _rounded_rect_points
from cloud_pcb.general_solver.semantics import component_envelope, world_box
from cloud_pcb.layout_route.dsn_ses_bridge import _footprint_ref

GRID_STEP = .25
GRID_RADIUS = 2.0
BODY_MARGIN = .28


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def point(position):
    return (float(position.X), float(position.Y))


def lookups(board):
    footprints = {_footprint_ref(f, i): f for i, f in enumerate(board.footprints)}
    pads = [(r, p, _pad_world_polygon_kicad(f, p))
            for r, f in footprints.items() for p in f.pads
            if p.type != 'np_thru_hole' and {'F.Cu', '*.Cu'}.intersection(p.layers)]
    return footprints, pads


def xy(geom):
    return (geom.centroid.x, geom.centroid.y)


def geom_track(item):
    if isinstance(item, Via):
        if 'F.Cu' not in item.layers:
            return None
        return Point(point(item.position)).buffer(item.size / 2, quad_segs=24)
    if not isinstance(item, (Segment, Arc)):
        raise ValueError(f'Unsupported trace item {item!r}')
    if item.layer != 'F.Cu':
        return None
    line = LineString([point(item.start), point(item.end)] if isinstance(item, Segment) else copper_arc_points(item))
    return line.buffer(item.width / 2)


def reserve(board, report, outline, design_spec):
    polygons = [Polygon(k['polygon_mm']) for k in report['keepouts'] if k.get('kind') == 'rf']
    polygons += [drill_geometry(fp, pad) for fp in board.footprints for pad in fp.pads if pad.drill]
    body_guards = [Polygon(k['polygon_mm']) for k in design_spec.get('mechanical_keepouts', [])
                   if k.get('z_range_mm', [-100,100])[1] >= 0]
    for m in design_spec.get('mounting_holes', []):
        x, y = float(m['x_mm']) - outline.get('origin_x',0.), float(m['y_mm']) - outline.get('origin_y',0.)
        body_guards.append(Point(x,y).buffer(float(m.get('fastener_radius_mm',m['drill_mm']/2+1))))
    return polygons, body_guards


def to_pose(old_geom, pose, old_pose):
    dx, dy = pose[0] - old_pose[0], pose[1] - old_pose[1]
    return translate(rotate(old_geom, old_pose[2] - pose[2], origin=old_pose[:2]), dx, dy)


def local_lines(start, end, x_axis, sign, lead):
    across_axis = 1 - x_axis
    along = sign*(end[x_axis]-start[x_axis])
    across = end[across_axis]-start[across_axis]
    if along + 1e-8 < lead:
        return
    max_diag = min(along - lead, abs(across))
    for k in range(int(max_diag/.05)+2):
        diag = max(0., max_diag-.05*k)
        a, b = list(start), list(end)
        a[x_axis] = end[x_axis] - sign*diag
        b[across_axis] = start[across_axis] + (diag if across >= 0 else -diag)
        yield LineString([start, a, b, end])


def return_lines(start, end):
    # Generate paths with one diagonal and one axis leg, in either order.
    dx,dy=end[0]-start[0],end[1]-start[1]
    if abs(dx)<1e-8 or abs(dy)<1e-8 or abs(abs(dx)-abs(dy))<1e-8:
        yield LineString([start,end])
        return
    span = min(abs(dx),abs(dy))
    xsign,ysign = (1 if dx>0 else -1), (1 if dy>0 else -1)
    yield LineString([start, (start[0]+xsign*span,start[1]+ysign*span), end])
    yield LineString([start, (end[0]-xsign*span,end[1]-ysign*span), end])


def ok(line, blockage, edge, opposite, pad_guard):
    return (edge.covers(line) and not blockage.intersects(line)
            and line.distance(opposite) >= pad_guard)


def round_xy(v):
    return [round(x,6) for x in v]


def round_line(line):
    points=[]
    for point in line.coords:
        rounded=round_xy(point)
        if not points or points[-1]!=rounded:
            points.append(rounded)
    return points


def recorded(geoms):
    route, ret = geoms
    return {
        'link_mm':round(route.length,6),'return_mm':round(ret.length,6),
        'link_points_xy': round_line(route),
        'return_points_xy': round_line(ret),
    }


def run(base, history, manifest_sha):
    root = Path.cwd().resolve()
    base = base.resolve().relative_to(root)
    history = history.resolve().relative_to(root)
    manifest_path = base.parent/'manifest.json'
    if digest(manifest_path)!=manifest_sha:
        raise ValueError('Frozen manifest digest mismatch')
    spec = json.loads((base/'effective_spec.json').read_text())
    report = json.loads((base/'blind_run_report.json').read_text())
    board = Board.from_file(str(base/'routed.kicad_pcb'))
    manifest = json.loads(manifest_path.read_text())
    entry = next(row for row in manifest['cases'] if row['id']==base.name and row['status']=='complete')
    before_routing_pcb = base/'dense_escape_candidate/micro_escape/board_unrouted.kicad_pcb'
    inputs = [base/'routed.kicad_pcb',base/'effective_spec.json',base/'blind_run_report.json',
              before_routing_pcb,base/'dense_escape_candidate/micro_escape/board.dsn']
    hashes={str(p):digest(p) for p in inputs}
    if not all(entry['artifacts'][str(p)]==hashes[str(p)] for p in inputs):
        raise ValueError('Frozen evidence digest mismatch')
    historic_file=history/base.name/'dense_escape_candidate/micro_escape/local_output_preroute.json'
    historic_manifest=history/'manifest.json'
    historical_entry=next(row for row in json.loads(historic_manifest.read_text())['cases']
                          if row['id']==base.name and row['status']=='complete')
    if historical_entry['artifacts'][str(historic_file)]!=digest(historic_file):
        raise ValueError('Prior fixed-link control digest mismatch')
    dsn = inputs[-1].read_text()
    match = re.search(r'\(rule \(width (\d+)\) \(clearance (\d+)\)\)',dsn)
    assert match and '(resolution um 10)' in dsn
    width, dsn_clearance = [int(v)/1000 for v in match.groups()]
    assert set(re.findall(r'\(rule \(width \d+\) \(clearance (\d+)\)\)',dsn))=={match.group(2)}
    gap = max(dsn_clearance, BOARD_COPPER_CLEARANCE_MM) + GRID_MARGIN_MM
    supply = [d['net'] for d in spec['design_requirements']['power_rails']]
    opens = {d['net'] for d in report['audit']['independent_4layer']['lvs_opens']}
    live = {ref:r for ref,r in local_output_decoupler_targets(spec,supply).items() if r['net'] in opens}
    assert len(live)==1, live
    ref, target = next(iter(live.items()))
    owner = target['owner_ref']
    link_net = target['net']
    design = spec['design_requirements']
    protected = set(design.get('high_speed_or_clock_nets', []))
    protected.update(n for p in design.get('differential_pairs', []) for n in (p['pos_net'],p['neg_net']))
    poses = report['placed_positions']
    as_built = report['placement_meta']['component_sides']
    assert as_built[ref]==as_built[owner]=='top'
    fp, pads = lookups(board)
    old_pose = poses[ref]
    signal_pad = next(p for p in fp[ref].pads if p.number == target['cap_pin'])
    return_pad, = [p for p in fp[ref].pads if p.number != target['cap_pin']]
    return_net = return_pad.net.name
    def unique_shape(ref_id, number):
        result, = [g for r,p,g in pads if r==ref_id and str(p.number)==str(number)]
        return result
    signal_shape, return_shape = [unique_shape(ref,p.number) for p in (signal_pad,return_pad)]
    start_shape = unique_shape(owner,target['owner_pin'])
    start = xy(start_shape)
    name_by_number={n.number:n.name for n in board.nets}
    geom_items=[(t,name_by_number[t.net],geom_track(t)) for t in board.traceItems]
    connected=[(t,g) for t,n,g in geom_items if n==return_net and g is not None and g.intersects(return_shape)]
    assert len(connected)==1 and isinstance(connected[0][0],Segment), connected
    spur=connected[0][0]
    return_center=xy(return_shape)
    anchors=sorted((point(spur.start),point(spur.end)),key=lambda p:dist(return_center,p))
    assert dist(anchors[0],return_center)<1e-6
    for t,n,g in geom_items:
        if n==return_net and isinstance(t,Via) and point(t.position)==anchors[1]:
            via=t; break
    else:
        raise ValueError('Existing cap return is not a single edge to a retained via')
    end_return = point(via.position)
    cap_return_width = float(spur.width)
    maximum_return = dist(return_center,end_return)
    bb = start_shape.bounds
    spans = (bb[2]-bb[0],bb[3]-bb[1])
    axis = int(spans[1]>spans[0])
    facing = 1 if start[axis] > poses[owner][axis] else -1
    lead=spans[axis]/2+width/2+GRID_MARGIN_MM
    outline=spec['board_outline_mm']
    contour=Polygon(outline.get('vertices_mm') or _rounded_rect_points(
        outline['width'],outline['height'],outline.get('corner_radius_mm',0.)))
    isolated, body_guards = reserve(board,report,outline,spec)
    component_by_ref = {c['refdes']:dict(c,side=as_built[c['refdes']]) for c in spec['components']}
    bodies={r:world_box(component_envelope(c)['bbox_mm'],poses[r]) for r,c in component_by_ref.items() if as_built[r]=='top'}
    early_board=Board.from_file(str(before_routing_pcb))
    _, early_pads=lookups(early_board)
    assert [(r,p.number,g.wkb) for r,p,g in pads]==[(r,p.number,g.wkb) for r,p,g in early_pads]
    early_names={n.number:n.name for n in early_board.nets}
    early_items=[(t,early_names[t.net],geom_track(t)) for t in early_board.traceItems]
    early_spur, = [t for t,n,g in early_items if n==return_net and isinstance(t,Segment)
                   and {point(t.start),point(t.end)}==set(anchors)]
    assert float(early_spur.width)==cap_return_width
    assert any(n==return_net and isinstance(t,Via) and point(t.position)==end_return and t.size==via.size
               for t,n,g in early_items)
    # Retain exact frozen copper for the strict profile. The earlier placement
    # profile reserves protected and ground copper but has not allocated other signal routes.
    obstacle_data={}
    for strategy in ('frozen_rest','protected_and_ground','unrouted_ground_skeleton'):
        physical = {n:[] for n in (link_net,return_net)}
        shared = []
        for r,pad,g in pads:
            if r==ref:
                continue
            n=pad.net.name if pad.net else ''
            if n in physical:
                physical[n].append(g)
            else:
                shared.append(g)
        route_items = early_items if strategy=='unrouted_ground_skeleton' else geom_items
        for t,n,g in route_items:
            if g is None or t is spur or t is early_spur:
                continue
            keep = strategy!='protected_and_ground' or n==return_net or n in protected
            if not keep:
                continue
            if n in physical:
                physical[n].append(g)
            else:
                shared.append(g)
        common=unary_union([*shared,*isolated])
        foreign_link=unary_union([common,*physical[return_net]])
        foreign_return=unary_union([common,*physical[link_net]])
        # The shunt capacitor's pads move together. Its old return spur is the
        # only copper removed. All existing components and the return via stay.
        obstacle_data[strategy]=(
            foreign_link.buffer(gap+width/2,quad_segs=16),
            foreign_return.buffer(gap+cap_return_width/2,quad_segs=16),
            foreign_link.buffer(gap,quad_segs=16),foreign_return.buffer(gap,quad_segs=16),
            foreign_link,foreign_return,
        )
    edge_link=contour.buffer(-BOARD_EDGE_CLEARANCE_MM-width/2-GRID_MARGIN_MM)
    edge_return=contour.buffer(-BOARD_EDGE_CLEARANCE_MM-cap_return_width/2-GRID_MARGIN_MM)
    pad_edge=contour.buffer(-BOARD_EDGE_CLEARANCE_MM)
    body_conflicts=unary_union([*(g for r,g in bodies.items() if r!=ref),*body_guards])
    counters={s:Counter() for s in obstacle_data}
    candidates={s:[] for s in obstacle_data}
    pose_issues=Counter()
    original_pose_result={}
    steps=round(GRID_RADIUS/GRID_STEP)
    for i,j,t in product(range(-steps,steps+1),range(-steps,steps+1),range(4)):
        if hypot(i*GRID_STEP,j*GRID_STEP)>GRID_RADIUS+1e-8:
            continue
        pose = (round(old_pose[0]+GRID_STEP*i,6),round(old_pose[1]+GRID_STEP*j,6),float(t*90))
        body = to_pose(bodies[ref],pose,old_pose).buffer(BODY_MARGIN)
        sg,rg=(to_pose(q,pose,old_pose) for q in (signal_shape,return_shape))
        which = 'body_clearance' if body.intersects(body_conflicts) else (
            'copper_edge' if not pad_edge.covers(sg) or not pad_edge.covers(rg) else None)
        is_initial=tuple(old_pose)==pose
        if which:
            pose_issues[which]+=1
            if is_initial: original_pose_result['pose']=which
            continue
        route_options=tuple(local_lines(start,xy(sg),axis,facing,lead))
        return_options=tuple(return_lines(xy(rg),end_return))
        for strategy, (link_block,ret_block,link_pad_block,ret_pad_block,link_foreign,ret_foreign) in obstacle_data.items():
            reason=None
            if sg.intersects(link_pad_block) or rg.intersects(ret_pad_block):
                reason='pad_clearance'
            else:
                legal_link=[l for l in route_options if ok(l,link_block,edge_link,rg,gap+width/2)
                            and l.distance(link_foreign) >= gap+width/2]
                legal_return=[l for l in return_options if ok(l,ret_block,edge_return,sg,gap+cap_return_width/2)
                              and l.distance(ret_foreign) >= gap+cap_return_width/2]
                if not legal_link:
                    reason='link_escape'
                elif not legal_return:
                    reason='return_escape'
                else:
                    pairset=[(l,r) for l,r in product(legal_link,legal_return)
                             if l.distance(r) >= gap+(width+cap_return_width)/2]
                    if not pairset:
                        reason='link_return_interference'
                    else:
                        pair=min(pairset, key=lambda p:(p[0].length,p[1].length,list(p[0].coords)))
                        has_nonworse=any(p[1].length<=maximum_return+1e-6 for p in pairset)
                        if has_nonworse:
                            pair=min((p for p in pairset if p[1].length<=maximum_return+1e-6),
                                     key=lambda p:(p[0].length,p[1].length,list(p[0].coords)))
                        l,r=pair
                        screen_copper_gap=min(l.distance(link_foreign)-width/2,l.distance(rg)-width/2,
                                              r.distance(ret_foreign)-cap_return_width/2,r.distance(sg)-cap_return_width/2,
                                              l.distance(r)-(width+cap_return_width)/2,
                                              sg.distance(link_foreign),rg.distance(ret_foreign))
                        if screen_copper_gap < gap-1e-8:
                            counters[strategy]['exact_clearance']+=1
                            continue
                        row=dict(pose_xy_angle=pose,displacement_mm=round(dist(pose[:2],old_pose[:2]),6),
                                 fixed_return_not_longer=has_nonworse,
                                 copper_gap_mm=round(screen_copper_gap,6), **recorded(pair))
                        candidates[strategy].append(row)
                        reason='path_pair'
            if is_initial:
                original_pose_result[strategy]=reason if reason!='path_pair' else candidates[strategy][-1]
            counters[strategy][reason]+=1
    for strategy in candidates:
        candidates[strategy].sort(key=lambda r:(not r['fixed_return_not_longer'],r['link_mm'],r['displacement_mm'],r['pose_xy_angle']))
    prior_links = [t for t in json.loads(historic_file.read_text())['segments'] if t['net']==link_net]
    assert prior_links and all(t['layer']=='F.Cu' and t['width_mm']==width for t in prior_links)
    assert all(a['end_xy']==b['start_xy'] for a,b in zip(prior_links,prior_links[1:]))
    historic_line=LineString([prior_links[0]['start_xy'],*(t['end_xy'] for t in prior_links)])
    original=LineString(original_pose_result['unrouted_ground_skeleton']['link_points_xy'])
    historic_delta=original.hausdorff_distance(historic_line)
    if historic_delta > GRID_MARGIN_MM:
        raise ValueError(f'Prior fixed-link control changed shape: {historic_delta} mm')
    # Geometric obstacle witness on the contact's mandatory first egress.
    exit_center=list(start)
    exit_center[axis]+=facing*lead
    first_leg=LineString([start,exit_center])
    witness=[]
    for t,n,g in geom_items:
        if g is not None and n!=link_net and g.distance(first_leg)<gap+width/2:
            witness.append(dict(net=n,kind=type(t).__name__,min_edge_to_centerline_mm=round(g.distance(first_leg),6),
                                required_mm=round(gap+width/2,6),position_xy=point(t.position) if isinstance(t,Via) else None))
    return dict(
        input_sha256=hashes,manifest_sha256=digest(manifest_path),
        imported_source_sha256={name:digest(Path(name)) for name in (
            'cloud_pcb/general_solver/direct_repair.py','cloud_pcb/general_solver/electrical.py',
            'cloud_pcb/general_solver/geometry.py','cloud_pcb/general_solver/run_blind.py',
            'cloud_pcb/general_solver/semantics.py','cloud_pcb/layout_route/dsn_ses_bridge.py')},
        prior_fixed_link_control=dict(
            evidence=str(historic_file),evidence_sha256=digest(historic_file),manifest_sha256=digest(historic_manifest),
            hausdorff_distance_mm=round(historic_delta,6)),
        scope='geometric feasibility screen only; saved copper, assembly and independent gates not regenerated',
        target=dict(component=ref,owner=owner,net=link_net,return_net=return_net,
                    source_pin=target['owner_pin'],cap_pin=target['cap_pin'],original_pose=old_pose,
                    original_signal_pad_xy=round_xy(xy(signal_shape)),owner_pad_xy=round_xy(start),
                    ground_via_xy=end_return,original_ground_stub_mm=round(maximum_return,6)),
        search=dict(grid_step_mm=GRID_STEP,grid_radius_mm=GRID_RADIUS,angles_deg=[0,90,180,270],
                    body_margin_mm=BODY_MARGIN,in_plane_edge_clearance_mm=BOARD_EDGE_CLEARANCE_MM,
                    routed_class_width_mm=width,minimum_screen_clearance_mm=gap,physical_clearance_in_dsn_mm=dsn_clearance),
        original_pose_result=original_pose_result,pose_rejections=dict(pose_issues),
        strategies={s:dict(counts=dict(counters[s]),qualifying_return_count=sum(r['fixed_return_not_longer'] for r in candidates[s]),
                           best=candidates[s][:8]) for s in candidates},
        mandatory_egress=dict(point_xy=round_xy(exit_center),frozen_copper_obstacles=witness),
    )


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('frozen_case',type=Path)
    parser.add_argument('historical_preroute_run',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--expect-manifest-sha256',required=True)
    args=parser.parse_args()
    result=run(args.frozen_case,args.historical_preroute_run,args.expect_manifest_sha256)
    with args.output.open('x') as stream:
        json.dump(result,stream,indent=2)
        stream.write('\n')
