"""Identify single-net obstacles whose hypothetical removal connects a blocked window."""
import json
from pathlib import Path
import sys

from shapely.geometry import Point, Polygon, LineString
from shapely.ops import unary_union
from kiutils.board import Board
from kiutils.items.brditems import Segment
from cloud_pcb.general_solver.direct_repair import _board_obstacles
from ownership import digest
from npth_contacts import axis


def probe(case, folder):
    spec = json.loads((case/'effective_spec.json').read_text())
    polygon = Polygon(spec['board_outline_mm']['vertices_mm'])
    keepouts = json.loads((case/'blind_run_report.json').read_text())['keepouts']
    trial = json.loads((folder/'trial.json').read_text())
    src = folder/'routed.kicad_pcb'
    if digest(src)!=trial['npth']['board_sha256']:
        raise ValueError('source changed')
    board = Board.from_file(str(src))
    _, obstacles = _board_obstacles(board,keepouts)
    names = {n.number:n.name for n in board.nets}
    own = {id(p):p.net.name for fp in board.footprints for p in fp.pads if p.type=='thru_hole' and p.net}
    holes = {id(p) for fp in board.footprints for p in fp.pads if p.type=='np_thru_hole'}
    for row in trial['edits']:
        if row.get('reason')!='disconnected window':
            continue
        old = LineString(row['old'])
        a,b = Point(old.coords[0]), Point(old.coords[-1])
        first, = [s for s in board.traceItems if isinstance(s,Segment) and names[s.net]==row['net']
                  and list(axis(s).coords)==list(old.coords)[:2]]
        w = first.width/2
        area = old.envelope.buffer(5).intersection(polygon.buffer(-.502-w))
        masks = []
        for o in obstacles[first.layer]:
            g = o.geometry
            if o.net==row['net'] or area.distance(g)>3+o.extra_radius_mm:
                continue
            if own.get(o.drill_owner)==row['net'] and (g.covers(a) or g.covers(b)):
                continue
            radius = (.505 if o.drill_owner in holes else trial['gap'])+w+o.extra_radius_mm+.002
            masks.append((o.net, g.buffer(radius,quad_segs=24)))
        def connected(skip):
            region = area.difference(unary_union([g for n,g in masks if n not in skip]))
            return any(p.contains(a) and p.contains(b) for p in getattr(region,'geoms',(region,)))
        if connected(set()):
            raise ValueError('did not reproduce barrier')
        nets = sorted({n for n,g in masks if n and g.intersects(area)})
        yield dict(net=row['net'], source=digest(src), layer=first.layer, tested=nets,
                   single_release=[n for n in nets if connected({n})],
                   without_foreign_copper=connected(set(nets)))


if __name__=='__main__':
    print(json.dumps(list(probe(*map(Path,sys.argv[1:]))),indent=2))
