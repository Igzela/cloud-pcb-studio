"""Measure projected reference coverage of changed front traces, not signal integrity."""
from collections import defaultdict
from pathlib import Path
import json
import sys

from kiutils.board import Board
from shapely.geometry import LineString
from shapely.ops import unary_union
from cloud_pcb.verify_gate.reference_pours import _collect_fills
from ownership import inventory, digest


def measure(path, delta, retained):
    board = Board.from_file(str(path))
    layers = [layer.name for layer in board.layers if layer.name.endswith('.Cu')]
    if layers != ['F.Cu','In1.Cu','In2.Cu','B.Cu']:
        raise ValueError('unverified layer order')
    fills, issues, general = _collect_fills(board, 'GND', read_bridges=True)
    if general or issues.get('In1.Cu') or not fills.get('In1.Cu'):
        raise ValueError('unverified reference fill')
    plane = unary_union(fills['In1.Cu'])
    lines, copper = defaultdict(list), defaultdict(list)
    for shape, net in delta.elements():
        if shape[:2] != ('segment','F.Cu'):
            raise ValueError('unexpected change outside front tracks')
        line = LineString([(x/1e6,y/1e6) for x,y in shape[3:]])
        lines[net].append(line)
        copper[net].append(line.buffer(shape[2]/2e6,quad_segs=64))
    rows = {}
    for net in sorted(lines):
        route = unary_union(lines[net])
        trace = unary_union(copper[net])
        missing = trace.difference(plane)
        unchanged = unary_union([LineString([(x/1e6,y/1e6) for x,y in shape[3:]]).buffer(
            shape[2]/2e6, quad_segs=64) for shape,n in retained.elements()
            if n == net and shape[:2] == ("segment", "F.Cu")])
        exclusive = missing.difference(unchanged)
        rows[net] = dict(length_mm=round(route.length,6),
                         unsupported_axis_mm=round(route.difference(plane).length,6),
                         unsupported_trace_mm2=round(missing.area,6),
                         unsupported_exclusive_mm2=round(exclusive.area,9),
                         gap_bounds_mm=None if missing.is_empty else [round(v,6) for v in missing.bounds])
    return dict(board=digest(path),changed=rows)


def compare(before, after):
    old, new = inventory(before), inventory(after)
    control = measure(before, old-new, old & new)
    bypass = measure(after, new-old, old & new)
    if not control['changed'] or control['changed'].keys() != bypass['changed'].keys():
        raise ValueError('net mismatch')
    return dict(control=control, bypass=bypass)


if __name__ == '__main__':
    print(json.dumps(compare(*map(Path,sys.argv[1:])),indent=2))
