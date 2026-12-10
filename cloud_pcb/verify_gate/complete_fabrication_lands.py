"""Complete verified missing inner-layer lands in a frozen solver CAM packet."""

import hashlib
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from gerbonara.graphic_objects import Line
from kiutils.board import Board
from kiutils.items.gritems import GrLine
from shapely.geometry import LineString
from shapely.ops import polygonize_full

from cloud_pcb.general_solver.optimization import GERBER_LAYERS
from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drill_files
from cloud_pcb.verify_gate.fabrication_lands import (
    _layer_evidence, _read_artwork, _read_plated_lands, audit_fabrication_lands,
)
from cloud_pcb.verify_gate.gerber_drc import _gerber_layer_union, _gerbonara_obj_to_shapely

_INNER = ("In1.Cu", "In2.Cu")
_OUTER = ("F.Cu", "B.Cu")
_DRILLS = {"PTH.drl", "NPTH.drl"}


def _sha(content):
    return hashlib.sha256(content).hexdigest()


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
    cam = case_dir / "gerbers"
    names = GERBER_LAYERS | _DRILLS
    if cam.is_symlink() or {path.name for path in cam.iterdir()} != names:
        raise ValueError("expected the original solver CAM file set")
    files = ["routed.kicad_pcb", "effective_spec.json", *(f"gerbers/{name}" for name in sorted(names))]
    frozen = {}
    for name in files:
        path = case_dir / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"expected regular archived file: {name}")
        content = path.read_bytes()
        if _sha(content) != record["artifacts"].get((root / name).as_posix()):
            raise ValueError(f"source artifact hash mismatch: {name}")
        frozen[name] = content
    return frozen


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
    geometry = _gerbonara_obj_to_shapely(item)
    if geometry is None:
        raise ValueError(f"unsupported inner Gerber object: {type(item).__name__}")
    return type(item), item.polarity_dark, geometry.wkb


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
    if manifest.is_symlink():
        raise ValueError("expected the original manifest file")
    source_manifest = manifest.read_bytes()
    frozen = _frozen_files(case_dir, source_manifest)
    height = float(json.loads(frozen["effective_spec.json"])["board_outline_mm"]["height"])
    if not math.isfinite(height) or height <= 0:
        raise ValueError("invalid Y datum in archived effective specification")
    layers, lands = _read_plated_lands(frozen["routed.kicad_pcb"].decode("utf-8"), height)
    if set(layers) != set(_INNER + _OUTER):
        raise ValueError("requires a four-layer solver board")
    artwork_by_layer = {}
    matches_by_layer = {}
    previous = {}
    for layer in layers:
        filename = layer.replace(".", "_") + ".gbr"
        candidates, clears, artwork = _read_artwork(frozen[f"gerbers/{filename}"].decode("utf-8"))
        review, matches = _layer_evidence(layer, lands, candidates, clears)
        for finding in review["findings"]:
            if layer not in _INNER or finding["reason"] != "missing_land":
                raise ValueError(f"{layer}: {finding['reason']} at {finding['source']}")
        artwork_by_layer[layer], matches_by_layer[layer], previous[layer] = artwork, matches, review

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
            added = []
            for index, land in enumerate(lands):
                if layer not in land.layers or index in matches_by_layer[layer]:
                    continue
                source = next((outer for outer in _OUTER if index in matches_by_layer[outer]), None)
                if source is None:
                    raise ValueError(f"{layer}: no verified outer land to copy for {land.source}")
                added.append(artwork_by_layer[source].objects[matches_by_layer[source][index]])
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
            status="PASS", scope="plated_land_completeness_and_drill_correspondence",
            case_id=case_dir.name, source_manifest_sha256=_sha(source_manifest),
            source_sha256=inputs, changed_artifacts=changed,
            output_sha256=outputs, added_plated_lands=additions,
            plated_lands_before=previous, plated_lands_after=measured["layers"],
            drill_evidence=drill_evidence, inner_edge_before=edge_before, inner_edge_after=edge_after,
        )
        (staged / "receipt.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        _publish(staged, destination)
    return report
