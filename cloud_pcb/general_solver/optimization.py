"""Evidence-based PCB optimization metrics, promotion policy and failure triage.

No reference layouts are loaded. A baseline is a historical artifact, not a pass.
"""
from __future__ import annotations

import hashlib
import html
import json
import math
from collections import Counter
from itertools import chain
from pathlib import Path

from cloud_pcb.verify_gate.differential_paths import TERMINAL_PAD_BYPASS
from cloud_pcb.verify_gate.fabrication_drills import FABRICATION_DRILL_ARTIFACTS, FABRICATION_DRILL_GATE, audit_fabrication_drill_files
from cloud_pcb.verify_gate.fabrication_lands import PLATED_LANDS_GATE, audit_fabrication_lands
from cloud_pcb.verify_gate.npth_tracks import (
    NPTH_CLEARANCE_MM,
    NPTH_CLEARANCE_POLICY,
    NPTH_WATCH_TIERS_MM,
    audit_npth_tracks_with_watch,
)
from cloud_pcb.verify_gate.reference_pours import AREA_PRECISION
from cloud_pcb.verify_gate.trace_widths import MINIMUM_TRACK_WIDTH_MM, TRACK_WIDTH_GATE, audit_trace_width_file

NPTH_TRACKS_GATE = 'npth_tracks_clear_025'
NPTH_NO_PAIRS_ISSUE = 'No measurable NPTH and straight segment pairs'

GERBER_LAYERS = frozenset(f'{side}_{kind}.gbr' for side in ('F','B') for kind in ('Cu','Mask','Paste','SilkS')) | {'In1_Cu.gbr','In2_Cu.gbr','Edge_Cuts.gbr'}
HARD_METRICS = ('unrouted', 'opens', 'shorts', 'spacing', 'via_in_pad', 'gerber_failures', 'annular_failures', 'silk_overlap_mm2', 'edge_deficit_mm', 'rf_failures', 'mechanical_collisions', 'unverified_envelopes')
QUALITY_METRICS = ('cap_distance_mm', 'ground_fill_deficit')
REQUIRED_GATES = frozenset(('unrouted_zero','router_spacing_zero','independent_lvs_opens_zero','independent_lvs_shorts_zero','nonthermal_via_in_pad_zero','gerber_all_parsed','annular_ring_ge_010','silk_overlap_zero','copper_edge_ge_050','rf_all_four_layers_clear','mechanical_zero_with_verified_envelopes'))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def atomic_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    temp.replace(path)


def input_conflicts(spec, clearance_mm=.5):
    """Prove fixed mating interface copper conflicts using blind geometry only."""
    from shapely.geometry import Polygon
    from cloud_pcb.general_solver.run_blind import _rounded_rect_points
    from cloud_pcb.general_solver.semantics import local_pad_polygon
    from shapely.affinity import rotate, translate, scale
    outline = spec['board_outline_mm']; board = Polygon(outline.get('vertices_mm') or _rounded_rect_points(float(outline['width']), float(outline['height']), float(outline.get('corner_radius_mm', 0))))
    comps = {c['refdes']: c for c in spec['components']}; result = []
    for interface in spec.get('edge_connectors', []):
        comp = comps[interface['refdes']]
        x = float(interface['x_mm']) - float(outline.get('origin_x', 0)); y = float(interface['y_mm']) - float(outline.get('origin_y', 0))
        for pad in comp['pads']:
            if pad.get('type') == 'np_thru_hole' or not any(l.endswith('.Cu') for l in pad.get('layers', [])):
                continue
            copper = local_pad_polygon(pad)
            if comp.get('side') == 'bottom': copper = scale(copper, xfact=-1, origin=(0,0))
            copper = translate(rotate(copper, -float(interface.get('angle_deg', 0)), origin=(0,0)), xoff=x, yoff=y)
            inside = board.covers(copper); margin = board.boundary.distance(copper) if inside else 0.
            if not inside or margin < clearance_mm - 1e-8:
                result.append(dict(kind='fixed_interface_edge', refdes=comp['refdes'], pin=str(pad['num']), actual_mm=round(margin,6), required_mm=clearance_mm, outside_board=not inside, action='revise mechanical input through explicit engineering review; never silently move interface or waive gate'))
    return result


def _fabrication_land_evidence(audit):
    """Compare by artifact name so a verified packet can be moved or resumed."""
    inputs = audit['sha256']
    digests = {Path(path).name: value for path, value in inputs.items()}
    if len(digests) != len(inputs):
        raise ValueError('duplicate fabrication land evidence filenames')
    return audit['status'], audit['passed'], audit['y_flip_mm'], digests, audit['layers']


def _npth_is_not_applicable(report):
    return (
        report.get('status') == 'UNKNOWN'
        and report.get('holes') == 0
        and not report.get('violations')
        and report.get('issues') == [NPTH_NO_PAIRS_ISSUE]
    )


