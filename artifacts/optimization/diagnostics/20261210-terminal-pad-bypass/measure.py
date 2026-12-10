"""Locate saved differential centerline detours bypassed by the same pad copper."""
import argparse
import hashlib
import json
from pathlib import Path

import networkx as nx
from kiutils.board import Board
from shapely.geometry import LineString, Point

from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad
from cloud_pcb.verify_gate.differential_paths import _trace_graph, measure_differential_paths


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def intersection_points(geometry):
    if geometry.is_empty:
        return
    if hasattr(geometry, 'geoms'):
        for part in geometry.geoms:
            yield from intersection_points(part)
    else:
        for xy in geometry.coords:
            yield Point(xy)


def terminal_bypass(path, land):
    layer = path[0][0]
    start = Point(path[0][1:])
    if not land.covers(start):
        raise ValueError('saved route does not start inside its own copper')
    current = start
    traveled = at_last_contact = 0.
    for before, after in zip(path, path[1:]):
        if before[0] != layer or after[0] != layer:
            break
        line = LineString([before[1:], after[1:]])
        contacts = list(intersection_points(line.intersection(land)))
        if contacts:
            current = max(contacts, key=line.project)
            at_last_contact = traveled + line.project(current)
        traveled += line.length
    chord = LineString([start, current]) if not current.equals(start) else None
    if chord is not None and not land.buffer(1e-8).covers(chord):
        raise ValueError('direct connection exits plated terminal copper')
    return dict(layer=layer, start_xy_mm=list(start.coords[0]), last_copper_contact_xy_mm=list(current.coords[0]),
                trace_prefix_mm=at_last_contact, direct_inside_pad_mm=start.distance(current),
                bypassed_centerline_mm=max(0., at_last_contact - start.distance(current)))


def measure(board_file, spec_file):
    board = Board.from_file(str(board_file))
    spec = json.loads(spec_file.read_text())
    result = []
    nets = {entry.name: entry.number for entry in board.nets}
    for pair in measure_differential_paths(board, spec)['pairs']:
        output = {key: pair.get(key) for key in ('pos_net', 'neg_net', 'status', 'skew_mm', 'max_skew_mm')}
        runs = {}
        for net, raw in pair['paths'].items():
            runs[net] = dict(raw_centerline_mm=raw['length_mm'], terminal_observations=[])
            if raw['length_mm'] is None:
                continue
            terminals = raw['terminals']
            begin, finish = (tuple(item['route_vertex']) for item in terminals)
            graph = _trace_graph(board, nets[net])
            path = nx.shortest_path(graph, begin, finish)
            observations = []
            for direction, ((reference, pad_number), terminal) in enumerate(zip(spec['nets'][net], terminals, strict=True)):
                footprint, pad = next((fp, p) for fp in board.footprints if fp.properties.get('Reference') == reference
                                      for p in fp.pads if str(p.number) == str(pad_number))
                if pad.type != 'smd':
                    continue
                geometry = _pad_world_polygon_kicad(footprint, pad)
                measurement = terminal_bypass(path if direction == 0 else path[::-1], geometry)
                observations.append(dict(pad=terminal['pad'], **measurement))
            if sum(item['trace_prefix_mm'] for item in observations) > raw['length_mm'] + 1e-7:
                raise ValueError('terminal bypass segments overlap')
            runs[net]['terminal_observations'] = observations
            runs[net]['with_proven_pad_chords_mm'] = raw['length_mm'] - sum(item['bypassed_centerline_mm'] for item in observations)
        lengths = [runs[net].get('with_proven_pad_chords_mm') for net in runs]
        if all(length is not None for length in lengths):
            output['with_proven_pad_chords_skew_mm'] = abs(lengths[0]-lengths[1])
        output['paths'] = runs
        result.append(output)
    return dict(board_sha256=sha(board_file), spec_sha256=sha(spec_file), pairs=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('descriptors', nargs='+', help='label,board,spec')
    args = parser.parse_args()
    from shapely.geometry import box
    control = terminal_bypass([('F.Cu', 0., 0.), ('F.Cu', 0., 2.), ('F.Cu', 1., 2.),
                               ('F.Cu', 1., 0.), ('F.Cu', 3., 0.)], box(-1., -1., 2., 1.))
    if control['trace_prefix_mm'] != 6. or control['direct_inside_pad_mm'] != 2.:
        raise ValueError(f'synthetic actual pad shortcut was missed: {control}')
    results = {}
    for descriptor in args.descriptors:
        label, board, spec = descriptor.split(',', 2)
        results[label] = measure(Path(board), Path(spec))
    print(json.dumps(dict(synthetic_control=control, boards=results), indent=2))


if __name__ == '__main__':
    main()
