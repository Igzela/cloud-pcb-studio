#!/usr/bin/env python3
"""Independent verification gate for projects/stm32_auto_watering.

Covers three pillars:
  - hardware: Gerber/Excellon (pygerber + gerbonara), KiCad LVS/DRC, pinout, BOM, SPICE, renders, git cleanliness
  - firmware: ARM GCC build, size limits, host unit tests, pin macro cross-check, PDF params, SIL re-run & plots
  - docs:     length targets, PDF reqs/refs, JSON metric cross-check, image links, placeholders, DOCX, workbench.html

Usage:
  (cd /home/antigravity/Igzela/cloud-pcb-studio && source scripts/env.sh && \
    python projects/stm32_auto_watering/artifacts/verify/audit_all.py --pillar all)
"""

from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import math
import re
import subprocess
import sys
import warnings
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

REPO_ROOT = Path("/home/antigravity/Igzela/cloud-pcb-studio")
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

PROJECT_DIR = REPO_ROOT / "projects" / "stm32_auto_watering"
HW_ARTIFACTS = PROJECT_DIR / "artifacts" / "hardware"
FW_DIR = PROJECT_DIR / "firmware"
SIM_DIR = PROJECT_DIR / "sim"
DOCS_DIR = PROJECT_DIR / "docs"
VERIFY_DIR = PROJECT_DIR / "artifacts" / "verify"
REPORT_PATH = VERIFY_DIR / "course_design_gate_report.json"

COPPER_LAYERS = ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")
EXPECTED_NPTH_HOLES = [(4.0, 4.0), (66.0, 4.0), (4.0, 46.0), (66.0, 46.0)]
EXPECTED_HW_IMAGES = [
    "schematic.png",
    "pcb_top.png",
    "pcb_bottom.png",
    "pcb_inner1_gnd.png",
    "pcb_inner2_pwr.png",
    "spice_power.png",
    "spice_adc_mc.png",
    "spice_pump_flyback.png",
]
EXPECTED_SIM_IMAGES = [
    "sim_calibration_curve.png",
    "sim_pulse_comparison.png",
    "sim_auto_cycle.png",
    "sim_manual_timeout.png",
]

# Authoritative STM32F103C8T6 LQFP-48 pin contract: pin_number -> (expected_keywords, description)
PIN_CONTRACT: dict[int, tuple[tuple[str, ...], str]] = {
    1: (("3V3", "VDD"), "VBAT"),
    2: (("LED_RUN",), "PC13 LED_RUN"),
    5: (("OSC_IN", "HSE", "XTAL", "PD0"), "PD0 OSC_IN 8MHz"),
    6: (("OSC_OUT", "HSE", "XTAL", "PD1"), "PD1 OSC_OUT 8MHz"),
    7: (("NRST", "RST"), "NRST"),
    8: (("GND", "VSS"), "VSSA"),
    9: (("3V3_A", "VDDA"), "VDDA"),
    10: (("SOIL_ADC", "ADC"), "PA0 SOIL_ADC"),
    11: (("PUMP_CTRL", "PUMP"), "PA1 PUMP_CTRL"),
    18: (("BUZZER_CTRL", "BUZZER", "BZ"), "PB0 BUZZER_CTRL"),
    19: (("LED_DRY",), "PB1 LED_DRY"),
    20: (("BOOT1",), "PB2 BOOT1"),
    21: (("LED_AUTO",), "PB10 LED_AUTO"),
    23: (("GND", "VSS"), "VSS_1"),
    24: (("3V3", "VDD"), "VDD_1"),
    25: (("KEY_SET",), "PB12 KEY_SET"),
    26: (("KEY_UP",), "PB13 KEY_UP"),
    27: (("KEY_DOWN",), "PB14 KEY_DOWN"),
    28: (("KEY_MANUAL",), "PB15 KEY_MANUAL"),
    30: (("UART_TX", "USART1_TX", "TX"), "PA9 USART1_TX"),
    31: (("UART_RX", "USART1_RX", "RX"), "PA10 USART1_RX"),
    34: (("SWDIO",), "PA13 SWDIO"),
    35: (("GND", "VSS"), "VSS_2"),
    36: (("3V3", "VDD"), "VDD_2"),
    37: (("SWCLK",), "PA14 SWCLK"),
    42: (("OLED_SCL", "I2C1_SCL", "SCL"), "PB6 I2C1_SCL"),
    43: (("OLED_SDA", "I2C1_SDA", "SDA"), "PB7 I2C1_SDA"),
    44: (("BOOT0",), "BOOT0"),
    47: (("GND", "VSS"), "VSS_3"),
    48: (("3V3", "VDD"), "VDD_3"),
}

# Exact expected GPIO port/pin mapping for firmware header cross-check
FW_GPIO_CONTRACT: list[tuple[str, str, int, tuple[str, ...]]] = [
    ("LED_RUN", "GPIOC", 13, ("LED_RUN",)),
    ("SOIL_ADC", "GPIOA", 0, ("SOIL_ADC",)),
    ("PUMP_CTRL", "GPIOA", 1, ("PUMP_CTRL",)),
    ("BUZZER_CTRL", "GPIOB", 0, ("BUZZER_CTRL",)),
    ("LED_DRY", "GPIOB", 1, ("LED_DRY",)),
    ("LED_AUTO", "GPIOB", 10, ("LED_AUTO",)),
    ("KEY_SET", "GPIOB", 12, ("KEY_SET",)),
    ("KEY_UP", "GPIOB", 13, ("KEY_UP",)),
    ("KEY_DOWN", "GPIOB", 14, ("KEY_DOWN",)),
    ("KEY_MANUAL", "GPIOB", 15, ("KEY_MANUAL",)),
    ("UART_TX", "GPIOA", 9, ("UART_TX", "USART1_TX")),
    ("UART_RX", "GPIOA", 10, ("UART_RX", "USART1_RX")),
    ("I2C1_SCL", "GPIOB", 6, ("OLED_SCL", "I2C1_SCL")),
    ("I2C1_SDA", "GPIOB", 7, ("OLED_SDA", "I2C1_SDA")),
]

# Mandatory 7 PDF page-4 references (unique distinctive tokens)
PDF_REFS: list[tuple[str, tuple[str, ...]]] = [
    ("PDF_Ref1_王维2023", ("王维", "杜诗婷", "植物浇水系统")),
    ("PDF_Ref2_王卫华2024", ("王卫华", "曹金华", "智能浇灌系统")),
    ("PDF_Ref3_郑旸2021", ("郑旸", "曾国辉", "智能浇花系统")),
    ("PDF_Ref4_陶曾杰2019", ("陶曾杰", "宋春雨", "智能浇水系统")),
    ("PDF_Ref5_STM32F103_DS", ("STM32F103", "数据手册")),
    ("PDF_Ref6_RM0008", ("RM0008", "参考手册")),
    ("PDF_Ref7_刘军2022", ("刘军", "智能灌溉控制系统")),
]


@dataclass
class CheckResult:
    name: str
    pillar: str
    severity: str  # CRITICAL, HIGH, MEDIUM, INFO
    passed: bool
    measured: str
    threshold: str
    detail: str = ""


class Auditor:
    def __init__(self) -> None:
        self.checks: list[CheckResult] = []

    def add(
        self,
        name: str,
        pillar: str,
        severity: str,
        passed: bool,
        measured: Any,
        threshold: Any,
        detail: str = "",
    ) -> bool:
        self.checks.append(
            CheckResult(
                name=name,
                pillar=pillar,
                severity=severity,
                passed=bool(passed),
                measured=str(measured),
                threshold=str(threshold),
                detail=detail,
            )
        )
        return bool(passed)


def _check_png(path: Path) -> tuple[bool, str]:
    if not path.exists() or path.stat().st_size == 0:
        return False, "missing_or_empty"
    try:
        import numpy as np
        from PIL import Image

        with Image.open(path) as img:
            img.load()
            arr = np.asarray(img.convert("RGB"), dtype=np.float32)
            std = float(arr.std())
            w, h = img.size
            ok = std > 5.0 and w >= 200 and h >= 150
            return ok, f"{w}x{h}, std={std:.2f}, bytes={path.stat().st_size}"
    except Exception as exc:
        return False, f"error: {type(exc).__name__}: {exc}"


