import json
import sys

import pytest

from cloud_pcb.verify_gate.npth_tracks import audit_npth_tracks
from scripts.verify_npth_tracks import main


PCB = """(kicad_pcb (version 20231120) (generator test)
 (layers (0 "F.Cu" signal) (1 "In1.Cu" power) (31 "B.Cu" signal))
 (footprint "Mount" (layer "F.Cu") (at 10 10 90)
   (pad "" np_thru_hole circle (at 2 0 90) (size 1 1) (drill 1) (layers "*.Cu")))
 (segment (start 9 8.85) (end 11 8.85) (width 0.2) (layer "In1.Cu") (net 1)))"""


def saved(tmp_path, board=PCB):
    path = tmp_path / 'board.kicad_pcb'
    path.write_text(board)
    return path


@pytest.mark.parametrize('y, status, code', [('8.85', 'PASS', 0), ('8.8498', 'FAIL', 1),
                                              ('8', 'FAIL', 1), ('9', 'PASS', 0)])
def test_rotated_hole_inner_layer_cli(tmp_path, monkeypatch, capsys, y, status, code):
    path = saved(tmp_path, PCB.replace('8.85', y))
    monkeypatch.setattr(sys, 'argv', ['verify', str(path), '--min-clearance-mm', '.25'])
    assert main() == code
    report = json.loads(capsys.readouterr().out)
    assert report['status'] == status
    assert report['measured_min_mm'] == pytest.approx(float(y) - 8.6)
    if code:
        row, = report['violations']
        assert row['layer'] == 'In1.Cu' and row['drill_axis_mm'] == [[10, 8]]


def test_slot_side_and_end_and_land_offset(tmp_path):
    slot = PCB.replace('(drill 1)', '(drill oval 3 1 (offset 0.8 0))')
    result = audit_npth_tracks(saved(tmp_path, slot), .25)
    assert result['measured_min_mm'] == -.6
    assert result['violations'][0]['drill_axis_mm'] == [[10, 9], [10, 7]]
    end = slot.replace('8.85', '9.85')
    assert audit_npth_tracks(saved(tmp_path, end), .25)['status'] == 'PASS'
    side = slot.replace('9 8.85', '10.8 7.5').replace('11 8.85', '10.8 8.5')
    assert audit_npth_tracks(saved(tmp_path, side), .25)['measured_min_mm'] == .2


@pytest.mark.parametrize('old,new', [
    ('(drill 1)', ''), ('(drill 1)', '(drill oval 1)'), ('(drill 1)', '(drill 0)'),
    ('(at 2 0 90)', ''), ('(at 10 10 90)', ''), ('(width 0.2)', ''),
    ('(start 9 8.85)', '(start 11 8.85)'), ('segment', 'arc'), ('np_thru_hole', 'thru_hole'),
    ('(layer "In1.Cu")', '(layer "In9.Cu")'), ('(width 0.2)', '(width 0.2) (width 0.1)'),
])
def test_no_pass_on_incomplete_or_empty_inputs(tmp_path, old, new):
    result = audit_npth_tracks(saved(tmp_path, PCB.replace(old, new)), .25)
    assert result['status'] == 'UNKNOWN' and result['issues']


@pytest.mark.parametrize('minimum', [0, -1, float('nan'), float('inf'), None, True])
def test_invalid_requirement(tmp_path, minimum):
    report = audit_npth_tracks(saved(tmp_path), minimum)
    assert report['status'] == 'UNKNOWN'
    json.dumps(report, allow_nan=False)


def test_arc_prevents_clean_result_but_preserves_measured_failure(tmp_path):
    path = saved(tmp_path, PCB[:-1] + ' (arc (start 0 1) (mid 1 0) (end 2 1) (width .2) (layer "B.Cu")))')
    assert audit_npth_tracks(path, .25)['status'] == 'UNKNOWN'
    result = audit_npth_tracks(path, .5)
    assert result['status'] == 'FAIL' and result['issues'] and len(result['violations']) == 1