def report_metrics(
    report,
    pcb=None,
    spec=None,
    *,
    verify_drills=False,
    verify_lands=False,
    require_land_report=False,
    verify_npth_tracks=False,
):
    """Recompute safety facts from raw audit fields; missing evidence is an error."""
    errors=[]; values={k:None for k in HARD_METRICS + QUALITY_METRICS + ('wirelength_mm',)}
    published_audit = report.get('audit', {})
    if not isinstance(published_audit, dict):
        published_audit = {}
    gates = report.get('hard_gates', {})
    if not isinstance(gates, dict):
        gates = {}
    try:
        audit=report['audit']; independent=audit['independent_4layer']; mech=independent['mechanical']
        if not REQUIRED_GATES.issubset(gates) or any(type(v) is not bool for v in gates.values()): errors.append('missing or non-boolean hard gates')
        flags=audit['pygerber_by_layer']
        if any(type(v) is not bool for v in flags.values()): errors.append('non-boolean Gerber parse result')
        margins=audit['copper_edge_margins_mm']
        if set(margins) != {'F_Cu.gbr','In1_Cu.gbr','In2_Cu.gbr','B_Cu.gbr'}:errors.append('four copper edge measurements required')
        ring=audit['min_annular_ring_mm']
        values.update(unrouted=report['bakeoff'][0]['unrouted_nets'],opens=len(independent['lvs_opens']),shorts=len(independent['lvs_shorts']),spacing=report['router_spacing']['real_count'],via_in_pad=len(independent['via_in_pad_violations']),gerber_failures=sum(flags.get(k) is not True for k in GERBER_LAYERS | set(flags)),annular_failures=audit['annular_ring_violations']+int(ring is None or ring<.1),silk_overlap_mm2=sum(audit['silk_to_mask_overlap_by_side_mm2'].values()) if 'silk_to_mask_overlap_by_side_mm2' in audit else audit['silk_to_mask_overlap_mm2'],edge_deficit_mm=max(0.,.5-min(margins.values())),rf_failures=len(report['rf_unresolved'])+sum(not r['passed'] for r in independent['rf_keepout']),mechanical_collisions=mech['collision_count'],unverified_envelopes=len(mech['unverified_envelopes']),ground_fill_deficit=max(0.,.85-float(report['gnd_pour_stats']['fill_ratio'])))
        if mech['collision_count'] != len(mech['collisions']):errors.append('mechanical collision count inconsistent')
        if mech['all_envelopes_verified'] != (not mech['unverified_envelopes']):errors.append('mechanical verification state inconsistent')
        expected_rf={k['refdes'] for k in report.get('keepouts',[]) if k.get('kind')=='rf'}
        for ref in expected_rf:
            layers=[k['layer'] for k in independent['rf_keepout'] if k['refdes']==ref]
            if sorted(layers)!=sorted(('F.Cu','In1.Cu','In2.Cu','B.Cu')):errors.append('incomplete four-layer RF audit: '+ref)
        for region in independent['rf_keepout']:
            if region['passed'] and (region['copper_mm2']>1e-8 or region['coverage_fraction']>1e-8):errors.append('RF pass contradicts copper evidence')
        # A stricter auditor may discover a new issue. A claimed pass can never
        # override the measured issue, even if a hand-edited summary says true.
        checks=dict(unrouted_zero=values['unrouted']==0,router_spacing_zero=values['spacing']==0,independent_lvs_opens_zero=values['opens']==0,independent_lvs_shorts_zero=values['shorts']==0,nonthermal_via_in_pad_zero=values['via_in_pad']==0,gerber_all_parsed=values['gerber_failures']==0,annular_ring_ge_010=values['annular_failures']==0,silk_overlap_zero=values['silk_overlap_mm2']==0,copper_edge_ge_050=values['edge_deficit_mm']<=1e-4,rf_all_four_layers_clear=values['rf_failures']==0,mechanical_zero_with_verified_envelopes=values['mechanical_collisions']==0 and values['unverified_envelopes']==0)
        for name, passed in checks.items():
            if gates.get(name) is True and not passed:errors.append('claimed gate contradicts audit: '+name)
        if report['hard_gates_passed'] != (bool(gates) and all(gates.values())):errors.append('overall gate result inconsistent')
        for key,value in values.items():
            if value is not None and (not isinstance(value,(float,int)) or isinstance(value,bool) or not math.isfinite(value) or value<0):errors.append('invalid metric: '+key)
    except (KeyError,TypeError,ValueError,IndexError) as exc:errors.append('incomplete audit: '+str(exc))
    derived = {}
    failed = {key for key, passed in gates.items() if passed is not True}
    width_claimed = TRACK_WIDTH_GATE in gates or 'track_widths' in published_audit
    if pcb is not None:
        track_widths = audit_trace_width_file(Path(pcb), MINIMUM_TRACK_WIDTH_MM)
        derived['track_widths'] = track_widths
        if track_widths['status'] != 'PASS':
            failed.add(TRACK_WIDTH_GATE)
        if track_widths['status'] == 'UNKNOWN':
            errors.append('minimum routed track width could not be verified')
        if width_claimed and (gates.get(TRACK_WIDTH_GATE) is not track_widths['passed']
                              or published_audit.get('track_widths') != track_widths):
            errors.append('reported track width gate or audit contradicts the serialized PCB')
    elif width_claimed:
        failed.add(TRACK_WIDTH_GATE)
        errors.append('serialized PCB required to verify reported track width evidence')
    drills_claimed = FABRICATION_DRILL_GATE in gates or 'fabrication_drills' in published_audit
    if verify_drills or drills_claimed:
        if pcb is None or spec is None:
            drills = dict(status='UNKNOWN', passed=False, error='serialized PCB and input spec required')
        else:
            board_path = Path(pcb)
            drills = audit_fabrication_drill_files(
                board_path, board_path.parent / FABRICATION_DRILL_ARTIFACTS['PTH'],
                board_path.parent / FABRICATION_DRILL_ARTIFACTS['NPTH'],
                y_flip_mm=spec.get('board_outline_mm', {}).get('height'),
            )
        derived['fabrication_drills'] = drills
        if drills['status'] != 'PASS':
            failed.add(FABRICATION_DRILL_GATE)
        if drills['status'] == 'UNKNOWN':
            errors.append('fabrication drill evidence could not be verified: ' + drills['error'])
        elif drills_claimed:
            measured_audit = {key: drills[key] for key in ('passed', 'groups', 'issues')}
            if gates.get(FABRICATION_DRILL_GATE) is not drills['passed'] or published_audit.get('fabrication_drills') != measured_audit:
                errors.append('reported fabrication drill evidence contradicts the serialized PCB or drill files')
    land_claimed = PLATED_LANDS_GATE in gates or 'fabrication_lands' in published_audit
    if verify_lands or land_claimed or require_land_report:
        if pcb is not None and spec is not None:
            try:
                height = float(spec['board_outline_mm']['height'])
            except (KeyError, TypeError, ValueError, OverflowError):
                height = math.nan
            path = Path(pcb)
            lands = audit_fabrication_lands(path, path.parent / 'gerbers', y_flip_mm=height)
            derived['fabrication_lands'] = lands
            if not lands['passed']:
                failed.add(PLATED_LANDS_GATE)
            if lands['issues']:
                errors.append('fabrication land evidence incomplete in the saved PCB and Gerbers')
            if land_claimed or require_land_report:
                try:
                    claimed = published_audit['fabrication_lands']
                    matches = (gates.get(PLATED_LANDS_GATE) is lands['passed']
                               and claimed['passed'] is lands['passed']
                               and not claimed['issues']
                               and _fabrication_land_evidence(claimed) == _fabrication_land_evidence(lands))
                except (KeyError, TypeError, ValueError, AttributeError):
                    matches = False
                if not matches:
                    errors.append('reported fabrication land gate or audit missing or inconsistent with the saved PCB and Gerbers')
        else:
            failed.add(PLATED_LANDS_GATE)
            errors.append('serialized PCB, Gerbers and specification required for fabrication land verification')
    if verify_npth_tracks:
        if pcb is None:
            npth = dict(status='UNKNOWN', required_mm=NPTH_CLEARANCE_MM, measured_min_mm=None,
                        holes=0, segments=0, violations=[], issues=['serialized PCB required'])
        else:
            npth = audit_npth_tracks_with_watch(Path(pcb), NPTH_CLEARANCE_MM, watch_thresholds_mm=NPTH_WATCH_TIERS_MM)
        not_applicable = _npth_is_not_applicable(npth)
        npth['policy'] = NPTH_CLEARANCE_POLICY
        npth['not_applicable'] = not_applicable
        npth['raw_overlap_count'] = sum(1 for v in npth['violations'] if v['clearance_mm'] <= 0.0)
        derived['npth_tracks'] = npth
        if npth['status'] == 'FAIL':
            failed.add(NPTH_TRACKS_GATE)
        elif npth['status'] == 'UNKNOWN' and not not_applicable:
            failed.add(NPTH_TRACKS_GATE)
            errors.append('NPTH-to-track clearance could not be verified: ' + '; '.join(npth['issues']))
    if pcb is None and spec is not None and ('nets' in spec or spec.get('components')):
        failed.add('terminal_inventory_matches')
        errors.append('serialized PCB required to verify declared terminals')
    if pcb is not None and spec is not None:
        from cloud_pcb.general_solver.compare_reference import _extract_metrics
        from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
        from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory, read_terminal_board
        try:
            board = read_terminal_board(pcb)
        except (OSError, ValueError) as exc:
            board = None
            derived['terminal_inventory'] = dict(status='UNKNOWN', passed=False, error=str(exc))
            failed.add('terminal_inventory_matches')
            errors.append('serialized PCB failed strict terminal reader: ' + str(exc))
        if board is not None and ('nets' in spec or spec.get('components')):
            inventory = audit_terminal_inventory(board, spec)
            derived['terminal_inventory'] = inventory
            if not inventory['passed']:
                failed.add('terminal_inventory_matches')
                errors.append('declared terminals could not be verified against the serialized PCB')
            else:
                from cloud_pcb.verify_gate.serialized_electrical import recheck_electrical
                claims = published_audit.get('independent_4layer')
                saved = recheck_electrical(board, claims if isinstance(claims, dict) else {})
                derived['serialized_electrical'] = saved
                if saved['status'] == 'UNKNOWN':
                    failed.add('serialized_electrical_verified')
                    errors.append('serialized electrical audit unavailable: ' + saved['error'])
                else:
                    for field, metric, gate in (
                        ('lvs_opens', 'opens', 'independent_lvs_opens_zero'),
                        ('lvs_shorts', 'shorts', 'independent_lvs_shorts_zero'),
                        ('via_in_pad_violations', 'via_in_pad', 'nonthermal_via_in_pad_zero'),
                    ):
                        values[metric] = len(saved[field])
                        if saved[field]:
                            failed.add(gate)
                        if field in saved['mismatches']:
                            errors.append('serialized PCB contradicts reported ' + field)
        if board is not None:
            measured=_extract_metrics(Path(pcb),'optimization candidate',spec=spec,independent_audit=False)
            values['cap_distance_mm']=measured['avg_decoupling_dist_mm']; values['wirelength_mm']=measured['total_wirelength_mm']
        if board is not None and spec.get('design_requirements', {}).get('differential_pairs'):
            derived['differential_paths'] = measure_differential_paths(board, spec)
    return dict(values=values, failed_gates=sorted(failed), hard_pass=not errors and bool(gates) and not failed,
                evidence_errors=errors, **derived)


