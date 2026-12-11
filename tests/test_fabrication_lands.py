"""Exercise plated-land verification from separately authored PCB and CAM files."""

import hashlib
import json
import math
from pathlib import Path

import pytest
from gerbonara.apertures import CircleAperture, ExcellonTool, ObroundAperture, RectangleAperture
from gerbonara.excellon import ExcellonFile
from gerbonara.graphic_objects import Flash, Line, Region
from gerbonara.rs274x import GerberFile
from gerbonara.utils import MM
from kiutils.board import Board
from kiutils.footprint import DrillDefinition, Footprint, Pad
from kiutils.items.brditems import LayerToken, Via
from kiutils.items.common import Position
from kiutils.items.gritems import GrLine
from shapely.geometry import Point, box

from cloud_pcb.general_solver.optimization import GERBER_LAYERS
from cloud_pcb.verify_gate.complete_fabrication_lands import (
    _publish,
    complete_fabrication_lands,
    verify_completed_fabrication_lands,
)
from cloud_pcb.verify_gate.fabrication_lands import audit_fabrication_lands
from cloud_pcb.verify_gate.gerber_drc import _gerber_layer_union, _gerbonara_obj_to_shapely


def _write_layer(path, objects):
    original = GerberFile(objects=objects).write_to_bytes().decode()
    cleaned = [line + "*" if line == "G75" else line.replace("**", "*")
               for line in original.splitlines()]
    path.write_text("\n".join(cleaned) + "\n")


@pytest.fixture
def board_and_artwork(tmp_path):
    board = Board.create_new()
    board.layers[1:1] = [LayerToken(ordinal=1, name="In1.Cu", type="signal"),
                         LayerToken(ordinal=2, name="In2.Cu", type="signal")]
    fp = Footprint(entryName="land-control", layer="F.Cu",
                   position=Position(X=5, Y=5, angle=90), properties={"Reference": "U1"})
    for number, x, shape, width, height, angle, layers in [
        ("1", 0, "circle", 1.1, 1.1, 0, ["*.Cu", "*.Mask"]),
        ("2", 2, "oval", 1.6, 1.0, 90, ["F&B.Cu", "*.Mask"]),
        ("3", 4, "rect", 1.2, 1, 0, ["F.Cu", "In2.Cu", "B.Cu", "*.Mask"]),
        ("4", 6, "rect", 1.5, 0.8, 45, ["*.Cu", "*.Mask"]),
    ]:
        fp.pads.append(Pad(number=number, type="thru_hole", shape=shape,
                           position=Position(X=x, Y=0, angle=angle),
                           size=Position(X=width, Y=height), layers=layers,
                           drill=DrillDefinition(diameter=.4)))
    fp.pads.append(Pad(number="", type="np_thru_hole", shape="circle", size=Position(X=2, Y=2),
                       position=Position(X=1, Y=2), layers=["*.Cu", "*.Mask"],
                       drill=DrillDefinition(diameter=2)))
    board.footprints.append(fp)
    board.traceItems.append(Via(position=Position(X=10, Y=8), size=.6, drill=.3, layers=["F.Cu", "B.Cu"]))
    pcb = tmp_path / "control.kicad_pcb"
    board.to_file(str(pcb))
    gerbers = tmp_path / "gerbers"
    gerbers.mkdir()

    pth1 = Flash(5, 15, CircleAperture(1.1, unit=MM), unit=MM)
    pth2 = Flash(5, 17, ObroundAperture(1.0, 1.6, unit=MM), unit=MM)
    pth3 = Flash(5, 19, RectangleAperture(1.2, 1, unit=MM), unit=MM)
    pth4_outline = [(5 + (x-y) / math.sqrt(2), 21 + (x+y) / math.sqrt(2))
                    for x, y in ((-.75, -.4), (.75, -.4), (.75, .4), (-.75, .4))]
    pth4 = Region(pth4_outline, unit=MM)
    via = Flash(10, 12, CircleAperture(.6, unit=MM), unit=MM)
    geometry = {"F_Cu": [pth1, pth2, pth3, pth4, via], "In1_Cu": [pth1, pth4, via],
                "In2_Cu": [pth1, pth3, pth4, via], "B_Cu": [pth1, pth2, pth3, pth4, via]}
    for layer, objects in geometry.items():
        _write_layer(gerbers / (layer + ".gbr"), objects)
    return pcb, gerbers, geometry


