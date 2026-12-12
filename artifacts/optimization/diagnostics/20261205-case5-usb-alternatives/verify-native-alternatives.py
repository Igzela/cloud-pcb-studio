"""Measure the USB alternatives directly from native KiCad plots and drill programs."""
import argparse
import json
from pathlib import Path
import warnings

from gerbonara.excellon import ExcellonFile
from gerbonara.graphic_objects import Line
from shapely.geometry import LineString

from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.verify_gate.gerber_drc import _gerber_layer_union
from verify_native_plots import COPPER, check, native_artwork, outline_geometry


def drill_program(path):
    # Ignore timestamps and metadata comments. All actual commands must agree.
    return [record for line in path.read_text().splitlines() if (record := line.partition(';')[0].strip())]


def slots(path):
    with warnings.catch_warnings():
        warnings.filterwarnings('ignore', message='.*G90 header statement found after end of header', category=SyntaxWarning)
        objects = ExcellonFile.open(path).objects
    return {
        obj.y1: sorted((obj.x1, obj.x2))
        for obj in objects
        if isinstance(obj, Line) and obj.aperture.diameter == 1 and obj.y1 == obj.y2
        and obj.y1 in (-3.65, -15.35) and min(obj.x1, obj.x2) > 48
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plots', type=Path)
    root = parser.parse_args().plots
    modes = ('original', 'native-offset', 'outline-extension')
    offsets = {'original': (49.2, 4.0), 'native-offset': (49.1, 3.8), 'outline-extension': (49.2, 4.0)}

    def path(mode, suffix):
        return root / mode / f'{mode}-{suffix}'

    plots = {}
    outlines = {mode: outline_geometry(path(mode, 'Edge_Cuts.gm1')) for mode in modes}
    check(outlines['original'].equals(outlines['native-offset']), 'pad variant changed the outline')
    check(outlines['outline-extension'].bounds == (0., -19., 51.85, 0.), 'unexpected expanded outline')
    for drill in ('PTH.drl', 'NPTH.drl'):
        reference = drill_program(path('original', drill))
        check(all(drill_program(path(mode, drill)) == reference for mode in modes), f'{drill} program changed')
    target_slots = slots(path('original', 'PTH.drl'))
    check(target_slots == {-3.65: [48.45, 49.95], -15.35: [48.45, 49.95]}, 'unexpected source slot')
    misplaced = slots(path('asymmetric', 'PTH.drl'))
    check(misplaced == {-3.65: [48.35, 49.85], -15.35: [48.35, 49.85]}, 'bad control lacks the slot movement')
    for mode in modes:
        check(slots(path(mode, 'PTH.drl')) == target_slots, f'{mode}: target slots moved')

    for layer, suffix in COPPER.items():
        features = {mode: native_artwork(path(mode, suffix), width, center_x=x)
                    for mode, (x, width) in offsets.items()}
        check(features['original'][0] == features['native-offset'][0] == features['outline-extension'][0],
              f'{layer}: unrelated copper objects changed')
        art = {mode: _gerber_layer_union(path(mode, suffix))[0] for mode in modes}
        check(art['original'].equals(art['outline-extension']), f'{layer}: outline variant changed copper')
        removed = art['original'].difference(art['native-offset'])
        add = art['native-offset'].difference(art['original'])
        old_lands, new_lands = features['original'][1], features['native-offset'][1]
        check(add.area < 1e-8 and removed.difference(old_lands.difference(new_lands)).area < 1e-8,
              f'{layer}: unintended copper change')
        layers = {}
        for mode in modes:
            boundary = outlines[mode].boundary
            edge = boundary.distance(art[mode])
            target_gap = features[mode][1].distance(boundary)
            ring = min(LineString([(ends[0], y), (ends[1], y)]).distance(features[mode][1].boundary) - .5
                       for y, ends in target_slots.items())
            x, width = offsets[mode]
            check(round(edge, 6) >= (.3 if mode == 'original' else .5) and round(ring, 6) >= .3,
                  f'{mode} {layer}: clearance or reference ring did not meet expected dimensions')
            layers[mode] = dict(whole_layer_edge_mm=round(edge, 6), target_edge_mm=round(target_gap, 6),
                                minimum_target_annular_mm=round(ring, 6),
                                copper_center_x_mm=x, land_length_mm=width,
                                copper_removed_mm2=round(removed.area, 8) if mode == 'native-offset' else 0,
                                target_lands_removed_mm2=round(old_lands.difference(new_lands).area, 8)
                                if mode == 'native-offset' else 0)
        plots[layer] = layers
    evidence = {str(item.relative_to(root)): digest(item) for mode in (*modes, 'asymmetric')
                for item in (root / mode).iterdir()}
    print(json.dumps(dict(status='measured', normalized_drill_programs_identical=True,
                          outline_right_x_mm={mode: outline.bounds[2] for mode, outline in outlines.items()},
                          genuine_target_slots=target_slots, incorrectly_moved_control_slots=misplaced,
                          layers=plots, native_file_sha256=evidence), indent=2))


if __name__ == '__main__':
    main()