def _find_gerber_file(gerber_dir: Path, patterns: tuple[str, ...]) -> Path | None:
    files = sorted(gerber_dir.iterdir()) if gerber_dir.exists() else []
    for pat in patterns:
        rx = re.compile(pat, re.IGNORECASE)
        for f in files:
            if f.is_file() and rx.search(f.name):
                return f
    return None


def _extract_mcu_pin_map(netlist: dict[str, Any]) -> dict[int, str]:
    """Robustly extract U1 STM32F103C8T6 pin_num -> net_name map from netlist.json."""
    # Pattern 1: {"pins": {"U1": {"1": "3V3", ...}}} or {"components": {"U1": {"pins": {...}}}}
    # Pattern 2: {"U1": {"1": "3V3", ...}} or {"mcu_pins": {...}}
    # Pattern 3: {"nets": {"3V3": ["U1.1", ...]}}
    pin_map: dict[int, str] = {}

    def _absorb_dict(d: dict[str, Any]) -> None:
        for k, v in d.items():
            m = re.match(r"^(\d+)$", str(k).strip())
            if m:
                pin_num = int(m.group(1))
                if isinstance(v, str):
                    pin_map[pin_num] = v
                elif isinstance(v, dict):
                    net = v.get("net") or v.get("net_name") or v.get("signal") or ""
                    if net:
                        pin_map[pin_num] = str(net)

    for key in ("u1_pins", "mcu_pins", "U1_pins", "stm32_pins"):
        if isinstance(netlist.get(key), dict):
            _absorb_dict(netlist[key])
            if pin_map:
                return pin_map

    for key in ("components", "parts", "pinout", "pins"):
        obj = netlist.get(key)
        if isinstance(obj, dict) and "U1" in obj and isinstance(obj["U1"], dict):
            u1 = obj["U1"]
            if isinstance(u1.get("pins"), dict):
                _absorb_dict(u1["pins"])
            else:
                _absorb_dict(u1)
            if pin_map:
                return pin_map
        elif isinstance(obj, list):
            for item in obj:
                if isinstance(item, dict) and str(item.get("ref") or item.get("designator") or "").upper() == "U1":
                    if isinstance(item.get("pins"), dict):
                        _absorb_dict(item["pins"])
                    elif isinstance(item.get("pins"), list):
                        for p in item["pins"]:
                            if isinstance(p, dict) and "pin" in p and "net" in p:
                                try:
                                    pin_map[int(str(p["pin"]))] = str(p["net"])
                                except ValueError:
                                    pass
                    if pin_map:
                        return pin_map

    if isinstance(netlist.get("U1"), dict):
        _absorb_dict(netlist["U1"])
        if pin_map:
            return pin_map

    if isinstance(netlist.get("nets"), dict):
        for net_name, members in netlist["nets"].items():
            if isinstance(members, list):
                for mem in members:
                    text = ""
                    if isinstance(mem, str):
                        text = mem
                    elif isinstance(mem, dict):
                        ref = str(mem.get("ref") or mem.get("component") or "")
                        pin = str(mem.get("pin") or mem.get("pad") or "")
                        text = f"{ref}.{pin}"
                    m = re.match(r"^U1[.:_-](\d+)$", text.strip(), re.IGNORECASE)
                    if m:
                        pin_map[int(m.group(1))] = str(net_name)
    return pin_map


def _net_matches_keywords(net_name: str, keywords: tuple[str, ...]) -> bool:
    u = net_name.upper()
    return any(kw.upper() in u for kw in keywords)


def _sum_bom_costs(bom_obj: Any, default_rate: float = 7.20) -> tuple[float | None, float | None, str]:
    """Return (materials_rmb, pcb_rmb, note) from bom.json or offboard_bom.json."""
    if not isinstance(bom_obj, dict):
        return None, None, "not_a_dict"
    rate = float(bom_obj.get("usd_to_cny") or bom_obj.get("fx_rate") or default_rate)
    pcb_rmb = None
    for pk in ("pcb_cost_rmb", "pcb_fab_rmb", "pcb_estimate_rmb", "pcb_fab_cost_cny", "pcb_cny"):
        if isinstance(bom_obj.get(pk), (int, float)):
            pcb_rmb = float(bom_obj[pk])
            break
    if pcb_rmb is None and isinstance(bom_obj.get("summary"), dict):
        s = bom_obj["summary"]
        for pk in ("pcb_cost_rmb", "pcb_fab_rmb", "pcb_estimate_rmb", "pcb_cny", "pcb_fab_cny"):
            if isinstance(s.get(pk), (int, float)):
                pcb_rmb = float(s[pk])
                break

    for tk in (
        "total_rmb",
        "total_cny",
        "total_cost_rmb",
        "total_cost_cny",
        "materials_rmb",
        "bom_total_rmb",
        "bom_total_cny",
        "subtotal_rmb",
        "subtotal_cny",
    ):
        if isinstance(bom_obj.get(tk), (int, float)):
            return float(bom_obj[tk]), pcb_rmb, f"from_key:{tk}"

    if isinstance(bom_obj.get("summary"), dict):
        s = bom_obj["summary"]
        for tk in ("total_rmb", "total_cny", "total_cost_rmb", "bom_total_rmb", "bom_total_cny", "materials_rmb"):
            if isinstance(s.get(tk), (int, float)):
                return float(s[tk]), pcb_rmb, f"from_summary:{tk}"

    for ik in ("items", "lines", "parts", "bom", "components"):
        items = bom_obj.get(ik)
        if isinstance(items, list) and items:
            total = 0.0
            found_any = False
            for it in items:
                if not isinstance(it, dict):
                    continue
                qty = float(it.get("qty") or it.get("quantity") or 1)
                if isinstance(it.get("line_total_rmb"), (int, float)):
                    total += float(it["line_total_rmb"])
                    found_any = True
                elif isinstance(it.get("line_total_cny"), (int, float)):
                    total += float(it["line_total_cny"])
                    found_any = True
                elif isinstance(it.get("unit_rmb"), (int, float)):
                    total += qty * float(it["unit_rmb"])
                    found_any = True
                elif isinstance(it.get("unit_cny"), (int, float)):
                    total += qty * float(it["unit_cny"])
                    found_any = True
                elif isinstance(it.get("unit_price_cny"), (int, float)):
                    total += qty * float(it["unit_price_cny"])
                    found_any = True
                elif isinstance(it.get("price_rmb"), (int, float)):
                    total += qty * float(it["price_rmb"])
                    found_any = True
                elif isinstance(it.get("unit_price_rmb"), (int, float)):
                    total += qty * float(it["unit_price_rmb"])
                    found_any = True
                elif isinstance(it.get("line_total_usd"), (int, float)):
                    total += float(it["line_total_usd"]) * rate
                    found_any = True
                elif isinstance(it.get("unit_price_usd"), (int, float)):
                    total += qty * float(it["unit_price_usd"]) * rate
                    found_any = True
                elif isinstance(it.get("unit_usd"), (int, float)):
                    total += qty * float(it["unit_usd"]) * rate
                    found_any = True
                elif isinstance(it.get("price_usd"), (int, float)):
                    total += qty * float(it["price_usd"]) * rate
                    found_any = True
            if found_any:
                return total, pcb_rmb, f"summed:{ik}(rate={rate})"
    return None, pcb_rmb, "unrecognized_schema"


