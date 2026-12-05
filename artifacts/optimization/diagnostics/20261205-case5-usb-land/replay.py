"""Diagnostic-only shortening of the two fixed USB1 plated lands on the frozen Case 5 control."""

import argparse
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import shutil

from gerbonara.apertures import ObroundAperture
from gerbonara.graphic_objects import Flash, Line
from gerbonara.rs274x import GerberFile
from gerbonara.utils import MM
from kiutils.board import Board
from kiutils.utils.sexpr import parse_sexp
from pygerber.gerberx3.api.v2 import GerberFile as StrictGerberFile
from shapely.affinity import affine_transform
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union

from cloud_pcb.general_solver.geometry import drill_centerline
from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad, _plane_ground_net
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drills, read_fabrication_drill_file
from cloud_pcb.verify_gate.fabrication_lands import audit_fabrication_lands
from cloud_pcb.verify_gate.gerber_drc import (
    COPPER_LAYERS,
    _gerber_layer_union,
    _gerbonara_obj_to_shapely,
    audit_annular_geometry,
    audit_general_board,
)
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.trace_widths import MINIMUM_TRACK_WIDTH_MM, audit_trace_width_file


DIMS_OLD = (1.6, 4.0)
DIMS_NEW = (1.6, 3.56)
ART_SIDES = ['F_Mask.gbr', 'B_Mask.gbr']
COPPER = {layer.replace('.', '_') + '.gbr': layer for layer in COPPER_LAYERS}
EXPECTED_SOURCE_REVISION = 'ead5089ac3a12a135fd909fe06d3a0c36de83100'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text())


def children(tree, tag):
    return [child for child in tree if isinstance(child, list) and child and child[0] == tag]


def usb_pads(board):
    targets = [fp for fp in board.footprints if fp.properties.get('Reference') == 'USB1']
    require(len(targets) == 1, 'expected one USB1 connector')
    fp = targets[0]
    pads = [pad for pad in fp.pads if str(pad.number) == '0' and pad.type == 'thru_hole']
    require(len(pads) == 2, 'expected two plated USB1 lands with pad number 0')
    return fp, pads


def shorten_saved_board(before, after):
    baseline = before.read_text()
    usb = re.search(r'\n  \(footprint [^\n]*\n(?:(?!\n  \(footprint ).)*?\n    \(property "Reference" "USB1"\)', baseline, flags=re.S)
    require(usb is not None, 'could not locate the frozen USB1 footprint')
    next_fp = re.search(r'\n  \(footprint ', baseline[usb.end():])
    section_end = usb.end() + next_fp.start() if next_fp else len(baseline)
    segment = baseline[usb.start():section_end]
    pattern = r'(\(pad "0" thru_hole oval \(at -?5\.85 2\.65 270\) \(size 1\.6 )4(\) \(drill oval 1 2\.5\))'
    patched, count = re.subn(pattern, r'\g<1>3.56\g<2>', segment)
    require(count == 2, 'wrong frozen pad pattern count')
    candidate = baseline[:usb.start()] + patched + baseline[section_end:]
    tree_old, tree_new = parse_sexp(baseline), parse_sexp(candidate)
    for tree, dims in ((tree_old, DIMS_OLD), (tree_new, DIMS_NEW)):
        refs = [fp for fp in children(tree, 'footprint')
                if ['property', 'Reference', 'USB1'] in children(fp, 'property')]
        require(len(refs) == 1, 'ambiguous USB1 in raw KiCad')
        lands = [pad for pad in children(refs[0], 'pad') if pad[1:4] == ['0', 'thru_hole', 'oval']]
        require(len(lands) == 2, 'ambiguous raw KiCad pad count')
        for pad in lands:
            size, = children(pad, 'size')
            require(tuple(size[1:]) == dims, 'unexpected raw land dimensions')
            size[1:] = list(DIMS_OLD)
    require(tree_old == tree_new, 'changed KiCad fields extend beyond the two land lengths')
    after.write_text(candidate)


