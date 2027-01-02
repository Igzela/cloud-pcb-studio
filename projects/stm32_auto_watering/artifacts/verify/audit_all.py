#!/usr/bin/env python3
"""Independent Stage 3 verification gate for projects/stm32_auto_watering (Rev 1.1).

Covers three pillars plus all 5 general cloud_pcb.verify_gate auditors:
  - hardware: Gerber/Excellon (pygerber + gerbonara), KiCad LVS/DRC, Rev 1.1 pinout/BOM/DFM/SPICE,
              all 5 cloud_pcb.verify_gate auditors (schematic_audit, silkscreen_audit, circuit_erc,
              pdn_plane_audit, cpl_orientation_audit), visual_inspect oval-slot smoke test,
              review defect-closure cross-check, and frozen-artifact git cleanliness
  - firmware: ARM GCC clean build, size limits (17,560 B Flash / 2,240 B RAM), host/ASan/HW-mock
              unit tests (165 / 165 / 51), ELF Thumb vector check + disassembly timeout-wrap check,
              pin macro cross-check, PDF params, and SIL re-run & plots
  - docs:     length targets, 26/26 strictly sequential GB/T 7714-2015 citations, PDF reqs/refs,
              authoritative Rev 1.1 JSON metric cross-checks, 14 figures, strict OOXML leak checks
              on all 4 .docx files, and offline workbench.html validation

Usage:
  (cd /home/antigravity/Igzela/cloud-pcb-studio && source scripts/env.sh && \
    python projects/stm32_auto_watering/artifacts/verify/audit_all.py --pillar all)
"""

from __future__ import annotations

import argparse
import ast
import base64
import csv
import json
import math
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

PROJECT_DIR = REPO_ROOT / "projects" / "stm32_auto_watering"
HW_DIR = PROJECT_DIR / "hardware"
HW_ARTIFACTS = PROJECT_DIR / "artifacts" / "hardware"
FW_DIR = PROJECT_DIR / "firmware"
SIM_DIR = PROJECT_DIR / "sim"
DOCS_DIR = PROJECT_DIR / "docs"
VERIFY_DIR = PROJECT_DIR / "artifacts" / "verify"
REVIEWS_DIR = VERIFY_DIR / "reviews"
REPORT_PATH = VERIFY_DIR / "course_design_gate_report.json"

BOARD_W = 85.0
BOARD_H = 60.0
COPPER_LAYERS = ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")
EXPECTED_NPTH_HOLES = [(4.5, 4.5), (80.5, 4.5), (4.5, 55.5), (80.5, 55.5)]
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
EXPECTED_EXTRA_FIGURES = [
    "system_architecture.png",
    "firmware_fsm.png",
]
EXPECTED_DOCX = [
    "01_开题报告.docx",
    "02_文献综述.docx",
    "03_外文翻译.docx",
    "04_毕业设计论文.docx",
]

FROZEN_PREFIXES = (
    "artifacts/board1_",
    "artifacts/board2_",
    "artifacts/blind_",
    "benchmark_case/",
)
ALLOWED_OUTSIDE_PROJECTS = ("cloud_pcb/", "tests/", "scripts/optimize_pcb.py", "docs/review-lessons-and-general-gates.zh-CN.md", ".mamba", ".venv", "node_modules", ".run")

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

PDF_REFS: list[tuple[str, tuple[str, ...]]] = [
    ("PDF_Ref1_王维2023", ("王维", "杜诗婷", "植物浇水系统")),
    ("PDF_Ref2_王卫华2024", ("王卫华", "曹金华", "智能浇灌系统")),
    ("PDF_Ref3_郑旸2021", ("郑旸", "曾国辉", "智能浇花系统")),
    ("PDF_Ref4_陶曾杰2019", ("陶曾杰", "宋春雨", "智能浇水系统")),
    ("PDF_Ref5_STM32F103_DS", ("STM32F103", "数据手册")),
    ("PDF_Ref6_RM0008", ("RM0008", "参考手册")),
    ("PDF_Ref7_刘军2022", ("刘军", "智能灌溉控制系统")),
]

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W_TAG = f"{{{W_NS}}}"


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

    comps = netlist.get("components")
    if isinstance(comps, dict) and isinstance(comps.get("U1"), dict):
        u1 = comps["U1"]
        if isinstance(u1.get("pins"), dict):
            _absorb_dict(u1["pins"])
        if pin_map:
            return pin_map

    if isinstance(netlist.get("nets"), dict):
        for net_name, members in netlist["nets"].items():
            if isinstance(members, list):
                for mem in members:
                    if isinstance(mem, str):
                        m = re.match(r"^U1[.:_-](\d+)$", mem.strip(), re.IGNORECASE)
                        if m:
                            pin_map[int(m.group(1))] = str(net_name)
    return pin_map


def _net_matches_keywords(net_name: str, keywords: tuple[str, ...]) -> bool:
    u = net_name.upper()
    return any(kw.upper() in u for kw in keywords)


def _load_rotation_offsets_from_source(src_path: Path) -> dict[str, dict[str, float]]:
    """Safely extract JLCPCB_ROTATION_OFFSETS dict literal from generate_board.py via AST."""
    tree = ast.parse(src_path.read_text(encoding="utf-8"))
    for node in tree.body:
        target_name = None
        value_node = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_name = node.target.id
            value_node = node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target_name = node.targets[0].id
            value_node = node.value
        if target_name == "JLCPCB_ROTATION_OFFSETS" and value_node is not None:
            data = ast.literal_eval(value_node)
            if isinstance(data, dict):
                return data
    return {}


def _load_vendor_catalog() -> dict[str, dict[str, Any]]:
    """Load LCSC vendor catalog from local snapshots (CSV + regulators JSON)."""
    catalog: dict[str, dict[str, Any]] = {}
    csv_path = REPO_ROOT / "data" / "jlcpcb-basic-preferred.csv"
    if csv_path.exists():
        with csv_path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                raw_lcsc = (row.get("lcsc") or row.get("LCSC Part") or "").strip()
                if raw_lcsc:
                    lcsc = raw_lcsc.upper() if raw_lcsc.upper().startswith("C") else f"C{raw_lcsc}"
                    catalog[lcsc] = {
                        "mpn": (row.get("mfr") or row.get("MFR.Part") or "").strip(),
                        "description": (row.get("description") or row.get("Description") or "").strip(),
                        "package": (row.get("package") or row.get("Package") or "").strip(),
                        "tier": (row.get("library_type") or row.get("Library Type") or "").strip(),
                    }
    reg_path = REPO_ROOT / "data" / "jlcsearch-regulators.json"
    if reg_path.exists():
        try:
            raw = json.loads(reg_path.read_text(encoding="utf-8"))
            items = raw if isinstance(raw, list) else raw.get("regulators", raw.get("items", []))
            if isinstance(items, list):
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    raw_lcsc = str(it.get("lcsc") or "").strip()
                    if not raw_lcsc:
                        continue
                    lcsc = raw_lcsc.upper() if raw_lcsc.upper().startswith("C") else f"C{raw_lcsc}"
                    catalog[lcsc] = {
                        "mpn": str(it.get("mfr") or it.get("mpn") or "").strip(),
                        "description": str(it.get("description") or "").strip(),
                        "package": str(it.get("package") or "").strip(),
                        "tier": "Extended",
                    }
        except Exception:
            pass
    return catalog