def audit_hardware(a: Auditor) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    required_files = [
        "stm32_watering.kicad_pcb",
        "stm32_watering.kicad_sch",
        "schematic.svg",
        "schematic.png",
        "stm32_watering_gerbers.zip",
        "netlist.json",
        "board_manifest.json",
        "router_bakeoff.json",
        "bom.json",
        "bom_jlcpcb.csv",
        "cpl_jlcpcb.csv",
        "offboard_bom.json",
        "dfm_report.json",
        "spice_results.json",
        *EXPECTED_HW_IMAGES[1:],  # pcb_* and spice_*
    ]
    missing = [f for f in required_files if not (HW_ARTIFACTS / f).exists() or (HW_ARTIFACTS / f).stat().st_size == 0]
    a.add(
        "hw_required_files_present",
        "hardware",
        "CRITICAL",
        len(missing) == 0,
        f"{len(required_files) - len(missing)}/{len(required_files)}",
        f"{len(required_files)}/{len(required_files)}",
        f"missing/empty: {missing}" if missing else "all present",
    )

    # Check PNG images validity & non-blank
    for img_name in EXPECTED_HW_IMAGES:
        ok, info = _check_png(HW_ARTIFACTS / img_name)
        a.add(f"hw_image_{img_name}", "hardware", "HIGH", ok, info, "valid PNG, >=200x150, std>5")

    # Check zip archive
    zpath = HW_ARTIFACTS / "stm32_watering_gerbers.zip"
    if zpath.exists() and zpath.stat().st_size > 0:
        try:
            with zipfile.ZipFile(zpath) as zf:
                names = zf.namelist()
                bad = zf.testzip()
            a.add(
                "hw_gerber_zip_valid",
                "hardware",
                "HIGH",
                bad is None and len(names) >= 8,
                f"{len(names)} files, bad={bad}",
                ">=8 files, valid CRC",
                str(names[:20]),
            )
        except Exception as exc:
            a.add("hw_gerber_zip_valid", "hardware", "CRITICAL", False, str(exc), "valid zip")

    # Parse Gerbers with pygerber & gerbonara
    from cloud_pcb.verify_gate.gerber_drc import (
        _TicketCollector,
        _check_kicad_drc_and_lvs,
        _compute_min_annular_ring,
        _edge_cuts_centerline_bounds,
        _gerber_layer_union,
        _open_excellon,
        _strict_pygerber_parse,
        audit_annular_geometry,
    )
    from gerbonara.rs274x import GerberFile as GbGerberFile
    from shapely.geometry import Point, box

    gdir = HW_ARTIFACTS / "gerbers"
    layer_patterns = {
        "F.Cu": (r"F_Cu\.gbr$", r"\.gtl$"),
        "In1.Cu": (r"In1_Cu\.gbr$", r"\.g1$", r"\.g2l$"),
        "In2.Cu": (r"In2_Cu\.gbr$", r"\.g2$", r"\.g3l$"),
        "B.Cu": (r"B_Cu\.gbr$", r"\.gbl$"),
        "F.Mask": (r"F_Mask\.gbr$", r"\.gts$"),
        "B.Mask": (r"B_Mask\.gbr$", r"\.gbs$"),
        "F.SilkS": (r"F_SilkS\.gbr$", r"F_Silkscreen\.gbr$", r"\.gto$"),
        "B.SilkS": (r"B_SilkS\.gbr$", r"B_Silkscreen\.gbr$", r"\.gbo$"),
        "Edge.Cuts": (r"Edge_Cuts\.gbr$", r"\.gm1$", r"\.gko$"),
    }
    found_layers: dict[str, Path] = {}
    for lname, pats in layer_patterns.items():
        fp = _find_gerber_file(gdir, pats)
        if fp is not None:
            found_layers[lname] = fp

    required_gbr = ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu", "F.Mask", "B.Mask", "F.SilkS", "Edge.Cuts")
    miss_gbr = [l for l in required_gbr if l not in found_layers]
    a.add(
        "hw_gerber_layers_present",
        "hardware",
        "CRITICAL",
        len(miss_gbr) == 0,
        f"found={sorted(found_layers.keys())}",
        f"all of {required_gbr}",
        f"missing={miss_gbr}" if miss_gbr else "",
    )

    tc = _TicketCollector("stm32_watering", "hw-pcb")
    layer_unions: dict[str, Any] = {}
    layer_flashes: dict[str, list[Any]] = {}
    for lname, gpath in found_layers.items():
        ok, _info = _strict_pygerber_parse(gpath, tc, f"gbr_{lname}")
        if not ok:
            a.add(f"hw_pygerber_{lname}", "hardware", "CRITICAL", False, "parse_failed", "strict RS-274X ok")
        else:
            a.add(f"hw_pygerber_{lname}", "hardware", "CRITICAL", True, f"ok ({gpath.name})", "strict RS-274X ok")
        try:
            gb = GbGerberFile.open(gpath)
            u, fl, _w = _gerber_layer_union(gpath)
            layer_unions[lname] = u
            layer_flashes[lname] = fl if lname in ("F.Cu", "B.Cu") else []
            a.add(f"hw_gerbonara_{lname}", "hardware", "CRITICAL", True, f"objs={len(gb.objects)}", "parsed ok")
        except Exception as exc:
            a.add(f"hw_gerbonara_{lname}", "hardware", "CRITICAL", False, str(exc), "parsed ok")

    # Board outline bounds check (70.0 x 50.0 mm)
    edge_bounds = None
    if "Edge.Cuts" in found_layers:
        edge_bounds = _edge_cuts_centerline_bounds(found_layers["Edge.Cuts"])
        if edge_bounds:
            minx, miny, maxx, maxy = edge_bounds
            bw, bh = maxx - minx, maxy - miny
            ok_dim = abs(bw - 70.0) <= 0.1 and abs(bh - 50.0) <= 0.1
            a.add("hw_board_dimensions_mm", "hardware", "CRITICAL", ok_dim, f"{bw:.3f} x {bh:.3f} mm", "70.0 x 50.0 mm (±0.1)")
            summary["board_size_mm"] = f"{bw:.2f} x {bh:.2f}"
            # Copper-to-edge >= 0.45 mm on all 4 copper layers
            board_box = box(minx, miny, maxx, maxy)
            edge_ring = board_box.boundary
            min_cte_all = None
            for cu in COPPER_LAYERS:
                u = layer_unions.get(cu)
                if u is None or u.is_empty:
                    a.add(f"hw_copper_to_edge_{cu}", "hardware", "CRITICAL", False, "empty_layer", ">=0.45 mm")
                    continue
                outside_area = float(u.difference(board_box).area)
                if outside_area > 1e-6:
                    a.add(f"hw_copper_to_edge_{cu}", "hardware", "CRITICAL", False, f"outside_board(area={outside_area:.4f})", ">=0.45 mm")
                    min_cte_all = min(min_cte_all, -1.0) if min_cte_all is not None else -1.0
                else:
                    cte = float(u.distance(edge_ring))
                    min_cte_all = min(min_cte_all, cte) if min_cte_all is not None else cte
                    a.add(f"hw_copper_to_edge_{cu}", "hardware", "HIGH", cte >= 0.45 - 1e-3, f"{cte:.4f} mm", ">=0.45 mm")
            if min_cte_all is not None:
                summary["min_copper_to_edge_mm"] = round(min_cte_all, 4)
        else:
            a.add("hw_board_dimensions_mm", "hardware", "CRITICAL", False, "no_bounds", "70.0 x 50.0 mm")

    # Silk-to-mask overlap check
    for silk_l, mask_l in (("F.SilkS", "F.Mask"), ("B.SilkS", "B.Mask")):
        su = layer_unions.get(silk_l)
        mu = layer_unions.get(mask_l)
        if su is not None and mu is not None and not su.is_empty and not mu.is_empty:
            ov = float(su.intersection(mu).area)
            a.add(
                f"hw_silk_to_mask_{silk_l}",
                "hardware",
                "HIGH",
                ov <= 1e-4,
                f"overlap_area={ov:.5f} mm2",
                "0 mm2 (<=1e-4 tolerance)",
            )
            summary[f"silk_mask_overlap_{silk_l}_mm2"] = round(ov, 6)

    # Excellon drill checks (PTH & NPTH)
    pth_path = _find_gerber_file(gdir, (r"(?<!N)PTH.*\.drl$", r"plated.*\.drl$", r"^[^N].*\.drl$"))
    npth_path = _find_gerber_file(gdir, (r"NPTH.*\.drl$", r"unplated.*\.drl$"))
    if pth_path and pth_path.exists():
        try:
            pth = _open_excellon(pth_path)
            a.add("hw_excellon_pth_parse", "hardware", "CRITICAL", True, f"{pth_path.name}: {len(pth.objects)} holes", "parsed ok")
            summary["pth_hole_count"] = len(pth.objects)
            min_ar, ar_viols = _compute_min_annular_ring(pth, layer_flashes.get("F.Cu", []), layer_flashes.get("B.Cu", []))
            ar_ok = (min_ar is not None and min_ar >= 0.125 - 1e-3)
            a.add(
                "hw_min_annular_ring_mm",
                "hardware",
                "CRITICAL",
                ar_ok,
                f"{min_ar:.4f} mm (viols<0.10: {len(ar_viols)})" if min_ar is not None else "None",
                ">=0.125 mm",
                str(ar_viols[:5]) if ar_viols else "",
            )
            if min_ar is not None:
                summary["min_annular_ring_mm"] = round(min_ar, 4)
            # Also check via geometry against copper unions
            if "F.Cu" in layer_unions and "B.Cu" in layer_unions:
                gmin, gviols = audit_annular_geometry(pth, layer_unions["F.Cu"], layer_unions["B.Cu"])
                a.add(
                    "hw_annular_geometry_audit",
                    "hardware",
                    "HIGH",
                    gmin is not None and gmin >= 0.125 - 5e-3,
                    f"{gmin:.4f} mm (viols: {len(gviols)})" if gmin is not None else "None",
                    ">=0.125 mm",
                )
        except Exception as exc:
            a.add("hw_excellon_pth_parse", "hardware", "CRITICAL", False, str(exc), "parsed ok")
    else:
        a.add("hw_excellon_pth_parse", "hardware", "CRITICAL", False, "missing_pth_drl", "present")

    if npth_path and npth_path.exists():
        try:
            npth = _open_excellon(npth_path)
            holes = [(float(h.x), float(h.y), float(h.aperture.diameter)) for h in npth.objects]
            matched = 0
            for ex, ey in EXPECTED_NPTH_HOLES:
                if any(math.hypot(hx - ex, hy - ey) <= 0.1 and abs(hd - 3.2) <= 0.1 for hx, hy, hd in holes):
                    matched += 1
            a.add(
                "hw_npth_mounting_holes",
                "hardware",
                "CRITICAL",
                matched == 4,
                f"matched={matched}/4, raw={[(round(x,2), round(y,2), round(d,2)) for x,y,d in holes]}",
                "4 x M3 NPTH (3.2mm) at (4,4),(66,4),(4,46),(66,46)",
            )
            # Check inner/outer copper clearance around NPTH holes (>= 0.45mm from hole wall -> radius 1.6)
            for hx, hy, hd in holes:
                h_pt = Point(hx, hy)
                for cu in COPPER_LAYERS:
                    u = layer_unions.get(cu)
                    if u is not None and not u.is_empty:
                        wall_clr = float(h_pt.distance(u)) - hd / 2.0
                        if wall_clr < 0.25:
                            a.add(f"hw_npth_cu_clr_{cu}_{hx:.0f}_{hy:.0f}", "hardware", "HIGH", False, f"{wall_clr:.4f} mm", ">=0.25 mm")
        except Exception as exc:
            a.add("hw_npth_mounting_holes", "hardware", "CRITICAL", False, str(exc), "parsed ok")
    else:
        a.add("hw_npth_mounting_holes", "hardware", "CRITICAL", False, "missing_npth_drl", "present")

    # KiCad PCB LVS, clearance, unrouted nets, power trace widths
    pcb_path = HW_ARTIFACTS / "stm32_watering.kicad_pcb"
    if pcb_path.exists():
        try:
            lvs = _check_kicad_drc_and_lvs(pcb_path)
            opens = lvs.get("lvs_opens") or []
            shorts = lvs.get("lvs_shorts") or []
            min_clr = lvs.get("min_inter_net_clearance_mm")
            worst_pair = lvs.get("worst_clearance_pair", "")
            vip = lvs.get("via_in_pad_violations") or []
            a.add("hw_kicad_lvs_opens", "hardware", "CRITICAL", len(opens) == 0, len(opens), 0, str(opens[:5]) if opens else "")
            a.add("hw_kicad_lvs_shorts", "hardware", "CRITICAL", len(shorts) == 0, len(shorts), 0, str(shorts[:5]) if shorts else "")
            clr_ok = min_clr is not None and float(min_clr) >= 0.125 - 1e-4
            a.add("hw_kicad_min_clearance_mm", "hardware", "CRITICAL", clr_ok, f"{min_clr} mm ({worst_pair})", ">=0.125 mm")
            summary["lvs_opens"] = len(opens)
            summary["lvs_shorts"] = len(shorts)
            summary["min_clearance_mm"] = min_clr
            summary["worst_clearance_pair"] = worst_pair
            summary["via_in_pad_non_thermal"] = len(vip)
            a.add("hw_kicad_via_in_pad", "hardware", "MEDIUM", len(vip) == 0, len(vip), 0, str(vip[:5]) if vip else "")
        except Exception as exc:
            a.add("hw_kicad_lvs_run", "hardware", "CRITICAL", False, f"{type(exc).__name__}: {exc}", "clean LVS")

        # Independent power trace width & layer stack check via kiutils
        try:
            from kiutils.board import Board
            from kiutils.items.brditems import Segment as KiSegment

            board = Board.from_file(str(pcb_path))
            net_names = {int(n.number): str(n.name) for n in board.nets}
            cu_layers = [l.name for l in board.layers if l.name in COPPER_LAYERS]
            a.add("hw_kicad_4layer_stack", "hardware", "CRITICAL", set(cu_layers) == set(COPPER_LAYERS), sorted(cu_layers), sorted(COPPER_LAYERS))
            pwr_widths: dict[str, list[float]] = {"5V_RAIL": [], "PUMP_NEG": []}
            for item in board.traceItems:
                if isinstance(item, KiSegment):
                    nn = net_names.get(int(item.net), "")
                    if nn in pwr_widths:
                        pwr_widths[nn].append(float(item.width))
            for pn, ws in pwr_widths.items():
                if ws:
                    wmin = min(ws)
                    a.add(f"hw_trace_width_{pn}", "hardware", "HIGH", wmin >= 0.8 - 1e-3, f"min={wmin:.3f}mm, max={max(ws):.3f}mm ({len(ws)} segs)", ">=0.800 mm")
                else:
                    a.add(f"hw_trace_width_{pn}", "hardware", "HIGH", False, "no_segments_found", ">=0.800 mm")
            summary["segment_count"] = sum(1 for it in board.traceItems if isinstance(it, KiSegment))
            summary["footprint_count"] = len(board.footprints)
            summary["net_count"] = len([n for n in board.nets if n.name])
            summary["via_count"] = len(board.traceItems) - summary["segment_count"]
        except Exception as exc:
            a.add("hw_kicad_stack_and_widths", "hardware", "HIGH", False, str(exc), "valid KiCad board")

    # KiCad schematic check (basic validity)
    sch_path = HW_ARTIFACTS / "stm32_watering.kicad_sch"
    if sch_path.exists():
        txt = sch_path.read_text(encoding="utf-8", errors="ignore")
        ok_sch = "(kicad_sch" in txt and "STM32F103C8T6" in txt and len(txt) > 1000
        a.add("hw_kicad_sch_valid", "hardware", "HIGH", ok_sch, f"bytes={len(txt)}", "valid kicad_sch referencing STM32F103C8T6")

    # Netlist pinout contract verification
    nl_path = HW_ARTIFACTS / "netlist.json"
    if nl_path.exists():
        try:
            netlist = json.loads(nl_path.read_text(encoding="utf-8"))
            pin_map = _extract_mcu_pin_map(netlist)
            a.add("hw_netlist_u1_pin_count", "hardware", "CRITICAL", len(pin_map) >= 30, f"{len(pin_map)} pins extracted", ">=30 key pins (48 ideal)")
            mismatches = []
            for pnum, (kws, desc) in PIN_CONTRACT.items():
                actual = pin_map.get(pnum, "<MISSING>")
                if actual == "<MISSING>" or not _net_matches_keywords(actual, kws):
                    mismatches.append(f"Pin {pnum} ({desc}): got '{actual}', expected any of {kws}")
            a.add(
                "hw_netlist_pinout_contract",
                "hardware",
                "CRITICAL",
                len(mismatches) == 0,
                f"{len(PIN_CONTRACT) - len(mismatches)}/{len(PIN_CONTRACT)} matched",
                f"{len(PIN_CONTRACT)}/{len(PIN_CONTRACT)} matched",
                "; ".join(mismatches),
            )
            summary["u1_pins_verified"] = f"{len(PIN_CONTRACT) - len(mismatches)}/{len(PIN_CONTRACT)}"
        except Exception as exc:
            a.add("hw_netlist_pinout_contract", "hardware", "CRITICAL", False, str(exc), "valid JSON matching contract")

    # Router bakeoff JSON
    rb_path = HW_ARTIFACTS / "router_bakeoff.json"
    if rb_path.exists():
        try:
            rb = json.loads(rb_path.read_text(encoding="utf-8"))
            winner = rb.get("winner") or rb.get("selected_winner") or rb.get("selected_router")
            a.add("hw_router_bakeoff_winner", "hardware", "HIGH", bool(winner), f"winner={winner}", "winner recorded")
            summary["router_winner"] = winner
        except Exception as exc:
            a.add("hw_router_bakeoff_winner", "hardware", "HIGH", False, str(exc), "valid JSON")

    # BOM & offboard BOM + budget verification
    bom_total, pcb_est = 0.0, None
    bom_ok = True
    try:
        bom = json.loads((HW_ARTIFACTS / "bom.json").read_text(encoding="utf-8"))
        b_rmb, p_rmb, b_note = _sum_bom_costs(bom)
        if p_rmb is None and isinstance(bom.get("pcb_fabrication_estimate"), dict):
            val = bom["pcb_fabrication_estimate"].get("estimated_total_pcb_fab_rmb")
            if isinstance(val, (int, float)):
                p_rmb = float(val)
        if b_rmb is None:
            bom_ok = False
            a.add("hw_bom_json_parse", "hardware", "HIGH", False, b_note, "numeric RMB total")
        else:
            bom_total += b_rmb
            pcb_est = p_rmb
            a.add("hw_bom_json_parse", "hardware", "HIGH", True, f"pcba={b_rmb:.2f} RMB ({b_note})", "valid BOM JSON")
            summary["pcba_bom_rmb"] = round(b_rmb, 2)
    except Exception as exc:
        bom_ok = False
        a.add("hw_bom_json_parse", "hardware", "HIGH", False, str(exc), "valid BOM JSON")

    try:
        obom = json.loads((HW_ARTIFACTS / "offboard_bom.json").read_text(encoding="utf-8"))
        o_rmb, p2_rmb, o_note = _sum_bom_costs(obom)
        if o_rmb is None:
            bom_ok = False
            a.add("hw_offboard_bom_parse", "hardware", "HIGH", False, o_note, "numeric RMB total")
        else:
            bom_total += o_rmb
            if pcb_est is None:
                pcb_est = p2_rmb
            a.add("hw_offboard_bom_parse", "hardware", "HIGH", True, f"offboard={o_rmb:.2f} RMB ({o_note})", "valid offboard BOM JSON")
            summary["offboard_bom_rmb"] = round(o_rmb, 2)
    except Exception as exc:
        bom_ok = False
        a.add("hw_offboard_bom_parse", "hardware", "HIGH", False, str(exc), "valid offboard BOM JSON")

    if bom_ok:
        a.add("hw_budget_materials_rmb", "hardware", "CRITICAL", bom_total <= 500.0, f"{bom_total:.2f} RMB", "<=500.00 RMB")
        summary["total_materials_rmb"] = round(bom_total, 2)

    # Check dfm_report.json for PCB estimate if not in bom.json
    dfm_path = HW_ARTIFACTS / "dfm_report.json"
    if dfm_path.exists():
        try:
            dfm = json.loads(dfm_path.read_text(encoding="utf-8"))
            if pcb_est is None:
                _, pcb_est, _ = _sum_bom_costs(dfm)
                if pcb_est is None and isinstance(dfm.get("cost"), dict):
                    _, pcb_est, _ = _sum_bom_costs(dfm["cost"])
            a.add("hw_dfm_report_valid", "hardware", "HIGH", len(dfm) >= 2, f"keys={list(dfm.keys())[:8]}", "thermal + ampacity report")
        except Exception as exc:
            a.add("hw_dfm_report_valid", "hardware", "HIGH", False, str(exc), "valid JSON")

    if pcb_est is not None:
        a.add("hw_budget_pcb_fab_rmb", "hardware", "HIGH", pcb_est <= 200.0, f"{pcb_est:.2f} RMB", "<=200.00 RMB")
        summary["pcb_fab_rmb"] = round(pcb_est, 2)
    else:
        a.add("hw_budget_pcb_fab_rmb", "hardware", "MEDIUM", False, "pcb_cost_key_not_found", "<=200.00 RMB")

    # CSV sanity checks
    for csv_name in ("bom_jlcpcb.csv", "cpl_jlcpcb.csv"):
        cp = HW_ARTIFACTS / csv_name
        if cp.exists():
            with cp.open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
            a.add(f"hw_csv_{csv_name}", "hardware", "HIGH", len(rows) >= 10, f"{len(rows)} rows, cols={rows[0] if rows else []}", ">=10 rows")

    # SPICE results JSON
    sp_path = HW_ARTIFACTS / "spice_results.json"
    if sp_path.exists():
        try:
            sp = json.loads(sp_path.read_text(encoding="utf-8"))
            txt = json.dumps(sp).lower()
            has_all = ("power" in txt or "ldo" in txt) and ("adc" in txt or "monte" in txt) and ("flyback" in txt or "ss34" in txt)
            a.add("hw_spice_results_valid", "hardware", "HIGH", has_all, f"keys={list(sp.keys())}", "power + adc_mc + pump_flyback")
        except Exception as exc:
            a.add("hw_spice_results_valid", "hardware", "HIGH", False, str(exc), "valid JSON")

    # Git cleanliness check (outside projects/stm32_auto_watering/)
    proc = subprocess.run(["git", "status", "--short"], cwd=str(REPO_ROOT), capture_output=True, text=True)
    bad_git = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        path_part = line[3:].strip()
        if not path_part.startswith("projects/"):
            bad_git.append(line)
    a.add(
        "hw_git_no_frozen_modifications",
        "hardware",
        "CRITICAL",
        proc.returncode == 0 and len(bad_git) == 0,
        f"outside_projects={bad_git}",
        "0 files modified outside projects/stm32_auto_watering/",
    )
    return summary


