"""Independent optimization guardrails, not snapshots of solver implementation."""
import copy
import fcntl
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from cloud_pcb.general_solver.electrical import derive_electrical_requirements,voltage_label
from cloud_pcb.general_solver.optimization import GERBER_LAYERS,REQUIRED_GATES,TRACK_WIDTH_GATE,compare_candidate,input_conflicts,report_metrics,digest
from scripts import optimize_pcb as workflow


@pytest.mark.parametrize("recorded_status", ["complete", "incomplete", "invalidated"])
def test_latest_round_reports_missing_evidence_without_changing_baseline(tmp_path, monkeypatch, recorded_status):
    monkeypatch.setattr(workflow, "ROOT", tmp_path)
    root = tmp_path / "artifacts/optimization"
    run = root / "round"
    run.mkdir(parents=True)
    pytest_log = run / "pytest.log"
    pytest_log.write_text("example recorded evidence")
    manifest = run / "manifest.json"
    manifest.write_text(json.dumps({
        "status": recorded_status, "cases": [],
        "evidence": {str(pytest_log.relative_to(tmp_path)): digest(pytest_log)},
    }))
    pointer = {"directory": str(run.relative_to(tmp_path)), "manifest_sha256": digest(manifest), "promoted": False}
    (root / "last_run.json").write_text(json.dumps(pointer))
    assert workflow.latest_round_status()["integrity"] == "verified"
    if recorded_status != "complete":
        with pytest.raises(ValueError, match="finalized eligible record"):
            workflow.verify_manifest({"manifest": str(manifest.relative_to(tmp_path)), "sha256": pointer["manifest_sha256"]})
    pytest_log.unlink()
    status = workflow.latest_round_status()
    assert status["recorded_status"] == recorded_status
    assert status["integrity"] == "unverified"
    assert "pytest.log" in status["error"]


@pytest.mark.parametrize(('lock_state', 'activity'), [
    ('idle', 'abandoned'), ('held', 'possibly_active'), ('missing', 'unknown'),
])
def test_unfinalized_attempts_observe_writer_lock_and_recorded_cases(tmp_path, monkeypatch, lock_state, activity):
    monkeypatch.setattr(workflow, 'ROOT', tmp_path)
    root = tmp_path / 'artifacts/optimization'
    run = root / 'runs/interrupted'
    partial = run / 'case3'
    partial.mkdir(parents=True)
    (partial / 'routed.kicad_pcb').write_text('partial board')
    manifest = run / 'manifest.json'
    manifest.write_text(json.dumps({
        'status': 'running', 'started_at': '2026-11-28T04:35:53+00:00',
        'variant': 'dense-escape-repair', 'cases': [
            {'id': 'case1', 'status': 'complete'}, {'id': 'case2', 'status': 'failed'},
        ],
    }))
    finalized = root / 'runs/finalized'
    finalized.mkdir()
    (finalized / 'manifest.json').write_text(json.dumps({'status': 'incomplete', 'cases': []}))

    lock = root / '.run.lock'
    if lock_state == 'missing':
        attempts = workflow.unfinalized_attempts()
        assert not lock.exists()
    else:
        lock.write_text('lock file contents')
        with lock.open('rb') as handle:
            if lock_state == 'held':
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            attempts = workflow.unfinalized_attempts()
        assert lock.read_text() == 'lock file contents'

    assert attempts == [{
        'directory': str(run.relative_to(tmp_path)), 'recorded_status': 'running',
        'activity': activity, 'started_at': '2026-11-28T04:35:53+00:00',
        'variant': 'dense-escape-repair', 'complete_cases': ['case1'], 'failed_cases': ['case2'],
    }]
    assert json.loads(manifest.read_text())['status'] == 'running'
    assert (partial / 'routed.kicad_pcb').read_text() == 'partial board'