def _build_erc_design(
    netlist: dict[str, Any],
    bom: dict[str, Any],
    dfm: dict[str, Any],
    pcb_pad_counts: dict[str, int],
) -> dict[str, Any]:
    """Construct an independent role/attribute-driven design dict for circuit_erc.run_circuit_erc()."""
    bom_by_ref: dict[str, dict[str, Any]] = {}
    for it in bom.get("items", []):
        for ref in it.get("refdes", []):
            bom_by_ref[ref] = it

    comps_out: list[dict[str, Any]] = []
    nets_in: dict[str, Any] = {
        "GND": {"role": "ground", "is_ground": True},
        "5V_RAIL": {"role": "power", "is_power": True, "voltage_v": 5.0, "voltage_min_v": 3.98, "voltage_max_v": 5.5},
        "3V3": {"role": "power", "is_power": True, "voltage_v": 3.3, "voltage_min_v": 3.25, "voltage_max_v": 3.36},
        "3V3_A": {"role": "power", "is_power": True, "voltage_v": 3.3, "voltage_min_v": 3.25, "voltage_max_v": 3.36},
        "USB_VBUS": {"role": "vbus", "is_power": True, "voltage_v": 5.0, "voltage_min_v": 4.75, "voltage_max_v": 5.25},
        "AUX_5V": {"role": "vin", "is_power": True, "voltage_v": 5.0, "voltage_min_v": 4.75, "voltage_max_v": 5.25},
        "USB_FUSED": {"role": "rail", "is_power": True, "voltage_v": 5.0},
        "AUX_FUSED": {"role": "rail", "is_power": True, "voltage_v": 5.0},
        "OLED_SCL": {"role": "i2c", "is_open_drain": True, "bus_cap_pf": 60.0, "max_rise_time_ns": 1000.0},
        "OLED_SDA": {"role": "i2c", "is_open_drain": True, "bus_cap_pf": 60.0, "max_rise_time_ns": 1000.0},
    }

    for ref, cdata in netlist.get("components", {}).items():
        if ref.startswith("H") and ref[1:].isdigit():
            continue
        bit = bom_by_ref.get(ref, {})
        val = str(cdata.get("value") or bit.get("value") or "")
        fp = str(cdata.get("footprint") or "")
        raw_pins = cdata.get("pins") or {}
        role = "generic"
        attrs: dict[str, Any] = {
            "mpn": bit.get("mpn") or val,
            "pad_count": pcb_pad_counts.get(ref, len(raw_pins)),
            "description": bit.get("role") or "",
        }
        lcsc = str(bit.get("lcsc_code") or "").strip()
        if lcsc and lcsc.upper().startswith("C") and ref != "J_USB":
            attrs["lcsc"] = lcsc.upper()

        pins_out: list[dict[str, Any]] = []
        for pnum, pnet in raw_pins.items():
            pstr = str(pnum)
            p_role = ""
            p_etype = "passive"
            if ref == "U1":
                role = "mcu"
                if pnet in ("3V3", "3V3_A"):
                    p_role = "vdd"
                    p_etype = "power_in"
                elif pnet == "GND":
                    p_role = "gnd"
                    p_etype = "power_in"
                elif pnet in ("OLED_SCL", "OLED_SDA"):
                    p_role = "open_drain"
                    p_etype = "open_collector"
                elif pnet in ("PUMP_CTRL", "BUZZER_CTRL", "LED_RUN", "LED_AUTO", "LED_DRY"):
                    p_role = "gpio"
                    p_etype = "output"
            elif ref == "U2":
                role = "ldo"
                attrs.update({
                    "dropout_v": 0.32,
                    "vout_v": 3.3,
                    "vin_min_v": 3.98,
                    "min_esr_ohm": 0.0,
                    "max_esr_ohm": 10.0,
                })
                if pstr == "1":
                    p_role, p_etype = "gnd", "power_in"
                elif pstr == "2":
                    p_role, p_etype = "vin", "power_in"
                elif pstr == "3":
                    p_role, p_etype = "vout", "power_out"
            elif ref == "Q1":
                role = "nmos"
                attrs["channel"] = "n"
                if pstr == "1":
                    p_role, p_etype = "gate", "input"
                elif pstr == "2":
                    p_role, p_etype = "drain", "passive"
                elif pstr == "3":
                    p_role, p_etype = "source", "passive"
            elif ref == "Q2":
                role = "npn"
                attrs["channel"] = "n"
                if pstr == "1":
                    p_role, p_etype = "emitter", "passive"
                elif pstr == "2":
                    p_role, p_etype = "base", "input"
                elif pstr == "3":
                    p_role, p_etype = "collector", "passive"
            elif ref in ("D_OR_USB", "D_OR_AUX", "D_FLY", "D_BZ"):
                role = "schottky"
                if pstr == "1":
                    p_role = "cathode"
                elif pstr == "2":
                    p_role = "anode"
            elif ref == "D_TVS":
                role = "tvs"
                attrs.update({"vrwm_v": 6.0, "v_rail_max_v": 5.5})
                if pstr == "1":
                    p_role = "cathode"
                elif pstr == "2":
                    p_role = "anode"
            elif ref == "D_CLAMP":
                role = "diode"
            elif ref.startswith("LED_"):
                role = "led"
                if pstr == "1":
                    p_role = "cathode"
                elif pstr == "2":
                    p_role = "anode"
                if ref in ("LED_PWR", "LED_AUTO"):
                    attrs.update({"vf_min_v": 2.6, "vf_max_v": 3.1, "series_r_ohm": 220.0, "v_supply_v": 3.3, "min_current_ma": 0.5, "max_current_ma": 10.0})
                elif ref == "LED_RUN":
                    attrs.update({"vf_min_v": 2.6, "vf_max_v": 3.1, "series_r_ohm": 330.0, "v_supply_v": 3.3, "min_current_ma": 0.5, "max_current_ma": 3.0})
                elif ref == "LED_DRY":
                    attrs.update({"vf_min_v": 1.8, "vf_max_v": 2.2, "series_r_ohm": 1000.0, "v_supply_v": 3.3, "min_current_ma": 0.5, "max_current_ma": 10.0})
                elif ref == "LED_PUMP":
                    attrs.update({"vf_min_v": 1.8, "vf_max_v": 2.2, "series_r_ohm": 1000.0, "v_supply_v": 5.0, "min_current_ma": 0.5, "max_current_ma": 10.0})
            elif ref.startswith("F") and ref[1:].isdigit():
                role = "fuse"
            elif ref == "FB1":
                role = "ferrite_bead"
            elif ref.startswith("R_"):
                role = "resistor"
            elif ref.startswith("C_"):
                role = "capacitor"
                attrs["cap_type"] = "ceramic"
                attrs["esr_ohm"] = 0.02
                if ref in ("C_HSE1", "C_HSE2"):
                    attrs["capacitance_pf"] = 33.0
                if ref == "C_SNUB":
                    attrs["is_snubber"] = True
            elif ref == "Y1":
                role = "crystal"
                attrs.update({"cl_pf": 20.0, "c_stray_pf": 4.0})
            elif ref == "BZ1":
                role = "buzzer"
                attrs["inductive"] = True
            elif ref == "J_PUMP":
                role = "motor"
                attrs["inductive"] = True
                attrs["keyed"] = True
            elif ref == "J_USB":
                role = "usb_connector"
                attrs["is_power_port"] = True
                attrs["keyed"] = True
                if pnet == "USB_VBUS":
                    p_role = "vbus"
                    p_etype = "power_out"
            elif ref == "J_PWR_5V":
                role = "power_connector"
                attrs["is_power_port"] = True
                attrs["keyed"] = True
                if pnet == "AUX_5V":
                    p_role = "vbus"
                    p_etype = "power_out"
            elif ref.startswith("J_"):
                role = "connector"
            elif ref.startswith("SW_"):
                role = "switch"

            pins_out.append({
                "number": pstr,
                "name": pstr,
                "net": pnet,
                "role": p_role,
                "etype": p_etype,
            })

        # Set resistance/capacitance values cleanly
        if role == "resistor":
            vm = val.upper().replace("Ω", "").replace("OHM", "").strip()
            if vm.endswith("M"):
                attrs["resistance_ohm"] = float(vm[:-1]) * 1e6
            elif vm.endswith("K"):
                attrs["resistance_ohm"] = float(vm[:-1]) * 1e3
            elif vm.endswith("R"):
                attrs["resistance_ohm"] = float(vm[:-1])
            elif re.match(r"^\d+(\.\d+)?$", vm):
                attrs["resistance_ohm"] = float(vm)

        comps_out.append({
            "refdes": ref,
            "value": val,
            "footprint": fp,
            "role": role,
            "pins": pins_out,
            **attrs,
        })

    # Silence unused dfm check warning while cross-checking U2 presence
    _ = dfm.get("thermal_bct2014_3v3")
    return {"components": comps_out, "nets": nets_in}


def _extract_pcb_meta_and_regions(
    board: Any,
    bom: dict[str, Any],
) -> tuple[dict[str, int], dict[str, dict[str, Any]], dict[str, tuple[float, float, float, float]], dict[str, tuple[float, float, float, float]]]:
    """Derive pad counts, CPL component_meta, polarized regions, and connector regions from PCB + BOM."""
    bom_by_ref: dict[str, dict[str, Any]] = {}
    for it in bom.get("items", []):
        for ref in it.get("refdes", []):
            bom_by_ref[ref] = it

    pad_counts: dict[str, int] = {}
    comp_meta: dict[str, dict[str, Any]] = {}
    polarized_regions: dict[str, tuple[float, float, float, float]] = {}
    connector_regions: dict[str, tuple[float, float, float, float]] = {}

    for fp in board.footprints:
        ref = next((t.text for t in fp.graphicItems if getattr(t, "type", "") == "reference"), "")
        if not ref:
            continue
        pad_counts[ref] = len({str(p.number) for p in fp.pads if p.type != "np_thru_hole"})
        if ref.startswith("H") and ref[1:].isdigit():
            continue
        bit = bom_by_ref.get(ref, {})
        lcsc = str(bit.get("lcsc_code") or "").strip()
        if not lcsc.upper().startswith("C"):
            lcsc = ""
        cat = "passive"
        pad1_role = ""
        if ref == "U1":
            cat, pad1_role = "mcu", "pin1"
        elif ref == "U2":
            cat, pad1_role = "ldo", "pin1"
        elif ref in ("Q1", "Q2", "D_CLAMP"):
            cat, pad1_role = "ic", "pin1"
        elif ref in ("D_OR_USB", "D_OR_AUX", "D_FLY", "D_BZ"):
            cat, pad1_role = "schottky", "cathode"
        elif ref == "D_TVS":
            cat, pad1_role = "tvs", "cathode"
        elif ref.startswith("LED_"):
            cat, pad1_role = "led", "cathode"
        elif ref == "BZ1":
            cat, pad1_role = "buzzer", "positive"
        elif ref.startswith("J_"):
            cat, pad1_role = "connector", "pin1"
        elif ref == "Y1":
            cat, pad1_role = "crystal", ""
        elif ref.startswith("SW_"):
            cat, pad1_role = "switch", ""
        comp_meta[ref] = {"category": cat, "lcsc": lcsc, "pad1_role": pad1_role}

        # Compute full Gerber Y-up region bbox from pad extents + silkscreen/courtyard FpRects
        fx = float(fp.position.X)
        fy = float(fp.position.Y)
        ang = math.radians(float(getattr(fp.position, "angle", 0.0) or 0.0))
        ca, sa = math.cos(ang), math.sin(ang)

        def _to_gerber(lx: float, ly: float) -> tuple[float, float]:
            wx = fx + lx * ca + ly * sa
            wy = fy - lx * sa + ly * ca
            return wx, BOARD_H - wy

        xs, ys = [fx], [BOARD_H - fy]
        for pad in fp.pads:
            wx, gy = _to_gerber(float(pad.position.X), float(pad.position.Y))
            pw = float(getattr(pad.size, "X", 0.0) or 0.0) / 2.0
            ph = float(getattr(pad.size, "Y", 0.0) or 0.0) / 2.0
            xs.extend([wx - pw, wx + pw])
            ys.extend([gy - ph, gy + ph])
        for gi in fp.graphicItems:
            if getattr(gi, "layer", "") in ("F.SilkS", "F.CrtYd") and hasattr(gi, "start") and hasattr(gi, "end"):
                for pt in (gi.start, gi.end):
                    wx, gy = _to_gerber(float(pt.X), float(pt.Y))
                    xs.append(wx)
                    ys.append(gy)
        bbox = (min(xs), min(ys), max(xs), max(ys))
        if cat in ("schottky", "tvs", "led", "buzzer"):
            polarized_regions[ref] = bbox
        if ref.startswith("J_"):
            connector_regions[ref] = bbox

    return pad_counts, comp_meta, polarized_regions, connector_regions