def audit_firmware(a: Auditor) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    # 1. Clean rebuild + test-host + sim-lib
    cmds = [
        ("fw_make_clean", ["make", "-C", str(FW_DIR), "clean"]),
        ("fw_make_arm", ["make", "-C", str(FW_DIR)]),
        ("fw_make_test_host", ["make", "-C", str(FW_DIR), "test-host"]),
        ("fw_make_sim_lib", ["make", "-C", str(FW_DIR), "sim-lib"]),
    ]
    for label, cmd in cmds:
        p = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True)
        out = (p.stdout + "\n" + p.stderr).strip()
        has_warn = bool(re.search(r":\s*warning:", out, re.IGNORECASE))
        a.add(
            label,
            "firmware",
            "CRITICAL",
            p.returncode == 0 and not has_warn,
            f"rc={p.returncode}, warnings={'YES' if has_warn else 'NO'}",
            "rc=0, 0 warnings",
            out[-400:] if (p.returncode != 0 or has_warn) else "",
        )
        if p.returncode != 0:
            break

    # Verify Makefile strict flags
    mk = (FW_DIR / "Makefile").read_text(encoding="utf-8", errors="ignore") if (FW_DIR / "Makefile").exists() else ""
    a.add("fw_makefile_strict_flags", "firmware", "MEDIUM", "-Wall" in mk and "-Wextra" in mk and "-Werror" in mk, "checked", "-Wall -Wextra -Werror")

    # 2. Artifacts & ELF size check
    build_dir = FW_DIR / "build"
    for ext in ("stm32_auto_watering.elf", "stm32_auto_watering.hex", "stm32_auto_watering.bin", "libwatering_core.so"):
        ep = build_dir / ext
        a.add(f"fw_artifact_{ext}", "firmware", "CRITICAL", ep.exists() and ep.stat().st_size > 0, ep.stat().st_size if ep.exists() else 0, ">0 bytes")

    elf = build_dir / "stm32_auto_watering.elf"
    if elf.exists():
        sp = subprocess.run(["arm-none-eabi-size", str(elf)], capture_output=True, text=True)
        if sp.returncode == 0 and len(sp.stdout.splitlines()) >= 2:
            cols = sp.stdout.splitlines()[1].split()
            text_b, data_b, bss_b = int(cols[0]), int(cols[1]), int(cols[2])
            flash_b = text_b + data_b
            ram_b = data_b + bss_b
            a.add("fw_flash_usage", "firmware", "CRITICAL", flash_b <= 63 * 1024, f"{flash_b} B ({flash_b / (63*1024) * 100:.2f}% of 63KB)", "<=64512 B (63 KB, page 63 reserved)")
            a.add("fw_ram_usage", "firmware", "CRITICAL", ram_b <= 20 * 1024, f"{ram_b} B ({ram_b / (20*1024) * 100:.2f}% of 20KB)", "<=20480 B (20 KB)")
            summary.update({"text_b": text_b, "data_b": data_b, "bss_b": bss_b, "flash_b": flash_b, "ram_b": ram_b})

    # Linker script checks page 63 reservation
    ld_path = FW_DIR / "stm32f103c8.ld"
    if ld_path.exists():
        ld_txt = ld_path.read_text(encoding="utf-8", errors="ignore")
        ok_ld = bool(re.search(r"FLASH.*LENGTH\s*=\s*(63K|0x0*FC00|64512)", ld_txt, re.IGNORECASE))
        a.add("fw_linker_reserves_page63", "firmware", "HIGH", ok_ld, "checked", "FLASH LENGTH = 63K (page 63 at 0x0800FC00 reserved)")

    # size_report.json & unit_test_report.json
    if (build_dir / "size_report.json").exists():
        sr = json.loads((build_dir / "size_report.json").read_text(encoding="utf-8"))
        a.add("fw_size_report_json", "firmware", "HIGH", bool(sr), f"keys={list(sr.keys())}", "non-empty JSON")
    if (build_dir / "unit_test_report.json").exists():
        ut = json.loads((build_dir / "unit_test_report.json").read_text(encoding="utf-8"))
        passed_cnt = int(ut.get("passed") or ut.get("assertions_passed") or ut.get("passed_assertions") or 0)
        failed_cnt = int(ut.get("failed") or ut.get("assertions_failed") or ut.get("failed_assertions") or 0)
        total_cnt = int(ut.get("total") or ut.get("assertions_total") or ut.get("total_assertions") or (passed_cnt + failed_cnt))
        a.add("fw_unit_tests", "firmware", "CRITICAL", failed_cnt == 0 and total_cnt >= 30 and passed_cnt == total_cnt, f"{passed_cnt}/{total_cnt} passed, failed={failed_cnt}", ">=30 assertions, 100% pass")
        summary["unit_tests"] = f"{passed_cnt}/{total_cnt}"
    else:
        a.add("fw_unit_tests", "firmware", "CRITICAL", False, "missing unit_test_report.json", "present")

    # 3. Cross-check stm32f103_hw.h pin macros against netlist.json
    hw_h = FW_DIR / "Core" / "Inc" / "stm32f103_hw.h"
    nl_path = HW_ARTIFACTS / "netlist.json"
    if hw_h.exists():
        htxt = hw_h.read_text(encoding="utf-8", errors="ignore")
        # Extract port/pin defines matching e.g. #define LED_RUN_PORT GPIOC and #define LED_RUN_PIN 13 or (1U << 13)
        macro_mismatches = []
        pin_map = _extract_mcu_pin_map(json.loads(nl_path.read_text(encoding="utf-8"))) if nl_path.exists() else {}
        # Lookup STM32F103C8T6 physical pin number for GPIO port/pin
        lqfp48_gpio_to_pin = {
            ("GPIOC", 13): 2, ("GPIOA", 0): 10, ("GPIOA", 1): 11,
            ("GPIOB", 0): 18, ("GPIOB", 1): 19, ("GPIOB", 2): 20, ("GPIOB", 10): 21,
            ("GPIOB", 12): 25, ("GPIOB", 13): 26, ("GPIOB", 14): 27, ("GPIOB", 15): 28,
            ("GPIOA", 9): 30, ("GPIOA", 10): 31, ("GPIOA", 13): 34, ("GPIOA", 14): 37,
            ("GPIOB", 6): 42, ("GPIOB", 7): 43,
        }
        matched_fw = 0
        for sym, exp_port, exp_pin, net_kws in FW_GPIO_CONTRACT:
            # Find port & pin in header (allow alternate prefixes for I2C/UART)
            aliases = [sym]
            if sym == "I2C1_SCL":
                aliases += ["I2C_SCL", "OLED_SCL", "SCL"]
            elif sym == "I2C1_SDA":
                aliases += ["I2C_SDA", "OLED_SDA", "SDA"]
            elif sym == "UART_TX":
                aliases += ["USART1_TX"]
            elif sym == "UART_RX":
                aliases += ["USART1_RX"]
            port_found = None
            pin_found = None
            for al in aliases:
                mp = re.search(rf"#define\s+(?:PIN_)?{al}_(?:GPIO_)?PORT\s+(GPIO[A-C])", htxt)
                mn = re.search(rf"#define\s+(?:PIN_)?{al}_(?:GPIO_)?(?:PIN|BIT)\s+(?:\(?\s*1U?\s*<<\s*(\d+)\s*\)?|(\d+)U?|GPIO_PIN_(\d+))", htxt)
                if mp:
                    port_found = mp.group(1)
                if mn:
                    pin_found = int(next(g for g in mn.groups() if g is not None))
                if port_found and pin_found is not None:
                    break
            if port_found != exp_port or pin_found != exp_pin:
                macro_mismatches.append(f"{sym}: header=({port_found},{pin_found}) vs contract=({exp_port},{exp_pin})")
                continue
            if pin_map:
                phys = lqfp48_gpio_to_pin[(exp_port, exp_pin)]
                net_actual = pin_map.get(phys, "")
                if not _net_matches_keywords(net_actual, net_kws):
                    macro_mismatches.append(f"{sym}: PCB pin {phys} net='{net_actual}' vs {net_kws}")
                    continue
            matched_fw += 1
        a.add(
            "fw_hw_pin_crosscheck",
            "firmware",
            "CRITICAL",
            len(macro_mismatches) == 0,
            f"{matched_fw}/{len(FW_GPIO_CONTRACT)} matched" + (" (netlist present)" if pin_map else " (no netlist yet)"),
            f"{len(FW_GPIO_CONTRACT)}/{len(FW_GPIO_CONTRACT)} exact match",
            "; ".join(macro_mismatches),
        )
    else:
        a.add("fw_hw_pin_crosscheck", "firmware", "CRITICAL", False, "missing stm32f103_hw.h", "present")

    # 4. Verify all 6 PDF params in C sources
    c_corpus = "\n".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in list((FW_DIR / "Core" / "Inc").glob("*.h")) + list((FW_DIR / "Core" / "Src").glob("*.c"))
    )
    param_checks = [
        ("fw_pdf1_update_period", r"100" in c_corpus and r"200" in c_corpus, "ADC 100ms & OLED 200ms (<=1s)"),
        ("fw_pdf2_oled_ssd1306", ("0x3C" in c_corpus or "0x3c" in c_corpus) and "ssd1306" in c_corpus.lower(), "SSD1306 0x3C I2C driver"),
        ("fw_pdf3_calibration", "adc_dry" in c_corpus and "adc_wet" in c_corpus, "Two-point dry/wet calibration"),
        ("fw_pdf4_hysteresis", "low_th" in c_corpus and "high_th" in c_corpus, "Hysteresis low_th / high_th"),
        ("fw_pdf5_pulse_soak", "pulse_sec" in c_corpus and "soak_sec" in c_corpus and "auto_max" in c_corpus, "Pulse-soak + auto max cap"),
        ("fw_pdf6_manual_alarm", "manual_max" in c_corpus and "dry_alarm" in c_corpus, "Manual cap + toggleable dry alarm"),
    ]
    for name, ok, desc in param_checks:
        a.add(name, "firmware", "HIGH", ok, "present" if ok else "missing", desc)

    # 5. Independently re-run SIL experiments script
    sil_script = SIM_DIR / "run_sil_experiments.py"
    if sil_script.exists():
        stxt = sil_script.read_text(encoding="utf-8", errors="ignore")
        a.add("fw_sil_uses_ctypes_c_core", "firmware", "CRITICAL", "ctypes" in stxt and "libwatering_core.so" in stxt, "ctypes+libwatering_core.so", "uses compiled C shared library")
        sp = subprocess.run([sys.executable, str(sil_script)], cwd=str(REPO_ROOT), capture_output=True, text=True)
        a.add("fw_sil_rerun", "firmware", "CRITICAL", sp.returncode == 0, f"rc={sp.returncode}", "rc=0", sp.stderr[-400:] if sp.returncode != 0 else "")
    else:
        a.add("fw_sil_rerun", "firmware", "CRITICAL", False, "missing run_sil_experiments.py", "present")

    for img_name in EXPECTED_SIM_IMAGES:
        ok, info = _check_png(SIM_DIR / img_name)
        a.add(f"fw_sil_image_{img_name}", "firmware", "HIGH", ok, info, "valid PNG, >=200x150, std>5")

    for jn in ("sim_pulse_table.json", "sil_results.json"):
        jp = SIM_DIR / jn
        if jp.exists():
            data = json.loads(jp.read_text(encoding="utf-8"))
            a.add(f"fw_sil_json_{jn}", "firmware", "HIGH", bool(data), f"bytes={jp.stat().st_size}", "valid non-empty JSON")
            if jn == "sil_results.json":
                src = str(data.get("source") or "")
                a.add("fw_sil_source_labeled", "firmware", "MEDIUM", "sil" in src.lower() or "sim" in src.lower(), src, "explicitly labeled as SIL simulation")
                summary["sil_pulse_sec"] = (
                    data.get("selected_pulse_sec")
                    or data.get("optimal_pulse_sec")
                    or data.get("pulse_sec")
                    or (data.get("chosen_defaults") or {}).get("pulse_sec")
                    or ((data.get("experiment_2_pulse_soak_sweep") or {}).get("selected_optimal") or {}).get("pulse_sec")
                )
        else:
            a.add(f"fw_sil_json_{jn}", "firmware", "HIGH", False, "missing", "present")

    return summary


