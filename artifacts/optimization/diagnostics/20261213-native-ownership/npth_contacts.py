"""Reject bypasses that lose existing same-net contacts or introduce new ones."""
from kiutils.items.brditems import Arc, Segment, Via
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad
from cloud_pcb.general_solver.geometry import copper_arc_points
from cloud_pcb.verify_gate.gerber_drc import _via_copper_span


def axis(s):
    return LineString([(s.start.X, s.start.Y), (s.end.X, s.end.Y)])


def peers(board, target):
    # Raw SES imports only. Never rely on a pour that will be regenerated.
    if any(z.filledPolygons for z in board.zones):
        raise ValueError('expected unfilled copper')
    for i, item in enumerate(board.traceItems):
        if item is target or item.net != target.net:
            continue
        if isinstance(item, Via):
            if target.layer in _via_copper_span(item):
                yield ('via', i), Point(item.position.X, item.position.Y).buffer(item.size/2,quad_segs=64)
        elif isinstance(item, (Arc, Segment)):
            if item.layer == target.layer:
                line = axis(item) if isinstance(item, Segment) else LineString(copper_arc_points(item))
                yield ('trace', i), line.buffer(item.width/2,quad_segs=64)
        else:
            raise ValueError('unmodeled same-net copper')
    for i, fp in enumerate(board.footprints):
        for j, pad in enumerate(fp.pads):
            if (pad.net and pad.net.number == target.net and pad.type != 'np_thru_hole'
                    and (target.layer in pad.layers or '*.Cu' in pad.layers)):
                yield ('pad', i, j), _pad_world_polygon_kicad(fp, pad)


def _parts(g):
    if g.is_empty:
        return
    if hasattr(g, 'geoms'):
        for part in g.geoms:
            yield from _parts(part)
    else:
        yield g


def changes(old, new, peers):
    for key, copper in peers:
        if not old.intersects(copper) and not new.intersects(copper):
            continue
        prior = list(_parts(old.intersection(copper)))
        current = list(_parts(new.intersection(copper)))
        matches = [(i,j) for i,a in enumerate(prior) for j,b in enumerate(current)
                   if a.intersection(b).area > 1e-9]
        left = {i for i,_ in matches}
        right = {j for _,j in matches}
        if len(left) != len(prior):
            yield key, 'lost_or_tangent'
        elif len(right) != len(current):
            yield key, 'new'
        elif len(matches) != len(left) or len(matches) != len(right):
            yield key, 'split_or_merge'


def filter_paths(board, target, candidates):
    nearby = list(peers(board, target))
    before = axis(target).buffer(target.width/2, quad_segs=64)
    accepted, rejected = [], []
    for path in candidates:
        after = unary_union([LineString([a,b]).buffer(target.width/2,quad_segs=64)
                             for a,b in zip(path.coords, path.coords[1:])])
        issues = list(changes(before, after, nearby))
        if issues:
            rejected.append(issues)
        else:
            accepted.append(path)
    return accepted, rejected
