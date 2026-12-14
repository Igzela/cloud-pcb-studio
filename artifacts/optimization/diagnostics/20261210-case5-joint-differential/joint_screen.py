"""Finite joint corridor screen using two exposed, fixed-hole Case 5 B.Cu routes."""
import argparse
from collections import Counter
from dataclasses import asdict
from itertools import combinations
import json
import math
from pathlib import Path
import runpy
import sys

from shapely.geometry import LineString, Point
from shapely.ops import unary_union
from shapely.prepared import prep

from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.verify_gate.reference_pours import _collect_fills


POS = '/U2_P'
NEG = '/U2_N'
LAYER = 'B.Cu'
ADJACENT = 'In2.Cu'
WIDTH = .28
GAP = .18
GRID = .001
EDGE = .50
RADIUS = .10
SELF_GAP = .15
POS_SAMPLE_CAP = 40
NEG_SAMPLE_CAP = 24
FOIL_SEGS = 32


def rounded(xy):
    return tuple(round(value, 4) for value in xy)


def adjacent_reference(board):
    fills, issues, errors = _collect_fills(board, 'GND')
    if errors or issues[ADJACENT] or ADJACENT not in fills:
        raise ValueError('Missing measured GND plane on In2.Cu')
    return unary_union(fills[ADJACENT]).buffer(-RADIUS)


def in_plane(line, old, fill):
    new_path = line.difference(old.buffer(1e-6))
    return new_path.difference(fill).length <= 1e-6


def thickness(line):
    return line.buffer(WIDTH / 2, quad_segs=FOIL_SEGS)


def clearance_union(items, partner):
    # Only the partner route centerlines are potentially movable.
    # Its pads, holes, and via annuli stay fixed.
    selected = [item for item in items
                if not (item.net == partner and item.geometry.geom_type == 'LineString')]
    return unary_union([item.geometry.buffer((item.extra_radius_mm + GAP + GRID) /
                                            math.cos(math.pi / (4 * FOIL_SEGS)), quad_segs=FOIL_SEGS)
                        for item in selected])


def baseline_segments(detail, net):
    rows = detail['raw_segments'][net]
    chosen = [(layer, tuple(a), tuple(b), width, index) for index, (layer, a, b, width) in enumerate(rows)
              if layer == LAYER]
    if any(width != WIDTH for layer, a, b, width, index in chosen):
        raise ValueError('Unexpected trace width')
    if any(b != next_a for (_, _, b, _, _), (_, next_a, _, _, _) in zip(chosen, chosen[1:])):
        raise ValueError('Trace does not form a single contiguous B.Cu run')
    return chosen


def as_line(spans):
    return LineString([spans[0][1], *(b for _, a, b, _, _ in spans)])


def pos_options(old, spans, refs, outline, obstacles, scan, skew):
    partner_geometry_is_movable = {
        LAYER: [item for item in obstacles[LAYER]
                if not (item.net == NEG and item.geometry.geom_type == 'LineString')]
    }
    found, attempted = scan(POS, [span[:4] for span in spans], outline, partner_geometry_is_movable, skew)
    raw = []
    for index, options in found.items():
        for option in options:
            line = LineString(option.points)
            if in_plane(line, old, refs):
                raw.append((index, option, line, thickness(line)))
    # At most one lobe per localized gain/coordinate cluster, then a fixed
    # cap. The cap is reported; this finite screen gives no global bound.
    localized = {}
    for index, option, line, copper in sorted(raw, key=lambda x: -x[1].gain_mm):
        low, high = sorted(old.project(Point(x)) for x in (option.points[0], option.points[-1]))
        cluster = (index, round(low / .2), round(high / .2), math.copysign(1, option.height_mm))
        localized.setdefault(cluster, dict(index=index, choice=option, line=line, copper=copper,
                                           added=copper.difference(thickness(old)), occupied=(low,high)))
    return list(localized.values())[:POS_SAMPLE_CAP], dict(
        enumerated_by_shape=attempted, passes_geometry_without_partner=sum(map(len, found.values())),
        passes_locally_continuous_reference=len(raw), localized_lobes=len(localized),
        maximum_sampled_single_gain_mm=max((row[1].gain_mm for row in raw), default=0.))


def dense_points(line):
    points = list(line.coords)
    return [points[0], *(rounded(tuple(a + (b-a)*frac for a,b in zip(p,q)))
                         for p,q in zip(points, points[1:]) for frac in (.25,.5,.75,1.0))]


