"""Unit test verifying visual_inspect handles routed Excellon slots (gerbonara Line)."""

from __future__ import annotations

from pathlib import Path

from gerbonara.apertures import CircleAperture
from gerbonara.excellon import ExcellonFile, ExcellonTool
from gerbonara.graphic_objects import Flash as GbFlash
from gerbonara.graphic_objects import Line as GbLine
from gerbonara.graphic_objects import Line as GbEdgeLine
from gerbonara.rs274x import GerberFile as GbGerberFile
from gerbonara.utils import MM

from cloud_pcb.verify_gate.visual_inspect import render_composite_board_png


def test_render_composite_board_png_supports_excellon_slots(tmp_path: Path) -> None:
    # Minimal Edge_Cuts.gbr (20 x 15 mm rectangle).
    edge_gb = GbGerberFile()
    edge_ap = CircleAperture(0.1, unit=MM)
    corners = [(0.0, 0.0), (20.0, 0.0), (20.0, 15.0), (0.0, 15.0)]
    for i in range(4):
        x1, y1 = corners[i]
        x2, y2 = corners[(i + 1) % 4]
        edge_gb.objects.append(GbEdgeLine(x1, y1, x2, y2, aperture=edge_ap, unit=MM))
    (tmp_path / "Edge_Cuts.gbr").write_bytes(edge_gb.write_to_bytes())

    # Minimal F_Cu.gbr with one trace so pygerber renders a valid copper fragment.
    cu_gb = GbGerberFile()
    cu_gb.objects.append(GbEdgeLine(3.0, 7.5, 17.0, 7.5, aperture=CircleAperture(0.5, unit=MM), unit=MM))
    (tmp_path / "F_Cu.gbr").write_bytes(cu_gb.write_to_bytes())

    # PTH.drl containing BOTH a standard round Flash hole and a routed oval Line slot.
    ex = ExcellonFile()
    drill_tool = ExcellonTool(diameter=0.8, plated=True, unit=MM)
    slot_tool = ExcellonTool(diameter=0.6, plated=True, unit=MM)
    ex.objects.append(GbFlash(5.0, 7.5, aperture=drill_tool, unit=MM))
    ex.objects.append(GbLine(12.0, 6.0, 12.0, 9.0, aperture=slot_tool, unit=MM))
    (tmp_path / "PTH.drl").write_bytes(ex.write_to_bytes())

    # Confirm gerbonara reads back a Line slot from disk.
    reloaded = ExcellonFile.open(tmp_path / "PTH.drl")
    assert any(isinstance(obj, GbFlash) for obj in reloaded.objects)
    assert any(isinstance(obj, GbLine) for obj in reloaded.objects)

    out_png = tmp_path / "top.png"
    meta = render_composite_board_png(
        tmp_path,
        out_png,
        copper_layer="F_Cu.gbr",
        mask_layer=None,
        silk_layer=None,
        width_px=600,
    )
    assert out_png.exists()
    assert meta["non_blank"] is True
    assert meta["width_px"] == 600


def test_compute_min_annular_ring_supports_excellon_slots(tmp_path: Path) -> None:
    from gerbonara.apertures import ObroundAperture
    from cloud_pcb.verify_gate.gerber_drc import _compute_min_annular_ring

    ex = ExcellonFile()
    slot_tool = ExcellonTool(diameter=0.6, plated=True, unit=MM)
    round_tool = ExcellonTool(diameter=0.3, plated=True, unit=MM)
    ex.objects.append(GbLine(1.85, 10.0, 2.45, 10.0, aperture=slot_tool, unit=MM))  # 1.2 x 0.6 slot centered at (2.15, 10)
    ex.objects.append(GbFlash(8.0, 10.0, aperture=round_tool, unit=MM))
    (tmp_path / "PTH.drl").write_bytes(ex.write_to_bytes())
    reloaded = ExcellonFile.open(tmp_path / "PTH.drl")

    # Matching 1.6 x 1.0 obround pad + 0.6 round via pad -> min annular ring = 0.15 mm (PASS).
    good_flashes = [
        GbFlash(2.15, 10.0, aperture=ObroundAperture(1.6, 1.0, unit=MM), unit=MM),
        GbFlash(8.0, 10.0, aperture=CircleAperture(0.6, unit=MM), unit=MM),
    ]
    min_ar, viols = _compute_min_annular_ring(reloaded, good_flashes, good_flashes)
    assert min_ar is not None and abs(min_ar - 0.15) < 0.01
    assert viols == []

    # Rotated 1.0 x 1.6 obround pad leaves slot protruding -> violation caught!
    bad_flashes = [
        GbFlash(2.15, 10.0, aperture=ObroundAperture(1.0, 1.6, unit=MM), unit=MM),
        GbFlash(8.0, 10.0, aperture=CircleAperture(0.6, unit=MM), unit=MM),
    ]
    bad_ar, bad_viols = _compute_min_annular_ring(reloaded, bad_flashes, [])
    assert bad_ar is not None and bad_ar < 0.0
    assert len(bad_viols) == 1

