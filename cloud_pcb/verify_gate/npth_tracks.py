"""Measure unplated drill edges against straight routed copper on every layer."""

import hashlib
import math
from pathlib import Path

from kiutils.footprint import Footprint
from kiutils.utils.sexpr import parse_sexp
from shapely.geometry import LineString, Point

from cloud_pcb.general_solver.geometry import drill_centerline


def _children(node, key):
    return [x for x in node[1:] if isinstance(x, list) and x and x[0] == key]


def _field(node, key):
    rows = _children(node, key)
    if len(rows) != 1:
        raise ValueError(f'Expected one explicit {key} on {node[0]}')
    return rows[0][1:]


def _numbers(values, sizes):
    if len(values) not in sizes or not all(type(x) in (int, float) and math.isfinite(x) for x in values):
        raise ValueError(f'Invalid dimensions or coordinates: {values}')
    return values


def _holes(root):
    if _children(root, 'module'):
        raise ValueError('Legacy footprint syntax is unsupported')
    for index, node in enumerate(_children(root, 'footprint')):
        pads = _children(node, 'pad')
        fp = Footprint.from_sexpr(node)
        for i, (raw, pad) in enumerate(zip(pads, fp.pads, strict=True)):
            if raw[2] not in ('np_thru_hole', 'thru_hole', 'smd', 'connect'):
                raise ValueError('Unsupported pad type')
            if raw[2] != 'np_thru_hole':
                continue
            _numbers(_field(node, 'at'), (2, 3))
            _numbers(_field(raw, 'at'), (2, 3))
            drill = _field(raw, 'drill')
            if drill and isinstance(drill[-1], list) and drill[-1][0] == 'offset':
                _numbers(drill.pop()[1:], (2,))
            dimensions = _numbers(drill[1:], (2,)) if drill[:1] == ['oval'] else _numbers(drill, (1,))
            if min(dimensions) <= 0:
                raise ValueError('Nonpositive NPTH diameter')
            diameter, start, end = drill_centerline(fp, pad)
            axis = Point(start) if end is None else LineString([start, end])
            yield axis, diameter, dict(footprint_index=index, pad_index=i, drill_axis_mm=[list(p) for p in axis.coords],
                                       diameter_mm=diameter)


def _tracks(root):
    layers = {x[1] for x in _field(root, 'layers') if isinstance(x, list) and len(x) >= 3
              and isinstance(x[1], str) and x[1].endswith('.Cu')}
    for index, node in enumerate(_children(root, 'segment')):
        a, b = (_numbers(_field(node, key), (2,)) for key in ('start', 'end'))
        width, = _numbers(_field(node, 'width'), (1,))
        layer, = _field(node, 'layer')
        if layer not in layers or width <= 0 or a == b:
            raise ValueError(f'Invalid segment {index}')
        yield LineString([a, b]), width, dict(segment_index=index, layer=layer, width_mm=width,
                                              start_mm=a, end_mm=b)


def audit_npth_tracks(path, minimum):
    """No implicit fabrication limits. A failure remains visible on partial coverage."""
    report = dict(status='UNKNOWN', required_mm=None, measured_min_mm=None,
                  holes=0, segments=0, violations=[], issues=[])
    try:
        _numbers([minimum], (1,))
        if minimum <= 0:
            raise ValueError('A positive explicit NPTH clearance is required')
        report['required_mm'] = minimum
        data = Path(path).read_bytes()
        report['board_sha256'] = hashlib.sha256(data).hexdigest()
        root = parse_sexp(data.decode('utf-8'))
        if not isinstance(root, list) or not root or root[0] != 'kicad_pcb':
            raise ValueError('Expected a KiCad PCB')
        if _children(root, 'arc'):
            report['issues'].append('Routed arcs are unsupported')
        holes, tracks = list(_holes(root)), list(_tracks(root))
        report.update(holes=len(holes), segments=len(tracks))
        if not holes or not tracks:
            report['issues'].append('No measurable NPTH and straight segment pairs')
        for axis, diameter, hole in holes:
            for line, width, track in tracks:
                # Signed edge gap. Round off floating point noise below PCB coordinate precision.
                gap = round(axis.distance(line) - (diameter + width) / 2, 12)
                if not math.isfinite(gap):
                    raise ValueError('Non-finite edge gap')
                if report['measured_min_mm'] is None or gap < report['measured_min_mm']:
                    report['measured_min_mm'] = gap
                if gap < minimum:
                    report['violations'].append(dict(**hole, **track, clearance_mm=gap))
    except Exception as exc:
        # KiUtils also raises plain Exception on malformed S-expressions.
        report['issues'].append(str(exc) or 'Invalid board')
    if report['violations']:
        report['status'] = 'FAIL'
    elif not report['issues']:
        report['status'] = 'PASS'
    return report
