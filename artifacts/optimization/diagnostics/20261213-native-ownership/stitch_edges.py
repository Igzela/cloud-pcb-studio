"""Diagnostic board material from KiCad Edge.Cuts, in Gerber mm (Y inverted)."""
import math
from pathlib import Path

import networkx as nx
from kiutils.utils.sexpr import parse_sexp
from shapely.geometry import Polygon


def _children(item):
    return [field for field in item if isinstance(field, list) and field]


def _inspect(item, edges, depth=0):
    if item[0] == 'keepout':
        raise ValueError('unsupported keepout')
    fields = _children(item)
    layers = [f for f in fields if f[0] in ('layer', 'layers')]
    if any('Edge.Cuts' in f[1:] for f in layers):
        if (depth != 1 or item[0] not in ('gr_line', 'gr_rect')
                or layers != [['layer', 'Edge.Cuts']]):
            raise ValueError(f'unsupported Edge.Cuts item: {item[0]}')
        if any(f[0] in ('angle', 'rotate', 'radius', 'corner_radius') for f in fields):
            raise ValueError('unsupported edge transformation')
        if any(f[0] == 'fill' and f[1:] != ['none'] for f in fields):
            raise ValueError('unsupported filled edge')
        edges.append((item[0], fields))
    for field in fields:
        _inspect(field, edges, depth + 1)


def _xy(fields, name):
    matches = [f for f in fields if f[0] == name]
    if len(matches) != 1 or len(matches[0]) != 3:
        raise ValueError('missing or ambiguous edge endpoint')
    _, x, y = matches[0]
    if not all(type(v) in (float, int) and math.isfinite(v) for v in (x, y)):
        raise ValueError('invalid edge coordinates')
    return x, -y


def outline(pcb_path):
    """One simple outer loop and zero or more disjoint, strictly interior cutouts."""
    text = Path(pcb_path).read_text(encoding='utf-8')
    try:
        roots = parse_sexp('(' + text + ')')
    except (AssertionError, IndexError) as exc:
        raise ValueError('malformed board') from exc
    if len(roots) != 1 or roots[0][:1] != ['kicad_pcb']:
        raise ValueError('expected one KiCad board')
    edges = []
    _inspect(roots[0], edges)
    graph = nx.Graph()
    for kind, fields in edges:
        a, b = _xy(fields, 'start'), _xy(fields, 'end')
        points = [a, b] if kind == 'gr_line' else [a, (a[0], b[1]), b, (b[0], a[1]), a]
        for u, v in zip(points, points[1:]):
            if u == v or graph.has_edge(u, v):
                raise ValueError('zero-length or duplicate edge')
            graph.add_edge(u, v)
    if not graph or any(degree != 2 for _, degree in graph.degree()):
        raise ValueError('missing, open or branched Edge.Cuts')
    loops = [Polygon(points) for points in nx.cycle_basis(graph)]
    if any(not p.is_valid or p.area <= 0 for p in loops):
        raise ValueError('invalid edge loop')
    shell = max(loops, key=lambda p: p.area)
    holes = [p for p in loops if p is not shell]
    if any(not shell.contains_properly(h) or any(h.intersects(k) for k in holes[:i])
           for i, h in enumerate(holes)):
        raise ValueError('multiple boards, nested, intersecting or touching edge loops')
    return Polygon(shell.exterior, [h.exterior for h in holes])
