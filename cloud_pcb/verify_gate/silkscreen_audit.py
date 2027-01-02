"""Board-agnostic Gerber silkscreen presence, density, polarity, and mask-overlap auditor.

Rejects vacuous ``0.0 mm²`` silkscreen-to-mask passes where ``F_SilkS.gbr``
contains only component outline rectangles/dots (or is empty), separates closed
axis-aligned 4-edge rectangles from non-rectangle stroke glyph segments, checks
stroke clusters near expected component/polarity/connector regions, verifies
minimum stroke width, and computes exact Shapely overlap against ``F_Mask.gbr``
(and optional ``B_SilkS.gbr`` / ``B_Mask.gbr``).
"""

from __future__ import annotations

from collections import defaultdict
import math
from pathlib import Path
import statistics
from typing import Any, Iterable, Mapping, Sequence

from gerbonara.graphic_objects import Arc as GbArc
from gerbonara.graphic_objects import Flash as GbFlash
from gerbonara.graphic_objects import Line as GbLine
from gerbonara.rs274x import GerberFile as GbGerberFile
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

from cloud_pcb.verify_gate.gerber_drc import _gerbonara_obj_to_shapely

_FRONT_SILK_CANDIDATES = ("F_SilkS.gbr", "F.SilkS.gbr", "F_Silkscreen.gbr", "F_SilkScreen.gbr")
_BACK_SILK_CANDIDATES = ("B_SilkS.gbr", "B.SilkS.gbr", "B_Silkscreen.gbr", "B_SilkScreen.gbr")
_FRONT_MASK_CANDIDATES = ("F_Mask.gbr", "F.Mask.gbr", "F_Soldermask.gbr")
_BACK_MASK_CANDIDATES = ("B_Mask.gbr", "B.Mask.gbr", "B_Soldermask.gbr")


def _find_gerber(gerber_dir: Path, candidates: Sequence[str], suffix_tag: str) -> Path | None:
    for name in candidates:
        p = gerber_dir / name
        if p.exists():
            return p
    for p in sorted(gerber_dir.glob("*.gbr")):
        if suffix_tag.lower() in p.name.lower():
            return p
    return None


def _line_width(obj: Any) -> float:
    ap = getattr(obj, "aperture", None)
    if ap is None:
        return 0.0
    d = getattr(ap, "diameter", None)
    if d is not None:
        return float(d)
    w = getattr(ap, "w", None)
    h = getattr(ap, "h", None)
    if w is not None and h is not None:
        return min(float(w), float(h))
    return 0.0


def _quant(x: float, y: float, tol: float = 0.02) -> tuple[int, int]:
    return (round(x / tol), round(y / tol))


def _classify_rectangle_segments(lines: Sequence[GbLine], tol: float = 0.02) -> tuple[set[int], int]:
    """Identify indices of line segments belonging to closed axis-aligned 4-edge rectangles."""
    ortho_indices: list[int] = []
    adj: dict[tuple[int, int], list[tuple[int, tuple[int, int]]]] = defaultdict(list)

    for idx, ln in enumerate(lines):
        dx = abs(float(ln.x2) - float(ln.x1))
        dy = abs(float(ln.y2) - float(ln.y1))
        if dx <= tol and dy <= tol:
            continue
        if dx <= tol or dy <= tol:
            u = _quant(float(ln.x1), float(ln.y1), tol)
            v = _quant(float(ln.x2), float(ln.y2), tol)
            ortho_indices.append(idx)
            adj[u].append((idx, v))
            adj[v].append((idx, u))

    visited_nodes: set[tuple[int, int]] = set()
    rect_seg_indices: set[int] = set()
    rect_count = 0

    for node in list(adj.keys()):
        if node in visited_nodes:
            continue
        stack = [node]
        comp_nodes: set[tuple[int, int]] = set()
        comp_edges: set[int] = set()
        while stack:
            cur = stack.pop()
            if cur in comp_nodes:
                continue
            comp_nodes.add(cur)
            for eidx, nxt in adj[cur]:
                comp_edges.add(eidx)
                if nxt not in comp_nodes:
                    stack.append(nxt)
        visited_nodes.update(comp_nodes)

        # Pure closed 4-vertex, 4-edge axis-aligned rectangle component.
        if len(comp_nodes) == 4 and len(comp_edges) == 4:
            if all(len(adj[n]) == 2 for n in comp_nodes):
                xs = {n[0] for n in comp_nodes}
                ys = {n[1] for n in comp_nodes}
                if len(xs) == 2 and len(ys) == 2:
                    rect_seg_indices.update(comp_edges)
                    rect_count += 1

    return rect_seg_indices, rect_count