def test_status_reports_unfinalized_attempts_separately_from_last_round(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(workflow, 'ROOT', tmp_path)
    monkeypatch.setattr(workflow, 'STATE', tmp_path / 'state.json')
    monkeypatch.setenv('PCB_STUDIO_ROOT', str(tmp_path))
    monkeypatch.setattr(workflow.sys, 'argv', ['optimize_pcb', 'status'])
    monkeypatch.setattr(workflow, 'read_suite', lambda _: {'baseline': {}})
    monkeypatch.setattr(workflow, 'diagnose', lambda *_: {
        'status': 'baseline_diagnosed', 'measurements': {}, 'tasks': [],
    })
    root = tmp_path / 'artifacts/optimization'
    finalized = root / 'runs/finalized'
    finalized.mkdir(parents=True)
    manifest = finalized / 'manifest.json'
    manifest.write_text(json.dumps({'status': 'incomplete', 'cases': []}))
    pointer = root / 'last_run.json'
    previous = {'directory': str(finalized.relative_to(tmp_path)),
                'manifest_sha256': digest(manifest), 'promoted': False}
    pointer.write_text(json.dumps(previous))
    unreadable = root / 'runs/unreadable'
    unreadable.mkdir()
    (unreadable / 'manifest.json').write_text('{')

    assert workflow.main() == 0
    result = json.loads((root / 'status/result.json').read_text())
    summary = json.loads(capsys.readouterr().out)
    assert result['last_round'] == summary['last_round']
    assert result['last_round']['recorded_status'] == 'incomplete'
    assert result['unfinalized_attempts'] == summary['unfinalized_attempts']
    attempt, = result['unfinalized_attempts']
    assert attempt['directory'] == str(unreadable.relative_to(tmp_path))
    assert attempt['activity'] == 'unknown' and attempt['error']
    assert json.loads(pointer.read_text()) == previous


def supply_spec():
    return dict(board_outline_mm=dict(width=20,height=20,origin_x=100,origin_y=50),components=[dict(refdes='arbitrary',pads=[dict(num='1',net='opaque',pin_type='power_in',pin_function='AVDD10',x_rel_mm=0,y_rel_mm=0,w_mm=.6,h_mm=.2,shape='rect',type='smd',layers=['F.Cu'])])],nets={'opaque':[['arbitrary','1']],'/domain/1V2_aux':[]},design_requirements=dict(power_rails=[],differential_pairs=[]),edge_connectors=[])


@pytest.mark.parametrize('label,voltage',[('/domain/1V2_aux',1.2),('+2.5V',2.5),('-12V',-12),('clock_12V',None),('3V3CLK',None),('VREF',None)])
def test_voltage_labels_are_lexical_not_substring_matches(label,voltage):
    assert voltage_label(label)==voltage


def test_supply_derivation_preserves_explicit_constraints_and_input():
    original=supply_spec();original['design_requirements']['power_rails']=[dict(net='opaque',current_a=.24,min_trace_width_mm=.7)]
    before=copy.deepcopy(original);derived,decisions=derive_electrical_requirements(original)
    assert original==before
    assert derived['design_requirements']['power_rails'][0]==before['design_requirements']['power_rails'][0]
    assert [r['net'] for r in decisions]==['/domain/1V2_aux']
    assert decisions[0]['nominal_v']==1.2 and not decisions[0]['current_verified']
    assert 'current_a' not in decisions[0]


def test_supply_inference_survives_arbitrary_net_and_reference_renaming():
    a=supply_spec();a['nets'].pop('/domain/1V2_aux');b=copy.deepcopy(a)
    b['components'][0]['refdes']='new_id';b['components'][0]['pads'][0]['net']='random_label';b['nets']={'random_label':[['new_id','1']]}
    ra=derive_electrical_requirements(a)[1];rb=derive_electrical_requirements(b)[1]
    assert len(ra)==len(rb)==1
    assert ra[0]['evidence'][0]['kind']==rb[0]['evidence'][0]['kind']=='typed_supply_pin'


def test_reference_ground_switch_and_explicit_bus_are_not_supply_trunks():
    s=supply_spec();s['nets'].pop('/domain/1V2_aux')
    for function in ('GND','VSS','VREF','VSW','BIAS','123'):
        s['components'][0]['pads'][0]['pin_function']=function
        assert not derive_electrical_requirements(s)[1]
    s['components'][0]['pads'][0]['pin_function']='AVDD10'
    s['design_requirements']['differential_pairs']=[dict(pos_net='opaque',neg_net='other')]
    assert not derive_electrical_requirements(s)[1]


def report(unrouted=0,opens=0,unknown=0):
    independent=dict(lvs_opens=[dict(net=f'n{i}',components=2) for i in range(opens)],lvs_shorts=[],via_in_pad_violations=[],rf_keepout=[],mechanical=dict(collision_count=0,collisions=[],unverified_envelopes=[str(i) for i in range(unknown)],all_envelopes_verified=unknown==0,passed=unknown==0))
    gates={name:True for name in REQUIRED_GATES};gates['unrouted_zero']=unrouted==0;gates['independent_lvs_opens_zero']=opens==0;gates['mechanical_zero_with_verified_envelopes']=unknown==0
    return dict(audit=dict(independent_4layer=independent,pygerber_by_layer={k:True for k in GERBER_LAYERS},min_annular_ring_mm=.125,annular_ring_violations=0,silk_to_mask_overlap_mm2=0,copper_edge_margins_mm={k:.5 for k in ('F_Cu.gbr','In1_Cu.gbr','In2_Cu.gbr','B_Cu.gbr')}),bakeoff=[dict(unrouted_nets=unrouted)],router_spacing=dict(real_count=0),rf_unresolved=[],gnd_pour_stats=dict(fill_ratio=.9),hard_gates=gates,hard_gates_passed=all(gates.values()),keepouts=[])


def measurement(**kwargs):
    metrics=report_metrics(report(**kwargs));assert not metrics['evidence_errors']
    metrics['values'].update(cap_distance_mm=3.,wirelength_mm=100.)
    return metrics


def reference_zone(width):
    return (
        '(net 1 "GND") (zone (net 1) (net_name "GND") (layer "F.Cu") '
        f'(filled_polygon (layer "F.Cu") (pts (xy 0 0) (xy {width} 0) (xy {width} 1) (xy 0 1))))'
    )


def reference_board(width=2):
    return f'(kicad_pcb (version 20240108) (generator pcbnew) {reference_zone(width)})'


def reference_layer(before, after, change):
    return dict(status='MEASURED', baseline_area_mm2=before, candidate_area_mm2=after, change_mm2=change)


def test_reference_copper_loss_cannot_be_compensated_by_other_layers_or_shorter_routing():
    before, after = measurement(), measurement()
    after['values']['wirelength_mm'] = 98
    comparison = {'layers': {'F.Cu': reference_layer(18, 17.5, -.5), 'In1.Cu': reference_layer(8, 10, 2)}}
    decision = compare_candidate({'case': before}, {'case': after}, full_suite=True, tests_passed=True,
                                 reference_pours={'case': comparison})
    assert not decision['eligible_for_baseline']
    assert decision['regressions'] == [dict(case='case', layer='F.Cu', metric='reference_copper_area_mm2',
                                            before=18, after=17.5, change_mm2=-.5)]
    assert [row['metric'] for row in decision['improvements']] == ['wirelength_mm']


@pytest.mark.parametrize(('candidate_status', 'baseline_status', 'blocked'), [
    ('UNKNOWN', 'MEASURED', True), ('MISSING', 'MEASURED', True),
    ('UNKNOWN', 'UNKNOWN', True), ('MISSING', 'UNKNOWN', True),
    ('MEASURED', 'UNKNOWN', False), ('MEASURED', 'MEASURED', True),
    ('MEASURED', 'MISSING', False), ('MISSING', 'MISSING', False),
    ('MEASURED', None, True), ('MEASURED', 'CORRUPT', True),
])
def test_reference_copper_unknown_retains_source_provenance(candidate_status, baseline_status, blocked):
    before, after = measurement(), measurement()
    after['values']['wirelength_mm'] = 98
    layer = dict(status='UNKNOWN', baseline_status=baseline_status, candidate_status=candidate_status,
                 issues=['Example evidence unavailable'])
    decision = compare_candidate({'case': before}, {'case': after}, full_suite=True, tests_passed=True,
                                 reference_pours={'case': {'layers': {'In2.Cu': layer}}})
    assert decision['eligible_for_baseline'] is not blocked
    assert bool(decision['invalid']) is blocked
    assert decision['reference_copper_unknown'] == [
        dict(case='case', layer='In2.Cu', baseline_status=baseline_status, candidate_status=candidate_status,
             issues=['Example evidence unavailable'])
    ]
    assert not decision['regressions']


@pytest.mark.parametrize(('delta', 'invalid'), [(float('nan'), True), (float('inf'), True),
                                                (True, True), (1, True), (-.0000004, False), (-.000001, False)])
def test_reference_copper_uses_finite_area_and_published_precision(delta, invalid):
    observed = measurement()
    comparison = {'layers': {'F.Cu': reference_layer(18, 18, delta), 'In1.Cu': reference_layer(8, 10, 2)}}
    decision = compare_candidate({'case': observed}, {'case': observed}, full_suite=True, tests_passed=True,
                                 reference_pours={'case': comparison})
    assert bool(decision['invalid']) is invalid
    assert bool(decision['regressions']) is (delta == -.000001)
    assert not decision['improvements'] and not decision['eligible_for_baseline']


def write_candidate_cam(directory, generator, *, two_layers=False):
    inner = '' if two_layers else '(1 "In1.Cu" signal) (2 "In2.Cu" signal)'
    (directory / 'routed.kicad_pcb').write_text(
        f'(kicad_pcb (version 20211014) (generator "{generator}") '
        f'(layers (0 "F.Cu" signal) {inner} (31 "B.Cu" signal)) {reference_zone(2)} '
        '(via (at 2 3) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 0)))')
    gerbers = directory / 'gerbers'
    gerbers.mkdir()
    (directory / 'assembly.html').write_text('<html></html>')
    for name in GERBER_LAYERS | {'PTH.drl', 'NPTH.drl'}:
        (gerbers / name).write_text('fixture fabrication output')
    for name in ('F_Cu', 'In1_Cu', 'In2_Cu', 'B_Cu'):
        (gerbers / (name + '.gbr')).write_text(
            '%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.6*%\nD10*\nX200000Y1700000D03*\nM02*\n')


def measure_candidate_cam(_report, pcb, spec, *, require_land_report):
    from cloud_pcb.verify_gate.fabrication_lands import audit_fabrication_lands
    assert require_land_report
    audit = audit_fabrication_lands(pcb, pcb.parent / 'gerbers', y_flip_mm=spec['board_outline_mm']['height'])
    assert audit['passed'], audit
    return dict(measurement(), fabrication_lands=audit)


def test_an_aggregate_gain_cannot_hide_a_new_open_on_another_board():
    before={'a':measurement(opens=5,unrouted=5),'b':measurement()}
    after={'a':measurement(),'b':measurement(opens=1,unrouted=1)}
    decision=compare_candidate(before,after,full_suite=True,tests_passed=True)
    assert decision['improvements'] and decision['regressions'] and not decision['eligible_for_baseline']
    assert any(r['case']=='b' and r['metric']=='opens' for r in decision['regressions'])


def measurement_with_open_nets(*nets):
    published = report(opens=len(nets), unrouted=len(nets))
    published['audit']['independent_4layer']['lvs_opens'] = [dict(net=net, components=2) for net in nets]
    metrics = report_metrics(published)
    assert not metrics['evidence_errors']
    metrics['values'].update(cap_distance_mm=3., wirelength_mm=100.)
    return metrics


@pytest.mark.parametrize('baseline_nets', [('rail',), ('rail', 'clock')])
def test_new_lvs_open_net_blocks_equal_or_lower_open_count(baseline_nets):
    before = measurement_with_open_nets(*baseline_nets)
    after = measurement_with_open_nets('data')
    after['values']['cap_distance_mm'] = 2.
    decision = compare_candidate({'case': before}, {'case': after}, full_suite=True, tests_passed=True)
    assert not decision['eligible_for_baseline'] and not decision['invalid']
    assert decision['regressions'] == [dict(case='case', metric='lvs_open_net', net='data', before=False, after=True)]


def test_closing_an_open_lvs_net_keeps_the_existing_count_improvement():
    before = measurement_with_open_nets('rail', 'data')
    after = measurement_with_open_nets('rail')
    assert before['lvs_open_nets'] == ['data', 'rail']
    decision = compare_candidate({'case': before}, {'case': after}, full_suite=True, tests_passed=True)
    assert decision['eligible_for_baseline'] and not decision['regressions']
    assert dict(case='case', metric='opens', before=2, after=1) in decision['improvements']


@pytest.mark.parametrize('rows', [None, 'data', ['data'], [{}], [{'net': True}], [{'net': ' '}],
                                  [{'net': 'a'}, {'net': 'a'}]])
def test_report_only_rejects_invalid_independent_lvs_open_identities(rows):
    published = report(opens=1)
    published['audit']['independent_4layer']['lvs_opens'] = rows
    metrics = report_metrics(published)
    assert 'lvs_open_nets' not in metrics
    assert metrics['evidence_errors'] and not metrics['hard_pass']


def test_lvs_open_identity_missing_or_inconsistent_evidence_blocks_promotion():
    before, after = measurement_with_open_nets('rail'), measurement()
    assert after.pop('lvs_open_nets') == []
    decision = compare_candidate({'case': before}, {'case': after}, full_suite=True, tests_passed=True)
    assert not decision['eligible_for_baseline']
    assert decision['invalid'][0]['reason'].startswith('candidate LVS open net evidence')

    after['lvs_open_nets'] = ['data']
    decision = compare_candidate({'case': before}, {'case': after}, full_suite=True, tests_passed=True)
    assert not decision['eligible_for_baseline']
    assert 'match the audited open count' in decision['invalid'][0]['details']


def test_legacy_lvs_summaries_can_be_compared_but_cannot_supply_strict_round_evidence():
    before, after = measurement_with_open_nets('rail'), measurement()
    for metrics in (before, after):
        metrics.pop('lvs_open_nets')
    candidates = {'case': before}, {'case': after}
    decision = compare_candidate(*candidates, full_suite=True, tests_passed=True)
    assert decision['eligible_for_baseline']
    strict = compare_candidate(*candidates, full_suite=True, tests_passed=True, require_lvs_open_nets=True)
    assert not strict['eligible_for_baseline']
    assert len(strict['invalid']) == 2


def test_shortening_an_incomplete_board_never_earns_promotion():
    a=measurement(opens=1,unrouted=1);b=copy.deepcopy(a);b['values']['wirelength_mm']=1.
    d=compare_candidate({'x':a},{'x':b},full_suite=True,tests_passed=True)
    assert not d['improvements'] and not d['eligible_for_baseline']


def test_complete_suite_tests_and_meaningful_gain_required_for_promotion():
    a=measurement(opens=1,unrouted=1);b=measurement();b['values']['wirelength_mm']=200
    for full,tests in ((False,True),(True,False)):
        assert not compare_candidate({'x':a},{'x':b},full_suite=full,tests_passed=tests)['eligible_for_baseline']
    d=compare_candidate({'x':a},{'x':b},full_suite=True,tests_passed=True)
    assert d['eligible_for_baseline'] and d['hard_gates_passed']
    assert d['engineering_pass'] is None # SI/PI and human comparison are not certified here.


def test_regressing_qor_or_omitting_a_case_blocks_promotion():
    a=measurement();b=copy.deepcopy(a);b['values']['cap_distance_mm']=9.
    assert not compare_candidate({'x':a},{'x':b},full_suite=True,tests_passed=True)['eligible_for_baseline']
    assert compare_candidate({'x':a,'y':a},{'x':a},full_suite=False,tests_passed=True)['invalid']


def test_serialized_trace_width_blocks_false_promotion(tmp_path):
    from kiutils.board import Board
    from kiutils.items.brditems import Segment
    from kiutils.items.common import Net, Position

    pcb = tmp_path / 'measure.kicad_pcb'
    board = Board(version='20240108', generator='pcbnew')
    board.nets.append(Net(number=1, name='rail'))
    track = Segment(start=Position(X=2, Y=2), end=Position(X=3, Y=2), width=.100, layer='F.Cu', net=1,
                    tstamp='12345678-1234-4321-1234-123456789abc')
    board.traceItems.append(track)
    board.to_file(str(pcb))
    before = report_metrics(report(unrouted=1, opens=1), pcb)
    assert before['track_widths']['status'] == 'PASS'

    track.width = .0136
    board.to_file(str(pcb))
    after = report_metrics(report(), pcb)
    assert after['track_widths']['observed_min_width_mm'] == .0136
    assert not after['hard_pass']
    decision = compare_candidate({'x': before}, {'x': after}, full_suite=True, tests_passed=True)
    assert decision['improvements'] and not decision['eligible_for_baseline']
    assert TRACK_WIDTH_GATE in {item['metric'] for item in decision['regressions']}

    published = report()
    published['hard_gates'][TRACK_WIDTH_GATE] = False
    published['hard_gates_passed'] = False
    published['audit']['track_widths'] = json.loads(json.dumps(after['track_widths']))
    assert not report_metrics(published, pcb)['evidence_errors']

    fabricated = report()
    fabricated['hard_gates'][TRACK_WIDTH_GATE] = True
    fabricated['audit']['track_widths'] = dict(before['track_widths'], required_min_width_mm=.01)
    checked = report_metrics(fabricated, pcb)
    assert not checked['hard_pass'] and TRACK_WIDTH_GATE in checked['failed_gates']
    assert checked['track_widths']['required_min_width_mm'] == .100
    assert any('contradicts' in issue for issue in checked['evidence_errors'])

    absent_board = report_metrics(fabricated)
    assert not absent_board['hard_pass']
    assert TRACK_WIDTH_GATE in absent_board['failed_gates']
    assert any('serialized PCB required' in issue for issue in absent_board['evidence_errors'])

    missing = report_metrics(report(), tmp_path / 'missing.kicad_pcb')
    assert missing['track_widths']['status'] == 'UNKNOWN' and missing['evidence_errors']
    unverified = report_metrics(fabricated, tmp_path / 'missing.kicad_pcb')
    assert unverified['track_widths']['status'] == 'UNKNOWN' and not unverified['hard_pass']
    omitted = compare_candidate({'x': before}, {'x': report_metrics(report())}, full_suite=True, tests_passed=True)
    assert any('track width evidence missing' in item['reason'] for item in omitted['invalid'])


def test_fabrication_land_evidence_controls_promotion(tmp_path, monkeypatch):
    from cloud_pcb.general_solver import optimization
    from cloud_pcb.verify_gate.fabrication_lands import PLATED_LANDS_GATE
    from kiutils.board import Board
    from kiutils.items.brditems import Segment
    from kiutils.items.common import Position

    pcb = tmp_path / 'routed.kicad_pcb'
    board = Board.create_new()
    board.traceItems.append(Segment(start=Position(X=2, Y=2), end=Position(X=3, Y=2),
                                    width=.2, layer='F.Cu', net=0,
                                    tstamp='12345678-1234-4321-1234-123456789abc'))
    board.to_file(str(pcb))
    spec = {'board_outline_mm': {'height': 20}, 'components': []}
    copper = str(tmp_path / 'gerbers' / 'In1_Cu.gbr')
    current = dict(status='FAIL', passed=False, y_flip_mm=20, sha256={str(pcb): 'board', copper: 'old'},
                   layers={'In1.Cu': {'expected_count': 1, 'matched_count': 0}}, issues=[])

    def audit_saved_artifacts(board, gerbers, *, y_flip_mm):
        assert board == pcb and gerbers == tmp_path / 'gerbers' and y_flip_mm == 20
        return copy.deepcopy(current)

    monkeypatch.setattr(optimization, 'audit_fabrication_lands', audit_saved_artifacts)
    before = report_metrics(report(opens=1, unrouted=1), pcb, spec)
    assert PLATED_LANDS_GATE in before['failed_gates'] and not before['evidence_errors']

    published = report()
    published['hard_gates'][PLATED_LANDS_GATE] = False
    published['hard_gates_passed'] = False
    published['audit']['fabrication_lands'] = copy.deepcopy(current)
    after = report_metrics(published, pcb, spec, require_land_report=True)
    assert not after['evidence_errors']
    blocked = compare_candidate({'board': before}, {'board': after}, full_suite=True, tests_passed=True)
    assert blocked['improvements'] and not blocked['eligible_for_baseline']

    current.update(status='PASS', passed=True, layers={'In1.Cu': {'expected_count': 1, 'matched_count': 1}})
    current['sha256'][copper] = 'corrected'
    published['audit']['fabrication_lands'] = copy.deepcopy(current)
    published['audit']['fabrication_lands']['sha256'] = {
        '/original/' + Path(path).name: value for path, value in current['sha256'].items()
    }
    published['hard_gates'][PLATED_LANDS_GATE] = published['hard_gates_passed'] = True
    after = report_metrics(published, pcb, spec, require_land_report=True)
    assert after['hard_pass']
    corrected = compare_candidate({'board': before}, {'board': after}, full_suite=True, tests_passed=True)
    assert corrected['eligible_for_baseline']
    assert PLATED_LANDS_GATE in {item['metric'] for item in corrected['improvements']}
    assert report_metrics(report(), pcb, spec, require_land_report=True)['evidence_errors']

    current['sha256'][copper] = 'different-bytes'
    assert report_metrics(published, pcb, spec, require_land_report=True)['evidence_errors']
    current.update(status='UNKNOWN', passed=False, issues=[{'reason': 'missing file'}])
    unavailable = report_metrics(published, pcb, spec, require_land_report=True)
    assert PLATED_LANDS_GATE in unavailable['failed_gates'] and not unavailable['hard_pass']
    assert any('incomplete' in error for error in unavailable['evidence_errors'])


def test_saved_terminal_mismatch_blocks_promotion_even_when_lvs_claims_zero_opens(tmp_path, monkeypatch):
    from cloud_pcb.general_solver import optimization

    path = tmp_path / 'routed.kicad_pcb'
    path.write_text('''(kicad_pcb (version 20211014) (generator pcbnew)
      (layers (0 "F.Cu" signal) (31 "B.Cu" signal)) (net 1 "SIG") (net 2 "ALT")
      (footprint "Terminal" (layer "F.Cu") (at 2 2) (property "Reference" "U1")
        (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 2 "ALT")))
      (segment (start 2 2) (end 3 2) (width 0.2) (layer "F.Cu") (net 2)))''')
    spec = {'board_outline_mm': {'height': 20},
            'components': [{'refdes': 'U1', 'pads': [dict(num='1', net='SIG',
                                                         x_rel_mm=0, y_rel_mm=0, w_mm=1, h_mm=1)]}],
            'nets': {'SIG': [['U1', '1']]}}
    monkeypatch.setattr(optimization, 'audit_fabrication_lands', lambda *a, **k: {'status': 'PASS', 'passed': True, 'issues': []})
    mismatched = report_metrics(report(), path, spec)
    assert mismatched['values']['opens'] == 0
    assert mismatched['terminal_nets']['status'] == 'FAIL'
    assert not mismatched['hard_pass']

    spec['components'][0]['pads'][0]['net'] = 'ALT'
    spec['nets'] = {'ALT': [['U1', '1']]}
    before = report_metrics(report(opens=1), path, spec)
    after = report_metrics(report(), path, spec)
    assert after['terminal_nets']['status'] == 'PASS' and after['hard_pass']
    control = compare_candidate({'board': before}, {'board': after}, full_suite=True, tests_passed=True)
    assert control['eligible_for_baseline']
    decision = compare_candidate({'board': before}, {'board': mismatched}, full_suite=True, tests_passed=True)
    assert not decision['eligible_for_baseline']
    assert decision['invalid'][0]['reason'] == 'candidate evidence errors'


def differential_measurement(status, interval=None, **kwargs):
    result = measurement(**kwargs)
    pair = dict(pos_net='test+', neg_net='test-', max_skew_mm=.2, status=status)
    if interval is not None:
        pair['skew_interval_mm'] = interval
    result['differential_paths'] = {'pairs': [pair]}
    return result


def test_measured_skew_regression_blocks_promotion_even_after_an_open_closes():
    before = differential_measurement('FAIL', [1.01, 1.03], opens=1, unrouted=1)
    after = differential_measurement('FAIL', [23.42, 23.44])
    decision = compare_candidate({'board': before}, {'board': after}, full_suite=True, tests_passed=True)
    assert not decision['eligible_for_baseline'] and decision['improvements']
    assert decision['regressions'][0]['metric'] == 'differential_skew_excess_mm'
    assert decision['regressions'][0]['pair'] == ['test+', 'test-']


def test_losing_previously_measured_path_evidence_invalidates_the_comparison():
    before = differential_measurement('PASS', [.12, .13])
    after = differential_measurement('UNKNOWN')
    decision = compare_candidate({'board': before}, {'board': after}, full_suite=True, tests_passed=True)
    assert not decision['eligible_for_baseline'] and not decision['regressions']
    assert decision['invalid'][0]['pair'] == ['test+', 'test-']


def test_compare_skew_accounts_for_alignment_interval_and_respects_limit():
    before = differential_measurement('FAIL', [.605, .607])
    after = differential_measurement('FAIL', [.606, .608])
    overlap = compare_candidate({'board': before}, {'board': after}, full_suite=True, tests_passed=True)
    assert not overlap['regressions'] and not overlap['improvements']
    passing = differential_measurement('PASS', [.1, .102])
    improved = compare_candidate({'board': before}, {'board': passing}, full_suite=True, tests_passed=True)
    assert improved['eligible_for_baseline']
    assert improved['improvements'][0]['metric'] == 'differential_skew_excess_mm'


def test_missing_evidence_and_fabricated_passes_fail_closed():
    missing=report_metrics({'hard_gates':{},'hard_gates_passed':True})
    assert missing['evidence_errors'] and not missing['hard_pass']
    r=report();del r['audit']['pygerber_by_layer']['B_Paste.gbr']
    m=report_metrics(r)
    assert m['values']['gerber_failures']==1 and m['evidence_errors'] and not m['hard_pass']
    r=report(unknown=2);r['hard_gates']['mechanical_zero_with_verified_envelopes']=True;r['hard_gates_passed']=True
    assert report_metrics(r)['evidence_errors']


def test_rf_audit_requires_all_four_layers_and_actual_zero_copper():
    r=report();r['keepouts']=[dict(kind='rf',refdes='radio')]
    r['audit']['independent_4layer']['rf_keepout']=[dict(refdes='radio',layer='F.Cu',copper_mm2=0,coverage_fraction=0,passed=True)]
    assert report_metrics(r)['evidence_errors']
    r['audit']['independent_4layer']['rf_keepout'][0]['copper_mm2']=1.
    assert any('contradicts' in e for e in report_metrics(r)['evidence_errors'])


def test_fixed_interface_conflict_accounts_for_rotation_and_board_origin():
    s=supply_spec();s['components'][0]['pads'][0].update(x_rel_mm=2)
    s['edge_connectors']=[dict(refdes='arbitrary',x_mm=100.8,y_mm=60,angle_deg=90)]
    assert input_conflicts(s)==[]
    s['edge_connectors'][0]['x_mm']=100.3
    conflicts=input_conflicts(s)
    assert len(conflicts)==1 and abs(conflicts[0]['actual_mm']-.2)<1e-6
    assert s['edge_connectors'][0]['x_mm']==100.3 # Never silently move a mating interface.


def test_exposed_holdout_and_input_hash_changes_are_rejected(tmp_path,monkeypatch):
    monkeypatch.setattr(workflow,'ROOT',tmp_path)
    spec=tmp_path/'input.json';spec.write_text('{}');exposure=tmp_path/'seal.json';exposure.write_text(json.dumps(dict(status='unsealed')))
    c=dict(id='sample',split='sealed_holdout',spec='input.json',spec_sha256=digest(spec),exposure_manifest='seal.json');suite=tmp_path/'suite.json'
    suite.write_text(json.dumps(dict(schema_version=1,cases=[c])))
    with pytest.raises(ValueError,match='exposed'):workflow.read_suite(suite)
    c['split']='regression';suite.write_text(json.dumps(dict(schema_version=1,cases=[c])));assert workflow.read_suite(suite)
    spec.write_text('{"changed":true}')
    with pytest.raises(ValueError,match='input hash'):workflow.read_suite(suite)


def test_historical_artifact_changes_and_added_files_are_detected(tmp_path,monkeypatch):
    monkeypatch.setattr(workflow,'ROOT',tmp_path)
    out=tmp_path/'frozen';out.mkdir();artifact=out/'board';artifact.write_text('evidence')
    m=dict(status='frozen',cases=[dict(status='complete',outdir='frozen',artifacts={'frozen/board':digest(artifact)})]);path=tmp_path/'manifest.json';path.write_text(json.dumps(m));pointer=dict(manifest='manifest.json',sha256=digest(path))
    assert workflow.verify_manifest(pointer)
    extra=out/'unexpected';extra.write_text('new')
    with pytest.raises(ValueError,match='file set'):workflow.verify_manifest(pointer)
    extra.unlink();artifact.write_text('tampered')
    with pytest.raises(ValueError,match='artifact changed'):workflow.verify_manifest(pointer)


def test_source_change_invalidates_a_round(monkeypatch):
    monkeypatch.setattr(workflow,'source_snapshot',lambda _:dict(code='new'))
    with pytest.raises(RuntimeError,match='source or suite changed'):workflow.assert_unchanged(dict(code='old'),Path('unused'))


def test_timeout_terminates_the_managed_process_group(tmp_path):
    start=time.monotonic()
    code=workflow.sourced_process(['bash','-c','sleep 30'],tmp_path/'timeout.log',.2)
    assert code==124 and time.monotonic()-start<4


def test_failing_tests_prevent_solver_start_and_baseline_promotion(tmp_path,monkeypatch):
    monkeypatch.setattr(workflow,'ROOT',tmp_path);monkeypatch.setattr(workflow,'STATE',tmp_path/'state.json')
    source=tmp_path/'source.py';source.write_text('test fixture');spec=tmp_path/'input.json';spec.write_text('{}');suite_path=tmp_path/'suite.json';suite_path.write_text('{}')
    pointer=dict(format='test',manifest='old',sha256='fixed');suite=dict(baseline=pointer,cases=[dict(id='board',split='regression',spec='input.json',spec_sha256=digest(spec))])
    monkeypatch.setattr(workflow,'read_suite',lambda _:suite);monkeypatch.setattr(workflow,'source_snapshot',lambda _:dict({'source.py':digest(source)}));monkeypatch.setattr(workflow,'verify_manifest',lambda _:dict(status='frozen'))
    monkeypatch.setattr(workflow,'baseline_measurements',lambda *_:({'board':measurement()},{},{}))
    commands=[]
    def failed_tests(argv,log,timeout):commands.append(argv);Path(log).write_text('1 failed in 0.01s');return 1
    monkeypatch.setattr(workflow,'sourced_process',failed_tests)
    args=SimpleNamespace(suite=suite_path,cases='all',label='guard-test',hypothesis='test guard',case_timeout=1,variant='stable')
    assert workflow.run_round(args)==1 and len(commands)==1 and commands[0][2]=='pytest'
    assert not workflow.STATE.exists()
    manifests=list((tmp_path/'artifacts/optimization/runs').glob('*/manifest.json'));assert len(manifests)==1
    manifest=json.loads(manifests[0].read_text());assert manifest['status']=='invalidated' and not manifest['decision']['eligible_for_baseline']


@pytest.mark.parametrize('variant', [
    'stable', 'dense-escape-repair', 'local-output-preroute', 'primary-route-budget', 'primary-and-micro-route-budget',
])
def test_route_budget_variant_records_and_forwards_solver_flags(tmp_path, monkeypatch, variant):
    from cloud_pcb.layout_route import freerouting_runtime

    monkeypatch.setattr(workflow, 'ROOT', tmp_path)
    monkeypatch.setattr(workflow, 'STATE', tmp_path / 'state.json')
    monkeypatch.setenv('PCB_STUDIO_ROOT', str(tmp_path))
    spec = tmp_path / 'input.json'
    spec.write_text('{}')
    baseline_manifest = tmp_path / 'base.json'
    baseline_manifest.write_text(json.dumps({'status': 'frozen', 'cases': []}))
    pointer = {'manifest': baseline_manifest.name, 'sha256': digest(baseline_manifest)}
    suite = tmp_path / 'suite.json'
    suite.write_text(json.dumps({'schema_version': 1, 'baseline': pointer, 'cases': [
        {'id': 'board', 'split': 'regression', 'spec': spec.name, 'spec_sha256': digest(spec)},
    ]}))
    code = {spec.name: digest(spec)}
    provenance = {'version': 'test JVM'}
    monkeypatch.setattr(workflow, 'source_snapshot', lambda _: code)
    monkeypatch.setattr(workflow, 'baseline_measurements', lambda *_: ({'board': measurement()}, {}, {}))
    monkeypatch.setattr(freerouting_runtime, 'resolve_freerouting_jvm', lambda _: SimpleNamespace(provenance=provenance))
    monkeypatch.setattr(workflow.sys, 'argv', [
        'optimize_pcb', '--suite', str(suite), 'run', '--label', 'verify-budget', '--variant', variant,
        '--hypothesis', 'root optimizer timeout',
    ])

    commands = []

    def run_child(command, log, timeout):
        commands.append((command, timeout))
        log.write_text('1 passed in 0.01s' if command[2] == 'pytest' else 'test stops before routing')
        return 0 if command[2] == 'pytest' else 1

    monkeypatch.setattr(workflow, 'sourced_process', run_child)
    assert workflow.main() == 1
    assert len(commands) == 2
    solver, case_timeout = commands[1]
    assert solver[:3] == ['python', '-m', 'cloud_pcb.general_solver.run_blind']
    dense = variant != 'stable'
    for flag in ('--freerouting-jvm', '--direct-repair', '--placement-recovery', '--dense-escape-repair'):
        assert (flag in solver) == dense
    assert ('--extended-primary-optimizer-budget' in solver) == (variant in ('primary-route-budget', 'primary-and-micro-route-budget'))
    assert ('--extended-micro-escape-budget' in solver) == (variant == 'primary-and-micro-route-budget')
    assert ('--local-output-preroute' in solver) == (variant == 'local-output-preroute')
    assert case_timeout == 900

    round_root = tmp_path / 'artifacts/optimization/runs'
    manifest_path, = round_root.glob('*/manifest.json')
    manifest = json.loads(manifest_path.read_text())
    experiment = dict(code=code, variant=variant, case_timeout_s=900, inputs={'board': digest(spec)})
    if dense:
        experiment['freerouting_runtime'] = provenance
    assert manifest['variant'] == variant
    assert manifest['experiment_key'] == workflow.digest_bytes(experiment)
    assert manifest['status'] == 'incomplete'


@pytest.mark.parametrize(('mutation', 'error'), [
    ('before_solver', 'copied blind input hash changed'),
    ('after_solver', 'copied blind input hash changed'),
    ('remove_input', 'candidate integrity check failed'),
    ('change_board', 'candidate integrity check failed'),
    ('change_archive', 'candidate integrity check failed'),
    ('board_before_checkpoint', 'candidate copper changed'),
    ('gerber_before_checkpoint', 'candidate copper changed'),
    ('two_layer_board', 'all four copper Gerbers'),
    ('audit_other_directory', 'all four copper Gerbers'),
    ('drill_before_checkpoint', 'solver output bytes or file set changed'),
    (None, None),
])
def test_round_checks_copied_input_and_final_evidence_before_promotion(tmp_path, monkeypatch, mutation, error):
    monkeypatch.setattr(workflow, 'ROOT', tmp_path)
    monkeypatch.setattr(workflow, 'STATE', tmp_path / 'state.json')
    source = tmp_path / 'source.py'
    source.write_text('test fixture')
    spec = tmp_path / 'spec.json'
    spec.write_text(json.dumps(supply_spec()))
    old_manifest = tmp_path / 'old_manifest.json'
    old_manifest.write_text(json.dumps(dict(status='frozen', cases=[])))
    old_pointer = dict(format='optimization_round', manifest=old_manifest.name, sha256=digest(old_manifest))
    old_state = dict(active_baseline=old_pointer, history=[])
    workflow.STATE.write_text(json.dumps(old_state))
    suite = tmp_path / 'suite.json'
    suite.write_text(json.dumps(dict(schema_version=1, baseline=old_pointer, cases=[
        dict(id='board', split='regression', spec=spec.name, spec_sha256=digest(spec)),
    ])))
    monkeypatch.setattr(workflow, 'source_snapshot', lambda _: {source.name: digest(source)})
    monkeypatch.setattr(workflow, 'baseline_measurements', lambda *_: (
        {'board': measurement(opens=1, unrouted=1)}, {}, {'board': {'artifact_directory': 'frozen'}}))
    def measure_then_mutate(report, pcb, spec, *, require_land_report):
        if mutation == 'audit_other_directory':
            other = tmp_path / 'other'
            other.mkdir()
            write_candidate_cam(other, 'candidate')
            pcb = other / pcb.name
        metrics = measure_candidate_cam(report, pcb, spec, require_land_report=require_land_report)
        if mutation == 'board_before_checkpoint':
            pcb.write_bytes(pcb.read_bytes() + b'\n')
        if mutation == 'gerber_before_checkpoint':
            inner = pcb.parent / 'gerbers/In1_Cu.gbr'
            inner.write_text(inner.read_text().replace('D03*', 'D02*'))
        if mutation == 'drill_before_checkpoint':
            (pcb.parent / 'gerbers/PTH.drl').write_text('changed drill output')
        return metrics

    monkeypatch.setattr(workflow, 'report_metrics', measure_then_mutate)
    audited = []

    def inspect_browser(directory):
        audited.append(directory.name)
        return {'passed': True}

    monkeypatch.setattr(workflow, 'inspect_browser', inspect_browser)

    commands = []

    def run_child(argv, log, _timeout):
        commands.append(argv[2])
        log.write_text('1 passed in 0.01s')
        if argv[2] != 'pytest':
            copied = Path(argv[argv.index('--spec') + 1])
            assert copied.read_bytes() == spec.read_bytes()
            if mutation == 'after_solver':
                copied.write_text('{}')
            (log.parent / 'blind_run_report.json').write_text(json.dumps(report()))
            write_candidate_cam(log.parent, 'candidate', two_layers=mutation == 'two_layer_board')
        return 0

    monkeypatch.setattr(workflow, 'sourced_process', run_child)
    if mutation == 'before_solver':
        write_bytes = Path.write_bytes

        def corrupt_copy(path, content):
            return write_bytes(path, b'{}' if path.parent.name == 'inputs' else content)

        monkeypatch.setattr(Path, 'write_bytes', corrupt_copy)

    write_review = workflow.write_review

    def change_final_evidence(directory, result):
        write_review(directory, result)
        if result['status'] == 'complete':
            if mutation == 'remove_input':
                (directory / 'inputs/board.json').unlink()
            elif mutation == 'change_board':
                (directory / 'board/routed.kicad_pcb').write_text('changed after case hashing')
            elif mutation == 'change_archive':
                (directory / 'source.tar.gz').write_text('changed after source freeze')

    monkeypatch.setattr(workflow, 'write_review', change_final_evidence)
    args = SimpleNamespace(suite=suite, cases='all', label='integrity-test', hypothesis='check candidate evidence', case_timeout=1, variant='stable')
    assert workflow.run_round(args) == int(error is not None)
    expected_commands = ['pytest'] if mutation == 'before_solver' else ['pytest', 'cloud_pcb.general_solver.run_blind']
    assert commands == expected_commands
    assert audited == ([] if mutation in ('before_solver', 'after_solver') else ['board'])

    last_run = json.loads((tmp_path / 'artifacts/optimization/last_run.json').read_text())
    directory = tmp_path / last_run['directory']
    path = directory / 'manifest.json'
    manifest = json.loads(path.read_text())
    state = json.loads(workflow.STATE.read_text())
    assert last_run['manifest_sha256'] == digest(path)
    assert manifest['inputs'][f"{last_run['directory']}/inputs/board.json"] == digest(spec)
    assert last_run['promoted'] is (error is None)
    if mutation in ('board_before_checkpoint', 'gerber_before_checkpoint', 'two_layer_board',
                    'audit_other_directory', 'drill_before_checkpoint'):
        assert state == old_state
        assert manifest['status'] == 'incomplete' and not manifest['decision']['eligible_for_baseline']
        entry, = manifest['cases']
        assert entry['status'] == 'failed' and error in entry['error']
        assert not json.loads((directory / 'result.json').read_text())['measurements']
    elif error:
        assert state == old_state
        assert manifest['status'] == 'invalidated'
        assert not manifest['decision']['eligible_for_baseline']
        assert error in manifest['decision']['reason']
        assert workflow.latest_round_status()['integrity'] == 'unverified'
    else:
        assert state['active_baseline']['sha256'] == digest(path)
        assert state['history'][0]['previous'] == old_pointer
        assert workflow.verify_manifest(state['active_baseline']) == manifest
        evidence = json.loads((directory / 'board/metrics.json').read_text())['fabrication_lands']
        inventory = manifest['cases'][0]['artifacts']
        assert evidence['status'] == 'PASS' and len(evidence['sha256']) == 5
        for name, sha in evidence['sha256'].items():
            assert inventory[str(Path(name).relative_to(tmp_path))] == sha
        comparison = directory / 'board/reference_pour_comparison.json'
        measured = json.loads(comparison.read_text())
        details = json.loads((directory / 'result.json').read_text())['case_details']['board']
        summary = details['reference_pour_comparison']
        assert summary['status'] == measured['status'] == 'UNKNOWN'
        assert summary['issues'] == measured['issues']
        assert summary['layers']['F.Cu']['candidate_status'] == 'MEASURED'
        assert summary['layers']['F.Cu']['baseline_status'] == 'UNKNOWN'
        assert summary['file'] == str(comparison.relative_to(tmp_path))
        assert manifest['cases'][0]['artifacts'][str(comparison.relative_to(tmp_path))] == digest(comparison)


@pytest.fixture
def resume_round(tmp_path, monkeypatch):
    monkeypatch.setattr(workflow, 'ROOT', tmp_path)
    monkeypatch.setattr(workflow, 'STATE', tmp_path / 'state.json')
    source = tmp_path / 'source.py'
    source.write_text('frozen source')
    spec = tmp_path / 'spec.json'
    spec.write_text(json.dumps(supply_spec()))
    suite = tmp_path / 'suite.json'
    previous = tmp_path / 'old_manifest.json'
    previous.write_text(json.dumps({'status': 'frozen', 'cases': []}))
    baseline = {'format': 'optimization_round', 'manifest': previous.name, 'sha256': digest(previous)}
    selected = {case: digest(spec) for case in ('case1', 'case3')}
    suite.write_text(json.dumps({'schema_version': 1, 'baseline': baseline, 'cases': [
        {'id': case, 'split': 'regression', 'spec': spec.name, 'spec_sha256': sha}
        for case, sha in selected.items()
    ]}))
    monkeypatch.setattr(workflow, 'source_snapshot', lambda _: {source.name: digest(source), suite.name: digest(suite)})
    details = {case: {'artifact_directory': 'baseline'} for case in selected}
    monkeypatch.setattr(workflow, 'baseline_measurements', lambda *_: (
        {case: measurement(opens=1, unrouted=1) for case in selected}, {}, details,
    ))
    monkeypatch.setattr(workflow, 'report_metrics', measure_candidate_cam)
    audits = []

    def inspect(out):
        audits.append(out.name)
        (out / 'assembly_browser_report.json').write_text('{"passed": true, "new": true}')
        return {'passed': True}

    monkeypatch.setattr(workflow, 'inspect_browser', inspect)
    commands = []

    def run_child(argv, log, _timeout):
        commands.append((argv[2], log.parent.name))
        log.write_text('1 passed in 0.01s')
        if argv[2] != 'pytest':
            (log.parent / 'blind_run_report.json').write_text(json.dumps(report()))
            write_candidate_cam(log.parent, 'fresh board')
        return 0

    monkeypatch.setattr(workflow, 'sourced_process', run_child)
    donor = tmp_path / 'artifacts/optimization/runs/interrupted'
    inputs = donor / 'inputs'
    inputs.mkdir(parents=True)
    saved_input = inputs / 'case1.json'
    saved_input.write_bytes(spec.read_bytes())
    complete = donor / 'case1'
    complete.mkdir()
    write_candidate_cam(complete, 'checked donor board')
    files = {
        'blind_run_report.json': json.dumps(report()),
        'solver.log': 'donor solver log', 'assembly.html': '<html></html>',
        'assembly_browser_report.json': '{"passed": true}', 'metrics.json': '{}',
        'reference_pour_comparison.json': '{}', 'nested/router.log': 'nested provenance',
    }
    for name, contents in files.items():
        path = complete / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
    partial = donor / 'case3'
    partial.mkdir()
    (partial / 'routed.kicad_pcb').write_text('uncheckpointed board')
    archive = donor / 'source.tar.gz'
    archive.write_bytes(b'frozen example archive')
    pytest_log = donor / 'pytest.log'
    pytest_log.write_text('previous tests passed')
    code = workflow.source_snapshot(suite)
    experiment = {'code': code, 'variant': 'stable', 'inputs': selected, 'case_timeout_s': 1}
    manifest = donor / 'manifest.json'
    manifest.write_text(json.dumps({
        'schema_version': 1, 'status': 'running', 'baseline': baseline, 'code': code,
        'variant': 'stable', 'experiment_key': workflow.digest_bytes(experiment),
        'selected_inputs': selected, 'case_timeout_s': 1, 'source_archive_sha256': digest(archive),
        'tests': {'passed': True, 'returncode': 0, 'sha256': digest(pytest_log)},
        'inputs': {str(saved_input.relative_to(tmp_path)): selected['case1']},
        'cases': [{'id': 'case1', 'status': 'complete', 'spec_sha256': selected['case1'],
                   'outdir': str(complete.relative_to(tmp_path)),
                   'artifacts': {str(path.relative_to(tmp_path)): digest(path)
                                 for path in complete.rglob('*') if path.is_file()}}],
        **workflow.round_runtime(),
    }))
    args = SimpleNamespace(suite=suite, cases='all', label='resumed', hypothesis='same experiment',
                           case_timeout=1, variant='stable', resume_from=donor)
    return SimpleNamespace(donor=donor, manifest=manifest, complete=complete, saved_input=saved_input,
                           source=source, args=args, commands=commands, audits=audits)


def test_round_blocks_loss_of_saved_copper_on_a_reused_board(tmp_path, resume_round):
    baseline = tmp_path / 'baseline'
    baseline.mkdir()
    (baseline / 'routed.kicad_pcb').write_text(reference_board(width=3))
    assert workflow.run_round(resume_round.args) == 0
    pointer = json.loads((resume_round.donor.parent.parent / 'last_run.json').read_text())
    manifest = json.loads((tmp_path / pointer['directory'] / 'manifest.json').read_text())
    losses = [row for row in manifest['decision']['regressions'] if row['metric'] == 'reference_copper_area_mm2']
    assert [(row['case'], row['layer'], row['change_mm2']) for row in losses] == [('case1', 'F.Cu', -1.), ('case3', 'F.Cu', -1.)]
    assert not pointer['promoted']


@pytest.mark.parametrize('status', ['running', 'incomplete'])
def test_resume_copies_complete_cases_and_reaudits_all(tmp_path, resume_round, status):
    attempt = resume_round
    donor_manifest = json.loads(attempt.manifest.read_text())
    donor_manifest['status'] = status
    attempt.manifest.write_text(json.dumps(donor_manifest))
    donor_files = {path: digest(path) for path in attempt.donor.rglob('*') if path.is_file()}
    assert workflow.run_round(attempt.args) == 0
    pointer = json.loads((attempt.donor.parent.parent / 'last_run.json').read_text())
    new = tmp_path / pointer['directory']
    assert new != attempt.donor and pointer['promoted'] is True
    assert attempt.commands == [('pytest', new.name), ('cloud_pcb.general_solver.run_blind', 'case3')]
    assert attempt.audits == ['case1', 'case3']
    assert (new / 'case1/solver.log').read_text() == 'donor solver log'
    assert (new / 'case1/nested/router.log').read_text() == 'nested provenance'
    assert (new / 'case1/routed.kicad_pcb').read_bytes() == (attempt.complete / 'routed.kicad_pcb').read_bytes()
    assert '(generator "fresh board")' in (new / 'case3/routed.kicad_pcb').read_text()
    assert (new / 'case1/routed.kicad_pcb').stat().st_ino != (attempt.complete / 'routed.kicad_pcb').stat().st_ino
    result = json.loads((new / 'result.json').read_text())
    manifest = workflow.verify_manifest(json.loads(workflow.STATE.read_text())['active_baseline'])
    assert manifest['resumed_from'] == result['resumed_from'] == {
        'directory': str(attempt.donor.relative_to(tmp_path)), 'manifest_sha256': digest(attempt.manifest),
    }
    assert manifest['cases'][0]['reused_from'] == result['case_details']['case1']['reused_from']
    assert 'reused_from' not in manifest['cases'][1]
    assert {path: digest(path) for path in attempt.donor.rglob('*') if path.is_file()} == donor_files


def test_resume_rechecks_artifact_bytes_after_pytest(tmp_path, monkeypatch, resume_round):
    attempt = resume_round
    run_child = workflow.sourced_process

    def mutate_checkpoint_after_tests(argv, log, timeout):
        rc = run_child(argv, log, timeout)
        if argv[2] == 'pytest':
            (attempt.complete / 'routed.kicad_pcb').write_text('changed after donor preflight')
        return rc

    monkeypatch.setattr(workflow, 'sourced_process', mutate_checkpoint_after_tests)
    assert workflow.run_round(attempt.args) == 1
    pointer = json.loads((attempt.donor.parent.parent / 'last_run.json').read_text())
    new_directory = tmp_path / pointer['directory']
    result = json.loads((new_directory / 'result.json').read_text())
    assert not pointer['promoted'] and result['status'] == 'incomplete'
    assert 'resume donor case artifact hash changed' in result['failures'][0]['error']
    assert attempt.audits == ['case3']


def interrupt_before_review(attempt, monkeypatch, phase):
    write_json = workflow.atomic_json
    inspect = workflow.inspect_browser
    previous_runs = set(attempt.donor.parent.iterdir())

    def interrupt(path, record):
        if (path.name == 'manifest.json' and record.get('cases')
                and record['cases'][-1]['status'] == workflow.PENDING_REVIEW):
            if phase == 'torn':
                path.with_suffix('.json.tmp').write_text('{"cases": [')
            elif phase != 'unwritten':
                write_json(path, record)
                if phase == 'mid_review':
                    return
            raise KeyboardInterrupt
        write_json(path, record)

    def inspect_and_interrupt(case):
        if phase == 'mid_review' and case.name == 'case3':
            (case / 'assembly_top.png').write_bytes(b'partial')
            (case / 'metrics.json.tmp').write_bytes(b'partial')
            raise KeyboardInterrupt
        return inspect(case)

    with monkeypatch.context() as patch:
        patch.setattr(workflow, 'atomic_json', interrupt)
        patch.setattr(workflow, 'inspect_browser', inspect_and_interrupt)
        with pytest.raises(KeyboardInterrupt):
            workflow.run_round(attempt.args)
    donor, = set(attempt.donor.parent.iterdir()) - previous_runs
    attempt.args.resume_from = donor
    attempt.commands.clear()
    attempt.audits.clear()
    return donor


@pytest.mark.parametrize('phase', ['before_review', 'mid_review', 'unwritten', 'torn'])
def test_resume_recovers_only_atomically_checkpointed_solver_output(resume_round, monkeypatch, phase):
    attempt = resume_round
    donor = interrupt_before_review(attempt, monkeypatch, phase)
    manifest = json.loads((donor / 'manifest.json').read_text())
    certified = phase in ('before_review', 'mid_review')
    assert [row['id'] for row in manifest['cases']] == (['case1', 'case3'] if certified else ['case1'])
    if certified:
        row = manifest['cases'][-1]
        assert row['status'] == workflow.PENDING_REVIEW and row['solver_returncode'] == 0
        assert not any(Path(name).name == 'metrics.json' for name in row['artifacts'])
    old_contents = {path: digest(path) for path in donor.rglob('*') if path.is_file()}
    assert workflow.run_round(attempt.args) == 0
    assert [cmd for cmd, _ in attempt.commands] == (['pytest'] if certified else ['pytest', 'cloud_pcb.general_solver.run_blind'])
    assert attempt.audits == ['case1', 'case3']
    final = workflow.verify_manifest(json.loads(workflow.STATE.read_text())['active_baseline'])
    case = final['cases'][-1]
    assert case['status'] == 'complete' and ('reused_from' in case) is certified
    assert {path: digest(path) for path in donor.rglob('*') if path.is_file()} == old_contents
    new = workflow.ROOT / case['outdir']
    assert json.loads((new / 'metrics.json').read_text())['fabrication_lands']['passed']
    assert not (new / 'assembly_top.png').exists() and not (new / 'metrics.json.tmp').exists()


def test_torn_first_case_checkpoint_reruns_all_workers(resume_round, monkeypatch):
    attempt = resume_round
    attempt.args.resume_from = None
    donor = interrupt_before_review(attempt, monkeypatch, 'torn')
    data = json.loads((donor / 'manifest.json').read_text())
    assert data['tests']['passed'] and not data['cases']
    assert (donor / 'case1/blind_run_report.json').is_file()
    assert workflow.run_round(attempt.args) == 0
    assert [case for cmd, case in attempt.commands if cmd != 'pytest'] == ['case1', 'case3']


def test_second_interruption_retains_original_solver_exit_provenance(resume_round, monkeypatch):
    attempt = resume_round
    first = interrupt_before_review(attempt, monkeypatch, 'before_review')
    second = interrupt_before_review(attempt, monkeypatch, 'mid_review')
    data = json.loads((second / 'manifest.json').read_text())
    assert data['resumed_from']['manifest_sha256'] == digest(first / 'manifest.json')
    row = data['cases'][-1]
    assert row['reused_from'] == str((first / 'case3').relative_to(workflow.ROOT))
    assert row['solver_returncode'] == 0 and row['status'] == workflow.PENDING_REVIEW
    assert workflow.run_round(attempt.args) == 0
    assert [cmd for cmd, _ in attempt.commands] == ['pytest']
    assert attempt.audits == ['case1', 'case3']


@pytest.mark.parametrize(('change', 'reason'), [
    ('mutate', 'artifact hash changed'), ('remove', 'artifact file set changed'),
    ('extra_nested', 'artifact file set changed'), ('link', 'linked artifact'),
    ('returncode', 'successful solver exit'),
])
def test_pending_receipt_rejects_unverified_output(resume_round, monkeypatch, change, reason):
    attempt = resume_round
    donor = interrupt_before_review(attempt, monkeypatch, 'before_review')
    drills = donor / 'case3/gerbers/PTH.drl'
    if change == 'mutate':
        drills.write_text('changed')
    elif change == 'remove':
        drills.unlink()
    elif change == 'extra_nested':
        (drills.parent / 'metrics.json').write_text('unexpected raw file')
    elif change == 'link':
        drills.with_name('extra-link').symlink_to(drills)
    else:
        path = donor / 'manifest.json'
        data = json.loads(path.read_text())
        data['cases'][-1]['solver_returncode'] = False
        path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=reason):
        workflow.run_round(attempt.args)
    assert not attempt.commands and not attempt.audits