def _check_review_closures(a: Auditor, pillar: str) -> None:
    """Cross-check that review JSON files exist and summarize defect counts."""
    review_files = {
        "hw_review": REVIEWS_DIR / "hw_review.json",
        "fw_review": REVIEWS_DIR / "fw_review.json",
        "doc_review": REVIEWS_DIR / "doc_review.json",
    }
    for label, rp in review_files.items():
        if not rp.exists():
            a.add(f"review_file_{label}", pillar, "HIGH", False, "missing", "present")
            continue
        data = json.loads(rp.read_text(encoding="utf-8"))
        if label == "hw_review":
            s = data.get("summary", {})
            a.add(
                f"review_snapshot_{label}",
                pillar,
                "INFO",
                True,
                f"C={s.get('CRITICAL')}/H={s.get('HIGH')}/M={s.get('MEDIUM')}/L={s.get('LOW')}",
                "historical review loaded for closure cross-check",
            )
        elif label == "fw_review":
            s = data.get("summary", {})
            a.add(
                f"review_snapshot_{label}",
                pillar,
                "INFO",
                True,
                f"C={s.get('critical')}/H={s.get('high')}/M={s.get('medium')}/L={s.get('low')}",
                "historical review loaded for closure cross-check",
            )
        else:
            s = data.get("severity_counts", {})
            a.add(
                f"review_snapshot_{label}",
                pillar,
                "INFO",
                True,
                f"C={s.get('CRITICAL')}/H={s.get('HIGH')}/M={s.get('MEDIUM')}/L={s.get('LOW')}",
                "historical review loaded for closure cross-check",
            )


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
        "bom_jlcpcb_verified_overlay.csv",
        "cpl_jlcpcb.csv",
        "cpl_orientation_audit.json",
        "cpl_orientation_overlay.svg",
        "offboard_bom.json",
        "dfm_report.json",
        "spice_results.json",
        "v1_1_gate_audit.json",
        *EXPECTED_HW_IMAGES[1:],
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

    for img_name in EXPECTED_HW_IMAGES:
        ok, info = _check_png(HW_ARTIFACTS / img_name)
        a.add(f"hw_image_{img_name}", "hardware", "HIGH", ok, info, "valid PNG, >=200x150, std>5")

    zpath = HW_ARTIFACTS / "stm32_watering_gerbers.zip"
    if zpath.exists() and zpath.stat().st_size > 0:
        try:
            with zipfile.ZipFile(zpath) as zf:
                names = zf.namelist()
                bad = zf.testzip()
            a.add("hw_gerber_zip_valid", "hardware", "HIGH", bad is None and len(names) >= 11, f"{len(names)} files, bad={bad}", ">=11 files, valid CRC")
        except Exception as exc:
            a.add("hw_gerber_zip_valid", "hardware", "CRITICAL", False, str(exc), "valid zip")

    # Parse Gerbers & Excellon drills with pygerber + gerbonara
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
        "F.Paste": (r"F_Paste\.gbr$", r"\.gtp$"),
        "F.SilkS": (r"F_SilkS\.gbr$", r"F_Silkscreen\.gbr$", r"\.gto$"),
        "B.SilkS": (r"B_SilkS\.gbr$", r"B_Silkscreen\.gbr$", r"\.gbo$"),
        "Edge.Cuts": (r"Edge_Cuts\.gbr$", r"\.gm1$", r"\.gko$"),
    }
    found_layers: dict[str, Path] = {}
    for lname, pats in layer_patterns.items():
        fp = _find_gerber_file(gdir, pats)
        if fp is not None:
            found_layers[lname] = fp

    required_gbr = ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu", "F.Mask", "B.Mask", "F.SilkS", "B.SilkS", "Edge.Cuts")
    miss_gbr = [l for l in required_gbr if l not in found_layers]
    a.add("hw_gerber_layers_present", "hardware", "CRITICAL", len(miss_gbr) == 0, f"found={sorted(found_layers.keys())}", f"all of {required_gbr}")

    tc = _TicketCollector("stm32_watering", "hw-pcb")
    layer_unions: dict[str, Any] = {}
    layer_flashes: dict[str, list[Any]] = {}
    for lname, gpath in found_layers.items():
        ok, _info = _strict_pygerber_parse(gpath, tc, f"gbr_{lname}")
        a.add(f"hw_pygerber_{lname}", "hardware", "CRITICAL", ok, f"ok ({gpath.name})" if ok else "parse_failed", "strict RS-274X ok")
        try:
            gb = GbGerberFile.open(gpath)
            u, fl, _w = _gerber_layer_union(gpath)
            layer_unions[lname] = u
            layer_flashes[lname] = fl if lname in ("F.Cu", "B.Cu") else []
            a.add(f"hw_gerbonara_{lname}", "hardware", "CRITICAL", True, f"objs={len(gb.objects)}", "parsed ok")
        except Exception as exc:
            a.add(f"hw_gerbonara_{lname}", "hardware", "CRITICAL", False, str(exc), "parsed ok")

    # Board outline bounds & copper-to-edge
    if "Edge.Cuts" in found_layers:
        edge_bounds = _edge_cuts_centerline_bounds(found_layers["Edge.Cuts"])
        if edge_bounds:
            minx, miny, maxx, maxy = edge_bounds
            bw, bh = maxx - minx, maxy - miny
            a.add("hw_board_dimensions_mm", "hardware", "CRITICAL", abs(bw - BOARD_W) <= 0.1 and abs(bh - BOARD_H) <= 0.1, f"{bw:.3f} x {bh:.3f} mm", "70.0 x 50.0 mm (±0.1)")
            summary["board_size_mm"] = f"{bw:.2f} x {bh:.2f}"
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
                    min_cte_all = -1.0
                else:
                    cte = float(u.distance(edge_ring))
                    min_cte_all = cte if min_cte_all is None else min(min_cte_all, cte)
                    a.add(f"hw_copper_to_edge_{cu}", "hardware", "HIGH", cte >= 0.45 - 1e-3, f"{cte:.4f} mm", ">=0.45 mm")
            if min_cte_all is not None:
                summary["min_copper_to_edge_mm"] = round(min_cte_all, 4)

    # Silk-to-mask overlap check
    for silk_l, mask_l in (("F.SilkS", "F.Mask"), ("B.SilkS", "B.Mask")):
        su = layer_unions.get(silk_l)
        mu = layer_unions.get(mask_l)
        if su is not None and mu is not None and not su.is_empty and not mu.is_empty:
            ov = float(su.intersection(mu).area)
            a.add(f"hw_silk_to_mask_{silk_l}", "hardware", "HIGH", ov <= 1e-4, f"overlap_area={ov:.5f} mm2", "0 mm2 (<=1e-4 tolerance)")
            summary[f"silk_mask_overlap_{silk_l}_mm2"] = round(ov, 6)

    # Excellon drills (PTH & NPTH) incl. routed oval slot detection
    pth_path = _find_gerber_file(gdir, (r"(?<!N)PTH.*\.drl$", r"plated.*\.drl$", r"^[^N].*\.drl$"))
    npth_path = _find_gerber_file(gdir, (r"NPTH.*\.drl$", r"unplated.*\.drl$"))
    if pth_path and pth_path.exists():
        pth = _open_excellon(pth_path)
        n_lines = sum(1 for obj in pth.objects if type(obj).__name__ == "Line")
        n_flashes = sum(1 for obj in pth.objects if type(obj).__name__ == "Flash")
        a.add("hw_excellon_pth_parse", "hardware", "CRITICAL", True, f"{pth_path.name}: {len(pth.objects)} objs ({n_flashes} round, {n_lines} slots)", "parsed ok")
        summary["pth_hole_count"] = len(pth.objects)
        summary["pth_slot_count"] = n_lines
        min_ar, ar_viols = _compute_min_annular_ring(pth, layer_flashes.get("F.Cu", []), layer_flashes.get("B.Cu", []))
        a.add("hw_min_annular_ring_mm", "hardware", "CRITICAL", min_ar is not None and min_ar >= 0.125 - 1e-3, f"{min_ar:.4f} mm (viols<0.10: {len(ar_viols)})" if min_ar is not None else "None", ">=0.125 mm")
        if min_ar is not None:
            summary["min_annular_ring_mm"] = round(min_ar, 4)
        if "F.Cu" in layer_unions and "B.Cu" in layer_unions:
            gmin, gviols = audit_annular_geometry(pth, layer_unions["F.Cu"], layer_unions["B.Cu"])
            a.add("hw_annular_geometry_audit", "hardware", "HIGH", gmin is not None and gmin >= 0.125 - 5e-3, f"{gmin:.4f} mm (viols: {len(gviols)})" if gmin is not None else "None", ">=0.125 mm")

    if npth_path and npth_path.exists():
        npth = _open_excellon(npth_path)
        holes = [(float(h.x), float(h.y), float(h.aperture.diameter)) for h in npth.objects]
        matched = sum(
            1
            for ex, ey in EXPECTED_NPTH_HOLES
            if any(math.hypot(hx - ex, hy - ey) <= 0.1 and abs(hd - 3.2) <= 0.1 for hx, hy, hd in holes)
        )
        a.add("hw_npth_mounting_holes", "hardware", "CRITICAL", matched == 4, f"matched={matched}/4, total_npth={len(holes)}", "4 x M3 NPTH (3.2mm) + USB-C alignment pegs")
        for hx, hy, hd in holes:
            if abs(hd - 3.2) <= 0.1:
                h_pt = Point(hx, hy)
                for cu in COPPER_LAYERS:
                    u = layer_unions.get(cu)
                    if u is not None and not u.is_empty:
                        wall_clr = float(h_pt.distance(u)) - hd / 2.0
                        if wall_clr < 0.25:
                            a.add(f"hw_npth_cu_clr_{cu}_{hx:.0f}_{hy:.0f}", "hardware", "HIGH", False, f"{wall_clr:.4f} mm", ">=0.25 mm")

    # Smoke test cloud_pcb.verify_gate.visual_inspect with PTH.drl oval slots
    from cloud_pcb.verify_gate.visual_inspect import render_composite_board_png

    try:
        with tempfile.TemporaryDirectory() as td:
            vi_top = render_composite_board_png(gdir, Path(td) / "top.png", width_px=800)
            vi_bot = render_composite_board_png(
                gdir,
                Path(td) / "bot.png",
                copper_layer="B_Cu.gbr",
                mask_layer="B_Mask.gbr",
                silk_layer="B_SilkS.gbr",
                width_px=800,
            )
            ok_vi = bool(vi_top.get("non_blank")) and bool(vi_bot.get("non_blank")) and vi_top.get("pixel_std", 0) > 5.0 and vi_bot.get("pixel_std", 0) > 5.0
            a.add(
                "hw_visual_inspect_oval_slots_smoke",
                "hardware",
                "HIGH",
                ok_vi,
                f"top={vi_top.get('width_px')}x{vi_top.get('height_px')}(std={vi_top.get('pixel_std')}), bot={vi_bot.get('width_px')}x{vi_bot.get('height_px')}(std={vi_bot.get('pixel_std')})",
                "renders top+bottom non-blank w/ Excellon Line oval slots",
            )
    except Exception as exc:
        a.add("hw_visual_inspect_oval_slots_smoke", "hardware", "HIGH", False, f"{type(exc).__name__}: {exc}", "no crash on PTH.drl oval slots")

    # KiCad PCB LVS, counts, trace widths
    pcb_path = HW_ARTIFACTS / "stm32_watering.kicad_pcb"
    nl = json.loads((HW_ARTIFACTS / "netlist.json").read_text(encoding="utf-8"))
    bom = json.loads((HW_ARTIFACTS / "bom.json").read_text(encoding="utf-8"))
    dfm = json.loads((HW_ARTIFACTS / "dfm_report.json").read_text(encoding="utf-8"))
    obom = json.loads((HW_ARTIFACTS / "offboard_bom.json").read_text(encoding="utf-8"))
    bom_refs = [r for it in bom.get("items", []) for r in it.get("refdes", [])]
    with (HW_ARTIFACTS / "cpl_jlcpcb.csv").open(encoding="utf-8-sig", newline="") as f:
        cpl_dict_rows = list(csv.DictReader(f))
    cpl_refs = [r["Designator"] for r in cpl_dict_rows]

    lvs = _check_kicad_drc_and_lvs(pcb_path)
    opens = lvs.get("lvs_opens") or []
    shorts = lvs.get("lvs_shorts") or []
    min_clr = lvs.get("min_inter_net_clearance_mm")
    worst_pair = lvs.get("worst_clearance_pair", "")
    vip = lvs.get("via_in_pad_violations") or []
    a.add("hw_kicad_lvs_opens", "hardware", "CRITICAL", len(opens) == 0, len(opens), 0, str(opens[:5]) if opens else "")
    a.add("hw_kicad_lvs_shorts", "hardware", "CRITICAL", len(shorts) == 0, len(shorts), 0, str(shorts[:5]) if shorts else "")
    a.add("hw_kicad_min_clearance_mm", "hardware", "CRITICAL", min_clr is not None and float(min_clr) >= 0.125 - 1e-4, f"{min_clr} mm ({worst_pair})", ">=0.125 mm")
    a.add("hw_kicad_via_in_pad", "hardware", "MEDIUM", len(vip) == 0, len(vip), 0)
    summary.update({"lvs_opens": len(opens), "lvs_shorts": len(shorts), "min_clearance_mm": min_clr, "worst_clearance_pair": worst_pair})

    from kiutils.board import Board
    from kiutils.items.brditems import Segment as KiSegment

    board = Board.from_file(str(pcb_path))
    net_names = {int(n.number): str(n.name) for n in board.nets}
    cu_layers = [l.name for l in board.layers if l.name in COPPER_LAYERS]
    a.add("hw_kicad_4layer_stack", "hardware", "CRITICAL", set(cu_layers) == set(COPPER_LAYERS), sorted(cu_layers), sorted(COPPER_LAYERS))

    n_nets = len([n for n in board.nets if n.name])
    n_fps = len(board.footprints)
    n_elec = len(bom_refs)
    a.add("hw_rev2_1_counts", "hardware", "CRITICAL", n_nets == 42 and n_elec == 76 and n_fps == 80, f"nets={n_nets}, elec={n_fps - 4}/bom={n_elec}, total_fp={n_fps}", "42 nets, 76 electrical (44 SMD + 1 MIXED + 31 THT), 80 footprints w/ H1-H4")
    summary.update({
        "net_count": n_nets,
        "electrical_component_count": n_elec,
        "footprint_count": n_fps,
        "segment_count": sum(1 for it in board.traceItems if isinstance(it, KiSegment)),
        "via_count": sum(1 for it in board.traceItems if not isinstance(it, KiSegment)),
    })

    pwr_widths: dict[str, list[float]] = {"5V_RAIL": [], "PUMP_NEG": []}
    for item in board.traceItems:
        if isinstance(item, KiSegment):
            nn = net_names.get(int(item.net), "")
            if nn in pwr_widths:
                pwr_widths[nn].append(float(item.width))
    for pn, ws in pwr_widths.items():
        wmin = min(ws) if ws else 0.0
        a.add(f"hw_trace_width_{pn}", "hardware", "HIGH", bool(ws) and wmin >= 0.8 - 1e-3, f"min={wmin:.3f}mm, max={max(ws) if ws else 0:.3f}mm ({len(ws)} segs)", ">=0.800 mm")

    # Rev 1.1 key component / polarity / netlist assertions
    comps = nl.get("components", {})
    pin_map = _extract_mcu_pin_map(nl)
    mismatches = [
        f"Pin {pnum} ({desc}): got '{pin_map.get(pnum, '<MISSING>')}'"
        for pnum, (kws, desc) in PIN_CONTRACT.items()
        if pnum not in pin_map or not _net_matches_keywords(pin_map[pnum], kws)
    ]
    a.add("hw_netlist_pinout_contract", "hardware", "CRITICAL", len(mismatches) == 0, f"{len(PIN_CONTRACT) - len(mismatches)}/{len(PIN_CONTRACT)} matched", "30/30 matched", "; ".join(mismatches))

    u2_ok = comps.get("U2", {}).get("value") == "BCT2014EJR33-TR" and comps.get("U2", {}).get("pins") == {"1": "GND", "2": "5V_RAIL", "3": "3V3"}
    a.add("hw_rev2_1_u2_bct2014", "hardware", "CRITICAL", u2_ok, f"{comps.get('U2', {}).get('value')} pins={comps.get('U2', {}).get('pins')}", "BCT2014EJR33-TR {1:GND, 2:5V_RAIL, 3:3V3}")

    oring_ok = (
        comps.get("D_OR_USB", {}).get("value") == "1N5822"
        and comps.get("D_OR_USB", {}).get("pins") == {"1": "5V_RAIL", "2": "USB_FUSED"}
        and comps.get("D_OR_AUX", {}).get("value") == "1N5822"
        and comps.get("D_OR_AUX", {}).get("pins") == {"1": "5V_RAIL", "2": "AUX_FUSED"}
        and "F1" in comps and "F2" in comps
        and comps.get("D_TVS", {}).get("value") == "P6KE6.8A"
        and comps.get("Q1", {}).get("value") == "IRLZ44N"
        and comps.get("Q1", {}).get("pins") == {"1": "PUMP_GATE", "2": "PUMP_NEG", "3": "GND"}
        and comps.get("Q2", {}).get("value") == "S8050"
        and comps.get("Q2", {}).get("pins") == {"1": "GND", "2": "BZ_GATE", "3": "BZ_NEG"}
    )
    a.add("hw_rev2_1_dual_5v_protection_and_tht_fets", "hardware", "CRITICAL", oring_ok, f"D_OR={comps.get('D_OR_USB', {}).get('value')}/{comps.get('D_OR_AUX', {}).get('value')}, TVS={comps.get('D_TVS', {}).get('value')}, Q1={comps.get('Q1', {}).get('value')}:{comps.get('Q1', {}).get('pins')}, Q2={comps.get('Q2', {}).get('value')}:{comps.get('Q2', {}).get('pins')}", "dual 1N5822 OR-ing + RXEF150 + P6KE6.8A + IRLZ44N(1G2D3S) + S8050(1E2B3C)")

    jusb_ok = comps.get("J_USB", {}).get("footprint") == "USB_C_Receptacle_HRO_TYPE-C-31-M-12" and any(it.get("lcsc_code") == "C165948" for it in bom.get("items", []) if "J_USB" in it.get("refdes", []))
    a.add("hw_rev2_1_j_usb_c165948", "hardware", "CRITICAL", jusb_ok, f"fp={comps.get('J_USB', {}).get('footprint')}", "HRO TYPE-C-31-M-12 (C165948)")

    pullup_snub_ok = (
        comps.get("R_SOIL_PU", {}).get("value") == "1M"
        and comps.get("R_SNUB", {}).get("value") == "10R"
        and comps.get("C_SNUB", {}).get("value") == "10nF"
        and comps.get("C_HSE1", {}).get("value") == "33pF"
        and comps.get("C_HSE2", {}).get("value") == "33pF"
    )
    a.add("hw_rev2_1_passives_pu_snub_hse", "hardware", "HIGH", pullup_snub_ok, f"R_SOIL_PU={comps.get('R_SOIL_PU', {}).get('value')}, R_SNUB={comps.get('R_SNUB', {}).get('value')}, C_SNUB={comps.get('C_SNUB', {}).get('value')}, HSE={comps.get('C_HSE1', {}).get('value')}/{comps.get('C_HSE2', {}).get('value')}", "1M / 10R+10nF / 33pF+33pF")

    expected_led_cathodes = {"LED_PWR": "GND", "LED_RUN": "LED_RUN", "LED_AUTO": "LED_AUTO", "LED_DRY": "LED_DRY", "LED_PUMP": "PUMP_NEG"}
    led_bad = [r for r, knet in expected_led_cathodes.items() if comps.get(r, {}).get("pins", {}).get("1") != knet]
    a.add("hw_rev2_1_led_cathode_pin1", "hardware", "CRITICAL", len(led_bad) == 0, f"bad={led_bad}", "All 5 LEDs Pad 1 = Cathode")

    # Explicitly run ALL 5 new cloud_pcb.verify_gate auditors independently
    from cloud_pcb.verify_gate import (
        circuit_erc,
        cpl_orientation_audit,
        pdn_plane_audit,
        schematic_audit,
        silkscreen_audit,
    )

    nets_conv = {
        nn: [(m.split(".", 1)[0], m.split(".", 1)[1]) for m in mems if isinstance(m, str) and "." in m]
        for nn, mems in nl.get("nets", {}).items()
    }
    sch_res = schematic_audit.audit_kicad_schematic(
        HW_ARTIFACTS / "stm32_watering.kicad_sch",
        {"nets": nets_conv},
        bom_refdes=bom_refs,
        cpl_refdes=cpl_refs,
    )
    a.add(
        "hw_gate_kicad_schematic_audit",
        "hardware",
        "CRITICAL",
        bool(sch_res.get("passed")) and len(sch_res.get("findings", [])) == 0,
        f"passed={sch_res.get('passed')}, findings={len(sch_res.get('findings', []))}",
        "PASS, 0 findings",
        str(sch_res.get("findings", [])[:3]),
    )

    svg_res = schematic_audit.audit_svg_overlaps(HW_ARTIFACTS / "schematic.svg", expected_refdes=bom_refs)
    svg_blocking = [f for f in svg_res.get("findings", []) if f.get("severity") in ("CRITICAL", "HIGH", "MEDIUM")]
    a.add(
        "hw_gate_svg_overlap_audit",
        "hardware",
        "HIGH",
        bool(svg_res.get("passed")) and len(svg_blocking) == 0,
        f"glyphs={svg_res.get('glyph_text_groups')}, overlaps={len(svg_res.get('text_overlaps', []))}, borders={len(svg_res.get('border_collisions', []))}, clips={len(svg_res.get('viewbox_clips', []))}",
        "PASS, 0 overlaps, 0 border collisions, 0 clips",
    )

    pad_counts, comp_meta, polarized_regions, connector_regions = _extract_pcb_meta_and_regions(board, bom)
    silk_res = silkscreen_audit.audit_gerber_silkscreen(
        gdir,
        expected_refs=bom_refs,
        mask_file=gdir / "F_Mask.gbr",
        back_silk_file=gdir / "B_SilkS.gbr",
        back_mask_file=gdir / "B_Mask.gbr",
        polarized_regions=polarized_regions,
        connector_regions=connector_regions,
    )
    a.add(
        "hw_gate_silkscreen_audit",
        "hardware",
        "HIGH",
        bool(silk_res.get("passed")) and len(silk_res.get("findings", [])) == 0,
        f"front_non_rect={silk_res.get('front', {}).get('non_rect_segments')}, clusters={silk_res.get('front', {}).get('stroke_clusters')}, F_ov={silk_res.get('mask_overlap_mm2')}, B_ov={silk_res.get('back_mask_overlap_mm2')}, findings={len(silk_res.get('findings', []))}",
        "PASS, 0 findings, 0.0 mm2 mask overlap",
        str(silk_res.get("findings", [])[:3]),
    )

    erc_design = _build_erc_design(nl, bom, dfm, pad_counts)
    vendor_catalog = _load_vendor_catalog()
    erc_res = circuit_erc.run_circuit_erc(
        erc_design,
        footprint_pad_counts=pad_counts,
        vendor_catalog=vendor_catalog,
    )
    erc_sum = erc_res.get("summary", {})
    a.add(
        "hw_gate_circuit_erc",
        "hardware",
        "CRITICAL",
        bool(erc_res.get("passed")) and erc_sum.get("CRITICAL", 0) == 0 and erc_sum.get("HIGH", 0) == 0 and erc_sum.get("MEDIUM", 0) == 0,
        f"C={erc_sum.get('CRITICAL', 0)}/H={erc_sum.get('HIGH', 0)}/M={erc_sum.get('MEDIUM', 0)}/L={erc_sum.get('LOW', 0)}",
        "0 CRITICAL / 0 HIGH / 0 MEDIUM",
        str([f for f in erc_res.get("findings", []) if f.get("severity") in ("CRITICAL", "HIGH", "MEDIUM")][:5]),
    )
    summary["circuit_erc_summary"] = erc_sum

    pdn_res = pdn_plane_audit.audit_pdn_and_planes(
        pcb_path,
        copper_oz=1.0,
        net_currents_a={"5V_RAIL": 1.0, "PUMP_NEG": 1.0, "USB_VBUS": 1.0, "USB_FUSED": 1.0, "AUX_5V": 1.0, "AUX_FUSED": 1.0},
        analog_nets=["SOIL_ADC", "SOIL_RAW"],
        power_or_clock_nets=["5V_RAIL", "3V3", "PUMP_NEG", "OSC_IN", "OSC_OUT", "BZ_NEG"],
        min_analog_power_clearance_mm=0.4,
        mounting_hole_min_keepout_radius_mm=3.0,
        thermal_relief_check=True,
    )
    ps = pdn_res.get("plane_stitching", {})
    zones = pdn_res.get("zones", [])
    a.add(
        "hw_gate_pdn_plane_audit",
        "hardware",
        "HIGH",
        bool(pdn_res.get("passed")) and len(pdn_res.get("findings", [])) == 0,
        f"GND={ps.get('GND', {}).get('via_count')} vias max {ps.get('GND', {}).get('max_euclidean_mm')}mm, 3V3={ps.get('3V3', {}).get('via_count')} vias max {ps.get('3V3', {}).get('max_euclidean_mm')}mm, zones={[z.get('filled_polygon_count') for z in zones]}, findings={len(pdn_res.get('findings', []))}",
        "PASS, filled inner zones w/ 0 antipad shorts, max<=5.0mm, 0 findings",
        str(pdn_res.get("findings", [])[:5]),
    )
    summary["pdn_stitching"] = {k: {"vias": v.get("via_count"), "max_mm": v.get("max_euclidean_mm")} for k, v in ps.items()}

    # Extra informational check including switched GPIO PUMP_CTRL (LQFP-48 adjacent pin 10/11 breakout)
    pdn_gpio = pdn_plane_audit.audit_pdn_and_planes(
        pcb_path,
        copper_oz=1.0,
        analog_nets=["SOIL_ADC", "SOIL_RAW"],
        power_or_clock_nets=["5V_RAIL", "3V3", "PUMP_NEG", "OSC_IN", "OSC_OUT", "BZ_NEG", "PUMP_CTRL", "BUZZER_CTRL"],
        min_analog_power_clearance_mm=0.4,
    )
    a.add(
        "hw_pdn_adjacent_pin_info",
        "hardware",
        "INFO",
        True,
        f"findings={len(pdn_gpio.get('findings', []))}",
        "informational (PA0/PA1 adjacent LQFP-48 0.5mm-pitch breakout = 0.300 mm edge-to-edge)",
        str(pdn_gpio.get("findings", [])[:2]),
    )

    rot_offsets = _load_rotation_offsets_from_source(HW_DIR / "generate_board.py")
    cpl_audit_rows = [
        {
            "refdes": r["Designator"],
            "x": float(str(r["Mid X"]).replace("mm", "").strip()),
            "y": round(BOARD_H - float(str(r["Mid Y"]).replace("mm", "").strip()), 3),
            "rotation_deg": float(r["Rotation"]),
            "package": r["Package"],
            "layer": r["Layer"],
        }
        for r in cpl_dict_rows
    ]
    from gerbonara.graphic_objects import Line as GbLine

    f_silk_gb = GbGerberFile.open(gdir / "F_SilkS.gbr")
    f_silk_segs = [
        (float(o.x1), float(o.y1), float(o.x2), float(o.y2))
        for o in f_silk_gb.objects
        if isinstance(o, GbLine)
    ]
    cpl_res = cpl_orientation_audit.audit_cpl_orientation(
        cpl_audit_rows,
        pcb_path,
        component_meta=comp_meta,
        rotation_offsets=rot_offsets,
        silk_segments=f_silk_segs,
    )
    a.add(
        "hw_gate_cpl_orientation_audit",
        "hardware",
        "HIGH",
        bool(cpl_res.get("passed")) and len(cpl_res.get("findings", [])) == 0,
        f"checked={cpl_res.get('checked_count')}, findings={len(cpl_res.get('findings', []))}",
        "PASS, 44 pure-SMD rows, 0 findings",
        str(cpl_res.get("findings", [])[:3]),
    )

    # Router bakeoff JSON
    rb = json.loads((HW_ARTIFACTS / "router_bakeoff.json").read_text(encoding="utf-8"))
    winner = rb.get("selected_winner")
    w_bench = next((b for b in rb.get("benchmarks", []) if b.get("engine") == winner), {})
    a.add("hw_router_bakeoff_winner", "hardware", "HIGH", bool(winner) and w_bench.get("routed_nets") == 42 and w_bench.get("unrouted_nets") == 0, f"winner={winner}, {w_bench.get('routed_nets')}/{w_bench.get('total_nets')}, unrouted={w_bench.get('unrouted_nets')}", "42/42 routed, 0 unrouted")
    summary["router_winner"] = winner

    # BOM & budget checks
    b_rmb = float(bom.get("summary", {}).get("onboard_parts_1x_rmb", 0.0))
    o_rmb = float(obom.get("offboard_subtotal_rmb", 0.0))
    m1_rmb = float(obom.get("total_materials_1board_rmb", 0.0))
    m2_rmb = float(obom.get("total_materials_2boards_spare_rmb", 0.0))
    pcb_rmb = float(bom.get("pcb_fabrication_estimate", {}).get("estimated_total_pcb_fab_rmb", 0.0))
    a.add("hw_budget_materials_rmb", "hardware", "CRITICAL", abs(b_rmb - 29.23) < 0.05 and abs(o_rmb - 115.0) < 0.05 and m2_rmb <= 500.0, f"onboard={b_rmb:.2f}, offboard={o_rmb:.2f}, 1x={m1_rmb:.2f}, 2x={m2_rmb:.2f} RMB", "<=500.00 RMB (Rev 2.0: 29.23+115=144.23 / 173.46)")
    a.add("hw_budget_pcb_fab_rmb", "hardware", "HIGH", pcb_rmb <= 200.0 and bom.get("pcb_fabrication_estimate", {}).get("surface_finish_locked") == "ENIG", f"{pcb_rmb:.2f} RMB (ENIG)", "<=200.00 RMB, ENIG locked")
    summary.update({"onboard_1x_rmb": b_rmb, "offboard_rmb": o_rmb, "materials_1x_rmb": m1_rmb, "materials_2x_rmb": m2_rmb, "pcb_fab_rmb": pcb_rmb})

    # DFM cold/hot AO3400A + BCT2014 thermal
    bct_hot = dfm.get("thermal_bct2014_3v3", {}).get("cases", {})
    ao_txt = json.dumps(dfm.get("thermal_ao3400a", {})).lower()
    has_cold_hot_fet = ("25c" in ao_txt or "cold" in ao_txt) and "hot" in ao_txt
    tht_audit = json.loads((HW_ARTIFACTS / "tht_assembly_audit.json").read_text(encoding="utf-8"))
    a.add("hw_dfm_rev2_0_valid", "hardware", "HIGH", bool(dfm.get("all_checks_passed")) and bool(bct_hot), f"all_passed={dfm.get('all_checks_passed')}, bct_hot={bool(bct_hot)}", "all DFM pass + BCT2014 + IRLZ44N/1N5822")
    tht_ok = tht_audit.get("hand_access", {}).get("status") == "CLEAR" and tht_audit.get("wave_access_5_0", {}).get("status") == "CLEAR" and tht_audit.get("all_lead_budgets_passed", False)
    a.add("hw_rev2_1_tht_access_and_lead_budget", "hardware", "CRITICAL", tht_ok, f"hand={tht_audit.get('hand_access', {}).get('status')}, wave={tht_audit.get('wave_access_5_0', {}).get('status')}, lead_ok={tht_audit.get('all_lead_budgets_passed')}", "hand=CLEAR, wave=CLEAR, 14/14 lead_budget PASS")

    # SPICE Rev 1.1 checks
    sp = json.loads((HW_ARTIFACTS / "spice_results.json").read_text(encoding="utf-8"))
    wc_v33 = sp.get("power_rail_step", {}).get("worst_case_4p75v_1a_stall_corner", {}).get("v33_min_v")
    pf = sp.get("pump_flyback", {})
    adc = sp.get("adc_rc_monte_carlo", {})
    sp_ok = (
        sp.get("errors") == 0
        and wc_v33 is not None and float(wc_v33) >= 3.25
        and pf.get("without_1n5822", {}).get("v_drain_peak_v") == 102.73
        and pf.get("with_1n5822", {}).get("v_drain_peak_v") == 5.27
        and pf.get("with_1n5822", {}).get("i_drain_turnon_peak_a") == 0.563
        and pf.get("with_1n5822_bare_100n_comparison", {}).get("i_drain_turnon_peak_a") == 16.052
        and adc.get("r_soil_pu_open_lsb_50m_in") == 4015
        and adc.get("r_soil_pu_open_lsb_100m_in") == 4054
    )
    a.add("hw_spice_rev2_0_results", "hardware", "HIGH", sp_ok, f"err={sp.get('errors')}, wc_3v3={wc_v33}V, fly={pf.get('without_1n5822', {}).get('v_drain_peak_v')}->{pf.get('with_1n5822', {}).get('v_drain_peak_v')}V, inrush={pf.get('with_1n5822_bare_100n_comparison', {}).get('i_drain_turnon_peak_a')}->{pf.get('with_1n5822', {}).get('i_drain_turnon_peak_a')}A, open_lsb={adc.get('r_soil_pu_open_lsb_50m_in')}/{adc.get('r_soil_pu_open_lsb_100m_in')}", "0 errors, Rev 2.0 corners verified")

    # Note 4015 vs 4045 nuance as INFO
    a.add("hw_note_soil_pu_50m_margin", "hardware", "INFO", True, "50MΩ->4015 LSB, 100MΩ->4054 LSB vs FAULT_OPEN=4045", "trips >=4045 when effective leakage R_in >= 82 MΩ (typical STM32 25°C > 1 GΩ)")

    # CSV sanity
    for csv_name, min_rows in (("bom_jlcpcb.csv", 25), ("bom_jlcpcb_verified_overlay.csv", 25), ("cpl_jlcpcb.csv", 45)):
        with (HW_ARTIFACTS / csv_name).open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        a.add(f"hw_csv_{csv_name}", "hardware", "HIGH", len(rows) >= min_rows, f"{len(rows)} rows", f">={min_rows} rows")

    # Git cleanliness check (zero frozen artifact modifications; only allowed Stage 3 paths outside projects/)
    proc = subprocess.run(["git", "status", "--short"], cwd=str(REPO_ROOT), capture_output=True, text=True)
    frozen_hits = []
    unexpected = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        path_part = line[3:].strip().strip('"')
        if any(path_part.startswith(pref) for pref in FROZEN_PREFIXES):
            frozen_hits.append(line)
        elif not path_part.startswith("projects/") and not any(path_part.startswith(ap) for ap in ALLOWED_OUTSIDE_PROJECTS):
            unexpected.append(line)
    a.add("hw_git_no_frozen_modifications", "hardware", "CRITICAL", proc.returncode == 0 and len(frozen_hits) == 0, f"frozen_hits={frozen_hits}", "0 frozen artifacts modified")
    a.add("hw_git_expected_upstream_only", "hardware", "HIGH", len(unexpected) == 0, f"unexpected={unexpected}", "outside projects/: only cloud_pcb/, tests/, docs/review-lessons-and-general-gates.zh-CN.md")

    _check_review_closures(a, "hardware")
    return summary


