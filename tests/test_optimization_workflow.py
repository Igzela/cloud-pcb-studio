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
from cloud_pcb.verify_gate.fabrication_drills import FABRICATION_DRILL_ARTIFACTS, FABRICATION_DRILL_GATE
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


def stub_measure_drills(
    _report,
    pcb,
    _spec,
    *,
    verify_drills=False,
    verify_lands=False,
    require_land_report=False,
    verify_npth_tracks=False,
):
    assert verify_drills
    metrics = measurement()
    metrics['fabrication_drills'] = {
        'status': 'PASS',
        'input_sha256': {name: digest(pcb.parent / relative)
                         for name, relative in FABRICATION_DRILL_ARTIFACTS.items()},
    }
    if verify_lands or require_land_report:
        copper = [pcb.parent / 'gerbers' / f'{layer}.gbr' for layer in ('F_Cu', 'In1_Cu', 'In2_Cu', 'B_Cu')]
        metrics['fabrication_lands'] = {
            'status': 'PASS',
            'passed': True,
            'y_flip_mm': 20.0,
            'sha256': {str(path): digest(path) for path in (pcb, *copper)},
            'layers': {},
            'issues': [],
        }
    if verify_npth_tracks:
        metrics['npth_tracks'] = {
            'status': 'PASS',
            'policy': 'internal_npth_mask_guard_default',
            'not_applicable': False,
            'required_mm': 0.25,
            'measured_min_mm': 1.0,
            'holes': 1,
            'segments': 1,
            'violations': [],
            'issues': [],
            'raw_overlap_count': 0,
        }
    return metrics


def write_stub_solver_outputs(directory, board):
    (directory / 'solver.log').write_text('stub solver log')
    (directory / 'assembly.html').write_text('<html></html>')
    (directory / 'blind_run_report.json').write_text(json.dumps(report()))
    (directory / 'routed.kicad_pcb').write_text(board)
    gerbers = directory / 'gerbers'
    gerbers.mkdir(exist_ok=True)
    for name in GERBER_LAYERS:
        (gerbers / name).write_text(f'stub {name}')
    (gerbers / 'PTH.drl').write_text('plated holes')
    (gerbers / 'NPTH.drl').write_text('nonplated holes')


def test_an_aggregate_gain_cannot_hide_a_new_open_on_another_board():
    before={'a':measurement(opens=5,unrouted=5),'b':measurement()}
    after={'a':measurement(),'b':measurement(opens=1,unrouted=1)}
    decision=compare_candidate(before,after,full_suite=True,tests_passed=True)
    assert decision['improvements'] and decision['regressions'] and not decision['eligible_for_baseline']
    assert any(r['case']=='b' and r['metric']=='opens' for r in decision['regressions'])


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


@pytest.mark.parametrize('status', ['UNKNOWN', 'FAIL'])
def test_known_terminal_bypass_cannot_be_hidden_by_improved_connectivity(status):
    before = differential_measurement('UNKNOWN', [.10, .10], opens=1, unrouted=1)
    before['differential_paths']['pairs'][0]['reason_code'] = 'terminal_pad_bypass'
    after = differential_measurement(status, [.5, .5])
    if status == 'UNKNOWN':
        after['differential_paths']['pairs'][0]['reason_code'] = 'terminal_pad_bypass'
    decision = compare_candidate({'board': before}, {'board': after}, full_suite=True, tests_passed=True)
    assert not decision['eligible_for_baseline'] and decision['improvements']
    assert len(decision['invalid']) == 1 and decision['invalid'][0]['pair'] == ['test+', 'test-']


def test_terminal_bypass_invalidates_even_when_previous_pair_was_generically_unknown():
    before = differential_measurement('UNKNOWN', opens=1, unrouted=1)
    after = differential_measurement('UNKNOWN', [.1, .1])
    after['differential_paths']['pairs'][0]['reason_code'] = 'terminal_pad_bypass'
    decision = compare_candidate({'board': before}, {'board': after}, full_suite=True, tests_passed=True)
    assert not decision['eligible_for_baseline']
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