def test_pending_raw_change_between_preflight_and_copy_blocks_resume(resume_round, monkeypatch):
    attempt = resume_round
    donor = interrupt_before_review(attempt, monkeypatch, 'before_review')
    run_child = workflow.sourced_process

    def change_after_preflight(argv, log, timeout):
        rc = run_child(argv, log, timeout)
        if argv[2] == 'pytest':
            (donor / 'case3/assembly.html').write_text('changed after validation')
        return rc

    monkeypatch.setattr(workflow, 'sourced_process', change_after_preflight)
    assert workflow.run_round(attempt.args) == 1
    assert attempt.audits == ['case1']
    pointer = json.loads((donor.parent.parent / 'last_run.json').read_text())
    assert not pointer['promoted']
    failed = json.loads((workflow.ROOT / pointer['directory'] / 'manifest.json').read_text())['cases'][-1]
    assert failed['status'] == 'failed' and 'artifact hash changed' in failed['error']


@pytest.mark.parametrize(('drift', 'error'), [
    (None, None),
    ('during_review', 'raw solver checkpoint differs'),
    ('after_review', 'artifact hash changed'),
    ('missing_report', 'artifact file set changed'),
    ('receipt', 'raw solver checkpoint differs'),
    ('returncode', 'successful solver exit'),
])
def test_resume_recovers_verified_solver_after_review_exception(resume_round, monkeypatch, drift, error):
    attempt = resume_round
    inspect = workflow.inspect_browser
    original = {}

    def fail_review(out):
        if out.name != 'case3':
            return inspect(out)
        drill = out / 'gerbers/PTH.drl'
        original['drill'] = digest(drill)
        if drift == 'during_review':
            drill.write_text('changed during review')
        (out / 'assembly_top.png').write_bytes(b'partial review image')
        raise OSError('browser review was interrupted')

    with monkeypatch.context() as patch:
        patch.setattr(workflow, 'inspect_browser', fail_review)
        assert workflow.run_round(attempt.args) == 1
    pointer = json.loads((attempt.donor.parent.parent / 'last_run.json').read_text())
    donor = workflow.ROOT / pointer['directory']
    data = json.loads((donor / 'manifest.json').read_text())
    failed = data['cases'][-1]
    assert data['status'] == 'incomplete' and not pointer['promoted']
    assert failed['status'] == 'failed' and failed['solver_returncode'] == 0
    drill = donor / 'case3/gerbers/PTH.drl'
    drill_key = str(drill.relative_to(workflow.ROOT))
    failure_report = donor / 'case3/execution_failure.json'
    assert json.loads(failure_report.read_text())['error'] == 'browser review was interrupted'
    assert failed['artifacts'][str(failure_report.relative_to(workflow.ROOT))] == digest(failure_report)
    assert failed['solver_artifacts'][drill_key] == original['drill']
    assert failed['artifacts'][drill_key] == digest(drill)
    assert not any(Path(name).name in ('execution_failure.json', 'assembly_top.png')
                   for name in failed['solver_artifacts'])

    if drift == 'after_review':
        drill.write_text('changed after review')
    elif drift == 'missing_report':
        failure_report.unlink()
    elif drift in ('receipt', 'returncode'):
        if drift == 'receipt':
            failed['solver_artifacts'].pop(drill_key)
        else:
            failed['solver_returncode'] = 1
        (donor / 'manifest.json').write_text(json.dumps(data))

    attempt.args.resume_from = donor
    attempt.commands.clear()
    attempt.audits.clear()
    if error:
        with pytest.raises(ValueError, match=error):
            workflow.run_round(attempt.args)
        assert not attempt.commands and not attempt.audits
        return

    original_files = {path: digest(path) for path in donor.rglob('*') if path.is_file()}
    assert workflow.run_round(attempt.args) == 0
    assert [cmd for cmd, _ in attempt.commands] == ['pytest']
    assert attempt.audits == ['case1', 'case3']
    final = workflow.verify_manifest(json.loads(workflow.STATE.read_text())['active_baseline'])
    entry = final['cases'][-1]
    assert entry['status'] == 'complete' and entry['solver_returncode'] == 0
    assert entry['reused_from'] == failed['outdir']
    completed = workflow.ROOT / entry['outdir']
    assert digest(completed / 'gerbers/PTH.drl') == original['drill']
    assert json.loads((completed / 'metrics.json').read_text())['fabrication_lands']['passed']
    assert json.loads((completed / 'assembly_browser_report.json').read_text())['new']
    assert not (completed / 'execution_failure.json').exists()
    assert not (completed / 'assembly_top.png').exists()
    assert {path: digest(path) for path in original_files} == original_files