def _compare_differential_paths(case, before, after, regressions, improvements, invalid, differential_unknown):
    """Require retained evidence and compare excess skew only beyond measurement bounds."""
    candidates = {(pair['pos_net'], pair['neg_net']): pair for pair in after.get('differential_paths', {}).get('pairs', [])}
    bypasses = {key for key, current in candidates.items() if current.get('reason_code') == TERMINAL_PAD_BYPASS}
    for key in sorted(bypasses):
        invalid.append(dict(case=case, pair=list(key), reason='terminal copper makes the nominal skew pass ambiguous'))
    for pair in before.get('differential_paths', {}).get('pairs', []):
        key = pair['pos_net'], pair['neg_net']
        if key in bypasses:
            continue
        current = candidates.get(key)
        if pair.get('reason_code') == TERMINAL_PAD_BYPASS:
            if current is None or current['status'] != 'PASS' or current['max_skew_mm'] != pair['max_skew_mm']:
                invalid.append(dict(case=case, pair=list(key), reason='known terminal copper bypass remains unresolved'))
            continue
        if pair['status'] == 'UNKNOWN':
            if current is None or current['max_skew_mm'] != pair['max_skew_mm']:
                invalid.append(dict(case=case, pair=list(key), reason='differential path evidence unavailable or changed'))
            elif current['status'] == 'UNKNOWN':
                old_sig = (pair.get('reason'), pair.get('reason_code'), pair.get('max_skew_mm'))
                new_sig = (current.get('reason'), current.get('reason_code'), current.get('max_skew_mm'))
                if old_sig == new_sig:
                    differential_unknown.append(dict(
                        case=case, pair=list(key), max_skew_mm=pair.get('max_skew_mm'),
                        reason=pair.get('reason'), reason_code=pair.get('reason_code'),
                    ))
                else:
                    invalid.append(dict(case=case, pair=list(key), reason='differential path UNKNOWN reason changed'))
            elif current['status'] == 'FAIL':
                regressions.append(dict(case=case, pair=list(key), metric='differential_skew_status', before='UNKNOWN', after='FAIL'))
            elif current['status'] == 'PASS':
                improvements.append(dict(case=case, pair=list(key), metric='differential_skew_status', before='UNKNOWN', after='PASS'))
            else:
                invalid.append(dict(case=case, pair=list(key), reason='differential path evidence has unexpected status'))
            continue
        if current is None or current['status'] == 'UNKNOWN' or current['max_skew_mm'] != pair['max_skew_mm']:
            invalid.append(dict(case=case, pair=list(key), reason='known differential path evidence unavailable or changed'))
            continue
        limit = pair['max_skew_mm']
        old = [max(0., bound - limit) for bound in pair['skew_interval_mm']]
        new = [max(0., bound - limit) for bound in current['skew_interval_mm']]
        change = dict(case=case, pair=list(key), metric='differential_skew_excess_mm', before=old, after=new)
        if (pair['status'] == 'PASS' and current['status'] == 'FAIL') or new[0] > old[1] + 1e-8:
            regressions.append(change)
        elif (pair['status'] == 'FAIL' and current['status'] == 'PASS') or old[0] > new[1] + 1e-8:
            improvements.append(change)


