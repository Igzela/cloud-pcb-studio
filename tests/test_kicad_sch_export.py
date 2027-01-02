"""Unit tests for board-agnostic KiCad 8 schematic exporter (UP-001)."""

from __future__ import annotations

from pathlib import Path

from kiutils.utils.sexpr import parse_sexp
import pytest

from cloud_pcb.layout_route.kicad_sch_export import (
    KICAD8_SCH_VERSION,
    SchComponent,
    SchNet,
    SchPin,
    export_kicad_schematic,
)
from cloud_pcb.verify_gate.schematic_audit import audit_kicad_schematic


def _sample_design():
    components = [
        SchComponent(
            refdes="RG_A",
            value="REG_3V3",
            footprint="PKG_REG_3",
            block="Power",
            pins=[
                SchPin("1", "GND", "power_in", side="bottom"),
                SchPin("2", "VOUT", "power_out", side="right"),
                SchPin("3", "VIN", "power_in", side="left"),
            ],
        ),
        SchComponent(
            refdes="CP_A",
            value="10uF",
            footprint="PKG_0603",
            block="Power",
            pins=[
                SchPin("1", "1", "passive"),
                SchPin("2", "2", "passive"),
            ],
        ),
        SchComponent(
            refdes="IC_A",
            value="CTRL_A",
            footprint="PKG_QFP8",
            block="Logic",
            pins=[
                SchPin("1", "VDD", "power_in"),
                SchPin("2", "VSS", "power_in"),
                SchPin("3", "IO0", "bidirectional"),
                SchPin("4", "IO1", "bidirectional"),
                SchPin("5", "NC_A", "no_connect"),
            ],
        ),
        SchComponent(
            refdes="RS_A",
            value="10k",
            footprint="PKG_0603",
            block="Logic",
            pins=[
                SchPin("1", "1", "passive"),
                SchPin("2", "2", "passive"),
            ],
        ),
    ]
    nets = [
        SchNet("RAIL_IN", [("RG_A", "3")]),
        SchNet("RAIL_LOGIC", [("RG_A", "2"), ("CP_A", "1"), ("IC_A", "1"), ("RS_A", "1")], is_power=True),
        SchNet("REF_GND", [("RG_A", "1"), ("CP_A", "2"), ("IC_A", "2")], is_power=True),
        SchNet("SIG_BUS", [("IC_A", "3"), ("RS_A", "2")]),
    ]
    return components, nets


def test_export_kicad8_valid_sexp_and_connectivity(tmp_path: Path):
    components, nets = _sample_design()
    out = tmp_path / "board.kicad_sch"

    res = export_kicad_schematic(
        components,
        nets,
        out,
        title="Sample Control Board",
        rev="1.2",
        project_name="sample_proj",
    )

    assert out.exists()
    assert res.version == KICAD8_SCH_VERSION
    assert res.symbol_count == 4
    assert res.lib_symbol_count == 3  # CP_A and RS_A share PKG_0603 2-pin symbol
    assert res.pin_count == 12
    assert res.wire_count == 10
    assert res.label_count == 10
    assert res.no_connect_count == 2  # IC_A.4 and IC_A.5 unconnected

    text = out.read_text(encoding="utf-8")
    assert "(version 20231120)" in text
    assert "(sheet_instances" in text
    assert "(symbol_instances" in text
    assert "(no_connect " in text
    assert "(global_label " in text
    assert "(pin " in text
    assert "(wire " in text

    # Parses cleanly with kiutils S-expression parser.
    root = parse_sexp(text)
    assert root[0] == "kicad_sch"

    # Cross-check with schematic_audit: must PASS with full netlist equivalence!
    audit = audit_kicad_schematic(out, netlist={"nets": [{"name": n.name, "nodes": n.nodes} for n in nets]})
    assert audit["passed"], f"Unexpected audit failures: {audit['findings']}"
    assert audit["counts"]["pinless_lib_symbols"] == 0
    assert audit["counts"]["floating_labels"] == 0
    assert audit["counts"]["unconnected_pins"] == 0


def test_export_kicad_schematic_supports_dict_inputs_and_local_labels(tmp_path: Path):
    out = tmp_path / "local.kicad_sch"
    components = [
        {
            "refdes": "R_A",
            "value": "4.7k",
            "footprint": "FP_2P",
            "block": "IO",
            "pins": [
                {"number": "1", "name": "1", "type": "passive", "net": "NET_1"},
                {"number": "2", "name": "2", "type": "passive", "net": "NET_2"},
            ],
        },
        {
            "refdes": "R_B",
            "value": "4.7k",
            "footprint": "FP_2P",
            "block": "IO",
            "pins": [
                {"number": "1", "name": "1", "type": "passive", "net": "NET_1"},
                {"number": "2", "name": "2", "type": "passive", "net": "NET_2"},
            ],
        },
    ]
    res = export_kicad_schematic(components, out_path=out, label_kind="local")
    assert res.label_count == 4
    text = out.read_text(encoding="utf-8")
    assert "(label \"NET_1\"" in text
    assert "(global_label " not in text
    audit = audit_kicad_schematic(out)
    assert audit["passed"], audit["findings"]


def test_export_rejects_pinless_component_and_invalid_type(tmp_path: Path):
    with pytest.raises(ValueError, match="at least one real pin"):
        SchComponent(refdes="X_BAD", value="Empty", pins=[])

    with pytest.raises(ValueError, match="Invalid electrical_type"):
        SchPin(number="1", name="A", electrical_type="bogus_type")

    with pytest.raises(ValueError, match="out_path is required"):
        export_kicad_schematic(
            [SchComponent("R_X", "1k", [SchPin("1"), SchPin("2")])],
            out_path=None,
        )
