"""Screen explicit Case 5 geometric options against the board saved after USB land repair."""
from collections import defaultdict
from dataclasses import asdict, dataclass
import argparse
import json
import math
from pathlib import Path

import networkx as nx
from kiutils.board import Board
from kiutils.items.brditems import Segment
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union
from shapely.prepared import prep

from cloud_pcb.general_solver.direct_repair import _board_obstacles
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths, _trace_graph


STRICT_GAP_MM = 0.18
GRID_MARGIN_MM = 0.001
EDGE_MM = 0.50


@dataclass
class Lobe:
    net: str
    layer: str
    width_mm: float
    old_segment: list
    points: list
    type: str
    advance_mm: float
    height_mm: float
    gain_mm: float


def state(original, path):
    board = Board.from_file(str(path))
    spec = json.loads((original / 'effective_spec.json').read_text())
    report = json.loads((original / 'blind_run_report.json').read_text())
    outline = Polygon(spec['board_outline_mm']['vertices_mm'])
    _, obstacles = _board_obstacles(board, report['keepouts'])
    pairs = measure_differential_paths(board, spec)
    return board, spec, report, outline, obstacles, pairs


def obstacle_union(obstacles, net, width, clearance=STRICT_GAP_MM):
    padded = []
    for obstacle in obstacles:
        if obstacle.net == net:
            continue
        radius = width / 2 + clearance + obstacle.extra_radius_mm + GRID_MARGIN_MM
        padded.append(obstacle.geometry.buffer(radius / math.cos(math.pi / 64)))
    return unary_union(padded)


def path_segments(board, number, path, net):
    matching = defaultdict(list)
    for item in board.traceItems:
        if item.net == number and isinstance(item, Segment):
            pair = frozenset(((item.start.X, item.start.Y), (item.end.X, item.end.Y)))
            matching[item.layer, pair].append(item)
    traces = []
    for a, b in zip(path, path[1:]):
        if a[0] != b[0]:
            continue
        items = matching[a[0], frozenset((a[1:], b[1:]))]
        if len(items) != 1:
            raise ValueError(f'{net}: ambiguous raw segment {a}-{b}')
        traces.append((a[0], a[1:], b[1:], items[0].width))
    return traces


def lobe_scan(net, traces, outline, obstacles, goal_length):
    prepared = {}
    local_candidates = defaultdict(list)
    screened = defaultdict(int)
    for index, (layer, start, end, width) in enumerate(traces):
        length = math.dist(start, end)
        if length < 0.79:
            continue
        key = layer, width
        if key not in prepared:
            obstacles_geom = obstacle_union(obstacles[layer], net, width)
            bounds = outline.buffer(-EDGE_MM - width / 2 - GRID_MARGIN_MM)
            prepared[key] = prep(obstacles_geom), prep(bounds)
        obstructed, allowed = prepared[key]
        direction = [(right - left) / length for left, right in zip(start, end)]
        across = (-direction[1], direction[0])

        # Neighbouring same-net segments may touch a lobe only via the
        # unchanged path; an isolated .15 mm self-separation is used.
        other = unary_union([LineString((a, b)).buffer(width / 2 + w / 2 + .15)
                             for idx, (l, a, b, w) in enumerate(traces)
                             if idx != index and l == layer])
        self_exclusion = prep(other) if not other.is_empty else None

        def xy(s, n):
            return tuple(round(a + s * u + n * v, 4) for a, u, v in zip(start, direction, across))

        for shape in ('trapezoid', 'chamfered_u'):
            for h_tick in range(2 if shape == 'trapezoid' else 5, min(47, math.ceil(goal_length / .15) * 3)):
                height = h_tick * 0.1
                for plateau in (.46, .62, .82, 1.02, 1.42):
                    chamfer = .225
                    advance = 2 * (height if shape == 'trapezoid' else 2 * chamfer) + plateau
                    if length - advance < .18:
                        continue
                    for s_tick in range(1, round((length - advance) * 25)):
                        along = s_tick * .04
                        if along + advance > length - .04:
                            continue
                        for sign in (1, -1):
                            h = height * sign
                            c = chamfer * sign
                            if shape == 'trapezoid':
                                local = [(0, 0), (height, h), (height + plateau, h), (advance, 0)]
                            else:
                                local = [(0, 0), (chamfer, c), (chamfer, h - c), (2 * chamfer, h),
                                         (2 * chamfer + plateau, h), (3 * chamfer + plateau, h - c),
                                         (3 * chamfer + plateau, c), (advance, 0)]
                            points = [xy(along + x, y) for x, y in local]
                            line = LineString(points)
                            screened[shape] += 1
                            if (line.is_simple and allowed.covers(line) and not obstructed.intersects(line)
                                    and (not self_exclusion or not self_exclusion.intersects(line))):
                                gain = line.length - math.dist(points[0], points[-1])
                                lobe = Lobe(net, layer, width, [start, end], points, shape, advance, h, gain)
                                local_candidates[index].append(lobe)
    return local_candidates, screened


