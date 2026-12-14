"""Independently measure copper-edge distances on KiCad's native prototype and control plots."""
import argparse
from collections import Counter
import json
from pathlib import Path

from gerbonara.apertures import ObroundAperture
from gerbonara.graphic_objects import Flash, Line
from gerbonara.rs274x import GerberFile
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union

from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.verify_gate.gerber_drc import _gerber_layer_union, _gerbonara_obj_to_shapely

COPPER = {'F.Cu': 'F_Cu.gtl', 'In1.Cu': 'In1_Cu.g1', 'In2.Cu': 'In2_Cu.g2', 'B.Cu': 'B_Cu.gbl'}


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def outline_geometry(path):
    lines = list(GerberFile.open(path).objects)
    check(lines and all(isinstance(line, Line) for line in lines), 'nonlinear native board edge is unsupported by this replay')
    polygons = list(polygonize([LineString([(line.x1, line.y1), (line.x2, line.y2)]) for line in lines]))
    check(len(polygons) == 1 and polygons[0].is_valid, 'expected one closed native outline')
    return polygons[0]


def native_artwork(path, expected_width, *, center_x=49.2):
    other = Counter()
    target = {}
    for obj in GerberFile.open(path).objects:
        geom = _gerbonara_obj_to_shapely(obj)
        if geom is None or geom.is_empty:
            continue
        point = (round(float(obj.x), 6), round(float(obj.y), 6)) if isinstance(obj, Flash) else None
        if point in {(center_x, -3.65), (center_x, -15.35)}:
            check(point not in target and obj.polarity_dark and isinstance(obj.aperture, ObroundAperture),
                  f'ambiguous native connector flash: {path}')
            check(abs(float(obj.aperture.w) - expected_width) < 1e-6 and abs(float(obj.aperture.h) - 1.6) < 1e-6,
                  f'unexpected native connector dimensions: {path}')
            target[point] = geom
        else:
            other[(obj.polarity_dark, geom.wkb)] += 1
    check(len(target) == 2, f'missing native connector flashes: {path}')
    return other, unary_union(list(target.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plots', type=Path)
    args = parser.parse_args()
    plots = args.plots
    left, right = 'original', 'prototype'
    outlines = {mode: outline_geometry(plots / mode / f'{mode}-Edge_Cuts.gm1') for mode in (left, right)}
    check(outlines[left].equals(outlines[right]), 'native outline geometry changed')
    region = outlines[left]
    sizes = {}
    files = {f'{mode}/{mode}-Edge_Cuts.gm1': digest(plots / mode / f'{mode}-Edge_Cuts.gm1')
             for mode in (left, right)}
    for layer, suffix in COPPER.items():
        copper = {}
        features = {}
        for mode in (left, right):
            name = f'{mode}/{mode}-{suffix}'
            path = plots / name
            copper[mode], _, _ = _gerber_layer_union(path)
            check(not copper[mode].is_empty and region.covers(copper[mode]), f'empty or off-board native copper on {layer}')
            features[mode] = native_artwork(path, 4.0 if mode == left else 3.56)
            files[name] = digest(path)
        before = region.boundary.distance(copper[left])
        after = region.boundary.distance(copper[right])
        removed = copper[left].difference(copper[right])
        added = copper[right].difference(copper[left])
        check(abs(before - .3) < 1e-4 and after >= .5 - 1e-4, f'native edge margin did not improve on {layer}')
        check(features[left][0] == features[right][0], f'unrelated native artwork changed on {layer}')
        flash_loss = features[left][1].difference(features[right][1])
        outside = removed.difference(flash_loss).area
        check(added.area <= 1e-8 and removed.area > 0 and outside <= 1e-8,
              f'unexpected native union change on {layer}: {added.area}, {outside}')
        sizes[layer] = dict(original_edge_clearance_mm=round(before, 6),
                            prototype_edge_clearance_mm=round(after, 6),
                            two_flash_removed_mm2=round(flash_loss.area, 8),
                            unchanged_artwork_objects=sum(features[left][0].values()),
                            removed_area_mm2=round(removed.area, 8), added_area_mm2=round(added.area, 8))
    print(json.dumps(dict(status='complete', native_plot_sha256=files, layers=sizes), indent=2))


if __name__ == '__main__':
    main()
