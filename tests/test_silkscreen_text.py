"""Unit tests for vector stroke silkscreen generator (UP-002) and Gerber silkscreen audit (UP-004)."""

from __future__ import annotations

from pathlib import Path

from gerbonara.apertures import CircleAperture, RectangleAperture
from gerbonara.graphic_objects import Flash as GbFlash
from gerbonara.graphic_objects import Line as GbLine
from gerbonara.rs274x import GerberFile as GbGerberFile
from gerbonara.utils import MM
from shapely.geometry import box
from shapely.ops import unary_union

from cloud_pcb.layout_route.silkscreen_text import (
    build_pin1_dot_segments,
    build_plus_marker_segments,
    build_polarity_bar_segments,
    place_component_silkscreen,
    place_label_avoiding_keepouts,
    render_text_segments,
    segments_to_geometry,
    segments_to_gerber_objects,
    segments_to_kicad_fp_line_sexprs,
    segments_to_kicad_fp_lines,
    segments_to_kicad_gr_line_sexprs,
    segments_to_kicad_gr_lines,
    supported_glyphs,
    write_silkscreen_gerber,
)
from cloud_pcb.verify_gate.silkscreen_audit import audit_gerber_silkscreen


def test_font_covers_required_ascii_classes():
    glyphs = supported_glyphs()
    for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+-._/:()":
        assert ch in glyphs, f"Missing glyph {ch!r}"


def test_render_text_and_kicad_gerber_emitters(tmp_path: Path):
    sample = "R12+ab_0/9:(-)"
    segs = render_text_segments(sample, 10.0, 20.0, height_mm=1.0, stroke_width_mm=0.15)
    assert len(segs) > 20

    fp_lines = segments_to_kicad_fp_lines(segs, origin_x=10.0, origin_y=20.0)
    gr_lines = segments_to_kicad_gr_lines(segs)
    assert len(fp_lines) == len(segs)
    assert len(gr_lines) == len(segs)
    assert segments_to_kicad_fp_line_sexprs(segs[:2])[0].startswith("(fp_line ")
    assert segments_to_kicad_gr_line_sexprs(segs[:2])[0].startswith("(gr_line ")

    gb_objs = segments_to_gerber_objects(segs, flip_y_height_mm=50.0)
    assert len(gb_objs) == len(segs)

    out_gbr = write_silkscreen_gerber(segs, tmp_path / "F_SilkS.gbr", flip_y_height_mm=50.0)
    parsed = GbGerberFile.open(out_gbr)
    assert len(parsed.objects) == len(segs)

    # Back-side mirrored rendering produces distinct X coordinates.
    f_segs = render_text_segments("AB", 0.0, 0.0, height_mm=1.0, mirror_x=False)
    b_segs = render_text_segments("AB", 0.0, 0.0, height_mm=1.0, mirror_x=True)
    assert [s.x1 for s in f_segs] != [s.x1 for s in b_segs]


def test_keepout_placement_guarantees_zero_mask_overlap(tmp_path: Path):
    # Create dense pad mask openings right above and inside component body.
    mask_keepout = unary_union(
        [
            box(9.0, 9.0, 11.0, 11.0),
            box(8.0, 7.0, 12.0, 8.8),
            box(11.2, 9.0, 13.0, 11.0),
        ]
    )
    occupied: list[tuple[float, float, float, float]] = []
    placed = place_label_avoiding_keepouts(
        "COMP_A",
        (9.0, 9.0, 11.0, 11.0),
        mask_keepout=mask_keepout,
        board_bounds=(0.0, 0.0, 30.0, 30.0),
        occupied_boxes=occupied,
        height_mm=0.9,
        stroke_width_mm=0.15,
    )
    assert placed is not None
    geom = segments_to_geometry(placed.segments)
    assert mask_keepout.intersection(geom).area == 0.0
    assert len(occupied) == 1

    # Batch placement with polarity bar, pin-1 dot, and plus sign.
    plan = place_component_silkscreen(
        [
            {
                "refdes": "D_A",
                "bbox": (15.0, 15.0, 18.0, 17.0),
                "polarity_bar": {"pad_x": 15.5, "pad_y": 16.0, "pad_w": 0.8, "pad_h": 1.0, "side": "left"},
            },
            {
                "refdes": "IC_A",
                "bbox": (20.0, 15.0, 24.0, 19.0),
                "pin1_dot": {"x": 19.5, "y": 15.5},
                "plus_marker": {"x": 25.0, "y": 16.0},
            },
        ],
        mask_keepout_front=box(15.2, 15.5, 16.0, 16.5),
        board_bounds=(0.0, 0.0, 40.0, 40.0),
    )
    assert not plan.unplaced
    assert plan.mask_overlap_area_mm2 == 0.0
    assert len(build_polarity_bar_segments(0, 0, 1, 1, side="right")) == 1
    assert len(build_pin1_dot_segments(0, 0)) == 8
    assert len(build_plus_marker_segments(0, 0)) == 2

    # Write F_SilkS.gbr + F_Mask.gbr and verify silkscreen_audit PASSES!
    write_silkscreen_gerber(plan.all_segments, tmp_path / "F_SilkS.gbr")
    mask_gb = GbGerberFile()
    mask_gb.objects.append(GbFlash(15.6, 16.0, aperture=RectangleAperture(0.8, 1.0, unit=MM), unit=MM))
    (tmp_path / "F_Mask.gbr").write_bytes(mask_gb.write_to_bytes())

    audit = audit_gerber_silkscreen(
        tmp_path,
        expected_refs={"D_A": (15.0, 15.0, 18.0, 17.0), "IC_A": (20.0, 15.0, 24.0, 19.0)},
        polarized_regions={"D_A": (15.0, 15.0, 18.0, 17.0)},
    )
    assert audit["passed"], f"Unexpected silkscreen audit failure: {audit['findings']}"
    assert audit["mask_overlap_mm2"] == 0.0


