"""Complete verified missing inner-layer lands in a frozen solver CAM packet."""

import hashlib
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from gerbonara.graphic_objects import Flash, Line, Region
from kiutils.board import Board
from kiutils.items.gritems import GrLine
from shapely.geometry import LineString
from shapely.ops import polygonize_full

from cloud_pcb.general_solver.optimization import GERBER_LAYERS
from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drill_files
from cloud_pcb.verify_gate.fabrication_lands import (
    _layer_evidence, _read_artwork, _read_plated_lands, audit_fabrication_lands,
)
from cloud_pcb.verify_gate.gerber_drc import _gerber_layer_union

_INNER = ("In1.Cu", "In2.Cu")
_OUTER = ("F.Cu", "B.Cu")
_DRILLS = {"PTH.drl", "NPTH.drl"}
_SCOPE = "plated_land_completeness_and_drill_correspondence"
_CAM_NAMES = GERBER_LAYERS | _DRILLS
_PACKET_FILES = ("routed.kicad_pcb", "effective_spec.json",
                 *(f"gerbers/{name}" for name in sorted(_CAM_NAMES)))


def _sha(content):
    return hashlib.sha256(content).hexdigest()


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate receipt field")
    return fields


def _read_regular(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"expected regular archived file: {path}")
    return path.read_bytes()


def _read_cam_files(directory):
    cam = directory / "gerbers"
    if directory.is_symlink() or cam.is_symlink() or {path.name for path in cam.iterdir()} != _CAM_NAMES:
        raise ValueError("expected the original solver CAM file set")
    return {name: _read_regular(directory / name) for name in _PACKET_FILES}


def _frozen_files(case_dir, manifest_bytes):
    if case_dir.is_symlink():
        raise ValueError("expected a regular archived case directory")
    manifest = json.loads(manifest_bytes)
    records = [entry for entry in manifest["cases"] if entry["id"] == case_dir.name]
    if len(records) != 1 or records[0]["status"] != "complete":
        raise ValueError("expected one completed case in the source manifest")
    record = records[0]
    root = Path(record["outdir"])
    if root.is_absolute() or ".." in root.parts or root.name != case_dir.name:
        raise ValueError("invalid case directory in the source manifest")
    frozen = _read_cam_files(case_dir)
    for name, content in frozen.items():
        if _sha(content) != record["artifacts"].get((root / name).as_posix()):
            raise ValueError(f"source artifact hash mismatch: {name}")
    return frozen


def _height(frozen):
    height = float(json.loads(frozen["effective_spec.json"])["board_outline_mm"]["height"])
    if not math.isfinite(height) or height <= 0:
        raise ValueError("invalid Y datum in archived effective specification")
    return height


def _completion_source(frozen, height):
    layers, lands = _read_plated_lands(frozen["routed.kicad_pcb"].decode("utf-8"), height)
    if set(layers) != set(_INNER + _OUTER):
        raise ValueError("requires a four-layer solver board")
    artwork_by_layer, matches_by_layer, previous = {}, {}, {}
    for layer in layers:
        filename = layer.replace(".", "_") + ".gbr"
        candidates, clears, artwork = _read_artwork(frozen[f"gerbers/{filename}"].decode("utf-8"))
        review, matches = _layer_evidence(layer, lands, candidates, clears)
        for finding in review["findings"]:
            if layer not in _INNER or finding["reason"] != "missing_land":
                raise ValueError(f"{layer}: {finding['reason']} at {finding['source']}")
        artwork_by_layer[layer], matches_by_layer[layer], previous[layer] = artwork, matches, review
    return lands, artwork_by_layer, matches_by_layer, previous


def _expected_additions(layer, lands, artwork_by_layer, matches_by_layer):
    additions = []
    for index, land in enumerate(lands):
        if layer not in land.layers or index in matches_by_layer[layer]:
            continue
        source = next((outer for outer in _OUTER if index in matches_by_layer[outer]), None)
        if source is None:
            raise ValueError(f"{layer}: no verified outer land to copy for {land.source}")
        additions.append(artwork_by_layer[source].objects[matches_by_layer[source][index]])
    return additions


def _outline(lines):
    polygon, cuts, dangles, invalid = polygonize_full(lines)
    if len(polygon.geoms) != 1 or any(not extra.is_empty for extra in (cuts, dangles, invalid)):
        raise ValueError("expected one closed straight-segment board outline")
    outline = polygon.geoms[0]
    if not outline.is_valid or outline.interiors:
        raise ValueError("expected a valid board outline without internal cutouts")
    return outline


