"""CAM controls for physical copper layers of the solver's plated holes."""

from shutil import which
from subprocess import run

import pytest
from gerbonara.excellon import ExcellonFile
from gerbonara.graphic_objects import Flash
from gerbonara.rs274x import GerberFile
from kiutils.board import Board
from kiutils.footprint import DrillDefinition, Footprint, Pad
from kiutils.items.brditems import LayerToken, Via
from kiutils.items.common import Net, Position
from pygerber.gerberx3.api.v2 import GerberFile as PyGerberFile
from pygerber.gerberx3.api.v2 import OnParserErrorEnum
from shapely.geometry import box

from cloud_pcb.general_solver.run_blind import _audit_blind_output, _export_blind_gerbers
from cloud_pcb.verify_gate.fabrication_lands import StrictCopperParser, audit_fabrication_lands


HEIGHT = 12.0
COPPER_NAMES = ("F_Cu", "In1_Cu", "In2_Cu", "B_Cu")


@pytest.fixture
def controlled_board():
    board = Board.create_new()
    board.layers[1:1] = [
        LayerToken(ordinal=1, name="In1.Cu", type="power"),
        LayerToken(ordinal=2, name="In2.Cu", type="power"),
    ]
    ground = Net(1, "GND")
    signal = Net(2, "signal")
    board.nets = [Net(0, ""), ground, signal]
    footprint = Footprint(entryName="control", position=Position(X=2, Y=2))
    footprint.properties = {"Reference": "J1"}
    for y, net, layers in (
        (0, signal, ["*.Cu"]),
        (2, ground, ["*.Cu"]),
        (4, None, ["*.Cu"]),
        (6, signal, ["F&B.Cu"]),
        (8, signal, ["F.Cu", "In1.Cu", "B.Cu"]),
    ):
        footprint.pads.append(Pad(
            number=str(y + 1), type="thru_hole", shape="rect", net=net,
            position=Position(X=0, Y=y), size=Position(X=1.4, Y=1.2),
            drill=DrillDefinition(diameter=0.8), layers=[*layers, "*.Mask"],
        ))
    board.footprints.append(footprint)
    for y, net in ((2, signal.number), (4, ground.number), (6, 0)):
        board.traceItems.append(Via(
            position=Position(X=7, Y=y), size=0.8, drill=0.4,
            layers=["F.Cu", "B.Cu"], net=net,
        ))
    return board


def _flash_signatures(path, y_origin):
    return {
        (flash.x, y_origin - flash.y, type(flash.aperture).__name__,
         getattr(flash.aperture, "diameter", None),
         getattr(flash.aperture, "w", None), getattr(flash.aperture, "h", None))
        for flash in GerberFile.open(path).objects if isinstance(flash, Flash)
    }


def test_plated_copper_uses_pad_masks_and_via_span(controlled_board, tmp_path):
    _export_blind_gerbers(controlled_board, box(0, 0, 10, HEIGHT), {}, HEIGHT, tmp_path)
    via_flashes = {(7, y, "CircleAperture", 0.8, None, None) for y in (2, 4, 6)}
    pad_y_by_layer = {
        "F_Cu": (2, 4, 6, 8, 10),
        "In1_Cu": (2, 4, 6, 10),
        "In2_Cu": (2, 4, 6),
        "B_Cu": (2, 4, 6, 8, 10),
    }
    for layer, pad_ys in pad_y_by_layer.items():
        pads = {(2, y, "RectangleAperture", None, 1.4, 1.2) for y in pad_ys}
        assert _flash_signatures(tmp_path / f"{layer}.gbr", HEIGHT) == via_flashes | pads

    drills = ExcellonFile.open(tmp_path / "PTH.drl")
    assert {(obj.x, HEIGHT - obj.y, obj.aperture.diameter) for obj in drills.objects} == (
        {(2, y, 0.8) for y in (2, 4, 6, 8, 10)} | {(7, y, 0.4) for y in (2, 4, 6)}
    )