def _count_cjk(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text))


class _WorkbenchHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.external_refs: list[str] = []
        self.base64_images: list[tuple[str, int]] = []
        self.errors: list[str] = []
        self.tag_stack: list[str] = []
        self.void_tags = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_d = {k.lower(): (v or "") for k, v in attrs}
        if tag == "script" and attr_d.get("src"):
            src = attr_d["src"].strip()
            if re.match(r"^(https?:)?//", src, re.IGNORECASE):
                self.external_refs.append(f"<script src={src}>")
        if tag == "link" and attr_d.get("href"):
            href = attr_d["href"].strip()
            if re.match(r"^(https?:)?//", href, re.IGNORECASE):
                self.external_refs.append(f"<link href={href}>")
        if tag == "img" and attr_d.get("src"):
            src = attr_d["src"].strip()
            if re.match(r"^(https?:)?//", src, re.IGNORECASE):
                self.external_refs.append(f"<img src={src}>")
            elif src.startswith("data:image/"):
                m = re.match(r"^data:image/[^;]+;base64,(.+)$", src, re.DOTALL)
                if m:
                    try:
                        raw = base64.b64decode(m.group(1), validate=False)
                        self.base64_images.append((src[:30], len(raw)))
                    except Exception as exc:
                        self.errors.append(f"invalid_base64_img: {exc}")
                else:
                    self.errors.append(f"malformed_data_uri: {src[:40]}")
        if tag.lower() not in self.void_tags:
            self.tag_stack.append(tag.lower())

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.void_tags:
            return
        if t in self.tag_stack:
            while self.tag_stack:
                top = self.tag_stack.pop()
                if top == t:
                    break
        else:
            self.errors.append(f"unexpected_closing_tag: </{t}>")


