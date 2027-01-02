"""Unit tests for inner planes, keyhole polygons, thermal relief, PDN stitching & LVS (UP-010)."""

from __future__ import annotations

from pathlib import Path

from kiutils.board import Board
from kiutils.footprint import DrillDefinition, Footprint, Pad
from kiutils.items.brditems import Segment, Via
from kiutils.items.common import Net, Position
from kiutils.items.fpitems import FpRect
from kiutils.items.gritems import GrRect
from shapely.geometry import Point, Polygon

from cloud_pcb.layout_route.plane_and_pdn import (
    add_pdn_stitching_vias,
    build_plane_pour_geometry,
    check_courtyard_overlaps,
    derive_board_bbox,
    export_thermal_relief_pad,
    inject_inner_zones,
    keyhole_polygon_coords,
    pad_world_geom,
    self_check_board,
    serialize_zone_filled_polygons,
)


def _new_test_board(w: float = 40.0, h: float = 30.0) -> Board:
    b = Board.create_new()
    b.nets = [
        Net(number=0, name=""),
        Net(number=1, name="GND"),
        Net(number=2, name="VDD"),
        Net(number=3, name="SIG"),
    ]
    b.graphicItems.append(GrRect(start=Position(X=0.0, Y=0.0), end=Position(X=w, Y=h), layer="Edge.Cuts", width=0.10))
    return b


def _add_fp(
    board: Board,
    ref: str,
    x: float,
    y: float,
    pads: list[Pad],
    cy: tuple[float, float, float, float] = (-1.0, -1.0, 1.0, 1.0),
) -> Footprint:
    fp = Footprint()
    fp.entryName = f"FP_{ref}"
    fp.properties = {"Reference": ref, "Value": "V"}
    fp.position = Position(X=x, Y=y)
    fp.pads = pads
    fp.graphicItems.append(FpRect(start=Position(X=cy[0], Y=cy[1]), end=Position(X=cy[2], Y=cy[3]), layer="F.CrtYd"))
    board.footprints.append(fp)
    return fp


def test_derive_bbox_and_courtyard_overlap_detection():
    b = _new_test_board(40.0, 30.0)
    assert derive_board_bbox(b) == (0.0, 0.0, 40.0, 30.0)

    p1 = Pad(number="1", type="smd", shape="rect", position=Position(X=0.0, Y=0.0), size=Position(X=1.0, Y=1.0), layers=["F.Cu"])
    _add_fp(b, "A1", 10.0, 10.0, [p1], cy=(-2.0, -2.0, 2.0, 2.0))
    _add_fp(b, "A2", 12.5, 10.0, [p1], cy=(-2.0, -2.0, 2.0, 2.0))
    _add_fp(b, "EDGE_IO", -0.5, 10.0, [p1], cy=(-0.8, -1.0, 1.0, 1.0))

    issues = check_courtyard_overlaps(b)
    assert any("OVERLAP: A1 <-> A2" in s for s in issues)
    assert any("OOB: EDGE_IO" in s for s in issues)

    # Allowing left overhang for EDGE_IO suppresses only its OOB finding
    issues_ov = check_courtyard_overlaps(b, allowed_overhang_mm={"EDGE_IO": 1.5})
    assert any("OVERLAP: A1 <-> A2" in s for s in issues_ov)
    assert not any("EDGE_IO" in s for s in issues_ov)


def test_pdn_stitching_and_perimeter_ring():
    b = _new_test_board(40.0, 30.0)
    gnd_pad = Pad(number="1", type="smd", shape="rect", position=Position(X=0.0, Y=0.0), size=Position(X=1.0, Y=1.0), layers=["F.Cu"])
    gnd_pad.net = b.nets[1]
    vdd_pad = Pad(number="1", type="smd", shape="rect", position=Position(X=0.0, Y=0.0), size=Position(X=1.0, Y=1.0), layers=["F.Cu"])
    vdd_pad.net = b.nets[2]
    _add_fp(b, "CAP_A", 12.0, 15.0, [gnd_pad])
    _add_fp(b, "CAP_B", 24.0, 15.0, [vdd_pad])

    info = add_pdn_stitching_vias(
        b,
        plane_nets=("GND", "VDD"),
        add_perimeter_ring=True,
        perimeter_net="GND",
        perimeter_spacing_mm=15.0,
    )
    assert info["added_by_net"]["GND"] >= 1
    assert info["added_by_net"]["VDD"] >= 1
    assert info["perimeter_added"] >= 4
    assert info["failed_pads"] == []
    assert any(isinstance(it, Via) for it in b.traceItems)


