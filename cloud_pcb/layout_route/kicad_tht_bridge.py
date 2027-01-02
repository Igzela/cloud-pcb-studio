"""Bridge between neutral through-hole footprint templates, KiCad footprints,
and assembly partitioning records (``SMD`` / ``MIXED`` / ``THT`` / ``NPTH``).

Board-agnostic module (UP-009): zero hardcoded refdes, net names, or board dimensions.
"""

from __future__ import annotations

from typing import Any, Mapping

from kiutils.board import Board
from kiutils.items.fpitems import FpRect


def tht_part_to_kicad_specs(
    tht_part: Mapping[str, Any],
    *,
    vertical: bool = False,
    silk_rect: tuple[float, float, float, float] | None = None,
    margin_mm: float = 0.20,
    tht_family: str = "",
    lead_range_mm: tuple[float, float] = (2.8, 3.8),
    standoff_mm: float = 0.0,
) -> tuple[
    list[dict[str, Any]],
    tuple[float, float, float, float],
    tuple[float, float, float, float],
    dict[str, Any],
]:
    """Convert a ``cloud_pcb.layout_route.tht.footprint()`` dict into KiCad specs.

    Returns ``(pads_spec, courtyard_bbox, silk_rect, transformed_part_dict)``.
    Does not mutate ``tht_part`` or any module-level registry.
    """
    part_stored = dict(tht_part)
    pads_out: list[dict[str, Any]] = []
    transformed_pads: list[dict[str, Any]] = []
    bx0, by0, bx1, by1 = (float(v) for v in tht_part["body_bbox_mm"])
    if vertical:
        # Rotate +90 deg: (x, y) -> (-y, x) so a horizontal row runs vertically down +Y.
        bx0, by0, bx1, by1 = -by1, bx0, -by0, bx1
    for pd in tht_part["pads"]:
        px, py = float(pd["x_rel_mm"]), float(pd["y_rel_mm"])
        pw, ph = float(pd["w_mm"]), float(pd["h_mm"])
        if vertical:
            px, py = -py, px
            pw, ph = ph, pw
        tp = dict(pd)
        tp["x_rel_mm"] = round(px, 4)
        tp["y_rel_mm"] = round(py, 4)
        tp["w_mm"] = pw
        tp["h_mm"] = ph
        transformed_pads.append(tp)
        pads_out.append(
            {
                "num": str(pd["num"]),
                "type": pd["type"],
                "shape": pd["shape"],
                "x": round(px, 4),
                "y": round(py, 4),
                "w": pw,
                "h": ph,
                "drill": float(pd["drill_mm"]),
                "net": pd.get("net") or None,
            }
        )
    part_stored["pads"] = transformed_pads
    part_stored["body_bbox_mm"] = (round(bx0, 4), round(by0, 4), round(bx1, 4), round(by1, 4))
    part_stored["standoff_mm"] = float(standoff_mm)
    part_stored["tht_family"] = tht_family
    part_stored["lead_range_mm"] = lead_range_mm

    cx0, cy0, cx1, cy1 = bx0, by0, bx1, by1
    for pd in pads_out:
        hw, hh = pd["w"] / 2.0, pd["h"] / 2.0
        cx0 = min(cx0, pd["x"] - hw)
        cy0 = min(cy0, pd["y"] - hh)
        cx1 = max(cx1, pd["x"] + hw)
        cy1 = max(cy1, pd["y"] + hh)
    courtyard = (
        round(cx0 - margin_mm, 3),
        round(cy0 - margin_mm, 3),
        round(cx1 + margin_mm, 3),
        round(cy1 + margin_mm, 3),
    )
    sr = (
        silk_rect
        if silk_rect is not None
        else (round(bx0 + 0.15, 3), round(by0 + 0.15, 3), round(bx1 - 0.15, 3), round(by1 - 0.15, 3))
    )
    return pads_out, courtyard, sr, part_stored


def board_to_assembly_parts(
    board: Board,
    component_meta: Mapping[str, Mapping[str, Any]] | None = None,
    *,
    body_specs: Mapping[str, Mapping[str, Any]] | None = None,
    default_height_mm: float = 0.85,
    default_side: str = "top",
) -> list[dict[str, Any]]:
    """Convert a kiutils ``Board`` into part dicts compatible with ``parts_dfm.mounting``.

    Each returned dict carries pad technologies (``smd`` / ``thru_hole`` / ``np_thru_hole``)
    so ``mount_type()`` and ``split_assembly()`` classify ``SMD``, ``MIXED``, ``THT``,
    and ``NPTH`` parts without project-specific hardcoding.

    Body geometry metadata (``height_mm``, ``standoff_mm``, ``body_bbox_mm``) is read
    from ``body_specs[ref]`` when provided, otherwise from ``component_meta[ref]``,
    falling back to the footprint's ``F.CrtYd`` rectangle.
    """
    meta_map = component_meta or {}
    body_map = body_specs or {}
    parts: list[dict[str, Any]] = []
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "")
        pads: list[dict[str, Any]] = []
        for pd in fp.pads:
            pads.append(
                {
                    "num": str(pd.number),
                    "type": pd.type,
                    "shape": pd.shape,
                    "x_rel_mm": float(pd.position.X),
                    "y_rel_mm": float(pd.position.Y),
                    "w_mm": float(pd.size.X),
                    "h_mm": float(pd.size.Y),
                    "drill_mm": float(pd.drill.diameter) if (pd.drill and pd.drill.diameter) else 0.0,
                    "net": pd.net.name if pd.net else "",
                }
            )
        meta = meta_map.get(ref, {})
        bspec = body_map.get(ref, meta)
        cy = next((g for g in fp.graphicItems if isinstance(g, FpRect) and g.layer == "F.CrtYd"), None)
        body = bspec.get("body_bbox_mm")
        if body is None and cy is not None:
            body = (float(cy.start.X), float(cy.start.Y), float(cy.end.X), float(cy.end.Y))
        parts.append(
            {
                "refdes": ref,
                "value": fp.properties.get("Value", ""),
                "footprint_name": fp.entryName,
                "package": fp.entryName,
                "pads": pads,
                "dnp": bool(meta.get("dnp", False)),
                "side": str(meta.get("side", default_side)),
                "height_mm": float(bspec.get("height_mm", default_height_mm)),
                "standoff_mm": float(bspec.get("standoff_mm", 0.0)),
                "body_bbox_mm": body or (-0.5, -0.5, 0.5, 0.5),
                "lcsc": str(meta.get("lcsc", "")),
            }
        )
    return parts