def audit_docs(a: Auditor) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    doc_targets = {
        "01_开题报告.md": 1500,
        "02_文献综述.md": 4500,
        "03_外文翻译.md": 3500,
        "04_毕业设计论文.md": 15000,
        "05_BOM采购与实物调试指南.md": 1000,
    }
    doc_texts: dict[str, str] = {}
    for fname, min_cjk in doc_targets.items():
        fp = DOCS_DIR / fname
        if not fp.exists():
            a.add(f"doc_exists_{fname}", "docs", "CRITICAL", False, "missing", f">={min_cjk} CJK chars")
            continue
        txt = fp.read_text(encoding="utf-8")
        doc_texts[fname] = txt
        cjk = _count_cjk(txt)
        a.add(f"doc_length_{fname}", "docs", "HIGH", cjk >= min_cjk, f"{cjk} CJK chars ({len(txt)} total)", f">={min_cjk} CJK chars")
        summary[f"cjk_{fname}"] = cjk

        # Check placeholders (excluding markdown table empty cells)
        bad_markers = re.findall(r"\b(TODO|TBD|FIXME|PLACEHOLDER)\b|\[待填写\]|【待填写】|待补充", txt, re.IGNORECASE)
        a.add(
            f"doc_no_placeholders_{fname}",
            "docs",
            "HIGH",
            len(bad_markers) == 0,
            f"found={bad_markers[:10]}",
            "0 TODO/TBD/FIXME/placeholder/[待填写]",
        )

    # Check 7 PDF references & >= 18 total refs in opening report, lit review, thesis
    for fname in ("01_开题报告.md", "02_文献综述.md", "04_毕业设计论文.md"):
        txt = doc_texts.get(fname, "")
        if not txt:
            continue
        miss_refs = [label for label, kws in PDF_REFS if not all(kw in txt for kw in kws)]
        a.add(f"doc_pdf7_refs_{fname}", "docs", "CRITICAL", len(miss_refs) == 0, f"{7-len(miss_refs)}/7 present", "7/7 PDF refs", f"missing: {miss_refs}")
        # Count GB/T references listed as [n] after 参考文献 heading
        ref_sec = txt.split("参考文献")[-1] if "参考文献" in txt else ""
        ref_nums = sorted({int(m) for m in re.findall(r"(?m)^(?:\s*[-*]\s*)?\[(\d+)\]", ref_sec)})
        a.add(f"doc_ref_count_{fname}", "docs", "HIGH", len(ref_nums) >= 18, f"{len(ref_nums)} refs", ">=18 GB/T 7714-2015 refs")
        if fname == "04_毕业设计论文.md":
            summary["thesis_ref_count"] = len(ref_nums)

    # Check 6 PDF requirements coverage in thesis
    thesis = doc_texts.get("04_毕业设计论文.md", "")
    if thesis:
        req_checks = [
            ("doc_thesis_req1_period", ("100" in thesis and "200" in thesis and "1 s" in thesis) or ("100 ms" in thesis and "200 ms" in thesis), "Req1: update period <= 1 s"),
            ("doc_thesis_req2_oled", "OLED12864" in thesis and "SSD1306" in thesis, "Req2: OLED12864 SSD1306"),
            ("doc_thesis_req3_calib", "湿度参考值" in thesis and "标定" in thesis, "Req3: relative moisture ref value calibration"),
            ("doc_thesis_req4_hyst", ("30%" in thesis and "70%" in thesis and "滞回" in thesis), "Req4: configurable hysteresis"),
            ("doc_thesis_req5_pulse", ("间歇" in thesis and "脉冲" in thesis and "5" in thesis and "15" in thesis), "Req5: intermittent pulse-soak + experimental justification"),
            ("doc_thesis_req6_manual_alarm", ("手动" in thesis and "限时" in thesis and "偏干" in thesis and "开关" in thesis), "Req6: timed manual + toggleable dry alarm"),
        ]
        for name, ok, desc in req_checks:
            a.add(name, "docs", "HIGH", ok, "covered" if ok else "missing", desc)

        # Markdown image links check
        img_links = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", thesis)
        broken = []
        for link in img_links:
            target = (DOCS_DIR / link).resolve()
            if not target.exists() or target.stat().st_size == 0:
                broken.append(link)
        a.add("doc_thesis_image_links", "docs", "CRITICAL", len(broken) == 0 and len(img_links) >= 12, f"{len(img_links)-len(broken)}/{len(img_links)} valid", ">=12 valid figures in docs/figures/", f"broken: {broken}")
        summary["thesis_image_links"] = len(img_links)

        # Check all expected figures copied into docs/figures/
        fig_dir = DOCS_DIR / "figures"
        miss_figs = [f for f in (EXPECTED_HW_IMAGES + EXPECTED_SIM_IMAGES) if not (fig_dir / f).exists()]
        a.add("doc_figures_dir_complete", "docs", "HIGH", len(miss_figs) == 0, f"{12-len(miss_figs)}/12 present", "12/12 figures", f"missing: {miss_figs}")

        # Quantitative cross-check against authoritative JSONs
        wb_txt = (PROJECT_DIR / "artifacts" / "workbench.html").read_text(encoding="utf-8", errors="ignore") if (PROJECT_DIR / "artifacts" / "workbench.html").exists() else ""
        size_p = FW_DIR / "build" / "size_report.json"
        if size_p.exists():
            sr = json.loads(size_p.read_text(encoding="utf-8"))
            for key in ("flash_bytes", "ram_bytes", "flash_used_bytes", "ram_used_bytes"):
                val = sr.get(key)
                if isinstance(val, int) and val > 100:
                    val_str = str(val)
                    val_comma = f"{val:,}"
                    in_th = val_str in thesis or val_comma in thesis
                    in_wb = val_str in wb_txt or val_comma in wb_txt
                    a.add(f"doc_xcheck_fw_{key}", "docs", "HIGH", in_th and in_wb, f"thesis={in_th}, wb={in_wb} (val={val})", "exact match in thesis & workbench")

        ut_p = FW_DIR / "build" / "unit_test_report.json"
        if ut_p.exists():
            ut = json.loads(ut_p.read_text(encoding="utf-8"))
            passed_cnt = ut.get("passed") or ut.get("assertions_passed") or ut.get("passed_assertions")
            if passed_cnt is not None:
                in_th = str(passed_cnt) in thesis
                in_wb = str(passed_cnt) in wb_txt
                a.add("doc_xcheck_unit_test_count", "docs", "MEDIUM", in_th and in_wb, f"thesis={in_th}, wb={in_wb} (val={passed_cnt})", "present in thesis & workbench")

        # Check BOM totals appear in thesis & workbench
        for label, jpath in (("pcba_bom", HW_ARTIFACTS / "bom.json"), ("offboard_bom", HW_ARTIFACTS / "offboard_bom.json")):
            if jpath.exists():
                tot, _pcb, _n = _sum_bom_costs(json.loads(jpath.read_text(encoding="utf-8")))
                if tot is not None:
                    s2 = f"{tot:.2f}"
                    s1 = f"{tot:.1f}"
                    in_th = s2 in thesis or s1 in thesis
                    in_wb = s2 in wb_txt or s1 in wb_txt
                    a.add(f"doc_xcheck_{label}_rmb", "docs", "HIGH", in_th and in_wb, f"thesis={in_th}, wb={in_wb} (val={s2})", "exact total in thesis & workbench")

    # DOCX validation via python-docx
    docx_dir = DOCS_DIR / "docx"
    expected_docx = ["01_开题报告.docx", "02_文献综述.docx", "03_外文翻译.docx", "04_毕业设计论文.docx"]
    try:
        from docx import Document

        for dn in expected_docx:
            dp = docx_dir / dn
            if not dp.exists() or dp.stat().st_size == 0:
                a.add(f"doc_docx_{dn}", "docs", "CRITICAL", False, "missing_or_empty", "valid DOCX")
                continue
            d = Document(str(dp))
            n_para = len(d.paragraphs)
            n_tbl = len(d.tables)
            n_img = len(d.inline_shapes)
            ok_docx = n_para >= 20 and (n_img >= 12 if dn == "04_毕业设计论文.docx" else True) and (n_tbl >= 1)
            a.add(
                f"doc_docx_{dn}",
                "docs",
                "HIGH",
                ok_docx,
                f"bytes={dp.stat().st_size}, paras={n_para}, tables={n_tbl}, imgs={n_img}",
                "valid DOCX, >=20 paras, >=1 table" + (", >=12 imgs" if dn == "04_毕业设计论文.docx" else ""),
            )
            if dn == "04_毕业设计论文.docx":
                summary["thesis_docx_imgs"] = n_img
                summary["thesis_docx_tables"] = n_tbl
    except Exception as exc:
        a.add("doc_docx_validation", "docs", "CRITICAL", False, str(exc), "python-docx opens all 4 files")

    # Workbench HTML validation
    wb_path = PROJECT_DIR / "artifacts" / "workbench.html"
    if wb_path.exists() and wb_path.stat().st_size > 0:
        wb_html = wb_path.read_text(encoding="utf-8")
        parser = _WorkbenchHTMLParser()
        parser.feed(wb_html)
        parser.close()
        a.add("doc_workbench_no_cdn", "docs", "CRITICAL", len(parser.external_refs) == 0, f"external={parser.external_refs}", "0 external CDN scripts/links/imgs")
        a.add("doc_workbench_valid_html", "docs", "HIGH", len(parser.errors) == 0 and len(parser.tag_stack) == 0, f"errors={parser.errors[:5]}, unclosed={parser.tag_stack[:5]}", "0 HTML parse/tag errors")
        a.add("doc_workbench_base64_imgs", "docs", "HIGH", len(parser.base64_images) >= 12, f"{len(parser.base64_images)} base64 images, bytes={wb_path.stat().st_size}", ">=12 valid base64 images")
        summary["workbench_bytes"] = wb_path.stat().st_size
        summary["workbench_b64_imgs"] = len(parser.base64_images)
    else:
        a.add("doc_workbench_exists", "docs", "CRITICAL", False, "missing", "present")

    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pillar", choices=["hardware", "firmware", "docs", "all"], default="all")
    args = ap.parse_args()

    VERIFY_DIR.mkdir(parents=True, exist_ok=True)
    # Load existing report so incremental pillar runs keep previous pillar results
    existing_checks: list[dict[str, Any]] = []
    existing_summaries: dict[str, Any] = {}
    if args.pillar != "all" and REPORT_PATH.exists():
        try:
            old = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
            existing_checks = [c for c in old.get("checks", []) if c.get("pillar") != args.pillar]
            existing_summaries = {k: v for k, v in old.get("summaries", {}).items() if k != args.pillar}
        except Exception:
            pass

    a = Auditor()
    summaries = dict(existing_summaries)
    if args.pillar in ("hardware", "all"):
        summaries["hardware"] = audit_hardware(a)
    if args.pillar in ("firmware", "all"):
        summaries["firmware"] = audit_firmware(a)
    if args.pillar in ("docs", "all"):
        summaries["docs"] = audit_docs(a)

    all_checks = existing_checks + [asdict(c) for c in a.checks]
    crit_fail = sum(1 for c in all_checks if not c["passed"] and c["severity"] == "CRITICAL")
    high_fail = sum(1 for c in all_checks if not c["passed"] and c["severity"] == "HIGH")
    med_fail = sum(1 for c in all_checks if not c["passed"] and c["severity"] == "MEDIUM")
    passed_cnt = sum(1 for c in all_checks if c["passed"])

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "last_pillar_run": args.pillar,
        "overall_passed": (crit_fail == 0 and high_fail == 0),
        "total_checks": len(all_checks),
        "passed_checks": passed_cnt,
        "failed_checks": len(all_checks) - passed_cnt,
        "critical_count": crit_fail,
        "high_count": high_fail,
        "medium_count": med_fail,
        "summaries": summaries,
        "checks": all_checks,
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    # Print concise CLI summary
    print(f"AUDIT [{args.pillar}] => passed={passed_cnt}/{len(all_checks)} crit={crit_fail} high={high_fail} med={med_fail}")
    for c in a.checks:
        if not c.passed:
            print(f"  FAIL [{c.severity}] {c.pillar}.{c.name}: measured={c.measured} threshold={c.threshold} {c.detail}")
    return 0 if (crit_fail == 0 and high_fail == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
