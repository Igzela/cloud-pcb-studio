"""Diagnostic local octagonal bypass of an isolated round NPTH on an axial segment."""
from collections import defaultdict
from copy import deepcopy
from itertools import pairwise
import json
from math import hypot, sqrt
from pathlib import Path
import sys
from uuid import uuid4

from kiutils.board import Board
from kiutils.items.brditems import Segment
from kiutils.items.common import Position
from shapely.geometry import LineString, Polygon
from cloud_pcb.general_solver.direct_repair import _board_obstacles, _can_fit
from cloud_pcb.verify_gate.npth_tracks import audit_npth_tracks
from ownership import digest
from npth_contacts import filter_paths


def paths(row, reserve=.505):
    a, b = row['start_mm'], row['end_mm']
    h, = row['drill_axis_mm']
    length = hypot(b[0]-a[0], b[1]-a[1])
    u, v = (b[0]-a[0])/length, (b[1]-a[1])/length
    if u*v != 0:
        return
    mid = (h[0]-a[0])*u + (h[1]-a[1])*v
    offset = (a[1]-h[1])*u - (a[0]-h[0])*v
    radius = (row['width_mm']+row['diameter_mm'])/2 + reserve
    for side in (1,-1):
        x = radius*(sqrt(2)-1)
        y = x+radius-side*offset
        if min(mid, length-mid) <= y:
            continue
        def world(t, r):
            return (round(h[0]+u*t-v*r, 5), round(h[1]+v*t+u*r, 5))
        yield LineString([a,world(-y,offset),world(-x,side*radius),
                          world(x,side*radius),world(y,offset),b])
        # Try an offset lead-in on either side where the original approach grazes copper.
        for shift in (-row["width_mm"], row["width_mm"]):
            distance = mid - y
            step = abs(shift)
            if distance > 3*step:
                yield LineString([a, world(-mid+step,offset+shift), world(-y-2*step,offset+shift),
                                  world(-y-step,offset),world(-y,offset),world(-x,side*radius),
                                  world(x,side*radius),world(y,offset),b])


def bypass(case, src, dest, clearance=.15, reserve=.505):
    if not .50 <= reserve <= 1.0:
        raise ValueError("outside diagnostic reserve range")
    spec = json.loads((case/'effective_spec.json').read_text())
    report = json.loads((case/'blind_run_report.json').read_text())
    protected = {p[k] for p in spec['design_requirements']['differential_pairs'] for k in ('pos_net','neg_net')}
    outline = Polygon(spec['board_outline_mm']['vertices_mm'])
    board = Board.from_file(str(src))
    segments = [s for s in board.traceItems if isinstance(s, Segment)]
    names = {n.number:n.name for n in board.nets}
    check = audit_npth_tracks(src,.5)
    if check['issues']:
        raise ValueError(check['issues'])
    edits = []
    for row in check['violations']:
        target = segments[row['segment_index']]
        net = names[target.net]
        if not net or net in protected or len(row['drill_axis_mm'])!=1 or target not in board.traceItems:
            continue
        _, obstacles = _board_obstacles(board, report['keepouts'])
        candidates = [path for path in paths(row, reserve) if _can_fit(path, target.layer, net, target.width,
                       set(), outline, obstacles, defaultdict(lambda:clearance))]
        candidates, rejected = filter_paths(board, target, candidates)
        edits.append(dict(segment=row["segment_index"], feasible=len(candidates), contact_rejections=rejected))
        if not candidates:
            continue
        chosen = min(candidates,key=lambda line:line.length)
        board.traceItems.remove(target)
        for a,b in pairwise(chosen.coords):
            s = deepcopy(target)
            s.start, s.end = Position(X=a[0],Y=a[1]), Position(X=b[0],Y=b[1])
            s.tstamp = str(uuid4())
            board.traceItems.append(s)
    dest.mkdir()
    output = dest/'routed.kicad_pcb'
    board.to_file(str(output))
    result = dict(reserve_mm=reserve, clearance_mm=clearance, input=digest(src), edits=edits, npth=audit_npth_tracks(output,.5))
    (dest/'trial.json').write_text(json.dumps(result,indent=2))
    print(edits,result['npth']['measured_min_mm'])


if __name__ == '__main__':
    bypass(*map(Path,sys.argv[1:4]), float(sys.argv[4]) if len(sys.argv)>4 else .15, float(sys.argv[5]) if len(sys.argv)>5 else .505)
