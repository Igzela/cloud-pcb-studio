"""Unit tests for board-agnostic role/attribute-driven circuit ERC (UP-005)."""

from __future__ import annotations

from cloud_pcb.verify_gate.circuit_erc import (
    check_bare_snubber_cap,
    check_bom_footprint_consistency,
    check_crystal_load_caps,
    check_dual_supply_backfeed,
    check_gate_pulldown,
    check_ic_decoupling,
    check_inductive_flyback,
    check_ldo_esr_and_dropout,
    check_led_drive_current,
    check_open_drain_pullups,
    check_tvs_standoff,
    run_circuit_erc,
)


def test_dual_supply_backfeed_negative_and_positive():
    # Negative: two power inputs shorted together across a fuse (non-isolating).
    bad_comps = [
        {"refdes": "P_A", "role": "power_input", "pins": [{"number": "1", "role": "power"}, {"number": "2", "role": "gnd"}]},
        {"refdes": "P_B", "role": "power_input", "attrs": {"keyed": False}, "pins": [{"number": "1", "role": "power"}, {"number": "2", "role": "gnd"}]},
        {"refdes": "F_A", "role": "fuse", "pins": [{"number": "1"}, {"number": "2"}]},
    ]
    bad_nets = [
        {"name": "VIN_RAW", "nodes": [("P_A", "1"), ("P_B", "1"), ("F_A", "1")]},
        {"name": "VIN_PROT", "nodes": [("F_A", "2")]},
        {"name": "GND_REF", "role": "gnd", "nodes": [("P_A", "2"), ("P_B", "2")]},
    ]
    hits = check_dual_supply_backfeed(bad_comps, bad_nets)
    rules = {h["rule"] for h in hits}
    assert "DUAL_SUPPLY_BACKFEED" in rules
    assert "UNKEYED_POWER_NO_REVERSE_POLARITY" in rules

    # Positive: OR-ing Schottky diodes isolate both inputs before the shared rail.
    good_comps = [
        {"refdes": "P_A", "role": "power_input", "pins": [{"number": "1", "role": "power"}, {"number": "2", "role": "gnd"}]},
        {"refdes": "P_B", "role": "power_input", "attrs": {"keyed": False}, "pins": [{"number": "1", "role": "power"}, {"number": "2", "role": "gnd"}]},
        {"refdes": "D_A", "role": "schottky", "pins": [{"number": "1", "role": "cathode"}, {"number": "2", "role": "anode"}]},
        {"refdes": "D_B", "role": "schottky", "pins": [{"number": "1", "role": "cathode"}, {"number": "2", "role": "anode"}]},
    ]
    good_nets = [
        {"name": "IN_A", "nodes": [("P_A", "1"), ("D_A", "2")]},
        {"name": "IN_B", "nodes": [("P_B", "1"), ("D_B", "2")]},
        {"name": "MAIN_BUS", "nodes": [("D_A", "1"), ("D_B", "1")]},
        {"name": "GND_REF", "role": "gnd", "nodes": [("P_A", "2"), ("P_B", "2")]},
    ]
    assert check_dual_supply_backfeed(good_comps, good_nets) == []


