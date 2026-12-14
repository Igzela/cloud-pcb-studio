"""Shift one straight foreign segment to recover a blocked NPTH corridor, without deleting nets."""
from collections import defaultdict
from copy import deepcopy
from itertools import pairwise
from pathlib import Path
import sys
import json
from uuid import uuid4
from shapely.geometry import LineString, Point, Polygon
from kiutils.board import Board
from kiutils.items.brditems import Segment
from kiutils.items.common import Position
from cloud_pcb.general_solver.direct_repair import _can_fit, _board_obstacles
from cloud_pcb.verify_gate.npth_tracks import audit_npth_tracks
from npth_barrier import probe
from npth_contacts import axis, filter_paths
from npth_window import window
from ownership import digest


def shifts(segment):
    (x,y),(a,b) = axis(segment).coords
    length = axis(segment).length
    u,v = (a-x)/length,(b-y)/length
    if u*v:
        return
    for scale in (1,2,3,4):
        step = segment.width*scale
        if step*2 >= length:
            continue
        for sign in (1,-1):
            dx,dy = -v*sign*step,u*sign*step
            yield LineString([(x,y),(x+u*step+dx,y+v*step+dy),(a-u*step+dx,b-v*step+dy),(a,b)])


def replace(board, group, route):
    for seg in group:
        board.traceItems.remove(seg)
    for p,q in pairwise(route.coords):
        seg = deepcopy(group[0])
        seg.start,seg.end = Position(X=p[0],Y=p[1]),Position(X=q[0],Y=q[1])
        seg.tstamp = str(uuid4())
        board.traceItems.append(seg)


def solve(case, src, dest):
    trial = json.loads((src/'trial.json').read_text())
    spec = json.loads((case/'effective_spec.json').read_text())
    protected = {p[k] for p in spec['design_requirements']['differential_pairs'] for k in ('pos_net','neg_net')}
    keepouts = json.loads((case/'blind_run_report.json').read_text())['keepouts']
    poly = Polygon(spec['board_outline_mm']['vertices_mm'])
    board = Board.from_file(str(src/'routed.kicad_pcb'))
    names = {n.number:n.name for n in board.nets}
    gap = trial['gap']
    edits = []
    for item in probe(case,src):
        if item['net'] in protected:
            continue
        row, = [r for r in trial['edits'] if r['net']==item['net']]
        lines = [s for s in board.traceItems if isinstance(s,Segment) and s.layer==item['layer']]
        group = []
        for a,b in pairwise(row['old']):
            seg, = [s for s in lines if names[s.net]==item['net'] and list(axis(s).coords)==[tuple(a),tuple(b)]]
            group.append(seg)
        _,obs = _board_obstacles(board,keepouts)
        candidates = []
        stats = defaultdict(int)
        for peer in lines:
            net = names[peer.net]
            if net not in item['single_release'] or net in protected or not net:
                continue
            if axis(peer).distance(LineString(row['old']))>2:
                continue
            for line in shifts(peer):
                stats['tested'] += 1
                if not _can_fit(line,peer.layer,net,peer.width,set(),poly,obs,defaultdict(lambda:gap)):
                    continue
                stats['spacing'] += 1
                if not filter_paths(board,peer,[line])[0]:
                    continue
                stats['contacts'] += 1
                other = deepcopy(board)
                replace(other,[peer],line)
                evidence,route = window(other,group,poly,keepouts,names,gap)
                if route is None:
                    stats[evidence.get('reason','endpoint')] += 1
                    continue
                replace(other,group,route)
                cost = line.length-axis(peer).length+route.length
                candidates.append((cost,other,dict(peer=net,shift=list(line.coords),repair=evidence)))
        result = dict(net=item['net'],counts=dict(stats),feasible=len(candidates))
        if candidates:
            _,board,result['chosen'] = min(candidates,key=lambda c:c[0])
        edits.append(result)
    dest.mkdir()
    path = dest/'routed.kicad_pcb'
    board.to_file(str(path))
    result = dict(input=digest(src/'routed.kicad_pcb'),edits=edits,npth=audit_npth_tracks(path,.5))
    (dest/'trial.json').write_text(json.dumps(result,indent=2))
    print(edits,result['npth']['status'])


if __name__=='__main__':
    solve(*map(Path,sys.argv[1:]))