def top_by_collision_free_combinations(table, goal):
    from itertools import combinations
    items = []
    for index, trials in table.items():
        selected = {}
        for trial in trials:
            bin_key = (round(trial.gain_mm / .10), round(trial.points[0][0] / .15),
                       round(trial.points[0][1] / .15), math.copysign(1, trial.height_mm))
            if bin_key not in selected or abs(goal - trial.gain_mm) < abs(goal - selected[bin_key].gain_mm):
                selected[bin_key] = trial
        items.extend((index, trial) for trial in selected.values())
    best = [((idx, val),) for idx, val in items]
    for (id1, val1), (id2, val2) in combinations(items, 2):
        if abs(goal - val1.gain_mm - val2.gain_mm) > .23:
            continue
        if val1.layer == val2.layer and LineString(val1.points).distance(LineString(val2.points)) < .432:
            continue
        if id1 == id2:
            spine = LineString(val1.old_segment)
            a, b = sorted(spine.project(LineString(val1.points).boundary.geoms[i]) for i in (0, 1))
            c, d = sorted(spine.project(LineString(val2.points).boundary.geoms[i]) for i in (0, 1))
            if min(b, d) > max(a, c):
                continue
        best.append(((id1, val1), (id2, val2)))
    best.sort(key=lambda options: (abs(goal - sum(val.gain_mm for idx, val in options)), len(options)))
    unique = {}
    for proposals in best:
        signature = tuple(sorted((index, val.type, val.height_mm) for index, val in proposals))
        unique.setdefault(signature, proposals)
    return [[dict(segment_index=idx, **asdict(val)) for idx, val in proposal]
            for proposal in list(unique.values())[:12]]


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('original', type=Path)
    cli.add_argument('board', type=Path)
    cli.add_argument('evidence', type=Path)
    cli.add_argument('--exclude-saved-fills', action='store_true')
    ctx = cli.parse_args()
    board, _, _, outline, obstacles, report = state(ctx.original, ctx.board)
    if ctx.exclude_saved_fills:
        from shortcuts import zones_from
        saved_fills = zones_from(board)
        obstacles = {layer: [obj for obj in items if obj.geometry.wkb not in saved_fills[layer]]
                     for layer, items in obstacles.items()}
    nets = {net.name: net.number for net in board.nets}
    failures = []
    for entry in report['pairs']:
        if entry['status'] != 'FAIL':
            continue
        paths, segments = {}, {}
        for net, result in entry['paths'].items():
            graph = _trace_graph(board, nets[net])
            endpoints = [tuple(item['route_vertex']) for item in result['terminals']]
            paths[net] = nx.shortest_path(graph, *endpoints)
            segments[net] = path_segments(board, nets[net], paths[net], net)
        net = min(entry['paths'], key=lambda key: entry['paths'][key]['length_mm'])
        print(f'Screening {net}', flush=True)
        lobes, screened = lobe_scan(net, segments[net], outline, obstacles, entry['skew_mm'])
        print('Eligible lobes by route segment:', {idx: len(val) for idx, val in lobes.items()}, flush=True)
        failures.append(dict(measured=entry, paths=paths, raw_segments=segments, shorter=net, attempted_lobes=screened,
                             eligible_lobes={idx: dict(count=len(val), max_gain_mm=max(i.gain_mm for i in val))
                                             for idx, val in lobes.items()},
                             best_proposals=top_by_collision_free_combinations(lobes, entry['skew_mm'])))
        ctx.evidence.write_text(json.dumps(dict(obstacle_clearance_mm=STRICT_GAP_MM,
                                               added_edge_margin_mm=EDGE_MM,
                                               saved_fills_enforced=not ctx.exclude_saved_fills,
                                               failures=failures), indent=2) + '\n')


if __name__ == '__main__':
    main()
