"""Case 5 exposed-board read-only diagnostics. No board is written or repoured."""
from collections import defaultdict
from hashlib import sha256
from heapq import heappop, heappush
from itertools import product
from math import dist, hypot
from pathlib import Path
import json

from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
import numpy as np
from shapely import intersects_xy
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from cloud_pcb.general_solver.direct_repair import _board_obstacles
from cloud_pcb.general_solver.geometry import drill_geometry
from cloud_pcb.general_solver.run_blind import (
    _is_copper_pad, _pad_world_polygon_kicad, _rounded_rect_points,
)

ARCHIVE = Path('artifacts/optimization/diagnostics/20261127-case5-track-width-and-fill')
ACTIVE = Path('artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape/case5')
CLOSED = ARCHIVE / 'width-corrected/reconstructed-whole-case5.kicad_pcb'
BRANCH = ARCHIVE / 'octilinear/power-replacement.json'
INNER = ('In1.Cu', 'In2.Cu')
OUTER = ('F.Cu', 'B.Cu')


def load_json(path):
    return json.loads(path.read_text())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def coords(position):
    return position.X, position.Y


def saved_ground(board, layer):
    pieces = [Polygon([coords(p) for p in fill.coordinates])
              for zone in board.zones if zone.netName == 'GND' and not zone.keepoutSettings
              for fill in zone.filledPolygons if fill.layer == layer]
    if not pieces or any(not item.is_valid for item in pieces):
        raise ValueError(f'invalid or missing GND polygon on {layer}')
    return unary_union(pieces)


def branch_corridor(board, before, outline, obstacles, metadata):
    number = next(net.number for net in board.nets if net.name == '+3V3')
    positions = defaultdict(list)
    for item in board.traceItems:
        if item.net != number:
            continue
        if isinstance(item, Segment):
            for position, opposite in ((item.start, item.end), (item.end, item.start)):
                positions[coords(position)].append((item.layer, coords(opposite), item.width))
        elif isinstance(item, Via):
            positions[coords(item.position)].append(('via', item.size, item.drill))
    branch = [tuple(pos) for pos in metadata['removed_trace_nodes']]
    if len(branch) != 20:
        raise ValueError('frozen chain length changed')
    source, dest = branch[1], branch[-2]
    for endpoint in (source, dest):
        if sorted(item[0] for item in positions[endpoint]) != ['F.Cu', 'In2.Cu', 'via']:
            raise ValueError(f'expected one held via and two stubs at {endpoint}')
    if any(len(positions[pos]) != 2 for pos in branch[2:-2]):
        raise ValueError('interior branch has extra contacts')
    old_segments = [(a, b, next(width for layer, other, width in positions[a]
                               if layer == 'In2.Cu' and other == b))
                    for a, b in zip(branch[1:-2], branch[2:-1])]

    # Full width and copper clearance come from archived POWER_000 DSN.
    step, width, clearance, margin, antipad = .05, .30, .125, .002, .221
    xmin, ymin, xmax, ymax = 26, .6, 50, 16.5
    window = box(xmin, ymin, xmax, ymax)
    safe = outline.buffer(-.50 - width/2 - margin)
    forbidden = unary_union([item.geometry.buffer(width/2 + clearance + margin + item.extra_radius_mm, quad_segs=32)
                             for item in obstacles['In2.Cu']
                             if item.net != '+3V3'
                             and not (item.geometry.geom_type == 'Point'
                                      and (item.geometry.x, item.geometry.y) in (source, dest))
                             and item.geometry.distance(window) <= .7])
    ground = saved_ground(before, 'In2.Cu')
    old_mask = unary_union([LineString([a, b]).buffer(w/2 + antipad, quad_segs=32) for a, b, w in old_segments])
    xs, ys = np.arange(xmin, xmax, step), np.arange(ymin, ymax, step)
    xx, yy = np.meshgrid(xs, ys, indexing='ij')
    legal = intersects_xy(safe, xx, yy) & ~intersects_xy(forbidden, xx, yy)
    on_plane = intersects_xy(ground.buffer(width/2 + antipad, quad_segs=32), xx, yy)
    adjacent = [(a, b, hypot(a, b)*step) for a, b in product(range(-1, 2), repeat=2) if a or b]

    def xy(node):
        return round(float(xs[node[0]]), 4), round(float(ys[node[1]]), 4)

    def anchors(position):
        xi, yi = round((position[0]-xmin)/step), round((position[1]-ymin)/step)
        return [(x, y) for x, y in product(range(xi-4, xi+5), range(yi-4, yi+5))
                if legal[x, y] and not forbidden.intersects(LineString([position, xy((x, y))]))]

    starts, goals = anchors(source), set(anchors(dest))

    def search(weight):
        queue, distances, parents = [], {}, {}
        for node in starts:
            distance = dist(source, xy(node))
            distances[node], parents[node] = distance, None
            heappush(queue, (distance + dist(xy(node), dest), distance, node))
        end = None
        while queue:
            _, cost, previous = heappop(queue)
            if distances.get(previous) != cost:
                continue
            if previous in goals:
                end = previous
                break
            x, y = previous
            for dx, dy, leg in adjacent:
                nx, ny = x+dx, y+dy
                if not (0 <= nx < len(xs) and 0 <= ny < len(ys)
                        and legal[nx, ny] and legal[nx, y] and legal[x, ny]):
                    continue
                node = nx, ny
                new_cost = cost + leg * (1 + weight * (int(on_plane[node]) + int(on_plane[previous])) / 2)
                if new_cost >= distances.get(node, float('inf')):
                    continue
                distances[node], parents[node] = new_cost, previous
                heappush(queue, (new_cost + hypot(xs[nx]-dest[0], ys[ny]-dest[1]), new_cost, node))
        if end is None:
            return {'penalty': weight, 'status': 'NO_GRID_PATH'}
        points = [dest]
        while end is not None:
            points.append(xy(end))
            end = parents[end]
        points = [source, *reversed(points)]
        line = LineString(points)
        passes = not line.intersects(forbidden) and safe.covers(line)
        return {'penalty': weight, 'status': 'CLEARANCE_PROXY' if passes else 'BLOCKED',
                'length_mm': line.length, 'overlap_mm2': line.buffer(width/2 + antipad, quad_segs=32).intersection(ground).area,
                'route_centerline_preview_mm': points}

    return {
        'scope': 'held F.Cu stubs and both 0.42/0.20 mm PTH vias; candidate only changes the In2.Cu branch',
        'held_vias_mm': [source, dest],
        'original_In2_segment_count': len(old_segments),
        'original_In2_length_mm': sum(dist(a, b) for a, b, _ in old_segments),
        'original_overlap_mm2': old_mask.intersection(ground).area,
        'search': [search(weight) for weight in (0, 20, 100)],
        'rules': dict(step_mm=step, width_mm=width, route_clearance_mm=clearance, numerical_margin_mm=margin,
                      plane_exclusion_clearance_mm=antipad, box_mm=[xmin, ymin, xmax, ymax],
                      start_anchors=len(starts), end_anchors=len(goals)),
        'limits': ['Grid cost samples a binary plane-intersection proxy, which is not exact cutout area.',
                   'Via entry stub clearance is checked, but short off-grid terminal legs can be non-octilinear.',
                   'No full class or audit result is claimed; no board, zone, or fabrication file was written.',
                   'Holding the two vias will not recover the In1 deficit, and this does not recover outer-layer deficits.'],
    }


