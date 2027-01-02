"""Unit tests for neutral THT-to-KiCad & assembly partitioning bridge (UP-009)."""

from __future__ import annotations

import math

from kiutils.board import Board
from kiutils.footprint import DrillDefinition, Footprint, Pad
from kiutils.items.common import Net, Position
from kiutils.items.fpitems import FpRect

from cloud_pcb.layout_route.kicad_tht_bridge import (
    board_to_assembly_parts,
    tht_part_to_kicad_specs,
)
from cloud_pcb.layout_route.tht import footprint as tht_footprint
from cloud_pcb.parts_dfm.mounting import mount_type, split_assembly


def test_tht_part_to_kicad_horizontal_and_vertical():
    part = tht_footprint(
        "header",
        refdes="J1",
        columns=3,
        pitch_mm=2.54,
        drill_mm=1.0,
        land_mm=1.8,
        lead_mm=0.64,
        min_fit_mm=0.15,
        min_ring_mm=0.25,
        min_gap_mm=0.40,
        body_bbox_mm=(-3.81, -1.27, 3.81, 1.27),
        height_mm=8.5,
        nets=["N1", "N2", "N3"],
        value="HDR-3P",
    )
    pads_h, cy_h, sr_h, stored_h = tht_part_to_kicad_specs(
        part,
        vertical=False,
        margin_mm=0.20,
        tht_family="header_2p54",
        lead_range_mm=(2.5, 3.2),
    )
    assert len(pads_h) == 3
    # Horizontal: X varies, Y == 0
    assert math.isclose(pads_h[0]["x"], -2.54, abs_tol=1e-4)
    assert math.isclose(pads_h[2]["x"], 2.54, abs_tol=1e-4)
    assert all(math.isclose(p["y"], 0.0, abs_tol=1e-4) for p in pads_h)
    assert cy_h[2] - cy_h[0] > cy_h[3] - cy_h[1]
    assert sr_h[0] < sr_h[2]
    assert stored_h["tht_family"] == "header_2p54"

    # Original input dict is not mutated
    assert math.isclose(part["pads"][0]["x_rel_mm"], -2.54, abs_tol=1e-4)

    pads_v, cy_v, sr_v, stored_v = tht_part_to_kicad_specs(
        part,
        vertical=True,
        margin_mm=0.25,
        tht_family="header_2p54",
        standoff_mm=0.4,
    )
    # Vertical (+90 deg rotation): Y varies, X == 0
    assert math.isclose(pads_v[0]["y"], -2.54, abs_tol=1e-4)
    assert math.isclose(pads_v[2]["y"], 2.54, abs_tol=1e-4)
    assert all(math.isclose(p["x"], 0.0, abs_tol=1e-4) for p in pads_v)
    assert cy_v[3] - cy_v[1] > cy_v[2] - cy_v[0]
    assert stored_v["standoff_mm"] == 0.4
    assert sr_v[1] < sr_v[3]


