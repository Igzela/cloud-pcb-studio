"""Screen a common bypass around multiple collinear round NPTHs on a single track."""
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
from npth_contacts import filter_paths
from ownership import digest


def candidates(rows, reserve=.505):
    row = rows[0]
    a,b = row['start_mm'], row['end_mm']
    length = hypot(b[0]-a[0],b[1]-a[1])
    u,v = (b[0]-a[0])/length,(b[1]-a[1])/length
    if u*v or len(rows)<2:
        return
    along = []
    for item in rows:
        if len(item['drill_axis_mm']) != 1:
            return
        (x,y), = item['drill_axis_mm']
        if abs((x-a[0])*v-(y-a[1])*u)>1e-6:
            return
        along.append((x-a[0])*u+(y-a[1])*v)
    radius = (max(r['diameter_mm'] for r in rows)+row['width_mm'])/2 + reserve
    for side in (-1,1):
        for multiplier in (1,1.25,1.5,2):
            reach = radius*multiplier
            inset = max(radius*sqrt(2),reach)
            first,last = min(along)-inset,max(along)+inset
            if first <= 0 or last >= length or first+reach >= last-reach:
                continue
            def point(t,h):
                return round(a[0]+u*t-v*h,6),round(a[1]+v*t+u*h,6)
            yield LineString([a,point(first,0),point(first+reach,side*reach),
                              point(last-reach,side*reach),point(last,0),b])


def prepare(case, root):
    source = case/'routed.kicad_pcb'
    spec = json.loads((case/'effective_spec.json').read_text())
    outline = Polygon(spec['board_outline_mm']['vertices_mm'])
    keepouts = json.loads((case/'blind_run_report.json').read_text())['keepouts']
    protected = {p[k] for p in spec['design_requirements']['differential_pairs'] for k in ('pos_net','neg_net')}
    board = Board.from_file(str(source))
    board.zones = [zone for zone in board.zones if zone.keepoutSettings]
    names = {n.number:n.name for n in board.nets}
    segs = [s for s in board.traceItems if isinstance(s,Segment)]
    check = audit_npth_tracks(source,.5)
    if check['issues']:
        raise ValueError(check['issues'])
    root.mkdir()
    def save(arm):
        folder = root/arm
        folder.mkdir()
        path = folder/'routed.kicad_pcb'
        board.to_file(str(path))
        result = dict(input=digest(source),npth=audit_npth_tracks(path,.5))
        (folder/'trial.json').write_text(json.dumps(result,indent=2))
    save('control')
    groups = defaultdict(list)
    for row in check['violations']:
        groups[row['segment_index']].append(row)
    edits = []
    for idx, rows in groups.items():
        if len(rows)<2:
            continue
        target = segs[idx]
        net = names[target.net]
        if not net or net in protected:
            continue
        _, obstacles = _board_obstacles(board,keepouts)
        paths = list(candidates(rows))
        def fits(line):
            return _can_fit(line,target.layer,net,target.width,set(),outline,obstacles,defaultdict(lambda:.20))
        # Only the section between the first and last bends is new copper.
        # Preserve the terminal approaches and check all contacts on the full path.
        full = sum(fits(path) for path in paths)
        feasible = [path for path in paths if fits(LineString(path.coords[1:-1]))]
        accepted,rejected = filter_paths(board,target,feasible)
        result = dict(segment=idx,net=net,holes=len(rows),tested=len(paths),
                      full_path_spacing=full,spacing=len(feasible),rejected=rejected,accepted=len(accepted))
        edits.append(result)
        if not accepted:
            continue
        chosen = min(accepted,key=lambda p:p.length)
        result['chosen'] = list(chosen.coords)
        board.traceItems.remove(target)
        for a,b in pairwise(chosen.coords):
            seg = deepcopy(target)
            seg.start,seg.end = Position(X=a[0],Y=a[1]),Position(X=b[0],Y=b[1])
            seg.tstamp = str(uuid4())
            board.traceItems.append(seg)
    save('tandem')
    print(json.dumps(edits,indent=2))


if __name__=='__main__':
    prepare(*map(Path,sys.argv[1:]))
