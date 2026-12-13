"""Measure two-terminal differential path length and geometric skew in KiCad."""

import math
from collections import defaultdict
from itertools import combinations

import networkx as nx
from kiutils.items.brditems import Segment, Via
from shapely import get_coordinates
from shapely.affinity import rotate
from shapely.errors import GEOSException
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

from cloud_pcb.general_solver.geometry import has_drill_offset, via_barrel_length_mm
from cloud_pcb.layout_route.dsn_ses_bridge import _rotate_kicad

# 1 µm per axis covers native µm serialization and still requires a unique
# route vertex at each pad. This distance contributes to the reported error.
TERMINAL_TOLERANCE_MM = math.sqrt(2) / 1000
TERMINAL_PAD_BYPASS = 'terminal_pad_bypass'


def _terminals(board, net, endpoints):
    if len(endpoints) != 2 or len({tuple(endpoint) for endpoint in endpoints}) != 2:
        raise ValueError('exactly two distinct declared terminals are required')
    pads = []
    for ref, number in endpoints:
        matches = [(fp, pad) for fp in board.footprints if fp.properties.get('Reference') == ref
                   for pad in fp.pads if str(pad.number) == str(number)]
        if len(matches) != 1:
            raise ValueError(f'{ref}-{number} does not identify exactly one pad')
        fp, pad = matches[0]
        if pad.net is None or pad.net.name != net or pad.type not in ('smd', 'thru_hole'):
            raise ValueError(f'{ref}-{number} lacks a supported same-net terminal pad')
        if has_drill_offset(pad):
            raise ValueError(f'{ref}-{number} has an unsupported offset copper terminal')
        if (pad.shape not in ('circle', 'oval', 'rect', 'roundrect') or pad.customPadPrimitives
                or not all(math.isfinite(value) and value > 0 for value in (pad.size.X, pad.size.Y))):
            raise ValueError(f'{ref}-{number} lacks a supported copper pad shape')
        dx, dy = _rotate_kicad(pad.position.X, pad.position.Y, fp.position.angle or 0)
        xy = (fp.position.X + dx, fp.position.Y + dy)
        if any(not math.isfinite(value) for value in xy):
            raise ValueError('non-finite pad position')
        tolerance = min(TERMINAL_TOLERANCE_MM, pad.size.X / 2, pad.size.Y / 2)
        rectangle = None
        if pad.type == 'smd' and pad.shape == 'rect' and not pad.chamfer and pad.chamferRatio is None:
            x, y = xy
            rectangle = rotate(box(x - pad.size.X / 2, y - pad.size.Y / 2,
                                   x + pad.size.X / 2, y + pad.size.Y / 2),
                               -float(pad.position.angle or 0), origin=xy)
        pads.append((f'{ref}-{number}', xy, set(pad.layers), tolerance, rectangle, pad))
    return pads


def _unmodeled_contact(lines, center, diameter, anchored):
    """Require every contacting trace to join the center locally on this layer."""
    # Connect short subdivisions through common endpoints inside the
    # contact envelope. A remote junction cannot account for a local touch.
    local = nx.Graph()
    xy = center.coords[0]
    local.add_node(xy)
    for index, (line, width) in enumerate(lines):
        reach = (diameter + width) / 2 + 1e-9
        if line.distance(center) > reach:
            continue
        if not anchored:
            return True
        local.add_node(index)
        if line.covers(center):
            local.add_edge(index, xy)
        for end in line.coords:
            if math.dist(end, xy) <= reach:
                local.add_edge(index, end)
    return not nx.is_connected(local)