def _short_pairs(measurement):
    from cloud_pcb.verify_gate.gerber_drc import COPPER_LAYERS

    evidence = measurement.get('serialized_electrical')
    if not isinstance(evidence, dict) or evidence.get('status') not in ('PASS', 'FAIL'):
        return None
    rows = evidence.get('lvs_shorts')
    count = measurement['values'].get('shorts')
    if type(count) is not int or not isinstance(rows, list) or len(rows) != count:
        return None
    if rows and evidence['status'] == 'PASS':
        return None
    pairs = set()
    for row in rows:
        if not isinstance(row, dict) or row.get('layer') not in COPPER_LAYERS:
            return None
        a, b, area = row.get('net_a'), row.get('net_b'), row.get('overlap_mm2')
        if not all(isinstance(net, str) and net.strip() for net in (a, b)) or a == b:
            return None
        if type(area) not in (int, float) or not 0 < area < math.inf:
            return None
        pairs.add((row['layer'], *sorted((a, b))))
    # The audit unions each net's copper before intersecting pairs per layer.
    return pairs if len(pairs) == count else None


def _compare_short_pairs(case, before, after, regressions, invalid):
    if not any('serialized_electrical' in item for item in (before, after)):
        return
    old, new = _short_pairs(before), _short_pairs(after)
    if old is None or new is None:
        invalid.append(dict(case=case, reason='missing or inconsistent serialized short evidence'))
        return
    for layer, a, b in sorted(new - old):
        regressions.append(dict(case=case, metric='new_short_pair', layer=layer,
                                nets=[a, b], before=False, after=True))


