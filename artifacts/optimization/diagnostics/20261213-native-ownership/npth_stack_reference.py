"""Compare edited trace projections against each adjacent filled GND layer separately."""
from collections import defaultdict
from pathlib import Path
import json
import sys

from kiutils.board import Board
from kiutils.utils.sexpr import parse_sexp
from shapely import get_parts
from shapely.geometry import LineString
from shapely.ops import unary_union

from cloud_pcb.verify_gate.gerber_drc import _npth_masks
from cloud_pcb.verify_gate.reference_pours import _collect_fills
from ownership import digest, inventory


def child(seq, key):
    result, = [item for item in seq if isinstance(item,list) and item[0]==key]
    return result


def coverage(route, trace, plane):
    if plane is None or plane.is_empty:
        return dict(status='UNKNOWN')
    missing = trace.difference(plane)
    return dict(unsupported_axis_mm=round(route.difference(plane).length,6),
                unsupported_trace_mm2=round(missing.area,9),
                single_fill_component=any(p.covers(trace) for p in get_parts(plane)),
                gap_bounds_mm=None if missing.is_empty else [round(x,6) for x in missing.bounds])


def measure(path, delta):
    board = Board.from_file(str(path))
    stack = child(child(parse_sexp(path.read_text()), 'setup'), 'stackup')
    layers = [x for x in stack[1:] if x[0]=='layer']
    copper = [x[1] for x in layers[::2]]
    if len(layers)!=7 or copper!=['F.Cu','In1.Cu','In2.Cu','B.Cu']:
        raise ValueError('unexpected stack')
    gaps = [float(child(x,'thickness')[1]) for x in layers[1::2]]
    fills, issues, general = _collect_fills(board,'GND',read_bridges=True)
    mask = _npth_masks(board)[-1]
    planes = {}
    for layer in copper:
        if not general and not issues.get(layer) and fills.get(layer):
            plane = unary_union(fills[layer])
            planes[layer] = plane.difference(mask) if mask is not None else plane
    groups = defaultdict(list)
    for shape,net in delta.elements():
        if shape[0]!='segment':
            raise ValueError('unexpected non-segment change')
        axis = LineString([(x/1e6,y/1e6) for x,y in shape[3:]])
        groups[shape[1],net].append((axis,axis.buffer(shape[2]/2e6,quad_segs=64)))
    rows = []
    for (layer,net),items in sorted(groups.items()):
        route,trace = map(unary_union,zip(*items))
        i = copper.index(layer)
        for j in (i-1,i+1):
            if 0<=j<len(copper):
                ref = copper[j]
                rows.append(dict(layer=layer,net=net,reference=ref,gap_mm=gaps[min(i,j)],
                                 length_mm=round(route.length,6),**coverage(route,trace,planes.get(ref))))
    return dict(board=digest(path),rows=rows),stack


if __name__=='__main__':
    before,after = map(Path,sys.argv[1:])
    a,b = inventory(before),inventory(after)
    old,s1 = measure(before,a-b)
    new,s2 = measure(after,b-a)
    if s1!=s2:
        raise ValueError('stack changed')
    print(json.dumps(dict(removed=old,added=new),indent=2))