def _cluster_segments(segments: Sequence[tuple[float, float, float, float]], gap_mm: float = 1.2) -> int:
    """Count spatial stroke clusters (rough proxy for distinct labels/symbols)."""
    if not segments:
        return 0
    boxes = [
        (min(x1, x2) - gap_mm / 2.0, min(y1, y2) - gap_mm / 2.0, max(x1, x2) + gap_mm / 2.0, max(y1, y2) + gap_mm / 2.0)
        for x1, y1, x2, y2 in segments
    ]
    parent = list(range(len(boxes)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(boxes)):
        ax0, ay0, ax1, ay1 = boxes[i]
        for j in range(i + 1, len(boxes)):
            bx0, by0, bx1, by1 = boxes[j]
            if ax0 <= bx1 and ax1 >= bx0 and ay0 <= by1 and ay1 >= by0:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[rj] = ri
    return len({find(i) for i in range(len(boxes))})


def _layer_dark_union(gb: GbGerberFile) -> Any:
    """Compute net dark Shapely geometry respecting Gerber LPD/LPC polarity."""
    copper = Polygon()
    batch: list[Any] = []
    polarity: bool | None = None
    for obj in gb.objects:
        geom = _gerbonara_obj_to_shapely(obj)
        if geom is None or geom.is_empty:
            continue
        if polarity is not None and obj.polarity_dark != polarity:
            grp = unary_union(batch)
            copper = copper.union(grp) if polarity else copper.difference(grp)
            batch = []
        polarity = obj.polarity_dark
        batch.append(geom)
    if batch:
        grp = unary_union(batch)
        copper = copper.union(grp) if polarity else copper.difference(grp)
    return copper


def _analyze_silk_layer(
    gb: GbGerberFile,
    *,
    min_stroke_width_mm: float,
) -> dict[str, Any]:
    lines = [obj for obj in gb.objects if isinstance(obj, GbLine) and obj.polarity_dark]
    arcs = [obj for obj in gb.objects if isinstance(obj, GbArc) and obj.polarity_dark]
    flashes = [obj for obj in gb.objects if isinstance(obj, GbFlash) and obj.polarity_dark]

    rect_seg_indices, rect_count = _classify_rectangle_segments(lines)
    non_rect_lines = [ln for idx, ln in enumerate(lines) if idx not in rect_seg_indices]
    non_rect_coords = [(float(ln.x1), float(ln.y1), float(ln.x2), float(ln.y2)) for ln in non_rect_lines]
    for arc in arcs:
        non_rect_coords.append((float(arc.x1), float(arc.y1), float(arc.x2), float(arc.y2)))

    widths = [w for w in (_line_width(obj) for obj in (*lines, *arcs)) if w > 0]
    thin_count = sum(1 for w in widths if w < min_stroke_width_mm - 1e-6)

    total_draw_segs = len(lines) + len(arcs)
    non_rect_segs = len(non_rect_lines) + len(arcs)
    non_rect_ratio = (non_rect_segs / total_draw_segs) if total_draw_segs > 0 else 0.0

    # Short diagonal or orthogonal glyph segments (< 2.5 mm) further confirm text presence.
    short_glyph_segs = sum(
        1 for x1, y1, x2, y2 in non_rect_coords if 0.02 < math.hypot(x2 - x1, y2 - y1) <= 2.5
    )
    diagonal_segs = sum(
        1
        for x1, y1, x2, y2 in non_rect_coords
        if abs(x2 - x1) > 0.03 and abs(y2 - y1) > 0.03
    )

    return {
        "total_objects": len(gb.objects),
        "line_count": len(lines),
        "arc_count": len(arcs),
        "flash_count": len(flashes),
        "outline_rect_count": rect_count,
        "outline_rect_segments": len(rect_seg_indices),
        "non_rect_segments": non_rect_segs,
        "non_rect_ratio": round(non_rect_ratio, 4),
        "short_glyph_segments": short_glyph_segs,
        "diagonal_segments": diagonal_segs,
        "stroke_clusters": _cluster_segments(non_rect_coords),
        "min_stroke_width_mm": round(min(widths), 4) if widths else None,
        "median_stroke_width_mm": round(statistics.median(widths), 4) if widths else None,
        "thin_stroke_count": thin_count,
        "_non_rect_coords": non_rect_coords,
        "_all_dark_coords": [
            (float(ln.x1), float(ln.y1), float(ln.x2), float(ln.y2)) for ln in lines
        ] + [(float(arc.x1), float(arc.y1), float(arc.x2), float(arc.y2)) for arc in arcs],
    }


def _count_nearby_segments(
    coords: Sequence[tuple[float, float, float, float]],
    region: tuple[float, float, float, float],
    margin_mm: float,
) -> int:
    x0, y0, x1, y1 = region
    roi = box(x0 - margin_mm, y0 - margin_mm, x1 + margin_mm, y1 + margin_mm)
    count = 0
    for sx1, sy1, sx2, sy2 in coords:
        sbox = box(min(sx1, sx2), min(sy1, sy2), max(sx1, sx2), max(sy1, sy2))
        if roi.intersects(sbox):
            count += 1
    return count


def _strip_internal(stats: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in stats.items() if not k.startswith("_")}


def audit_gerber_silkscreen(
    gerber_dir: str | Path,
    expected_refs: Iterable[str] | Mapping[str, tuple[float, float, float, float]] | None = None,
    mask_file: str | Path | None = None,
    *,
    back_silk_file: str | Path | None = None,
    back_mask_file: str | Path | None = None,
    expected_back_refs: Iterable[str] | Mapping[str, tuple[float, float, float, float]] | None = None,
    polarized_regions: Mapping[str, tuple[float, float, float, float]] | None = None,
    connector_regions: Mapping[str, tuple[float, float, float, float]] | None = None,
    min_stroke_width_mm: float = 0.12,
    max_mask_overlap_mm2: float = 0.0,
    min_non_rect_segments: int = 8,
    min_non_rect_ratio: float = 0.15,
    min_glyph_segments_per_ref: int = 4,
    region_search_margin_mm: float = 3.0,
) -> dict[str, Any]:
    """Audit Gerber silkscreen files for real text glyphs, polarity markers, and mask overlap."""
    gdir = Path(gerber_dir)
    findings: list[dict[str, Any]] = []
    issues: list[str] = []

    def _add(severity: str, code: str, message: str, **detail: Any) -> None:
        rec = {"severity": severity, "code": code, "message": message}
        if detail:
            rec["detail"] = detail
        findings.append(rec)

    if not gdir.exists():
        return {
            "status": "UNKNOWN",
            "passed": False,
            "front": {},
            "back": {},
            "mask_overlap_mm2": None,
            "back_mask_overlap_mm2": None,
            "findings": [],
            "issues": [f"Gerber directory not found: {gdir}"],
        }

    f_silk_path = _find_gerber(gdir, _FRONT_SILK_CANDIDATES, "f_silks")
    if f_silk_path is None:
        _add("HIGH", "FRONT_SILK_MISSING", f"No front silkscreen Gerber found in {gdir}")
        return {
            "status": "FAIL",
            "passed": False,
            "front": {},
            "back": {},
            "mask_overlap_mm2": None,
            "back_mask_overlap_mm2": None,
            "findings": findings,
            "issues": ["Missing front silkscreen Gerber"],
        }

    try:
        f_silk_gb = GbGerberFile.open(f_silk_path)
    except Exception as exc:
        issues.append(f"Failed to parse {f_silk_path}: {exc}")
        return {
            "status": "UNKNOWN",
            "passed": False,
            "front": {},
            "back": {},
            "mask_overlap_mm2": None,
            "back_mask_overlap_mm2": None,
            "findings": findings,
            "issues": issues,
        }

    front_stats = _analyze_silk_layer(f_silk_gb, min_stroke_width_mm=min_stroke_width_mm)
    front_non_rect = front_stats["_non_rect_coords"]

    # Check non-empty / non-vacuous silkscreen text presence.
    if front_stats["total_objects"] == 0:
        _add("HIGH", "FRONT_SILK_EMPTY", f"{f_silk_path.name} contains zero objects")
    elif front_stats["non_rect_segments"] == 0:
        _add(
            "HIGH",
            "FRONT_SILK_OUTLINES_ONLY",
            f"{f_silk_path.name} contains only {front_stats['outline_rect_count']} outline rectangle(s) "
            f"and {front_stats['flash_count']} flash(es) with zero text/stroke glyphs",
        )
    elif front_stats["diagonal_segments"] == 0 and front_stats["arc_count"] == 0:
        _add(
            "HIGH",
            "FRONT_SILK_NO_GLYPH_STROKES",
            f"{f_silk_path.name} contains only axis-aligned orthogonal segments "
            f"(0 diagonal strokes, 0 arcs) — consistent with clipped outlines rather than readable text",
            outline_rect_count=front_stats["outline_rect_count"],
            non_rect_segments=front_stats["non_rect_segments"],
        )
    elif front_stats["non_rect_segments"] < min_non_rect_segments or front_stats["non_rect_ratio"] < min_non_rect_ratio:
        _add(
            "HIGH",
            "FRONT_SILK_INSUFFICIENT_TEXT",
            f"{f_silk_path.name} has insufficient non-rectangle glyph geometry "
            f"({front_stats['non_rect_segments']} segs, ratio={front_stats['non_rect_ratio']})",
        )

    if front_stats["thin_stroke_count"] > 0:
        _add(
            "MEDIUM",
            "FRONT_SILK_THIN_STROKE",
            f"{front_stats['thin_stroke_count']} stroke(s) thinner than {min_stroke_width_mm} mm "
            f"(min={front_stats['min_stroke_width_mm']} mm)",
        )

    # Check expected_refs (either list of refs or mapping ref -> bbox).
    missing_ref_clusters: list[str] = []
    if isinstance(expected_refs, Mapping):
        for ref, bbox in expected_refs.items():
            cnt = _count_nearby_segments(front_non_rect, bbox, region_search_margin_mm)
            if cnt < min_glyph_segments_per_ref:
                missing_ref_clusters.append(str(ref))
        if missing_ref_clusters:
            _add(
                "HIGH",
                "MISSING_REF_SILKSCREEN",
                f"No adequate stroke cluster near {len(missing_ref_clusters)} component region(s): "
                f"{missing_ref_clusters[:12]}",
                missing_refs=missing_ref_clusters,
            )
    elif expected_refs is not None:
        refs = [str(r) for r in expected_refs]
        if refs:
            min_expected_segs = max(min_non_rect_segments, len(refs) * min_glyph_segments_per_ref)
            if front_stats["non_rect_segments"] < min_expected_segs:
                _add(
                    "HIGH",
                    "SILK_DENSITY_LOW",
                    f"Expected {len(refs)} component label(s) requiring >= {min_expected_segs} non-rect "
                    f"stroke segments, found {front_stats['non_rect_segments']}",
                    expected_count=len(refs),
                    min_required_segments=min_expected_segs,
                    observed_segments=front_stats["non_rect_segments"],
                )

    if polarized_regions:
        missing_pol = [
            str(ref)
            for ref, bbox in polarized_regions.items()
            if _count_nearby_segments(front_non_rect, bbox, 2.0) < 1
            and front_stats["flash_count"] == 0
        ]
        if missing_pol:
            _add(
                "HIGH",
                "MISSING_POLARITY_MARK",
                f"Missing polarity/cathode indicator near polarized device(s): {missing_pol}",
                refs=missing_pol,
            )

    if connector_regions:
        missing_conn = [
            str(ref)
            for ref, bbox in connector_regions.items()
            if _count_nearby_segments(front_non_rect, bbox, region_search_margin_mm) < min_glyph_segments_per_ref
        ]
        if missing_conn:
            _add(
                "HIGH",
                "MISSING_CONNECTOR_LABELS",
                f"Missing pin/refdes silkscreen near connector(s): {missing_conn}",
                refs=missing_conn,
            )

    # Front mask overlap.
    f_mask_path = Path(mask_file) if mask_file is not None else _find_gerber(gdir, _FRONT_MASK_CANDIDATES, "f_mask")
    front_overlap_mm2: float | None = None
    if f_mask_path is not None and f_mask_path.exists():
        try:
            f_mask_gb = GbGerberFile.open(f_mask_path)
            silk_union = _layer_dark_union(f_silk_gb)
            mask_union = _layer_dark_union(f_mask_gb)
            if not silk_union.is_empty and not mask_union.is_empty:
                front_overlap_mm2 = round(float(silk_union.intersection(mask_union).area), 6)
            else:
                front_overlap_mm2 = 0.0
            if front_overlap_mm2 > max_mask_overlap_mm2:
                _add(
                    "HIGH",
                    "FRONT_SILK_MASK_OVERLAP",
                    f"Front silkscreen overlaps solder-mask openings by {front_overlap_mm2:.4f} mm² "
                    f"(limit {max_mask_overlap_mm2:.4f} mm²)",
                    overlap_mm2=front_overlap_mm2,
                )
        except Exception as exc:
            issues.append(f"Failed to compute front silk-mask overlap: {exc}")
    elif mask_file is not None:
        issues.append(f"Specified mask_file not found: {mask_file}")

    # Optional back silkscreen audit.
    b_silk_path = (
        Path(back_silk_file)
        if back_silk_file is not None
        else _find_gerber(gdir, _BACK_SILK_CANDIDATES, "b_silks")
    )
    back_stats: dict[str, Any] = {}
    back_overlap_mm2: float | None = None
    if b_silk_path is not None and b_silk_path.exists():
        try:
            b_silk_gb = GbGerberFile.open(b_silk_path)
            back_stats = _analyze_silk_layer(b_silk_gb, min_stroke_width_mm=min_stroke_width_mm)
            if expected_back_refs and back_stats["non_rect_segments"] == 0:
                _add("HIGH", "BACK_SILK_EMPTY", f"{b_silk_path.name} is empty despite expected back-side labels")
            if back_stats["thin_stroke_count"] > 0:
                _add(
                    "MEDIUM",
                    "BACK_SILK_THIN_STROKE",
                    f"{back_stats['thin_stroke_count']} back silkstroke(s) thinner than {min_stroke_width_mm} mm",
                )
            b_mask_path = (
                Path(back_mask_file)
                if back_mask_file is not None
                else _find_gerber(gdir, _BACK_MASK_CANDIDATES, "b_mask")
            )
            if b_mask_path is not None and b_mask_path.exists():
                b_mask_gb = GbGerberFile.open(b_mask_path)
                b_su = _layer_dark_union(b_silk_gb)
                b_mu = _layer_dark_union(b_mask_gb)
                back_overlap_mm2 = (
                    round(float(b_su.intersection(b_mu).area), 6)
                    if not b_su.is_empty and not b_mu.is_empty
                    else 0.0
                )
                if back_overlap_mm2 > max_mask_overlap_mm2:
                    _add(
                        "HIGH",
                        "BACK_SILK_MASK_OVERLAP",
                        f"Back silkscreen overlaps mask openings by {back_overlap_mm2:.4f} mm²",
                        overlap_mm2=back_overlap_mm2,
                    )
        except Exception as exc:
            issues.append(f"Failed to parse back silkscreen {b_silk_path}: {exc}")
    elif expected_back_refs:
        _add("HIGH", "BACK_SILK_MISSING", "Expected back-side silkscreen labels, but no B_SilkS Gerber found")

    has_fail = any(f["severity"] in ("CRITICAL", "HIGH") for f in findings)
    status = "FAIL" if has_fail else ("UNKNOWN" if issues else "PASS")
    return {
        "status": status,
        "passed": status == "PASS",
        "front": _strip_internal(front_stats),
        "back": _strip_internal(back_stats) if back_stats else {},
        "mask_overlap_mm2": front_overlap_mm2,
        "back_mask_overlap_mm2": back_overlap_mm2,
        "findings": findings,
        "issues": issues,
    }