def _trace_graph(board, net_number):
    graph = nx.Graph()
    layer_traces = defaultdict(list)
    vias = []
    split_by_layer = defaultdict(set)
    for item in board.traceItems:
        if item.net != net_number:
            continue
        if isinstance(item, Segment):
            a, b = (item.start.X, item.start.Y), (item.end.X, item.end.Y)
            if (not item.layer.endswith('.Cu') or item.width <= 0 or a == b
                    or not all(math.isfinite(v) for v in (*a, *b, item.width))):
                raise ValueError('invalid route segment geometry')
            layer_traces[item.layer].append((LineString([a, b]), item.width))
        elif isinstance(item, Via):
            xy = (item.position.X, item.position.Y)
            if (len(item.layers) != 2 or len(set(item.layers)) != 2 or not 0 < item.drill < item.size
                    or not all(math.isfinite(v) for v in (*xy, item.drill, item.size))):
                raise ValueError('invalid plated via geometry')
            vias.append((item, xy))
            for layer in item.layers:
                split_by_layer[layer].add(xy)
        else:
            raise ValueError(f'unsupported route item: {type(item).__name__}')
    if any(zone.net == net_number and not zone.keepoutSettings for zone in board.zones):
        raise ValueError('the net contains zone copper, without a unique centerline')

    for layer, lines in layer_traces.items():
        combined = unary_union([line for line, _ in lines])
        parts = combined.geoms if combined.geom_type == 'MultiLineString' else (combined,)
        for part in parts:
            points = list(part.coords)
            for a, b in zip(points, points[1:]):
                line = LineString([a, b])
                splits = [xy for xy in split_by_layer[layer] if xy not in (a, b) and line.covers(Point(xy))]
                splits.sort(key=lambda xy: math.dist(a, xy))
                splits = [a, *splits, b]
                for start, end in zip(splits, splits[1:]):
                    graph.add_edge((layer, *start), (layer, *end), length=math.dist(start, end))

    stackup = getattr(board.setup.stackup, 'layers', ())
    copper_order = [layer.name for layer in stackup if layer.name.endswith('.Cu')]
    for item, xy in vias:
        first, last = item.layers
        span = None
        if (len(copper_order) == len(set(copper_order))
                and first in copper_order and last in copper_order):
            low, high = sorted((copper_order.index(first), copper_order.index(last)))
            span = set(copper_order[low:high + 1])

        # Centerline noding only models the two end layers. A trace crossing
        # the land on another layer, or grazing it off axis, can close a loop
        # without creating a graph vertex. Do this before skipping one-ended vias.
        center = Point(xy)
        for layer, lines in layer_traces.items():
            if span is not None and layer in copper_order and layer not in span:
                continue
            anchored = layer in item.layers and (layer, *xy) in graph
            if _unmodeled_contact(lines, center, item.size, anchored):
                raise ValueError(f'unmodeled via contact on {layer} at {xy}')

        if not all((layer, *xy) in graph for layer in item.layers):
            continue
        if span is None or any(
            layer.thickness is None or not math.isfinite(layer.thickness) or layer.thickness <= 0 for layer in stackup
        ):
            raise ValueError('declared stackup thickness is required to measure a via path')
        graph.add_edge((first, *xy), (last, *xy), length=via_barrel_length_mm(board, item))
    return graph


def _pad_shortcut(path, rectangle):
    """Find a geometric shortcut from the route anchor through actual terminal copper."""
    layer = path[0][0]
    start = Point(path[0][1:])
    if not rectangle.covers(start):
        return None
    last = start
    traveled = prefix_length = 0.
    for before, after in zip(path, path[1:]):
        if before[0] != layer or after[0] != layer:
            break
        segment = LineString([before[1:], after[1:]])
        intersection = get_coordinates(segment.intersection(rectangle))
        if len(intersection):
            last = max((Point(xy) for xy in intersection), key=segment.project)
            prefix_length = traveled + segment.project(last)
        traveled += segment.length
    chord = start.distance(last)
    if prefix_length - chord <= 1e-8:
        return None
    # A rectangle is convex, so both endpoints lying in it prove the chord.
    return dict(layer=layer, point_xy_mm=list(last.coords[0]), route_prefix_mm=prefix_length,
                direct_inside_pad_mm=chord)