@pytest.mark.parametrize('failure', ['exit', 'timeout', 'missing_output', 'runtime', 'checkpoint_write'])
def test_fresh_solver_failure_never_creates_pending_receipt(resume_round, monkeypatch, failure):
    attempt = resume_round
    run_child = workflow.sourced_process
    write_json = workflow.atomic_json
    checkpoints = []

    def fail_solver(argv, log, timeout):
        rc = run_child(argv, log, timeout)
        if argv[2] != 'pytest':
            if failure == 'missing_output':
                (log.parent / 'gerbers/NPTH.drl').unlink()
            elif failure == 'runtime':
                monkeypatch.setattr(workflow, 'round_runtime', lambda: {'python': 'changed after launch'})
            else:
                return 124 if failure == 'timeout' else 1
        return rc

    def record(path, value):
        if path.name == 'manifest.json':
            statuses = [row['status'] for row in value['cases'] if row['id'] == 'case3']
            if failure == 'checkpoint_write' and workflow.PENDING_REVIEW in statuses:
                raise OSError('cannot save solver checkpoint')
            checkpoints.extend(statuses)
        write_json(path, value)

    monkeypatch.setattr(workflow, 'sourced_process', fail_solver)
    monkeypatch.setattr(workflow, 'atomic_json', record)
    assert workflow.run_round(attempt.args) == 1
    assert 'failed' in checkpoints and workflow.PENDING_REVIEW not in checkpoints
    assert attempt.audits == ['case1']
    pointer = json.loads((attempt.donor.parent.parent / 'last_run.json').read_text())
    manifest = json.loads((workflow.ROOT / pointer['directory'] / 'manifest.json').read_text())
    assert 'solver_artifacts' not in manifest['cases'][-1]


