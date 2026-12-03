"""Locate below-limit Gerber copper and attribute it to saved footprint pads."""
import argparse
import json
from pathlib import Path

from kiutils.board import Board
from shapely.affinity import affine_transform
from shapely.geometry import Polygon
from shapely.ops import nearest_points, unary_union

from cloud_pcb.general_solver.geometry import drill_geometry
from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.general_solver.run_blind import _is_copper_pad, _pad_world_polygon_kicad, _rounded_rect_points
from cloud_pcb.layout_route.dsn_ses_bridge import _footprint_ref
from cloud_pcb.verify_gate.gerber_drc import COPPER_LAYERS, _gerber_layer_union


def inspect(directory):
    pcb_path = directory / 'routed.kicad_pcb'
    spec_path = directory / 'effective_spec.json'
    report_path = directory / 'blind_run_report.json'
    spec = json.loads(spec_path.read_text())
    report = json.loads(report_path.read_text())
    dims = spec['board_outline_mm']
    height = dims['height']
    coords = dims.get('vertices_mm') or _rounded_rect_points(dims['width'], height, dims.get('corner_radius_mm', 0))
    outline = Polygon([(x, height - y) for x, y in coords])
    allowed = outline.buffer(-.5)
    board = Board.from_file(str(pcb_path))
    pad_geometries = {layer: [] for layer in COPPER_LAYERS}
    for index, fp in enumerate(board.footprints):
        ref = _footprint_ref(fp, index)
        for pad in fp.pads:
            if not _is_copper_pad(pad):
                continue
            layers = set(COPPER_LAYERS) if '*.Cu' in pad.layers else set(COPPER_LAYERS).intersection(pad.layers)
            if not layers:
                continue
            projected = affine_transform(_pad_world_polygon_kicad(fp, pad), [1, 0, 0, -1, 0, height])
            if allowed.covers(projected):
                continue
            label = dict(ref=ref, pin=str(pad.number), net=pad.net.name if pad.net else None, type=pad.type,
                         from_fixed_interface=any(item['refdes'] == ref for item in spec.get('edge_connectors', [])))
            if pad.type == 'thru_hole':
                drill = affine_transform(drill_geometry(fp, pad), [1, 0, 0, -1, 0, height])
                margin = drill.distance(outline.boundary)
                required_land = drill.buffer(.10)
                label['minimum_annular_envelope'] = dict(
                    center_xy=[round(drill.centroid.x, 6), round(height - drill.centroid.y, 6)],
                    hole_edge_clearance_mm=round(margin, 6),
                    ring_possible_after_050_edge_clearance_mm=round(margin - .5, 6),
                    envelope_fits=allowed.covers(required_land),
                    existing_land_covers_envelope=projected.covers(required_land),
                )
            for layer in layers:
                pad_geometries[layer].append((projected, label))
    sources = {path.name: digest(path) for path in (pcb_path, spec_path, report_path)}
    measured = {}
    for layer in COPPER_LAYERS:
        gerber = directory / 'gerbers' / (layer.replace('.', '_') + '.gbr')
        copper, _, _ = _gerber_layer_union(gerber)
        if copper.is_empty:
            raise ValueError(f'empty copper: {gerber}')
        found = round(outline.boundary.distance(copper), 4)
        if found != report['audit']['copper_edge_margins_mm'][gerber.name]:
            raise ValueError(f'board edge margin differs from reported value: {gerber}')
        edge, witness = nearest_points(outline.boundary, copper)
        offending = copper.difference(allowed)
        pad_cutouts = [(offending.intersection(shape), label) for shape, label in pad_geometries[layer]]
        pad_hits = [dict(label, overlap_mm2=round(overlap.area, 8)) for overlap, label in pad_cutouts
                    if overlap.area > 1e-7]
        represented = unary_union([overlap for overlap, _ in pad_cutouts])
        measured[layer] = dict(
            minimum_edge_mm=found, minimum_edge_xy=[round(edge.x, 6), round(height - edge.y, 6)],
            minimum_copper_xy=[round(witness.x, 6), round(height - witness.y, 6)],
            below_limit_copper_mm2=round(offending.area, 8),
            overlap_with_saved_pads_mm2=round(represented.area, 8),
            residual_mm2=round(offending.difference(represented).area, 8), pad_witnesses=pad_hits,
        )
        sources[gerber.name] = digest(gerber)
    return dict(directory=str(directory), inputs=sources, edge_limit_mm=.5, layers=measured)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directories', type=Path, nargs='+')
    args = parser.parse_args()
    print(json.dumps([inspect(directory) for directory in args.directories], indent=2))


if __name__ == '__main__':
    main()