def island_upper_bounds(board, before, outline, keepouts, obstacles):
    number = next(net.number for net in board.nets if net.name == 'GND')
    rf = unary_union([box(item['x_min'], item['y_min'], item['x_max'], item['y_max'])
                      for item in keepouts if item.get('kind') == 'rf'])
    base = outline.buffer(-.50).difference(rf)
    outer = {layer: [] for layer in OUTER}
    bridges, all_vias, other_copper = [], [], []
    for footprint in board.footprints:
        for pad in footprint.pads:
            if pad.type != 'np_thru_hole' and not _is_copper_pad(pad):
                continue
            if pad.type == 'np_thru_hole':
                bound = drill_geometry(footprint, pad).buffer(.50)
                for layer in OUTER:
                    outer[layer].append(bound)
                other_copper.append(bound)
                continue
            geometry = _pad_world_polygon_kicad(footprint, pad)
            is_ground = pad.net is not None and int(pad.net.number) == number
            other_copper.append(geometry)
            if pad.type == 'thru_hole':
                if is_ground:
                    bridges.append(geometry)
                else:
                    for layer in OUTER:
                        outer[layer].append(geometry.buffer(.24))
            elif not is_ground:
                layer = 'B.Cu' if 'B.Cu' in pad.layers and 'F.Cu' not in pad.layers else 'F.Cu'
                outer[layer].append(geometry.buffer(.24))
    for item in board.traceItems:
        if isinstance(item, Via):
            pos = Point(coords(item.position))
            all_vias.append(pos)
            if item.net == number:
                bridges.append(pos.buffer(item.size/2))
            else:
                other_copper.append(pos.buffer(item.size/2))
                for layer in OUTER:
                    outer[layer].append(pos.buffer(item.size/2+.25, quad_segs=24))
        elif isinstance(item, Segment) and item.layer in OUTER and item.net != number:
            segment = LineString([coords(item.start), coords(item.end)])
            radius = max(item.width/2, .05)
            other_copper.append(segment.buffer(radius))
            outer[item.layer].append(segment.buffer(radius+.22))
    existing_bridges = unary_union(bridges)
    inward_clear = saved_ground(board, INNER[0]).buffer(-.30).intersection(saved_ground(board, INNER[1]).buffer(-.30))
    rule_radius = .30 + .125 + .002
    review = {}
    for layer in OUTER:
        active = saved_ground(before, layer)
        closed = saved_ground(board, layer)
        raw = base.difference(unary_union(outer[layer]))
        pieces = list(raw.geoms) if raw.geom_type == 'MultiPolygon' else [raw]
        eligible = [piece for piece in pieces if piece.area >= 2]
        recalculated = unary_union([piece for piece in eligible if piece.intersects(existing_bridges)])
        screened = []
        for island in (piece for piece in eligible if not piece.intersects(existing_bridges)):
            interior = inward_clear.intersection(island.buffer(-.30))
            if interior.is_empty:
                screened.append(dict(area_mm2=island.area, bbox_mm=island.bounds,
                                     annulus_intersection_mm2=0, status='NO_BOTH_INNER_ANNULUS_REGION'))
                continue
            forbidden = unary_union(
                [item.geometry.buffer(rule_radius + item.extra_radius_mm)
                 for copper in (*INNER, *OUTER) for item in obstacles[copper]
                 if item.net != 'GND' and item.geometry.distance(interior) <= 2.5])
            manufacturable_proxy = interior.difference(forbidden)
            guarded = manufacturable_proxy.difference(unary_union(
                [item.buffer(2.5) for item in all_vias if item.distance(interior) <= 2.5]
                + [item.buffer(.65) for item in other_copper if item.distance(interior) <= .65]))
            screened.append(dict(
                area_mm2=island.area, bbox_mm=island.bounds, annulus_intersection_mm2=interior.area,
                clearance_proxy_mm2=manufacturable_proxy.area, existing_guard_proxy_mm2=guarded.area,
                status='SCREENED_SITE' if not guarded.is_empty else 'NO_SITE_UNDER_RETAINED_GUARDS',
                candidate_mm=list(guarded.representative_point().coords)[0] if not guarded.is_empty else None))
        review[layer] = dict(
            active_saved_area_mm2=active.area,
            closed_saved_area_mm2=closed.area,
            closed_generated_area_mm2=recalculated.area,
            serialization_sym_difference_mm2=closed.symmetric_difference(recalculated).area,
            upper_bound_if_all_eligible_islands_grounded_mm2=sum(piece.area for piece in eligible),
            floating=screened,
        )
    return review


