"""Unit tests for KiCad schematic and SVG overlap auditor (UP-003)."""

from __future__ import annotations

from pathlib import Path

from cloud_pcb.layout_route.kicad_sch_export import SchComponent, SchNet, SchPin, export_kicad_schematic
from cloud_pcb.verify_gate.schematic_audit import audit_kicad_schematic, audit_svg_overlaps


def test_rejects_pinless_dummy_schematic_and_floating_labels(tmp_path: Path):
    dummy_sch = tmp_path / "dummy.kicad_sch"
    dummy_sch.write_text(
        """(kicad_sch (version 20231120) (generator "dummy")
  (paper "A4")
  (lib_symbols
    (symbol "Custom:Placeholder_Box" (in_bom yes) (on_board yes)
      (symbol "Placeholder_Box_0_1"
        (rectangle (start -5 5) (end 5 -5) (stroke (width 0.25)) (fill (type none)))
      )
    )
  )
  (symbol (lib_id "Custom:Placeholder_Box") (at 50 50 0) (unit 1)
    (uuid 00000000-0000-0000-0000-000000000001)
    (property "Reference" "IC_A" (at 50 42 0))
    (property "Value" "DUMMY" (at 50 58 0))
    (property "Footprint" "PKG_DUMMY" (at 50 50 0))
  )
  (global_label "NET_ORPHAN" (shape passive) (at 120 120 0)
    (uuid 00000000-0000-0000-0000-000000000002)
  )
  (sheet_instances (path "/" (page "1")))
)
""",
        encoding="utf-8",
    )

    res = audit_kicad_schematic(
        dummy_sch,
        netlist={"nets": [{"name": "NET_ORPHAN", "nodes": [("IC_A", "1"), ("R_MISSING", "1")]}]},
    )
    assert not res["passed"]
    codes = {f["code"] for f in res["findings"]}
    assert "PINLESS_LIB_SYMBOL" in codes
    assert "PINLESS_PLACED_SYMBOL" in codes
    assert "FLOATING_LABEL" in codes
    assert "NETLIST_MISSING_REFDES" in codes
    assert res["counts"]["pinless_lib_symbols"] == 1
    assert res["counts"]["floating_labels"] == 1


def test_schematic_audit_detects_netlist_pin_and_member_mismatch(tmp_path: Path):
    sch = tmp_path / "good.kicad_sch"
    components = [
        SchComponent("R_A", "1k", [SchPin("1"), SchPin("2")], footprint="FP_2P"),
        SchComponent("R_B", "1k", [SchPin("1"), SchPin("2")], footprint="FP_2P"),
    ]
    nets = [
        SchNet("NET_A", [("R_A", "1"), ("R_B", "1")]),
        SchNet("NET_B", [("R_A", "2"), ("R_B", "2")]),
    ]
    export_kicad_schematic(components, nets, sch)

    # Matching netlist passes.
    ok = audit_kicad_schematic(sch, netlist={"nets": [{"name": n.name, "nodes": n.nodes} for n in nets]})
    assert ok["passed"], ok["findings"]

    # Swapped net member fails.
    bad_nets = [
        {"name": "NET_A", "nodes": [("R_A", "1"), ("R_B", "2")]},
        {"name": "NET_B", "nodes": [("R_A", "2"), ("R_B", "1")]},
    ]
    bad = audit_kicad_schematic(sch, netlist={"nets": bad_nets})
    assert not bad["passed"]
    assert any(f["code"] == "NETLIST_NET_MISMATCH" for f in bad["findings"])


def test_svg_audit_catches_matplotlib_glyph_group_overlaps_and_border_clip(tmp_path: Path):
    svg = tmp_path / "overlap_glyphs.svg"
    svg.write_text(
        """<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 200 120">
  <defs>
    <path id="GlyphA" d="M 0 0 L 200 0 L 200 100 L 0 100 Z"/>
  </defs>
  <rect id="bg" x="0" y="0" width="200" height="120" fill="#fff" stroke="#fff"/>
  <rect id="frame_1" x="20" y="20" width="120" height="70" fill="none" stroke="#000"/>
  <g id="text_1" transform="translate(40 50) scale(0.1 -0.1)">
    <use xlink:href="#GlyphA"/>
  </g>
  <g id="text_2" transform="translate(50 52) scale(0.1 -0.1)">
    <use xlink:href="#GlyphA"/>
  </g>
  <g id="text_3">
    <path d="M 130 30 L 155 30 L 155 42 L 130 42 Z"/>
  </g>
  <g id="text_4">
    <path d="M 190 10 L 215 10 L 215 22 L 190 22 Z"/>
  </g>
</svg>
""",
        encoding="utf-8",
    )

    res = audit_svg_overlaps(svg)
    assert not res["passed"]
    assert res["text_elements"] == 0
    assert res["glyph_text_groups"] == 4
    assert len(res["text_overlaps"]) >= 1
    assert any({o["a_id"], o["b_id"]} == {"text_1", "text_2"} for o in res["text_overlaps"])
    assert any(c["text_id"] == "text_3" and c["box_id"] == "frame_1" for c in res["border_collisions"])
    assert any(vc["text_id"] == "text_4" and "right" in vc["clipped_sides"] for vc in res["viewbox_clips"])


def test_svg_audit_clean_standard_text_passes(tmp_path: Path):
    svg = tmp_path / "clean.svg"
    svg.write_text(
        """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 200">
  <rect x="0" y="0" width="300" height="200" fill="#fff" stroke="#ccc"/>
  <rect x="20" y="20" width="260" height="160" fill="none" stroke="#333"/>
  <text x="40" y="60" font-size="12">R_A 10k</text>
  <text x="40" y="100" font-size="12">C_A 100nF</text>
  <text x="180" y="100" font-size="12">IC_A</text>
</svg>
""",
        encoding="utf-8",
    )
    res = audit_svg_overlaps(svg, expected_refdes=["R_A", "C_A", "IC_A"])
    assert res["passed"], f"Unexpected SVG failures: {res['findings']}"
    assert res["text_elements"] == 3
    assert res["text_overlaps"] == []
    assert res["border_collisions"] == []
    assert res["viewbox_clips"] == []


def test_svg_audit_respects_defs_path_scale_transform(tmp_path: Path):
    svg = tmp_path / "mpl_scaled.svg"
    svg.write_text(
        """<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 200 100">
  <g id="text_1" transform="translate(20 30) scale(0.1 -0.1)">
    <defs>
      <path id="GlyphScaled" d="M 0 0 L 6400 0 L 6400 4000 L 0 4000 Z" transform="scale(0.015625)"/>
    </defs>
    <use xlink:href="#GlyphScaled" transform="translate(0 0)"/>
  </g>
  <g id="text_2" transform="translate(60 30) scale(0.1 -0.1)">
    <use xlink:href="#GlyphScaled" transform="translate(0 0)"/>
  </g>
</svg>
""",
        encoding="utf-8",
    )
    # Scaled width is 6400 * 0.015625 * 0.1 = 10 px, so x=[20..30] and x=[60..70] do NOT overlap or clip.
    res = audit_svg_overlaps(svg)
    assert res["passed"], f"Scaled matplotlib glyphs falsely flagged: {res['findings']}"
    assert res["glyph_text_groups"] == 2
    assert res["text_overlaps"] == []
    assert res["viewbox_clips"] == []