def test_saved_layer_mask_and_via_positive(board_and_artwork):
    pcb, gerbers, _ = board_and_artwork
    report = audit_fabrication_lands(pcb, gerbers, y_flip_mm=20)
    assert report["status"] == "PASS" and report["passed"]
    assert {name: layer["matched_count"] for name, layer in report["layers"].items()} == {
        "F.Cu": 5, "In1.Cu": 3, "In2.Cu": 4, "B.Cu": 5,
    }
    assert len(report["sha256"]) == 5 and not report["issues"]


@pytest.mark.parametrize(("replacement", "expected_reason"), [
    ("omit", "missing_land"), ("wide_trace", "missing_land"), ("plane", "missing_land"),
    ("undersize", "missing_land"), ("shift", "missing_land"), ("duplicate", "ambiguous_land"),
    ("clear", "cleared_land"), ("extra_on_forbidden_layer", "unexpected_land"),
])
def test_internal_land_false_pass_controls(board_and_artwork, replacement, expected_reason):
    pcb, gerbers, geometry = board_and_artwork
    *others, via = geometry["In1_Cu"]
    clear = Region.from_rectangle(9.9, 11.5, .2, 1, unit=MM)
    clear.polarity_dark = False
    injected = {
        "omit": [],
        "wide_trace": [Line(8, 12, 12, 12, CircleAperture(1, unit=MM), unit=MM)],
        "plane": [Region.from_rectangle(9, 11, 2, 2, unit=MM)],
        "undersize": [Flash(10, 12, CircleAperture(.59, unit=MM), unit=MM)],
        "shift": [Flash(10.001, 12, CircleAperture(.6, unit=MM), unit=MM)],
        "duplicate": [via, via],
        "clear": [via, clear],
        "extra_on_forbidden_layer": [via, geometry["F_Cu"][1]],
    }[replacement]
    layer_path = gerbers / "In1_Cu.gbr"
    _write_layer(layer_path, [*others, *injected])
    if replacement in ("wide_trace", "plane"):
        copper, _, _ = _gerber_layer_union(layer_path)
        assert copper.covers(Point(10, 12).buffer(.3))
    report = audit_fabrication_lands(pcb, gerbers, y_flip_mm=20)
    assert report["status"] == "FAIL" and not report["passed"] and not report["issues"]
    finding, = report["layers"]["In1.Cu"]["findings"]
    assert finding["reason"] == expected_reason
    if replacement == "extra_on_forbidden_layer":
        assert finding["source"]["pad"] == "2"
    else:
        assert finding["source"]["board_xy_mm"] == [10, 8]
    if replacement == "clear":
        assert finding["overwritten_object_indices"]


@pytest.mark.parametrize("clear_position", ["away", "before"])
def test_unrelated_or_later_restored_clear_does_not_mask_good_land(board_and_artwork, clear_position):
    pcb, gerbers, geometry = board_and_artwork
    *others, via = geometry["In1_Cu"]
    x = 9.95 if clear_position == "before" else 15
    clear = Region.from_rectangle(x, 11.5, .1, 1, unit=MM)
    clear.polarity_dark = False
    objects = [*others, via, clear]
    if clear_position == "before":
        objects.append(via)
    _write_layer(gerbers / "In1_Cu.gbr", objects)
    assert audit_fabrication_lands(pcb, gerbers, y_flip_mm=20)["passed"]


@pytest.mark.parametrize("unsupported", ["missing_gerber", "transform", "unknown_aperture",
                                         "pad_strip", "via_span", "padstack", "chamfer", "custom_geometry",
                                         "malformed_board", "nonfinite_datum"])
def test_unsupported_or_unreadable_evidence_is_unknown(board_and_artwork, unsupported):
    pcb, gerbers, _ = board_and_artwork
    datum = 20
    path = gerbers / "In1_Cu.gbr"
    if unsupported == "missing_gerber":
        path.unlink()
    elif unsupported == "transform":
        path.write_text(path.read_text().replace("%IPPOS*%", "%IPPOS*%\n%MIA1B0*%"))
    elif unsupported == "unknown_aperture":
        path.write_text(path.read_text().replace("D10*\n", "D99*\n"))
    elif unsupported in ("pad_strip", "via_span", "padstack", "chamfer", "custom_geometry"):
        board = Board.from_file(str(pcb))
        if unsupported == "pad_strip":
            board.footprints[0].pads[0].removeUnusedLayers = True
        elif unsupported == "via_span":
            board.traceItems[0].layers = ["F.Cu", "In1.Cu"]
        elif unsupported == "chamfer":
            board.footprints[0].pads[0].chamfer = ["top_left"]
            board.footprints[0].pads[0].chamferRatio = 0.1
        elif unsupported == "custom_geometry":
            board.footprints[0].pads[0].shape = "custom"
        board.to_file(str(pcb))
        if unsupported == "padstack":
            pcb.write_text(pcb.read_text().replace("(pad \"1\" thru_hole circle ", "(pad \"1\" thru_hole circle (padstack (mode custom)) "))
    elif unsupported == "malformed_board":
        pcb.write_text(pcb.read_text()[:-20])
    elif unsupported == "nonfinite_datum":
        datum = float("nan")
    report = audit_fabrication_lands(pcb, gerbers, y_flip_mm=datum)
    assert report["status"] == "UNKNOWN" and not report["passed"] and report["issues"]