def test_optimization_remeasures_and_binds_native_drill_files(tmp_path):
    from gerbonara.apertures import ExcellonTool
    from gerbonara.excellon import ExcellonFile
    from gerbonara.graphic_objects import Flash
    from gerbonara.utils import MM
    from kiutils.board import Board
    from kiutils.items.brditems import Segment, Via
    from kiutils.items.common import Net, Position

    out = tmp_path / 'board'
    files = {name: out / path for name, path in FABRICATION_DRILL_ARTIFACTS.items()}
    files['PTH'].parent.mkdir(parents=True)
    board = Board.create_new()
    board.nets.append(Net(number=1, name='rail'))
    board.traceItems.append(Segment(start=Position(X=2, Y=2), end=Position(X=3, Y=2), width=.10, layer='F.Cu', net=1,
                                    tstamp='12345678-1234-4321-1234-123456789abc'))
    board.traceItems.append(Via(position=Position(X=3, Y=2), size=.6, drill=.3, layers=['F.Cu', 'B.Cu'], net=1,
                                tstamp='12345678-1234-4321-1234-123456789abd'))
    board.to_file(str(files['board']))
    ExcellonFile(objects=[Flash(3, 18, ExcellonTool(.3, plated=True, unit=MM), unit=MM)]).save(files['PTH'])
    ExcellonFile(objects=[]).save(files['NPTH'])

    spec = {'board_outline_mm': {'height': 20}, 'components': []}
    before = report_metrics(report(opens=1, unrouted=1), files['board'], spec, verify_drills=True)
    evidence = before['fabrication_drills']
    assert evidence['status'] == 'PASS' and not before['evidence_errors']
    entry = dict(outdir='board', artifacts={str(path.relative_to(tmp_path)): digest(path) for path in files.values()})
    workflow.verify_measured_drill_artifacts(entry, before)

    published = report()
    published['hard_gates'][FABRICATION_DRILL_GATE] = True
    published['audit']['fabrication_drills'] = {key: evidence[key] for key in ('passed', 'groups', 'issues')}
    assert report_metrics(published, files['board'], spec, verify_drills=True)['hard_pass']

    ExcellonFile(objects=[]).save(files['PTH'])
    entry['artifacts']['board/gerbers/PTH.drl'] = digest(files['PTH'])
    with pytest.raises(ValueError, match='measured fabrication artifact differs from archive'):
        workflow.verify_measured_drill_artifacts(entry, before)
    candidate = report_metrics(published, files['board'], spec, verify_drills=True)
    assert candidate['fabrication_drills']['status'] == 'FAIL'
    assert FABRICATION_DRILL_GATE in candidate['failed_gates']
    assert any('contradicts' in item for item in candidate['evidence_errors'])
    rejected = compare_candidate({'board': before}, {'board': candidate}, full_suite=True, tests_passed=True)
    assert rejected['improvements'] and not rejected['eligible_for_baseline']

    failing_baseline = report_metrics(report(opens=1, unrouted=1), files['board'], spec, verify_drills=True)
    failing_candidate = report_metrics(report(), files['board'], spec, verify_drills=True)
    decision = compare_candidate({'board': failing_baseline}, {'board': failing_candidate}, full_suite=True, tests_passed=True)
    assert decision['improvements'] and not decision['regressions'] and not decision['eligible_for_baseline']
    assert any('fabrication drill evidence must pass' in item['reason'] for item in decision['invalid'])

    files['PTH'].unlink()
    unreadable = report_metrics(report(), files['board'], spec, verify_drills=True)
    assert unreadable['fabrication_drills']['status'] == 'UNKNOWN'
    assert unreadable['evidence_errors'] and not unreadable['hard_pass']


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