def test_browser_recheck_requires_fresh_evidence(tmp_path, monkeypatch):
    (tmp_path / 'assembly_browser_report.json').write_text('{"passed": true}')
    (tmp_path / 'assembly_oblique.png').write_text('stale screenshot')
    monkeypatch.setattr(workflow, 'sourced_process', lambda *_: 0)
    assert workflow.inspect_browser(tmp_path)['passed'] is False
    assert not (tmp_path / 'assembly_oblique.png').exists()


@pytest.mark.parametrize(('drift', 'error'), [
    ('source', 'resume donor experiment does not match'),
    ('settings', 'resume donor experiment does not match'),
    ('input', 'copied blind input hash changed'),
    ('artifact', 'resume donor case artifact hash changed'),
    ('extra', 'resume donor case artifact file set changed'),
    ('link', 'resume case contains a linked artifact'),
    ('baseline', 'resume donor baseline does not match'),
    ('runtime', 'resume donor runtime does not match'),
    ('invalidated', 'resume donor must be running or incomplete'),
    ('complete', 'resume donor must be running or incomplete'),
    ('wrong_path', 'resume donor must be a direct run directory'),
])
def test_resume_rejects_incompatible_donor_before_work(resume_round, drift, error):
    attempt = resume_round
    if drift == 'source':
        attempt.source.write_text('changed source')
    elif drift == 'settings':
        attempt.args.case_timeout += 1
    elif drift == 'input':
        attempt.saved_input.write_text('changed copied input')
    elif drift == 'artifact':
        (attempt.complete / 'routed.kicad_pcb').write_text('changed board')
    elif drift == 'extra':
        (attempt.complete / 'extra').touch()
    elif drift == 'link':
        path = attempt.complete / 'routed.kicad_pcb'
        path.unlink()
        path.symlink_to(attempt.source)
    elif drift == 'wrong_path':
        attempt.args.resume_from = attempt.complete
    else:
        manifest = json.loads(attempt.manifest.read_text())
        if drift == 'baseline':
            manifest['baseline']['sha256'] = 'different'
        elif drift == 'runtime':
            manifest['python_packages_sha256'] = 'different'
        else:
            manifest['status'] = drift
        attempt.manifest.write_text(json.dumps(manifest))

    with pytest.raises(ValueError, match=error):
        workflow.run_round(attempt.args)
    assert list(attempt.donor.parent.iterdir()) == [attempt.donor]
    assert not attempt.commands
