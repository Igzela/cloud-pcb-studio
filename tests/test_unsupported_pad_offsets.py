"""Offset copper can touch another net even while the drill anchor is clear."""

import json
import shutil
import subprocess

import pytest

from cloud_pcb.general_solver.geometry import UnsupportedPadOffset
from cloud_pcb.general_solver.run_blind import (
    _audit_blind_output, _build_blind_kicad_board, _export_blind_gerbers, run_blind_solver,
)
from cloud_pcb.layout_route.dsn_ses_bridge import board_to_dsn
from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs, audit_general_board


@pytest.fixture
def short_control():
    drilled = dict(num="1", net="GND", type="thru_hole", shape="circle",
                   x_rel_mm=0, y_rel_mm=0, w_mm=1, h_mm=1,
                   drill_mm=.2, layers=["*.Cu"], drill_offset_mm=[.25, 0])
    neighbour = dict(num="1", net="OTHER", type="smd", shape="rect",
                     x_rel_mm=0, y_rel_mm=0, w_mm=.2, h_mm=.2, layers=["F.Cu"])
    spec = {
        "board_outline_mm": {"width": 12, "height": 12},
        "components": [
            {"refdes": "P1", "value": "synthetic", "pads": [drilled]},
            {"refdes": "S1", "value": "synthetic", "pads": [neighbour]},
        ],
        "nets": {"GND": [["P1", "1"]], "OTHER": [["S1", "1"]]},
        "design_requirements": {},
    }
    return spec, {"P1": (5, 5, 0), "S1": (5.69, 5, 0)}


def test_solver_rejects_offset_before_router_or_outputs(short_control, tmp_path):
    spec, _ = short_control
    source = tmp_path / "spec.json"
    source.write_text(json.dumps(spec))
    out = tmp_path / "out"
    with pytest.raises(UnsupportedPadOffset, match=r"P1 pad '1'.*drill_offset_mm"):
        run_blind_solver(source, out, freerouting_jvm=True)
    assert not out.exists()


def test_saved_offset_rejected_by_route_export_and_lvs(short_control, tmp_path):
    spec, poses = short_control
    board, classes, net_classes, _, outline = _build_blind_kicad_board(spec, poses)
    saved = tmp_path / "short.kicad_pcb"
    board.to_file(str(saved))
    cam = tmp_path / "cam"
    dsn = tmp_path / "board.dsn"
    for check, args in (
        (board_to_dsn, (board, dsn, classes, net_classes)),
        (_export_blind_gerbers, (board, outline, {}, 12, cam)),
        (_audit_blind_output, (board, outline, {}, cam, 12)),
        (audit_general_board, (board, spec, poses, [])),
        (_check_kicad_drc_and_lvs, (saved,)),
    ):
        with pytest.raises(UnsupportedPadOffset, match=r"P1 pad '1'.*drill offset"):
            check(*args)
    assert not cam.exists() and not dsn.exists()


@pytest.mark.parametrize("explicit_zero", [False, True])
def test_centered_pad_remains_auditable(short_control, tmp_path, explicit_zero):
    spec, poses = short_control
    pad = spec["components"][0]["pads"][0]
    if explicit_zero:
        pad["drill_offset_mm"] = [0, 0]
    else:
        del pad["drill_offset_mm"]
    board, _, _, _, _ = _build_blind_kicad_board(spec, poses)
    saved = tmp_path / "centered.kicad_pcb"
    board.to_file(str(saved))
    assert audit_general_board(board, spec, poses, [])["lvs_shorts"] == []
    assert _check_kicad_drc_and_lvs(saved)["lvs_shorts"] == []


@pytest.mark.skipif(shutil.which("kicad-cli") is None, reason="requires native KiCad DRC")
def test_native_kicad_exposes_the_offset_short(short_control, tmp_path):
    spec, poses = short_control
    board, _, _, _, _ = _build_blind_kicad_board(spec, poses)
    saved = tmp_path / "short.kicad_pcb"
    board.to_file(str(saved))
    report = tmp_path / "drc.json"
    subprocess.run(
        ["kicad-cli", "pcb", "drc", "--format", "json", "-o", str(report), str(saved)],
        check=True, capture_output=True,
    )
    shorts = [entry for entry in json.loads(report.read_text())["violations"]
              if entry["type"] == "shorting_items"]
    assert any("GND" in str(entry) and "OTHER" in str(entry) for entry in shorts)