def test_default_roundrect_uses_local_dark_region(board_and_artwork):
    pcb, gerbers, geometry = board_and_artwork
    board = Board.from_file(str(pcb))
    fp = Footprint(entryName="roundrect-control", layer="F.Cu",
                   position=Position(X=15, Y=4), properties={"Reference": "U2"})
    fp.pads.append(Pad(number="1", type="thru_hole", shape="roundrect",
                       size=Position(X=1.6, Y=1.2), layers=["*.Cu", "*.Mask"],
                       drill=DrillDefinition(diameter=.5)))
    board.footprints.append(fp)
    board.to_file(str(pcb))

    region = Region(list(box(14.5, 15.7, 15.5, 16.3).buffer(.3).exterior.coords), unit=MM)
    for layer, objects in geometry.items():
        _write_layer(gerbers / (layer + ".gbr"), [*objects, region])
    assert audit_fabrication_lands(pcb, gerbers, y_flip_mm=20)["passed"]


def test_rotated_offset_land_must_follow_copper_center(board_and_artwork):
    pcb, gerbers, geometry = board_and_artwork
    board = Board.from_file(str(pcb))
    pad = board.footprints[0].pads[1]
    pad.drill.offset = Position(X=0.15, Y=0.25)
    board.to_file(str(pcb))

    stale = audit_fabrication_lands(pcb, gerbers, y_flip_mm=20)
    assert stale["status"] == "FAIL"
    for layer in ("F.Cu", "B.Cu"):
        finding, = stale["layers"][layer]["findings"]
        assert finding["source"]["pad"] == "2"
        assert finding["reason"] == "missing_land"

    # Saved angle 90° offsets the copper by (+0.25, -0.15) on the board.
    # Gerber uses an inverted Y axis, so both output coordinates increase.
    for layer in ("F_Cu", "B_Cu"):
        objects = list(geometry[layer])
        objects[1] = Flash(5.25, 17.15, ObroundAperture(1.0, 1.6, unit=MM), unit=MM)
        _write_layer(gerbers / (layer + ".gbr"), objects)
    assert audit_fabrication_lands(pcb, gerbers, y_flip_mm=20)["passed"]


@pytest.fixture
def frozen_cam(board_and_artwork, tmp_path):
    pcb, gerbers, geometry = board_and_artwork
    board = Board.from_file(str(pcb))
    corners = [(0, -3), (12, -3), (12, 20), (0, 20)]
    edges = list(zip(corners, corners[1:] + corners[:1]))
    board.graphicItems.extend(
        GrLine(start=Position(X=x, Y=y), end=Position(X=a, Y=b), layer="Edge.Cuts", width=.1)
        for (x, y), (a, b) in edges
    )
    board.to_file(str(pcb))
    archived = tmp_path / "case1"
    archived.mkdir()
    pcb.rename(archived / "routed.kicad_pcb")
    gerbers.rename(archived / "gerbers")
    gerbers = archived / "gerbers"
    _write_layer(gerbers / "Edge_Cuts.gbr", [
        Line(x, 20-y, a, 20-b, CircleAperture(.1, unit=MM), unit=MM) for (x, y), (a, b) in edges
    ])
    for name in GERBER_LAYERS:
        if not (gerbers / name).exists():
            _write_layer(gerbers / name, [])
    trace = Line(2, 3, 4, 3, CircleAperture(.2, unit=MM), unit=MM)
    _write_layer(gerbers / "In1_Cu.gbr", [trace, *geometry["In1_Cu"][:-1]])
    _write_layer(gerbers / "In2_Cu.gbr", geometry["In2_Cu"][:-1])
    pth = [Flash(5, y, ExcellonTool(.4, plated=True, unit=MM), unit=MM) for y in (15, 17, 19, 21)]
    pth.append(Flash(10, 12, ExcellonTool(.3, plated=True, unit=MM), unit=MM))
    ExcellonFile(objects=pth).save(gerbers / "PTH.drl")
    ExcellonFile(objects=[Flash(7, 16, ExcellonTool(2., plated=False, unit=MM), unit=MM)]).save(gerbers / "NPTH.drl")
    (archived / "effective_spec.json").write_text('{"board_outline_mm":{"height":20}}')
    manifest = tmp_path / "manifest.json"

    def freeze():
        record = dict(id="case1", outdir="original/case1", status="complete", artifacts={
            "original/case1/" + item.relative_to(archived).as_posix(): hashlib.sha256(item.read_bytes()).hexdigest()
            for item in archived.rglob("*") if item.is_file()
        })
        manifest.write_text(json.dumps({"cases": [record]}))

    freeze()
    return archived, manifest, geometry, freeze