def _other_pad_contacts(board, pad, xy, anchor_layer):
    """Find possible contact on a second layer even without a centerline vertex."""
    if pad.type != 'thru_hole':
        return []
    # Each supported land is a point, line or rectangle swept by a disk.
    # Distance to that core avoids polygonizing arcs or filling empty corners.
    x, y = xy
    w, h = pad.size.X / 2, pad.size.Y / 2
    radius = 0.
    if pad.shape == 'circle':
        if w != h:
            raise ValueError('circular through pad has unequal diameters')
        radius = w
    elif pad.shape == 'oval':
        radius = min(w, h)
    elif pad.shape == 'roundrect' and pad.roundrectRatio is not None:
        if not 0 < pad.roundrectRatio <= .5:
            raise ValueError('invalid through pad corner ratio')
        radius = 2 * min(w, h) * pad.roundrectRatio
    w, h = w - radius, h - radius
    angle = float(pad.position.angle or 0)
    if not math.isfinite(angle):
        raise ValueError('invalid through pad angle')
    if w == h == 0:
        core = Point(xy)
    elif min(w, h) == 0:
        core = LineString([(x-w, y-h), (x+w, y+h)])
    else:
        core = box(x-w, y-h, x+w, y+h)
    land = rotate(core, -angle, origin=xy)
    contacts = set()
    for item in board.traceItems:
        if not isinstance(item, Segment) or item.net != pad.net.number or item.layer == anchor_layer:
            continue
        trace = LineString([(item.start.X, item.start.Y), (item.end.X, item.end.Y)])
        if trace.distance(land) <= radius + item.width / 2 + 1e-9:
            contacts.add(item.layer)
    return sorted(contacts)


def _path_evidence(board, net, endpoints, graph):
    try:
        terminals = _terminals(board, net, endpoints)
        nodes, errors = [], []
        for label, xy, layers, tolerance, _, pad in terminals:
            matches = [(vertex, math.dist(xy, vertex[1:])) for vertex in graph
                       if (vertex[0] in layers or '*.Cu' in layers) and math.dist(xy, vertex[1:]) <= tolerance]
            if len(matches) != 1:
                return {'length_mm': None, 'pad': label,
                        'reason': f'{label} has {len(matches)} possible route vertices at the pad center',
                        'candidate_vertices': [list(vertex) for vertex, _ in sorted(matches)]}
            vertex, error = matches[0]
            contacts = _other_pad_contacts(board, pad, xy, vertex[0])
            if contacts:
                return {'length_mm': None, 'pad': label, 'route_vertex': list(vertex),
                        'possible_contact_layers': contacts,
                        'reason': f'{label} has possible through-pad contact on {", ".join(contacts)}'}
            nodes.append(vertex)
            errors.append(error)
        if nodes[0] == nodes[1] or not nx.has_path(graph, *nodes):
            raise ValueError('terminal vertices do not have a distinct connected path')
        connected = graph.subgraph(nx.node_connected_component(graph, nodes[0]))
        if not nx.is_tree(connected):
            raise ValueError('the connected route contains multiple centerline paths')
        path = nx.shortest_path(connected, *nodes)
        length = sum(connected[a][b]['length'] for a, b in zip(path, path[1:]))
        evidence = {'length_mm': length, 'pad_alignment_bound_mm': sum(errors),
                    'terminals': [dict(pad=item[0], route_vertex=list(vertex)) for item, vertex in zip(terminals, nodes)]}
        shortcuts = []
        for terminal, oriented_path in zip(terminals, (path, path[::-1])):
            label, _, _, _, rectangle, _ = terminal
            if rectangle is not None:
                shortcut = _pad_shortcut(oriented_path, rectangle)
                if shortcut is not None:
                    shortcuts.append(dict(pad=label, **shortcut))
        if shortcuts:
            evidence['terminal_shortcuts'] = shortcuts
            reductions = [item['route_prefix_mm'] - item['direct_inside_pad_mm'] for item in shortcuts]
            # The two shortcuts can be combined only if their route intervals do not overlap.
            if sum(item['route_prefix_mm'] for item in shortcuts) <= length:
                evidence['alternate_length_mm'] = length - sum(reductions)
            else:
                evidence['alternate_length_mm'] = length - max(reductions)
        return evidence
    except (GEOSException, KeyError, TypeError, ValueError) as exc:
        return {'length_mm': None, 'reason': str(exc)}


