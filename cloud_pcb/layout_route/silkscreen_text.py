"""Board-agnostic vector stroke-font silkscreen renderer and keepout placer.

Provides a pure-Python stroke font (uppercase, lowercase, digits, and common
punctuation), emits KiCad ``FpLine`` / ``GrLine`` objects (and S-expressions) as
well as ``gerbonara`` RS-274X line primitives for ``F_SilkS`` / ``B_SilkS``, and
uses ``shapely`` to place labels around component bounding boxes while avoiding
solder-mask openings, board edges, and previously placed silkscreen boxes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from gerbonara.apertures import CircleAperture
from gerbonara.graphic_objects import Line as GbLine
from gerbonara.rs274x import GerberFile as GbGerberFile
from gerbonara.utils import MM
from kiutils.items.common import Position, Stroke
from kiutils.items.fpitems import FpLine
from kiutils.items.gritems import GrLine
from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

# Stroke glyphs defined on a normalized width x height grid (X: 0..4, Y: 0..6, Y-up).
# Each glyph is a tuple of polylines; each polyline is a tuple of (x, y) points.
_GLYPH_W = 4.0
_GLYPH_H = 6.0

_GLYPHS: dict[str, tuple[tuple[tuple[float, float], ...], ...]] = {
    " ": (),
    # Uppercase A-Z
    "A": (((0, 0), (2, 6), (4, 0)), ((0.8, 2.2), (3.2, 2.2))),
    "B": (((0, 0), (0, 6), (3, 6), (3.8, 5.2), (3.8, 3.8), (3, 3), (0, 3)), ((3, 3), (4, 2.2), (4, 0.8), (3, 0), (0, 0))),
    "C": (((4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0), (3, 0), (4, 1)),),
    "D": (((0, 0), (0, 6), (2.6, 6), (4, 4.5), (4, 1.5), (2.6, 0), (0, 0)),),
    "E": (((4, 6), (0, 6), (0, 0), (4, 0)), ((0, 3), (3, 3))),
    "F": (((4, 6), (0, 6), (0, 0)), ((0, 3), (3, 3))),
    "G": (((4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0), (3, 0), (4, 1), (4, 3), (2.2, 3)),),
    "H": (((0, 0), (0, 6)), ((4, 0), (4, 6)), ((0, 3), (4, 3))),
    "I": (((1, 6), (3, 6)), ((2, 6), (2, 0)), ((1, 0), (3, 0))),
    "J": (((1, 6), (4, 6)), ((3, 6), (3, 1), (2, 0), (1, 0), (0, 1))),
    "K": (((0, 0), (0, 6)), ((4, 6), (0, 2.6)), ((1.3, 3.7), (4, 0))),
    "L": (((0, 6), (0, 0), (4, 0)),),
    "M": (((0, 0), (0, 6), (2, 2.8), (4, 6), (4, 0)),),
    "N": (((0, 0), (0, 6), (4, 0), (4, 6)),),
    "O": (((1, 0), (3, 0), (4, 1), (4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0)),),
    "P": (((0, 0), (0, 6), (3, 6), (4, 5), (4, 4), (3, 3), (0, 3)),),
    "Q": (((1, 0), (3, 0), (4, 1), (4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0)), ((2.2, 2), (4, 0))),
    "R": (((0, 0), (0, 6), (3, 6), (4, 5), (4, 4), (3, 3), (0, 3)), ((2.2, 3), (4, 0))),
    "S": (((4, 5), (3, 6), (1, 6), (0, 5), (0, 4), (1, 3), (3, 3), (4, 2), (4, 1), (3, 0), (1, 0), (0, 1)),),
    "T": (((0, 6), (4, 6)), ((2, 6), (2, 0))),
    "U": (((0, 6), (0, 1), (1, 0), (3, 0), (4, 1), (4, 6)),),
    "V": (((0, 6), (2, 0), (4, 6)),),
    "W": (((0, 6), (0.8, 0), (2, 3), (3.2, 0), (4, 6)),),
    "X": (((0, 6), (4, 0)), ((0, 0), (4, 6))),
    "Y": (((0, 6), (2, 3), (4, 6)), ((2, 3), (2, 0))),
    "Z": (((0, 6), (4, 6), (0, 0), (4, 0)),),
    # Lowercase a-z
    "a": (((0.6, 3.4), (1.4, 4), (3, 4), (3.8, 3.2), (3.8, 0)), ((3.8, 2), (1.2, 2), (0.4, 1.3), (0.4, 0.7), (1.2, 0), (3, 0), (3.8, 0.8))),
    "b": (((0.4, 6), (0.4, 0)), ((0.4, 3), (1.2, 4), (2.8, 4), (3.8, 3), (3.8, 1), (2.8, 0), (1.2, 0), (0.4, 1))),
    "c": (((3.8, 3.2), (3, 4), (1.2, 4), (0.4, 3.2), (0.4, 0.8), (1.2, 0), (3, 0), (3.8, 0.8)),),
    "d": (((3.8, 6), (3.8, 0)), ((3.8, 3), (3, 4), (1.2, 4), (0.4, 3), (0.4, 1), (1.2, 0), (3, 0), (3.8, 1))),
    "e": (((0.4, 2), (3.8, 2), (3.8, 3), (3, 4), (1.2, 4), (0.4, 3), (0.4, 1), (1.2, 0), (3.2, 0)),),
    "f": (((3.4, 5.4), (2.8, 6), (2, 6), (1.4, 5.2), (1.4, 0)), ((0.4, 4), (3, 4))),
    "g": (((3.8, 3), (3, 4), (1.2, 4), (0.4, 3), (0.4, 1), (1.2, 0), (3, 0), (3.8, 1)), ((3.8, 4), (3.8, -0.8), (3, -1.6), (1.2, -1.6), (0.6, -1))),
    "h": (((0.4, 6), (0.4, 0)), ((0.4, 2.8), (1.4, 4), (2.8, 4), (3.8, 3), (3.8, 0))),
    "i": (((2, 4), (2, 0)), ((2, 5.4), (2, 5.8))),
    "j": (((2.8, 4), (2.8, -0.8), (2, -1.6), (1, -1.6)), ((2.8, 5.4), (2.8, 5.8))),
    "k": (((0.4, 6), (0.4, 0)), ((3.6, 4), (0.4, 1.5)), ((1.8, 2.6), (3.6, 0))),
    "l": (((1.6, 6), (1.6, 0.8), (2.4, 0)),),
    "m": (((0.2, 0), (0.2, 4)), ((0.2, 3), (1, 4), (1.8, 3.2), (2.1, 0)), ((2.1, 3), (2.9, 4), (3.7, 3.2), (3.9, 0))),
    "n": (((0.4, 0), (0.4, 4)), ((0.4, 2.8), (1.4, 4), (2.8, 4), (3.8, 3), (3.8, 0))),
    "o": (((1.2, 0), (2.8, 0), (3.8, 1), (3.8, 3), (2.8, 4), (1.2, 4), (0.4, 3), (0.4, 1), (1.2, 0)),),
    "p": (((0.4, -1.6), (0.4, 4)), ((0.4, 3), (1.2, 4), (2.8, 4), (3.8, 3), (3.8, 1), (2.8, 0), (1.2, 0), (0.4, 1))),
    "q": (((3.8, -1.6), (3.8, 4)), ((3.8, 3), (3, 4), (1.2, 4), (0.4, 3), (0.4, 1), (1.2, 0), (3, 0), (3.8, 1))),
    "r": (((0.6, 0), (0.6, 4)), ((0.6, 2.6), (1.8, 4), (3.4, 4))),
    "s": (((3.6, 3.4), (2.8, 4), (1.2, 4), (0.4, 3.4), (0.4, 2.6), (1.2, 2), (2.8, 2), (3.6, 1.4), (3.6, 0.6), (2.8, 0), (1.2, 0), (0.4, 0.6)),),
    "t": (((2, 5.6), (2, 0.8), (2.8, 0), (3.4, 0)), ((0.6, 4), (3.2, 4))),
    "u": (((0.4, 4), (0.4, 1), (1.4, 0), (2.8, 0), (3.8, 1)), ((3.8, 4), (3.8, 0))),
    "v": (((0.4, 4), (2, 0), (3.8, 4)),),
    "w": (((0.2, 4), (1.1, 0), (2.1, 2.6), (3, 0), (3.9, 4)),),
    "x": (((0.4, 4), (3.6, 0)), ((0.4, 0), (3.6, 4))),
    "y": (((0.4, 4), (2, 0)), ((3.8, 4), (1.2, -1.6), (0.4, -1.6))),
    "z": (((0.4, 4), (3.6, 4), (0.4, 0), (3.6, 0)),),
    # Digits 0-9
    "0": (((1, 0), (3, 0), (4, 1), (4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0)), ((0.5, 1), (3.5, 5))),
    "1": (((1, 4.6), (2.2, 6), (2.2, 0)), ((1, 0), (3.4, 0))),
    "2": (((0, 4.8), (1, 6), (3, 6), (4, 5), (4, 3.6), (0, 0), (4, 0)),),
    "3": (((0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (3, 3), (1.6, 3)), ((3, 3), (4, 2), (4, 1), (3, 0), (1, 0), (0, 1))),
    "4": (((3, 0), (3, 6), (0, 2), (4, 2)),),
    "5": (((4, 6), (0, 6), (0, 3.2), (3, 3.2), (4, 2.2), (4, 1), (3, 0), (1, 0), (0, 1)),),
    "6": (((3.8, 5.2), (3, 6), (1, 6), (0, 4.8), (0, 1), (1, 0), (3, 0), (4, 1), (4, 2.2), (3, 3.2), (0, 3.2)),),
    "7": (((0, 6), (4, 6), (1.4, 0)),),
    "8": (((1, 3), (3, 3), (4, 4), (4, 5), (3, 6), (1, 6), (0, 5), (0, 4), (1, 3)), ((1, 3), (0, 2), (0, 1), (1, 0), (3, 0), (4, 1), (4, 2), (3, 3))),
    "9": (((4, 2.8), (1, 2.8), (0, 3.8), (0, 5), (1, 6), (3, 6), (4, 5), (4, 1), (3, 0), (1, 0), (0.2, 0.8)),),
    # Punctuation
    "+": (((0.5, 3), (3.5, 3)), ((2, 1.5), (2, 4.5))),
    "-": (((0.5, 3), (3.5, 3)),),
    ".": (((1.8, 0), (2.2, 0), (2.2, 0.4), (1.8, 0.4), (1.8, 0)),),
    "_": (((0, -0.4), (4, -0.4)),),
    "/": (((0.4, 0), (3.6, 6)),),
    ":": (((1.8, 4.0), (2.2, 4.0), (2.2, 4.4), (1.8, 4.4), (1.8, 4.0)), ((1.8, 1.2), (2.2, 1.2), (2.2, 1.6), (1.8, 1.6), (1.8, 1.2))),
    "(": (((3, 6), (1.5, 4.5), (1.5, 1.5), (3, 0)),),
    ")": (((1, 6), (2.5, 4.5), (2.5, 1.5), (1, 0)),),
    ",": (((2.2, 0.8), (1.6, -0.6)),),
    "=": (((0.5, 4), (3.5, 4)), ((0.5, 2), (3.5, 2))),
    "#": (((1, 0), (1.6, 6)), ((2.4, 0), (3, 6)), ((0.2, 4), (3.8, 4)), ((0.2, 2), (3.8, 2))),
    "*": (((2, 1.2), (2, 4.8)), ((0.6, 2), (3.4, 4)), ((0.6, 4), (3.4, 2))),
    "!": (((2, 6), (2, 1.6)), ((1.8, 0), (2.2, 0), (2.2, 0.4), (1.8, 0.4), (1.8, 0))),
    "?": (((0.4, 4.8), (1.2, 6), (2.8, 6), (3.8, 5), (3.8, 4), (2, 2.8), (2, 1.8)), ((1.8, 0), (2.2, 0), (2.2, 0.4), (1.8, 0.4), (1.8, 0))),
    "[": (((3, 6), (1.4, 6), (1.4, 0), (3, 0)),),
    "]": (((1, 6), (2.6, 6), (2.6, 0), (1, 0)),),
    "<": (((3.4, 5), (0.6, 3), (3.4, 1)),),
    ">": (((0.6, 5), (3.4, 3), (0.6, 1)),),
    "'": (((2, 6), (2, 4.4)),),
    '"': (((1.2, 6), (1.2, 4.4)), ((2.8, 6), (2.8, 4.4))),
    "%": (((0.4, 0), (3.6, 6)), ((0.6, 5), (1.2, 5), (1.2, 5.6), (0.6, 5.6), (0.6, 5)), ((2.8, 0.4), (3.4, 0.4), (3.4, 1.0), (2.8, 1.0), (2.8, 0.4))),
    "&": (((3.8, 0), (0.6, 4.2), (1.2, 6), (2.8, 6), (3.2, 4.8), (0.2, 1.8), (1, 0), (2.6, 0), (3.8, 1.8)),),
    "~": (((0.2, 3), (1.2, 3.8), (2.8, 2.2), (3.8, 3)),),
}


@dataclass(frozen=True)
class StrokeSegment:
    """Single vector silkscreen stroke segment in PCB coordinates (mm)."""

    x1: float
    y1: float
    x2: float
    y2: float
    width_mm: float = 0.15
    layer: str = "F.SilkS"


@dataclass
class PlacedText:
    """Rendered and keepout-checked silkscreen text label."""

    text: str
    x: float
    y: float
    height_mm: float
    stroke_width_mm: float
    rotation_deg: float
    layer: str
    mirrored: bool
    segments: list[StrokeSegment]
    bbox: tuple[float, float, float, float]


@dataclass
class SilkscreenPlan:
    """Batch silkscreen placement result."""

    placed: list[PlacedText] = field(default_factory=list)
    unplaced: list[str] = field(default_factory=list)
    extra_segments: list[StrokeSegment] = field(default_factory=list)
    mask_overlap_area_mm2: float = 0.0

    @property
    def all_segments(self) -> list[StrokeSegment]:
        out: list[StrokeSegment] = []
        for item in self.placed:
            out.extend(item.segments)
        out.extend(self.extra_segments)
        return out


def supported_glyphs() -> frozenset[str]:
    """Return the set of characters supported by the built-in vector stroke font."""
    return frozenset(_GLYPHS.keys())


def render_text_segments(
    text: str,
    x: float,
    y: float,
    *,
    height_mm: float = 1.0,
    stroke_width_mm: float = 0.15,
    rotation_deg: float = 0.0,
    layer: str = "F.SilkS",
    align: str = "center",
    valign: str = "center",
    mirror_x: bool = False,
    char_spacing: float = 0.30,
    y_down: bool = True,
) -> list[StrokeSegment]:
    """Render ``text`` into :class:`StrokeSegment` primitives anchored at ``(x, y)``.

    Args:
        y_down: When ``True`` (KiCad PCB convention), screen-down is ``+Y``.
            When ``False`` (Gerber standard Y-up), screen-up is ``+Y``.
        mirror_x: Flip glyphs horizontally (used for readable ``B.SilkS`` back side).
    """
    if not text:
        return []
    if height_mm <= 0 or not math.isfinite(height_mm):
        raise ValueError(f"height_mm must be finite and positive, got {height_mm!r}")
    if stroke_width_mm <= 0 or not math.isfinite(stroke_width_mm):
        raise ValueError(f"stroke_width_mm must be finite and positive, got {stroke_width_mm!r}")

    scale = height_mm / _GLYPH_H
    advance_u = _GLYPH_W + char_spacing * _GLYPH_W
    total_u = max(0.0, len(text) * advance_u - char_spacing * _GLYPH_W)

    if align == "left":
        x0_u = 0.0
    elif align == "right":
        x0_u = -total_u
    else:
        x0_u = -total_u / 2.0

    if valign == "bottom":
        y0_u = 0.0
    elif valign == "top":
        y0_u = -_GLYPH_H
    else:
        y0_u = -_GLYPH_H / 2.0

    rad = math.radians(rotation_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)

    def _xform(lx: float, ly: float) -> tuple[float, float]:
        if mirror_x:
            lx = -lx
        if y_down:
            ly = -ly
        rx = lx * cos_a - ly * sin_a
        ry = lx * sin_a + ly * cos_a
        return round(x + rx, 5), round(y + ry, 5)

    segments: list[StrokeSegment] = []
    for idx, ch in enumerate(text):
        strokes = _GLYPHS.get(ch)
        if strokes is None:
            strokes = _GLYPHS.get(ch.upper(), _GLYPHS["?"])
        gx_u = x0_u + idx * advance_u
        for poly in strokes:
            if len(poly) < 2:
                continue
            for p0, p1 in zip(poly[:-1], poly[1:]):
                x1, y1 = _xform((gx_u + p0[0]) * scale, (y0_u + p0[1]) * scale)
                x2, y2 = _xform((gx_u + p1[0]) * scale, (y0_u + p1[1]) * scale)
                segments.append(
                    StrokeSegment(
                        x1=x1,
                        y1=y1,
                        x2=x2,
                        y2=y2,
                        width_mm=float(stroke_width_mm),
                        layer=layer,
                    )
                )
    return segments


def text_bbox(segments: Sequence[StrokeSegment], pad_width: bool = True) -> tuple[float, float, float, float]:
    """Compute axis-aligned bounding box ``(min_x, min_y, max_x, max_y)``."""
    if not segments:
        return (0.0, 0.0, 0.0, 0.0)
    xs: list[float] = []
    ys: list[float] = []
    half_w = max(s.width_mm for s in segments) / 2.0 if pad_width else 0.0
    for s in segments:
        xs.extend((s.x1, s.x2))
        ys.extend((s.y1, s.y2))
    return (min(xs) - half_w, min(ys) - half_w, max(xs) + half_w, max(ys) + half_w)


def segments_to_geometry(segments: Sequence[StrokeSegment]) -> Any:
    """Convert stroke segments to a buffered Shapely geometry."""
    if not segments:
        return Polygon()
    geoms = []
    for s in segments:
        r = max(s.width_mm / 2.0, 1e-4)
        geoms.append(LineString([(s.x1, s.y1), (s.x2, s.y2)]).buffer(r, cap_style=1, join_style=1))
    return unary_union(geoms)


def build_polarity_bar_segments(
    pad_x: float,
    pad_y: float,
    pad_w: float,
    pad_h: float,
    *,
    side: str = "left",
    clearance_mm: float = 0.25,
    width_mm: float = 0.15,
    layer: str = "F.SilkS",
) -> list[StrokeSegment]:
    """Generate a cathode / Pin-1 bar adjacent to a rectangular pad."""
    if side == "left":
        bx = pad_x - pad_w / 2.0 - clearance_mm
        return [StrokeSegment(bx, pad_y - pad_h / 2.0, bx, pad_y + pad_h / 2.0, width_mm, layer)]
    if side == "right":
        bx = pad_x + pad_w / 2.0 + clearance_mm
        return [StrokeSegment(bx, pad_y - pad_h / 2.0, bx, pad_y + pad_h / 2.0, width_mm, layer)]
    if side == "top":
        by = pad_y - pad_h / 2.0 - clearance_mm
        return [StrokeSegment(pad_x - pad_w / 2.0, by, pad_x + pad_w / 2.0, by, width_mm, layer)]
    if side == "bottom":
        by = pad_y + pad_h / 2.0 + clearance_mm
        return [StrokeSegment(pad_x - pad_w / 2.0, by, pad_x + pad_w / 2.0, by, width_mm, layer)]
    raise ValueError(f"Unsupported side {side!r}; expected left/right/top/bottom")


def build_pin1_dot_segments(
    x: float,
    y: float,
    *,
    radius_mm: float = 0.18,
    width_mm: float = 0.15,
    layer: str = "F.SilkS",
    sides: int = 8,
) -> list[StrokeSegment]:
    """Generate a polygonal Pin-1 dot suitable for vector silkscreen layers."""
    pts = [
        (
            round(x + radius_mm * math.cos(2.0 * math.pi * i / sides), 5),
            round(y + radius_mm * math.sin(2.0 * math.pi * i / sides), 5),
        )
        for i in range(sides)
    ]
    return [
        StrokeSegment(pts[i][0], pts[i][1], pts[(i + 1) % sides][0], pts[(i + 1) % sides][1], width_mm, layer)
        for i in range(sides)
    ]


def build_plus_marker_segments(
    x: float,
    y: float,
    *,
    size_mm: float = 0.70,
    width_mm: float = 0.15,
    layer: str = "F.SilkS",
) -> list[StrokeSegment]:
    """Generate a ``+`` polarity sign centered at ``(x, y)``."""
    h = size_mm / 2.0
    return [
        StrokeSegment(x - h, y, x + h, y, width_mm, layer),
        StrokeSegment(x, y - h, x, y + h, width_mm, layer),
    ]


def _world_to_local(
    wx: float,
    wy: float,
    origin_x: float,
    origin_y: float,
    rotation_deg: float,
) -> tuple[float, float]:
    dx = wx - origin_x
    dy = wy - origin_y
    rad = math.radians(-rotation_deg)
    c, s = math.cos(rad), math.sin(rad)
    return (round(dx * c - dy * s, 5), round(dx * s + dy * c, 5))


def segments_to_kicad_fp_lines(
    segments: Sequence[StrokeSegment],
    *,
    origin_x: float = 0.0,
    origin_y: float = 0.0,
    rotation_deg: float = 0.0,
    layer: str | None = None,
) -> list[FpLine]:
    """Convert silkscreen segments to ``kiutils`` :class:`FpLine` objects."""
    lines: list[FpLine] = []
    for seg in segments:
        x1, y1 = _world_to_local(seg.x1, seg.y1, origin_x, origin_y, rotation_deg)
        x2, y2 = _world_to_local(seg.x2, seg.y2, origin_x, origin_y, rotation_deg)
        lines.append(
            FpLine(
                start=Position(X=x1, Y=y1),
                end=Position(X=x2, Y=y2),
                layer=layer or seg.layer,
                stroke=Stroke(width=seg.width_mm, type="solid"),
            )
        )
    return lines


def segments_to_kicad_gr_lines(
    segments: Sequence[StrokeSegment],
    *,
    layer: str | None = None,
) -> list[GrLine]:
    """Convert silkscreen segments to ``kiutils`` board-level :class:`GrLine` objects."""
    return [
        GrLine(
            start=Position(X=seg.x1, Y=seg.y1),
            end=Position(X=seg.x2, Y=seg.y2),
            layer=layer or seg.layer,
            width=seg.width_mm,
        )
        for seg in segments
    ]


def segments_to_kicad_fp_line_sexprs(
    segments: Sequence[StrokeSegment],
    *,
    origin_x: float = 0.0,
    origin_y: float = 0.0,
    rotation_deg: float = 0.0,
    layer: str | None = None,
) -> list[str]:
    """Return KiCad ``(fp_line ...)`` S-expression strings."""
    return [
        f'(fp_line (start {ln.start.X:.4f} {ln.start.Y:.4f}) '
        f'(end {ln.end.X:.4f} {ln.end.Y:.4f}) '
        f'(stroke (width {ln.stroke.width:.4f}) (type solid)) '
        f'(layer "{ln.layer}"))'
        for ln in segments_to_kicad_fp_lines(
            segments, origin_x=origin_x, origin_y=origin_y, rotation_deg=rotation_deg, layer=layer
        )
    ]


def segments_to_kicad_gr_line_sexprs(
    segments: Sequence[StrokeSegment],
    *,
    layer: str | None = None,
) -> list[str]:
    """Return KiCad ``(gr_line ...)`` S-expression strings."""
    return [
        f'(gr_line (start {ln.start.X:.4f} {ln.start.Y:.4f}) '
        f'(end {ln.end.X:.4f} {ln.end.Y:.4f}) '
        f'(stroke (width {ln.width:.4f}) (type solid)) '
        f'(layer "{ln.layer}"))'
        for ln in segments_to_kicad_gr_lines(segments, layer=layer)
    ]


def segments_to_gerber_objects(
    segments: Sequence[StrokeSegment],
    *,
    flip_y_height_mm: float | None = None,
) -> list[GbLine]:
    """Convert silkscreen segments into ``gerbonara`` RS-274X :class:`Line` objects."""
    aperture_cache: dict[float, CircleAperture] = {}
    out: list[GbLine] = []
    for seg in segments:
        w = round(float(seg.width_mm), 4)
        ap = aperture_cache.get(w)
        if ap is None:
            ap = CircleAperture(w, unit=MM)
            aperture_cache[w] = ap
        y1 = float(flip_y_height_mm) - seg.y1 if flip_y_height_mm is not None else seg.y1
        y2 = float(flip_y_height_mm) - seg.y2 if flip_y_height_mm is not None else seg.y2
        out.append(GbLine(seg.x1, y1, seg.x2, y2, aperture=ap, polarity_dark=True, unit=MM))
    return out


def write_silkscreen_gerber(
    segments: Sequence[StrokeSegment],
    out_path: str | Path,
    *,
    base_gerber: GbGerberFile | str | Path | None = None,
    flip_y_height_mm: float | None = None,
) -> Path:
    """Write silkscreen stroke segments to a valid RS-274X Gerber file."""
    target = Path(out_path)
    if isinstance(base_gerber, GbGerberFile):
        gb = base_gerber
    elif base_gerber is not None:
        gb = GbGerberFile.open(Path(base_gerber))
    else:
        gb = GbGerberFile()
    gb.objects.extend(segments_to_gerber_objects(segments, flip_y_height_mm=flip_y_height_mm))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(gb.write_to_bytes())
    return target


def _bbox_tuple(geom: Any) -> tuple[float, float, float, float]:
    return tuple(float(v) for v in geom.bounds)


def place_label_avoiding_keepouts(
    text: str,
    anchor_bbox: tuple[float, float, float, float],
    *,
    mask_keepout: Any = None,
    board_bounds: tuple[float, float, float, float] | None = None,
    occupied_boxes: list[tuple[float, float, float, float]] | None = None,
    height_mm: float = 0.90,
    stroke_width_mm: float = 0.15,
    layer: str = "F.SilkS",
    mirror_x: bool = False,
    margin_mm: float = 0.20,
    board_edge_margin_mm: float = 0.40,
    rotations: Sequence[float] = (0.0, 90.0),
    extra_offsets_mm: Sequence[float] = (0.35, 0.70, 1.15, 1.75, 2.50, 3.50, 4.80),
    allow_fallback_heights: Sequence[float] = (0.80,),
    y_down: bool = True,
) -> PlacedText | None:
    """Search candidate positions around ``anchor_bbox`` for zero mask/edge/text collision.

    Returns the closest collision-free :class:`PlacedText` guaranteeing ``0.0 mm²``
    overlap with ``mask_keepout``. Mutates ``occupied_boxes`` if supplied.
    """
    if not text:
        return None
    ax0, ay0, ax1, ay1 = anchor_bbox
    acx = (ax0 + ax1) / 2.0
    acy = (ay0 + ay1) / 2.0
    aw = max(0.0, ax1 - ax0)
    ah = max(0.0, ay1 - ay0)

    keepout_buffered = None
    if mask_keepout is not None and not getattr(mask_keepout, "is_empty", True):
        keepout_buffered = mask_keepout.buffer(margin_mm) if margin_mm > 0 else mask_keepout

    board_poly = None
    if board_bounds is not None:
        bx0, by0, bx1, by1 = board_bounds
        em = board_edge_margin_mm
        if bx1 - bx0 > 2 * em and by1 - by0 > 2 * em:
            board_poly = box(bx0 + em, by0 + em, bx1 - em, by1 - em)
        else:
            board_poly = box(bx0, by0, bx1, by1)

    occ_polys = [box(*ob) for ob in (occupied_boxes or ())]
    heights = [height_mm] + [h for h in allow_fallback_heights if h < height_mm]

    for h in heights:
        for rot in rotations:
            # Measure centered text box at origin for exact offset clearance.
            probe = render_text_segments(
                text,
                0.0,
                0.0,
                height_mm=h,
                stroke_width_mm=stroke_width_mm,
                rotation_deg=rot,
                layer=layer,
                mirror_x=mirror_x,
                y_down=y_down,
            )
            px0, py0, px1, py1 = text_bbox(probe, pad_width=True)
            tw = px1 - px0
            th = py1 - py0

            for off in extra_offsets_mm:
                candidates = [
                    (acx, ay0 - off - th / 2.0),  # above
                    (acx, ay1 + off + th / 2.0),  # below
                    (ax1 + off + tw / 2.0, acy),  # right
                    (ax0 - off - tw / 2.0, acy),  # left
                    (ax1 + off + tw / 2.0, ay0 - off - th / 2.0),  # top-right
                    (ax0 - off - tw / 2.0, ay0 - off - th / 2.0),  # top-left
                    (ax1 + off + tw / 2.0, ay1 + off + th / 2.0),  # bottom-right
                    (ax0 - off - tw / 2.0, ay1 + off + th / 2.0),  # bottom-left
                    (acx, acy),  # centered inside component body if clear of mask
                ]
                for cx, cy in candidates:
                    cand_box = box(cx - tw / 2.0, cy - th / 2.0, cx + tw / 2.0, cy + th / 2.0)
                    if board_poly is not None and not board_poly.contains(cand_box):
                        continue
                    if any(cand_box.intersects(op) for op in occ_polys):
                        continue

                    segs = render_text_segments(
                        text,
                        cx,
                        cy,
                        height_mm=h,
                        stroke_width_mm=stroke_width_mm,
                        rotation_deg=rot,
                        layer=layer,
                        mirror_x=mirror_x,
                        y_down=y_down,
                    )
                    seg_geom = segments_to_geometry(segs)
                    if keepout_buffered is not None and keepout_buffered.intersects(seg_geom):
                        continue
                    # Strict zero-overlap assertion against raw mask openings.
                    if mask_keepout is not None and not getattr(mask_keepout, "is_empty", True):
                        if mask_keepout.intersection(seg_geom).area > 0.0:
                            continue

                    bb = _bbox_tuple(box(*text_bbox(segs, pad_width=True)))
                    if occupied_boxes is not None:
                        occupied_boxes.append((bb[0] - 0.10, bb[1] - 0.10, bb[2] + 0.10, bb[3] + 0.10))
                    return PlacedText(
                        text=text,
                        x=round(cx, 5),
                        y=round(cy, 5),
                        height_mm=h,
                        stroke_width_mm=stroke_width_mm,
                        rotation_deg=rot,
                        layer=layer,
                        mirrored=mirror_x,
                        segments=segs,
                        bbox=bb,
                    )
    return None


def place_component_silkscreen(
    components: Iterable[Mapping[str, Any]],
    *,
    mask_keepout_front: Any = None,
    mask_keepout_back: Any = None,
    board_bounds: tuple[float, float, float, float] | None = None,
    default_height_mm: float = 0.90,
    stroke_width_mm: float = 0.15,
    y_down: bool = True,
) -> SilkscreenPlan:
    """Batch-place reference designators and optional polarity/pin markers with mask avoidance.

    Each component mapping accepts ``refdes`` (str), ``bbox`` ``(x0, y0, x1, y1)``,
    optional ``side`` (``"F"`` or ``"B"``), optional ``labels`` (extra strings),
    and optional ``polarity_bar`` dict passed to :func:`build_polarity_bar_segments`.
    """
    plan = SilkscreenPlan()
    occ_front: list[tuple[float, float, float, float]] = []
    occ_back: list[tuple[float, float, float, float]] = []

    for comp in components:
        ref = str(comp.get("refdes", ""))
        bbox = tuple(float(v) for v in comp["bbox"])
        side = str(comp.get("side", "F")).upper()
        is_back = side.startswith("B")
        layer = "B.SilkS" if is_back else "F.SilkS"
        keepout = mask_keepout_back if is_back else mask_keepout_front
        occ = occ_back if is_back else occ_front

        placed = place_label_avoiding_keepouts(
            ref,
            bbox,
            mask_keepout=keepout,
            board_bounds=board_bounds,
            occupied_boxes=occ,
            height_mm=float(comp.get("height_mm", default_height_mm)),
            stroke_width_mm=stroke_width_mm,
            layer=layer,
            mirror_x=is_back,
            y_down=y_down,
        )
        if placed is None:
            plan.unplaced.append(ref)
        else:
            plan.placed.append(placed)

        bar = comp.get("polarity_bar")
        if isinstance(bar, Mapping):
            plan.extra_segments.extend(
                build_polarity_bar_segments(
                    float(bar["pad_x"]),
                    float(bar["pad_y"]),
                    float(bar["pad_w"]),
                    float(bar["pad_h"]),
                    side=str(bar.get("side", "left")),
                    clearance_mm=float(bar.get("clearance_mm", 0.25)),
                    width_mm=stroke_width_mm,
                    layer=layer,
                )
            )
        pin1 = comp.get("pin1_dot")
        if isinstance(pin1, Mapping):
            plan.extra_segments.extend(
                build_pin1_dot_segments(
                    float(pin1["x"]),
                    float(pin1["y"]),
                    radius_mm=float(pin1.get("radius_mm", 0.18)),
                    width_mm=stroke_width_mm,
                    layer=layer,
                )
            )
        plus = comp.get("plus_marker")
        if isinstance(plus, Mapping):
            plan.extra_segments.extend(
                build_plus_marker_segments(
                    float(plus["x"]),
                    float(plus["y"]),
                    size_mm=float(plus.get("size_mm", 0.70)),
                    width_mm=stroke_width_mm,
                    layer=layer,
                )
            )

    overlap_area = 0.0
    front_segs = [s for s in plan.all_segments if s.layer == "F.SilkS"]
    back_segs = [s for s in plan.all_segments if s.layer == "B.SilkS"]
    if front_segs and mask_keepout_front is not None and not getattr(mask_keepout_front, "is_empty", True):
        overlap_area += float(segments_to_geometry(front_segs).intersection(mask_keepout_front).area)
    if back_segs and mask_keepout_back is not None and not getattr(mask_keepout_back, "is_empty", True):
        overlap_area += float(segments_to_geometry(back_segs).intersection(mask_keepout_back).area)
    plan.mask_overlap_area_mm2 = round(overlap_area, 6)
    return plan