def test_complete_missing_inner_lands_keeps_other_artifacts(frozen_cam, tmp_path):
    source, manifest, _, _ = frozen_cam
    output = tmp_path / "completed"
    result = complete_fabrication_lands(source, manifest, output)
    assert result["status"] == "PASS" and result["drill_evidence"]["status"] == "PASS"
    assert result["added_plated_lands"] == {"In1.Cu": 1, "In2.Cu": 1}
    assert {name for name, before in result["source_sha256"].items()
            if result["output_sha256"][name] != before} == {"gerbers/In1_Cu.gbr", "gerbers/In2_Cu.gbr"}
    assert (output / "receipt.json").is_file()
    assert audit_fabrication_lands(source / "routed.kicad_pcb", source / "gerbers", y_flip_mm=20)["status"] == "FAIL"
    assert audit_fabrication_lands(output / "routed.kicad_pcb", output / "gerbers", y_flip_mm=20)["passed"]

    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    verified = verify_completed_fabrication_lands(output, source, manifest)
    assert verified.pop("receipt_sha256") == hashlib.sha256(before[output / "receipt.json"]).hexdigest()
    assert verified == result
    assert before == {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}

    with pytest.raises(FileExistsError, match="destination already exists"):
        complete_fabrication_lands(source, manifest, output)


def test_verify_completed_preserves_ordinary_gerber_comment_support(frozen_cam, tmp_path):
    source, manifest, _, _ = frozen_cam
    output = tmp_path / "completed"
    receipt = complete_fabrication_lands(source, manifest, output)
    name = "gerbers/In1_Cu.gbr"
    layer = output / name
    layer.write_bytes(b"G04 Ordinary drawing note*\n" + layer.read_bytes())
    receipt["output_sha256"][name] = hashlib.sha256(layer.read_bytes()).hexdigest()
    (output / "receipt.json").write_text(json.dumps(receipt))

    assert verify_completed_fabrication_lands(output, source, manifest)["status"] == "PASS"


