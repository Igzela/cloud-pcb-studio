"""Read-only diagnostic matching expected saved-board lands to Gerber land primitives."""
from collections import Counter
import hashlib
import json
from pathlib import Path

from gerbonara.apertures import ApertureMacroInstance, CircleAperture, ObroundAperture, RectangleAperture
from gerbonara.graphic_objects import Flash, Region
from gerbonara.graphic_primitives import ArcPoly, Circle, Line, Rectangle
from gerbonara.rs274x import GerberFile
from gerbonara.utils import MM
from kiutils.board import Board
from kiutils.items.brditems import Via
from shapely import STRtree
from shapely.affinity import rotate, scale, translate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

ROOT = Path('artifacts/optimization/runs/20261130T012722811412Z-native-zones-resumed')
NATIVE = Path('.run/verification-integrity/native-zones-resumed-kicad')
LAYERS = ('F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu')
GRID_TOLERANCE_MM = 0.000025


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def at(geometry, x, y):
    return translate(geometry, xoff=x, yoff=y)


def capsule(w, h):
    rx = max(w - h, 0) / 2
    ry = max(h - w, 0) / 2
    return LineString([(-rx, -ry), (rx, ry)]).buffer(min(w, h) / 2)


def shape(kind, w, h, ratio):
    if kind == 'circle':
        return Point(0, 0).buffer(w / 2)
    if kind == 'oval':
        return capsule(w, h)
    if kind == 'roundrect':
        r = min(w, h) * ratio
        return box(-w/2+r, -h/2+r, w/2-r, h/2-r).buffer(r)
    if kind == 'rect':
        return box(-w/2, -h/2, w/2, h/2)
    raise ValueError(f'unsupported board pad geometry: {kind}')


def board_lands(board, y_datum):
    board_layers = tuple(layer.name for layer in board.layers if layer.name.endswith('.Cu'))
    assert set(board_layers) == set(LAYERS)
    for footprint in board.footprints:
        for pad in footprint.pads:
            if pad.type != 'thru_hole':
                continue
            layers = set(pad.layers)
            assert not pad.removeUnusedLayers and set(pad.layers) <= set((*LAYERS, '*.Cu', 'F&B.Cu', '*.Mask', 'F.Mask', 'B.Mask'))
            if '*.Cu' in layers:
                layers.update(board_layers)
            if 'F&B.Cu' in layers:
                layers.update(('F.Cu', 'B.Cu'))
            center = Point(float(pad.position.X), float(pad.position.Y))
            center = at(rotate(center, -float(footprint.position.angle or 0), origin=(0, 0)),
                        float(footprint.position.X), float(footprint.position.Y))
            geometry = shape(pad.shape, pad.size.X, pad.size.Y, float(pad.roundrectRatio or .25))
            geometry = rotate(geometry, -float(pad.position.angle or 0), origin=(0, 0))
            geometry = at(scale(at(geometry, center.x, center.y), yfact=-1, origin=(0, 0)), 0, y_datum)
            identifier = (footprint.properties.get('Reference'), str(pad.number))
            format_hint = "region" if pad.shape == "roundrect" or abs(float(pad.position.angle or 0) / 90 - round(float(pad.position.angle or 0) / 90)) > 1e-8 else "flash"
            yield 'pth', identifier, layers & set(board_layers), geometry, format_hint
    for item in board.traceItems:
        if isinstance(item, Via):
            assert item.layers in (['F.Cu', 'B.Cu'], ['B.Cu', 'F.Cu']) and not item.removeUnusedLayers
            x, y = float(item.position.X), float(item.position.Y)
            diameter = float(item.size)
            yield 'via', (x, y), set(board_layers), Point(x, y_datum-y).buffer(diameter / 2), "flash"