def test_inductive_flyback_missing_reversed_and_valid():
    base_comps = [
        {"refdes": "M_A", "role": "inductive_load", "pins": [{"number": "1"}, {"number": "2"}]},
        {"refdes": "SW_A", "role": "nmos", "pins": [{"number": "1", "role": "gate"}, {"number": "2", "role": "source"}, {"number": "3", "role": "drain"}]},
    ]
    base_nets = [
        {"name": "SUP_A", "role": "power", "nodes": [("M_A", "1")]},
        {"name": "DRV_SW", "nodes": [("M_A", "2"), ("SW_A", "3")]},
        {"name": "GND_REF", "role": "gnd", "nodes": [("SW_A", "2")]},
    ]
    miss = check_inductive_flyback(base_comps, base_nets)
    assert any(f["rule"] == "MISSING_FLYBACK_DIODE" for f in miss)

    # Reversed diode (cathode on switched node instead of supply).
    rev_comps = base_comps + [
        {"refdes": "D_CL", "role": "schottky", "pins": [{"number": "1", "role": "cathode"}, {"number": "2", "role": "anode"}]}
    ]
    rev_nets = [
        {"name": "SUP_A", "role": "power", "nodes": [("M_A", "1"), ("D_CL", "2")]},
        {"name": "DRV_SW", "nodes": [("M_A", "2"), ("SW_A", "3"), ("D_CL", "1")]},
        {"name": "GND_REF", "role": "gnd", "nodes": [("SW_A", "2")]},
    ]
    rev = check_inductive_flyback(rev_comps, rev_nets)
    assert any(f["rule"] == "FLYBACK_DIODE_REVERSED" for f in rev)

    # Correctly oriented antiparallel clamp diode passes.
    ok_nets = [
        {"name": "SUP_A", "role": "power", "nodes": [("M_A", "1"), ("D_CL", "1")]},
        {"name": "DRV_SW", "nodes": [("M_A", "2"), ("SW_A", "3"), ("D_CL", "2")]},
        {"name": "GND_REF", "role": "gnd", "nodes": [("SW_A", "2")]},
    ]
    assert check_inductive_flyback(rev_comps, ok_nets) == []


def test_gate_pulldown_negative_and_positive():
    comps = [
        {"refdes": "CPU_A", "role": "mcu", "pins": [{"number": "1", "role": "gpio", "electrical_type": "output"}]},
        {"refdes": "RS_G", "role": "resistor", "attrs": {"resistance_ohm": 100.0}, "pins": [{"number": "1"}, {"number": "2"}]},
        {"refdes": "FET_A", "role": "nmos", "pins": [{"number": "1", "role": "gate"}, {"number": "2", "role": "source"}, {"number": "3", "role": "drain"}]},
    ]
    nets = [
        {"name": "CTRL_N", "nodes": [("CPU_A", "1"), ("RS_G", "1")]},
        {"name": "GATE_N", "nodes": [("RS_G", "2"), ("FET_A", "1")]},
        {"name": "GND_REF", "role": "gnd", "nodes": [("FET_A", "2")]},
    ]
    bad = check_gate_pulldown(comps, nets)
    assert any(f["rule"] == "MISSING_GATE_PULLDOWN" for f in bad)

    good_comps = comps + [{"refdes": "R_PD", "role": "resistor", "attrs": {"resistance_ohm": 10000.0}, "pins": [{"number": "1"}, {"number": "2"}]}]
    good_nets = [
        {"name": "CTRL_N", "nodes": [("CPU_A", "1"), ("RS_G", "1"), ("R_PD", "1")]},
        {"name": "GATE_N", "nodes": [("RS_G", "2"), ("FET_A", "1")]},
        {"name": "GND_REF", "role": "gnd", "nodes": [("FET_A", "2"), ("R_PD", "2")]},
    ]
    assert check_gate_pulldown(good_comps, good_nets) == []


def test_ic_decoupling_negative_and_positive():
    comps = [
        {"refdes": "IC_A", "role": "mcu", "pins": [{"number": "1", "role": "vdd", "electrical_type": "power_in"}, {"number": "2", "role": "gnd"}]},
    ]
    nets = [
        {"name": "RAIL_L", "role": "power", "nodes": [("IC_A", "1")]},
        {"name": "GND_REF", "role": "gnd", "nodes": [("IC_A", "2")]},
    ]
    assert any(f["rule"] == "MISSING_IC_DECOUPLING" for f in check_ic_decoupling(comps, nets))

    comps_ok = comps + [{"refdes": "C_DEC", "role": "capacitor", "pins": [{"number": "1"}, {"number": "2"}]}]
    nets_ok = [
        {"name": "RAIL_L", "role": "power", "nodes": [("IC_A", "1"), ("C_DEC", "1")]},
        {"name": "GND_REF", "role": "gnd", "nodes": [("IC_A", "2"), ("C_DEC", "2")]},
    ]
    assert check_ic_decoupling(comps_ok, nets_ok) == []