@pytest.mark.parametrize("fault, reason", [
    ("drill_bytes", r"receipt mismatch: output_sha256 \(gerbers/PTH.drl\)"),
    ("rehashed_drill", "changed an artifact outside the inner copper layers"),
    ("manifest_bytes", "receipt mismatch: source_manifest_sha256"),
    ("rehashed_artwork", "does not contain exactly the verified additions"),
    ("rehashed_aperture", "does not contain exactly the verified additions"),
    ("rehashed_gerber_attribute", "unsupported structured Gerber attribute comment"),
    ("incorrect_measurement", "receipt does not match independent measurement: added_plated_lands"),
    ("duplicate_field", "duplicate receipt field"),
])
def test_verify_completed_rejects_tampering(frozen_cam, tmp_path, fault, reason):
    source, manifest, _, _ = frozen_cam
    output = tmp_path / "completed"
    receipt = complete_fabrication_lands(source, manifest, output)
    receipt_path = output / "receipt.json"
    if fault in {"drill_bytes", "rehashed_drill"}:
        name = "gerbers/PTH.drl"
        drill = output / name
        header, remaining = drill.read_bytes().split(b"\n", 1)
        drill.write_bytes(header + b"\n;post-export comment\n" + remaining)
        if fault == "rehashed_drill":
            receipt["output_sha256"][name] = hashlib.sha256(drill.read_bytes()).hexdigest()
            receipt["changed_artifacts"].append(name)
            receipt_path.write_text(json.dumps(receipt))
    elif fault == "manifest_bytes":
        manifest.write_bytes(manifest.read_bytes() + b"\n")
    elif fault == "rehashed_gerber_attribute":
        name = "gerbers/In1_Cu.gbr"
        layer = output / name
        layer.write_bytes(b"G04 #@! TF.FileFunction,Soldermask,Top*\n" + layer.read_bytes())
        receipt["output_sha256"][name] = hashlib.sha256(layer.read_bytes()).hexdigest()
        receipt_path.write_text(json.dumps(receipt))
    elif fault in {"rehashed_artwork", "rehashed_aperture"}:
        name = "gerbers/In1_Cu.gbr"
        layer = output / name
        artwork = GerberFile.open(layer)
        if fault == "rehashed_artwork":
            artwork.objects.append(Flash(2, 2, CircleAperture(.4, unit=MM), unit=MM))
        else:
            # The clearance estimator approximates both apertures with the same circular sweep.
            trace = artwork.objects[0]
            approximate_sweep = _gerbonara_obj_to_shapely(trace).wkb
            trace.aperture = RectangleAperture(.2, .4, unit=MM)
            assert _gerbonara_obj_to_shapely(trace).wkb == approximate_sweep
        _write_layer(layer, artwork.objects)
        receipt["output_sha256"][name] = hashlib.sha256(layer.read_bytes()).hexdigest()
        receipt_path.write_text(json.dumps(receipt))
        assert audit_fabrication_lands(output / "routed.kicad_pcb", output / "gerbers", y_flip_mm=20)["passed"]
    elif fault == "incorrect_measurement":
        receipt["added_plated_lands"]["In1.Cu"] = True
        receipt_path.write_text(json.dumps(receipt))
    else:
        receipt_path.write_text('{"status":"FAIL",' + receipt_path.read_text()[1:])
    with pytest.raises(ValueError, match=reason):
        verify_completed_fabrication_lands(output, source, manifest)


@pytest.mark.parametrize("fault, reason", [
    ("layer_swap", "source artifact hash mismatch"),
    ("wrong_board", "source artifact hash mismatch"),
    ("cleared", "cleared_land"),
    ("duplicate", "ambiguous_land"),
    ("drill_mismatch", "archived drill files do not match"),
])
def test_complete_rejects_uncertain_or_changed_packet(frozen_cam, tmp_path, fault, reason):
    source, manifest, geometry, freeze = frozen_cam
    gerbers = source / "gerbers"
    if fault == "layer_swap":
        path = gerbers / "In1_Cu.gbr"
        path.write_bytes((gerbers / "In2_Cu.gbr").read_bytes())
    elif fault == "wrong_board":
        path = source / "routed.kicad_pcb"
        path.write_bytes(path.read_bytes() + b"\n")
    elif fault == "cleared":
        clear = Region.from_rectangle(9.9, 11.5, .2, 1, unit=MM)
        clear.polarity_dark = False
        _write_layer(gerbers / "In1_Cu.gbr", [*geometry["In1_Cu"], clear])
        freeze()
    elif fault == "duplicate":
        _write_layer(gerbers / "In1_Cu.gbr", [*geometry["In1_Cu"], geometry["In1_Cu"][-1]])
        freeze()
    else:
        shared = gerbers / "PTH.drl"
        shared.write_bytes((gerbers / "NPTH.drl").read_bytes())
        freeze()
    output = tmp_path / "completed"
    with pytest.raises(ValueError, match=reason):
        complete_fabrication_lands(source, manifest, output)
    assert not output.exists()


def test_publish_keeps_an_existing_empty_directory(tmp_path):
    staged = tmp_path / "stage"
    staged.mkdir()
    (staged / "receipt.json").write_text("{}")
    destination = tmp_path / "destination"
    destination.mkdir()
    original = destination.stat()

    with pytest.raises(FileExistsError):
        _publish(staged, destination)
    assert destination.stat().st_ino == original.st_ino
    assert not list(destination.iterdir())
    assert (staged / "receipt.json").is_file()


def test_publish_removes_its_empty_reservation_when_rename_fails(tmp_path, monkeypatch):
    staged = tmp_path / "stage"
    staged.mkdir()
    destination = tmp_path / "destination"

    def fail_rename(self, target):
        assert target.is_dir()
        raise PermissionError("cannot publish")

    monkeypatch.setattr(Path, "rename", fail_rename)
    with pytest.raises(PermissionError, match="cannot publish"):
        _publish(staged, destination)
    assert not destination.exists()
    assert staged.is_dir()