def shorten_flashes(before, after, centers, old_width, new_width, height):
    source = before.read_text()
    require('%FSLAX45Y45*%\n' in source and '%MOMM*%\n' in source, 'not the expected solver artwork format')
    lines = source.splitlines(keepends=True)
    aperture_definition = re.compile(r'%ADD(\d+)([^*]+)\*%\n')
    apertures = {int(match[1]): (index, match[2]) for index, line in enumerate(lines)
                 if (match := aperture_definition.fullmatch(line))}
    added = max(apertures) + 1
    after_definition = max(index for index, value in apertures.values())
    targets = {f'X{round(x*100000):09}Y{round(y*100000):09}D03*\n' for x, y in centers}
    selection = re.compile(r'D(\d{2,})\*\n')
    active = None
    hits = []
    result = []
    for index, line in enumerate(lines):
        if match := selection.fullmatch(line):
            active = int(match[1])
        if line in targets:
            dimensions = re.fullmatch(r'O,(\d+(?:\.\d+)?)X(\d+(?:\.\d+)?)', apertures[active][1]) if active in apertures else None
            require(dimensions is not None and tuple(map(float, dimensions.groups())) == (old_width, height),
                    f'unexpected target aperture in {before.name} at line {index + 1}')
            result.extend((f'D{added}*\n', line, f'D{active}*\n'))
            hits.append(line)
        else:
            result.append(line)
        if index == after_definition:
            result.append(f'%ADD{added}O,{new_width:g}X{height:g}*%\n')
    require(len(hits) == len(targets) == 2 and set(hits) == targets, f'wrong flash count in {before.name}')
    after.write_text(''.join(result))