def test_plane_pour_keyhole_and_zone_serialization(tmp_path: Path):
    b = _new_test_board(30.0, 20.0)
    tht_sig = Pad(
        number="1", type="thru_hole", shape="circle", position=Position(X=0.0, Y=0.0),
        size=Position(X=1.8, Y=1.8), drill=DrillDefinition(diameter=1.0), layers=["*.Cu"],
    )
    tht_sig.net = b.nets[3]
    _add_fp(b, "PIN_A", 10.0, 10.0, [tht_sig])
    b.traceItems.append(Via(position=Position(X=20.0, Y=10.0), size=0.6, drill=0.3, layers=["F.Cu", "B.Cu"], net=3))

    poured, stats = build_plane_pour_geometry(b, "GND", edge_pullback_mm=0.5, antipad_clearance_mm=0.35)
    assert not stats["is_empty"]
    assert stats["antipad_cutouts"] == 2
    assert len(poured.interiors) == 2

    # Keyhole polygon serialization preserves antipad holes cleanly after buffer(0)
    coords = keyhole_polygon_coords(poured)
    assert len(coords) > 20
    rebuilt = Polygon(coords).buffer(0)
    assert rebuilt.is_valid
    assert abs(rebuilt.area - poured.area) < 0.05
    # Foreign PTH and via centers must remain strictly outside filled copper
    assert not rebuilt.contains(Point(10.0, 10.0))
    assert not rebuilt.contains(Point(20.0, 10.0))

    inject_inner_zones(b, [("In1.Cu", "GND"), ("In2.Cu", "VDD")])
    pcb_path = tmp_path / "board.kicad_pcb"
    b.to_file(str(pcb_path))
    vdd_poly, _ = build_plane_pour_geometry(b, "VDD", edge_pullback_mm=0.5, antipad_clearance_mm=0.35)
    serialize_zone_filled_polygons(pcb_path, [("In1.Cu", "GND_In1_Cu", poured), ("In2.Cu", "VDD_In2_Cu", vdd_poly)])
    txt = pcb_path.read_text(encoding="utf-8")
    assert txt.count("(filled_polygon") == 2


def test_export_thermal_relief_pad():
    objs: list[object] = []
    export_thermal_relief_pad(objs, 10.0, 12.0, 1.8, 1.8, is_circle=True)
    # 1 clear antipad flash + 4 dark radial spokes + 1 dark inner pad flash = 6 primitives
    assert len(objs) == 6
    assert objs[0].polarity_dark is False  # type: ignore[attr-defined]
    assert sum(1 for o in objs if o.polarity_dark is True) == 5  # type: ignore[attr-defined]


def test_self_check_board_lvs_and_clearance():
    b = _new_test_board(30.0, 20.0)
    pa = Pad(number="1", type="smd", shape="rect", position=Position(X=0.0, Y=0.0), size=Position(X=1.0, Y=1.0), layers=["F.Cu"])
    pa.net = b.nets[3]
    pb = Pad(number="1", type="smd", shape="rect", position=Position(X=0.0, Y=0.0), size=Position(X=1.0, Y=1.0), layers=["F.Cu"])
    pb.net = b.nets[3]
    p_other = Pad(number="1", type="smd", shape="rect", position=Position(X=0.0, Y=0.0), size=Position(X=1.0, Y=1.0), layers=["F.Cu"])
    p_other.net = b.nets[1]
    fp1 = _add_fp(b, "P1", 5.0, 10.0, [pa])
    _add_fp(b, "P2", 15.0, 10.0, [pb])
    _add_fp(b, "PG", 10.0, 15.0, [p_other])

    _, _, pg = pad_world_geom(fp1, pa)
    assert abs(pg.area - 1.0) < 1e-4

    # Initially SIG is open
    res_open = self_check_board(b, power_nets=("SIG",))
    assert res_open["lvs_opens"] == 1
    assert "SIG" in res_open["open_nets"]

    # Connect SIG cleanly
    b.traceItems.append(Segment(start=Position(X=5.0, Y=10.0), end=Position(X=15.0, Y=10.0), width=0.3, layer="F.Cu", net=3))
    res_ok = self_check_board(b, power_nets=("SIG",))
    assert res_ok["lvs_opens"] == 0
    assert res_ok["short_violations"] == 0
    assert res_ok["clearance_violation_count"] == 0
    assert res_ok["trace_widths_by_net"]["SIG"] == [0.3, 0.3]

    # Add a deliberate short between SIG and GND
    b.traceItems.append(Segment(start=Position(X=10.0, Y=10.0), end=Position(X=10.0, Y=15.0), width=0.3, layer="F.Cu", net=3))
    res_short = self_check_board(b)
    assert res_short["short_violations"] >= 1
    assert res_short["clearance_violation_count"] >= 1


