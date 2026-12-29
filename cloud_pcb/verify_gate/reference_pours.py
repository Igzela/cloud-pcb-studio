"""Compare saved KiCad zone fills in the same board coordinate frame."""

from collections import defaultdict
from copy import copy
import math

from shapely import STRtree, get_parts
from shapely.errors import GEOSException
from shapely.geometry import MultiLineString, Polygon
from shapely.ops import unary_union
from shapely.validation import explain_validity


def _fractured_fill(points):
    """Recognize KiCad hole bridges without repairing arbitrary self-intersections."""
    if points[0] == points[-1]:
        points = points[:-1]
    edges = set(zip(points, points[1:] + points[:1]))
    if len(edges) != len(points) or any(a == b for a, b in edges):
        return None
    # Each artificial cut occurs once in each direction, at identical coordinates.
    paired = {(a, b) for a, b in edges if (b, a) in edges}
    if not paired or any(a[1] != b[1] for a, b in paired):
        return None
    cuts = [(a, b) for a, b in paired if a < b]
    boundary = edges - paired
    successor = dict(boundary)
    if len(successor) != len(boundary) or set(successor.values()) != successor.keys():
        return None
    if any(p not in successor for cut in cuts for p in cut):
        return None
    # Keep a single copy of each cut to reject crossings and partial overlaps.
    if not MultiLineString([*boundary, *cuts]).is_simple:
        return None
    rings = []
    while successor:
        start = next(iter(successor))
        ring = [start]
        while (point := successor.pop(ring[-1])) != start:
            ring.append(point)
        if len(ring) < 3:
            return None
        rings.append(Polygon(ring))
    if len(rings) != len(cuts) + 1:
        return None
    rings.sort(key=lambda ring: ring.area, reverse=True)
    shell, *holes = rings
    if any(h.exterior.is_ccw == shell.exterior.is_ccw for h in holes):
        return None
    result = Polygon(shell.exterior, [h.exterior for h in holes])
    if result.is_valid and result.area > 0 and result.covers(MultiLineString(cuts)):
        return result
    return None


def _collect_fills(board, net_name, *, read_bridges=False):
    matching = [net for net in board.nets if net.name == net_name]
    if len(matching) != 1:
        return {}, {}, [f'Expected one declared net named {net_name!r}']
    number = matching[0].number
    if sum(net.number == number for net in board.nets) != 1:
        return {}, {}, [f'Ambiguous net number for {net_name!r}']
    pieces = defaultdict(list)
    issues = defaultdict(list)
    for zone in board.zones:
        if zone.keepoutSettings or (zone.net != number and zone.netName != net_name):
            continue
        declared = set(zone.layers)
        name = zone.name or '<unnamed zone>'
        if zone.net != number or zone.netName != net_name:
            return {}, {}, [f'Inconsistent net assignment for zone {name!r}']
        reported = set()
        for index, fill in enumerate(zone.filledPolygons):
            if (not isinstance(fill.layer, str) or not fill.layer.endswith('.Cu')
                    or (fill.layer not in declared and '*.Cu' not in declared)):
                return {}, {}, [f'Unexpected filled layer {fill.layer!r} for zone {name!r}']
            reported.add(fill.layer)
            coordinates = [(point.X, point.Y) for point in fill.coordinates]
            if (len(coordinates) < 3 or not all(
                    isinstance(value, (int, float)) and math.isfinite(value)
                    for xy in coordinates for value in xy)):
                issues[fill.layer].append(f'Invalid coordinates for zone {name!r}')
                continue
            polygon = Polygon(coordinates)
            if read_bridges and not polygon.is_valid:
                try:
                    decoded = _fractured_fill(coordinates)
                except GEOSException:
                    decoded = None
                if decoded is not None:
                    polygon = decoded
            if not polygon.is_valid or polygon.is_empty or polygon.area <= 0:
                issues[fill.layer].append(
                    f'Invalid filled polygon {index} for zone {name!r}: {explain_validity(polygon)}')
                continue
            pieces[fill.layer].append(polygon)
        for layer in declared - {'*.Cu'} - reported:
            issues[layer].append(f'Missing saved fill for zone {name!r}')
    return pieces, issues, []


def _locations(pieces, limit=None, digits=9):
    ordered = sorted(pieces, key=lambda shape: (-shape.area, shape.bounds))
    return [dict(area_mm2=round(shape.area, digits), bounds_xyxy_mm=list(shape.bounds))
            for shape in ordered[:limit]]