def main():
    outline_inputs = ACTIVE / 'effective_spec.json'
    raw_report = ACTIVE / 'blind_run_report.json'
    baseline = ACTIVE / 'routed.kicad_pcb'
    baseline_manifest = ACTIVE.parent / 'manifest.json'
    archived_dsn = ARCHIVE / 'power-led/board.dsn'
    check_inputs = [outline_inputs, raw_report, baseline, CLOSED, BRANCH, archived_dsn,
                    Path('cloud_pcb/general_solver/run_blind.py'), Path('cloud_pcb/general_solver/direct_repair.py'),
                    Path(__file__)]
    source_hashes = {str(path): digest(path) for path in check_inputs}
    if source_hashes[str(CLOSED)] != 'af5ba6f5c6c5246667015c0650d6a981978805497155b7d2ecfd3f08ede29718':
        raise ValueError('the archived closed board has changed')
    artifact_map = next(row['artifacts'] for row in load_json(baseline_manifest)['cases'] if row['id'] == 'case5')
    for artifact_path in (outline_inputs, raw_report, baseline):
        if source_hashes[str(artifact_path)] != artifact_map[str(artifact_path)]:
            raise ValueError(f'active baseline hash changed for {artifact_path}')
    board, before = Board.from_file(str(CLOSED)), Board.from_file(str(baseline))
    bounds = load_json(outline_inputs)['board_outline_mm']
    outline = Polygon(bounds.get('vertices_mm') or _rounded_rect_points(bounds['width'], bounds['height'], bounds.get('corner_radius_mm', 0)))
    keepouts = load_json(raw_report)['keepouts']
    zones, board.zones = board.zones, [zone for zone in board.zones if zone.keepoutSettings]
    try:
        _, obstacles = _board_obstacles(board, keepouts)
    finally:
        board.zones = zones
    result = {
        'status': 'GEOMETRY_PROXY_ONLY',
        'source_sha256': source_hashes,
        'corridor': branch_corridor(board, before, outline, obstacles, load_json(BRANCH)),
        'outer': island_upper_bounds(board, before, outline, keepouts, obstacles),
    }
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