def test_p0_1_zone_serializer_has_no_mode_solid(tmp_path: Path):
    b = _new_test_board(30.0, 20.0)
    inject_inner_zones(b, [("In1.Cu", "GND"), ("In2.Cu", "VDD")])
    pcb_path = tmp_path / "kicad9_safe.kicad_pcb"
    b.to_file(str(pcb_path))
    gnd_poly, _ = build_plane_pour_geometry(b, "GND")
    vdd_poly, _ = build_plane_pour_geometry(b, "VDD")
    serialize_zone_filled_polygons(pcb_path, [("In1.Cu", "GND_In1_Cu", gnd_poly), ("In2.Cu", "VDD_In2_Cu", vdd_poly)])
    txt = pcb_path.read_text(encoding="utf-8")
    assert "(mode solid)" not in txt
    assert "(mode )" not in txt
    assert "(min_thickness 0.25)" in txt
    assert "(clearance 0.3)" in txt
    assert "(thermal_gap 0.25)" in txt
    assert "(thermal_bridge_width 0.35)" in txt

    # Also verifies sanitizer strips legacy (mode solid) if already present in file
    dirty = txt.replace("(thermal_gap 0.25)", "(mode solid) (thermal_gap 0.25)", 1)
    pcb_path.write_text(dirty, encoding="utf-8")
    serialize_zone_filled_polygons(pcb_path, [("In1.Cu", "GND_In1_Cu", gnd_poly)])
    assert "(mode solid)" not in pcb_path.read_text(encoding="utf-8")


def test_p0_2_pure_lpd_thermal_relief_clipped_against_holes():
    from cloud_pcb.layout_route.plane_and_pdn import export_pure_lpd_plane_gerber_objects

    b = _new_test_board(30.0, 20.0)
    # Same-net GND THT pad at (10, 10)
    gnd_tht = Pad(
        number="1", type="thru_hole", shape="circle", position=Position(X=0.0, Y=0.0),
        size=Position(X=2.0, Y=2.0), drill=DrillDefinition(diameter=1.0), layers=["*.Cu"],
    )
    gnd_tht.net = b.nets[1]
    _add_fp(b, "TP_GND", 10.0, 10.0, [gnd_tht])

    # Nearby NPTH hole right next to the thermal spoke along +X at (12.6, 10.0), drill=2.0 (radius 1.0)
    npth = Pad(
        number="", type="np_thru_hole", shape="circle", position=Position(X=0.0, Y=0.0),
        size=Position(X=2.0, Y=2.0), drill=DrillDefinition(diameter=2.0), layers=["*.Cu"],
    )
    _add_fp(b, "MH_NEAR", 12.6, 10.0, [npth])

    # Nearby foreign PTH hole at (10.0, 12.8), drill=1.0, pad=1.8
    sig_tht = Pad(
        number="1", type="thru_hole", shape="circle", position=Position(X=0.0, Y=0.0),
        size=Position(X=1.8, Y=1.8), drill=DrillDefinition(diameter=1.0), layers=["*.Cu"],
    )
    sig_tht.net = b.nets[3]
    _add_fp(b, "TP_SIG", 10.0, 12.8, [sig_tht])

    poured, stats = build_plane_pour_geometry(
        b,
        "GND",
        edge_pullback_mm=0.5,
        npth_clearance_mm=0.30,
        pth_clearance_mm=0.35,
        thermal_gap_mm=0.25,
        thermal_spoke_width_mm=0.35,
        include_thermal_reliefs=True,
    )
    assert stats["polarity"] == "LPD_PURE_POSITIVE"
    assert stats["thermal_relief_pads"] == 1
    assert poured.distance(Point(12.6, 10.0).buffer(1.0)) >= 0.299
    assert poured.distance(Point(10.0, 12.8).buffer(0.5)) >= 0.349

    regions = export_pure_lpd_plane_gerber_objects(poured)
    assert len(regions) >= 1
    assert all(r.polarity_dark is True for r in regions)
