"""Unit tests for generic KiCad 9/10 native CLI audit wrapper (UP-012)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from kiutils.board import Board
from kiutils.footprint import Footprint, Pad
from kiutils.items.common import Net, Position

from cloud_pcb.verify_gate.kicad_native_audit import (
    compare_xml_netlist_to_pcb,
    find_kicad_cli,
    run_kicad_native_audit,
)


def test_skipped_gracefully_when_kicad_cli_missing(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda _name: None)
    res = run_kicad_native_audit(pcb_path="nonexistent.kicad_pcb", sch_path="nonexistent.kicad_sch")
    assert res["status"] == "SKIPPED"
    assert res["kicad_cli_available"] is False
    assert res["passed"] is None


def test_mocked_kicad_cli_drc_refill_erc_and_parity(tmp_path: Path):
    board = Board.create_new()
    n1 = Net(number=1, name="NET_A")
    board.nets = [Net(number=0, name=""), n1]
    fp = Footprint()
    fp.entryName = "R"
    fp.properties = {"Reference": "R1", "Value": "10k"}
    fp.position = Position(X=5.0, Y=5.0)
    pad = Pad(number="1", type="smd", shape="rect", position=Position(X=0.0, Y=0.0), size=Position(X=1.0, Y=1.0), layers=["F.Cu"])
    pad.net = n1
    fp.pads.append(pad)
    board.footprints.append(fp)
    pcb_path = tmp_path / "t.kicad_pcb"
    board.to_file(str(pcb_path))
    sch_path = tmp_path / "t.kicad_sch"
    sch_path.write_text("(kicad_sch)", encoding="utf-8")

    def _fake_run(cmd, **_kwargs):
        if cmd[1] == "version":
            return subprocess.CompletedProcess(cmd, 0, stdout="9.0.1\n", stderr="")
        if cmd[1:3] == ["pcb", "drc"]:
            out_path = Path(cmd[cmd.index("--output") + 1])
            is_refill = "--refill-zones" in cmd
            payload = {
                "violations": [{"severity": "warning", "description": "minor"}] if not is_refill else [],
                "unconnected_items": [],
                "schematic_parity": [],
            }
            out_path.write_text(json.dumps(payload), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[1:3] == ["sch", "erc"]:
            out_path = Path(cmd[cmd.index("--output") + 1])
            payload = {
                "sheets": [{"violations": [{"severity": "warning", "description": "w1"}, {"severity": "error", "description": "e1"}]}]
            }
            out_path.write_text(json.dumps(payload), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[1:4] == ["sch", "export", "netlist"]:
            out_path = Path(cmd[cmd.index("--output") + 1])
            xml = '<export><nets><net code="1" name="NET_A"><node ref="R1" pin="1"/></net></nets></export>'
            out_path.write_text(xml, encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError(f"Unexpected cmd: {cmd}")

    res = run_kicad_native_audit(
        pcb_path=pcb_path,
        sch_path=sch_path,
        out_dir=tmp_path / "out",
        check_refill_zones=True,
        check_netlist_parity=True,
        runner=_fake_run,
    )
    assert res["kicad_cli_available"] is True
    assert res["kicad_cli_version"] == "9.0.1"
    assert res["drc"]["passed"] is True
    assert res["drc"]["warning_count"] == 1
    assert res["drc_refill"]["passed"] is True
    assert res["erc"]["error_count"] == 1
    assert res["erc"]["warning_count"] == 1
    assert res["erc"]["passed"] is False
    assert res["netlist_parity"]["passed"] is True
    assert res["status"] == "FAIL"  # ERC had 1 error


def test_xml_netlist_parity_detects_mismatch(tmp_path: Path):
    board = Board.create_new()
    n1 = Net(number=1, name="NET_A")
    board.nets = [Net(number=0, name=""), n1]
    fp = Footprint()
    fp.entryName = "R"
    fp.properties = {"Reference": "R1", "Value": "10k"}
    fp.position = Position(X=5.0, Y=5.0)
    pad = Pad(number="1", type="smd", shape="rect", position=Position(X=0.0, Y=0.0), size=Position(X=1.0, Y=1.0), layers=["F.Cu"])
    pad.net = n1
    fp.pads.append(pad)
    board.footprints.append(fp)
    pcb_path = tmp_path / "t.kicad_pcb"
    board.to_file(str(pcb_path))

    xml_path = tmp_path / "bad.xml"
    xml_path.write_text(
        '<export><nets><net code="1" name="NET_WRONG"><node ref="R1" pin="1"/></net></nets></export>',
        encoding="utf-8",
    )
    res = compare_xml_netlist_to_pcb(xml_path, pcb_path)
    assert res["passed"] is False
    assert len(res["net_mismatches"]) == 1


def test_live_kicad_cli_smoke_if_available(tmp_path: Path):
    if find_kicad_cli() is None:
        return
    board = Board.create_new()
    pcb_path = tmp_path / "smoke.kicad_pcb"
    board.to_file(str(pcb_path))
    res = run_kicad_native_audit(pcb_path=pcb_path, check_refill_zones=True)
    assert res["kicad_cli_available"] is True
    assert res["drc"] is not None
