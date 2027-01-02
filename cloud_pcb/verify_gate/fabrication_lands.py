"""Compare saved KiCad plated lands with the standalone solver Gerber packet."""

from __future__ import annotations

import copy
import hashlib
import math
import re
import threading
import warnings
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from gerbonara.apertures import CircleAperture, ObroundAperture, RectangleAperture
from gerbonara.graphic_objects import Flash, Line, Region
from gerbonara.rs274x import GerberFile
from gerbonara.utils import MM
from kiutils.board import Board
from kiutils.items.brditems import Via
from kiutils.utils.sexpr import parse_sexp
from pygerber.gerberx3.api.v2 import GerberFile as StrictGerber
from pygerber.gerberx3.api.v2 import OnParserErrorEnum
from pyparsing import ParseBaseException, PyparsingDeprecationWarning
from shapely import STRtree
from shapely.affinity import rotate, scale, translate
from shapely.errors import GEOSException
from shapely.geometry import Point, Polygon

from cloud_pcb.general_solver.semantics import local_pad_polygon
from cloud_pcb.layout_route.dsn_ses_bridge import _rotate_kicad
from cloud_pcb.verify_gate.gerber_drc import COPPER_LAYERS, _gerbonara_obj_to_shapely

PLATED_LANDS_GATE = "plated_lands_match_gerbers"

_OUTER = frozenset(("F.Cu", "B.Cu"))
_PLATED_SHAPES = frozenset(("circle", "oval", "rect", "roundrect"))
# Solver RS-274X 4:5 metric coordinates round on a 10 nm grid.
_GRID_MM = 0.00001
_PARAMETER = re.compile(r"^%(?:MOMM|FSLAX45Y45|IPPOS|LP[CD]|ADD\d+[COR],[^%*]+)\*%$")
_OPERATION = re.compile(r"^(?:G(?:01|36|37|75)|M02|(?:X-?\d+)?(?:Y-?\d+)?D\d+)\*$")


@dataclass(frozen=True)
class _Land:
    source: dict[str, Any]
    layers: frozenset[str]
    outline: Polygon
    form: str


def _children(expression, kind):
    return [item for item in expression if isinstance(item, list) and item and item[0] == kind]