def _open_components(measurement):
    evidence = measurement.get('serialized_electrical')
    if not isinstance(evidence, dict) or evidence.get('status') not in ('PASS', 'FAIL'):
        return None
    rows = evidence.get('lvs_opens')
    if not isinstance(rows, list) or len(rows) != measurement['values']['opens']:
        return None
    if rows and evidence['status'] == 'PASS':
        return None
    components = {}
    for row in rows:
        if not isinstance(row, dict):
            return None
        net, count = row.get('net'), row.get('components')
        if not isinstance(net, str) or not net.strip() or net in components or type(count) is not int or count < 2:
            return None
        components[net] = count
    return components


def _pad_groups(row):
    groups = row.get('pad_groups')
    if type(row.get('pad_count')) is not int or row['pad_count'] < 2:
        return None
    if not isinstance(groups, dict) or len(groups) != row['components']:
        return None
    if not all(isinstance(group, list) and group and
               all(isinstance(label, str) and label for label in group) for group in groups.values()):
        return None
    if sum(map(len, groups.values())) < row["pad_count"]:
        return None
    return sorted(tuple(sorted(group)) for group in groups.values())


def _check_pad_groups(case, net, before, after, regressions, invalid):
    """A repair may join old groups, but must not split one to close a different gap."""
    old, new = _pad_groups(before), _pad_groups(after)
    if (not old or not new or before.get('pad_count') != after.get('pad_count')
            or sorted(chain.from_iterable(old)) != sorted(chain.from_iterable(new))):
        invalid.append(dict(case=case, net=net, reason='incomplete or changed open-pad inventory'))
        return
    if old == new:
        return
    # Cancel identical groups first. Repeated pad labels are not unique identifiers.
    remaining = list((Counter(old) - Counter(new)).elements())
    available = [Counter(group) for group in (Counter(new) - Counter(old)).elements()]
    for group in sorted(remaining, key=len, reverse=True):
        counts = Counter(group)
        matches = [dest for dest in available if counts <= dest]
        if not matches:
            regressions.append(dict(case=case, net=net, metric='open_pad_group',
                                    before=list(group), after=[list(g) for g in new]))
            return
        if len(matches) > 1:
            invalid.append(dict(case=case, net=net, reason='ambiguous repeated pad assignment during merge'))
            return
        matches[0].subtract(counts)


def _compare_open_nets(case, before, after, regressions, invalid):
    # Preserve report-only comparisons for historical metrics without serialized boards.
    if not any('serialized_electrical' in item for item in (before, after)):
        return
    old, new = _open_components(before), _open_components(after)
    if old is None or new is None:
        invalid.append(dict(case=case, reason='missing or inconsistent serialized open-net evidence'))
        return
    old_rows, new_rows = ({r["net"]: r for r in item["serialized_electrical"]["lvs_opens"]}
                          for item in (before, after))
    for net, count in sorted(new.items()):
        previous = old.get(net, 1)
        if count > previous:
            regressions.append(dict(case=case, metric='open_net_components', net=net,
                                    before=previous, after=count))
        elif net in old:
            _check_pad_groups(case, net, old_rows[net], new_rows[net], regressions, invalid)


def _refill_tie_areas(entry):
    if not isinstance(entry, dict) or entry.get('status') != 'TIED':
        return {}
    totals = {}
    for tie in entry.get('ties', []):
        key = (tie['other_net'], tie['priority'])
        totals[key] = totals.get(key, 0.0) + float(tie['overlap_mm2'])
    return totals


