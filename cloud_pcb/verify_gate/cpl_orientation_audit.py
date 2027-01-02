"""Board-agnostic polarized component & JLCPCB CPL orientation auditor.

Cross-checks Pad-1 polarity semantics (``led``, ``diode``, ``polarized_cap``,
``ic``) between KiCad footprint definitions (or structured footprint dicts) and
JLCPCB pick-and-place CPL rows (``Designator``, ``Mid X``, ``Mid Y``,
``Layer``, ``Rotation``), applies declarative vendor tape-and-reel rotation
offsets, flags missing cathode/Pin-1 silkscreen markers, and renders a
verification overlay SVG.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path
import re
from typing import Any, Mapping, Sequence
from xml.sax.saxutils import escape

from cloud_pcb.parts_dfm.mounting import mount_type
from kiutils.board import Board
from kiutils.items.fpitems import FpCircle, FpLine, FpPoly, FpRect, FpText

# Standard KiCad / IPC-7351 Pad-1 electrical convention.
DEFAULT_POLARITY_CONVENTIONS: dict[str, str] = {
    "led": "cathode",
    "diode": "cathode",
    "schottky": "cathode",
    "tvs": "cathode",
    "zener": "cathode",
    "polarized_cap": "anode",
    "electrolytic_cap": "anode",
    "tantalum_cap": "anode",
    "ic": "pin1",
    "mcu": "pin1",
    "ldo": "pin1",
    "regulator": "pin1",
}

_POLARIZED_CATEGORIES = frozenset(DEFAULT_POLARITY_CONVENTIONS.keys())
_NUM_RE = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)")


def _parse_mm(raw: Any) -> float:
    if isinstance(raw, (int, float)):
        return float(raw)
    m = _NUM_RE.search(str(raw))
    if not m:
        raise ValueError(f"Cannot parse coordinate {raw!r}")
    return float(m.group(0))


def _norm_angle(deg: float) -> float:
    return float(deg) % 360.0


def _angle_diff_deg(a: float, b: float) -> float:
    d = (_norm_angle(a) - _norm_angle(b)) % 360.0
    return min(d, 360.0 - d)


def _load_cpl_rows(cpl_rows: str | Path | Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    if isinstance(cpl_rows, (str, Path)):
        path = Path(cpl_rows)
        rows: list[dict[str, Any]] = []
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for raw in reader:
                rows.append(
                    {
                        "refdes": str(raw.get("Designator", raw.get("refdes", ""))).strip(),
                        "x": _parse_mm(raw.get("Mid X", raw.get("x", 0.0))),
                        "y": _parse_mm(raw.get("Mid Y", raw.get("y", 0.0))),
                        "layer": str(raw.get("Layer", raw.get("layer", "Top"))).strip(),
                        "rotation_deg": _norm_angle(_parse_mm(raw.get("Rotation", raw.get("rotation_deg", 0.0)))),
                    }
                )
        return rows

    out: list[dict[str, Any]] = []
    for raw in cpl_rows:
        out.append(
            {
                "refdes": str(raw.get("refdes", raw.get("Designator", ""))).strip(),
                "x": _parse_mm(raw.get("x", raw.get("Mid X", 0.0))),
                "y": _parse_mm(raw.get("y", raw.get("Mid Y", 0.0))),
                "layer": str(raw.get("layer", raw.get("Layer", "Top"))).strip(),
                "rotation_deg": _norm_angle(_parse_mm(raw.get("rotation_deg", raw.get("Rotation", 0.0)))),
            }
        )
    return out


def _pad_world_xy(fp_x: float, fp_y: float, fp_rot_deg: float, px: float, py: float) -> tuple[float, float]:
    rad = math.radians(fp_rot_deg)
    c, s = math.cos(rad), math.sin(rad)
    return (round(fp_x + px * c + py * s, 4), round(fp_y - px * s + py * c, 4))


def _load_footprints(
    footprints: str | Path | Sequence[Mapping[str, Any]] | Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    fp_map: dict[str, dict[str, Any]] = {}
    if isinstance(footprints, (str, Path)):
        board = Board.from_file(str(footprints))
        for fp in board.footprints:
            ref = ""
            props = getattr(fp, "properties", None)
            if isinstance(props, Mapping):
                ref = str(props.get("Reference") or "")
            elif props:
                for prop in props:
                    if getattr(prop, "key", None) == "Reference":
                        ref = str(prop.value)
                        break
            if not ref:
                for gi in getattr(fp, "graphicItems", []):
                    if getattr(gi, "type", None) == "reference":
                        ref = str(gi.text)
                        break
            if not ref:
                continue
            fx, fy = float(fp.position.X), float(fp.position.Y)
            frot = _norm_angle(float(fp.position.angle or 0.0))
            pads = []
            for p in fp.pads:
                wx, wy = _pad_world_xy(fx, fy, frot, float(p.position.X), float(p.position.Y))
                pads.append(
                    {
                        "number": str(p.number),
                        "type": p.type,
                        "x": wx,
                        "y": wy,
                        "net": p.net.name if p.net else "",
                        "role": "",
                    }
                )
            silk_markers = []
            for gi in getattr(fp, "graphicItems", []):
                ly = str(getattr(gi, "layer", ""))
                if "SilkS" not in ly:
                    continue
                if isinstance(gi, FpLine):
                    wx1, wy1 = _pad_world_xy(fx, fy, frot, float(gi.start.X), float(gi.start.Y))
                    wx2, wy2 = _pad_world_xy(fx, fy, frot, float(gi.end.X), float(gi.end.Y))
                    silk_markers.append({"kind": "line", "x1": wx1, "y1": wy1, "x2": wx2, "y2": wy2})
                elif isinstance(gi, FpCircle):
                    wx, wy = _pad_world_xy(fx, fy, frot, float(gi.center.X), float(gi.center.Y))
                    silk_markers.append({"kind": "circle", "x": wx, "y": wy})
                elif isinstance(gi, FpPoly):
                    pts = [
                        _pad_world_xy(fx, fy, frot, float(pt.X), float(pt.Y))
                        for pt in getattr(gi, "coordinates", ())
                    ]
                    if pts:
                        silk_markers.append({"kind": "poly", "points": pts})
                elif isinstance(gi, FpText) and getattr(gi, "type", None) not in ("reference", "value"):
                    if any(tok in str(gi.text) for tok in ("+", "-", "K", "1")):
                        wx, wy = _pad_world_xy(fx, fy, frot, float(gi.position.X), float(gi.position.Y))
                        silk_markers.append({"kind": "text", "text": str(gi.text), "x": wx, "y": wy})
            fp_map[ref] = {
                "refdes": ref,
                "package": str(fp.entryName or ""),
                "category": "",
                "x": fx,
                "y": fy,
                "rotation_deg": frot,
                "layer": "Bottom" if str(fp.layer).startswith("B.") else "Top",
                "pads": pads,
                "silk_markers": silk_markers,
            }
        return fp_map

    items: Sequence[Mapping[str, Any]]
    if isinstance(footprints, Mapping):
        items = [{"refdes": k, **v} for k, v in footprints.items()]
    else:
        items = footprints
    for raw in items:
        ref = str(raw.get("refdes", raw.get("ref", ""))).strip()
        if not ref:
            continue
        fp_map[ref] = {
            "refdes": ref,
            "package": str(raw.get("package", raw.get("footprint", ""))),
            "category": str(raw.get("category", raw.get("role", ""))).strip().lower(),
            "x": _parse_mm(raw.get("x", 0.0)),
            "y": _parse_mm(raw.get("y", 0.0)),
            "rotation_deg": _norm_angle(_parse_mm(raw.get("rotation_deg", 0.0))),
            "layer": str(raw.get("layer", "Top")),
            "pads": list(raw.get("pads", [])),
            "mount_type": raw.get("mount_type"),
            "dnp": raw.get("dnp", False),
            "silk_markers": list(raw.get("silk_markers", [])),
            "has_polarity_marker": raw.get("has_polarity_marker"),
            "pad1_role": raw.get("pad1_role"),
        }
    return fp_map


def _lookup_expected_offset(
    meta: Mapping[str, Any],
    package: str,
    category: str,
    rotation_offsets: Mapping[str, Mapping[str, float]] | None,
) -> tuple[float | None, str | None]:
    if meta.get("expected_offset_deg") is not None:
        return float(meta["expected_offset_deg"]), "component_meta"
    if not rotation_offsets:
        return None, None
    lcsc = str(meta.get("lcsc", "")).strip()
    by_lcsc = rotation_offsets.get("by_lcsc") or {}
    if lcsc and lcsc in by_lcsc:
        return float(by_lcsc[lcsc]), f"by_lcsc:{lcsc}"
    by_pkg = rotation_offsets.get("by_package") or {}
    if package and package in by_pkg:
        return float(by_pkg[package]), f"by_package:{package}"
    # Prefix/substring fallback for package family names.
    for key, val in by_pkg.items():
        if key and key.lower() in package.lower():
            return float(val), f"by_package:{key}"
    by_cat = rotation_offsets.get("by_category") or {}
    if category and category in by_cat:
        return float(by_cat[category]), f"by_category:{category}"
    return None, None


def _has_marker_near_pad(
    fp: Mapping[str, Any],
    pad1: Mapping[str, Any] | None,
    external_segments: Sequence[Any] | None = None,
    radius_mm: float = 2.5,
) -> bool:
    if fp.get("has_polarity_marker") is True:
        return True
    if fp.get("has_polarity_marker") is False:
        return False
    markers = fp.get("silk_markers") or []
    if markers:
        if pad1 is None or "x" not in pad1 or "y" not in pad1:
            return True
        px, py = float(pad1["x"]), float(pad1["y"])
        for mk in markers:
            kind = mk.get("kind")
            if kind == "line":
                mx = (float(mk["x1"]) + float(mk["x2"])) / 2.0
                my = (float(mk["y1"]) + float(mk["y2"])) / 2.0
                if math.hypot(mx - px, my - py) <= radius_mm:
                    return True
            elif kind in ("circle", "text", "dot", "bar"):
                mx = float(mk.get("x", px))
                my = float(mk.get("y", py))
                if math.hypot(mx - px, my - py) <= radius_mm:
                    return True
            elif kind == "poly":
                return True
    if external_segments and pad1 is not None and "x" in pad1 and "y" in pad1:
        px, py = float(pad1["x"]), float(pad1["y"])
        for seg in external_segments:
            if hasattr(seg, "x1"):
                mx, my = (seg.x1 + seg.x2) / 2.0, (seg.y1 + seg.y2) / 2.0
            else:
                mx, my = (float(seg[0]) + float(seg[2])) / 2.0, (float(seg[1]) + float(seg[3])) / 2.0
            if math.hypot(mx - px, my - py) <= radius_mm:
                return True
    return False


def apply_cpl_rotation_offsets(
    cpl_rows: str | Path | Sequence[Mapping[str, Any]],
    component_meta: Mapping[str, Mapping[str, Any]],
    rotation_offsets: Mapping[str, Mapping[str, float]],
) -> list[dict[str, Any]]:
    """Deterministically apply vendor tape-and-reel rotation offsets to CPL rows."""
    rows = _load_cpl_rows(cpl_rows)
    out: list[dict[str, Any]] = []
    for row in rows:
        meta = component_meta.get(row["refdes"], {})
        pkg = str(meta.get("package", meta.get("footprint", "")))
        cat = str(meta.get("category", meta.get("role", ""))).strip().lower()
        offset, source = _lookup_expected_offset(meta, pkg, cat, rotation_offsets)
        new_rot = _norm_angle(row["rotation_deg"] + (offset or 0.0))
        out.append({**row, "rotation_deg": round(new_rot, 3), "applied_offset_deg": offset or 0.0, "offset_source": source})
    return out


def audit_cpl_orientation(
    cpl_rows: str | Path | Sequence[Mapping[str, Any]],
    footprints: str | Path | Sequence[Mapping[str, Any]] | Mapping[str, Mapping[str, Any]],
    *,
    component_meta: Mapping[str, Mapping[str, Any]] | None = None,
    rotation_offsets: Mapping[str, Mapping[str, float]] | None = None,
    expected_conventions: Mapping[str, str] | None = None,
    require_silk_markers: bool = True,
    silk_segments: Sequence[Any] | None = None,
    tolerance_mm: float = 0.25,
    rotation_tol_deg: float = 1.0,
) -> dict[str, Any]:
    """Audit CPL positions/rotations and Pad-1 polarity conventions against footprints."""
    rows = _load_cpl_rows(cpl_rows)
    fp_map = _load_footprints(footprints)
    meta_map = component_meta or {}
    conventions = dict(DEFAULT_POLARITY_CONVENTIONS)
    if expected_conventions:
        for k, v in expected_conventions.items():
            conventions[str(k).lower()] = str(v).lower()

    polarity_errors: list[dict[str, Any]] = []
    rotation_mismatches: list[dict[str, Any]] = []
    position_mismatches: list[dict[str, Any]] = []
    missing_markers: list[dict[str, Any]] = []
    unverified_offsets: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []

    def _add(severity: str, code: str, message: str, **detail: Any) -> None:
        rec: dict[str, Any] = {"severity": severity, "code": code, "message": message}
        if detail:
            rec["detail"] = detail
        findings.append(rec)

    checked = 0
    for row in rows:
        ref = row["refdes"]
        fp = fp_map.get(ref)
        if fp is None:
            _add("HIGH", "CPL_MISSING_FOOTPRINT", f"CPL row {ref!r} has no matching PCB footprint", refdes=ref)
            continue
        meta = meta_map.get(ref, {})
        try:
            tech = mount_type(fp)
            declared = mount_type(meta)
            if tech and declared and tech != declared:
                raise ValueError("inconsistent mount metadata")
        except ValueError as exc:
            _add("HIGH", "CPL_MOUNT_CONFLICT", str(exc), refdes=ref)
            continue
        if (tech or declared) in ("THT", "NPTH", "MIXED") or fp.get("dnp") or meta.get("dnp"):
            _add("HIGH", "CPL_NON_SMT", "Non-SMT or unpopulated item in placement data", refdes=ref)
            continue
        checked += 1
        category = str(meta.get("category", meta.get("role", fp.get("category", "")))).strip().lower()
        package = str(meta.get("package", meta.get("footprint", fp.get("package", ""))))

        # 1. Position parity.
        dx = row["x"] - fp["x"]
        dy = row["y"] - fp["y"]
        dist = math.hypot(dx, dy)
        if dist > tolerance_mm:
            mm_err = {
                "refdes": ref,
                "cpl_xy": [row["x"], row["y"]],
                "fp_xy": [fp["x"], fp["y"]],
                "error_mm": round(dist, 4),
            }
            position_mismatches.append(mm_err)
            _add("HIGH", "CPL_POSITION_MISMATCH", f"{ref!r} CPL XY deviates {dist:.3f} mm from footprint", **mm_err)

        # 2. Polarized Pad-1 electrical semantics check.
        pads = fp.get("pads") or []
        pad1 = next((p for p in pads if str(p.get("number")) == "1"), None)
        actual_pad1_role = str(
            meta.get("pad1_role")
            or fp.get("pad1_role")
            or (pad1.get("role", "") if pad1 else "")
        ).strip().lower()
        expected_pad1_role = conventions.get(category)

        # Determine if CPL explicitly compensated a reversed pad convention by +180 deg.
        offset_deg, offset_src = _lookup_expected_offset(meta, package, category, rotation_offsets)
        if expected_pad1_role and actual_pad1_role and expected_pad1_role != "pin1":
            if actual_pad1_role != expected_pad1_role:
                # Reversed LED/diode/cap Pad-1 unless CPL rotates by +180 deg (verified).
                eff_rot_delta = _angle_diff_deg(row["rotation_deg"], fp["rotation_deg"] + (offset_deg or 0.0))
                compensated = _angle_diff_deg(eff_rot_delta, 180.0) <= rotation_tol_deg and category in {
                    "led",
                    "diode",
                    "schottky",
                    "tvs",
                    "zener",
                    "polarized_cap",
                    "electrolytic_cap",
                    "tantalum_cap",
                }
                if not compensated:
                    err = {
                        "refdes": ref,
                        "category": category,
                        "expected_pad1_role": expected_pad1_role,
                        "actual_pad1_role": actual_pad1_role,
                        "cpl_rotation_deg": row["rotation_deg"],
                        "fp_rotation_deg": fp["rotation_deg"],
                    }
                    polarity_errors.append(err)
                    _add(
                        "CRITICAL",
                        "REVERSED_PAD1_POLARITY",
                        f"{ref!r} ({category}) wires Pad 1 as {actual_pad1_role!r} instead of "
                        f"{expected_pad1_role!r} with CPL rotation {row['rotation_deg']}° (SMT reversal risk)",
                        **err,
                    )

        # 3. Rotation offset consistency.
        if offset_deg is not None:
            expected_rot = _norm_angle(fp["rotation_deg"] + offset_deg)
            diff = _angle_diff_deg(row["rotation_deg"], expected_rot)
            if diff > rotation_tol_deg:
                rerr = {
                    "refdes": ref,
                    "package": package,
                    "fp_rotation_deg": fp["rotation_deg"],
                    "offset_deg": offset_deg,
                    "offset_source": offset_src,
                    "expected_cpl_rotation_deg": expected_rot,
                    "actual_cpl_rotation_deg": row["rotation_deg"],
                    "diff_deg": round(diff, 2),
                }
                rotation_mismatches.append(rerr)
                _add(
                    "HIGH",
                    "CPL_ROTATION_MISMATCH",
                    f"{ref!r} ({package}) CPL rotation {row['rotation_deg']}° != expected "
                    f"{expected_rot}° (fp {fp['rotation_deg']}° + offset {offset_deg}°)",
                    **rerr,
                )
        elif category in _POLARIZED_CATEGORIES:
            unv = {"refdes": ref, "category": category, "package": package, "cpl_rotation_deg": row["rotation_deg"]}
            unverified_offsets.append(unv)
            _add(
                "MEDIUM",
                "CPL_OFFSET_UNVERIFIED",
                f"Polarized/multi-pin {ref!r} ({category}, {package}) lacks an entry in rotation_offsets table",
                **unv,
            )

        # 4. Silkscreen cathode / Pin-1 marker check.
        if require_silk_markers and category in _POLARIZED_CATEGORIES:
            if not _has_marker_near_pad(fp, pad1, external_segments=silk_segments):
                merr = {"refdes": ref, "category": category, "pad1": pad1}
                missing_markers.append(merr)
                _add(
                    "HIGH",
                    "MISSING_POLARITY_SILK_MARKER",
                    f"Polarized/IC part {ref!r} ({category}) has no cathode/Pin-1 silkscreen marker near Pad 1",
                    **merr,
                )

    has_fail = any(f["severity"] in ("CRITICAL", "HIGH") for f in findings)
    return {
        "status": "FAIL" if has_fail else "PASS",
        "passed": not has_fail,
        "checked_count": checked,
        "polarity_errors": polarity_errors,
        "rotation_mismatches": rotation_mismatches,
        "position_mismatches": position_mismatches,
        "missing_markers": missing_markers,
        "unverified_offsets": unverified_offsets,
        "findings": findings,
    }


def render_orientation_overlay_svg(
    footprints: str | Path | Sequence[Mapping[str, Any]] | Mapping[str, Mapping[str, Any]],
    cpl_rows: str | Path | Sequence[Mapping[str, Any]],
    out_path: str | Path,
    *,
    board_bounds: tuple[float, float, float, float] | None = None,
    findings: Sequence[Mapping[str, Any]] | None = None,
    scale_px_per_mm: float = 12.0,
) -> Path:
    """Render an orientation verification SVG showing component centers, Pad 1, and flagged parts."""
    fp_map = _load_footprints(footprints)
    rows = _load_cpl_rows(cpl_rows)
    bad_refs = {
        str(f.get("detail", {}).get("refdes", ""))
        for f in (findings or ())
        if f.get("severity") in ("CRITICAL", "HIGH") and f.get("detail", {}).get("refdes")
    }

    if board_bounds is None:
        xs = [fp["x"] for fp in fp_map.values()] or [0.0, 50.0]
        ys = [fp["y"] for fp in fp_map.values()] or [0.0, 50.0]
        board_bounds = (min(xs) - 5.0, min(ys) - 5.0, max(xs) + 5.0, max(ys) + 5.0)
    x0, y0, x1, y1 = board_bounds
    w = max(100.0, (x1 - x0) * scale_px_per_mm)
    h = max(100.0, (y1 - y0) * scale_px_per_mm)

    def _px(x: float, y: float) -> tuple[float, float]:
        return ((x - x0) * scale_px_per_mm, (y - y0) * scale_px_per_mm)

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.1f}" height="{h:.1f}" viewBox="0 0 {w:.1f} {h:.1f}">',
        f'<rect x="0" y="0" width="{w:.1f}" height="{h:.1f}" fill="#111827" stroke="#374151" stroke-width="2"/>',
    ]
    row_by_ref = {r["refdes"]: r for r in rows}

    for ref, fp in sorted(fp_map.items()):
        cx, cy = _px(fp["x"], fp["y"])
        is_bad = ref in bad_refs
        stroke = "#ef4444" if is_bad else "#22c55e"
        fill = "#450a0a" if is_bad else "#052e16"
        lines.append(
            f'<rect x="{cx - 12:.1f}" y="{cy - 8:.1f}" width="24" height="16" rx="2" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
        )
        pad1 = next((p for p in fp.get("pads", []) if str(p.get("number")) == "1"), None)
        if pad1 and "x" in pad1 and "y" in pad1:
            p1x, p1y = _px(float(pad1["x"]), float(pad1["y"]))
            lines.append(f'<circle cx="{p1x:.1f}" cy="{p1y:.1f}" r="3.5" fill="#facc15" stroke="#000" stroke-width="0.6"/>')
        rot = row_by_ref.get(ref, {}).get("rotation_deg", fp["rotation_deg"])
        lines.append(
            f'<text x="{cx:.1f}" y="{cy - 11:.1f}" fill="#f9fafb" font-size="9" '
            f'font-family="monospace" text-anchor="middle">{escape(ref)} ({rot:.0f}°)</text>'
        )

    lines.append("</svg>")
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target