def _read_plated_lands(text: str, y_flip_mm: float, *, native_pth: bool = False) -> tuple[tuple[str, ...], list[_Land]]:
    tree = parse_sexp(text)
    if not tree or tree[0] != "kicad_pcb":
        raise ValueError("expected a KiCad PCB")
    board = Board.from_sexpr(tree)
    stack = {layer.name for layer in board.layers if layer.name.endswith(".Cu")}
    if stack != _OUTER and stack != set(COPPER_LAYERS):
        raise ValueError(f"unsupported copper stack {sorted(stack)}")
    # KiUtils does not retain newer layer-specific padstack directives.
    features = _children(tree, "via")
    for footprint in _children(tree, "footprint"):
        features.extend(pad for pad in _children(footprint, "pad") if pad[2] == "thru_hole")
    for feature in features:
        if any(_children(feature, name) for name in ("padstack", "zone_layer_connections")):
            raise ValueError("unsupported layer-specific plated padstack")

    lands: list[_Land] = []
    for footprint_index, footprint in enumerate(board.footprints):
        for pad_index, pad in enumerate(footprint.pads):
            if pad.type != "thru_hole":
                continue
            refdes = footprint.properties.get("Reference", footprint.entryName)
            label = f"{refdes} pad {pad.number} at index {pad_index}"
            if pad.removeUnusedLayers or pad.keepEndLayers:
                raise ValueError(f"{label}: conditional copper layers are unsupported")
            if (pad.shape not in _PLATED_SHAPES or pad.drill is None or pad.chamfer
                    or pad.chamferRatio is not None or pad.customPadPrimitives or pad.customPadOptions is not None):
                raise ValueError(f"{label}: unsupported plated pad geometry or missing drill")
            pad_layers = {layer for layer in pad.layers if layer.endswith(".Cu")}
            if pad_layers - stack - {"*.Cu", "F&B.Cu"}:
                raise ValueError(f"{label}: unknown copper layer")
            if "*.Cu" in pad_layers:
                pad_layers.update(stack)
            if "F&B.Cu" in pad_layers:
                pad_layers.update(_OUTER)
            if native_pth:
                if not pad_layers:
                    raise ValueError(f"{label}: missing through-pad copper mask")
                pad_layers = set(stack)
            width, height = float(pad.size.X), float(pad.size.Y)
            if not all(math.isfinite(value) and value > 0 for value in (width, height, float(pad.drill.diameter))):
                raise ValueError(f"{label}: invalid plated pad dimensions")
            if pad.shape == "circle" and width != height:
                raise ValueError(f"{label}: circular pad has unequal diameters")
            ratio = float(0.25 if pad.roundrectRatio is None else pad.roundrectRatio)
            if pad.shape == "roundrect" and not 0 < ratio < 0.5:
                raise ValueError(f"{label}: unsupported roundrect ratio")
            angle = float(pad.position.angle or 0)
            if not math.isfinite(angle) or not math.isfinite(float(footprint.position.angle or 0)):
                raise ValueError(f"{label}: non-finite pad rotation")
            center = Point(float(pad.position.X), float(pad.position.Y))
            center = rotate(center, -float(footprint.position.angle or 0), origin=(0, 0))
            center = translate(center, xoff=float(footprint.position.X), yoff=float(footprint.position.Y))
            if pad.drill.offset is not None:
                offset = pad.drill.offset
                if not all(math.isfinite(value) for value in (offset.X, offset.Y)):
                    raise ValueError(f"{label}: non-finite copper land offset")
                dx, dy = _rotate_kicad(offset.X, offset.Y, angle)
                center = translate(center, xoff=dx, yoff=dy)
            outline = local_pad_polygon(dict(shape=pad.shape, w_mm=width, h_mm=height,
                                             x_rel_mm=0, y_rel_mm=0, roundrect_ratio=ratio,
                                             angle_rel_deg=0 if pad.shape == "circle" else angle))
            outline = translate(outline, xoff=center.x, yoff=center.y)
            outline = translate(scale(outline, yfact=-1, origin=(0, 0)), yoff=y_flip_mm)
            if not outline.is_valid:
                raise ValueError(f"{label}: invalid placed outline")
            orthogonal = math.isclose(angle / 90, round(angle / 90), abs_tol=1e-8, rel_tol=0)
            form = "region" if pad.shape == "roundrect" or not orthogonal else pad.shape
            lands.append(_Land(dict(refdes=refdes, pad=pad.number, footprint_index=footprint_index, pad_index=pad_index),
                               frozenset(pad_layers & stack), outline, form))

    for index, item in enumerate(board.traceItems):
        if not isinstance(item, Via):
            continue
        x, y = float(item.position.X), float(item.position.Y)
        if item.type is not None or len(item.layers) != 2 or set(item.layers) != _OUTER:
            raise ValueError(f"via at ({x}, {y}): unsupported partial-depth span")
        if item.removeUnusedLayers or item.keepEndLayers:
            raise ValueError(f"via at ({x}, {y}): conditional copper layers are unsupported")
        size, drill = float(item.size), float(item.drill)
        if not all(math.isfinite(value) for value in (x, y, size, drill)) or min(size, drill) <= 0:
            raise ValueError(f"via at ({x}, {y}): invalid coordinates or dimensions")
        lands.append(_Land(dict(via_index=index, board_xy_mm=[x, y], net_number=item.net),
                           frozenset(stack), Point(x, y_flip_mm - y).buffer(size / 2), "circle"))
    return tuple(layer for layer in COPPER_LAYERS if layer in stack), lands


class StrictCopperParser:
    """Optionally reuse successful PyGerber checks within one solver run."""

    def __init__(self, *, reuse: bool = False) -> None:
        self.parse = self._parse
        if reuse:
            self.parse = lru_cache(maxsize=len(COPPER_LAYERS))(self._parse)

    @staticmethod
    def _parse(text: str) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            warnings.simplefilter("ignore", PyparsingDeprecationWarning)
            StrictGerber.from_str(text).parse(on_parser_error=OnParserErrorEnum.Raise).get_info()