def test_open_drain_pullups_missing_and_rise_time():
    comps = [
        {"refdes": "CPU_A", "role": "mcu", "pins": [{"number": "1", "role": "i2c_scl", "electrical_type": "open_collector"}]},
    ]
    nets = [
        {"name": "BUS_CLK", "role": "i2c_scl", "bus_cap_pf": 120.0, "max_rise_time_ns": 300.0, "nodes": [("CPU_A", "1")]},
        {"name": "RAIL_L", "role": "power", "nodes": []},
    ]
    assert any(f["rule"] == "MISSING_OPEN_DRAIN_PULLUP" for f in check_open_drain_pullups(comps, nets))

    # 4.7k * 120pF * 0.8473 = 478 ns > 300 ns
    comps_slow = comps + [{"refdes": "R_PU", "role": "resistor", "attrs": {"resistance_ohm": 4700.0}, "pins": [{"number": "1"}, {"number": "2"}]}]
    nets_slow = [
        {"name": "BUS_CLK", "role": "i2c_scl", "bus_cap_pf": 120.0, "max_rise_time_ns": 300.0, "nodes": [("CPU_A", "1"), ("R_PU", "1")]},
        {"name": "RAIL_L", "role": "power", "nodes": [("R_PU", "2")]},
    ]
    assert any(f["rule"] == "OPEN_DRAIN_RISE_TIME_SLOW" for f in check_open_drain_pullups(comps_slow, nets_slow))

    # 2.2k * 120pF * 0.8473 = 224 ns <= 300 ns
    comps_fast = comps + [{"refdes": "R_PU", "role": "resistor", "attrs": {"resistance_ohm": 2200.0}, "pins": [{"number": "1"}, {"number": "2"}]}]
    assert check_open_drain_pullups(comps_fast, nets_slow) == []


def test_ldo_esr_mlcc_instability_and_dropout():
    comps = [
        {
            "refdes": "RG_A",
            "role": "ldo",
            "attrs": {
                "min_esr_ohm": 0.3,
                "max_esr_ohm": 22.0,
                "dropout_v": 1.3,
                "vin_min_v": 4.4,
                "vout_v": 3.3,
                "cout_esr_ohm": 0.02,
            },
            "pins": [{"number": "1", "role": "gnd"}, {"number": "2", "role": "vout"}, {"number": "3", "role": "vin"}],
        }
    ]
    nets = [
        {"name": "IN_BUS", "nodes": [("RG_A", "3")]},
        {"name": "OUT_BUS", "nodes": [("RG_A", "2")]},
        {"name": "GND_REF", "role": "gnd", "nodes": [("RG_A", "1")]},
    ]
    hits = check_ldo_esr_and_dropout(comps, nets)
    rules = {h["rule"] for h in hits}
    assert "LDO_COUT_ESR_TOO_LOW" in rules
    assert "LDO_DROPOUT_MARGIN_FAIL" in rules

    # Also test inferred ESR from pure-MLCC output cap when cout_esr_ohm is omitted.
    comps_mlcc = [
        {
            "refdes": "RG_B",
            "role": "ldo",
            "attrs": {"min_esr_ohm": 0.3, "dropout_v": 0.3, "vin_min_v": 4.5, "vout_v": 3.3},
            "pins": [{"number": "1", "role": "gnd"}, {"number": "2", "role": "vout"}, {"number": "3", "role": "vin"}],
        },
        {
            "refdes": "CO_1",
            "role": "capacitor",
            "attrs": {"cap_type": "mlcc"},
            "pins": [{"number": "1"}, {"number": "2"}],
        },
    ]
    nets_mlcc = [
        {"name": "IN_BUS", "nodes": [("RG_B", "3")]},
        {"name": "OUT_BUS", "nodes": [("RG_B", "2"), ("CO_1", "1")]},
        {"name": "GND_REF", "role": "gnd", "nodes": [("RG_B", "1"), ("CO_1", "2")]},
    ]
    hits_mlcc = check_ldo_esr_and_dropout(comps_mlcc, nets_mlcc)
    assert any(h["rule"] == "LDO_COUT_ESR_TOO_LOW" for h in hits_mlcc)


