"""Metric decimal KiCad 9 drill files with explicit plating metadata."""

import hashlib
import pytest
from kiutils.board import Board
from kiutils.items.brditems import Via
from kiutils.items.common import Position

from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drill_files


@pytest.fixture
def files(tmp_path):
    pcb = Board.create_new()
    pcb.traceItems.append(Via(position=Position(X=3, Y=5), size=.8, drill=.4,
                              layers=['F.Cu', 'B.Cu'], tstamp='via'))
    board, pth, npth = (tmp_path / name for name in ('board.kicad_pcb', 'a.drl', 'b.drl'))
    pcb.to_file(str(board))
    header = """M48
; FORMAT={-:-/ absolute / metric / decimal}
; #@! TF.GenerationSoftware,Kicad,Pcbnew,9.0.2
; #@! TF.FileFunction,ROLE,1,2,GROUP
FMAT,2
METRIC
"""
    pth.write_text(header.replace('ROLE', 'Plated').replace('GROUP', 'PTH') +
                   '; #@! TA.AperFunction,Plated,PTH,ViaDrill\nT1C0.400\n%\nG90\nG05\nT1\nX3.0Y-5.0\nM30\n')
    npth.write_text(header.replace('ROLE', 'NonPlated').replace('GROUP', 'NPTH') + '%\nG90\nG05\nM30\n')
    return board, pth, npth


def test_kicad_metric_hits_keep_original_byte_digest(files):
    result = audit_fabrication_drill_files(*files, y_flip_mm=0)
    assert result['status'] == 'PASS', result
    assert result['input_sha256']['PTH'] == hashlib.sha256(files[1].read_bytes()).hexdigest()
    assert result['groups']['NPTH']['observed_count'] == 0


@pytest.mark.parametrize('old,new', [
    ('FMAT,2', 'FMAT,1'), ('G90', 'G91'), ('G05', 'G90\nG05'),
    ('METRIC', 'INCH'), ('X3.0', 'X30'), ('M30', ''), ('T1C', 'T2C'),
    ('ViaDrill', 'ViaDrill\n; #@! TF.FileFunction,NonPlated,1,2,NPTH'),
    ('Plated,PTH,ViaDrill', 'NonPlated,NPTH,ComponentDrill'),
    ('Plated,1,2,PTH', 'NonPlated,1,2,NPTH'),
])
def test_malformed_or_ambiguous_kicad_drills_are_unknown(files, old, new):
    path = files[1]
    path.write_text(path.read_text().replace(old, new))
    assert audit_fabrication_drill_files(*files, y_flip_mm=0)['status'] == 'UNKNOWN'


def test_actual_missing_hole_is_a_failure(files):
    path = files[1]
    path.write_text(path.read_text().replace('X3.0Y-5.0\n', ''))
    result = audit_fabrication_drill_files(*files, y_flip_mm=0)
    assert result['status'] == 'FAIL'
    assert result['groups']['PTH']['missing']


def test_duplicate_kicad_hits_are_not_collapsed(files):
    path = files[1]
    path.write_text(path.read_text().replace('M30', 'X3.0Y-5.0\nM30'))
    result = audit_fabrication_drill_files(*files, y_flip_mm=0)
    assert result['status'] == 'FAIL'
    assert result['groups']['PTH']['unexpected'][0]['count'] == 1


def test_empty_kicad_layer_still_requires_correct_group(files):
    path = files[2]
    path.write_text(path.read_text().replace('NonPlated,1,2,NPTH', 'Plated,1,2,PTH'))
    assert audit_fabrication_drill_files(*files, y_flip_mm=0)['status'] == 'UNKNOWN'


@pytest.mark.parametrize("slot", [
    "X11.5Y-4.0G85X10.5Y-4.0\nG05",
    "G00X10.5Y-4.0\nM15\nG01X11.5Y-4.0\nM16\nG05",
])
def test_straight_slot_is_one_cut_with_two_measured_ends(files, slot):
    from kiutils.footprint import DrillDefinition, Footprint, Pad

    board = Board.from_file(str(files[0]))
    fp = Footprint(entryName="slot", position=Position(X=10, Y=6, angle=90))
    fp.pads = [Pad(number="1", type="np_thru_hole", shape="oval", layers=["*.Cu"],
                   position=Position(X=2, Y=1, angle=90), size=Position(X=.4, Y=1.4),
                   drill=DrillDefinition(oval=True, diameter=.4, width=1.4))]
    board.footprints.append(fp)
    board.to_file(str(files[0]))
    path = files[2]
    path.write_text(path.read_text().replace('%', 'T1C0.400\n%').replace('M30', f'T1\n{slot}\nM30'))
    result = audit_fabrication_drill_files(*files, y_flip_mm=0)
    assert result['status'] == 'PASS', result
    assert result['groups']['NPTH']['observed_count'] == 1
    path.write_text(path.read_text().replace('11.5', '11.501'))
    assert audit_fabrication_drill_files(*files, y_flip_mm=0)['status'] == 'FAIL'


@pytest.mark.parametrize('invalid', [
    'X3.0Y-5.0G85X3.0Y-5.0\nG05',
    'X3.0Y-5.0G85X4.0Y-5.0',
    'G00X3.0Y-5.0\nM15\nG01X4.0Y-5.0\nG05',
    'G00X3.0Y-5.0\nM15\nG02X4.0Y-5.0\nM16\nG05',
    'G00X3.0Y-5.0\nM15\nG01X4.0Y-5.0\nG01X5.0Y-5.0\nM16\nG05',
])
def test_invalid_or_unsupported_slots_cannot_become_round_hits(files, invalid):
    path = files[1]
    path.write_text(path.read_text().replace('X3.0Y-5.0', invalid))
    assert audit_fabrication_drill_files(*files, y_flip_mm=0)['status'] == 'UNKNOWN'


@pytest.mark.parametrize('groups', [(1,), (2,), (1, 2)])
def test_through_drill_span_must_match_saved_copper_stack(files, groups):
    from kiutils.board import LayerToken

    board = Board.from_file(str(files[0]))
    board.layers[1:1] = [LayerToken(ordinal=i, name=f'In{i}.Cu', type='signal') for i in (1, 2)]
    board.to_file(str(files[0]))
    for index in groups:
        path = files[index]
        path.write_text(path.read_text().replace(',1,2,', ',1,4,'))
    result = audit_fabrication_drill_files(*files, y_flip_mm=0)
    assert result['status'] == ('PASS' if len(groups) == 2 else 'UNKNOWN')
    for index in groups:
        path = files[index]
        path.write_text(path.read_text().replace(',1,4,', ',1,2,'))
    assert audit_fabrication_drill_files(*files, y_flip_mm=0)['status'] == 'UNKNOWN'