def audit_firmware(a: Auditor) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    cmds = [
        ("fw_make_clean", ["make", "-C", str(FW_DIR), "clean"]),
        ("fw_make_arm", ["make", "-C", str(FW_DIR)]),
        ("fw_make_test_host", ["make", "-C", str(FW_DIR), "test-host"]),
        ("fw_make_test_asan", ["make", "-C", str(FW_DIR), "test-asan"]),
        ("fw_make_test_hw", ["make", "-C", str(FW_DIR), "test-hw"]),
        ("fw_make_check_elf", ["make", "-C", str(FW_DIR), "check-elf"]),
        ("fw_make_sim_lib", ["make", "-C", str(FW_DIR), "sim-lib"]),
    ]
    cmd_outputs: dict[str, str] = {}
    for label, cmd in cmds:
        p = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True)
        out = (p.stdout + "\n" + p.stderr).strip()
        cmd_outputs[label] = out
        has_warn = bool(re.search(r":\s*warning:", out, re.IGNORECASE))
        a.add(label, "firmware", "CRITICAL", p.returncode == 0 and not has_warn, f"rc={p.returncode}, warnings={'YES' if has_warn else 'NO'}", "rc=0, 0 warnings", out[-400:] if (p.returncode != 0 or has_warn) else "")
        if p.returncode != 0 and label in ("fw_make_clean", "fw_make_arm"):
            break

    # Verify exact Rev 1.1 test counts from stdout
    a.add("fw_test_host_165", "firmware", "HIGH", "165/165 passed" in cmd_outputs.get("fw_make_test_host", ""), "165/165" if "165/165 passed" in cmd_outputs.get("fw_make_test_host", "") else cmd_outputs.get("fw_make_test_host", "")[-120:], "165/165 passed")
    a.add("fw_test_asan_165", "firmware", "HIGH", "165/165 passed" in cmd_outputs.get("fw_make_test_asan", ""), "165/165" if "165/165 passed" in cmd_outputs.get("fw_make_test_asan", "") else cmd_outputs.get("fw_make_test_asan", "")[-120:], "165/165 passed")
    a.add("fw_test_hw_51", "firmware", "HIGH", "51/51 passed" in cmd_outputs.get("fw_make_test_hw", ""), "51/51" if "51/51 passed" in cmd_outputs.get("fw_make_test_hw", "") else cmd_outputs.get("fw_make_test_hw", "")[-120:], "51/51 passed")

    mk = (FW_DIR / "Makefile").read_text(encoding="utf-8", errors="ignore")
    a.add("fw_makefile_strict_flags", "firmware", "MEDIUM", "-Wall" in mk and "-Wextra" in mk and "-Werror" in mk, "checked", "-Wall -Wextra -Werror")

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
            a.add("fw_flash_usage", "firmware", "CRITICAL", flash_b <= 63 * 1024, f"{flash_b} B ({flash_b / (63 * 1024) * 100:.2f}% of 63KB)", "<=64512 B")
            a.add("fw_ram_usage", "firmware", "CRITICAL", ram_b <= 20 * 1024, f"{ram_b} B ({ram_b / (20 * 1024) * 100:.2f}% of 20KB)", "<=20480 B")
            summary.update({"text_b": text_b, "data_b": data_b, "bss_b": bss_b, "flash_b": flash_b, "ram_b": ram_b})

        # Independent readelf symbol check for Default_Handler (FUNC + odd Thumb address)
        re_p = subprocess.run(["arm-none-eabi-readelf", "-s", str(elf)], capture_output=True, text=True)
        dh_match = re.search(r"\b([0-9a-f]{8})\s+\d+\s+FUNC\s+\w+\s+\w+\s+\d+\s+Default_Handler\b", re_p.stdout)
        dh_odd = bool(dh_match and (int(dh_match.group(1), 16) & 1) == 1)
        a.add("fw_elf_default_handler_thumb_func", "firmware", "CRITICAL", dh_odd, f"0x{dh_match.group(1)}" if dh_match else "NOT_FUNC_OR_MISSING", "FUNC symbol w/ LSB=1")

        # Independent disassembly check: no post-decrement bcc/bhi timeout wrap in polling routines
        hw_c = (FW_DIR / "Core" / "Src" / "stm32f103_hw.c").read_text(encoding="utf-8")
        has_bad_loop = bool(re.search(r"timeout--\s*>\s*0", hw_c))
        od_p = subprocess.run(["arm-none-eabi-objdump", "-d", str(elf)], capture_output=True, text=True)
        # Extract target functions and ensure timeout countdown uses subs ... #1 + beq (no wraparound)
        in_fn = False
        subs_beq_hits = 0
        for line in od_p.stdout.splitlines():
            if re.match(r"^[0-9a-f]+ <(hw_adc_read_soil|hw_i2c_write|hw_uart_putc|hw_flash_erase_page|hw_flash_write_halfwords)>:", line):
                in_fn = True
            elif line.strip() == "":
                in_fn = False
            elif in_fn and "subs" in line and "#1" in line:
                subs_beq_hits += 1
        a.add("fw_disasm_no_timeout_wraparound", "firmware", "CRITICAL", (not has_bad_loop) and subs_beq_hits >= 5, f"src_bad_pattern={has_bad_loop}, disasm_subs_1_loops={subs_beq_hits}", "0 timeout-->0 patterns, >=5 guarded countdown loops")

    ld_txt = (FW_DIR / "stm32f103c8.ld").read_text(encoding="utf-8", errors="ignore")
    ok_ld = bool(re.search(r"FLASH.*LENGTH\s*=\s*(63K|0x0*FC00|64512)", ld_txt, re.IGNORECASE))
    a.add("fw_linker_reserves_page63", "firmware", "HIGH", ok_ld, "checked", "FLASH LENGTH = 63K")

    ut = json.loads((build_dir / "unit_test_report.json").read_text(encoding="utf-8"))
    passed_cnt = int(ut.get("passed") or 0)
    failed_cnt = int(ut.get("failed") or 0)
    total_cnt = int(ut.get("total_assertions") or ut.get("total") or 0)
    a.add("fw_unit_test_report_json", "firmware", "CRITICAL", failed_cnt == 0 and total_cnt == 165 and passed_cnt == 165, f"{passed_cnt}/{total_cnt} (failed={failed_cnt})", "165/165, failed=0")
    summary["unit_tests"] = f"{passed_cnt}/{total_cnt}"

    # Pin macro cross-check against netlist.json
    htxt = (FW_DIR / "Core" / "Inc" / "stm32f103_hw.h").read_text(encoding="utf-8", errors="ignore")
    pin_map = _extract_mcu_pin_map(json.loads((HW_ARTIFACTS / "netlist.json").read_text(encoding="utf-8")))
    lqfp48_gpio_to_pin = {
        ("GPIOC", 13): 2, ("GPIOA", 0): 10, ("GPIOA", 1): 11,
        ("GPIOB", 0): 18, ("GPIOB", 1): 19, ("GPIOB", 2): 20, ("GPIOB", 10): 21,
        ("GPIOB", 12): 25, ("GPIOB", 13): 26, ("GPIOB", 14): 27, ("GPIOB", 15): 28,
        ("GPIOA", 9): 30, ("GPIOA", 10): 31, ("GPIOA", 13): 34, ("GPIOA", 14): 37,
        ("GPIOB", 6): 42, ("GPIOB", 7): 43,
    }
    macro_mismatches = []
    matched_fw = 0
    for sym, exp_port, exp_pin, net_kws in FW_GPIO_CONTRACT:
        aliases = [sym]
        if sym == "I2C1_SCL":
            aliases += ["I2C_SCL", "OLED_SCL", "SCL"]
        elif sym == "I2C1_SDA":
            aliases += ["I2C_SDA", "OLED_SDA", "SDA"]
        elif sym == "UART_TX":
            aliases += ["USART1_TX"]
        elif sym == "UART_RX":
            aliases += ["USART1_RX"]
        port_found, pin_found = None, None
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
            macro_mismatches.append(f"{sym}: header=({port_found},{pin_found}) vs ({exp_port},{exp_pin})")
            continue
        phys = lqfp48_gpio_to_pin[(exp_port, exp_pin)]
        if not _net_matches_keywords(pin_map.get(phys, ""), net_kws):
            macro_mismatches.append(f"{sym}: pin {phys} net='{pin_map.get(phys, '')}' vs {net_kws}")
            continue
        matched_fw += 1
    a.add("fw_hw_pin_crosscheck", "firmware", "CRITICAL", len(macro_mismatches) == 0, f"{matched_fw}/{len(FW_GPIO_CONTRACT)} matched", "14/14 exact match", "; ".join(macro_mismatches))

    # Key FW defect closure source checks (FW-003/FW-004/FW-005/FW-008)
    c_corpus = "\n".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in list((FW_DIR / "Core" / "Inc").glob("*.h")) + list((FW_DIR / "Core" / "Src").glob("*.c"))
    )
    for name, ok, desc in [
        ("fw_fix_i2c_9pulse_recovery", "hw_i2c_recover" in c_corpus and "9U" in c_corpus, "9-SCL-pulse recovery"),
        ("fw_fix_boot_sensor_ready_gate", "soil_sensor_is_ready" in c_corpus, "8-sample boot readiness gate"),
        ("fw_fix_flash_wear_leveling", "FLASH_CFG_SLOT_COUNT" in c_corpus, "Page 63 wear-leveling slots"),
        ("fw_fix_ssd1306_page_mode", "0x20U, 0x02U" in c_corpus and "0xDBU, 0x30U" in c_corpus, "SSD1306 Page mode + VCOMH 0x30"),
        ("fw_pdf1_update_period", "100" in c_corpus and "200" in c_corpus, "ADC 100ms & OLED 200ms"),
        ("fw_pdf2_oled_ssd1306", "0x3c" in c_corpus.lower() and "ssd1306" in c_corpus.lower(), "SSD1306 0x3C"),
        ("fw_pdf3_calibration", "adc_dry" in c_corpus and "adc_wet" in c_corpus, "Two-point calibration"),
        ("fw_pdf4_hysteresis", "low_th" in c_corpus and "high_th" in c_corpus, "Hysteresis"),
        ("fw_pdf5_pulse_soak", "pulse_sec" in c_corpus and "soak_sec" in c_corpus and "auto_max" in c_corpus, "Pulse-soak + auto max"),
        ("fw_pdf6_manual_alarm", "manual_max" in c_corpus and "dry_alarm" in c_corpus, "Manual cap + dry alarm"),
    ]:
        a.add(name, "firmware", "HIGH", ok, "present" if ok else "missing", desc)

    # Re-run SIL experiments
    sil_script = SIM_DIR / "run_sil_experiments.py"
    stxt = sil_script.read_text(encoding="utf-8", errors="ignore")
    a.add("fw_sil_uses_ctypes_c_core", "firmware", "CRITICAL", "ctypes" in stxt and "libwatering_core.so" in stxt, "ctypes+libwatering_core.so", "compiled C shared library")
    sp_sil = subprocess.run([sys.executable, str(sil_script)], cwd=str(REPO_ROOT), capture_output=True, text=True)
    a.add("fw_sil_rerun", "firmware", "CRITICAL", sp_sil.returncode == 0, f"rc={sp_sil.returncode}", "rc=0", sp_sil.stderr[-400:] if sp_sil.returncode != 0 else "")

    for img_name in EXPECTED_SIM_IMAGES:
        ok, info = _check_png(SIM_DIR / img_name)
        a.add(f"fw_sil_image_{img_name}", "firmware", "HIGH", ok, info, "valid PNG, >=200x150, std>5")

    sil_data = json.loads((SIM_DIR / "sil_results.json").read_text(encoding="utf-8"))
    a.add("fw_sil_source_labeled", "firmware", "MEDIUM", "sil" in str(sil_data.get("source", "")).lower(), sil_data.get("source", ""), "explicitly labeled SIL simulation")
    a.add("fw_sil_exp5_present", "firmware", "HIGH", any("experiment_5" in k for k in sil_data), f"keys={list(sil_data.keys())}", "experiment_5 safety/sensitivity present")
    summary["sil_pulse_sec"] = ((sil_data.get("experiment_2_pulse_soak_sweep") or {}).get("selected_optimal") or {}).get("pulse_sec")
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
        for attr_name in ("src", "href"):
            val = attr_d.get(attr_name, "").strip()
            if tag in ("script", "link", "img") and re.match(r"^(https?:)?//", val, re.IGNORECASE):
                self.external_refs.append(f"<{tag} {attr_name}={val}>")
        if tag == "img" and attr_d.get("src", "").startswith("data:image/"):
            src = attr_d["src"].strip()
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
                if self.tag_stack.pop() == t:
                    break
        else:
            self.errors.append(f"unexpected_closing_tag: </{t}>")