def verify_flashes(before, after, centers, old_width, new_width, height):
    a, b = (GerberFile.open(path).objects for path in (before, after))
    require(len(a) == len(b), f'wrong object count in {before.name}')
    edited_old = []
    edited_new = []
    for prev, current in zip(a, b, strict=True):
        if not isinstance(prev, Flash) or (round(prev.x, 6), round(prev.y, 6)) not in centers:
            require(type(prev) is type(current) and vars(prev) == vars(current),
                    f'modified non-target object in {before.name}')
            continue
        require(isinstance(prev.aperture, ObroundAperture) and isinstance(current.aperture, ObroundAperture),
                f'missing obround aperture in {before.name}')
        require((prev.aperture.w, prev.aperture.h) == (old_width, height)
                and (current.aperture.w, current.aperture.h) == (new_width, height),
                f'unexpected target dimensions in {before.name}')
        require(replace(prev, aperture=current.aperture) == current
                and prev.unit == MM and current.aperture.unit == MM and prev.polarity_dark,
                f'target flash changed beyond aperture in {before.name}')
        edited_old.append(_gerbonara_obj_to_shapely(prev))
        edited_new.append(_gerbonara_obj_to_shapely(current))
    require(len(edited_old) == 2, f'wrong verified flash count in {before.name}')
    StrictGerberFile.from_file(after).parse().get_info()
    return edited_old, edited_new


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original', type=Path)
    parser.add_argument('source_receipt', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    original, output = args.original, args.output
    receipt = load(args.source_receipt)
    require(receipt['mode'] == 'original' and receipt['status'] == 'reviewed'
            and not receipt['evidence_errors'], 'source lacks verified original pose evidence')
    file_hashes = receipt['artifact_sha256']
    miss = [path for path, expected in file_hashes.items() if sha(original / path) != expected]
    require(not miss, f'mismatched frozen source artifacts: {miss}')

    source_board = original / 'routed.kicad_pcb'
    spec = load(original / 'effective_spec.json')
    report = load(original / 'blind_run_report.json')
    h = spec['board_outline_mm']['height']
    require('USB1' in [interface['refdes'] for interface in spec['edge_connectors']], 'USB1 is not a fixed interface')
    output.mkdir()
    new_board_file = output / source_board.name
    shorten_saved_board(source_board, new_board_file)
    old_board, new_board = Board.from_file(str(source_board)), Board.from_file(str(new_board_file))
    old_fp, old_pads = usb_pads(old_board)
    new_fp, new_pads = usb_pads(new_board)
    transform = [1, 0, 0, -1, 0, h]
    captured = []
    for old, new in zip(old_pads, new_pads, strict=True):
        require((old.size.X, old.size.Y) == DIMS_OLD and (new.size.X, new.size.Y) == DIMS_NEW,
                'incorrect local pad size')
        old_slot = drill_centerline(old_fp, old)
        require(drill_centerline(new_fp, new) == old_slot, 'slot changed')
        geometry = affine_transform(_pad_world_polygon_kicad(new_fp, new), transform)
        center = (round(geometry.centroid.x, 6), round(geometry.centroid.y, 6))
        diameter, a, b = old_slot
        slot = LineString([(a[0], h-a[1]), (b[0], h-b[1])])
        captured.append((center, diameter, slot))
    centers = {record[0] for record in captured}
    require(len(centers) == 2, 'ambiguous pad centers')
    old_cam, new_cam = original / 'gerbers', output / 'gerbers'
    shutil.copytree(old_cam, new_cam)
    edge = GerberFile.open(old_cam / 'Edge_Cuts.gbr').objects
    require(all(isinstance(obj, Line) and obj.unit == MM for obj in edge), 'unexpected outline primitive')
    outlines = list(polygonize(LineString([(obj.x1, obj.y1), (obj.x2, obj.y2)]) for obj in edge))
    require(len(outlines) == 1 and outlines[0].is_valid, 'ambiguous Gerber outline')
    outline = outlines[0]
    allowed = outline.buffer(-.5)
    all_unions = {}
    evidence = {}
    for name in (*COPPER, *ART_SIDES):
        old_dims = (4., 1.6) if name in COPPER else (4.1, 1.7)
        new_dims = (3.56, 1.6) if name in COPPER else (3.66, 1.7)
        shorten_flashes(old_cam / name, new_cam / name, centers, old_dims[0], *new_dims)
        old_flash, new_flash = verify_flashes(old_cam / name, new_cam / name, centers,
                                              old_dims[0], *new_dims)
        pad_only = unary_union([a.difference(b) for a, b in zip(old_flash, new_flash, strict=True)])
        old_union = _gerber_layer_union(old_cam / name)[0]
        new_union = _gerber_layer_union(new_cam / name)[0]
        all_unions[name] = (old_union, new_union)
        removed = old_union.difference(new_union)
        outside = removed.difference(pad_only).area
        introduced = new_union.difference(old_union).area
        require(outside < 1e-8 and introduced < 1e-8 and removed.area > .05,
                f'material changed outside pad shortening in {name}')
        entry = dict(removed_mm2=round(removed.area, 8), introduced_mm2=round(introduced, 8),
                     removed_outside_target_lands_mm2=round(outside, 8))
        if name in COPPER:
            before_gap = old_union.distance(outline.boundary)
            after_gap = new_union.distance(outline.boundary)
            require(round(before_gap, 4) == .3000 and after_gap >= .5 - 1e-6
                    and new_union.difference(allowed).area < 1e-8,
                    f'copper-to-edge not resolved on {name}: {before_gap}, {after_gap}')
            rings = []
            land_center_to_shape = {(round(pad.centroid.x, 6), round(pad.centroid.y, 6)): pad
                                    for pad in new_flash}
            for center, diameter, slot in captured:
                flash = land_center_to_shape[center]
                require(flash.covers(slot), f'{name} does not fully contain slot centerline')
                rings.append(round(slot.distance(flash.boundary) - diameter/2, 6))
            require(min(rings) >= .10, f'target slot ring less than manufacturing minimum on {name}')
            entry.update(original_edge_mm=round(before_gap, 6), candidate_edge_mm=round(after_gap, 6),
                         target_slot_annular_mm=rings)
        evidence[name] = entry

    untouched = sorted(set(path.name for path in old_cam.iterdir()) - set(evidence))
    require(all(sha(old_cam / name) == sha(new_cam / name) for name in untouched), 'changed an unedited native file')
    pth, npth = [read_fabrication_drill_file(new_cam / name) for name in ('PTH.drl', 'NPTH.drl')]
    drills = audit_fabrication_drills(new_board, pth, npth, y_flip_mm=h)
    annular, violations = audit_annular_geometry(
        pth, all_unions['F_Cu.gbr'][1], all_unions['B_Cu.gbr'][1], source_drills_are_plated=True
    )
    require(drills['passed'] and annular is not None and annular >= .10 - 1e-6 and not violations,
            f'drill or overall annular failure: {annular} mm, {violations}')
    lands = audit_fabrication_lands(new_board_file, new_cam, y_flip_mm=h)
    require(lands['passed'], f'plated land mismatch: {lands}')
    silk_overlap = {}
    for side in ('F', 'B'):
        silk = _gerber_layer_union(new_cam / f'{side}_SilkS.gbr')[0]
        overlap = [round(silk.intersection(mask).area, 8) for mask in all_unions[f'{side}_Mask.gbr']]
        require(overlap[1] <= overlap[0], f'silkscreen overlap increased on {side}')
        silk_overlap[side] = overlap

    placements = report['placed_positions']
    for component in spec['components']:
        component['side'] = report['placement_meta']['component_sides'][component['refdes']]
    lvs_old, lvs_new = (audit_general_board(pcb, deepcopy(spec), placements, report['keepouts'])
                        for pcb in (old_board, new_board))
    require(lvs_old == lvs_new and lvs_new['passed'], 'independent board connectivity changed')
    old_diff, new_diff = (measure_differential_paths(pcb, spec) for pcb in (old_board, new_board))
    require(old_diff == new_diff, 'independent differential paths changed')
    ground = _plane_ground_net(old_board)
    require(ground is not None, 'no frozen reference net')
    reference = compare_reference_pours(old_board, new_board, ground.name)
    require(reference['status'] == 'MEASURED' and len(reference['layers']) == 4
            and all(details['added_area_mm2'] == details['removed_area_mm2'] == 0
                    for details in reference['layers'].values()), 'saved ground fill changed')
    width = audit_trace_width_file(new_board_file, MINIMUM_TRACK_WIDTH_MM)
    require(width['status'] == 'PASS', 'physical track widths failed')
    summary = dict(
        status='REVIEWED_DIAGNOSTIC', source_revision=EXPECTED_SOURCE_REVISION,
        source_receipt_sha256=sha(args.source_receipt), verified_source_artifacts=len(file_hashes),
        evidence_scope='Frozen Case 5 original pose. Two USB1 plated land lengths and matching mask width only.',
        unchanged_source_failures=['mechanical_zero_with_verified_envelopes'],
        not_validated=['manufacturer connector footprint tolerance', 'assembled connector fit', 'electrical certification'],
        target_local_land_dims_before=DIMS_OLD, target_local_land_dims_after=DIMS_NEW,
        target_slot_centers_cam_mm=sorted(centers), changed_artwork=evidence,
        untouched_native_file_sha256={name: sha(new_cam / name) for name in untouched},
        lvs={name: len(lvs_new[name]) for name in ('lvs_opens', 'lvs_shorts', 'via_in_pad_violations')},
        unverified_mechanical_envelopes=len(lvs_new['mechanical']['unverified_envelopes']),
        differential={f'{row["pos_net"]}/{row["neg_net"]}': row['status'] for row in new_diff['pairs']},
        reference_pours=reference, drills=drills, lands=lands,
        minimum_board_annular_ring_mm=round(annular, 6), minimum_width_status=width['status'],
        silk_mask_overlap_mm2=silk_overlap,
        output_sha256={str(path.relative_to(output)): sha(path)
                       for path in sorted(output.rglob('*')) if path.is_file()},
    )
    json_text = json.dumps(summary, indent=2, ensure_ascii=False) + '\n'
    (output / 'receipt.json').write_text(json_text)
    print(json_text, end='')


if __name__ == '__main__':
    main()
