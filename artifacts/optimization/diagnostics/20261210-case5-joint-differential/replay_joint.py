"""Save the checked Case 5 double-lobe corridor and independently verify it from disk."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys

from kiutils.board import Board
from shapely.geometry import LineString

from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.general_solver.run_blind import _plane_ground_net
from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drills, read_fabrication_drill_file
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.trace_widths import MINIMUM_TRACK_WIDTH_MM, audit_trace_width_file

from joint_screen import POS, NEG, LAYER, ADJACENT, GAP, RADIUS, adjacent_reference, in_plane, projection


def projection_window(report, target):
    rows = [row for row in report[target]['projection']
            if row['signal_layer'] == LAYER and row['reference_layer'] == ADJACENT]
    if len(rows) != 1 or rows[0]['status'] != 'MEASURED':
        raise ValueError('No unique adjacent reference projection window')
    return rows[0]


def geometric_line(row):
    points = row['new_positive_xy_mm']
    return LineString(points)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('original', type=Path)
    cli.add_argument('usb-folder', type=Path)
    cli.add_argument('usb-receipt', type=Path)
    cli.add_argument('differential-directory', type=Path)
    cli.add_argument('coverage-directory', type=Path)
    cli.add_argument('screen', type=Path)
    cli.add_argument('output', type=Path)
    args = vars(cli.parse_args())

    sys.path.insert(0, str(args['differential-directory']))
    from screen import state
    from replay_meander import patch_lobe
    from replay_shortcut import native_edge, require
    from shortcuts import closest_blockers, zones_from

    source = args['usb-folder']/'routed.kicad_pcb'
    receipt = json.loads(args['usb-receipt'].read_text())
    require(receipt['output_sha256']['routed.kicad_pcb'] == digest(source), 'incorrect frozen USB board')
    original_receipt = json.loads((args['original']/'diagnostic-receipt.json').read_text())
    for name in ('effective_spec.json','blind_run_report.json'):
        require(digest(args['original']/name) == original_receipt['artifact_sha256'][name], 'incorrect original input')
    screen = json.loads(args['screen'].read_text())
    cov = args['coverage-directory']/'coverage.json'
    require(screen['source_sha256'] == digest(source) and screen['prior_coverage_sha256'] == digest(cov),
            'incorrect joint screen source')
    selected = screen['best_peak_candidate']
    require(screen['best_multi_net_candidate'] is None and len(selected['positive_lobes'])==2
            and selected['negative_shape']=='unchanged', 'expected exactly the two validated lobes')

    dest = args['output']
    dest.mkdir()
    before,spec,report,_,_,base_diff = state(args['original'],source)
    lobe1,lobe2 = selected['positive_lobes']
    first = dest/'one-lobe-intermediate.kicad_pcb'
    saved = dest/'two-lobe-control.kicad_pcb'
    edit_a = patch_lobe(source,first,before,lobe1)
    edit_b = patch_lobe(first,saved,Board.from_file(str(first)),lobe2)
    first.unlink()
    after,_,_,_,obstacles,after_diff = state(args['original'],saved)
    widths = [audit_trace_width_file(path, MINIMUM_TRACK_WIDTH_MM) for path in (source,saved)]
    native = [native_edge(path,dest/sub) for path,sub in ((source,'source-native'),(saved,'candidate-native'))]
    placements = report['placed_positions']
    for part in spec['components']:
        part['side'] = report['placement_meta']['component_sides'][part['refdes']]
    lvs = [audit_general_board(pcb,deepcopy(spec),placements,report['keepouts']) for pcb in (before,after)]
    reference = compare_reference_pours(before,after,_plane_ground_net(before).name)

    reference_code = args['coverage-directory']/'ref-coverage.py'
    require(screen['reference_code_sha256'] == digest(reference_code), 'incorrect reference projection method')
    measure = runpy.run_path(str(reference_code))['measure']
    old_coverage,new_coverage = (measure(board,spec,'GND',RADIUS) for board in (before,after))
    require(all(old_coverage[key] == new_coverage[key] for key in old_coverage if key != POS),
            'a protected route coverage changed')
    p_before,p_after = (projection_window(item,POS) for item in (old_coverage,new_coverage))
    require(abs(p_after['uncovered_mm']-p_before['uncovered_mm']) <= 1e-8, 'projection gap increased')
    refs = adjacent_reference(after)
    local = []
    tags = zones_from(after)[LAYER]
    for lobe in selected['positive_lobes']:
        new_line = LineString(lobe['points'])
        old_line = LineString(lobe['old_segment'])
        require(in_plane(new_line,old_line,refs), 'new trace has an uncovered reference run')
        relative = closest_blockers(new_line,obstacles[LAYER],POS,lobe['width_mm'],tags)
        require(relative[0]['gap_mm'] >= GAP, 'new reroute does not meet local clearance')
        local.append(dict(geometry=lobe, gap_mm=relative[0]['gap_mm'], nearest=relative[0],
                          projection=projection(new_line,refs),
                          new_uncovered_length_mm=new_line.difference(old_line.buffer(1e-6)).difference(refs).length))
    require(all(item['status']=='PASS' for item in widths) and all(layer==.5 for layer in native[1].values())
            and native[0] == native[1], 'width or native fabrication edge clearance changed')
    require(lvs[0] == lvs[1] and lvs[1]['passed'], 'LVS, keepouts, or mechanical result changed')
    require(reference['status']=='MEASURED' and all(
        value['removed_area_mm2']==value['added_area_mm2']==0. for value in reference['layers'].values()),
        'saved pours changed')
    drill_paths = [args['usb-folder']/'gerbers'/name for name in ('PTH.drl','NPTH.drl')]
    observed_drill_sha = {f'gerbers/{path.name}': digest(path) for path in drill_paths}
    require(all(receipt['output_sha256'][name] == value for name,value in observed_drill_sha.items()),
            'original drill bytes differ from known USB sample')
    pth,npth = map(read_fabrication_drill_file,drill_paths)
    drills = audit_fabrication_drills(after,pth,npth,y_flip_mm=spec['board_outline_mm']['height'])
    require(drills['passed'], 'protected drill map changed')
    base_pair,after_pair = (next(item for item in result['pairs'] if item['pos_net']==POS and item['neg_net']==NEG)
                            for result in (base_diff,after_diff))
    require(abs(after_pair['skew_mm']-selected['new_skew_mm']) <= 1e-8 and after_pair['status']=='FAIL'
            and all(old==new for old,new in zip(base_diff['pairs'],after_diff['pairs']) if old['pos_net']!=POS),
            'independent differential result differs from protected paths or predicted candidate')
    summary = dict(
        status='DIAGNOSTIC_SKEW_IMPROVED_STILL_EXCEEDS_LIMIT', source_sha256=digest(source),
        source_receipt_sha256=digest(args['usb-receipt']), screen_sha256=digest(args['screen']),
        saved_board_sha256=digest(saved), changed_tracks=[edit_a,edit_b], differential=[base_pair,after_pair],
        width=widths, native_cam_edge_clearance_by_layer_mm=native,
        native_cam_file_sha256={str(path.relative_to(dest)): digest(path) for path in sorted(dest.glob('*-native/*'))
                                if path.is_file()},
        lvs={key: len(lvs[1][key]) for key in ('lvs_opens','lvs_shorts','via_in_pad_violations')},
        unchanged_mechanical_envelope_unknowns=len(lvs[1]['mechanical']['unverified_envelopes']),
        freshly_checked_original_drill_sha256=observed_drill_sha, drill_matches=drills,
        reference_pours=reference, measured_adjacent_reference=[p_before,p_after], local_moves=local,
        protected_route_coverage_unchanged=len(old_coverage)-1,
        not_assessed=['measured return current or differential impedance', 'certified manufacturing/assembly'],
    )
    (dest/'review.json').write_text(json.dumps(summary,indent=2)+'\n')


if __name__ == '__main__':
    main()
