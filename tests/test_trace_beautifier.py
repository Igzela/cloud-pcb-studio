"""Unit tests for board-agnostic post-route trace beautifier (UP-008)."""

from __future__ import annotations

import math

import pytest
from kiutils.board import Board
from kiutils.footprint import Footprint, Pad
from kiutils.items.brditems import Segment, Via
from kiutils.items.common import Net, Position
from kiutils.items.gritems import GrRect

from cloud_pcb.layout_route.trace_beautifier import (
    beautify_board_traces,
    measure_routing_aesthetics,
)


def _make_board(w: float = 30.0, h: float = 20.0) -> Board:
    b = Board.create_new()
    b.nets = [Net(number=0, name=""), Net(number=1, name="SIG_A"), Net(number=2, name="SIG_B")]
    b.graphicItems.append(GrRect(start=Position(X=0.0, Y=0.0), end=Position(X=w, Y=h), layer="Edge.Cuts", width=0.10))
    return b


def _add_smd_fp(board: Board, ref: str, x: float, y: float, net: Net, size: float = 0.8) -> None:
    fp = Footprint()
    fp.entryName = "TestPad"
    fp.properties = {"Reference": ref, "Value": "VAL"}
    fp.position = Position(X=x, Y=y)
    pad = Pad(number="1", type="smd", shape="rect", position=Position(X=0.0, Y=0.0), size=Position(X=size, Y=size), layers=["F.Cu", "F.Mask"])
    pad.net = net
    fp.pads.append(pad)
    board.footprints.append(fp)


def _seg(x1: float, y1: float, x2: float, y2: float, net_id: int = 1, w: float = 0.25, layer: str = "F.Cu") -> Segment:
    return Segment(start=Position(X=x1, Y=y1), end=Position(X=x2, Y=y2), width=w, layer=layer, net=net_id)


def test_foldback_collinear_and_spur_cleanup():
    b = _make_board()
    _add_smd_fp(b, "T1", 2.0, 10.0, b.nets[1])
    _add_smd_fp(b, "T2", 18.0, 10.0, b.nets[1])
    # 180° collinear split + 0° foldback detour + non-pad dangling micro-spur (< 0.05 mm)
    b.traceItems = [
        _seg(2.0, 10.0, 6.0, 10.0),
        _seg(6.0, 10.0, 10.0, 10.0),   # collinear with previous
        _seg(10.0, 10.0, 8.0, 10.0),   # 0° foldback back over previous
        _seg(8.0, 10.0, 18.0, 10.0),   # continues forward to T2
        _seg(20.0, 5.0, 20.03, 5.0),   # floating dangling micro-spur (0.03 mm)
    ]
    res = beautify_board_traces(b)
    assert res["operations"]["collinear_merged"] >= 1
    assert res["operations"]["foldbacks_collapsed"] >= 1
    assert res["operations"]["spurs_pruned"] == 1
    assert res["after"]["zero_foldbacks"] == 0
    assert res["after"]["acute_total"] == 0
    # Floating micro-spur removed; main net stays connected from 2 to 18
    segs = [it for it in b.traceItems if isinstance(it, Segment)]
    assert all(not (abs(float(s.start.X) - 20.0) < 0.1 or abs(float(s.end.X) - 20.0) < 0.1) for s in segs)
    assert len(segs) == 1


def test_acute_bend_cleanup():
    b = _make_board()
    _add_smd_fp(b, "T1", 5.0, 10.0, b.nets[1])
    _add_smd_fp(b, "T2", 15.0, 10.0, b.nets[1])
    # Acute 45° hair-pin corner at (10, 5)
    b.traceItems = [
        _seg(5.0, 10.0, 10.0, 5.0),
        _seg(10.0, 5.0, 10.0, 10.0),
        _seg(10.0, 10.0, 15.0, 10.0),
    ]
    before = measure_routing_aesthetics(b)
    assert before["acute_lt85"] >= 1
    res = beautify_board_traces(b)
    assert res["operations"]["acutes_fixed"] >= 1
    assert res["after"]["acute_lt85"] == 0
    assert res["after"]["non_45_segs"] == 0


def test_45_degree_corner_mitering():
    b = _make_board()
    _add_smd_fp(b, "T1", 5.0, 5.0, b.nets[1])
    _add_smd_fp(b, "T2", 15.0, 15.0, b.nets[1])
    # Classic 90° free-routing corner at (15, 5)
    b.traceItems = [
        _seg(5.0, 5.0, 15.0, 5.0),
        _seg(15.0, 5.0, 15.0, 15.0),
    ]
    res = beautify_board_traces(b, min_clearance_mm=0.155)
    assert res["operations"]["miters_applied"] == 1
    assert res["after"]["right_angles_85_95"] == 0
    assert res["after"]["obtuse_95_179"] == 2
    assert res["after"]["non_45_segs"] == 0


def test_foreign_net_clearance_blocks_miter_without_short():
    b = _make_board()
    _add_smd_fp(b, "T1", 5.0, 5.0, b.nets[1])
    _add_smd_fp(b, "T2", 15.0, 15.0, b.nets[1])
    # Place a foreign-net pad right inside the corner elbow so any chamfer violates clearance
    _add_smd_fp(b, "B1", 14.55, 5.45, b.nets[2], size=0.45)
    b.traceItems = [
        _seg(5.0, 5.0, 15.0, 5.0),
        _seg(15.0, 5.0, 15.0, 15.0),
    ]
    res = beautify_board_traces(b, min_clearance_mm=0.155)
    assert res["operations"]["miters_applied"] == 0
    assert res["operations"]["miters_skipped"] >= 1
    assert res["after"]["right_angles_85_95"] == 1


def test_lvs_rollback_guard_reverts_on_regression():
    b = _make_board()
    _add_smd_fp(b, "T1", 5.0, 5.0, b.nets[1])
    _add_smd_fp(b, "T2", 15.0, 15.0, b.nets[1])
    b.traceItems = [
        _seg(5.0, 5.0, 15.0, 5.0),
        _seg(15.0, 5.0, 15.0, 15.0),
    ]
    orig = list(b.traceItems)

    def _failing_lvs(_board: Board) -> dict[str, object]:
        return {"lvs_opens": 1, "open_nets": ["SIG_A"], "short_violations": 0}

    with pytest.raises(RuntimeError, match="LVS regression"):
        beautify_board_traces(b, lvs_check_fn=_failing_lvs)
    assert b.traceItems == orig


def test_via_preserved_verbatim():
    b = _make_board()
    _add_smd_fp(b, "T1", 5.0, 5.0, b.nets[1])
    _add_smd_fp(b, "T2", 15.0, 5.0, b.nets[1])
    via = Via(position=Position(X=10.0, Y=5.0), size=0.56, drill=0.30, layers=["F.Cu", "B.Cu"], net=1)
    b.traceItems = [
        _seg(5.0, 5.0, 10.0, 5.0, layer="F.Cu"),
        via,
        _seg(10.0, 5.0, 15.0, 5.0, layer="B.Cu"),
    ]
    beautify_board_traces(b)
    vias = [it for it in b.traceItems if isinstance(it, Via)]
    assert len(vias) == 1
    assert math.isclose(float(vias[0].position.X), 10.0)