def _compare_reference_pours(case, comparison, regressions, invalid, unknown, preexisting_ties):
    if comparison is None:
        invalid.append(dict(case=case, reason='saved reference copper comparison missing'))
        return
    candidate_issues = comparison.get('candidate_issues', [])
    if candidate_issues:
        invalid.append(dict(case=case, reason='candidate saved reference copper unavailable', details=candidate_issues))
    if comparison.get('issues'):
        unknown.append(dict(case=case, issues=comparison['issues']))
    for layer, row in comparison['layers'].items():
        prio = row.get('refill_priority')
        if isinstance(prio, dict):
            base_p, cand_p = prio.get('baseline') or {}, prio.get('candidate') or {}
            if cand_p.get('status') == 'UNKNOWN':
                base_issues = base_p.get('issues', [])
                cand_issues = cand_p.get('issues', [])
                if base_p.get('status') == 'UNKNOWN' and base_issues and sorted(cand_issues) == sorted(base_issues):
                    unknown.append(dict(case=case, layer=layer, refill_priority_status='UNKNOWN',
                                        baseline_issues=base_issues, candidate_issues=cand_issues))
                else:
                    invalid.append(dict(case=case, layer=layer, reason='candidate refill priority unknown',
                                        details=cand_issues))
            elif base_p.get('status') == 'UNKNOWN':
                unknown.append(dict(case=case, layer=layer, refill_priority_baseline_status='UNKNOWN',
                                    issues=base_p.get('issues', [])))
            if cand_p.get('status') == 'TIED':
                old_ties = _refill_tie_areas(base_p)
                for (other_net, level), area in sorted(_refill_tie_areas(cand_p).items()):
                    if (other_net, level) not in old_ties or area > old_ties[(other_net, level)] + 1e-8:
                        regressions.append(dict(
                            case=case, layer=layer, metric='refill_priority_overlap_mm2',
                            other_net=other_net, priority=level,
                            before=old_ties.get((other_net, level), 0.0), after=area,
                        ))
                    else:
                        preexisting_ties.append(dict(
                            case=case, layer=layer, other_net=other_net, priority=level,
                            baseline_overlap_mm2=old_ties[(other_net, level)], candidate_overlap_mm2=area,
                        ))
        measured = row.get('status') == 'MEASURED'
        previous = row.get('baseline_status', 'MEASURED' if measured else None)
        current = row.get('candidate_status', 'MEASURED' if measured else None)
        if not measured:
            unknown.append(dict(case=case, layer=layer, baseline_status=previous, candidate_status=current,
                                issues=row.get('issues', [])))
            historical_gap = (previous in ('UNKNOWN', 'MISSING') and current == 'MEASURED') or (
                previous == current == 'MISSING')
            if not historical_gap and not candidate_issues:
                invalid.append(dict(case=case, layer=layer, reason='saved reference copper comparison unavailable'))
            continue
        old, new, delta = (row.get(name) for name in ('baseline_area_mm2', 'candidate_area_mm2', 'change_mm2'))
        if (previous != 'MEASURED' or current != 'MEASURED'
                or not all(type(value) in (int, float) and -math.inf < value < math.inf for value in (old, new, delta))
                or min(old, new) < 0
                or abs(round(new - old - delta, AREA_PRECISION)) > 10 ** -AREA_PRECISION):
            invalid.append(dict(case=case, layer=layer, reason='invalid saved reference copper area measurement'))
            continue
        if round(delta, AREA_PRECISION) < 0:
            regressions.append(dict(case=case, layer=layer, metric='reference_copper_area_mm2', before=old, after=new,
                                    change_mm2=delta))


def _npth_violation_map(report):
    by_key = {}
    for row in report.get('violations', []):
        axis = tuple(sorted(tuple(float(v) for v in pt) for pt in row['drill_axis_mm']))
        key = (axis, row['layer'])
        gap = float(row['clearance_mm'])
        if key not in by_key or gap < by_key[key]:
            by_key[key] = gap
    return by_key


def _compare_npth_tracks(case, before, after, regressions, invalid):
    if 'npth_tracks' not in before and 'npth_tracks' not in after:
        return
    old_rep = before.get('npth_tracks')
    new_rep = after.get('npth_tracks')
    if new_rep is None:
        invalid.append(dict(case=case, reason='NPTH-to-track evidence missing from candidate'))
        return
    if new_rep.get('status') == 'UNKNOWN' and not _npth_is_not_applicable(new_rep):
        invalid.append(dict(case=case, reason='candidate NPTH-to-track evidence unavailable',
                            details=new_rep.get('issues', [])))
        return
    if old_rep is None:
        return
    if old_rep.get('status') == 'UNKNOWN' and not _npth_is_not_applicable(old_rep):
        invalid.append(dict(case=case, reason='baseline NPTH-to-track evidence unavailable',
                            details=old_rep.get('issues', [])))
        return
    old_map = _npth_violation_map(old_rep)
    new_map = _npth_violation_map(new_rep)
    required = new_rep.get('required_mm', NPTH_CLEARANCE_MM)
    for (axis, layer), new_gap in sorted(new_map.items()):
        old_gap = old_map.get((axis, layer))
        if old_gap is None:
            regressions.append(dict(
                case=case, metric='npth_track_violation', layer=layer,
                drill_axis_mm=[list(p) for p in axis], before=None, after=new_gap,
                required_mm=required, raw_overlap=new_gap <= 0.0,
            ))
        elif new_gap < old_gap - 1e-9:
            regressions.append(dict(
                case=case, metric='npth_track_clearance_mm', layer=layer,
                drill_axis_mm=[list(p) for p in axis], before=old_gap, after=new_gap,
                required_mm=required, raw_overlap=new_gap <= 0.0,
            ))