def _edge_evidence(board_path, gerbers, height):
    board = Board.from_file(str(board_path))
    outline_items = [item for item in board.graphicItems if getattr(item, "layer", None) == "Edge.Cuts"]
    if not all(isinstance(item, GrLine) for item in outline_items):
        raise ValueError("unsupported KiCad board-edge shape")
    board_outline = _outline(
        [LineString([(item.start.X, height - item.start.Y), (item.end.X, height - item.end.Y)])
         for item in outline_items]
    )
    edge_path = gerbers / "Edge_Cuts.gbr"
    _, _, edge = _read_artwork(edge_path.read_text())

    if not all(isinstance(item, Line) and item.polarity_dark for item in edge.objects):
        raise ValueError("unsupported Gerber board-edge shape")
    outline = _outline(
        [LineString([(item.x1, item.y1), (item.x2, item.y2)]) for item in edge.objects]
    )
    if board_outline.boundary.hausdorff_distance(outline.boundary) > 0.00001:
        raise ValueError("Gerber board outline does not match the saved PCB")
    return outline


def _edge_measurement(outline, file):
    copper, _, _ = _gerber_layer_union(file)
    if copper.is_empty:
        return dict(distance_mm=None, outside_board_mm2=0.)
    return dict(distance_mm=round(outline.boundary.distance(copper), 6),
                outside_board_mm2=round(copper.difference(outline).area, 9))


def _object_signature(item):
    identity = (type(item), item.polarity_dark, item.unit)
    # Gerbonara aperture equality retains the aperture type, dimensions and drill
    # parameters while ignoring its renumbering during serialization.
    if isinstance(item, Line):
        return (*identity, item.x1, item.y1, item.x2, item.y2, item.aperture)
    if isinstance(item, Flash):
        return (*identity, item.x, item.y, item.aperture)
    if isinstance(item, Region):
        return (*identity, tuple(item.outline), tuple(item.arc_centers))
    raise ValueError(f"unsupported inner Gerber object: {type(item).__name__}")


def _rewrite_inner(artwork, additions, path):
    unchanged = [_object_signature(item) for item in artwork.objects]
    expected = [*unchanged, *(_object_signature(item) for item in additions)]
    artwork.objects.extend(additions)
    raw = artwork.write_to_bytes().decode("utf-8")
    normalized = ["G75*" if line == "G75" else line.replace("**", "*") for line in raw.splitlines()]
    text = "\n".join(normalized) + "\n"
    _, _, written = _read_artwork(text)
    if [_object_signature(item) for item in written.objects] != expected:
        raise ValueError(f"{path.name}: writing the additions changed existing or copied artwork")
    path.write_text(text, encoding="utf-8")


def _publish(staged, destination):
    # Reserve the name before rename, which can replace an empty directory.
    destination.mkdir()
    reserved = destination.stat(follow_symlinks=False)
    try:
        staged.rename(destination)
    except OSError:
        try:
            remaining = destination.stat(follow_symlinks=False)
            if (remaining.st_dev, remaining.st_ino) == (reserved.st_dev, reserved.st_ino):
                destination.rmdir()
        except OSError:
            pass
        raise