def neg_options(old, refs, outline, obstacles, shortcuts):
    corpus = dense_points(old)
    old_copper = thickness(old)
    excluded = prep(clearance_union([item for item in obstacles[LAYER] if item.net != NEG], POS))
    legal_edge = prep(outline.buffer(-EDGE - GRID))
    stats = Counter()
    alternatives = []
    coverage_rejections = []
    for i, j in combinations(range(len(corpus)), 2):
        if j-i < 2:
            continue
        former = LineString(corpus[i:j+1])
        for shape, replacement in shortcuts(corpus[i], corpus[j]):
            replacement = [rounded(item) for item in replacement]
            change = LineString(replacement)
            gain = former.length - change.length
            if gain <= .015:
                continue
            stats['strictly_shorter'] += 1
            full_line = LineString([*corpus[:i], *replacement, *corpus[j+1:]])
            if not full_line.is_simple:
                continue
            new_copper = thickness(full_line)
            added = new_copper.difference(old_copper).buffer(-1e-7)
            if added.is_empty or excluded.intersects(added) or not legal_edge.covers(added):
                continue
            stats['clears_fixed_copper_without_partner'] += 1
            if not in_plane(change, old, refs):
                uncovered = change.difference(old.buffer(1e-6)).difference(refs)
                runs = list(uncovered.geoms) if hasattr(uncovered, 'geoms') else [uncovered]
                coverage_rejections.append(dict(shape=shape, span=[corpus[i], corpus[j]],
                                               replacement=replacement, hypothetical_shortening_mm=gain,
                                               newly_uncovered_mm=uncovered.length,
                                               newly_uncovered_xy_mm=[list(piece.coords) for piece in runs
                                                                      if not piece.is_empty and piece.length]))
                continue
            stats['passes_locally_continuous_reference'] += 1
            alternatives.append(dict(gain=gain, contour=shape, changed_span=[corpus[i],corpus[j]],
                                     sampled_vertex_range=[i,j], line=full_line, copper=new_copper, added=added,
                                     replacement=replacement))
    alternatives.sort(key=lambda row: -row['gain'])
    stats['max_shortening_from_micrometre_route'] = max([entry['gain'] for entry in alternatives], default=0.)
    stats['max_geometry_shortening_if_straight_mm'] = old.length - math.dist(*[old.coords[x] for x in (0,-1)])
    fixed = dict(gain=0., contour='unchanged', changed_span=[], sampled_vertex_range=[], line=old,
                 copper=old_copper, added=LineString(), replacement=[])
    stats.setdefault('passes_locally_continuous_reference', 0)
    return [fixed, *alternatives[:NEG_SAMPLE_CAP]], dict(stats), coverage_rejections


def conflict(lobes):
    for a,b in combinations(lobes, 2):
        s0,s1 = a['occupied']
        t0,t1 = b['occupied']
        if min(s1,t1) > max(s0,t0) or a['copper'].distance(b['copper']) < SELF_GAP:
            return True
    return False


def final_pos(points_by_span, lobes):
    used = [points_by_span[0][1]]
    for index, (_, start,end,_,_) in enumerate(points_by_span):
        local = [lobe for lobe in lobes if lobe['index'] == index]
        for item in sorted(local, key=lambda row: row['occupied'][0]):
            used.extend(item['choice'].points)
        used.append(end)
    return LineString(used)


def projection(line, refs):
    unref = line.difference(refs)
    parts = list(unref.geoms) if hasattr(unref, 'geoms') else [unref]
    return dict(total_mm=line.length, uncovered_mm=unref.length, covered_mm=line.length-unref.length,
                uncovered_segments_xy_mm=[list(item.coords) for item in parts if not item.is_empty and item.length])


