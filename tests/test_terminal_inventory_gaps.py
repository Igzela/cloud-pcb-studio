"""Unit tests for #32 fail-closed checks folded into terminal_inventory.py."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from kiutils.board import Board
from kiutils.footprint import Footprint, Pad
from kiutils.items.common import Net, Position
from kiutils.items.fpitems import FpText

from cloud_pcb.verify_gate.terminal_inventory import (
    audit_terminal_inventory,
    read_terminal_board,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def terminal_pair():
    spec = {
        "components": [
            {
                "refdes": "U1",
                "pads": [
                    {"num": 1, "net": "SIG"},
                    {"num": "1", "net": "SIG"},
                    {"num": "2", "net": ""},
                ],
            }
        ],
        "nets": {"SIG": [["U1", "1"]]},
    }
    board = Board.create_new()
    sig = Net(number=1, name="SIG")
    board.nets = [Net(), sig, Net(number=2, name="ALT")]
    component = Footprint(entryName="Module", properties={"Reference": "U1"})
    component.pads = [
        Pad(number="1", type="smd", shape="rect", size=Position(X=1, Y=1), layers=["F.Cu"], net=sig),
        Pad(number="1", type="connect", shape="rect", size=Position(X=1, Y=1), layers=["F.Cu"], net=sig),
        Pad(number="2", type="smd", shape="rect", size=Position(X=1, Y=1), layers=["F.Cu"], net=Net()),
    ]
    hole = Footprint(entryName="MountingHole", pads=[Pad(type="np_thru_hole")])
    board.footprints = [component, hole]
    return spec, board


def test_fptext_reference_fallback_and_physical_pad_multiplicity(terminal_pair, tmp_path: Path):
    spec, board = terminal_pair
    board.footprints[0].properties.clear()
    board.footprints[0].graphicItems = [FpText(type="reference", text="U1")]
    path = tmp_path / "board.kicad_pcb"
    board.to_file(str(path))

    result = audit_terminal_inventory(read_terminal_board(path), spec)
    assert result["status"] == "PASS"
    assert result["passed"] is True
    assert result["declared"] == 2
    assert result["observed"] == 2
    assert result["differences"] == []
    assert result["net_conflicts"] == []


@pytest.mark.parametrize("mutation", ["conflict_fptext", "missing_ref", "duplicate_fp_ref", "multi_net_same_pad"])
def test_board_reference_and_pin_uniqueness_fail_unknown(terminal_pair, mutation: str):
    spec, board = terminal_pair
    fp = board.footprints[0]
    if mutation == "conflict_fptext":
        fp.graphicItems = [FpText(type="reference", text="U2")]
    elif mutation == "missing_ref":
        fp.properties.clear()
        fp.graphicItems.clear()
    elif mutation == "duplicate_fp_ref":
        dup = Footprint(entryName="Module", properties={"Reference": "U1"})
        dup.pads = [Pad(number="3", type="smd", size=Position(X=1, Y=1), layers=["F.Cu"], net=board.nets[2])]
        board.footprints.append(dup)
    else:
        fp.pads[1].net = board.nets[2]

    result = audit_terminal_inventory(board, spec)
    assert result["status"] == "UNKNOWN"
    assert result["passed"] is False
    assert result["error"]


@pytest.mark.parametrize(
    "mutation",
    ["contradict_nets", "dup_spec_ref", "invalid_pad_type", "multi_net_spec_pads", "multi_net_spec_nets"],
)
def test_spec_components_vs_nets_crosscheck_fails_unknown(terminal_pair, mutation: str):
    spec, board = terminal_pair
    if mutation == "contradict_nets":
        spec["nets"]["SIG"] = [["U1", "2"]]
    elif mutation == "dup_spec_ref":
        spec["components"].append({"refdes": "U1", "pads": []})
    elif mutation == "invalid_pad_type":
        spec["components"][0]["pads"][0]["type"] = "np_thru_hole"
    elif mutation == "multi_net_spec_pads":
        spec["components"][0]["pads"][1]["net"] = "ALT"
        spec["nets"]["ALT"] = [["U1", "1"]]
    else:
        spec["nets"]["ALT"] = [["U1", "1"]]

    result = audit_terminal_inventory(board, spec)
    assert result["status"] == "UNKNOWN"
    assert result["passed"] is False
    assert result["error"]


def test_read_terminal_board_rejects_repeated_net_and_reference_tokens(terminal_pair, tmp_path: Path):
    _, board = terminal_pair
    path = tmp_path / "board.kicad_pcb"
    board.to_file(str(path))
    original = path.read_text(encoding="utf-8")

    # Repeated (net ...) token on a pad, even when the final token matches.
    header, pads = original.split("(pad ", 1)
    path.write_text(header + "(pad " + pads.replace('(net 1 "SIG")', '(net 2 "ALT") (net 1 "SIG")', 1), encoding="utf-8")
    with pytest.raises(ValueError, match="repeated saved pad net field"):
        read_terminal_board(path)

    # Malformed (net ...) arity on a pad.
    path.write_text(header + "(pad " + pads.replace('(net 1 "SIG")', "(net 1)", 1), encoding="utf-8")
    with pytest.raises(ValueError, match="malformed or repeated saved pad net field"):
        read_terminal_board(path)

    # Repeated (property "Reference" ...) on a footprint.
    path.write_text(
        original.replace('(property "Reference" "U1"', '(property "Reference" "U2") (property "Reference" "U1"', 1),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="repeated saved footprint reference property"):
        read_terminal_board(path)

    # Non-kicad_pcb root.
    path.write_text("(not_a_board 1)", encoding="utf-8")
    with pytest.raises(ValueError, match="Expected a KiCad PCB S-expression"):
        read_terminal_board(path)


def test_exposed_regression_boards_pass_without_false_positives():
    suite = json.loads((ROOT / "benchmark_case/optimization_suite.json").read_text())
    baseline_dir = ROOT / "artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape"
    checked = 0
    for case in suite["cases"]:
        assert case["split"] == "regression"
        spec = json.loads((ROOT / case["spec"]).read_text())
        board = read_terminal_board(baseline_dir / case["id"] / "routed.kicad_pcb")
        result = audit_terminal_inventory(board, spec)
        assert result["status"] == "PASS", f"{case['id']}: {result}"
        assert result["passed"] is True
        checked += 1
    assert checked == 7