def _regions(geometry):
    if geometry.is_empty:
        return []
    pieces = [geometry] if geometry.geom_type == 'Polygon' else list(geometry.geoms)
    return _locations(pieces, limit=3, digits=6)


def _fill_topology(before, after):
    """Count splits and merges of planar fill regions with shared interior area."""
    baseline = get_parts(before)
    candidate = get_parts(after)
    tree = STRtree(candidate)
    parents = [0] * len(candidate)
    splits = []
    disappeared = []
    for region in baseline:
        children = []
        for index in tree.query(region):
            # Edge or point contact alone cannot establish retained copper.
            if region.relate_pattern(candidate[index], '2********'):
                children.append(candidate[index])
                parents[index] += 1
        if not children:
            disappeared.append(region)
        elif len(children) > 1:
            children.sort(key=lambda piece: (-piece.area, piece.bounds))
            splits.append(dict(
                baseline_bounds_xyxy_mm=list(region.bounds),
                candidate_regions=len(children),
                smallest_region_bounds_xyxy_mm=list(children[-1].bounds),
                smallest_region_area_mm2=round(children[-1].area, 9),
            ))
    return dict(baseline_regions=len(baseline), candidate_regions=len(candidate),
                disappeared_regions=_locations(disappeared),
                new_regions=_locations(piece for piece, count in zip(candidate, parents) if count == 0),
                merged_regions=sum(count > 1 for count in parents),
                splits=sorted(splits, key=lambda item: item['baseline_bounds_xyxy_mm']))


def _contact_objects(board, net_name):
    """Index only non-zone copper, without touching either input board."""
    from cloud_pcb.general_solver.direct_repair import _board_obstacles

    stripped = copy(board)
    stripped.zones = []
    try:
        numbers = {item.number for item in board.nets}
        if any(track.net not in numbers for track in board.traceItems):
            raise ValueError("Undeclared routed net")
        _, layers = _board_obstacles(stripped, [])
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, GEOSException) as exc:
        return None, str(exc) or 'Unsupported copper geometry'
    return {layer: [item for item in items if item.net == net_name]
            for layer, items in layers.items()}, None


def _contact_screen(fill, layer, inventory):
    """Flag detached regions only. A nearby object cannot establish a return path."""
    objects, issue = inventory
    if issue or layer not in objects:
        return dict(status='UNKNOWN', issues=[issue or 'Unsupported copper layer'])
    margin = .001
    pieces = get_parts(fill)
    tree = STRtree(pieces)
    touched = set()
    for item in objects[layer]:
        touched.update(tree.query(item.geometry, predicate='dwithin',
                                  distance=item.extra_radius_mm + margin))
    isolated = []
    for index, piece in enumerate(pieces):
        if index in touched:
            continue
        # Point contacts or sub-micron slivers are inconclusive.
        if len(tree.query(piece, predicate='dwithin', distance=margin)) == 1:
            isolated.append(piece)
    return dict(status='MEASURED', margin_mm=margin, isolated_regions=_locations(isolated))


def _refill_priority(board, net_name, layer):
    """Screen declared outlines for ties, independently of saved copper coverage."""
    reference, others, issues, ties = [], [], [], []
    nets = [(n.number, n.name) for n in board.nets]
    if len({n for n, _ in nets}) != len(nets) or len({name for _, name in nets}) != len(nets):
        issues.append("Ambiguous net table")
    for index, zone in enumerate(board.zones):
        if zone.keepoutSettings or not {layer, '*.Cu'}.intersection(zone.layers):
            continue
        label = zone.name or f'zone {index}'
        try:
            priority = 0 if zone.priority is None else zone.priority
            if type(priority) is not int or priority < 0:
                raise ValueError('unsupported priority')
            if not zone.netName or (zone.net, zone.netName) not in nets:
                raise ValueError('unassigned or inconsistent net')
            if not zone.polygons:
                raise ValueError('missing outline')
            rings = [[(p.X, p.Y) for p in poly.coordinates] for poly in zone.polygons]
            if any(len(ring) < 3 or not all(math.isfinite(v) for xy in ring for v in xy)
                   for ring in rings):
                raise ValueError('invalid outline coordinates')
            shape = Polygon(rings[0], rings[1:])
            if not shape.is_valid or shape.is_empty:
                raise ValueError('expected one exterior with optional cutouts')
            target = reference if zone.netName == net_name else others
            target.append((priority, zone.netName, shape))
        except (ValueError, TypeError, GEOSException) as exc:
            issues.append(f'{label}: {exc}')
    for priority, _, shape in reference:
        for level, other, candidate in others:
            if level != priority:
                continue
            try:
                overlap = shape.intersection(candidate)
                if overlap.area > 0:
                    ties.append(dict(other_net=other, priority=level, overlap_mm2=overlap.area,
                                     bounds_xyxy_mm=list(overlap.bounds)))
            except GEOSException as exc:
                issues.append(str(exc))
    if not reference and not issues:
        issues.append('No reference zone outline')
    status = 'UNKNOWN' if issues else 'TIED' if ties else 'NO_TIES'
    return dict(status=status, ties=ties, issues=issues)


