"""Screen one- and two-segment NPTH conflicts within a fixed local window."""
from collections import defaultdict
from copy import deepcopy
from itertools import pairwise
import json
from pathlib import Path
import sys
from uuid import uuid4

from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
from kiutils.items.common import Position
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from cloud_pcb.general_solver.direct_repair import _board_obstacles
from cloud_pcb.verify_gate.npth_tracks import audit_npth_tracks
from npth_contacts import changes, peers, axis
from open_paths import path
from ownership import digest


def window(board, group, outline, keepouts, names, gap, *, search=None):
    old = LineString([axis(group[0]).coords[0]]+[axis(t).coords[-1] for t in group])
    start,end = Point(old.coords[0]),Point(old.coords[-1])
    target = group[0]
    net = names[target.net]
    half = target.width/2
    _,obs = _board_obstacles(board,keepouts)
    npth = {id(p) for fp in board.footprints for p in fp.pads if p.type=='np_thru_hole'}
    own = {id(p) for fp in board.footprints for p in fp.pads if p.type=='thru_hole' and
           p.net and p.net.number==target.net}
    barrels = {(t.position.X,t.position.Y,t.drill/2) for t in board.traceItems
               if isinstance(t,Via) and t.net==target.net}
    area = old.envelope.buffer(5).intersection(outline.buffer(-.502-half))
    cuts, limits = [], []
    for item in obs[target.layer]:
        g = item.geometry
        if item.net==net or area.distance(g)>3+item.extra_radius_mm:
            continue
        if any(g.covers(p) for p in (start,end)):
            if item.drill_owner in own:
                continue
            if g.geom_type=='Point' and (g.x,g.y,item.extra_radius_mm) in barrels:
                continue
        rule = .505 if item.drill_owner in npth else gap
        limit = max(rule,item.zone_clearance_mm)+half+item.extra_radius_mm
        limits.append((g,limit))
        cuts.append(g.buffer(limit+.002,quad_segs=24))
    free = area.difference(unary_union(cuts))
    evidence = dict(net=net,old=list(old.coords),start_free=free.contains(start),end_free=free.contains(end))
    if not evidence['start_free'] or not evidence['end_free']:
        return evidence,None
    route = path(free,start,end) if search is None else search(free, old, target.width)
    if route is None:
        return dict(evidence,reason='disconnected window' if search is None else 'no grid route'),None
    route = LineString([(round(x,6),round(y,6)) for x,y in route.coords])
    # Check serialized grid points and exact unbuffered distances independently.
    if not route.is_simple or not free.covers(route):
        return dict(evidence,reason='rounding or self-intersection'),None
    if any(route.distance(g)<limit for g,limit in limits):
        return dict(evidence, reason='insufficient edge gap'),None
    scratch = deepcopy(board)
    scratch.traceItems = [s for s in scratch.traceItems if s not in group]
    prior = unary_union([axis(s).buffer(s.width/2,quad_segs=64) for s in group])
    issues = list(changes(prior,route.buffer(half,quad_segs=64),
                          peers(scratch,target)))
    if issues:
        return dict(evidence,reason='contact change',issues=issues),None
    return dict(evidence,new=list(route.coords)),route


def screen(case, root, gap, dest, extend=False):
    src = root/'local/routed.kicad_pcb'
    board = Board.from_file(str(src))
    spec = json.loads((case/'effective_spec.json').read_text())
    protected = {p[k] for p in spec['design_requirements']['differential_pairs'] for k in ('pos_net','neg_net')}
    outline = Polygon(spec['board_outline_mm']['vertices_mm'])
    keepouts = json.loads((case/'blind_run_report.json').read_text())['keepouts']
    names = {n.number:n.name for n in board.nets}
    segs = [s for s in board.traceItems if isinstance(s,Segment)]
    check = audit_npth_tracks(src,.5)
    if check['issues']:
        raise ValueError(check['issues'])
    groups = defaultdict(list)
    for idx in sorted({r['segment_index'] for r in check['violations']}):
        t = segs[idx]
        groups[t.net,t.layer,t.width].append(t)
    edits = []
    for (net,layer,width),group in groups.items():
        if not names[net] or names[net] in protected or len(group)>2 or any(a.end!=b.start for a,b in pairwise(group)):
            continue
        record, route = window(board,group,outline,keepouts,names,gap)
        attempts = []
        while extend and not record['end_free'] and len(group)<6:
            # Move the endpoint only along a unique continuation. Never narrow copper.
            options = [s for s in board.traceItems if isinstance(s,Segment) and s.net==net
                       and s.layer==layer and s.start==group[-1].end and s not in group]
            if len(options)!=1 or options[0].width>width:
                break
            attempts.append(record)
            group = group+[options[0]]
            record,route = window(board,group,outline,keepouts,names,gap)
        record['extensions'] = attempts
        edits.append(record)
        if route is None:
            continue
        for t in group:
            board.traceItems.remove(t)
        for a,b in pairwise(route.coords):
            s=deepcopy(group[0])
            s.start,s.end=Position(X=a[0],Y=a[1]),Position(X=b[0],Y=b[1])
            s.tstamp=str(uuid4())
            board.traceItems.append(s)
    dest.mkdir()
    out = dest/'routed.kicad_pcb'
    board.to_file(str(out))
    result = dict(input=digest(src),gap=gap,edits=edits,npth=audit_npth_tracks(out,.5))
    (dest/'trial.json').write_text(json.dumps(result,indent=2))
    print([(row['net'],row['start_free'],row['end_free'],len(row.get('new',[])),row.get('reason')) for row in edits])


if __name__=='__main__':
    screen(Path(sys.argv[1]),Path(sys.argv[2]),float(sys.argv[3]),Path(sys.argv[4]), extend=sys.argv[5:]==["--extend"])
