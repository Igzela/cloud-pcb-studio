"""Measure explicit no-new-via shortcuts and nearby copper blockers on the saved Case 5 board."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path

from kiutils.items.brditems import Segment, Via
from shapely.geometry import LineString, Polygon

from screen import EDGE_MM, GRID_MARGIN_MM, STRICT_GAP_MM, state


def zones_from(board):
    zones = defaultdict(dict)
    names = {item.number: item.name for item in board.nets}
    for zone in board.zones:
        if zone.keepoutSettings:
            continue
        for fill in zone.filledPolygons:
            world = Polygon([(point.X, point.Y) for point in fill.coordinates])
            zones[fill.layer][world.wkb] = names[zone.net]
    return zones


def length_of_path(board, net, path):
    from cloud_pcb.verify_gate.differential_paths import _trace_graph

    number = next(item.number for item in board.nets if item.name == net)
    graph = _trace_graph(board, number)
    return sum(graph[tuple(a)][tuple(b)]['length'] for a, b in zip(path, path[1:]))


def candidate_routes(a, b):
    yield 'direct', [a, b]
    dx, dy = b[0] - a[0], b[1] - a[1]
    sx, sy = math.copysign(1, dx), math.copysign(1, dy)
    h = min(abs(dx), abs(dy))
    if h < .01 or abs(abs(dx) - abs(dy)) < .01:
        return
    hcan = [(a[0] + sx * h, b[1]), (b[0] - sx * h, a[1])]
    vcan = [(b[0], a[1] + sy * h), (a[0], b[1] - sy * h)]
    for label, c in enumerate(hcan if abs(dx) > abs(dy) else vcan):
        yield f'axis_and_diagonal_{label}', [a, tuple(round(x, 4) for x in c), b]


def one_trace_gap(line, obstacle, width):
    return line.distance(obstacle.geometry) - width / 2 - obstacle.extra_radius_mm


def closest_blockers(line, obstacles, net, width, fill_tags):
    groups = {}
    for geom in obstacles:
        if geom.net == net:
            continue
        gap = one_trace_gap(line, geom, width)
        fill = fill_tags.get(geom.geometry.wkb)
        kind = 'saved_fill' if fill else 'trace_or_via' if geom.extra_radius_mm and geom.geometry.geom_type in ('Point', 'LineString') else 'pad_or_keepout'
        key = kind, geom.net
        if key not in groups or groups[key]['gap_mm'] > gap:
            groups[key] = dict(net=geom.net, kind=kind, gap_mm=round(gap, 6), obstacle_bounds=list(geom.geometry.bounds))
    return sorted(groups.values(), key=lambda item: item['gap_mm'])[:4]


def paths_clearances(report, obstacles, fill_tags):
    path_caps = {}
    for net, traces in report['raw_segments'].items():
        for index, (layer, start, end, width) in enumerate(traces):
            if math.dist(start, end) < .79:
                continue
            line = LineString([start, end])
            coords = list(line.interpolate(s, normalized=True).coords[0] for s in (.2, .4, .6, .8))
            entries = []
            for x, y in coords:
                nearest = closest_blockers(LineString([(x, y), (x + 1e-6, y)]),
                                            obstacles[layer], net, width, fill_tags[layer])
                entries.append(dict(probe=[x,y], blocking_copper=nearest[:2]))
            path_caps[net, index] = dict(layer=layer, start=start, end=end, width_mm=width, probes=entries)
    return [{'net': net, 'index': index, **info} for (net, index), info in path_caps.items()]


def route_search(board, row, obstacles, fill_tags, outline):
    net = max(row['measured']['paths'], key=lambda key: row['measured']['paths'][key]['length_mm'])
    path = row['paths'][net]
    width = .28  # The original Case 5 route's nominal width on both longer nets.
    width_target = {item[3] for item in row['raw_segments'][net]}
    if width_target != {width}:
        raise ValueError(f'wrong saved trace thickness: {width_target}')
    number = next(item.number for item in board.nets if item.name == net)
    own_via_sites = {(item.position.X, item.position.Y): item.drill for item in board.traceItems
                     if item.net == number and isinstance(item, Via)}
    trials = []
    for i, (layer, *a) in enumerate(path):
        for j in range(i + 2, len(path)):
            last, *b = path[j]
            if last != layer or a == b:
                continue
            ideal = length_of_path(board, net, path[i:j+1])
            removed_vias = sorted(set(tuple(leg[1:]) for leg, next_leg in zip(path[i:j], path[i+1:j+1])
                                      if leg[0] != next_leg[0]))
            for shape, candidate in candidate_routes(tuple(a), tuple(b)):
                line = LineString(candidate)
                reduction = ideal - line.length
                if reduction < .08:
                    continue
                blocked = []
                for obs in obstacles[layer]:
                    # The candidate doesn't drill attachment holes. A removed
                    # through-via bore is absent only if the trial removes its
                    # unique physical source, not a coincident bore.
                    if obs.geometry.geom_type == 'Point' and obs.net is None:
                        p = tuple(obs.geometry.coords[0])
                        if p in removed_vias and math.isclose(obs.extra_radius_mm, own_via_sites[p] / 2, abs_tol=1e-9):
                            continue
                    blocked.append(obs)
                edge = outline.boundary.distance(line) - width / 2 if outline.covers(line) else -1
                obstacles_info = closest_blockers(line, blocked, net, width, fill_tags[layer])
                trials.append(dict(net=net, length_reduced_mm=round(reduction, 6),
                                   resulting_skew_mm=round(abs(row['measured']['skew_mm']-reduction), 6),
                                   index_start=i, index_end=j, layer=layer, contour=shape, points=candidate,
                                   removed_via_sites=removed_vias, edge_clearance_mm=round(edge, 6),
                                   blockers=obstacles_info, copper_clearance_mm=obstacles_info[0]['gap_mm'],
                                   passes_corridor=obstacles_info[0]['gap_mm'] >= STRICT_GAP_MM + GRID_MARGIN_MM
                                                   and edge >= EDGE_MM + GRID_MARGIN_MM))
    trials.sort(key=lambda item: (item['resulting_skew_mm'], -item['copper_clearance_mm']))
    candidate_trials = [item for item in trials if item['passes_corridor']]
    return dict(net=net, trials=len(trials), best_corridor_eligible=candidate_trials[:12],
                best_skew_ignoring_obstacles=trials[:8],
                best_clearance_for_target=sorted([item for item in trials if item['resulting_skew_mm'] <= .20],
                                                 key=lambda item: -item['copper_clearance_mm'])[:8])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('original', type=Path)
    cli.add_argument('board', type=Path)
    cli.add_argument('lobes', type=Path)
    cli.add_argument('evidence', type=Path)
    ctx = cli.parse_args()
    board, _, _, outline, obstacles, _ = state(ctx.original, ctx.board)
    fill_tags = zones_from(board)
    report = json.loads(ctx.lobes.read_text())
    rows = [dict(shortcuts=route_search(board, row, obstacles, fill_tags, outline),
                 baseline_corridors=paths_clearances(row, obstacles, fill_tags)) for row in report['failures']]
    ctx.evidence.write_text(json.dumps(rows, indent=2) + '\n')


if __name__ == '__main__':
    main()