_ARTWORK_CACHE_MAXSIZE = 64
_ARTWORK_CACHE: OrderedDict[
    str,
    tuple[tuple[tuple[int, str, Polygon], ...], tuple[tuple[int, Polygon], ...], GerberFile],
] = OrderedDict()
_ARTWORK_CACHE_LOCK = threading.Lock()


def clear_artwork_cache() -> None:
    """Clear cached parsed Gerber artwork geometries (primarily for tests/benchmarks)."""
    with _ARTWORK_CACHE_LOCK:
        _ARTWORK_CACHE.clear()


def _parse_artwork_cached(
    text: str, *, need_artwork: bool = True,
) -> tuple[list[tuple[int, str, Polygon]], list[tuple[int, Polygon]], GerberFile | None]:
    cache_key = hashlib.sha256(text.encode("utf-8")).hexdigest()
    with _ARTWORK_CACHE_LOCK:
        cached = _ARTWORK_CACHE.get(cache_key)
        if cached is not None:
            _ARTWORK_CACHE.move_to_end(cache_key)
            candidates_t, clears_t, artwork_obj = cached
            return list(candidates_t), list(clears_t), (copy.deepcopy(artwork_obj) if need_artwork else None)

    with warnings.catch_warnings():
        warnings.simplefilter("error", SyntaxWarning)
        warnings.simplefilter("ignore", PyparsingDeprecationWarning)
        artwork = GerberFile.from_string(text)
    if artwork.import_settings.unit != MM or not artwork.import_settings.is_absolute:
        raise ValueError("Gerber reader did not retain the solver units or coordinate mode")
    apertures = {CircleAperture: "circle", ObroundAperture: "oval", RectangleAperture: "rect"}
    candidates, clears = [], []
    for index, obj in enumerate(artwork.objects):
        if not obj.polarity_dark and not isinstance(obj, Region):
            raise ValueError("unsupported clear operation outside a straight region")
        if isinstance(obj, Line):
            continue
        if isinstance(obj, Flash):
            if type(obj.aperture) not in apertures or obj.aperture.hole_dia not in (None, 0):
                raise ValueError("unsupported plated-land flash aperture")
            geometry = _gerbonara_obj_to_shapely(obj)
            candidates.append((index, apertures[type(obj.aperture)], geometry))
        elif isinstance(obj, Region):
            if any(obj.arc_centers):
                raise ValueError("unsupported curved region")
            geometry = Polygon(obj.outline)
            if not geometry.is_valid:
                raise ValueError("invalid straight Gerber region")
            if obj.polarity_dark:
                candidates.append((index, "region", geometry))
            else:
                clears.append((index, geometry))
        else:
            raise ValueError(f"unsupported solver Gerber object {type(obj).__name__}")

    with _ARTWORK_CACHE_LOCK:
        _ARTWORK_CACHE[cache_key] = (tuple(candidates), tuple(clears), artwork)
        _ARTWORK_CACHE.move_to_end(cache_key)
        while len(_ARTWORK_CACHE) > _ARTWORK_CACHE_MAXSIZE:
            _ARTWORK_CACHE.popitem(last=False)

    return candidates, clears, (copy.deepcopy(artwork) if need_artwork else None)


def _read_artwork(
    text: str, copper_parser: StrictCopperParser | None = None, *, _need_artwork: bool = True,
) -> tuple[list[tuple[int, str, Polygon]], list[tuple[int, Polygon]], GerberFile | None]:
    if copper_parser is None:
        copper_parser = StrictCopperParser()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or lines[-1] != "M02*" or any(lines.count(token) != 1
                                                 for token in ("M02*", "%MOMM*%", "%FSLAX45Y45*%")):
        raise ValueError("requires complete absolute metric 4:5 solver Gerber")
    for line in lines:
        if re.fullmatch(r"G04[^*]*\*", line):
            if line[3:].lstrip().startswith("#@!"):
                raise ValueError("unsupported structured Gerber attribute comment")
            continue
        if not (_PARAMETER.fullmatch(line) or _OPERATION.fullmatch(line)):
            raise ValueError(f"unsupported solver Gerber statement {line[:60]!r}")
    copper_parser.parse(text)
    return _parse_artwork_cached(text, need_artwork=_need_artwork)