def compare_candidate(baseline, candidate, *, full_suite, tests_passed, reference_pours=None):
    """Per-case Pareto guard; aggregate gains cannot hide a board regression."""
    regressions=[]; improvements=[]; invalid=[]
    reference_unknown = []
    preexisting_ties = []
    differential_unknown = []
    for case, before in baseline.items():
        if case not in candidate:invalid.append(dict(case=case,reason='case not evaluated'));continue
        after=candidate[case]
        _compare_open_nets(case, before, after, regressions, invalid)
        _compare_short_pairs(case, before, after, regressions, invalid)
        _compare_npth_tracks(case, before, after, regressions, invalid)
        for stage,measurement in (('baseline',before),('candidate',after)):
            if measurement['evidence_errors']:invalid.append(dict(case=case,reason=stage+' evidence errors',details=measurement['evidence_errors']))
        if 'track_widths' in before and 'track_widths' not in after:
            invalid.append(dict(case=case, reason='minimum routed track width evidence missing from candidate'))
        if ('fabrication_drills' in before or 'fabrication_drills' in after) and after.get('fabrication_drills', {}).get('status') != 'PASS':
            invalid.append(dict(case=case, reason='independent fabrication drill evidence must pass for candidate'))
        if 'fabrication_lands' in before or 'fabrication_lands' in after:
            if after.get('fabrication_lands', {}).get('status') != 'PASS':
                invalid.append(dict(case=case, reason='candidate fabrication lands did not pass'))
        if reference_pours is not None:
            _compare_reference_pours(case, reference_pours.get(case), regressions, invalid, reference_unknown, preexisting_ties)
        for gate in set(before['failed_gates']) ^ set(after['failed_gates']):
            change=dict(case=case,metric=gate,before=gate not in before['failed_gates'],after=gate not in after['failed_gates'])
            (regressions if gate in after['failed_gates'] else improvements).append(change)
        # Shorter wire length or closer decoupling caps on an incomplete board
        # is not an optimization win; compare both only when connectivity is complete.
        complete_connectivity = all(
            v['values']['unrouted'] == 0 and v['values']['opens'] == 0 and v['values']['shorts'] == 0
            for v in (before, after)
        )
        names = list(HARD_METRICS) + ['ground_fill_deficit']
        if complete_connectivity:
            names.extend(('cap_distance_mm', 'wirelength_mm'))
        _compare_differential_paths(case, before, after, regressions, improvements, invalid, differential_unknown)
        for name in names:
            old,new=before['values'][name],after['values'][name]
            if old is None and new is None and name=='cap_distance_mm':continue
            if old is None or new is None:invalid.append(dict(case=case,reason='metric unavailable: '+name));continue
            if not math.isfinite(old) or not math.isfinite(new):invalid.append(dict(case=case,reason='nonfinite metric: '+name));continue
            if abs(new-old)<=1e-8:continue
            change=dict(case=case,metric=name,before=old,after=new)
            (regressions if new>old else improvements).append(change)
    if set(candidate)!=set(baseline):invalid.append(dict(reason='dataset coverage mismatch'))
    eligible=full_suite and tests_passed and not invalid and not regressions and bool(improvements)
    result = dict(eligible_for_baseline=eligible,hard_gates_passed=full_suite and tests_passed and bool(candidate) and all(c['hard_pass'] for c in candidate.values()),engineering_pass=None,engineering_acceptance='not_certified: endpoint SI, verified current/thermal limits and human wirelength comparison require separate evidence',regressions=regressions,improvements=improvements,invalid=invalid,full_suite=full_suite,tests_passed=tests_passed,policy='per-case Pareto with a mandatory candidate fabrication land pass; incomplete wire length and cap distance never rewarded; improvement is not engineering acceptance')
    if differential_unknown or any('differential_paths' in item for item in (*baseline.values(), *candidate.values())):
        result['differential_unknown'] = differential_unknown
    if reference_pours is not None:
        result['reference_copper_unknown'] = reference_unknown
        result['preexisting_refill_priority_ties'] = preexisting_ties
        result['policy'] += '; measured reference copper area must be retained independently on each layer and no new refill priority ties'
    return result


def triage(case, report, metrics, conflicts):
    items=[]
    def add(category,priority,kind,title,evidence):
        items.append(dict(id=hashlib.sha256(f'{case}:{category}'.encode()).hexdigest()[:12],case=case,category=category,priority=priority,kind=kind,title=title,evidence=evidence))
    if conflicts:add('input_constraints',0,'input_blocker','固定机械接口与制造规则冲突',conflicts)
    if metrics['evidence_errors']:add('evidence',0,'verification','审计证据不完整或互相矛盾',metrics['evidence_errors'])
    values=metrics['values']; independent=report.get('audit',{}).get('independent_4layer',{})
    for key,label in (('shorts','修复真实铜短路'),('spacing','修复路由间距违例'),('via_in_pad','移除非热焊盘内过孔'),('gerber_failures','修复实际 Gerber 导出'),('annular_failures','修复孔环'),('silk_overlap_mm2','修复双面丝印压焊盘')):
        if values[key]:add(key,0,'solver',label,dict(metric=key,value=values[key]))
    track_widths = metrics.get('track_widths', {})
    if track_widths.get('status') == 'FAIL':
        add('track_width', 0, 'solver', '修复导出铜层中低于下限的走线', track_widths)
    drills = metrics.get('fabrication_drills', {})
    if drills.get('status') == 'FAIL':
        add('fabrication_drills', 0, 'verification', '核对制板钻孔与实际板文件', drills)
    lands = metrics.get('fabrication_lands', {})
    if lands.get('status') == 'FAIL':
        add('fabrication_lands', 0, 'solver', '修复制板铜图中的镀通孔和过孔铜盘', lands.get('layers', {}))
    npth = metrics.get('npth_tracks', {})
    if npth.get('status') == 'FAIL':
        priority = 0 if npth.get('raw_overlap_count', 0) > 0 else 1
        add('npth_tracks', priority, 'solver', '修复非镀通孔到走线净空（internal_npth_mask_guard_default 0.25mm）', npth)
    if values['opens'] or values['unrouted']:add('connectivity',1,'solver','按独立 LVS 断开组诊断布线拥塞',dict(unrouted=values['unrouted'],opens=independent.get('lvs_opens',[]),routing_candidates=report.get('routing_candidates',[])))
    differential_pairs = metrics.get('differential_paths', {}).get('pairs', [])
    skew_failures = [pair for pair in differential_pairs if pair['status'] == 'FAIL']
    unknown_skew = [pair for pair in differential_pairs if pair['status'] == 'UNKNOWN']
    if skew_failures:
        add('differential_skew', 1, 'solver', '修复可测量的差分端到端几何长度差', skew_failures)
    if unknown_skew:
        add('differential_evidence', 2, 'verification', '定位差分端点及路径证据缺口', unknown_skew)
    if values['rf_failures']:add('rf',1,'input_and_solver','补齐天线几何证据并保证四层净空',dict(unresolved=report.get('rf_unresolved',[]),layers=independent.get('rf_keepout',[])))
    if values['mechanical_collisions'] or values['unverified_envelopes']:add('mechanical',1,'input_and_solver','处理装配碰撞并补齐有依据的外壳尺寸',independent.get('mechanical',{}))
    if values['cap_distance_mm'] is not None and values['cap_distance_mm']>4.5:add('decoupling',2,'solver','改进去耦优先级与供电脚局部摆位',dict(proxy_average_mm=values['cap_distance_mm'],target_mm=4.5,limitation='bulk caps may be included'))
    if values['ground_fill_deficit']:add('ground_reference',2,'solver','改善地参考完整性',dict(deficit=values['ground_fill_deficit'],target=.85))
    if not report.get('power_width_distribution_mm'):add('supply_evidence',2,'input_and_solver','检查是否缺少非地供电语义或电气需求',dict(non_ground_width_samples=0))
    return items