AREA_PRECISION = 6


def _layer_union(pieces, issues):
    if issues:
        return 'UNKNOWN', None, list(issues)
    if not pieces:
        return 'MISSING', None, []
    try:
        shape = unary_union(pieces)
        if shape.is_valid and math.isfinite(shape.area) and shape.area > 0:
            return 'MEASURED', shape, []
    except GEOSException as exc:
        return 'UNKNOWN', None, [str(exc)]
    return 'UNKNOWN', None, ['Saved fill union is invalid or has no finite positive area']


def compare_reference_pours(baseline, candidate, net_name, layers=(), *, baseline_issues=(), candidate_issues=()):
    """Measure union area and local area changes without certifying return paths."""
    old, old_issues, invalid_old = ({}, {}, list(baseline_issues)) if baseline_issues else _collect_fills(baseline, net_name, read_bridges=True)
    new, new_issues, invalid_new = ({}, {}, list(candidate_issues)) if candidate_issues else _collect_fills(candidate, net_name, read_bridges=True)
    reported = {}
    inventories = None
    general_issues = [f'Baseline: {issue}' for issue in invalid_old]
    general_issues += [f'Candidate: {issue}' for issue in invalid_new]
    selected = sorted(set(layers) or old.keys() | new.keys() | old_issues.keys() | new_issues.keys())
    if not selected and not general_issues:
        general_issues.append('No saved copper fills for the requested net')
    for layer in selected:
        old_status, before, old_messages = _layer_union(old.get(layer), invalid_old or old_issues.get(layer, []))
        new_status, after, new_messages = _layer_union(new.get(layer), invalid_new or new_issues.get(layer, []))
        provenance = dict(baseline_status=old_status, candidate_status=new_status)
        if before is None or after is None:
            issues = [f'Baseline: {issue}' for issue in old_messages] + [f'Candidate: {issue}' for issue in new_messages]
            if old_status == 'MISSING' or new_status == 'MISSING':
                issues.append('Saved fills are required on both boards')
            reported[layer] = dict(status='UNKNOWN', issues=issues, **provenance)
            continue
        try:
            added, removed = after.difference(before), before.difference(after)
            if inventories is None:
                inventories = (_contact_objects(baseline, net_name), _contact_objects(candidate, net_name))
            reported[layer] = dict(
                status='MEASURED', **provenance,
                baseline_area_mm2=round(before.area, AREA_PRECISION), candidate_area_mm2=round(after.area, AREA_PRECISION),
                change_mm2=round(after.area - before.area, AREA_PRECISION),
                added_area_mm2=round(added.area, AREA_PRECISION), removed_area_mm2=round(removed.area, AREA_PRECISION),
                fill_topology=_fill_topology(before, after),
                contact_screen=dict(baseline=_contact_screen(before, layer, inventories[0]),
                                    candidate=_contact_screen(after, layer, inventories[1])),
                largest_added_regions=_regions(added), largest_removed_regions=_regions(removed),
            )
        except GEOSException as exc:
            reported[layer] = dict(status='UNKNOWN', issues=[str(exc)], **provenance)
    for layer, report in reported.items():
        base_prio = (dict(status='UNKNOWN', ties=[], issues=list(invalid_old)) if baseline_issues or baseline is None
                     else _refill_priority(baseline, net_name, layer))
        cand_prio = (dict(status='UNKNOWN', ties=[], issues=list(invalid_new)) if candidate_issues or candidate is None
                     else _refill_priority(candidate, net_name, layer))
        report["refill_priority"] = dict(baseline=base_prio, candidate=cand_prio)
    measured = not general_issues and all(item['status'] == 'MEASURED' for item in reported.values())
    return {'status': 'MEASURED' if measured else 'UNKNOWN', 'net': net_name,
            'layers': reported, 'issues': general_issues,
            'baseline_issues': invalid_old, 'candidate_issues': invalid_new}