def _layer_evidence(layer: str, lands: list[_Land], candidates, clears) -> tuple[dict[str, Any], dict[int, int]]:
    observed = STRtree([item[2] for item in candidates])
    clear_geometry = STRtree([item[1] for item in clears])
    findings = []
    claimed: dict[int, dict[str, Any]] = {}
    matches = {}
    for land_index, land in enumerate(lands):
        expected = land.outline
        live, erased = [], []
        for match in observed.query(expected):
            index, form, shape = candidates[match]
            if form != land.form or abs(shape.area - expected.area) > expected.length * _GRID_MM:
                continue
            if shape.boundary.hausdorff_distance(expected.boundary) > _GRID_MM:
                continue
            overwritten = any(clears[clear][0] > index and shape.intersection(clears[clear][1]).area > 0
                              for clear in clear_geometry.query(shape))
            (erased if overwritten else live).append(index)
        finding = dict(source=land.source, land_xy_mm=list(expected.centroid.coords[0]),
                       art_object_indices=sorted(live), overwritten_object_indices=sorted(erased))
        if layer not in land.layers:
            if live:
                findings.append(dict(finding, reason="unexpected_land"))
        elif not live:
            findings.append(dict(finding, reason="cleared_land" if erased else "missing_land"))
        elif len(live) != 1:
            findings.append(dict(finding, reason="ambiguous_land"))
        elif live[0] in claimed:
            findings.append(dict(finding, reason="shared_artwork_object", other_source=claimed[live[0]]))
        else:
            claimed[live[0]] = land.source
            matches[land_index] = live[0]
    return dict(expected_count=sum(layer in land.layers for land in lands), matched_count=len(matches),
                findings=findings), matches


def audit_fabrication_lands(
    pcb: Path, gerbers: Path, *, y_flip_mm: float, copper_parser: StrictCopperParser | None = None,
    native_pth: bool = False,
) -> dict[str, Any]:
    """Read both saved inputs and report per-layer plated-land correspondence."""
    if copper_parser is None:
        copper_parser = StrictCopperParser()
    issues: list[dict[str, str]] = []
    reports: dict[str, Any] = {}
    inputs: dict[str, str] = {}
    report = dict(status="UNKNOWN", passed=False, pcb=str(pcb), gerbers=str(gerbers),
                  y_flip_mm=y_flip_mm if math.isfinite(y_flip_mm) else None,
                  sha256=inputs, layers=reports, issues=issues)

    def read(path: Path) -> str:
        raw = path.read_bytes()
        inputs[str(path)] = hashlib.sha256(raw).hexdigest()
        return raw.decode("utf-8")

    try:
        if report["y_flip_mm"] is None:
            raise ValueError("Y-flip datum must be finite")
        if type(native_pth) is not bool:
            raise ValueError("native_pth must be boolean")
        if native_pth:
            report["pth_policy"] = "native_all_layers"
        layers, lands = _read_plated_lands(read(pcb), y_flip_mm, native_pth=native_pth)
    except (OSError, ValueError, TypeError, AttributeError, IndexError, AssertionError, GEOSException) as exc:
        issues.append(dict(path=str(pcb), reason=str(exc)))
        return report

    for layer in layers:
        path = gerbers / (layer.replace(".", "_") + ".gbr")
        try:
            candidates, clears, _ = _read_artwork(read(path), copper_parser, _need_artwork=False)
            reports[layer], _ = _layer_evidence(layer, lands, candidates, clears)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, SyntaxError, SyntaxWarning, ParseBaseException, GEOSException) as exc:
            issues.append(dict(path=str(path), reason=str(exc)))

    if any(result["findings"] for result in reports.values()):
        report["status"] = "FAIL"
    elif not issues:
        report.update(status="PASS", passed=True)
    return report
