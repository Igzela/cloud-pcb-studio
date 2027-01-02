"""Unit tests for Gerber + Excellon inner-plane clearance and polarity audit (UP-011)."""

from __future__ import annotations

from pathlib import Path

from gerbonara.apertures import CircleAperture, ExcellonTool
from gerbonara.excellon import ExcellonFile
from gerbonara.graphic_objects import Flash, Region
from gerbonara.rs274x import GerberFile
from gerbonara.utils import MM
from shapely.geometry import Point, Polygon

from cloud_pcb.layout_route.plane_and_pdn import export_pure_lpd_plane_gerber_objects
from cloud_pcb.verify_gate.inner_plane_clearance_audit import audit_inner_plane_clearances


def _write_drl(path: Path, holes: list[tuple[float, float, float]], *, plated: bool) -> None:
    ef = ExcellonFile(objects=[Flash(x, y, ExcellonTool(d, plated=plated, unit=MM), unit=MM) for x, y, d in holes])
    ef.save(path)


def test_pure_lpd_plane_passes_clearances(tmp_path: Path):
    base = Polygon([(0.5, 0.5), (29.5, 0.5), (29.5, 19.5), (0.5, 19.5)])
    # Cut NPTH clearance (r=1.0+0.35=1.35) and foreign PTH clearance (r=0.5+0.40=0.90)
    plane = base.difference(Point(5.0, 5.0).buffer(1.35, resolution=24)).difference(
        Point(15.0, 10.0).buffer(0.90, resolution=24)
    )
    gf = GerberFile(objects=export_pure_lpd_plane_gerber_objects(plane))
    (tmp_path / "In1_Cu.gbr").write_bytes(gf.write_to_bytes())
    _write_drl(tmp_path / "NPTH.drl", [(5.0, 5.0, 2.0)], plated=False)
    _write_drl(tmp_path / "PTH.drl", [(15.0, 10.0, 1.0)], plated=True)

    res = audit_inner_plane_clearances(tmp_path, min_npth_clearance_mm=0.20, min_pth_clearance_mm=0.30)
    assert res["passed"] is True, res["findings"]
    assert res["layers"][0]["lpc_non_region_count"] == 0
    assert res["layers"][0]["min_npth_clearance_mm"] >= 0.30
    assert res["layers"][0]["min_pth_clearance_mm"] >= 0.35


def test_flags_npth_pth_violations_and_lpc_clear_ops(tmp_path: Path):
    # Base copper covers (0..30, 0..20)
    base = Region([(0.0, 0.0), (30.0, 0.0), (30.0, 20.0), (0.0, 20.0), (0.0, 0.0)], unit=MM, polarity_dark=True)
    # NPTH at (5, 5) d=2.0 -> only 0.10 mm clear flash (< 0.20 mm!)
    clear_npth = Flash(5.0, 5.0, CircleAperture(2.20, unit=MM), unit=MM, polarity_dark=False)
    # Foreign PTH at (15, 10) d=1.0 -> only 0.15 mm clear flash (< 0.30 mm!)
    clear_pth = Flash(15.0, 10.0, CircleAperture(1.30, unit=MM), unit=MM, polarity_dark=False)

    gf = GerberFile(objects=[base, clear_npth, clear_pth])
    (tmp_path / "In1_Cu.gbr").write_bytes(gf.write_to_bytes())
    _write_drl(tmp_path / "NPTH.drl", [(5.0, 5.0, 2.0)], plated=False)
    _write_drl(tmp_path / "PTH.drl", [(15.0, 10.0, 1.0)], plated=True)

    res = audit_inner_plane_clearances(tmp_path, min_npth_clearance_mm=0.20, min_pth_clearance_mm=0.30)
    assert res["passed"] is False
    codes = {f["code"] for f in res["findings"]}
    assert "NPTH_COPPER_CLEARANCE" in codes
    assert "PTH_COPPER_CLEARANCE" in codes
    assert "LPC_CLEAR_POLARITY_OP" in codes


def test_connected_holes_map_skips_same_net_pth_and_catches_foreign_short(tmp_path: Path):
    base = Region([(0.0, 0.0), (20.0, 0.0), (20.0, 20.0), (0.0, 20.0), (0.0, 0.0)], unit=MM, polarity_dark=True)
    gf = GerberFile(objects=[base])
    (tmp_path / "In1_Cu.gbr").write_bytes(gf.write_to_bytes())
    _write_drl(tmp_path / "PTH.drl", [(5.0, 5.0, 1.0), (15.0, 15.0, 1.0)], plated=True)

    # (5, 5) is same-net connected, (15, 15) is foreign -> shorted straight into copper (0.0 mm)!
    res = audit_inner_plane_clearances(
        tmp_path,
        connected_holes_by_layer={"In1_Cu.gbr": {(5.0, 5.0)}},
        flag_lpc_non_region=False,
    )
    assert res["passed"] is False
    pth_findings = [f for f in res["findings"] if f["code"] == "PTH_COPPER_CLEARANCE"]
    assert len(pth_findings) == 1
    assert pth_findings[0]["x"] == 15.0
    assert pth_findings[0]["clearance_mm"] == 0.0
