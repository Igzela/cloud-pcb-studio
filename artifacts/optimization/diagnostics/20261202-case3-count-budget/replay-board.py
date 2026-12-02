"""Rebuild Case 3 boards from frozen copper routing sessions for diagnostic comparison."""
import argparse
from collections import Counter
import json
from pathlib import Path

from kiutils.board import Board
from shapely.geometry import Polygon

from cloud_pcb.general_solver.compare_reference import _extract_metrics
from cloud_pcb.general_solver.optimization import atomic_json, digest
from cloud_pcb.general_solver.power import power_islands
from cloud_pcb.general_solver.run_blind import (
    _audit_blind_output,
    _build_4layer_pours_and_stitching,
    _export_blind_gerbers,
    _rounded_rect_points,
)
from cloud_pcb.layout_route.dsn_ses_bridge import merge_ses_into_board
from cloud_pcb.verify_gate.fabrication_lands import audit_fabrication_lands
from cloud_pcb.verify_gate.gerber_drc import audit_general_board, classify_router_violations
from cloud_pcb.verify_gate.trace_widths import MINIMUM_TRACK_WIDTH_MM, audit_trace_width_file
from scripts.optimize_pcb import round_reference_pours


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read_json(path):
    return json.loads(path.read_text())


def frozen(path, artifacts):
    expected = artifacts[str(path)]
    require(digest(path) == expected, f'SHA-256 mismatch for {path}')
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('frozen_round', type=Path)
    parser.add_argument('active_case', type=Path)
    parser.add_argument('raw_probes', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.mkdir()
    manifest = read_json(args.frozen_round / 'manifest.json')
    entry = next(row for row in manifest['cases'] if row['id'] == 'case3' and row['status'] == 'complete')
    artifacts = entry['artifacts']
    case = args.frozen_round / 'case3'
    dense = case / 'dense_escape_candidate'
    raw_board = dense / 'board_unrouted.kicad_pcb'
    frozen_inputs = [
        case / 'effective_spec.json', case / 'blind_run_report.json', case / 'routed.kicad_pcb',
        case / 'metrics.json', raw_board, dense / 'board.dsn',
        dense / 'board_fastroute_individual.ses', dense / 'fastroute_individual_report.json',
    ]
    source_sha256 = {str(path): frozen(path, artifacts) for path in frozen_inputs}
    active_pcb = args.active_case / 'routed.kicad_pcb'
    active_manifest = read_json(args.active_case.parent / 'manifest.json')
    active = next(row for row in active_manifest['cases'] if row['id'] == 'case3')
    source_sha256[str(active_pcb)] = frozen(active_pcb, active['artifacts'])

    spec = read_json(case / 'effective_spec.json')
    solver = read_json(case / 'blind_run_report.json')
    require(solver['routing_mode'] == 'dense_escape_individual', 'unexpected frozen routing mode')
    require(solver['dense_escape']['candidate_direct_repair']['status'] == 'no_eligible_link'
            and solver['dense_escape']['candidate_exact_geometry'] is None, 'frozen route required additional work')
    placements, keepouts = solver['placed_positions'], solver['keepouts']
    outline = spec['board_outline_mm']
    width, height = float(outline['width']), float(outline['height'])
    polygon = Polygon(outline.get('vertices_mm') or _rounded_rect_points(width, height, float(outline.get('corner_radius_mm', 0))))
    result = dict(status='diagnostic', source_sha256=source_sha256, candidates={})
    for label, session, report in (
        ('archived-control', dense / 'board_fastroute_individual.ses', dense / 'fastroute_individual_report.json'),
        ('pre-optimization', args.raw_probes / 'pre-optimization-default/board_fastroute.ses',
         args.raw_probes / 'pre-optimization-default/fastroute_report.json'),
        ('bounded-96', args.raw_probes / 'bounded-items-default/board_fastroute.ses',
         args.raw_probes / 'bounded-items-default/fastroute_report.json'),
    ):
        print(f'{label} start', flush=True)
        native_report = read_json(report)
        require(native_report['stats']['unrouted'] == 0
                and classify_router_violations(native_report, spec)['real_count'] == 0, 'native residual routing defect')
        saved_dir = args.output / label
        saved_dir.mkdir()
        routed, _ = merge_ses_into_board(Board.from_file(str(raw_board)), session)
        islands = power_islands(routed, polygon, spec, keepouts)
        pours, fill = _build_4layer_pours_and_stitching(
            routed, polygon, keepouts=keepouts, islands=islands, inner_antipad_clearance=0.221)
        gerbers = saved_dir / 'gerbers'
        _export_blind_gerbers(routed, polygon, pours, height, gerbers)
        saved_pcb = saved_dir / 'routed.kicad_pcb'
        routed.to_file(str(saved_pcb))
        reloaded = Board.from_file(str(saved_pcb))
        independent = audit_general_board(reloaded, spec, placements, keepouts)
        fabrication = _audit_blind_output(reloaded, polygon, pours, gerbers, height)
        land = audit_fabrication_lands(saved_pcb, gerbers, y_flip_mm=height)
        widths = audit_trace_width_file(saved_pcb, MINIMUM_TRACK_WIDTH_MM)
        measured = _extract_metrics(saved_pcb, label, spec=spec, independent_audit=False)
        reference = round_reference_pours(active_pcb, saved_pcb)
        relative_to_control = round_reference_pours(case / 'routed.kicad_pcb', saved_pcb)
        atomic_json(saved_dir / 'reference-vs-active.json', reference)
        atomic_json(saved_dir / 'reference-vs-control.json', relative_to_control)
        if label == 'archived-control':
            require(measured['total_wirelength_mm'] == read_json(case / 'metrics.json')['values']['wirelength_mm'], 'archived control changed wire length')
            require(relative_to_control['status'] == 'MEASURED'
                    and len(relative_to_control['layers']) == 4
                    and all(row['added_area_mm2'] == row['removed_area_mm2'] == 0 for row in relative_to_control['layers'].values()),
                    'archived control did not reproduce its four saved copper fills')
        result['candidates'][label] = dict(
            ses_sha256=digest(session), router_report_sha256=digest(report), board_sha256=digest(saved_pcb),
            wirelength_mm=measured['total_wirelength_mm'], ground_fill_ratio=fill['fill_ratio'],
            independent_lvs_opens=independent['lvs_opens'], independent_lvs_shorts=independent['lvs_shorts'],
            via_in_pad_violations=independent['via_in_pad_violations'], mechanical=independent['mechanical'],
            rf_keepout=independent['rf_keepout'], width=widths, lands=land,
            fabrication={name: fabrication[name] for name in (
                'pygerber_all_ok', 'fabrication_drills', 'min_annular_ring_mm', 'annular_ring_violations',
                'silk_to_mask_overlap_mm2', 'copper_edge_margins_mm')},
            reference_area_change_mm2={layer: row.get('change_mm2') for layer, row in reference['layers'].items()},
        )
        atomic_json(args.output / 'comparison.json', result)
        print(f'{label} replayed', flush=True)

    broken = Board.from_file(str(args.output / 'bounded-96/routed.kicad_pcb'))
    pads = Counter(pad.net.number for footprint in broken.footprints for pad in footprint.pads
                   if pad.net and pad.type == 'smd')
    counts = Counter(track.net for track in broken.traceItems)
    net = next(net for net in broken.nets if pads[net.number] == 2 and counts[net.number] >= 2)
    broken.traceItems = [track for track in broken.traceItems if track.net != net.number]
    negative = audit_general_board(broken, spec, placements, keepouts)
    require(any(finding['net'] == net.name for finding in negative['lvs_opens']), 'removed-net negative control did not detect open')
    result['negative_control'] = dict(removed_net=net.name, independent_lvs_opens=negative['lvs_opens'])
    result['status'] = 'complete'
    atomic_json(args.output / 'comparison.json', result)
    print('diagnostic replay complete', flush=True)


if __name__ == '__main__':
    main()