def test_bom_consistency_and_attribute_checks():
    comps = [
        {
            "refdes": "CN_A",
            "value": "TYPE_X",
            "footprint": "FP_CONN",
            "lcsc": "C00001",
            "mpn": "PART_ACTUAL",
            "attrs": {"pad_count": 10},
            "pins": [{"number": str(i)} for i in range(1, 7)],
        },
        {
            "refdes": "XT_A",
            "role": "crystal",
            "value": "8MHz",
            "footprint": "FP_XTAL",
            "attrs": {"cl_pf": 20.0, "c_stray_pf": 4.0},
            "pins": [{"number": "1"}, {"number": "2"}],
        },
        {"refdes": "CX1", "role": "capacitor", "value": "20pF", "footprint": "0603", "attrs": {"capacitance_pf": 20.0}, "pins": [{"number": "1"}, {"number": "2"}]},
        {"refdes": "CX2", "role": "capacitor", "value": "20pF", "footprint": "0603", "attrs": {"capacitance_pf": 20.0}, "pins": [{"number": "1"}, {"number": "2"}]},
        {"refdes": "LD_A", "role": "led", "value": "GREEN", "footprint": "0805", "attrs": {"vf_min_v": 2.6, "vf_max_v": 3.1, "v_supply_v": 3.3, "series_r_ohm": 1000.0}, "pins": [{"number": "1"}, {"number": "2"}]},
        {"refdes": "TV_A", "role": "tvs", "value": "TVS5V", "footprint": "SMB", "attrs": {"vrwm_v": 5.0, "v_rail_max_v": 5.25}, "pins": [{"number": "1"}, {"number": "2"}]},
        {"refdes": "CS_A", "role": "capacitor", "value": "100nF", "footprint": "0603", "attrs": {"is_snubber": True}, "pins": [{"number": "1"}, {"number": "2"}]},
    ]
    nets = [
        {"name": "X_IN", "nodes": [("XT_A", "1"), ("CX1", "1")]},
        {"name": "X_OUT", "nodes": [("XT_A", "2"), ("CX2", "1")]},
        {"name": "GND_REF", "role": "gnd", "nodes": [("CX1", "2"), ("CX2", "2")]},
        {"name": "SW_HI", "nodes": [("CS_A", "1")]},
        {"name": "SW_LO", "nodes": [("CS_A", "2")]},
    ]
    vendor_cat = {"C00001": {"mpn": "OTHER_PART", "pin_count": 18, "description": ""}}

    bom_hits = check_bom_footprint_consistency(comps, nets, footprint_pad_counts={"CN_A": 18}, vendor_catalog=vendor_cat)
    bom_rules = {h["rule"] for h in bom_hits}
    assert "BOM_FOOTPRINT_PIN_MISMATCH" in bom_rules
    assert "BOM_LCSC_MPN_MISMATCH" in bom_rules
    assert "BOM_CATALOG_PIN_MISMATCH" in bom_rules
    assert "BOM_CATALOG_EMPTY_DESC" in bom_rules

    assert any(h["rule"] == "CRYSTAL_CL_MISMATCH" for h in check_crystal_load_caps(comps, nets))
    assert any(h["rule"] == "LED_CURRENT_TOO_LOW" for h in check_led_drive_current(comps, nets))
    assert any(h["rule"] == "TVS_VRWM_BELOW_RAIL_MAX" for h in check_tvs_standoff(comps, nets))
    assert any(h["rule"] == "BARE_SNUBBER_CAPACITOR" for h in check_bare_snubber_cap(comps, nets))

    agg = run_circuit_erc({"components": comps, "nets": nets}, footprint_pad_counts={"CN_A": 18}, vendor_catalog=vendor_cat)
    assert not agg["passed"]
    assert agg["summary"]["CRITICAL"] >= 1
    assert agg["summary"]["HIGH"] >= 1
