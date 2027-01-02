"""Gerber + Excellon inner-plane clearance and polarity audit (UP-011).

Reconstructs positive/negative copper geometry from inner-layer RS-274X Gerber files
and Excellon PTH/NPTH drill files using ``gerbonara`` and ``shapely``, enforcing:
  - NPTH hole-to-copper clearance (default >= 0.20 mm)
  - Foreign PTH hole-to-copper clearance (default >= 0.30 mm)
  - Flagging Gerber ``LPC`` clear-polarity ops outside straight regions that can
    break strict fabrication plated-land parsers.

Board-agnostic module: zero hardcoded refdes, net names, or board dimensions.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from gerbonara.apertures import CircleAperture, ObroundAperture, RectangleAperture
from gerbonara.excellon import ExcellonFile
from gerbonara.graphic_objects import Arc, Flash, Line, Region
from gerbonara.rs274x import GerberFile
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union


def _aperture_shape(obj: Any) -> Any:
    ap = getattr(obj, "aperture", None)
    x, y = float(obj.x), float(obj.y)
    if isinstance(ap, CircleAperture):
        return Point(x, y).buffer(float(ap.diameter) / 2.0, resolution=20)
    if isinstance(ap, RectangleAperture):
        hw, hh = float(ap.w) / 2.0, float(ap.h) / 2.0
        return Polygon([(x - hw, y - hh), (x + hw, y - hh), (x + hw, y + hh), (x - hw, y + hh)])
    if isinstance(ap, ObroundAperture):
        pw, ph = float(ap.w), float(ap.h)
        if pw >= ph:
            r = ph / 2.0
            dx = max(0.0, pw / 2.0 - r)
            return LineString([(x - dx, y), (x + dx, y)]).buffer(r, resolution=16)
        r = pw / 2.0
        dy = max(0.0, ph / 2.0 - r)
        return LineString([(x, y - dy), (x, y + dy)]).buffer(r, resolution=16)
    d = float(getattr(ap, "diameter", 0.0) or 0.0)
    return Point(x, y).buffer(max(d / 2.0, 0.01), resolution=16)


def _object_geom(obj: Any) -> Any | None:
    if isinstance(obj, Region):
        pts = [(float(x), float(y)) for x, y in obj.outline]
        if len(pts) < 3:
            return None
        return Polygon(pts).buffer(0)
    if isinstance(obj, Flash):
        return _aperture_shape(obj)
    if isinstance(obj, Line):
        ap = getattr(obj, "aperture", None)
        w = float(getattr(ap, "diameter", 0.0) or getattr(ap, "w", 0.0) or 0.1)
        return LineString([(float(obj.x1), float(obj.y1)), (float(obj.x2), float(obj.y2))]).buffer(
            w / 2.0, resolution=12
        )
    if isinstance(obj, Arc):
        ap = getattr(obj, "aperture", None)
        w = float(getattr(ap, "diameter", 0.0) or getattr(ap, "w", 0.0) or 0.1)
        return LineString([(float(obj.x1), float(obj.y1)), (float(obj.x2), float(obj.y2))]).buffer(
            w / 2.0, resolution=12
        )
    return None


def _reconstruct_copper_and_lpc(gerber_path: Path) -> tuple[Any, list[dict[str, Any]]]:
    gf = GerberFile.open(str(gerber_path))
    geom: Any = Polygon()
    lpc_ops: list[dict[str, Any]] = []
    for idx, obj in enumerate(gf.objects):
        is_dark = bool(getattr(obj, "polarity_dark", True))
        g = _object_geom(obj)
        if g is None or g.is_empty:
            continue
        if is_dark:
            geom = g if geom.is_empty else geom.union(g)
        else:
            if not isinstance(obj, Region):
                lpc_ops.append(
                    {
                        "layer": gerber_path.name,
                        "object_index": idx,
                        "object_type": type(obj).__name__,
                        "x": round(float(getattr(obj, "x", getattr(obj, "x1", 0.0))), 4),
                        "y": round(float(getattr(obj, "y", getattr(obj, "y1", 0.0))), 4),
                    }
                )
            if not geom.is_empty:
                geom = geom.difference(g)
    return geom.buffer(0), lpc_ops


def _load_drills(drl_path: Path | None) -> list[tuple[tuple[float, float], float, Any]]:
    """Return list of ``((cx, cy), diameter_mm, shapely_hole_geom)`` from an Excellon file."""
    if drl_path is None or not drl_path.exists():
        return []
    ef = ExcellonFile.open(str(drl_path))
    holes: list[tuple[tuple[float, float], float, Any]] = []
    for obj in ef.objects:
        if isinstance(obj, Flash):
            d = float(getattr(obj.tool, "diameter", 0.0) or 0.0)
            cx, cy = float(obj.x), float(obj.y)
            holes.append(((cx, cy), d, Point(cx, cy).buffer(max(d / 2.0, 0.01), resolution=24)))
        elif isinstance(obj, Line):
            d = float(getattr(obj.tool, "diameter", 0.0) or 0.0)
            cx, cy = (float(obj.x1) + float(obj.x2)) / 2.0, (float(obj.y1) + float(obj.y2)) / 2.0
            geom = LineString([(float(obj.x1), float(obj.y1)), (float(obj.x2), float(obj.y2))]).buffer(
                max(d / 2.0, 0.01), resolution=16
            )
            holes.append(((cx, cy), d, geom))
    return holes


def _point_matches(pt: tuple[float, float], targets: set[tuple[float, float]], tol_mm: float = 0.08) -> bool:
    px, py = pt
    return any(abs(px - tx) <= tol_mm and abs(py - ty) <= tol_mm for tx, ty in targets)


def audit_inner_plane_clearances(
    gerber_dir: Path | str | None = None,
    *,
    inner_gerber_paths: Sequence[Path | str] | None = None,
    pth_drl_path: Path | str | None = None,
    npth_drl_path: Path | str | None = None,
    min_npth_clearance_mm: float = 0.20,
    min_pth_clearance_mm: float = 0.30,
    connected_holes_by_layer: Mapping[str, set[tuple[float, float]]] | None = None,
    flag_lpc_non_region: bool = True,
    assume_overlapping_pth_connected: bool = True,
) -> dict[str, Any]:
    """Audit inner copper plane Gerber files against Excellon PTH/NPTH drill files.

    Returns a JSON-serializable report with ``passed``, per-layer metrics, and
    structured ``findings`` (``NPTH_COPPER_CLEARANCE``, ``PTH_COPPER_CLEARANCE``,
    ``LPC_CLEAR_POLARITY_OP``, ``INNER_LAYER_MISSING``).
    """
    gdir = Path(gerber_dir) if gerber_dir is not None else None
    if inner_gerber_paths is not None:
        layer_files = [Path(p) for p in inner_gerber_paths]
    elif gdir is not None and gdir.exists():
        layer_files = sorted(gdir.glob("In*_Cu.gbr"))
    else:
        layer_files = []

    pth_path = Path(pth_drl_path) if pth_drl_path is not None else (gdir / "PTH.drl" if gdir else None)
    npth_path = Path(npth_drl_path) if npth_drl_path is not None else (gdir / "NPTH.drl" if gdir else None)

    findings: list[dict[str, Any]] = []
    if not layer_files:
        findings.append(
            {
                "severity": "HIGH",
                "code": "INNER_LAYER_MISSING",
                "message": "No inner copper Gerber files found to audit",
            }
        )
        return {
            "passed": False,
            "min_npth_clearance_mm": min_npth_clearance_mm,
            "min_pth_clearance_mm": min_pth_clearance_mm,
            "layers": [],
            "findings": findings,
        }

    pth_holes = _load_drills(pth_path)
    npth_holes = _load_drills(npth_path)

    layer_reports: list[dict[str, Any]] = []
    for lf in layer_files:
        if not lf.exists():
            findings.append(
                {
                    "severity": "HIGH",
                    "code": "INNER_LAYER_MISSING",
                    "layer": lf.name,
                    "message": f"Inner copper Gerber file not found: {lf}",
                }
            )
            continue

        cu_geom, lpc_ops = _reconstruct_copper_and_lpc(lf)
        if flag_lpc_non_region and lpc_ops:
            for op in lpc_ops:
                findings.append(
                    {
                        "severity": "MEDIUM",
                        "code": "LPC_CLEAR_POLARITY_OP",
                        "layer": lf.name,
                        "message": f"Non-region LPC clear-polarity {op['object_type']} at ({op['x']}, {op['y']})",
                        "detail": op,
                    }
                )

        # NPTH checks (ALL NPTH holes must keep >= min_npth_clearance_mm from copper)
        min_npth_seen = float("inf")
        npth_violations = 0
        for (cx, cy), d_mm, hole_g in npth_holes:
            dist = float("inf") if cu_geom.is_empty else float(cu_geom.distance(hole_g))
            if dist < min_npth_seen:
                min_npth_seen = dist
            if dist + 1e-6 < min_npth_clearance_mm:
                npth_violations += 1
                findings.append(
                    {
                        "severity": "CRITICAL",
                        "code": "NPTH_COPPER_CLEARANCE",
                        "layer": lf.name,
                        "x": round(cx, 4),
                        "y": round(cy, 4),
                        "drill_mm": round(d_mm, 4),
                        "clearance_mm": round(dist, 4),
                        "required_mm": min_npth_clearance_mm,
                        "message": (
                            f"{lf.name}: NPTH hole d={d_mm:.3f}mm at ({cx:.3f},{cy:.3f}) "
                            f"clearance {dist:.4f}mm < {min_npth_clearance_mm:.3f}mm"
                        ),
                    }
                )

        # PTH checks (skip same-net connected holes)
        layer_conn = None
        if connected_holes_by_layer is not None:
            layer_conn = connected_holes_by_layer.get(lf.name)
            if layer_conn is None:
                layer_conn = connected_holes_by_layer.get(lf.stem)
        min_pth_seen = float("inf")
        pth_violations = 0
        pth_checked = 0
        for (cx, cy), d_mm, hole_g in pth_holes:
            if layer_conn is not None:
                if _point_matches((cx, cy), layer_conn):
                    continue
            elif assume_overlapping_pth_connected and not cu_geom.is_empty and cu_geom.contains(Point(cx, cy)):
                # No explicit connectivity map provided; hole center sits inside copper -> treat as same-net tie
                continue
            pth_checked += 1
            dist = float("inf") if cu_geom.is_empty else float(cu_geom.distance(hole_g))
            if dist < min_pth_seen:
                min_pth_seen = dist
            if dist + 1e-6 < min_pth_clearance_mm:
                pth_violations += 1
                findings.append(
                    {
                        "severity": "CRITICAL",
                        "code": "PTH_COPPER_CLEARANCE",
                        "layer": lf.name,
                        "x": round(cx, 4),
                        "y": round(cy, 4),
                        "drill_mm": round(d_mm, 4),
                        "clearance_mm": round(dist, 4),
                        "required_mm": min_pth_clearance_mm,
                        "message": (
                            f"{lf.name}: foreign PTH hole d={d_mm:.3f}mm at ({cx:.3f},{cy:.3f}) "
                            f"clearance {dist:.4f}mm < {min_pth_clearance_mm:.3f}mm"
                        ),
                    }
                )

        layer_reports.append(
            {
                "layer": lf.name,
                "copper_area_mm2": round(float(cu_geom.area), 3),
                "lpc_non_region_count": len(lpc_ops),
                "npth_checked": len(npth_holes),
                "npth_violations": npth_violations,
                "min_npth_clearance_mm": None if min_npth_seen == float("inf") else round(min_npth_seen, 4),
                "pth_checked": pth_checked,
                "pth_violations": pth_violations,
                "min_pth_clearance_mm": None if min_pth_seen == float("inf") else round(min_pth_seen, 4),
            }
        )

    has_blocking = any(f["severity"] in ("CRITICAL", "HIGH", "MEDIUM") for f in findings)
    return {
        "passed": not has_blocking,
        "min_npth_clearance_mm": min_npth_clearance_mm,
        "min_pth_clearance_mm": min_pth_clearance_mm,
        "pth_holes_loaded": len(pth_holes),
        "npth_holes_loaded": len(npth_holes),
        "layers": layer_reports,
        "findings": findings,
    }