def test_board_to_assembly_parts_classification():
    board = Board.create_new()
    n1 = Net(number=1, name="NET_A")
    board.nets = [Net(number=0, name=""), n1]

    def _fp(ref: str, val: str, pads: list[Pad]) -> Footprint:
        fp = Footprint()
        fp.entryName = f"FP_{ref}"
        fp.properties = {"Reference": ref, "Value": val}
        fp.position = Position(X=10.0, Y=10.0)
        fp.pads = pads
        fp.graphicItems.append(FpRect(start=Position(X=-1.0, Y=-1.0), end=Position(X=1.0, Y=1.0), layer="F.CrtYd"))
        return fp

    smd_pad = Pad(number="1", type="smd", shape="rect", position=Position(X=0.0, Y=0.0), size=Position(X=1.0, Y=1.0), layers=["F.Cu"])
    smd_pad.net = n1
    tht_pad = Pad(
        number="2", type="thru_hole", shape="circle", position=Position(X=2.0, Y=0.0),
        size=Position(X=1.8, Y=1.8), drill=DrillDefinition(diameter=1.0), layers=["*.Cu"],
    )
    tht_pad.net = n1
    npth_pad = Pad(
        number="", type="np_thru_hole", shape="circle", position=Position(X=0.0, Y=0.0),
        size=Position(X=3.2, Y=3.2), drill=DrillDefinition(diameter=3.2), layers=["*.Cu"],
    )

    board.footprints = [
        _fp("C1", "100nF", [smd_pad]),
        _fp("J_CONN", "TYPE-C", [smd_pad, tht_pad]),
        _fp("J_HDR", "HDR2", [tht_pad]),
        _fp("MH1", "M3", [npth_pad]),
    ]
    meta = {
        "C1": {"lcsc": "C123", "height_mm": 0.55},
        "J_CONN": {"lcsc": "C456", "height_mm": 3.2, "standoff_mm": 0.1},
    }
    parts = board_to_assembly_parts(board, meta)
    by_ref = {p["refdes"]: p for p in parts}
    assert mount_type(by_ref["C1"]) == "SMD"
    assert mount_type(by_ref["J_CONN"]) == "MIXED"
    assert mount_type(by_ref["J_HDR"]) == "THT"
    assert mount_type(by_ref["MH1"]) == "NPTH"
    assert by_ref["C1"]["lcsc"] == "C123"
    assert by_ref["C1"]["height_mm"] == 0.55
    assert by_ref["J_CONN"]["standoff_mm"] == 0.1

    groups, smt_only = split_assembly(parts, [{"refdes": "C1"}, {"refdes": "J_CONN"}])
    assert [p["refdes"] for p in groups["SMD"]] == ["C1"]
    assert [p["refdes"] for p in groups["MIXED"]] == ["J_CONN"]
    assert [p["refdes"] for p in groups["THT"]] == ["J_HDR"]
    assert [p["refdes"] for p in groups["NPTH"]] == ["MH1"]
    assert [r["refdes"] for r in smt_only] == ["C1"]


def test_audit_tht_lead_budgets_per_part():
    from cloud_pcb.layout_route.kicad_tht_bridge import audit_tht_lead_budgets_per_part

    def _tht_entry(ref: str, fam: str, standoff: float, lead_range: tuple[float, float] | None) -> dict[str, object]:
        d: dict[str, object] = {
            "refdes": ref,
            "tht_family": fam,
            "standoff_mm": standoff,
            "pads": [
                {"num": "1", "type": "thru_hole", "shape": "circle", "w_mm": 1.8, "h_mm": 1.8, "drill_mm": 1.0}
            ],
        }
        if lead_range is not None:
            d["lead_range_mm"] = lead_range
        return d

    parts = [
        # Same family, but TWO distinct parts with different standoff/lead lengths!
        _tht_entry("J1", "hdr", standoff=0.0, lead_range=(2.8, 3.4)),   # PASS (1.04..1.96)
        _tht_entry("J2", "hdr", standoff=1.0, lead_range=(2.8, 3.4)),   # FAIL (low = 2.8 - 1.76 - 1.0 = 0.04 < 0.5)
        _tht_entry("J3", "hdr", standoff=0.0, lead_range=None),         # FAIL (missing spec)
        {"refdes": "R1", "pads": [{"num": "1", "type": "smd", "shape": "rect", "w_mm": 1.0, "h_mm": 1.0, "drill_mm": 0.0}]},
    ]
    res = audit_tht_lead_budgets_per_part(parts, board_thickness_mm=1.6, board_tolerance_mm=0.16, min_protrusion_mm=0.5, max_protrusion_mm=2.5)
    assert res["passed"] is False
    assert res["checked_count"] == 3  # SMD R1 skipped, ALL 3 THT checked!
    assert res["failed_count"] == 2
    assert res["missing_spec_refs"] == ["J3"]
    by_ref = {r["refdes"]: r for r in res["results"]}
    assert by_ref["J1"]["passed"] is True
    assert by_ref["J2"]["passed"] is False
    assert by_ref["J2"]["standoff_range_mm"] == [1.0, 1.0]
    assert by_ref["J3"]["passed"] is False