def test_plated_copper_matches_native_plot(controlled_board, tmp_path):
    if not (cli := which("kicad-cli")):
        pytest.skip("native KiCad plotter unavailable")
    pcb_path = tmp_path / "control.kicad_pcb"
    controlled_board.to_file(str(pcb_path))
    native = tmp_path / "native"
    result = run([
        cli, "pcb", "export", "gerbers", "--no-protel-ext", "--layers", "F.Cu,In1.Cu,In2.Cu,B.Cu",
        "--output", str(native), str(pcb_path),
    ], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr

    custom = tmp_path / "custom"
    board = Board.from_file(str(pcb_path))
    _export_blind_gerbers(board, box(0, 0, 10, HEIGHT), {}, HEIGHT, custom, native_pth=True)
    assert audit_fabrication_lands(pcb_path, custom, y_flip_mm=HEIGHT, native_pth=True)["passed"]
    assert audit_fabrication_lands(pcb_path, custom, y_flip_mm=HEIGHT)["status"] == "FAIL"
    masked = tmp_path / "masked"
    _export_blind_gerbers(board, box(0, 0, 10, HEIGHT), {}, HEIGHT, masked)
    assert audit_fabrication_lands(pcb_path, masked, y_flip_mm=HEIGHT, native_pth=True)["status"] == "FAIL"
    for layer in COPPER_NAMES:
        assert _flash_signatures(custom / f"{layer}.gbr", HEIGHT) == _flash_signatures(
            native / f"control-{layer}.gbr", 0,
        )


def test_two_layer_stack_does_not_gain_inner_plated_lands(controlled_board, tmp_path):
    controlled_board.layers = [layer for layer in controlled_board.layers if layer.name not in {"In1.Cu", "In2.Cu"}]
    controlled_board.footprints[0].pads.pop()  # This fixture's last pad explicitly requires In1.Cu.

    _export_blind_gerbers(controlled_board, box(0, 0, 10, HEIGHT), {}, HEIGHT, tmp_path)

    assert len(_flash_signatures(tmp_path / "F_Cu.gbr", HEIGHT)) == 7
    assert len(_flash_signatures(tmp_path / "B_Cu.gbr", HEIGHT)) == 7
    assert not _flash_signatures(tmp_path / "In1_Cu.gbr", HEIGHT)
    assert not _flash_signatures(tmp_path / "In2_Cu.gbr", HEIGHT)


@pytest.mark.parametrize("keep_ends", [False, True])
@pytest.mark.parametrize("feature", ["pad", "via"])
def test_export_rejects_connectivity_dependent_lands(controlled_board, tmp_path, keep_ends, feature):
    obj = controlled_board.footprints[0].pads[0] if feature == "pad" else controlled_board.traceItems[0]
    obj.removeUnusedLayers = True
    obj.keepEndLayers = keep_ends
    out = tmp_path / "gerbers"
    with pytest.raises(ValueError, match=f"remove_unused_layers on .*{feature}"):
        _export_blind_gerbers(controlled_board, box(0, 0, 10, HEIGHT), {}, HEIGHT, out)
    assert not out.exists()


@pytest.mark.parametrize("attribute,value,reason", [
    ("layers", ["In3.Cu"], "copper layers"),
    ("shape", "custom", "land shape"),
])
def test_unsupported_plated_pad_is_not_silently_plotted(controlled_board, tmp_path, attribute, value, reason):
    setattr(controlled_board.footprints[0].pads[0], attribute, value)
    out = tmp_path / "gerbers"
    with pytest.raises(ValueError, match=f"Unsupported Gerber .*{reason}"):
        _export_blind_gerbers(controlled_board, box(0, 0, 10, HEIGHT), {}, HEIGHT, out)
    assert not out.exists()


@pytest.mark.parametrize("via_type,layers", [
    ("blind", ["F.Cu", "In2.Cu"]),
    ("blind", ["In1.Cu", "In2.Cu"]),
    ("micro", ["F.Cu", "In1.Cu"]),
    (None, ["F.Cu", "In2.Cu"]),
    (None, ["F.Cu"]),
])
def test_unsupported_via_depth_is_not_exported_as_through_hole(controlled_board, tmp_path, via_type, layers):
    via = controlled_board.traceItems[0]
    via.type = via_type
    via.layers = layers
    out = tmp_path / "gerbers"
    with pytest.raises(ValueError, match="Unsupported Gerber via span"):
        _export_blind_gerbers(controlled_board, box(0, 0, 10, HEIGHT), {}, HEIGHT, out)
    assert not out.exists()


@pytest.fixture
def strict_inputs(monkeypatch):
    inputs = []
    original = PyGerberFile.parse

    def counted(file, **options):
        if options.get("on_parser_error") == OnParserErrorEnum.Raise:
            inputs.append(file.source_code)
        return original(file, **options)

    monkeypatch.setattr(PyGerberFile, "parse", counted)
    return inputs


def test_solver_reuses_only_identical_copper_in_saved_land_audit(controlled_board, tmp_path, strict_inputs):
    pcb = tmp_path / "routed.kicad_pcb"
    controlled_board.to_file(str(pcb))
    outline = box(0, 0, 10, HEIGHT)
    _export_blind_gerbers(controlled_board, outline, {}, HEIGHT, tmp_path)
    parser = StrictCopperParser(reuse=True)
    solver = _audit_blind_output(controlled_board, outline, {}, tmp_path, HEIGHT, copper_parser=parser)
    assert solver["pygerber_all_ok"] and len(solver["pygerber_by_layer"]) == 11
    copper = [(tmp_path / f"{layer}.gbr").read_bytes().decode() for layer in COPPER_NAMES]
    assert strict_inputs == list(dict.fromkeys(copper))
    count = len(strict_inputs)

    first = audit_fabrication_lands(pcb, tmp_path, y_flip_mm=HEIGHT, copper_parser=parser)
    assert first["status"] == "PASS" and len(strict_inputs) == count
    assert audit_fabrication_lands(pcb, tmp_path, y_flip_mm=HEIGHT) == first
    assert strict_inputs[count:] == copper  # Independent verification starts fresh.

    inner = tmp_path / "In1_Cu.gbr"
    artwork = inner.read_bytes()
    inner.write_bytes(artwork.replace(b"\n", b"\r\n"))
    previous = len(strict_inputs)
    changed = audit_fabrication_lands(pcb, tmp_path, y_flip_mm=HEIGHT, copper_parser=parser)
    assert changed["status"] == "PASS" and changed["sha256"][str(inner)] != first["sha256"][str(inner)]
    assert strict_inputs[previous:] == [inner.read_bytes().decode()]

    inner.write_bytes(b"\n".join(line for line in artwork.split(b"\n") if not line.endswith(b"D03*")))
    parser.parse(inner.read_bytes().decode())
    missing = audit_fabrication_lands(pcb, tmp_path, y_flip_mm=HEIGHT, copper_parser=parser)
    assert missing["status"] == "FAIL" and not missing["issues"]
    assert {entry["reason"] for entry in missing["layers"]["In1.Cu"]["findings"]} == {"missing_land"}


def test_failed_strict_copper_parse_is_retried(controlled_board, tmp_path, strict_inputs):
    pcb = tmp_path / "routed.kicad_pcb"
    controlled_board.to_file(str(pcb))
    _export_blind_gerbers(controlled_board, box(0, 0, 10, HEIGHT), {}, HEIGHT, tmp_path)
    inner = tmp_path / "In1_Cu.gbr"
    original = inner.read_bytes()
    bad = original.replace(b"D10*\n", b"D99*\n", 1)
    assert bad != original
    parser = StrictCopperParser(reuse=True)
    parser.parse(original.decode())
    inner.write_bytes(bad)
    for attempt in (1, 2):
        report = audit_fabrication_lands(pcb, tmp_path, y_flip_mm=HEIGHT, copper_parser=parser)
        assert report["status"] == "UNKNOWN" and not report["passed"]
        assert [issue["path"] for issue in report["issues"]] == [str(inner)]
        assert strict_inputs.count(bad.decode()) == attempt
    inner.write_bytes(original)
    assert audit_fabrication_lands(pcb, tmp_path, y_flip_mm=HEIGHT, copper_parser=parser)["passed"]