def test_silkscreen_audit_rejects_rect_only_vacuous_pass(tmp_path: Path):
    # Only a closed 4-edge component outline rectangle, zero text glyphs, 0 mm² mask overlap.
    silk_gb = GbGerberFile()
    ap = CircleAperture(0.15, unit=MM)
    rect_pts = [(5.0, 5.0), (10.0, 5.0), (10.0, 8.0), (5.0, 8.0)]
    for i in range(4):
        x1, y1 = rect_pts[i]
        x2, y2 = rect_pts[(i + 1) % 4]
        silk_gb.objects.append(GbLine(x1, y1, x2, y2, aperture=ap, unit=MM))
    (tmp_path / "F_SilkS.gbr").write_bytes(silk_gb.write_to_bytes())

    mask_gb = GbGerberFile()
    mask_gb.objects.append(GbFlash(25.0, 25.0, aperture=RectangleAperture(1.0, 1.0, unit=MM), unit=MM))
    (tmp_path / "F_Mask.gbr").write_bytes(mask_gb.write_to_bytes())

    res = audit_gerber_silkscreen(tmp_path, expected_refs=["R_A"])
    assert not res["passed"]
    codes = {f["code"] for f in res["findings"]}
    assert "FRONT_SILK_OUTLINES_ONLY" in codes
    assert res["mask_overlap_mm2"] == 0.0


def test_silkscreen_audit_rejects_mask_overlap(tmp_path: Path):
    segs = render_text_segments("AB", 10.0, 10.0, height_mm=1.2, stroke_width_mm=0.2)
    write_silkscreen_gerber(segs, tmp_path / "F_SilkS.gbr")
    mask_gb = GbGerberFile()
    mask_gb.objects.append(GbFlash(10.0, 10.0, aperture=RectangleAperture(2.0, 2.0, unit=MM), unit=MM))
    (tmp_path / "F_Mask.gbr").write_bytes(mask_gb.write_to_bytes())

    res = audit_gerber_silkscreen(tmp_path)
    assert not res["passed"]
    assert res["mask_overlap_mm2"] > 0.0
    assert any(f["code"] == "FRONT_SILK_MASK_OVERLAP" for f in res["findings"])


def test_silkscreen_audit_rejects_clipped_orthogonal_only_dashes(tmp_path: Path):
    silk_gb = GbGerberFile()
    ap = CircleAperture(0.14, unit=MM)
    # Clipped horizontal/vertical outline dashes (no intact 4-edge rect, 0 diagonals, 0 arcs).
    dashes = [
        (2.0, 2.0, 2.5, 2.0),
        (4.0, 2.0, 6.0, 2.0),
        (6.0, 4.0, 4.0, 4.0),
        (2.0, 2.0, 2.0, 4.0),
    ]
    for x1, y1, x2, y2 in dashes:
        silk_gb.objects.append(GbLine(x1, y1, x2, y2, aperture=ap, unit=MM))
    (tmp_path / "F_SilkS.gbr").write_bytes(silk_gb.write_to_bytes())

    mask_gb = GbGerberFile()
    mask_gb.objects.append(GbFlash(20.0, 20.0, aperture=RectangleAperture(1.0, 1.0, unit=MM), unit=MM))
    (tmp_path / "F_Mask.gbr").write_bytes(mask_gb.write_to_bytes())

    res = audit_gerber_silkscreen(tmp_path)
    assert not res["passed"]
    assert res["mask_overlap_mm2"] == 0.0
    assert any(f["code"] == "FRONT_SILK_NO_GLYPH_STROKES" for f in res["findings"])