@pytest.mark.parametrize(('mutation', 'error'), [
    ('before_solver', 'copied blind input hash changed'),
    ('after_solver', 'copied blind input hash changed'),
    ('remove_input', 'candidate integrity check failed'),
    ('change_board', 'candidate integrity check failed'),
    ('change_archive', 'candidate integrity check failed'),
    ('drill_changed_in_review', 'measured fabrication artifact differs from archive'),
    ('drill_changed_after_checkpoint', 'candidate integrity check failed'),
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
        {'board': measurement(opens=1, unrouted=1)}, {}, {'board': {'artifact_directory': 'historical'}},
    ))
    def measure_then_mutate(
        report,
        pcb,
        spec,
        *,
        verify_drills=False,
        verify_lands=False,
        require_land_report=False,
        verify_npth_tracks=False,
    ):
        metrics = stub_measure_drills(
            report,
            pcb,
            spec,
            verify_drills=verify_drills,
            verify_lands=verify_lands,
            require_land_report=require_land_report,
            verify_npth_tracks=verify_npth_tracks,
        )
        if mutation == 'drill_changed_in_review':
            (pcb.parent / 'gerbers/PTH.drl').write_text('changed after independent measurement')
        return metrics

    monkeypatch.setattr(workflow, 'report_metrics', measure_then_mutate)
    monkeypatch.setattr(workflow, 'round_reference_pours', lambda *_: {
        'status': 'UNKNOWN', 'net': None, 'layers': {},
        'issues': ['Baseline missing'], 'baseline_issues': ['Baseline missing'], 'candidate_issues': [],
    })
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
            write_stub_solver_outputs(log.parent, 'candidate copper')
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
            elif mutation == 'drill_changed_after_checkpoint':
                (directory / 'board/gerbers/NPTH.drl').write_text('changed after case archive')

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
    if error:
        assert state == old_state
        if mutation == 'drill_changed_in_review':
            assert manifest['status'] == 'incomplete'
            assert not manifest['decision']['eligible_for_baseline']
            assert 'solver output bytes or file set changed during review' in manifest['cases'][0]['error']
            assert workflow.latest_round_status()['integrity'] == 'verified'
        else:
            assert manifest['status'] == 'invalidated'
            assert not manifest['decision']['eligible_for_baseline']
            assert error in manifest['decision']['reason']
            assert workflow.latest_round_status()['integrity'] == 'unverified'
    else:
        assert state['active_baseline']['sha256'] == digest(path)
        assert state['history'][0]['previous'] == old_pointer
        assert workflow.verify_manifest(state['active_baseline']) == manifest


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
    monkeypatch.setattr(workflow, 'baseline_measurements', lambda *_: (
        {case: measurement(opens=1, unrouted=1) for case in selected}, {},
        {case: {'artifact_directory': 'historical'} for case in selected},
    ))
    monkeypatch.setattr(workflow, 'report_metrics', stub_measure_drills)
    monkeypatch.setattr(workflow, 'round_reference_pours', lambda *_: {
        'status': 'UNKNOWN', 'net': None, 'layers': {},
        'issues': ['Baseline missing'], 'baseline_issues': ['Baseline missing'], 'candidate_issues': [],
    })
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
            write_stub_solver_outputs(log.parent, 'fresh board')
        return 0

    monkeypatch.setattr(workflow, 'sourced_process', run_child)
    donor = tmp_path / 'artifacts/optimization/runs/interrupted'
    inputs = donor / 'inputs'
    inputs.mkdir(parents=True)
    saved_input = inputs / 'case1.json'
    saved_input.write_bytes(spec.read_bytes())
    complete = donor / 'case1'
    complete.mkdir()
    write_stub_solver_outputs(complete, 'checked donor board')
    files = {
        'solver.log': 'donor solver log', 'assembly.html': '<html></html>',
        'assembly_browser_report.json': '{"passed": true}', 'metrics.json': '{}',
        'nested/router.log': 'nested provenance',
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
    assert (new / 'case1/routed.kicad_pcb').read_text() == 'checked donor board'
    assert (new / 'case3/routed.kicad_pcb').read_text() == 'fresh board'
    assert (new / 'case1/routed.kicad_pcb').stat().st_ino != (attempt.complete / 'routed.kicad_pcb').stat().st_ino
    result = json.loads((new / 'result.json').read_text())
    manifest = workflow.verify_manifest(json.loads(workflow.STATE.read_text())['active_baseline'])
    assert manifest['resumed_from'] == result['resumed_from'] == {
        'directory': str(attempt.donor.relative_to(tmp_path)), 'manifest_sha256': digest(attempt.manifest),
    }
    assert manifest['cases'][0]['reused_from'] == result['case_details']['case1']['reused_from']
    assert 'reused_from' not in manifest['cases'][1]
    assert {path: digest(path) for path in attempt.donor.rglob('*') if path.is_file()} == donor_files


def test_resume_rejects_changed_drill_even_if_it_passes_review(tmp_path, monkeypatch, resume_round):
    original_browser = workflow.inspect_browser

    def inspect_after_replacing_drill(directory):
        if directory.name == 'case1':
            (directory / 'gerbers/PTH.drl').write_text('different plated holes')
        return original_browser(directory)

    monkeypatch.setattr(workflow, 'inspect_browser', inspect_after_replacing_drill)
    assert workflow.run_round(resume_round.args) == 1
    pointer = json.loads((resume_round.donor.parent.parent / 'last_run.json').read_text())
    result = json.loads((tmp_path / pointer['directory'] / 'result.json').read_text())
    assert not pointer['promoted'] and result['status'] == 'invalidated'
    assert 'reused solver artifacts changed during review: gerbers/PTH.drl' in result['decision']['reason']
    assert (resume_round.complete / 'gerbers/PTH.drl').read_text() == 'plated holes'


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


def test_terminal_inventory_rejects_false_repair_and_repeated_pad_loss(tmp_path):
    from kiutils.board import Board
    from kiutils.footprint import Footprint, Pad
    from kiutils.items.brditems import Segment
    from kiutils.items.common import Net, Position

    board = Board.create_new()
    board.nets = [Net(0, ''), Net(1, 'rail')]
    board.traceItems.append(Segment(start=Position(X=2, Y=2), end=Position(X=3, Y=2),
                                    width=.10, layer='F.Cu', net=1,
                                    tstamp='12345678-1234-4321-1234-123456789abc'))
    fp = Footprint(entryName='test', position=Position(X=2, Y=2), properties={'Reference': 'X1'})
    fp.pads = [Pad(number='1', type='smd', shape='rect', position=Position(X=x, Y=0),
                   size=Position(X=.4, Y=.4), layers=['F.Cu'], net=Net(1, 'rail')) for x in (0, 2)]
    board.footprints.append(fp)
    spec = {'components': [], 'nets': {'rail': [['X1', '1'], ['X1', '1']]}}
    pcb = tmp_path / 'candidate.kicad_pcb'
    board.to_file(str(pcb))
    assert not report_metrics(report(), spec=spec)["hard_pass"]
    published = report(opens=1, unrouted=1)
    published["audit"]["independent_4layer"]["lvs_opens"] = [
        dict(net="rail", components=2, pad_count=2, pad_groups={"a": ["X1-1"], "b": ["X1-1"]})]
    before = report_metrics(published, pcb, spec)
    assert before['terminal_inventory']['status'] == 'PASS'
    published["audit"]["independent_4layer"]["lvs_opens"][0]["net"] = "different"
    stale = report_metrics(published, pcb, spec)
    assert stale["serialized_electrical"]["mismatches"] == ["lvs_opens"]
    assert stale["evidence_errors"]
    assert not before['evidence_errors']
    fp.pads[1].net = None
    board.to_file(str(pcb))
    after = report_metrics(report(), pcb, spec)
    assert after['terminal_inventory']['differences'] == [
        dict(net='rail', ref='X1', pad='1', expected=2, observed=1)]
    assert 'terminal_inventory_matches' in after['failed_gates']
    assert not after['hard_pass']
    decision = compare_candidate({'x': before}, {'x': after}, full_suite=True, tests_passed=True)
    assert not decision['eligible_for_baseline']


def test_terminal_inventory_checks_copper_and_board_net_table():
    from kiutils.board import Board
    from kiutils.footprint import Footprint, Pad
    from kiutils.items.common import Net
    from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory

    board = Board.create_new()
    board.nets = [Net(0, ''), Net(1, 'rail'), Net(2, 'other')]
    pad = Pad(number='2', type='thru_hole', layers=['*.Cu'], net=Net(1, 'rail'))
    board.footprints = [Footprint(properties={'Reference': 'J1'}, pads=[pad])]
    spec = {'nets': {'rail': [['J1', '2']]}}
    assert audit_terminal_inventory(board, spec)['passed']
    pad.layers = ['F.Mask']
    assert not audit_terminal_inventory(board, spec)['passed']
    pad.layers = ['B.Cu']
    pad.net = Net(2, 'rail')
    assert audit_terminal_inventory(board, spec)['net_conflicts']
    pad.net = Net(2, 'other')
    assert len(audit_terminal_inventory(board, spec)['differences']) == 2
    for invalid in ({}, {'nets': {}}, {'nets': {'rail': ['J1']}}):
        assert audit_terminal_inventory(board, invalid)['status'] == 'UNKNOWN'


def test_remeasure_copper_when_terminal_inventory_is_unchanged(tmp_path):
    from kiutils.board import Board
    from kiutils.footprint import Footprint, Pad
    from kiutils.items.brditems import Segment, Via
    from kiutils.items.common import Net, Position

    pcb = tmp_path / 'candidate.kicad_pcb'
    board = Board.create_new()
    board.nets = [Net(0, ''), Net(1, 'rail'), Net(2, 'signal')]
    spec = {'components': [], 'nets': {'rail': [['X0', '1'], ['X1', '1']]}}
    for i in range(2):
        pad = Pad(number='1', type='smd', shape='rect', position=Position(X=0, Y=0),
                  size=Position(X=.4, Y=.4), layers=['F.Cu'], net=Net(1, 'rail'))
        board.footprints.append(Footprint(entryName='test', position=Position(X=2+2*i, Y=2),
                                           properties={'Reference': f'X{i}'}, pads=[pad]))
    trace = Segment(start=Position(X=2, Y=2), end=Position(X=4, Y=2), width=.10, layer='F.Cu', net=1,
                    tstamp='12345678-1234-4321-1234-123456789abc')
    board.traceItems = [trace]

    def measure():
        board.to_file(str(pcb))
        result = report_metrics(report(), pcb, spec)
        assert result['terminal_inventory']['passed']
        return result

    assert measure()['hard_pass']
    trace.net = 2
    wrong = measure()
    assert not wrong['hard_pass']
    assert wrong['values']['opens'] == wrong['values']['shorts'] == 1
    assert set(wrong['serialized_electrical']['mismatches']) == {'lvs_opens', 'lvs_shorts'}
    assert 'independent_lvs_opens_zero' in wrong['failed_gates']
    assert 'independent_lvs_shorts_zero' in wrong['failed_gates']
    assert wrong['evidence_errors']
    for invalid in (99, 0, -1):
        trace.net = invalid
        unresolved = measure()
        assert unresolved['serialized_electrical']['status'] == 'UNKNOWN'
        assert unresolved['evidence_errors'] and not unresolved['hard_pass']
    trace.net = 1
    board.traceItems.append(Via(position=Position(X=2, Y=2), size=.5, drill=.3,
                                layers=['F.Cu', 'B.Cu'], net=1))
    via = measure()
    assert via['values']['via_in_pad'] == 1
    assert 'nonthermal_via_in_pad_zero' in via['failed_gates']
    assert via['evidence_errors'] and not via['hard_pass']


@pytest.mark.parametrize('number', [-1, 1.5, True, 1.0])
def test_invalid_net_identifiers_are_not_terminals(number):
    from kiutils.board import Board
    from kiutils.footprint import Footprint, Pad
    from kiutils.items.common import Net
    from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory

    board = Board.create_new()
    pad = Pad(number='2', type='smd', layers=['F.Cu'], net=Net(number, 'rail'))
    board.footprints = [Footprint(properties={'Reference': 'J1'}, pads=[pad])]
    spec = {'nets': {'rail': [['J1', '2']]}}
    board.nets = [Net(0, ''), Net(number, 'rail')]
    assert audit_terminal_inventory(board, spec)['status'] == 'UNKNOWN'
    board.nets = [Net(0, ''), Net(1, 'rail')]
    assert audit_terminal_inventory(board, spec)['status'] == 'FAIL'


def test_recheck_rejects_unresolved_zone():
    from types import SimpleNamespace
    from kiutils.board import Board
    from kiutils.items.common import Net
    from cloud_pcb.verify_gate.serialized_electrical import recheck_electrical

    board = Board.create_new()
    board.nets = [Net(0, ''), Net(1, 'rail')]
    board.zones = [SimpleNamespace(filledPolygons=[object()], net=1, netName='other')]
    assert recheck_electrical(board, {})['status'] == 'UNKNOWN'


def measured_opens(**components):
    metrics = measurement(opens=len(components))
    metrics['serialized_electrical'] = dict(
        status='FAIL' if components else 'PASS',
        lvs_shorts=[],
        lvs_opens=[dict(net=net, components=count, pad_count=4,
                        pad_groups={str(i): [str(i)] if i < count - 1 else [str(j) for j in range(i, 4)] for i in range(count)})
                   for net, count in components.items()])
    return metrics


@pytest.mark.parametrize('after', [dict(b=2, c=2), dict(c=2), dict(b=3)])
def test_fewer_or_equal_opens_cannot_hide_a_new_or_worse_disconnect(after):
    baseline = measured_opens(a=2, b=2)
    baseline['values']['ground_fill_deficit'] = 0.05
    candidate = measured_opens(**after)
    result = compare_candidate({'x': baseline}, {'x': candidate}, full_suite=True, tests_passed=True)
    assert not result['eligible_for_baseline']
    assert result['improvements']
    assert any(r['metric'] == 'open_net_components' and r['net'] == ('c' if 'c' in after else 'b')
               for r in result['regressions'])


def test_retained_open_net_may_improve_but_evidence_cannot_disappear():
    before = measured_opens(a=2, b=3)
    after = measured_opens(b=2)
    def compare():
        return compare_candidate({'x': before}, {'x': after}, full_suite=True, tests_passed=True)
    assert compare()['eligible_for_baseline']
    after['serialized_electrical']['lvs_opens'][0]['components'] = 1
    assert compare()['invalid']
    after['serialized_electrical']['lvs_opens'] = []
    assert compare()['invalid']
    del after['serialized_electrical']
    assert compare()['invalid']


def compare_open_groups(old, new):
    def snapshot(groups):
        result = measured_opens(signal=len(groups))
        row = result['serialized_electrical']['lvs_opens'][0]
        row['pad_groups'] = {str(i): pads for i, pads in enumerate(groups)}
        row['pad_count'] = sum(map(len, groups))
        return result
    before, after = snapshot(old), snapshot(new)
    before['values']['ground_fill_deficit'] = 0.05
    return compare_candidate({'x': before}, {'x': after}, full_suite=True, tests_passed=True)


def test_equal_component_count_cannot_hide_lost_pad_connection():
    result = compare_open_groups([['A','B','B'],['C','B']], [['B','A','B','B'],['C']])
    assert not result['eligible_for_baseline']
    assert any(r.get('metric') == 'open_pad_group' and r['net'] == 'signal' for r in result['regressions'])


def test_fewer_components_cannot_hide_split_of_existing_group():
    result = compare_open_groups([['A','B'],['C'],['D']], [['A','C'],['B','D']])
    assert not result['eligible_for_baseline']
    assert result['regressions']


def test_group_ids_order_and_true_merges_are_not_regressions():
    old = [['A','B'],['C','B'],['D']]
    for new in ([['B','C'],['D'],['B','A']], [['B','D','C'],['B','A']]):
        assert compare_open_groups(old, new)['eligible_for_baseline']


def test_equal_group_union_cannot_mask_changed_multiplicity_or_missing_evidence():
    result = compare_open_groups([['A','B','B'],['C','B']], [['A','B'],['C','B','B']])
    assert not result['eligible_for_baseline']
    assert compare_open_groups([['A','B'],['C']], [['A'],['C']])['invalid']


def test_ambiguous_repeated_terminal_merge_cannot_qualify():
    result = compare_open_groups([['A'], ['A'], ['B'], ['B']], [['A','B'], ['A','B']])
    assert result['invalid'] and not result['eligible_for_baseline']


def measured_shorts(tmp_path, *contacts):
    """Build separated track crossings, then audit the serialized copper."""
    from kiutils.board import Board
    from kiutils.items.brditems import Segment
    from kiutils.items.common import Net, Position
    from cloud_pcb.verify_gate.serialized_electrical import recheck_electrical

    board = Board.create_new()
    board.nets = [Net(0, ''), Net(1, 'rail'), Net(2, 'data'), Net(3, 'clock')]
    for index, (layer, a, b) in enumerate(contacts):
        x = 4 * index
        board.traceItems.extend([
            Segment(start=Position(X=x, Y=1), end=Position(X=x+2, Y=1), layer=layer, width=.2, net=a, tstamp=None),
            Segment(start=Position(X=x+1, Y=0), end=Position(X=x+1, Y=2), layer=layer, width=.2, net=b, tstamp=None),
        ])
    pcb = tmp_path / 'crossings.kicad_pcb'
    board.to_file(str(pcb))
    claimed = dict(lvs_opens=[], via_in_pad_violations=[], lvs_shorts=[
        dict(layer=layer, net_a=board.nets[a].name, net_b=board.nets[b].name, overlap_mm2=.04)
        for layer, a, b in contacts])
    evidence = recheck_electrical(Board.from_file(str(pcb)), claimed)
    assert evidence['mismatches'] == []
    metrics = measured_opens()
    metrics['serialized_electrical'] = evidence
    metrics['values']['shorts'] = len(contacts)
    metrics['hard_pass'] = not contacts
    if contacts:
        metrics['failed_gates'].append('independent_lvs_shorts_zero')
    return metrics


@pytest.mark.parametrize('contact', [('F.Cu', 1, 3), ('In2.Cu', 1, 2)])
@pytest.mark.parametrize('extra', [(), (('B.Cu', 2, 3),)])
def test_short_migration_blocks_promotion_even_if_count_falls(tmp_path, contact, extra):
    before = measured_shorts(tmp_path, ('F.Cu', 1, 2), *extra)
    before['values']['ground_fill_deficit'] = 0.05
    after = measured_shorts(tmp_path, contact)
    result = compare_candidate({'x': before}, {'x': after}, full_suite=True, tests_passed=True)
    assert result['improvements'] and not result['invalid']
    assert not result['eligible_for_baseline']
    assert any(r['metric'] == 'new_short_pair' and r['layer'] == contact[0]
               for r in result['regressions'])


def test_short_order_and_removal_are_not_regressions(tmp_path):
    before = measured_shorts(tmp_path, ('F.Cu', 1, 2), ('B.Cu', 2, 3))
    after = measured_shorts(tmp_path, ('F.Cu', 2, 1))
    result = compare_candidate({'x': before}, {'x': after}, full_suite=True, tests_passed=True)
    assert result['eligible_for_baseline'] and not result['hard_gates_passed']


@pytest.mark.parametrize('change', [
    dict(layer='F.Mask'), dict(net_a='data'), dict(net_b=' '),
    dict(overlap_mm2=float('nan')), dict(overlap_mm2=0), dict(overlap_mm2=True),
])
def test_malformed_short_cannot_be_promoted(tmp_path, change):
    before = measured_shorts(tmp_path, ('F.Cu', 1, 2))
    before['serialized_electrical']['lvs_shorts'][0].update(change)
    result = compare_candidate({'x': before}, {'x': measured_opens()}, full_suite=True, tests_passed=True)
    assert result['invalid'] and not result['eligible_for_baseline']


@pytest.mark.parametrize('fault', ['missing', 'duplicate', 'status', 'count'])
def test_inconsistent_short_inventory_blocks_promotion(tmp_path, fault):
    before = measured_shorts(tmp_path, ('F.Cu', 1, 2))
    evidence = before['serialized_electrical']
    if fault == 'missing':
        del evidence['lvs_shorts']
    elif fault == 'duplicate':
        evidence['lvs_shorts'].append(dict(evidence['lvs_shorts'][0], net_a='data', net_b='rail'))
        before['values']['shorts'] = 2
    elif fault == 'status':
        evidence['status'] = 'PASS'
    else:
        before['values']['shorts'] = 2
    result = compare_candidate({'x': before}, {'x': measured_opens()}, full_suite=True, tests_passed=True)
    assert result['invalid'] and not result['eligible_for_baseline']