def select(pos_old, neg_old, pos_spans, positives, negatives, refs, skew, interval):
    alternatives = []
    combos = []
    for n in range(1,4):
        combos.extend(lobes for lobes in combinations(positives,n) if not conflict(lobes))
    combos.append(())
    for neg in negatives:
        for lobes in combos:
            if not neg['gain'] and not lobes:
                continue
            if any(item['added'].distance(neg['copper']) < GAP + GRID for item in lobes):
                continue
            posline = final_pos(pos_spans, lobes)
            if not posline.is_simple:
                continue
            if neg['gain'] and neg['added'].distance(thickness(posline)) < GAP + GRID:
                continue
            gain_pos = posline.length - pos_old.length
            gain_neg = neg_old.length - neg['line'].length
            after_pos, after_neg = projection(posline, refs), projection(neg['line'], refs)
            if after_pos['uncovered_mm'] > interval[POS] + 1e-6 or after_neg['uncovered_mm'] > interval[NEG] + 1e-6:
                continue
            candidate = dict(new_skew_mm=abs(skew-gain_pos-gain_neg), shorter_leg_added_mm=gain_pos,
                             longer_leg_shortened_mm=gain_neg, new_positive_xy_mm=list(posline.coords),
                             new_negative_xy_mm=list(neg['line'].coords), negative_shape=neg['contour'],
                             negative_move={key: neg[key] for key in ('changed_span','sampled_vertex_range','replacement')},
                             positive_lobes=[asdict(item['choice']) for item in lobes],
                             per_leg_reference={POS: after_pos, NEG: after_neg})
            alternatives.append(candidate)
    all_real = sorted(alternatives, key=lambda row: (row['new_skew_mm'], len(row['positive_lobes'])))
    best_pair = next((item for item in all_real if item['shorter_leg_added_mm'] > 1e-6
                      and item['longer_leg_shortened_mm'] > 1e-6), None)
    return len(combos), len(alternatives), all_real[0] if all_real else None, best_pair


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('original', type=Path)
    cli.add_argument('usb-board', type=Path)
    cli.add_argument('usb-receipt', type=Path)
    cli.add_argument('differential-directory', type=Path)
    cli.add_argument('coverage-directory', type=Path)
    cli.add_argument('output', type=Path)
    args = vars(cli.parse_args())
    sys.path.insert(0, str(args['differential-directory']))
    from screen import lobe_scan, state
    from shortcuts import candidate_routes

    usb = args['usb-board']
    usb_receipt = json.loads(args['usb-receipt'].read_text())
    if digest(usb) != usb_receipt['output_sha256']['routed.kicad_pcb']:
        raise ValueError('Incorrect frozen USB sample')
    board,spec,report,outline,obstacles,pairs = state(args['original'], usb)
    coverage = args['coverage-directory']/'coverage.json'
    reference_code = args['coverage-directory']/'ref-coverage.py'
    reference = json.loads(coverage.read_text())
    if (reference['radius_mm'] != RADIUS or reference['reference_net'] != 'GND'
            or reference['spec_sha256'] != digest(args['original']/'effective_spec.json')):
        raise ValueError('Incorrect published reference coverage settings')
    prior_ref = reference['boards']['zero-open-original.kicad_pcb']
    if prior_ref['sha256'] != digest(args['original']/'routed.kicad_pcb'):
        raise ValueError('Published reference does not point at the zero-open original')
    measured = runpy.run_path(str(reference_code))['measure'](board, spec, 'GND', RADIUS)
    if any(json.loads(json.dumps(measured[net])) != prior_ref['paths'][net] for net in (POS,NEG)):
        raise ValueError('USB land edit changed measured route coverage before this experiment')
    skew_row = next(item for item in pairs['pairs'] if item['pos_net']==POS and item['neg_net']==NEG)
    skew = skew_row['skew_mm']
    detail_file = args['differential-directory']/'screen-final.json'
    detail = next(item for item in json.loads(detail_file.read_text())['failures'] if item['shorter']==POS)
    if detail['measured'] != skew_row:
        raise ValueError('Prior differential measurement has drifted')
    p_spans,n_spans = (baseline_segments(detail, net) for net in (POS,NEG))
    p_base,n_base = (as_line(items) for items in (p_spans,n_spans))
    refs = adjacent_reference(board)
    base = {POS: projection(p_base,refs), NEG: projection(n_base,refs)}
    interval = {net: row['uncovered_mm'] for net,row in base.items()}
    ps, p_stats = pos_options(p_base,p_spans,refs,outline,obstacles,lobe_scan,skew)
    ns, n_stats, coverage_rejections = neg_options(n_base,refs,outline,obstacles,candidate_routes)
    combos, accepted, best, best_joint = select(p_base,n_base,p_spans,ps,ns,refs,skew,interval)
    result = dict(
        source_sha256=digest(usb), prior_coverage_sha256=digest(coverage), reference_code_sha256=digest(reference_code),
        prior_differential_sha256=digest(detail_file), clearance_mm=GAP, additional_calculation_margin_mm=GRID,
        reference_projection_radius_mm=RADIUS, baseline_skew_mm=skew, skew_limit_mm=skew_row['max_skew_mm'],
        source_pair_coverage=base, pos_screen=p_stats, neg_screen=n_stats, pos_subset_count=combos,
        negative_coverage_rejections=coverage_rejections,
        negative_choices_including_control=len(ns), positives_after_fixed_cap=len(ps), eligible_combinations=accepted,
        candidate_ranking_scope=dict(max_positive_lobes=3, pos_cap=POS_SAMPLE_CAP, neg_cap=NEG_SAMPLE_CAP,
                                     geometry='quarter-span anchors, straight or axis/45-degree local shortcut; one to three local lobes'),
        best_peak_candidate=best, best_multi_net_candidate=best_joint,
        ideal_required_pos_gain_mm=skew-skew_row['max_skew_mm']-n_stats['max_geometry_shortening_if_straight_mm'],
    )
    args['output'].write_text(json.dumps(result,indent=2)+'\n')


if __name__ == '__main__':
    main()
