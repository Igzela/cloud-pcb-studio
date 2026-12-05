"""Measure how much of each saved differential route projects over adjacent reference fill."""
import argparse
import json
from pathlib import Path

import networkx as nx
from kiutils.board import Board
from shapely.geometry import LineString, box
from shapely.ops import unary_union

from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.verify_gate.differential_paths import _trace_graph, measure_differential_paths
from cloud_pcb.verify_gate.reference_pours import _collect_fills


def split_projection(centerline, fill):
    gap = centerline.difference(fill)
    runs = gap.geoms if hasattr(gap, 'geoms') else [gap]
    segments = [list(piece.coords) for piece in runs if not piece.is_empty and piece.length > 0]
    return centerline.length - gap.length, segments


def measure(board, spec, reference, radius):
    stackup = [layer.name for layer in board.setup.stackup.layers if layer.name.endswith('.Cu')]
    if not stackup or len(stackup) != len(set(stackup)):
        raise ValueError('unique ordered copper stackup is required')
    fills, issues, errors = _collect_fills(board, reference)
    if errors:
        raise ValueError('; '.join(errors))
    ready = {layer: unary_union(shapes).buffer(-radius) for layer, shapes in fills.items() if not issues[layer]}
    routes = {}
    for pair in measure_differential_paths(board, spec)['pairs']:
        for net, evidence in pair['paths'].items():
            if evidence['length_mm'] is None:
                routes[net] = dict(status='UNKNOWN', issues=[evidence['reason']])
                continue
            number, = [item.number for item in board.nets if item.name == net]
            graph = _trace_graph(board, number)
            begin, end = [tuple(terminal['route_vertex']) for terminal in evidence['terminals']]
            path = nx.shortest_path(graph, begin, end)
            windows = {}
            connections = []
            for before, after in zip(path, path[1:]):
                layer = before[0]
                if layer != after[0]:
                    connections.append(dict(xy_mm=before[1:], from_layer=layer, to_layer=after[0]))
                    continue
                centerline = LineString([before[1:], after[1:]])
                index = stackup.index(layer)
                adjacent = stackup[max(0, index - 1):index] + stackup[index + 1:index + 2]
                for neighbour in adjacent:
                    row = windows.setdefault((layer, neighbour), dict(signal_layer=layer, reference_layer=neighbour,
                                              length_mm=0., covered_mm=0., uncovered_runs_xy_mm=[]))
                    row['length_mm'] += centerline.length
                    if neighbour in ready:
                        covered, gaps = split_projection(centerline, ready[neighbour])
                        row['covered_mm'] += covered
                        row['uncovered_runs_xy_mm'].extend(gaps)
            for (layer, neighbour), row in windows.items():
                if neighbour in ready:
                    row['status'] = 'MEASURED'
                    row['uncovered_mm'] = row['length_mm'] - row['covered_mm']
                else:
                    row.update(status='UNKNOWN', covered_mm=None, uncovered_runs_xy_mm=None,
                               issues=issues[neighbour] or ['No saved adjacent reference fill'])
            routes[net] = dict(status='MEASURED' if windows and all(row['status']=='MEASURED' for row in windows.values())
                               else 'UNKNOWN', layer_transitions=connections, projection=list(windows.values()))
    return routes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('spec', type=Path)
    parser.add_argument('boards', type=Path, nargs='+')
    parser.add_argument('--net', default='GND')
    parser.add_argument('--radius-mm', type=float, default=.10)
    args = parser.parse_args()
    if not 0 <= args.radius_mm < 1:
        parser.error('radius must be in [0, 1) mm')
    line = LineString([(0, 0), (10, 0)])
    filled = box(-1, -1, 11, 1)
    full, _ = split_projection(line, filled)
    partial, gap = split_projection(line, filled.difference(box(4, -1, 6, 1)))
    if (full, partial, gap) != (10, 8, [[(4, 0), (6, 0)]]):
        raise ValueError('two-millimetre reference slit control failed')
    spec = json.loads(args.spec.read_text())
    rows = {path.name: dict(sha256=digest(path), paths=measure(Board.from_file(str(path)), spec, args.net, args.radius_mm))
            for path in args.boards}
    if len(rows) != len(args.boards):
        parser.error('board filenames must be distinct')
    print(json.dumps(dict(spec_sha256=digest(args.spec), reference_net=args.net, radius_mm=args.radius_mm,
                          synthetic_control=dict(full_mm=full, slit_covered_mm=partial, slit_xy_mm=gap),
                          boards=rows), indent=2))


if __name__ == '__main__':
    main()