def flash(obj):
    aperture = obj.aperture
    if isinstance(aperture, ApertureMacroInstance):
        shapes = []
        for primitive in aperture.flash(obj.x, obj.y, obj.unit):
            assert primitive.polarity_dark
            if isinstance(primitive, Circle):
                shapes.append(Point(primitive.x, primitive.y).buffer(primitive.r))
            elif isinstance(primitive, Line):
                shapes.append(LineString([(primitive.x1, primitive.y1), (primitive.x2, primitive.y2)]).buffer(primitive.width / 2))
            elif isinstance(primitive, Rectangle):
                shapes.append(at(rotate(shape("rect", primitive.w, primitive.h, 0), primitive.rotation, origin=(0, 0), use_radians=True), primitive.x, primitive.y))
            elif isinstance(primitive, ArcPoly) and all(center is None for center in primitive.arc_centers):
                shapes.append(Polygon(primitive.outline))
            else:
                raise ValueError(type(primitive))
        return unary_union(shapes)
    assert aperture.hole_dia in (None, 0)
    if isinstance(aperture, CircleAperture):
        geometry = shape('circle', aperture.diameter, aperture.diameter, 0)
    elif isinstance(aperture, ObroundAperture):
        geometry = shape('oval', aperture.w, aperture.h, 0)
    elif isinstance(aperture, RectangleAperture):
        geometry = shape('rect', aperture.w, aperture.h, 0)
    else:
        raise ValueError(type(aperture))
    return at(geometry, obj.x, obj.y)


def land_primitives(path):
    parsed = GerberFile.open(path)
    assert parsed.import_settings.unit == MM and parsed.import_settings.is_absolute
    geometries, indices, formats = [], [], []
    for index, obj in enumerate(parsed.objects):
        if not obj.polarity_dark:
            geometries.clear()
            indices.clear()
            formats.clear()
            continue
        if isinstance(obj, Flash):
            geometry = flash(obj)
        elif isinstance(obj, Region) and not any(obj.arc_centers):
            geometry = Polygon(obj.outline)
        else:
            continue
        if geometry.is_valid:
            geometries.append(geometry)
            indices.append(index)
            formats.append("flash" if isinstance(obj, Flash) else "region")
    return geometries, indices, formats


def evaluate(board, y_datum, paths, *, native=False):
    expected = list(board_lands(board, y_datum))
    result = {}
    for layer, path in paths.items():
        observed, indices, formats = land_primitives(path)
        search = STRtree(observed)
        rows = []
        for kind, key, layers, geometry, format_hint in expected:
            wanted = layer in layers
            matching = sorted(indices[index] for index in search.query(geometry)
                              if formats[index] == ("flash" if native else format_hint)
                              and geometry.symmetric_difference(observed[index]).area <= geometry.length * GRID_TOLERANCE_MM)
            rows.append(dict(kind=kind, key=key, wanted=wanted, matching_object_indices=matching))
        missed = [row for row in rows if row['wanted'] and len(row['matching_object_indices']) != 1]
        extra = [row for row in rows if not row['wanted'] and row['matching_object_indices']]
        result[layer] = dict(path=str(path), sha256=sha(path), expected=dict(Counter(row['kind'] for row in rows if row['wanted'])),
                             missing_or_ambiguous=dict(Counter(row['kind'] for row in missed)), unexpected=len(extra),
                             failures=missed+extra)
    return result


def main():
    cases = {}
    for case in ('case1', 'case2', 'case3'):
        local = ROOT/case
        pcb = local/'routed.kicad_pcb'
        board = Board.from_file(str(pcb))
        h = json.loads((local/'effective_spec.json').read_text())['board_outline_mm']['height']
        cases[case] = dict(board=str(pcb), board_sha256=sha(pcb))
        for export, datum in (('internal', h), ('native', 0)):
            paths = {ly: (local/'gerbers'/f'{ly.replace(".", "_")}.gbr' if export == 'internal'
                          else NATIVE/case/'gerbers'/f'routed-{ly.replace(".", "_")}.gbr') for ly in LAYERS}
            cases[case][export] = evaluate(board, datum, paths, native=export == "native")
    return dict(experiment='Saved KiCad source versus positive Gerber land objects', diagnostic_only=True,
                exact_scope='Native solver 4:5 artwork and KiCad 4:6 last dark epoch; shape-only parsed D03 or polygon region, no routing intent',
                area_tolerance_boundary_band_mm=GRID_TOLERANCE_MM, cases=cases)


if __name__ == '__main__':
    print(json.dumps(main(), indent=2))