def _net_length(board, spec, net):
    try:
        if not isinstance(net, str) or not net.strip():
            raise ValueError('a named differential net is required')
        numbers = [entry.number for entry in board.nets if entry.name == net]
        if len(numbers) != 1 or numbers[0] <= 0 or sum(entry.number == numbers[0] for entry in board.nets) != 1:
            raise ValueError('net assignment is missing or ambiguous')
        number = numbers[0]
        declared = spec['nets'].get(net, [])
        endpoints = []
        for endpoint in declared:
            if not isinstance(endpoint, (list, tuple)) or len(endpoint) != 2:
                raise ValueError('invalid terminal declaration')
            ref, pin = endpoint
            if not isinstance(ref, str) or not ref or type(pin) not in (str, int) or not str(pin):
                raise ValueError('invalid terminal identity')
            endpoints.append((ref, str(pin)))
        if len(endpoints) < 2 or len(set(endpoints)) != len(endpoints):
            raise ValueError('distinct declared terminals are required')

        observed = set()
        for fp in board.footprints:
            for pad in fp.pads:
                if pad.net is None or (pad.net.name != net and pad.net.number != number):
                    continue
                if pad.net.name != net or pad.net.number != number:
                    raise ValueError('pad net name and number disagree')
                observed.add((str(fp.properties.get('Reference') or ''), str(pad.number)))
        extra = observed.difference(endpoints)
        if extra:
            return {'length_mm': None, 'reason': 'the board has undeclared same-net pads',
                    'undeclared_pads': [list(item) for item in sorted(extra)]}

        graph = _trace_graph(board, number)
        if len(endpoints) == 2:
            return _path_evidence(board, net, endpoints, graph)

        # No implicit endpoint correspondence across differential nets. Bound
        # quadratic diagnostics without selecting a favored subset of terminals.
        result = {'length_mm': None, 'terminal_count': len(endpoints),
                  'reason': 'multiple terminals require explicit path correspondence'}
        if len(endpoints) <= 16:
            components = sorted(nx.connected_components(graph), key=min)
            result['centerline_components'] = [
                {'vertices': len(nodes), 'independent_cycles': graph.subgraph(nodes).number_of_edges() - len(nodes) + 1}
                for nodes in components
            ]
            result['terminal_paths'] = [
                {'endpoints': [list(item) for item in pair], **_path_evidence(board, net, pair, graph)}
                for pair in combinations(sorted(endpoints), 2)
            ]
        else:
            result['diagnostic_limit'] = 16
        return result
    except (GEOSException, KeyError, TypeError, ValueError) as exc:
        return {'length_mm': None, 'reason': str(exc)}


def measure_differential_paths(board, spec):
    """Check the independent geometric path against explicit length skew limits."""
    pairs = []
    for pair in spec['design_requirements'].get('differential_pairs', []):
        positive, negative = pair['pos_net'], pair['neg_net']
        measured = {net: _net_length(board, spec, net) for net in (positive, negative)}
        value = pair.get('max_skew_mm')
        limit = value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None
        result = {'pos_net': positive, 'neg_net': negative, 'paths': measured,
                  'max_skew_mm': limit, 'status': 'UNKNOWN'}
        if positive == negative or limit is None:
            result['reason'] = 'distinct pair nets and a finite non-negative skew limit are required'
        elif all(path['length_mm'] is not None for path in measured.values()):
            skew = abs(measured[positive]['length_mm'] - measured[negative]['length_mm'])
            alignment = sum(path['pad_alignment_bound_mm'] for path in measured.values())
            minimum, maximum = max(0., skew - alignment), skew + alignment
            status = 'PASS' if maximum <= limit else 'FAIL' if minimum > limit else 'UNKNOWN'
            result.update(skew_mm=skew, skew_interval_mm=[minimum, maximum], status=status)
            if status == 'PASS':
                alternatives = [abs(measured[changed]['alternate_length_mm'] - measured[fixed]['length_mm'])
                                for changed, fixed in ((positive, negative), (negative, positive))
                                if 'alternate_length_mm' in measured[changed]]
                if alternatives and max(alternatives) - alignment > limit:
                    result.update(status='UNKNOWN', reason_code=TERMINAL_PAD_BYPASS,
                                  reason='A continuous terminal pad provides an alternate path exceeding the skew limit',
                                  alternate_skew_mm=max(alternatives))
        pairs.append(result)
    return {'passed': bool(pairs) and all(pair['status'] == 'PASS' for pair in pairs), 'pairs': pairs}