def write_review(directory, result):
    directory=Path(directory); decision=result.get('decision',{}); tasks=result['tasks']
    lines=['# PCB 优化轮次', '', f"状态：{result['status']}；可晋升基线：{decision.get('eligible_for_baseline',False)}；工程验收：未认证。", '', '改进假设：'+result.get('hypothesis','历史基线诊断'), '', '| Case | 未布通 | LVS 开/短 | 真实间距 | 地填充 | 电容距离代理 mm |', '| --- | --- | --- | --- | --- | --- |']
    for case,data in result['measurements'].items():
        v=data['values'];fill=None if v['ground_fill_deficit'] is None else max(0,.85-v['ground_fill_deficit'])
        # Preserve the actual fill; the deficit saturates above the 85% target.
        fill=result.get('case_details',{}).get(case,{}).get('ground_fill_ratio',fill)
        lines.append(f"| {case} | {v['unrouted']} | {v['opens']}/{v['shorts']} | {v['spacing']} | {fill:.2%} | {v['cap_distance_mm']} |" if fill is not None else f"| {case} | 证据缺失 | — | — | — | — |")
    lines += ['', '## 本轮比较', '', '```json', json.dumps(decision,ensure_ascii=False,indent=2), '```', '', '## 下一步任务', '']
    for task in sorted(tasks,key=lambda t:(t['priority'],t['case'],t['category'])):lines.append(f"- P{task['priority']} `{task['case']}` [{task['kind']}] {task['title']}（证据 ID `{task['id']}`）")
    lines += ['', '所有已解封案例只能用于回归。该流程不读取参考 PCB，不自动修改源代码、输入约束或 DRC 门槛。差分网级铜长差不是端到端时延证明。', '']
    (directory/'review.md').write_text('\n'.join(lines))
    esc=html.escape
    rows=[]
    for case,data in result['measurements'].items():
        v=data['values'];rows.append('<tr>'+''.join('<td>'+esc(str(x))+'</td>' for x in (case,v['unrouted'],f"{v['opens']}/{v['shorts']}",v['spacing'],v['cap_distance_mm'],data['failed_gates']))+'</tr>')
    todo=''.join(f'<li data-case="{esc(t["case"])}">P{t["priority"]} · {esc(t["case"])} · {esc(t["title"])}</li>' for t in sorted(tasks,key=lambda t:(t['priority'],t['case'])))
    options=''.join(f'<option>{esc(c)}</option>' for c in result['measurements'])
    document='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>PCB 优化记录</title><style>body{max-width:1300px;margin:32px auto;background:#101820;color:#edf2f5;font:15px system-ui}td,th{padding:12px;border-bottom:1px solid #345}table{border-collapse:collapse}a{color:#7dd3fc}li{padding:8px}</style>'
    document+=f'<h1>PCB 优化证据</h1><p>{esc(result["status"])} · 基线候选 {decision.get("eligible_for_baseline",False)} · 工程验收 未认证</p><p>{esc(result.get("hypothesis","历史基线诊断"))}</p><a href="review.md">完整比较</a> · <a href="result.json">原始 JSON</a><table><tr><th>Case</th><th>未布通</th><th>LVS 开/短</th><th>真实间距</th><th>电容距离代理 mm</th><th>失败门禁</th></tr>{"".join(rows)}</table><h2>下一步任务</h2><select id="case"><option value="">全部案例</option>{options}</select><ul>{todo}</ul><script>document.querySelector("#case").onchange=e=>document.querySelectorAll("li[data-case]").forEach(li=>li.hidden=!!e.target.value&&li.dataset.case!==e.target.value)</script></html>'
    (directory/'review.html').write_text(document)
