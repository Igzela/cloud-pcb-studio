"""Unit tests for PDN, inner-plane fill/antipad, stitching via, and coupling auditor (UP-006)."""

from __future__ import annotations

from pathlib import Path

from cloud_pcb.verify_gate.pdn_plane_audit import audit_pdn_and_planes, ipc2221_min_width_mm


def _make_pcb(
    *,
    filled_zone: bool = True,
    connect_pads_mode: str = "thermal",
    distant_smd_pad: bool = False,
    foreign_via_inside_zone: bool = False,
    narrow_power_trace: bool = False,
    small_mount_hole: bool = False,
    close_analog_trace: bool = False,
) -> str:
    fill_block = ""
    if filled_zone:
        if foreign_via_inside_zone:
            # Solid filled square covering (20, 20) where foreign-net via sits (dropped antipad!).
            fill_block = """
    (filled_polygon (layer "In1.Cu")
      (pts (xy 0 0) (xy 40 0) (xy 40 30) (xy 0 30))
    )"""
        else:
            # Keyhole polygon cutting out around (20, 20) or excluding it from filled copper.
            fill_block = """
    (filled_polygon (layer "In1.Cu")
      (pts (xy 0 0) (xy 15 0) (xy 15 30) (xy 0 30))
    )
    (filled_polygon (layer "In1.Cu")
      (pts (xy 25 0) (xy 40 0) (xy 40 30) (xy 25 30))
    )"""

    connect_sexpr = "(connect_pads yes (clearance 0.2))" if connect_pads_mode == "yes" else "(connect_pads (clearance 0.2))"
    smd_x = 32.0 if distant_smd_pad else 11.2
    pwr_w = 0.2 if narrow_power_trace else 0.8
    mh_half = 2.2 if small_mount_hole else 3.2
    ana_y = 5.35 if close_analog_trace else 8.0

    return f"""(kicad_pcb (version 20221018) (generator "test")
  (layers
    (0 "F.Cu" signal)
    (1 "In1.Cu" power)
    (31 "B.Cu" signal)
    (37 "F.SilkS" user)
    (44 "Edge.Cuts" user)
    (47 "F.CrtYd" user)
  )
  (net 0 "")
  (net 1 "REF_GND")
  (net 2 "PWR_BUS")
  (net 3 "SIG_ANA")
  (footprint "FP_SMD" (layer "F.Cu") (at {smd_x} 10 0)
    (fp_text reference "CP_A" (at 0 -1.5) (layer "F.SilkS"))
    (pad "1" smd rect (at 0 0) (size 0.8 0.9) (layers "F.Cu" "F.Mask") (net 1 "REF_GND"))
  )
  (footprint "FP_HDR" (layer "F.Cu") (at 5 15 0)
    (fp_text reference "HD_A" (at 0 -2) (layer "F.SilkS"))
    (pad "1" thru_hole circle (at 0 0) (size 1.7 1.7) (drill 1.0) (layers *.Cu *.Mask) (net 1 "REF_GND"))
  )
  (footprint "FP_MH" (layer "F.Cu") (at 36 26 0)
    (fp_text reference "MH_A" (at 0 -4) (layer "F.SilkS"))
    (fp_line (start {-mh_half} {-mh_half}) (end {mh_half} {mh_half}) (layer "F.CrtYd") (width 0.05))
    (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2) (layers *.Cu *.Mask))
  )
  (via (at 10 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1))
  (via (at 20 20) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 2))
  (segment (start 5 5) (end 20 5) (width {pwr_w}) (layer "B.Cu") (net 2))
  (segment (start 5 {ana_y}) (end 20 {ana_y}) (width 0.2) (layer "B.Cu") (net 3))
  (zone (net 1) (net_name "REF_GND") (layer "In1.Cu") (tstamp 00000000-0000-0000-0000-000000000001)
    (hatch edge 0.508)
    {connect_sexpr}
    (min_thickness 0.25)
    (fill yes (thermal_gap 0.3) (thermal_bridge_width 0.35))
    (polygon (pts (xy 0 0) (xy 40 0) (xy 40 30) (xy 0 30))){fill_block}
  )
)
"""


def test_pdn_audit_passes_clean_filled_stitched_board(tmp_path: Path):
    pcb = tmp_path / "clean.kicad_pcb"
    pcb.write_text(_make_pcb(), encoding="utf-8")

    res = audit_pdn_and_planes(
        pcb,
        max_pad_via_dist_mm=5.0,
        net_currents_a={"PWR_BUS": 1.0},
        analog_nets=["SIG_ANA"],
        power_or_clock_nets=["PWR_BUS"],
        min_analog_power_clearance_mm=0.40,
    )
    assert res["passed"], f"Unexpected PDN failures: {res['findings']}"
    assert res["zones"][0]["filled_polygon_count"] == 2
    assert res["plane_stitching"]["REF_GND"]["via_count"] == 1
    assert res["plane_stitching"]["REF_GND"]["max_euclidean_mm"] <= 1.5
    assert ipc2221_min_width_mm(1.0) > 0.25


def test_pdn_audit_catches_unfilled_zone_and_distant_pad(tmp_path: Path):
    pcb = tmp_path / "bad_zone.kicad_pcb"
    pcb.write_text(_make_pcb(filled_zone=False, distant_smd_pad=True, connect_pads_mode="yes"), encoding="utf-8")

    res = audit_pdn_and_planes(pcb, max_pad_via_dist_mm=5.0)
    assert not res["passed"]
    codes = {f["code"] for f in res["findings"]}
    assert "ZONE_UNFILLED" in codes
    assert "PLANE_STITCH_DISTANCE_FAIL" in codes
    assert "INNER_PLANE_NO_THERMAL_RELIEF" in codes
    assert res["plane_stitching"]["REF_GND"]["max_euclidean_mm"] > 20.0


def test_pdn_audit_catches_antipad_short_narrow_trace_keepout_and_coupling(tmp_path: Path):
    pcb = tmp_path / "bad_details.kicad_pcb"
    pcb.write_text(
        _make_pcb(
            filled_zone=True,
            foreign_via_inside_zone=True,
            narrow_power_trace=True,
            small_mount_hole=True,
            close_analog_trace=True,
        ),
        encoding="utf-8",
    )

    res = audit_pdn_and_planes(
        pcb,
        net_currents_a={"PWR_BUS": 1.2},
        mounting_hole_min_keepout_radius_mm=3.0,
        analog_nets=["SIG_ANA"],
        power_or_clock_nets=["PWR_BUS"],
        min_analog_power_clearance_mm=0.40,
    )
    assert not res["passed"]
    codes = {f["code"] for f in res["findings"]}
    assert "ZONE_ANTIPAD_MISSING" in codes
    assert "TRACE_TOO_NARROW_FOR_CURRENT" in codes
    assert "MOUNTING_HOLE_KEEPOUT_SMALL" in codes
    assert "ANALOG_COUPLING_CLEARANCE_LOW" in codes
