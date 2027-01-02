import csv
import math

import pytest

from cloud_pcb.general_solver.run_blind import _build_blind_kicad_board
from cloud_pcb.general_solver.two_side_packing import local_occupancy, side_options
from cloud_pcb.layout_route.tht import footprint
from cloud_pcb.parts_dfm.catalog import CatalogPart, _make_selected, export_bom_and_cpl
from cloud_pcb.parts_dfm.mounting import export_assembly, mount_type, split_assembly
from cloud_pcb.parts_dfm.tht_access import audit_access
from cloud_pcb.verify_gate.cpl_orientation_audit import audit_cpl_orientation


def part(family="header", **changes):
    config = dict(refdes="X", columns=2, pitch_mm=3, drill_mm=1, land_mm=1.8,
                  lead_mm=[.5, .6], min_fit_mm=.1, min_ring_mm=.3, min_gap_mm=.2,
                  body_bbox_mm=[-3, -1, 3, 1], height_mm=5)
    return footprint(family, **(config | changes))


@pytest.mark.parametrize("family", ["header", "socket", "jst", "terminal", "radial"])
def test_linear(family):
    p = part(family, nets=["a", "b"], pegs=[(0, 3, .8)])
    assert mount_type(p) == "THT" and side_options(p) == ("top",)
    assert [pad["net"] for pad in p["pads"]] == ["a", "b", ""]
    assert p["pads"][2]["type"] == "np_thru_hole"
    assert local_occupancy(p, "top").hole_guard.area > 0


@pytest.mark.parametrize("family", ["header", "socket"])
def test_double_row_in_board_and_cpl(tmp_path, family):
    p = part(family, columns=20, pitch_mm=2.54, row_pitch_mm=2.54,
             body_bbox_mm=[-26, -3, 26, 3])
    pads = p["pads"]
    assert len(pads) == 40 and pads[0]["shape"] == "rect"
    assert pads[0]["x_rel_mm"] == pads[1]["x_rel_mm"]
    assert pads[1]["y_rel_mm"]-pads[0]["y_rel_mm"] == pytest.approx(2.54)
    assert pads[-1]["x_rel_mm"] == pytest.approx(19*2.54/2)
    spec = dict(project_name="synthetic", repo_url="", commit_sha="",
                board_outline_mm=dict(width=70, height=25), components=[p], nets={},
                design_requirements=dict(power_rails=[], differential_pairs=[]),
                mounting_holes=[], edge_connectors=[])
    board, *_ = _build_blind_kicad_board(spec, {"X": (35, 12, 0)})
    assert len(board.footprints[0].pads) == 40
    assert all(a.type == "thru_hole" and a.drill.diameter == 1 and "*.Cu" in a.layers
               for a in board.footprints[0].pads)
    path = tmp_path / "probe.kicad_pcb"
    board.to_file(str(path))
    result = audit_cpl_orientation([{"Designator": "X"}], path)
    assert not result["passed"] and result["findings"][0]["code"] == "CPL_NON_SMT"


def test_dip_numbering_and_row_order():
    dip = part("dip", row_pitch_mm=7.5, columns=3, body_bbox_mm=[-4, -5, 4, 5])
    assert [(p["x_rel_mm"], p["y_rel_mm"]) for p in dip["pads"]] == [
        (-3.75, -3), (-3.75, 0), (-3.75, 3), (3.75, 3), (3.75, 0), (3.75, -3)]
    a, b, c, d = part(row_pitch_mm=3, numbering="row")["pads"]
    assert a["y_rel_mm"] == b["y_rel_mm"] and c["x_rel_mm"] == a["x_rel_mm"]


@pytest.mark.parametrize("change", [
    dict(columns=True), dict(pitch_mm=1.9), dict(land_mm=1.4), dict(row_pitch_mm=1.9),
    dict(lead_mm=[.8, .8]), dict(pegs=[(-1.5, 0, .5)]), dict(height_mm=math.nan),
    dict(nets=["a"]), dict(family="dip"), dict(numbering="guess"),
])
def test_invalid_footprint(change):
    with pytest.raises(ValueError):
        part(**change)


def row(ref):
    return {"Designator": ref, "Mid X": "2mm", "Mid Y": "3mm", "Layer": "Top", "Rotation": 0}


def test_split_no_leak(tmp_path):
    parts = [part(), dict(refdes="M", pads=[dict(type="np_thru_hole")]),
             dict(refdes="P", mount_type="SMD", dnp=True),
             dict(refdes="S", pads=[dict(type="smd"), dict(type="np_thru_hole")]),
             dict(refdes="Z", pads=[dict(type="smd"), dict(type="thru_hole")])]
    rows = [row(p["refdes"]) for p in parts]
    out = tmp_path / "job"
    assert export_assembly(parts, rows, out) == dict(SMD=1, THT=1, NPTH=1, DNP=1, MIXED=1)
    with (out/"cpl.csv").open() as f:
        assert [r["Designator"] for r in csv.DictReader(f)] == ["S"]
    assert split_assembly([part()], [])[1] == []
    with pytest.raises(FileExistsError):
        export_assembly(parts, rows, out)
    for invalid in ([], rows+[row("S")], rows+[row("other")]):
        with pytest.raises(ValueError):
            split_assembly(parts, invalid)
    for invalid in ([part(), part()], [dict(refdes="Y")], [dict(part(), mount_type="SMD")]):
        with pytest.raises(ValueError):
            split_assembly(invalid, [])


def test_selection_preserves_process(tmp_path):
    item = CatalogPart("test", "generic", "pin", 2, "Basic", 100, 0, mount_type="THT")
    selected = _make_selected(item, refdes="X", role="io", value="test")
    assert selected.mount_type == "THT"
    assert export_assembly([selected], [], tmp_path/"job")["THT"] == 1
    with pytest.raises(ValueError):
        export_bom_and_cpl([selected], [row("X")], {}, tmp_path/"legacy")
    report = audit_cpl_orientation([row("X")], [part()], component_meta={"X": {"mount_type": "SMD"}})
    assert not report["passed"] and report["findings"][0]["code"] == "CPL_MOUNT_CONFLICT"


def test_rotated_mating_iron_and_height():
    base = dict(part(), mating_bbox_mm=[-2, 1, 2, 5])
    block = dict(refdes="Y", mount_type="SMD", height_mm=1, body_bbox_mm=[-.5, -.5, .5, .5])
    poses = dict(X=(0, 0, 90), Y=(3, 0, 0), Z=(0, 1.5, 0))
    result = audit_access([base, block, dict(block, refdes="Z", side="bottom")], poses,
                          process="hand", height_limits_mm=dict(top=4, bottom=3), tip_radius_mm=.8)
    assert {r["code"] for r in result["issues"]} == {"HEIGHT", "TIP_BLOCKED", "MATING_BLOCKED"}


def test_wave_direction():
    block = dict(refdes="Y", mount_type="SMD", side="bottom", height_mm=1,
                 body_bbox_mm=[-.5, -.5, .5, .5])
    for dx, expected in [(3, "REVIEW"), (-3, "CLEAR")]:
        result = audit_access([part(), block], dict(X=(0, 0, 0), Y=(-4, 0, 0)),
                              process="wave", height_limits_mm=dict(top=7, bottom=3),
                              wave_vector_mm=(dx, 0))
        assert result["status"] == expected and result["checked_joints"] == 2