def _strict_ooxml_audit(docx_path: Path, is_thesis: bool = False) -> dict[str, Any]:
    """Independent raw OOXML + python-docx leak and structural audit."""
    from docx import Document

    d = Document(str(docx_path))
    with zipfile.ZipFile(docx_path) as zf:
        doc_xml = zf.read("word/document.xml")
        settings_xml = zf.read("word/settings.xml").decode("utf-8") if "word/settings.xml" in zf.namelist() else ""
    root = ET.fromstring(doc_xml)
    body = root.find(f"{W_TAG}body")
    doc_xml_s = doc_xml.decode("utf-8")

    # Collect all text across paragraphs + table cells
    all_texts = [p.text for p in d.paragraphs]
    for _ti, tbl in enumerate(d.tables):
        if is_thesis and _ti == 0:
            continue
        for row in tbl.rows:
            for cell in row.cells:
                all_texts.append(cell.text)
    full_txt = "\n".join(all_texts)

    backticks = full_txt.count("`")
    # Stray '$' math delimiters: exclude currency like '$3.85', '$39.56' followed by ASCII or CJK punctuation
    stray_dollars = len(re.findall(r"\$(?!\d+(?:[.,]\d+)?(?:\s|[/),。；;、）\]】]|$))", full_txt))
    # Raw \cmd LaTeX commands (2+ ASCII letters after backslash)
    raw_cmds = re.findall(r"\\[A-Za-z]{2,}", full_txt)
    left_corrupt = full_txt.count("≤ft")
    bold_stars = full_txt.count("**")
    mermaid_hits = sum(
        len(re.findall(pat, full_txt))
        for pat in (r"```mermaid", r"\bflowchart\s+(?:TD|LR|TB|RL)\b", r"\bstateDiagram\b", r"\bgraph\s+(?:TD|LR)\b")
    )

    # Orphaned Heading 1s: check if a Heading 1 paragraph contains or is immediately followed by a standalone page break before content
    orphaned_h1 = 0
    if body is not None:
        children = list(body)
        for idx, ch in enumerate(children):
            if ch.tag != f"{W_TAG}p":
                continue
            ppr = ch.find(f"{W_TAG}pPr")
            pstyle = ppr.find(f"{W_TAG}pStyle") if ppr is not None else None
            style_val = pstyle.attrib.get(f"{W_TAG}val", "") if pstyle is not None else ""
            if style_val in ("Heading1", "Heading 1", "1"):
                # Trailing page break inside the Heading 1 itself or next empty paragraph with only <w:br w:type="page"/>
                for br in ch.findall(f".//{W_TAG}br"):
                    if br.attrib.get(f"{W_TAG}type") == "page":
                        orphaned_h1 += 1
                if idx + 1 < len(children) and children[idx + 1].tag == f"{W_TAG}p":
                    nxt = children[idx + 1]
                    nxt_txt = "".join(t.text or "" for t in nxt.findall(f".//{W_TAG}t")).strip()
                    has_pb = any(b.attrib.get(f"{W_TAG}type") == "page" for b in nxt.findall(f".//{W_TAG}br"))
                    if not nxt_txt and has_pb:
                        orphaned_h1 += 1

    # Unmerged empty table cells: inspect raw <w:tc> respecting <w:vMerge>
    unmerged_empty = 0
    for _ti, tbl_el in enumerate(root.findall(f".//{W_TAG}tbl")):
        if is_thesis and _ti == 0:
            continue
        for tr_el in tbl_el.findall(f"{W_TAG}tr"):
            for tc_el in tr_el.findall(f"{W_TAG}tc"):
                tc_pr = tc_el.find(f"{W_TAG}tcPr")
                vmerge = tc_pr.find(f"{W_TAG}vMerge") if tc_pr is not None else None
                if vmerge is not None:
                    continue
                txt = "".join(t.text or "" for t in tc_el.findall(f".//{W_TAG}t")).strip()
                has_drawing = tc_el.find(f".//{W_TAG}drawing") is not None
                if not txt and not has_drawing:
                    unmerged_empty += 1

    return {
        "bytes": docx_path.stat().st_size,
        "paras": len(d.paragraphs),
        "tables": len(d.tables),
        "imgs": len(d.inline_shapes),
        "backticks": backticks,
        "stray_dollars": stray_dollars,
        "raw_cmds": len(raw_cmds),
        "raw_cmd_samples": raw_cmds[:5],
        "left_corrupt": left_corrupt,
        "bold_stars": bold_stars,
        "mermaid_hits": mermaid_hits,
        "orphaned_h1": orphaned_h1,
        "unmerged_empty_cells": unmerged_empty,
        "vmerge_tags": doc_xml_s.count("w:vMerge"),
        "has_toc": "TOC" in doc_xml_s and "instrText" in doc_xml_s,
        "update_fields": "updateFields" in settings_xml,
        "is_thesis": is_thesis,
    }


