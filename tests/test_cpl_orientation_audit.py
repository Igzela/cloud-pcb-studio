"""Unit tests for polarized component & JLCPCB CPL orientation auditor (UP-007)."""

from __future__ import annotations

from pathlib import Path

from cloud_pcb.verify_gate.cpl_orientation_audit import (
    apply_cpl_rotation_offsets,
    audit_cpl_orientation,
    render_orientation_overlay_svg,
)


def test_cpl_orientation_catches_reversed_led_pad1_polarity(tmp_path: Path):
    footprints = [
        {
            "refdes": "IND_A",
            "category": "led",
            "package": "LED_0805",
            "x": 10.0,
            "y": 15.0,
            "rotation_deg": 0.0,
            "pads": [
                {"number": "1", "x": 9.0, "y": 15.0, "role": "anode"},  # Reversed vs cathode-first!
                {"number": "2", "x": 11.0, "y": 15.0, "role": "cathode"},
            ],
            "silk_markers": [],  # Missing cathode bar too!
        }
    ]
    cpl_rows = [
        {"Designator": "IND_A", "Mid X": "10.0mm", "Mid Y": "15.0mm", "Layer": "Top", "Rotation": "0.0"}
    ]
    offsets = {"by_package": {"LED_0805": 0.0}}

    res = audit_cpl_orientation(cpl_rows, footprints, rotation_offsets=offsets)
    assert not res["passed"]
    codes = {f["code"] for f in res["findings"]}
    assert "REVERSED_PAD1_POLARITY" in codes
    assert "MISSING_POLARITY_SILK_MARKER" in codes

    svg_out = render_orientation_overlay_svg(footprints, cpl_rows, tmp_path / "overlay.svg", findings=res["findings"])
    assert svg_out.exists()
    svg_txt = svg_out.read_text(encoding="utf-8")
    assert "#ef4444" in svg_txt  # Highlighted failing component


def test_cpl_orientation_catches_rotation_offset_and_position_mismatch(tmp_path: Path):
    csv_path = tmp_path / "cpl.csv"
    csv_path.write_text(
        "Designator,Mid X,Mid Y,Layer,Rotation\n"
        "IC_A,20.0mm,20.0mm,Top,0.0\n"
        "D_A,31.0mm,20.0mm,Top,0.0\n",
        encoding="utf-8",
    )
    footprints = [
        {
            "refdes": "IC_A",
            "category": "ic",
            "package": "LQFP-48",
            "x": 20.0,
            "y": 20.0,
            "rotation_deg": 0.0,
            "pads": [{"number": "1", "x": 16.0, "y": 16.0, "role": "pin1"}],
            "silk_markers": [{"kind": "circle", "x": 15.6, "y": 15.6}],
        },
        {
            "refdes": "D_A",
            "category": "diode",
            "package": "SMA",
            "x": 30.0,
            "y": 20.0,
            "rotation_deg": 0.0,
            "pads": [
                {"number": "1", "x": 28.0, "y": 20.0, "role": "cathode"},
                {"number": "2", "x": 32.0, "y": 20.0, "role": "anode"},
            ],
            "silk_markers": [{"kind": "line", "x1": 27.5, "y1": 19.0, "x2": 27.5, "y2": 21.0}],
        },
    ]
    offsets = {"by_package": {"LQFP-48": 90.0, "SMA": 180.0}}

    res = audit_cpl_orientation(csv_path, footprints, rotation_offsets=offsets)
    assert not res["passed"]
    codes = {f["code"] for f in res["findings"]}
    assert "CPL_ROTATION_MISMATCH" in codes
    assert "CPL_POSITION_MISMATCH" in codes

    # Apply deterministic offsets + fix position -> PASS!
    meta = {
        "IC_A": {"category": "ic", "package": "LQFP-48"},
        "D_A": {"category": "diode", "package": "SMA"},
    }
    fixed_cpl = apply_cpl_rotation_offsets(
        [
            {"refdes": "IC_A", "x": 20.0, "y": 20.0, "layer": "Top", "rotation_deg": 0.0},
            {"refdes": "D_A", "x": 30.0, "y": 20.0, "layer": "Top", "rotation_deg": 0.0},
        ],
        meta,
        offsets,
    )
    ok = audit_cpl_orientation(fixed_cpl, footprints, component_meta=meta, rotation_offsets=offsets)
    assert ok["passed"], f"Unexpected CPL failure: {ok['findings']}"


def test_cpl_orientation_accepts_kicad_pcb_file(tmp_path: Path):
    pcb = tmp_path / "sample.kicad_pcb"
    pcb.write_text(
        """(kicad_pcb (version 20221018) (generator "test")
  (layers (0 "F.Cu" signal) (37 "F.SilkS" user))
  (footprint "LED_0603" (layer "F.Cu") (at 10 10 0)
    (fp_text reference "LD_X" (at 0 -1.2) (layer "F.SilkS"))
    (fp_line (start -1.4 -0.6) (end -1.4 0.6) (layer "F.SilkS") (width 0.15))
    (pad "1" smd rect (at -0.8 0) (size 0.8 0.9) (layers "F.Cu" "F.Mask"))
    (pad "2" smd rect (at 0.8 0) (size 0.8 0.9) (layers "F.Cu" "F.Mask"))
  )
)
""",
        encoding="utf-8",
    )
    res = audit_cpl_orientation(
        [{"refdes": "LD_X", "x": 10.0, "y": 10.0, "layer": "Top", "rotation_deg": 180.0}],
        pcb,
        component_meta={"LD_X": {"category": "led", "pad1_role": "cathode", "expected_offset_deg": 180.0}},
    )
    assert res["passed"], f"Unexpected failure: {res['findings']}"