def complete_fabrication_lands(case_dir: Path, manifest: Path, destination: Path):
    """Publish an independent artifact copy. Existing packets are never written."""
    if destination.is_symlink() or destination.exists():
        raise FileExistsError(f"destination already exists: {destination}")
    source_manifest = _read_regular(manifest)
    frozen = _frozen_files(case_dir, source_manifest)
    height = _height(frozen)
    lands, artwork_by_layer, matches_by_layer, previous = _completion_source(frozen, height)

    with TemporaryDirectory(prefix=".pcb-land-completion-", dir=destination.parent) as temporary:
        staged = Path(temporary) / "packet"
        gerbers = staged / "gerbers"
        gerbers.mkdir(parents=True)
        for name, content in frozen.items():
            (staged / name).write_bytes(content)
        board = staged / "routed.kicad_pcb"
        drill_evidence = audit_fabrication_drill_files(
            board, gerbers / "PTH.drl", gerbers / "NPTH.drl", y_flip_mm=height,
        )
        if drill_evidence["status"] != "PASS":
            raise ValueError(f"saved PCB and archived drill files do not match: {drill_evidence}")
        outline = _edge_evidence(board, gerbers, height)
        edge_before, edge_after, additions = {}, {}, {}
        for layer in _INNER:
            path = gerbers / (layer.replace(".", "_") + ".gbr")
            edge_before[layer] = _edge_measurement(outline, path)
            added = _expected_additions(layer, lands, artwork_by_layer, matches_by_layer)
            if added:
                _rewrite_inner(artwork_by_layer[layer], added, path)
            additions[layer] = len(added)
            edge_after[layer] = _edge_measurement(outline, path)

        measured = audit_fabrication_lands(board, gerbers, y_flip_mm=height)
        if measured["status"] != "PASS":
            raise ValueError(f"completed CAM did not reconcile with saved PCB: {measured['issues'] or measured['layers']}")
        inputs = {name: _sha(content) for name, content in frozen.items()}
        outputs = {name: _sha((staged / name).read_bytes()) for name in frozen}
        changed = [name for name, before in inputs.items() if outputs[name] != before]
        report = dict(
            status="PASS", scope=_SCOPE,
            case_id=case_dir.name, source_manifest_sha256=_sha(source_manifest),
            source_sha256=inputs, changed_artifacts=changed,
            output_sha256=outputs, added_plated_lands=additions,
            plated_lands_before=previous, plated_lands_after=measured["layers"],
            drill_evidence=drill_evidence, inner_edge_before=edge_before, inner_edge_after=edge_after,
        )
        (staged / "receipt.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        _publish(staged, destination)
    return report


def verify_completed_fabrication_lands(packet: Path, case_dir: Path, manifest: Path):
    """Reconcile a completed packet with a trusted source and independently measure its CAM."""
    if packet.is_symlink() or {path.name for path in packet.iterdir()} != {
            "gerbers", "routed.kicad_pcb", "effective_spec.json", "receipt.json"}:
        raise ValueError("expected one completed packet with its original file set")
    receipt_bytes = _read_regular(packet / "receipt.json")
    receipt = json.loads(receipt_bytes, object_pairs_hook=_unique_fields)
    if not isinstance(receipt, dict):
        raise ValueError("expected a JSON receipt object")
    source_manifest = _read_regular(manifest)
    source = _frozen_files(case_dir, source_manifest)
    output = _read_cam_files(packet)
    inputs = {name: _sha(content) for name, content in source.items()}
    outputs = {name: _sha(content) for name, content in output.items()}
    changed = [name for name in _PACKET_FILES if inputs[name] != outputs[name]]
    verification = dict(status="PASS", scope=_SCOPE, case_id=case_dir.name,
                        source_manifest_sha256=_sha(source_manifest), source_sha256=inputs,
                        output_sha256=outputs, changed_artifacts=changed)
    for key, expected in verification.items():
        claimed = receipt.get(key)
        if claimed == expected:
            continue
        if isinstance(expected, dict) and isinstance(claimed, dict):
            different = sorted(name for name in expected.keys() | claimed.keys()
                               if name not in expected or expected[name] != claimed.get(name))
            raise ValueError(f"receipt mismatch: {key} ({', '.join(different)})")
        raise ValueError(f"receipt mismatch: {key}")
    if set(changed) - {"gerbers/In1_Cu.gbr", "gerbers/In2_Cu.gbr"}:
        raise ValueError("completed packet changed an artifact outside the inner copper layers")

    height = _height(source)
    lands, artwork, matches, before = _completion_source(source, height)
    additions = {}
    for layer in _INNER:
        name = f"gerbers/{layer.replace('.', '_')}.gbr"
        added = _expected_additions(layer, lands, artwork, matches)
        additions[layer] = len(added)
        if not added:
            if output[name] != source[name]:
                raise ValueError(f"{layer}: completed packet rewrote a layer with no missing lands")
            continue
        _, _, actual = _read_artwork(output[name].decode("utf-8"))
        expected = (*artwork[layer].objects, *added)
        if [_object_signature(item) for item in actual.objects] != [_object_signature(item) for item in expected]:
            raise ValueError(f"{layer}: completed artwork does not contain exactly the verified additions")

    # Audit a private snapshot of the exact bytes checked above.
    with TemporaryDirectory(prefix="pcb-land-verification-") as temporary:
        snapshot = Path(temporary)
        gerbers = snapshot / "gerbers"
        gerbers.mkdir()
        for name, content in output.items():
            (snapshot / name).write_bytes(content)
        board = snapshot / "routed.kicad_pcb"
        measured = audit_fabrication_lands(board, gerbers, y_flip_mm=height)
        if measured["status"] != "PASS":
            raise ValueError(f"completed CAM land audit failed: {measured['issues'] or measured['layers']}")
        drills = audit_fabrication_drill_files(
            board, gerbers / "PTH.drl", gerbers / "NPTH.drl", y_flip_mm=height,
        )
        if drills["status"] != "PASS":
            raise ValueError(f"completed CAM drill audit failed: {drills}")
        outline = _edge_evidence(board, gerbers, height)
        edge_before, edge_after = {}, {}
        for layer in _INNER:
            filename = f"{layer.replace('.', '_')}.gbr"
            original = snapshot / filename
            original.write_bytes(source[f"gerbers/{filename}"])
            edge_before[layer] = _edge_measurement(outline, original)
            edge_after[layer] = _edge_measurement(outline, gerbers / filename)

    measurements = dict(added_plated_lands=additions, plated_lands_before=before,
                        plated_lands_after=measured["layers"], drill_evidence=drills,
                        inner_edge_before=edge_before, inner_edge_after=edge_after)
    if verification.keys() | measurements.keys() != receipt.keys():
        raise ValueError("receipt fields do not match the completed packet format")
    for key, expected in measurements.items():
        if json.dumps(receipt[key], sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise ValueError(f"receipt does not match independent measurement: {key}")
    return dict(receipt_sha256=_sha(receipt_bytes), **verification, **measurements)