def audit_tht_lead_budgets_per_part(
    parts: list[Mapping[str, Any]] | tuple[Mapping[str, Any], ...],
    *,
    board_thickness_mm: float = 1.6,
    board_tolerance_mm: float = 0.16,
    min_protrusion_mm: float = 0.5,
    max_protrusion_mm: float = 2.5,
    registration_mm: float = 0.075,
    drill_plus_mm: float = 0.08,
    land_loss_mm: float = 0.05,
    ring_min_mm: float = 0.10,
) -> dict[str, Any]:
    """Validate lead protrusion and annular ring for **every** THT part individually.

    P1-4 fix: replaces family-sampling + hardcoded ``0-0.5 mm`` standoff checks with
    per-part evaluation using each part's own declared ``standoff_mm`` (or
    ``standoff_range_mm``) and unified body-to-tip ``lead_range_mm``.
    """
    from cloud_pcb.parts_dfm.mounting import mount_type
    from cloud_pcb.parts_dfm.process_limits import lead_budget

    board_range = (
        round(float(board_thickness_mm) - float(board_tolerance_mm), 4),
        round(float(board_thickness_mm) + float(board_tolerance_mm), 4),
    )
    protrusion_range = (float(min_protrusion_mm), float(max_protrusion_mm))
    results: list[dict[str, Any]] = []
    missing_spec_refs: list[str] = []

    for part in parts:
        tech = mount_type(part)
        if tech != "THT":
            continue
        ref = str(part.get("refdes", "?"))
        lead_raw = part.get("lead_range_mm")
        if lead_raw is None:
            missing_spec_refs.append(ref)
            results.append(
                {
                    "refdes": ref,
                    "tht_family": str(part.get("tht_family", "")),
                    "passed": False,
                    "reason": "missing lead_range_mm",
                }
            )
            continue
        if isinstance(lead_raw, (int, float)):
            lead_range = (float(lead_raw), float(lead_raw))
        else:
            lead_range = (float(lead_raw[0]), float(lead_raw[1]))

        standoff_raw = part.get("standoff_range_mm")
        if standoff_raw is not None:
            if isinstance(standoff_raw, (int, float)):
                standoff_range = (float(standoff_raw), float(standoff_raw))
            else:
                standoff_range = (float(standoff_raw[0]), float(standoff_raw[1]))
        else:
            s_val = float(part.get("standoff_mm", 0.0))
            standoff_range = (s_val, s_val)

        # Normalize oval PTH pads to min/max envelope for round-drill budget calculation if needed
        eval_part = dict(part)
        eval_pads = []
        for pd in part.get("pads", ()):
            p_copy = dict(pd)
            if p_copy.get("type") == "thru_hole" and p_copy.get("shape") == "oval":
                p_copy["shape"] = "rect"
            eval_pads.append(p_copy)
        eval_part["pads"] = eval_pads

        lb = lead_budget(
            eval_part,
            board_range=board_range,
            lead_range=lead_range,
            standoff_range=standoff_range,
            protrusion_range=protrusion_range,
            registration=registration_mm,
            drill_plus=drill_plus_mm,
            land_loss=land_loss_mm,
            ring_min=ring_min_mm,
        )
        results.append(
            {
                "refdes": ref,
                "tht_family": str(part.get("tht_family", "")),
                "standoff_range_mm": list(standoff_range),
                "lead_range_mm": list(lead_range),
                "ring_min_mm": round(float(lb["ring_min_mm"]), 4),
                "protrusion_mm": [round(float(lb["protrusion_mm"][0]), 3), round(float(lb["protrusion_mm"][1]), 3)],
                "passed": bool(lb["passed"]),
                "reason": "" if lb["passed"] else "ring_or_protrusion_out_of_range",
            }
        )

    failed_count = sum(1 for r in results if not r["passed"])
    return {
        "passed": failed_count == 0,
        "board_range_mm": list(board_range),
        "protrusion_range_mm": list(protrusion_range),
        "checked_count": len(results),
        "failed_count": failed_count,
        "missing_spec_refs": missing_spec_refs,
        "results": results,
    }