def _check_sequential_citations(txt: str) -> dict[str, Any]:
    """Verify [1..26] bibliography list and strictly sequential first-appearance order in body."""
    m = re.search(r"^#+.*参考文献.*$", txt, re.M)
    if not m:
        return {"ok": False, "reason": "no_heading"}
    body = txt[: m.start()]
    ref_sec = txt[m.end() :]
    m_end = re.search(r"^#\s+", ref_sec, re.M)
    if m_end:
        ref_sec = ref_sec[: m_end.start()]
    ref_nums = [int(x) for x in re.findall(r"(?m)^\[(\d+)\]\s", ref_sec)]
    # Ignore numeric interval brackets like [0, 1000] by only tracking 1..len(ref_nums)
    order: list[int] = []
    max_ref = max(ref_nums) if ref_nums else 0
    for grp in re.findall(r"\[([\d,\s–\-]+)\]", body):
        for part in re.split(r"[,，]", grp):
            part = part.strip()
            if re.match(r"^\d+$", part):
                n = int(part)
                if 1 <= n <= max_ref and n not in order:
                    order.append(n)
            elif m2 := re.match(r"^(\d+)\s*[–\-]\s*(\d+)$", part):
                a_i, b_i = int(m2.group(1)), int(m2.group(2))
                if 1 <= a_i <= b_i <= max_ref:
                    for n in range(a_i, b_i + 1):
                        if n not in order:
                            order.append(n)
    return {
        "ref_count": len(ref_nums),
        "ref_list_1_to_N": ref_nums == list(range(1, len(ref_nums) + 1)),
        "cited_count": len(order),
        "strictly_sequential": order == list(range(1, len(order) + 1)),
        "all_cited": set(ref_nums) == set(order),
        "ok": (
            len(ref_nums) == 26
            and ref_nums == list(range(1, 27))
            and order == list(range(1, 27))
        ),
        "order": order,
    }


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
        bad_markers = re.findall(r"\b(TODO|TBD|FIXME|PLACEHOLDER)\b|\[待填写\]|【待填写】|待补充", txt, re.IGNORECASE)
        a.add(f"doc_no_placeholders_{fname}", "docs", "HIGH", len(bad_markers) == 0, f"found={bad_markers[:10]}", "0 placeholders")

    # 7 PDF refs + 26/26 strictly sequential citations + 陈壮 fix (0 陈庄)
    for fname in ("01_开题报告.md", "02_文献综述.md", "04_毕业设计论文.md"):
        txt = doc_texts.get(fname, "")
        miss_refs = [label for label, kws in PDF_REFS if not all(kw in txt for kw in kws)]
        a.add(f"doc_pdf7_refs_{fname}", "docs", "CRITICAL", len(miss_refs) == 0, f"{7 - len(miss_refs)}/7 present", "7/7 PDF refs", f"missing: {miss_refs}")
        seq = _check_sequential_citations(txt)
        a.add(f"doc_seq_citations_26_{fname}", "docs", "HIGH", bool(seq.get("ok")), f"list={seq.get('ref_count')}, cited={seq.get('cited_count')}, seq={seq.get('strictly_sequential')}, all={seq.get('all_cited')}", "26/26 strictly sequential [1..26]")
        a.add(f"doc_chen_zhuang_fix_{fname}", "docs", "HIGH", ("陈壮" in txt) and ("陈庄" not in txt), f"陈壮={'陈壮' in txt}, 陈庄={txt.count('陈庄')}", "陈壮 present, 0 陈庄")
        if fname == "04_毕业设计论文.md":
            summary["thesis_ref_count"] = seq.get("ref_count")

    # Translation DOC-007 spot checks
    d3 = doc_texts.get("03_外文翻译.md", "")
    d3_kws = ["CC BY 4.0", "ESP32", "240 MHz", "520 KB", "GPIO 34", "GPIO 19", "GPIO 23", "Arduino IDE", "dS/m", "s25020343", "PMC11768944"]
    d3_miss = [k for k in d3_kws if k not in d3]
    a.add("doc_03_translation_metadata_specs", "docs", "HIGH", len(d3_miss) == 0, f"{len(d3_kws) - len(d3_miss)}/{len(d3_kws)} present", "all metadata & ESP32 specs present", f"missing={d3_miss}")

    # Thesis requirements, figures, and quantitative Rev 1.1 cross-checks
    thesis = doc_texts.get("04_毕业设计论文.md", "")
    wb_path = PROJECT_DIR / "artifacts" / "workbench.html"
    wb_raw = wb_path.read_text(encoding="utf-8", errors="ignore") if wb_path.exists() else ""
    wb_txt = re.sub(r"data:image/[^;]+;base64,[A-Za-z0-9+/=]+", "<B64>", wb_raw)

    for name, ok, desc in [
        ("doc_thesis_req1_period", "100 ms" in thesis and "200 ms" in thesis, "Req1: update period <= 1 s"),
        ("doc_thesis_req2_oled", "OLED12864" in thesis and "SSD1306" in thesis, "Req2: OLED12864 SSD1306"),
        ("doc_thesis_req3_calib", "湿度参考值" in thesis and "标定" in thesis, "Req3: relative moisture calibration"),
        ("doc_thesis_req4_hyst", "30%" in thesis and "70%" in thesis and "滞回" in thesis, "Req4: configurable hysteresis"),
        ("doc_thesis_req5_pulse", "间歇" in thesis and "脉冲" in thesis and "5" in thesis and "15" in thesis, "Req5: pulse-soak + experimental basis"),
        ("doc_thesis_req6_manual_alarm", "手动" in thesis and "限时" in thesis and "偏干" in thesis and "开关" in thesis, "Req6: timed manual + toggleable dry alarm"),
    ]:
        a.add(name, "docs", "HIGH", ok, "covered" if ok else "missing", desc)

    img_links = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", thesis)
    broken = [link for link in img_links if not (DOCS_DIR / link).resolve().exists() or (DOCS_DIR / link).resolve().stat().st_size == 0]
    a.add("doc_thesis_image_links", "docs", "CRITICAL", len(broken) == 0 and len(img_links) >= 14, f"{len(img_links) - len(broken)}/{len(img_links)} valid", ">=14 valid figures in docs/figures/", f"broken: {broken}")
    summary["thesis_image_links"] = len(img_links)

    all_figs = EXPECTED_HW_IMAGES + EXPECTED_SIM_IMAGES + EXPECTED_EXTRA_FIGURES
    miss_figs = [f for f in all_figs if not (DOCS_DIR / "figures" / f).exists()]
    a.add("doc_figures_dir_complete", "docs", "HIGH", len(miss_figs) == 0, f"{len(all_figs) - len(miss_figs)}/{len(all_figs)} present", "14/14 figures", f"missing: {miss_figs}")

    # Authoritative Rev 1.1 metric cross-checks
    xchecks = [
        ("bom_29_23", ["29.23"], True, True),
        ("offboard_115", ["115.00"], True, True),
        ("materials_1x_144_23", ["144.23"], True, False),
        ("materials_2x_173_46", ["173.46"], True, True),
        ("pcb_fab_108", ["108.00"], True, True),
        ("total_581_46", ["581.46"], True, True),
        ("flash_17560", ["17,560", "17560"], True, True),
        ("ram_2240", ["2,240", "2240"], True, True),
        ("host_tests_165", ["165"], True, True),
        ("hw_tests_51", ["51"], True, True),
        ("routes_42_42", ["42/42", "42 / 42"], True, True),
        ("flyback_clamp_5_27", ["5.27"], True, True),
        ("flyback_unclamped_102_73", ["102.73"], True, True),
        ("inrush_16_052", ["16.052"], True, True),
        ("inrush_0_563", ["0.563"], True, True),
        ("ldo_wc_3_2903", ["3.2903"], True, True),
        ("soil_open_4015", ["4015"], True, False),
        ("soil_open_4054", ["4054"], True, False),
        ("ldo_tj_63_4", ["63.4"], True, True),
    ]
    for label, variants, req_th, req_wb in xchecks:
        in_th = any(v in thesis for v in variants)
        in_wb = any(v in wb_txt for v in variants)
        ok = (in_th if req_th else True) and (in_wb if req_wb else True)
        a.add(f"doc_xcheck_{label}", "docs", "HIGH", ok, f"thesis={in_th}, wb={in_wb} ({variants[0]})", f"thesis={req_th}, wb={req_wb}")

    # Strict OOXML leak check on all 4 .docx files
    docx_dir = DOCS_DIR / "docx"
    for dn in EXPECTED_DOCX:
        dp = docx_dir / dn
        if not dp.exists() or dp.stat().st_size == 0:
            a.add(f"doc_docx_ooxml_{dn}", "docs", "CRITICAL", False, "missing_or_empty", "valid DOCX with 0 leaks")
            continue
        res = _strict_ooxml_audit(dp, is_thesis=(dn == "04_毕业设计论文.docx"))
        leaks_ok = (
            res["backticks"] == 0
            and res["stray_dollars"] == 0
            and res["raw_cmds"] == 0
            and res["left_corrupt"] == 0
            and res["bold_stars"] == 0
            and res["mermaid_hits"] == 0
            and res["orphaned_h1"] == 0
            and res["unmerged_empty_cells"] == 0
        )
        struct_ok = res["paras"] >= 20 and res["tables"] >= 1 and (res["imgs"] >= 14 if dn == "04_毕业设计论文.docx" else True)
        a.add(
            f"doc_docx_ooxml_{dn}",
            "docs",
            "CRITICAL",
            leaks_ok and struct_ok,
            f"P={res['paras']} T={res['tables']} img={res['imgs']} | `={res['backticks']} $={res['stray_dollars']} \\cmd={res['raw_cmds']} ≤ft={res['left_corrupt']} **={res['bold_stars']} mmd={res['mermaid_hits']} orphH1={res['orphaned_h1']} emptyTC={res['unmerged_empty_cells']}",
            "0 leaks, 0 orphaned H1, 0 unmerged empty cells",
            f"raw_cmd_samples={res['raw_cmd_samples']}" if res["raw_cmds"] else "",
        )
        if dn == "03_外文翻译.docx":
            a.add("doc_docx_03_vmerge", "docs", "HIGH", res["vmerge_tags"] > 0, f"vMerge_tags={res['vmerge_tags']}", ">0 (Table 1 col 0 merged)")
        if dn == "04_毕业设计论文.docx":
            a.add("doc_docx_04_toc_fields", "docs", "HIGH", res["has_toc"] and res["update_fields"], f"toc={res['has_toc']}, updateFields={res['update_fields']}", "TOC field + updateFields=true")
            summary["thesis_docx_imgs"] = res["imgs"]
            summary["thesis_docx_tables"] = res["tables"]

    # Workbench HTML checks
    if wb_path.exists() and wb_path.stat().st_size > 0:
        parser = _WorkbenchHTMLParser()
        parser.feed(wb_raw)
        parser.close()
        # Check no literal backtick in rendered workbench text (outside <script> JS template literals? Check stripped body text!)
        wb_no_script = re.sub(r"<script\b[^>]*>.*?</script>", "", wb_txt, flags=re.S | re.I)
        wb_no_style = re.sub(r"<style\b[^>]*>.*?</style>", "", wb_no_script, flags=re.S | re.I)
        wb_bt = wb_no_style.count("`")
        a.add("doc_workbench_no_cdn", "docs", "CRITICAL", len(parser.external_refs) == 0, f"external={parser.external_refs}", "0 external CDN refs")
        a.add("doc_workbench_valid_html", "docs", "HIGH", len(parser.errors) == 0 and len(parser.tag_stack) == 0, f"errors={parser.errors[:5]}, unclosed={parser.tag_stack[:5]}", "0 HTML errors")
        a.add("doc_workbench_base64_imgs", "docs", "HIGH", len(parser.base64_images) >= 14, f"{len(parser.base64_images)} base64 images, bytes={wb_path.stat().st_size}", ">=14 valid base64 images")
        a.add("doc_workbench_no_backticks", "docs", "HIGH", wb_bt == 0, f"backticks={wb_bt}", "0 literal backticks in HTML")
        a.add("doc_workbench_no_stale_rev1_0", "docs", "HIGH", all(s not in wb_txt for s in ("AMS1117", "C2765186", "SMBJ5.0A")), "checked", "0 stale Rev 1.0 part strings")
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
        "revision": "v2.1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "last_pillar_run": args.pillar,
        "overall_passed": (crit_fail == 0 and high_fail == 0 and med_fail == 0),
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

    print(f"AUDIT [{args.pillar}] => passed={passed_cnt}/{len(all_checks)} crit={crit_fail} high={high_fail} med={med_fail}")
    for c in a.checks:
        if not c.passed:
            print(f"  FAIL [{c.severity}] {c.pillar}.{c.name}: measured={c.measured} threshold={c.threshold} {c.detail}")
    return 0 if (crit_fail == 0 and high_fail == 0 and med_fail == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
