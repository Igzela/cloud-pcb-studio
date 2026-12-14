"""Translate a split diagonal between two parallel lead-ins by half a track width."""
from copy import deepcopy
from itertools import pairwise
from collections import defaultdict
from pathlib import Path
from uuid import uuid4
import sys
import json

from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union
from kiutils.board import Board
from kiutils.items.brditems import Segment
from kiutils.items.common import Position

from cloud_pcb.general_solver.direct_repair import _board_obstacles, _can_fit
from cloud_pcb.verify_gate.reference_pours import _collect_fills
from cloud_pcb.verify_gate.npth_tracks import audit_npth_tracks
from npth_contacts import axis, changes, peers
from ownership import digest


def chain(items, a, b):
    # Require unambiguous directed straight continuation and an unbranched seam.
    left = [s for s in items if s.end == a.start]
    right = [s for s in items if s.start == b.end]
    if len(left)!=1 or len(right)!=1:
        return
    first, last = left[0],right[0]
    line = LineString([axis(first).coords[0],axis(a).coords[0],axis(b).coords[-1],axis(last).coords[-1]])
    if len({s.width for s in (first,a,b,last)}) != 1 or not line.is_simple:
        return
    (x0,y0),(x1,y1),(x2,y2),(x3,y3) = line.coords
    if x0!=x1 or x2!=x3 or (y3-y2)*(y1-y0)<=0:
        return
    for shift in (-a.width/2,a.width/2):
        if (y1+shift-y0)*(y1-y0)<=0 or (y3-y2-shift)*(y3-y2)<=0:
            continue
        yield [first,a,b,last], line, LineString([(x0,y0),(x1,y1+shift),(x2,y2+shift),(x3,y3)])


def adjust(case, root, dest):
    src = root/'routed.kicad_pcb'
    saved = root/f'poured-{root.name}.kicad_pcb'
    board = Board.from_file(str(src))
    ref,issues,errors = _collect_fills(Board.from_file(str(saved)), 'GND', read_bridges=True)
    if errors or issues.get('In1.Cu') or not ref.get('In1.Cu'):
        raise ValueError('reference unavailable')
    plane = unary_union(ref['In1.Cu'])
    spec = json.loads((case/'effective_spec.json').read_text())
    keepouts = json.loads((case/'blind_run_report.json').read_text())['keepouts']
    outline = Polygon(spec['board_outline_mm']['vertices_mm'])
    protected = {p[k] for p in spec['design_requirements']['differential_pairs'] for k in ('pos_net','neg_net')}
    names = {n.number:n.name for n in board.nets}
    _,obstacles = _board_obstacles(board,keepouts)
    edits, attempts = [], []
    rows = [s for s in board.traceItems if isinstance(s,Segment) and s.layer=='F.Cu']
    for a in rows:
        net = names[a.net]
        if not net or net in protected or a not in board.traceItems:
            continue
        items = [s for s in rows if s.net==a.net and s in board.traceItems]
        for b in items:
            if a not in board.traceItems:
                break
            if a.end != b.start or a.width != b.width:
                continue
            diagonal = LineString([axis(a).coords[0], axis(b).coords[-1]])
            if abs(diagonal.length-axis(a).length-axis(b).length)>1e-8:
                continue
            dx,dy = a.start.X-a.end.X,a.start.Y-a.end.Y
            if abs(abs(dx)-abs(dy))>1e-7 or not dx:
                continue
            if plane.covers(diagonal.buffer(a.width/2)):
                continue
            for group, old, new in chain(items,a,b):
                before,after = [g.buffer(a.width/2,quad_segs=64) for g in (old,new)]
                if not plane.covers(after):
                    attempts.append('reference')
                    continue
                if not _can_fit(new,a.layer,net,a.width,set(),outline,obstacles,defaultdict(lambda:.20)):
                    attempts.append('spacing')
                    continue
                scratch = deepcopy(board)
                scratch.traceItems = [t for t in scratch.traceItems if t not in group]
                if list(changes(before,after,peers(scratch,a))):
                    attempts.append('contacts')
                    continue
                edits.append(dict(net=net,before=list(old.coords),after=list(new.coords)))
                for s in group:
                    board.traceItems.remove(s)
                for p,q in pairwise(new.coords):
                    s = deepcopy(a)
                    s.start,s.end = Position(X=p[0],Y=p[1]),Position(X=q[0],Y=q[1])
                    s.tstamp = str(uuid4())
                    board.traceItems.append(s)
                _,obstacles = _board_obstacles(board,keepouts)
                break
    dest.mkdir()
    output = dest/'routed.kicad_pcb'
    board.to_file(str(output))
    results = dict(source=digest(src), edits=edits, rejections=attempts, npth=audit_npth_tracks(output,.5))
    (dest/'trial.json').write_text(json.dumps(results,indent=2))
    print(len(edits),attempts)


if __name__=='__main__':
    adjust(*map(Path,sys.argv[1:]))
