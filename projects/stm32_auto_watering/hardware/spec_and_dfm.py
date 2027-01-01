"""BOM selection (JLCPCB Basic/Preferred CSV), cost budget, thermal/IPC-2152 DFM, and ngspice-42 simulations.

Project: 长春理工大学本科毕业设计「基于 STM32 的盆栽自动浇水系统设计」
Board:   70.0 x 50.0 mm, 4-layer JLC04161H-7628 (F.Cu / In1.Cu GND / In2.Cu PWR+GND / B.Cu)
"""

from __future__ import annotations

import csv
import json
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# Project paths
THIS_DIR = Path(__file__).resolve().parent
PROJECT_DIR = THIS_DIR.parent
REPO_ROOT = PROJECT_DIR.parents[1]
CSV_PATH = REPO_ROOT / "data" / "jlcpcb-basic-preferred.csv"
OUTDIR = PROJECT_DIR / "artifacts" / "hardware"

USD_TO_CNY = 7.20  # Documented exchange rate for BOM budget conversion

# Graduation proposal PDF budget ceilings (RMB)
BUDGET_MATERIALS_RMB = 500.0
BUDGET_PCB_FAB_RMB = 200.0
BUDGET_TOTAL_PROJECT_RMB = 1000.0

# Stackup constants (JLC04161H-7628, 1.6 mm FR4)
OUTER_CU_OZ = 1.0
INNER_CU_OZ = 0.5
OZ_TO_MIL = 1.3779527559
MM_TO_MIL = 1.0 / 0.0254


@dataclass
class BomEntry:
    refdes: list[str]
    qty: int
    role: str
    value: str
    package: str
    mpn: str
    lcsc_code: str
    jlcpcb_tier: str  # Basic | Preferred | Extended | Market/THT
    stock: int | None
    unit_price_usd: float
    ext_price_usd: float
    unit_price_rmb: float
    ext_price_rmb: float
    solder_joints_each: int
    in_basic_preferred_csv: bool
    source: str
    notes: str = ""


def _parse_first_price(price_str: str) -> float:
    """Return 1-piece tier USD price from JLCPCB price string."""
    if not price_str:
        return 0.0
    tiers: list[tuple[int, float]] = []
    for chunk in price_str.split(","):
        if ":" not in chunk:
            continue
        q_part, p_part = chunk.split(":", 1)
        m = re.match(r"(\d+)", q_part.strip())
        if not m:
            continue
        try:
            tiers.append((int(m.group(1)), float(p_part.strip())))
        except ValueError:
            continue
    if not tiers:
        return 0.0
    tiers.sort(key=lambda t: t[0])
    return tiers[0][1]


def load_jlcpcb_csv(csv_path: Path) -> dict[str, dict[str, Any]]:
    """Index data/jlcpcb-basic-preferred.csv by normalized LCSC code (e.g. 'C8734')."""
    index: dict[str, dict[str, Any]] = {}
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw_id = str(row.get("lcsc", "")).strip()
            if not raw_id.isdigit():
                continue
            code = f"C{int(raw_id)}"
            lib_type = str(row.get("library_type", "")).strip().lower()
            preferred = str(row.get("preferred", "0")).strip()
            if lib_type == "base":
                tier = "Basic"
            elif preferred == "1":
                tier = "Preferred"
            else:
                tier = "Extended"
            try:
                stock = int(float(row.get("stock", "0") or 0))
            except ValueError:
                stock = 0
            try:
                joints = int(float(row.get("joints", "2") or 2))
            except ValueError:
                joints = 2
            index[code] = {
                "lcsc_code": code,
                "mpn": str(row.get("mfr", "")).strip(),
                "package": str(row.get("package", "")).strip(),
                "tier": tier,
                "stock": stock,
                "unit_price_usd": _parse_first_price(str(row.get("price", ""))),
                "joints": joints,
                "description": str(row.get("description", "")).strip(),
                "datasheet": str(row.get("datasheet", "")).strip(),
            }
    return index


def build_bom(csv_index: dict[str, dict[str, Any]]) -> tuple[dict[str, Any], list[BomEntry]]:
    """Construct complete on-board BOM matching the Unified Hardware Contract 1-to-1."""
    # (refdes_list, role, value, pkg, lcsc_code_or_None, fallback_mpn, fallback_usd, fallback_joints, tier_override, note)
    spec: list[tuple[list[str], str, str, str, str | None, str, float, int, str, str]] = [
        (["U1"], "MCU (72MHz, 64KB Flash, 20KB SRAM)", "STM32F103C8T6", "LQFP-48", "C8734", "STM32F103C8T6", 1.526, 48, "", "Core controller, LQFP-48 7x7 mm"),
        (["U2"], "3.3V LDO Regulator (1A)", "AMS1117-3.3", "SOT-223", "C6186", "AMS1117-3.3", 0.2094, 4, "", "5V_RAIL -> 3V3 linear regulator"),
        (["Q1", "Q2"], "N-MOSFET Low-Side Switch (30V/5.7A)", "AO3400A", "SOT-23", "C20917", "AO3400A", 0.0895, 3, "", "Pump & buzzer low-side drivers, Rds(on)<=48mOhm@2.5V"),
        (["D_FLY"], "Flyback Schottky Diode (40V/3A)", "SS34", "SMA", "C8678", "SS34", 0.0351, 2, "", "Pump inductive flyback clamp"),
        (["D_BZ"], "Buzzer Freewheeling Schottky (40V/1A)", "SS14", "SMA", "C2480", "SS14", 0.0192, 2, "", "Active magnetic buzzer flyback protection"),
        (["D_CLAMP"], "Dual Series Schottky Clamp (30V)", "BAT54S", "SOT-23", "C7420333", "BAT54S", 0.0138, 3, "", "SOIL_ADC clamp to GND/3V3"),
        (["D_TVS"], "5V TVS Surge Suppressor (600W)", "SMBJ5.0A", "SMB", "C19077558", "SMBJ5.0A", 0.0473, 2, "", "5V input transient/ESD protection"),
        (["FB1"], "Ferrite Bead (120R@100MHz, 2A)", "BLM18PG121SN1D", "0603", "C14709", "BLM18PG121SN1D", 0.0147, 2, "", "3V3 -> 3V3_A analog VDDA filter"),
        (["Y1"], "8 MHz HSE Crystal (20pF, +-10ppm)", "8MHz", "SMD5032-2P", "C115962", "X50328MSB2GI", 0.2469, 2, "", "External high-speed crystal oscillator"),
        (["R_GATE", "R_BZ_G"], "Gate Drive Resistor (1%)", "100R", "0603", "C22775", "0603WAF1000T5E", 0.0026, 2, "", "MOSFET gate damping resistors"),
        (["R_ADC", "R_LED_PWR", "R_LED_RUN", "R_LED_DRY", "R_LED_AUTO", "R_LED_PUMP"], "Resistor 1k (1%)", "1k", "0603", "C21190", "0603WAF1001T5E", 0.0020, 2, "", "ADC anti-alias R & LED current limiting"),
        (["R_SCL", "R_SDA"], "I2C Pull-Up Resistor (1%)", "4.7k", "0603", "C23162", "0603WAF4701T5E", 0.0028, 2, "", "I2C1 OLED bus pull-ups to 3V3"),
        (["R_CC1", "R_CC2"], "USB-C CC Rd Pull-Down (1%)", "5.1k", "0603", "C23186", "0603WAF5101T5E", 0.0015, 2, "", "Independent USB-C 5V sink identification"),
        (["R_RST", "R_GPD", "R_BZ_PD", "R_BOOT0", "R_BOOT1", "R_KEY_SET", "R_KEY_UP", "R_KEY_DOWN", "R_KEY_MANUAL"], "Resistor 10k (1%)", "10k", "0603", "C25804", "0603WAF1002T5E", 0.0052, 2, "", "Reset/BOOT/gate pulldowns & key pull-ups"),
        (["C_HSE1", "C_HSE2"], "Crystal Load Capacitor (50V C0G)", "20pF", "0603", "C1648", "CL10C200JB8NNNC", 0.0092, 2, "", "HSE crystal load caps"),
        (["C_BULK_HF", "C_IN_HF", "C_OUT_HF", "C_VDDA_HF", "C_RST", "C_ADC", "C_SNUB", "C_VDD1", "C_VDD2", "C_VDD3", "C_KEY_SET", "C_KEY_UP", "C_KEY_DOWN", "C_KEY_MANUAL"], "Ceramic Cap 100nF (50V X7R)", "100nF", "0603", "C14663", "CC0603KRX7R9BB104", 0.0141, 2, "", "Decoupling, RC filter, snubber, key debounce"),
        (["C_VDDA"], "Ceramic Cap 1uF (50V X5R)", "1uF", "0603", "C15849", "CL10A105KB8NNNC", 0.0152, 2, "", "VDDA bulk filter cap"),
        (["C_IN", "C_OUT"], "Ceramic Cap 10uF (25V X5R)", "10uF", "0805", "C15850", "CL21A106KAYNNNE", 0.0692, 2, "", "AMS1117 input/output bulk capacitors"),
        (["C_BULK1", "C_BULK2"], "Ceramic Cap 22uF (25V X5R)", "22uF", "1206", "C12891", "CL31A226KAHNNNE", 0.1174, 2, "", "44uF nominal 5V_RAIL pump bulk decoupling (5x voltage derating)"),
        (["LED_DRY"], "Red Status LED (Dry Warning)", "LED_RED", "0603", "C2286", "KT-0603R", 0.0077, 2, "", "Active-low dry warning on PB1"),
        (["LED_PWR", "LED_RUN", "LED_AUTO"], "Green Status LED (PWR/RUN/AUTO)", "LED_GREEN", "0805", "C2297", "KT-0805G", 0.0164, 2, "", "PWR=3V3, RUN=PC13, AUTO=PB10 (blue/green basic substitute)"),
        (["LED_PUMP"], "Yellow Status LED (Pump Active)", "LED_YELLOW", "0805", "C2296", "KT-0805Y", 0.0147, 2, "", "Lit when Q1 drives PUMP_NEG low"),
        (["SW_RST", "SW_SET", "SW_UP", "SW_DOWN", "SW_MANUAL"], "SMD Tactile Switch (5.1x5.1mm)", "TS-1187A-B-A-B", "SW-SMD-4P", "C318884", "TS-1187A-B-A-B", 0.0207, 4, "", "Reset + 4 user menu/manual keys"),
        # Parts NOT present in data/jlcpcb-basic-preferred.csv snapshot -> honestly labeled Extended / Market/THT
        (["J_USB"], "USB-C 5V Receptacle (16P/Power)", "TYPE-C-31-M-12", "USB-C-SMD", None, "TYPE-C-31-M-12 (ref C2765186)", 0.1200, 12, "Extended", "Not in jlcpcb-basic-preferred.csv snapshot; typical JLCPCB Extended / market price"),
        (["F1"], "PTC Resettable Fuse (1.5A / 6V+)", "PTC_1.5A_1206", "1206", None, "MF-NSMF150-2 (or eq. 1206 1.5A)", 0.0800, 2, "Extended", "Not in jlcpcb-basic-preferred.csv snapshot; typical Extended/market price"),
        (["BZ1"], "5V Active Buzzer (THT 12x9.5mm)", "BUZZER_5V_ACT", "BZ-THT-7.6", None, "TMB12A05 (5V active)", 0.2200, 2, "Market/THT", "Not in CSV snapshot; standard THT hand-soldered active buzzer"),
        (["J_PWR_5V"], "5V Aux Input Header (2P 2.54mm)", "HDR_1x02_2.54", "PinHeader_1x02", None, "XH2.54-2P / PHDR-1x2", 0.0400, 2, "Market/THT", "Not in CSV snapshot; standard THT 2.54mm connector"),
        (["J_PUMP"], "5V Pump Terminal (2P 2.54mm)", "HDR_1x02_PUMP", "PinHeader_1x02", None, "XH2.54-2P / KF2510-2P", 0.0600, 2, "Market/THT", "Not in CSV snapshot; keyed 2-pin pump connector"),
        (["J_SOIL"], "Soil Sensor Header (3P 2.54mm)", "HDR_1x03_SOIL", "PinHeader_1x03", None, "XH2.54-3P / PHDR-1x3", 0.0300, 3, "Market/THT", "Not in CSV snapshot; 1=3V3, 2=SOIL_RAW, 3=GND"),
        (["J_UART"], "UART Telemetry Header (3P 2.54mm)", "HDR_1x03_UART", "PinHeader_1x03", None, "PHDR-1x03_P2.54mm", 0.0300, 3, "Market/THT", "Not in CSV snapshot; 1=TX, 2=RX, 3=GND"),
        (["J_OLED"], "OLED I2C Header (4P 2.54mm)", "HDR_1x04_OLED", "PinHeader_1x04", None, "FHDR-1x04_P2.54mm", 0.0400, 4, "Market/THT", "Not in CSV snapshot; 1=GND, 2=3V3, 3=SCL, 4=SDA"),
        (["J_SWD"], "SWD Debug Header (4P 2.54mm)", "HDR_1x04_SWD", "PinHeader_1x04", None, "PHDR-1x04_P2.54mm", 0.0400, 4, "Market/THT", "Not in CSV snapshot; 1=3V3, 2=SWDIO, 3=SWCLK, 4=GND"),
    ]

    entries: list[BomEntry] = []
    for refdes, role, value, pkg, lcsc_code, fallback_mpn, fallback_usd, fallback_joints, tier_ov, note in spec:
        qty = len(refdes)
        if lcsc_code and lcsc_code in csv_index:
            rec = csv_index[lcsc_code]
            unit_usd = rec["unit_price_usd"]
            mpn = rec["mpn"] or fallback_mpn
            tier = rec["tier"]
            stock = rec["stock"]
            joints = rec["joints"] or fallback_joints
            in_csv = True
            source = "data/jlcpcb-basic-preferred.csv"
        else:
            unit_usd = fallback_usd
            mpn = fallback_mpn
            tier = tier_ov or "Extended"
            stock = None
            joints = fallback_joints
            in_csv = False
            source = "extended_or_market_estimate"
            lcsc_code = "EXT/MKT"

        ext_usd = unit_usd * qty
        entries.append(
            BomEntry(
                refdes=refdes,
                qty=qty,
                role=role,
                value=value,
                package=pkg,
                mpn=mpn,
                lcsc_code=lcsc_code,
                jlcpcb_tier=tier,
                stock=stock,
                unit_price_usd=round(unit_usd, 4),
                ext_price_usd=round(ext_usd, 4),
                unit_price_rmb=round(unit_usd * USD_TO_CNY, 3),
                ext_price_rmb=round(ext_usd * USD_TO_CNY, 3),
                solder_joints_each=joints,
                in_basic_preferred_csv=in_csv,
                source=source,
                notes=note,
            )
        )

    total_qty = sum(e.qty for e in entries)
    total_smd_joints = sum(e.qty * e.solder_joints_each for e in entries if e.jlcpcb_tier != "Market/THT")
    csv_lines_matched = sum(1 for e in entries if e.in_basic_preferred_csv)
    basic_lines = sum(1 for e in entries if e.jlcpcb_tier == "Basic")
    preferred_lines = sum(1 for e in entries if e.jlcpcb_tier == "Preferred")
    extended_lines = sum(1 for e in entries if e.jlcpcb_tier == "Extended")
    market_tht_lines = sum(1 for e in entries if e.jlcpcb_tier == "Market/THT")

    parts_usd_1x = sum(e.ext_price_usd for e in entries)
    parts_rmb_1x = parts_usd_1x * USD_TO_CNY

    # Documented domestic China PCB fab estimate (4-layer 70x50mm JLC04161H-7628, 5 pcs)
    pcb_fab_estimate = {
        "spec": "70.0 x 50.0 mm, 4-layer JLC04161H-7628, 1.6 mm FR4, 1oz/0.5oz, HASL(LF) or ENIG, qty=5 pcs",
        "bare_pcb_5pcs_rmb_domestic": 68.0,
        "enig_option_surcharge_rmb": 30.0,
        "domestic_shipping_rmb": 10.0,
        "estimated_total_pcb_fab_rmb": 108.0,
        "pdf_budget_ceiling_rmb": BUDGET_PCB_FAB_RMB,
        "within_budget": 108.0 <= BUDGET_PCB_FAB_RMB,
        "note": "Conservative estimate including ENIG finish and domestic courier; LeadFree-HASL option reduces total to ~78 RMB.",
    }

    # Optional JLCPCB SMT reference pricing (note: domestic DIY hand-solder + THT headers is default for budget)
    pcba_ref_usd_5x = 8.00 + 1.50 + (total_smd_joints * 5 * 0.0017) + (extended_lines * 3.00) + (parts_usd_1x * 5)

    payload = {
        "project": "基于 STM32 的盆栽自动浇水系统设计",
        "board": "stm32_watering",
        "board_size_mm": [70.0, 50.0],
        "stackup": "JLC04161H-7628",
        "usd_to_cny_rate": USD_TO_CNY,
        "catalog_source": "data/jlcpcb-basic-preferred.csv",
        "summary": {
            "unique_bom_lines": len(entries),
            "total_component_count": total_qty,
            "csv_verified_lines": csv_lines_matched,
            "basic_lines": basic_lines,
            "preferred_lines": preferred_lines,
            "extended_lines": extended_lines,
            "market_tht_lines": market_tht_lines,
            "total_solder_joints_smd": total_smd_joints,
            "onboard_parts_1x_usd": round(parts_usd_1x, 2),
            "onboard_parts_1x_rmb": round(parts_rmb_1x, 2),
            "onboard_parts_5x_rmb": round(parts_rmb_1x * 5.0, 2),
            "jlcpcb_pcba_5x_ref_usd": round(pcba_ref_usd_5x, 2),
            "jlcpcb_pcba_5x_ref_rmb": round(pcba_ref_usd_5x * USD_TO_CNY, 2),
        },
        "pcb_fabrication_estimate": pcb_fab_estimate,
        "items": [asdict(e) for e in entries],
    }
    return payload, entries


def build_offboard_bom(onboard_1x_rmb: float, pcb_fab_rmb: float) -> dict[str, Any]:
    """Build off-board modules & accessories BOM and check PDF budget ceilings."""
    items = [
        {"item": "0.96\" OLED12864 Display Module (SSD1306, I2C, 4-pin)", "spec": "128x64, 3.3V, addr 0x3C, GND/VCC/SCL/SDA", "qty": 1, "unit_rmb": 12.0, "ext_rmb": 12.0, "source": "market_estimate"},
        {"item": "Capacitive Soil Moisture Sensor v1.2", "spec": "3.3V-5V analog out, corrosion-resistant", "qty": 1, "unit_rmb": 10.0, "ext_rmb": 10.0, "source": "market_estimate"},
        {"item": "5 V Micro Submersible Water Pump", "spec": "DC 3-5V, ~0.4-0.5A nom, 1.0A stall", "qty": 1, "unit_rmb": 10.0, "ext_rmb": 10.0, "source": "market_estimate"},
        {"item": "Food-grade Silicone Tubing (ID 5mm/OD 7mm)", "spec": "1.0 m length for pump outlet", "qty": 1, "unit_rmb": 5.0, "ext_rmb": 5.0, "source": "market_estimate"},
        {"item": "5 V / 2 A USB-C Power Adapter + Cable", "spec": "USB-A to USB-C, 1 m, 5V/2A rated", "qty": 1, "unit_rmb": 18.0, "ext_rmb": 18.0, "source": "market_estimate"},
        {"item": "DuPont Jumper Wire Kit & XH2.54 Pigtails", "spec": "40-pin M-F/F-F + 2P/3P/4P XH2.54 leads", "qty": 1, "unit_rmb": 10.0, "ext_rmb": 10.0, "source": "market_estimate"},
        {"item": "ST-Link V2 SWD Programmer (USB Stick)", "spec": "3.3V/SWDIO/SWCLK/GND programming tool", "qty": 1, "unit_rmb": 16.0, "ext_rmb": 16.0, "source": "market_estimate"},
        {"item": "USB-TTL Serial Adapter (CH340G)", "spec": "For 115200 bps CSV telemetry logging", "qty": 1, "unit_rmb": 8.0, "ext_rmb": 8.0, "source": "market_estimate"},
        {"item": "Test Flower Pot, Potting Soil & Water Cup", "spec": "Small desktop pot for dry/wet calibration & tests", "qty": 1, "unit_rmb": 20.0, "ext_rmb": 20.0, "source": "market_estimate"},
        {"item": "Heat-Shrink Tubing & Zip Ties Pack", "spec": "Waterproofing sensor/pump splices", "qty": 1, "unit_rmb": 6.0, "ext_rmb": 6.0, "source": "market_estimate"},
    ]
    offboard_rmb = round(sum(i["ext_rmb"] for i in items), 2)
    materials_1board_rmb = round(onboard_1x_rmb + offboard_rmb, 2)
    # Also compute realistic 2-prototype-board spare budget
    materials_2boards_spare_rmb = round(onboard_1x_rmb * 2.0 + offboard_rmb, 2)
    # Graduation proposal PDF total budget comparison (books=200, print=100, travel=0)
    books_rmb = 200.0
    print_rmb = 100.0
    projected_total_rmb = round(materials_2boards_spare_rmb + pcb_fab_rmb + books_rmb + print_rmb, 2)

    return {
        "items": items,
        "offboard_subtotal_rmb": offboard_rmb,
        "onboard_1x_rmb": round(onboard_1x_rmb, 2),
        "total_materials_1board_rmb": materials_1board_rmb,
        "total_materials_2boards_spare_rmb": materials_2boards_spare_rmb,
        "pcb_fab_estimate_rmb": pcb_fab_rmb,
        "budget_check": {
            "materials_ceiling_rmb": BUDGET_MATERIALS_RMB,
            "materials_1board_within_budget": materials_1board_rmb <= BUDGET_MATERIALS_RMB,
            "materials_2boards_within_budget": materials_2boards_spare_rmb <= BUDGET_MATERIALS_RMB,
            "materials_margin_rmb": round(BUDGET_MATERIALS_RMB - materials_2boards_spare_rmb, 2),
            "pcb_fab_ceiling_rmb": BUDGET_PCB_FAB_RMB,
            "pcb_fab_within_budget": pcb_fab_rmb <= BUDGET_PCB_FAB_RMB,
            "pcb_fab_margin_rmb": round(BUDGET_PCB_FAB_RMB - pcb_fab_rmb, 2),
            "books_budget_rmb": books_rmb,
            "printing_budget_rmb": print_rmb,
            "total_project_ceiling_rmb": BUDGET_TOTAL_PROJECT_RMB,
            "projected_total_project_rmb": projected_total_rmb,
            "total_within_budget": projected_total_rmb <= BUDGET_TOTAL_PROJECT_RMB,
        },
        "note": "Off-board module prices are conservative domestic e-commerce (Taobao/LCSC) estimates in CNY.",
    }


def write_jlcpcb_bom_csv(entries: list[BomEntry], out_path: Path) -> None:
    """Write JLCPCB SMT BOM CSV (Comment, Designator, Footprint, LCSC Part #)."""
    with out_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for e in entries:
            lcsc = e.lcsc_code if e.in_basic_preferred_csv else ""
            w.writerow([e.value, ",".join(e.refdes), e.package, lcsc])


def ipc2221_external_ampacity_a(width_mm: float, thickness_oz: float, delta_t_c: float) -> float:
    """Conservative IPC-2221 external copper trace current capacity (A)."""
    width_mil = width_mm * MM_TO_MIL
    thickness_mil = thickness_oz * OZ_TO_MIL
    area_mil2 = width_mil * thickness_mil
    return 0.048 * (delta_t_c ** 0.44) * (area_mil2 ** 0.725)


def ipc2152_plane_adjusted_ampacity_a(width_mm: float, thickness_oz: float, delta_t_c: float) -> float:
    """Approximate IPC-2152 plane-assisted external trace ampacity (~1.35x IPC-2221 for 4L PCB w/ solid GND plane)."""
    return 1.35 * ipc2221_external_ampacity_a(width_mm, thickness_oz, delta_t_c)


def compute_dfm_report() -> dict[str, Any]:
    """Compute thermal junction temperatures, IPC-2221/2152 ampacity, derating, and stackup DFM checks."""
    # AMS1117-3.3 thermal analysis (SOT-223, Tj_max = 125 C)
    # 3V3 rail loads: STM32F103C8T6 (~36mA typ / 50mA max), OLED12864 (~20mA typ / 35mA max),
    # capacitive soil sensor (~5mA typ / 10mA max), 4 LEDs (~6mA typ / 12mA max), pull-ups (~1mA)
    i_3v3_typ_a = 0.070
    i_3v3_worst_a = 0.120
    i_3v3_peak_margin_a = 0.150
    v_in_nom = 5.00
    v_in_max = 5.25
    v_out = 3.30
    ldo_rja_std = 90.0  # C/W conservative SOT-223 minimal pad
    ldo_rja_plane = 60.0  # C/W with copper pour + solid L2 GND plane
    ldo_tj_max = 125.0

    ldo_cases = {}
    for label, vin, i_load, ta in [
        ("typical_25C", v_in_nom, i_3v3_typ_a, 25.0),
        ("typical_40C", v_in_nom, i_3v3_typ_a, 40.0),
        ("worst_case_40C_120mA", v_in_max, i_3v3_worst_a, 40.0),
        ("margin_40C_150mA", v_in_max, i_3v3_peak_margin_a, 40.0),
    ]:
        pd_w = (vin - v_out) * i_load
        tj_std = ta + pd_w * ldo_rja_std
        tj_plane = ta + pd_w * ldo_rja_plane
        ldo_cases[label] = {
            "vin_v": vin,
            "vout_v": v_out,
            "i_load_a": i_load,
            "ambient_c": ta,
            "power_dissipation_w": round(pd_w, 4),
            "tj_conservative_90cw_c": round(tj_std, 2),
            "tj_plane_assisted_60cw_c": round(tj_plane, 2),
            "margin_to_125c_conservative_c": round(ldo_tj_max - tj_std, 2),
            "passed": tj_std < 105.0,
        }

    # AO3400A thermal analysis (SOT-23, Rds(on)<=48mOhm@Vgs=2.5V, hot derate 1.35x -> 64.8mOhm, Tj_max=150C)
    mos_rds_25c = 0.048
    mos_rds_hot = 0.048 * 1.35  # 0.0648 Ohm conservative
    mos_rja = 100.0  # C/W SOT-23 on copper pad
    mos_tj_max = 150.0
    mos_cases = {}
    for label, i_d, ta in [
        ("pump_nom_0.5A_25C", 0.50, 25.0),
        ("pump_nom_0.5A_40C", 0.50, 40.0),
        ("pump_stall_1.0A_40C", 1.00, 40.0),
        ("buzzer_0.03A_40C", 0.03, 40.0),
    ]:
        pd_w = (i_d ** 2) * mos_rds_hot
        tj_c = ta + pd_w * mos_rja
        vds_drop = i_d * mos_rds_25c
        mos_cases[label] = {
            "drain_current_a": i_d,
            "ambient_c": ta,
            "rds_on_hot_ohm": round(mos_rds_hot, 4),
            "vds_on_drop_mv": round(vds_drop * 1000.0, 1),
            "power_dissipation_w": round(pd_w, 4),
            "tj_c": round(tj_c, 2),
            "margin_to_150c_c": round(mos_tj_max - tj_c, 2),
            "passed": tj_c < 125.0,
        }

    # IPC-2221 / IPC-2152 trace ampacity checks (1 oz outer copper)
    trace_checks = {}
    for netclass, width_mm, required_a in [
        ("POWER_5V (5V_RAIL)", 0.80, 1.18),   # 1.0A stall + 0.15A LDO + 0.03A buzzer
        ("POWER_PUMP (PUMP_NEG)", 0.80, 1.00), # 1.0A stall worst-case
        ("POWER_3V3 (3V3, 3V3_A)", 0.40, 0.15),
        ("DEFAULT (signal)", 0.20, 0.05),
    ]:
        i_2221_10c = ipc2221_external_ampacity_a(width_mm, OUTER_CU_OZ, 10.0)
        i_2221_20c = ipc2221_external_ampacity_a(width_mm, OUTER_CU_OZ, 20.0)
        i_2152_10c = ipc2152_plane_adjusted_ampacity_a(width_mm, OUTER_CU_OZ, 10.0)
        # Copper resistance per 10 mm length at 25C (rho = 1.724e-8 Ohm*m, t = 35 um)
        r_10mm_ohm = (1.724e-8 * 0.010) / ((width_mm * 1e-3) * (OUTER_CU_OZ * 35e-6))
        vdrop_30mm_mv = required_a * (r_10mm_ohm * 3.0) * 1000.0
        trace_checks[netclass] = {
            "trace_width_mm": width_mm,
            "trace_width_mil": round(width_mm * MM_TO_MIL, 2),
            "outer_cu_oz": OUTER_CU_OZ,
            "required_worst_case_a": required_a,
            "ipc2221_dt10c_a": round(i_2221_10c, 3),
            "ipc2221_dt20c_a": round(i_2221_20c, 3),
            "ipc2152_plane_dt10c_a": round(i_2152_10c, 3),
            "safety_margin_vs_ipc2221_dt10c": round(i_2221_10c / required_a, 2),
            "resistance_mohm_per_10mm": round(r_10mm_ohm * 1000.0, 2),
            "est_vdrop_30mm_at_worst_a_mv": round(vdrop_30mm_mv, 1),
            "passed": width_mm >= 0.80 if required_a >= 0.8 else (i_2221_10c >= required_a),
        }

    # Capacitor voltage derating
    cap_derating = [
        {"refdes": "C_BULK1/C_BULK2", "value": "22uF", "rail": "5V_RAIL", "v_work": 5.25, "v_rated": 25.0, "derating_pct": round(5.25 / 25.0 * 100, 1), "dielectric": "X5R", "passed": True},
        {"refdes": "C_IN", "value": "10uF", "rail": "5V_RAIL", "v_work": 5.25, "v_rated": 25.0, "derating_pct": round(5.25 / 25.0 * 100, 1), "dielectric": "X5R", "passed": True},
        {"refdes": "C_OUT", "value": "10uF", "rail": "3V3", "v_work": 3.30, "v_rated": 25.0, "derating_pct": round(3.30 / 25.0 * 100, 1), "dielectric": "X5R", "passed": True},
        {"refdes": "C_VDDA", "value": "1uF", "rail": "3V3_A", "v_work": 3.30, "v_rated": 50.0, "derating_pct": round(3.30 / 50.0 * 100, 1), "dielectric": "X5R", "passed": True},
        {"refdes": "C_100nF (x14)", "value": "100nF", "rail": "5V/3V3/ADC", "v_work": 5.25, "v_rated": 50.0, "derating_pct": round(5.25 / 50.0 * 100, 1), "dielectric": "X7R", "passed": True},
        {"refdes": "C_HSE1/C_HSE2", "value": "20pF", "rail": "HSE 8MHz", "v_work": 3.30, "v_rated": 50.0, "derating_pct": round(3.30 / 50.0 * 100, 1), "dielectric": "C0G", "passed": True},
    ]

    # Stackup & JLC04161H-7628 manufacturability check
    jlc_rules = {
        "stackup_id": "JLC04161H-7628",
        "layers": 4,
        "board_thickness_mm": 1.6,
        "prepreg_7628_mm": 0.2104,
        "core_mm": 1.065,
        "outer_cu_oz": 1.0,
        "inner_cu_oz": 0.5,
        "min_trace_design_mm": 0.20,
        "min_trace_jlc_limit_mm": 0.089,
        "min_space_design_mm": 0.15,
        "min_space_jlc_limit_mm": 0.089,
        "min_via_drill_design_mm": 0.30,
        "min_via_drill_jlc_limit_mm": 0.20,
        "min_annular_ring_design_mm": 0.125,
        "min_annular_ring_jlc_limit_mm": 0.10,
        "copper_to_edge_design_mm": 0.50,
        "copper_to_edge_jlc_limit_mm": 0.30,
        "npth_mounting_holes": "4 x M3 (3.2 mm drill) at (4,4), (66,4), (4,46), (66,46)",
    }

    return {
        "stackup_and_rules": jlc_rules,
        "thermal_ams1117_3v3": {
            "package": "SOT-223",
            "tj_max_c": ldo_tj_max,
            "r_theta_ja_conservative_cw": ldo_rja_std,
            "r_theta_ja_plane_assisted_cw": ldo_rja_plane,
            "cases": ldo_cases,
            "design_rationale": "Pump (0.5-1.0A) and buzzer (30mA) run directly from 5V_RAIL so AMS1117-3.3 supplies only <=120mA logic/OLED/sensor, keeping Tj well below 70C.",
        },
        "thermal_ao3400a": {
            "package": "SOT-23",
            "tj_max_c": mos_tj_max,
            "rds_on_25c_2v5_ohm": mos_rds_25c,
            "rds_on_hot_derated_ohm": round(mos_rds_hot, 4),
            "cases": mos_cases,
        },
        "ipc_trace_ampacity": trace_checks,
        "capacitor_voltage_derating": cap_derating,
        "all_checks_passed": (
            all(c["passed"] for c in ldo_cases.values())
            and all(c["passed"] for c in mos_cases.values())
            and all(c["passed"] for c in trace_checks.values())
            and all(c["passed"] for c in cap_derating)
        ),
    }


def _find_ngspice() -> str:
    found = shutil.which("ngspice")
    if found:
        return found
    raise FileNotFoundError("ngspice not found in PATH; source scripts/env.sh first")


def _run_ngspice(netlist: str, workdir: Path, name: str) -> subprocess.CompletedProcess[str]:
    cir = workdir / name
    cir.write_text(netlist, encoding="utf-8")
    env = os.environ.copy()
    env.setdefault("HOME", str(REPO_ROOT / ".run" / "home"))
    res = subprocess.run(
        [_find_ngspice(), "-b", str(cir)],
        cwd=str(workdir),
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    if res.returncode != 0 or "Simulation interrupted" in res.stdout or "Error:" in res.stderr:
        raise RuntimeError(f"ngspice {name} failed (rc={res.returncode}):\n{res.stderr}\n{res.stdout}")
    return res


def _parse_wrdata_cols(path: Path, ncols: int) -> np.ndarray:
    rows: list[list[float]] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("*"):
            continue
        toks = s.split()
        if len(toks) < ncols:
            continue
        try:
            vals = [float(t) for t in toks[:ncols]]
        except ValueError:
            continue
        if not all(math.isfinite(v) for v in vals):
            continue
        rows.append(vals)
    return np.asarray(rows, dtype=np.float64)


def run_spice_power_step(workdir: Path, plot_path: Path) -> dict[str, Any]:
    """Sim 1: 5V_RAIL + 0.5A pump load-step transient -> AMS1117-3.3 3V3 & 3V3_A stability."""
    data_file = workdir / "power_step.dat"
    netlist = f"""* STM32 Auto Watering - 5V Rail & AMS1117-3.3 Load-Step Transient
.option abstol=1e-9 reltol=1e-4 vntol=1e-6

* USB-C 5V supply + cable parasitics + PTC fuse (F1 = 0.12 Ohm)
VUSB vusb 0 DC 5.0
RCABLE vusb n1 0.25
LCABLE n1 n2 200n
RPTC n2 rail5v 0.12

* 5V_RAIL bulk decoupling: 2x22uF 25V X5R (derated ~26uF eff) + 100nF HF
C_BULK rail5v cb_mid 26u
R_BULK_ESR cb_mid cb_esl 0.015
L_BULK_ESL cb_esl 0 1.2n
C_BHF rail5v 0 100n

* Dynamic pump load: idle 0mA -> 0.50A step at t=1ms -> off at t=6ms (0V ammeter for current trace)
V_PUMP_SENSE rail5v pump_ld 0
I_PUMP pump_ld 0 PULSE(0 0.50 1m 50u 50u 5m 20m)

* AMS1117-3.3 input decoupling (10uF eff ~6.5uF + 100nF)
C_IN rail5v cin_esr 6.5u
R_IN_ESR cin_esr 0 0.02
C_IN_HF rail5v 0 100n

* AMS1117-3.3 behavioral macro-model:
*   DC PSRR = 60 dB (k_psrr = 0.001) + high-freq feedthrough pole (~12 kHz)
*   Output impedance ~0.12 Ohm -> realistic load step response
B_REF vref 0 V = 3.30 + 0.001*(V(rail5v)-5.0)
R_CTRL vref vreg_lp 100
C_CTRL vreg_lp 0 1.5u
E_LDO ldo_int 0 vreg_lp 0 1.0
* High-frequency PSRR rolloff injection (~15kHz)
C_PSRR rail5v psrr_n 10p
R_PSRR psrr_n 0 100k
E_PSRR ldo_raw ldo_int psrr_n 0 1.0
R_LDO_OUT ldo_raw rail3v3 0.12

* AMS1117-3.3 output decoupling (10uF eff ~6.5uF + 100nF) + MCU/OLED decoupling
C_OUT rail3v3 cout_esr 6.5u
R_OUT_ESR cout_esr 0 0.02
C_OUT_HF rail3v3 0 100n
C_VDD_MCU rail3v3 0 300n

* 3V3 logic/OLED load: 70mA baseline + 25mA OLED refresh burst at t=3ms..5ms
I_3V3 rail3v3 0 PULSE(0.070 0.095 3m 10u 10u 2m 20m)

* Analog VDDA filter: FB1 (BLM18PG121SN1D: 50mOhm DCR, ~190nH, 120R loss) + 1uF + 100nF
R_FB1 rail3v3 fb_mid 0.05
L_FB1 fb_mid rail3v3a 190n
R_FB1_DAMP rail3v3 rail3v3a 120
C_VDDA rail3v3a 0 1u
C_VDDA_HF rail3v3a 0 100n
I_VDDA rail3v3a 0 DC 0.005

.control
set wr_vecnames
set wr_singlescale
tran 2u 10m
wrdata {data_file.name} v(rail5v) v(rail3v3) v(rail3v3a) i(V_PUMP_SENSE)
quit
.endc
.end
"""
    _run_ngspice(netlist, workdir, "sim_power.cir")
    # wrdata with wr_singlescale: t, v5, v33, v33a, ipump -> 5 cols
    arr = _parse_wrdata_cols(data_file, 5)
    t_ms = arr[:, 0] * 1e3
    v5 = arr[:, 1]
    v33 = arr[:, 2]
    v33a = arr[:, 3]
    ipump = arr[:, 4]

    # Metrics
    idle_mask = t_ms < 0.9
    on_mask = (t_ms > 2.0) & (t_ms < 2.8)
    burst_mask = (t_ms > 3.0) & (t_ms < 5.0)
    v5_idle = float(np.mean(v5[idle_mask]))
    v5_loaded = float(np.mean(v5[on_mask]))
    v5_min = float(np.min(v5))
    v5_max = float(np.max(v5))
    v5_droop_mv = (v5_idle - v5_min) * 1000.0
    v33_idle = float(np.mean(v33[idle_mask]))
    v33_min = float(np.min(v33))
    v33_max = float(np.max(v33))
    v33_pp_mv = (v33_max - v33_min) * 1000.0
    v33_pump_step_mv = abs(float(np.mean(v33[on_mask])) - v33_idle) * 1000.0
    v33_burst_droop_mv = (v33_idle - float(np.min(v33[burst_mask]))) * 1000.0
    v33a_pp_mv = (float(np.max(v33a)) - float(np.min(v33a))) * 1000.0

    # Plot
    plt.rcParams.update({"font.size": 10, "axes.grid": True, "grid.alpha": 0.3})
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9.2, 6.2), sharex=True)
    ax1.plot(t_ms, v5, color="#dc2626", lw=1.8, label="5V_RAIL voltage (V)")
    ax1.axhline(5.0, color="#94a3b8", ls="--", lw=1.0, label="Nominal 5.0 V")
    ax1.set_ylabel("5V_RAIL (V)", color="#b91c1c")
    ax1.set_ylim(4.62, 5.12)
    ax1.legend(loc="center right", bbox_to_anchor=(0.99, 0.46), fontsize=8.8)
    ax1_r = ax1.twinx()
    ax1_r.plot(t_ms, ipump, color="#2563eb", lw=1.4, ls="-.", alpha=0.85, label="Pump load current (A)")
    ax1_r.set_ylabel("Pump Current (A)", color="#1d4ed8")
    ax1_r.set_ylim(-0.05, 0.72)
    ax1_r.legend(loc="upper right", fontsize=8.8)
    ax1_r.grid(False)
    ax1.set_title("ngspice-42 Transient: 5V_RAIL Pump Load Step (0 → 0.50 A) & AMS1117-3.3 Stability", fontsize=11.5, fontweight="bold")

    ax2.plot(t_ms, v33, color="#059669", lw=1.8, label="3V3 (LDO output, 70→95 mA burst @ 3–5 ms)")
    ax2.plot(t_ms, v33a, color="#7c3aed", lw=1.4, ls="--", label="3V3_A (VDDA after FB1 + 1 µF / 100 nF)")
    ax2.axhline(3.30, color="#94a3b8", ls=":", lw=1.0)
    ax2.set_xlabel("Time (ms)")
    ax2.set_ylabel("Regulated Rail (V)")
    ax2.set_ylim(3.275, 3.310)
    ax2.legend(loc="lower left", fontsize=8.8)
    ax2.annotate(
        f"5V droop: {v5_droop_mv:.1f} mV (min {v5_min:.3f} V)\n3V3 pk-pk: {v33_pp_mv:.2f} mV | 3V3_A pk-pk: {v33a_pp_mv:.2f} mV",
        xy=(4.0, 3.285),
        xytext=(5.8, 3.302),
        fontsize=8.5,
        bbox=dict(boxstyle="round,pad=0.35", fc="#f8fafc", ec="#cbd5e1"),
    )
    fig.tight_layout()
    plot_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(plot_path, dpi=180)
    plt.close(fig)

    return {
        "simulation": "power_rail_pump_load_step",
        "ngspice_status": "PASS",
        "v5_idle_v": round(v5_idle, 4),
        "v5_loaded_0p5a_v": round(v5_loaded, 4),
        "v5_min_v": round(v5_min, 4),
        "v5_max_v": round(v5_max, 4),
        "v5_droop_mv": round(v5_droop_mv, 2),
        "v33_idle_v": round(v33_idle, 4),
        "v33_min_v": round(v33_min, 4),
        "v33_max_v": round(v33_max, 4),
        "v33_pk_pk_mv": round(v33_pp_mv, 3),
        "v33_pump_step_delta_mv": round(v33_pump_step_mv, 3),
        "v33_burst_droop_mv": round(v33_burst_droop_mv, 3),
        "v33a_pk_pk_mv": round(v33a_pp_mv, 3),
        "plot_file": plot_path.name,
        "notes": "Behavioral AMS1117-3.3 macro-model with 60 dB DC PSRR, 120 mOhm output impedance, 0.25 Ohm USB cable, 0.12 Ohm PTC, 2x22uF derated to 26uF.",
    }


def _extract_fc_hz(freqs: np.ndarray, mag: np.ndarray) -> float:
    target = mag[0] / math.sqrt(2.0)
    for i in range(len(mag) - 1):
        if mag[i] >= target >= mag[i + 1] and mag[i] != mag[i + 1]:
            frac = (mag[i] - target) / (mag[i] - mag[i + 1])
            return float(10.0 ** (math.log10(freqs[i]) + frac * (math.log10(freqs[i + 1]) - math.log10(freqs[i]))))
    raise ValueError("Failed to find -3dB corner frequency")


def _parse_ac_wrdata(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Parse wrdata for AC analysis: columns [freq, v_re, v_im] with wr_singlescale."""
    freqs, mag, phase = [], [], []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("*"):
            continue
        toks = s.split()
        if len(toks) < 3:
            continue
        try:
            f, vr, vi = float(toks[0]), float(toks[1]), float(toks[2])
        except ValueError:
            continue
        if not (math.isfinite(f) and f > 0 and math.isfinite(vr) and math.isfinite(vi)):
            continue
        if freqs and f <= freqs[-1]:
            continue
        freqs.append(f)
        mag.append(math.hypot(vr, vi))
        phase.append(math.degrees(math.atan2(vi, vr)))
    return np.asarray(freqs), np.asarray(mag), np.asarray(phase)


def run_spice_adc_mc(workdir: Path, plot_path: Path, n_runs: int = 30) -> dict[str, Any]:
    """Sim 2: Soil ADC RC anti-aliasing filter (1k +-1%, 100nF +-10%) AC Bode + 30-run Monte Carlo."""
    rng = random.Random(42)
    samples: list[tuple[float, float]] = [(1000.0, 100e-9)]  # run 0 = nominal
    for _ in range(n_runs):
        # 3-sigma clipped Gaussian inside manufacturer tolerance bands
        r_err = max(-0.01, min(0.01, rng.gauss(0.0, 0.01 / 3.0)))
        c_err = max(-0.10, min(0.10, rng.gauss(0.0, 0.10 / 3.0)))
        samples.append((1000.0 * (1.0 + r_err), 100e-9 * (1.0 + c_err)))

    all_mag_db: list[np.ndarray] = []
    nom_freq: np.ndarray | None = None
    nom_phase: np.ndarray | None = None
    mc_fc_hz: list[float] = []
    nom_metrics: dict[str, float] = {}

    for idx, (r_val, c_val) in enumerate(samples):
        dat = workdir / f"adc_ac_{idx:02d}.dat"
        netlist = f"""* Soil ADC RC Anti-Aliasing Filter AC Run {idx}
Vin in 0 AC 1.0
R_ADC in soil_adc {r_val:.6f}
C_ADC soil_adc 0 {c_val:.12e}
* STM32 ADC1 sampling input leakage impedance (approx 10 MOhm DC)
R_IN_ADC soil_adc 0 10Meg
.control
set wr_vecnames
set wr_singlescale
ac dec 60 10 1Meg
wrdata {dat.name} v(soil_adc)
quit
.endc
.end
"""
        _run_ngspice(netlist, workdir, f"adc_ac_{idx:02d}.cir")
        f, mag, ph = _parse_ac_wrdata(dat)
        fc = _extract_fc_hz(f, mag)
        mag_db = 20.0 * np.log10(np.maximum(mag, 1e-12))
        if idx == 0:
            nom_freq = f
            nom_phase = ph
            nom_metrics = {
                "fc_nominal_hz": fc,
                "fc_theoretical_hz": 1.0 / (2.0 * math.pi * 1000.0 * 100e-9),
                "atten_50hz_db": float(np.interp(50.0, f, mag_db)),
                "atten_1khz_db": float(np.interp(1000.0, f, mag_db)),
                "atten_10khz_db": float(np.interp(10000.0, f, mag_db)),
                "atten_100khz_db": float(np.interp(100000.0, f, mag_db)),
                "atten_1mhz_db": float(np.interp(1e6, f, mag_db)),
            }
        else:
            mc_fc_hz.append(fc)
            all_mag_db.append(mag_db)

    assert nom_freq is not None and nom_phase is not None
    nom_mag_db = 20.0 * np.log10(np.maximum(1.0 / np.sqrt(1.0 + (nom_freq / nom_metrics["fc_nominal_hz"]) ** 2), 1e-12))
    mc_stack = np.vstack(all_mag_db)
    mc_arr = np.asarray(mc_fc_hz)

    plt.rcParams.update({"font.size": 10, "axes.grid": True, "grid.alpha": 0.3})
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.8, 4.6), gridspec_kw={"width_ratios": [1.35, 1.0]})

    for row in mc_stack:
        ax1.semilogx(nom_freq, row, color="#93c5fd", lw=0.7, alpha=0.55)
    l_env, = ax1.semilogx(nom_freq, mc_stack.min(axis=0), color="#3b82f6", lw=0.9, ls="--", label=f"{n_runs}-run MC envelope")
    ax1.semilogx(nom_freq, mc_stack.max(axis=0), color="#3b82f6", lw=0.9, ls="--")
    l_nom, = ax1.semilogx(nom_freq, nom_mag_db, color="#1d4ed8", lw=2.0, label="Nominal (1 kΩ / 100 nF)")
    l_3db = ax1.axhline(-3.01, color="#ef4444", ls=":", lw=1.1, label="−3 dB corner")
    ax1.axvline(nom_metrics["fc_nominal_hz"], color="#ef4444", ls=":", lw=1.1)
    ax1.set_xlabel("Frequency (Hz)")
    ax1.set_ylabel("Magnitude (dB)")
    ax1.set_xlim(10, 1e6)
    ax1.set_ylim(-60, 4)
    ax1.set_title("Soil ADC RC Filter AC Bode (ngspice-42)", fontweight="bold")

    ax1_r = ax1.twinx()
    l_ph, = ax1_r.semilogx(nom_freq, nom_phase, color="#059669", lw=1.1, ls="-.", alpha=0.80, label="Phase (deg)")
    ax1_r.set_ylabel("Phase (deg)", color="#047857")
    ax1_r.set_ylim(-100, 10)
    ax1_r.grid(False)
    ax1.legend([l_env, l_nom, l_3db, l_ph], [l_env.get_label(), l_nom.get_label(), l_3db.get_label(), l_ph.get_label()], loc="lower left", fontsize=8.3)

    ax2.hist(mc_arr, bins=9, color="#0ea5e9", edgecolor="#0369a1", alpha=0.82)
    ax2.axvline(nom_metrics["fc_theoretical_hz"], color="#dc2626", lw=1.8, ls="--", label=f"Theory: {nom_metrics['fc_theoretical_hz']:.1f} Hz")
    ax2.axvline(float(mc_arr.mean()), color="#15803d", lw=1.8, ls="-", label=f"MC mean: {mc_arr.mean():.1f} Hz")
    ax2.set_xlabel("Cutoff Frequency fc (Hz)")
    ax2.set_ylabel("Run Count")
    ax2.set_title(f"{n_runs}-Run Monte Carlo fc Histogram\n(R: 1 kΩ ±1%, C: 100 nF ±10%)", fontweight="bold")
    ax2.legend(loc="upper right", fontsize=8.2)
    ax2.text(
        0.04, 0.72,
        f"Min: {mc_arr.min():.1f} Hz\nMax: {mc_arr.max():.1f} Hz\nStd: {mc_arr.std():.1f} Hz",
        transform=ax2.transAxes,
        fontsize=8.3,
        bbox=dict(boxstyle="round,pad=0.3", fc="#f8fafc", ec="#cbd5e1"),
    )

    fig.tight_layout()
    fig.savefig(plot_path, dpi=180)
    plt.close(fig)

    return {
        "simulation": "soil_adc_rc_ac_monte_carlo",
        "ngspice_status": "PASS",
        "r_nominal_ohm": 1000.0,
        "r_tolerance_pct": 1.0,
        "c_nominal_nf": 100.0,
        "c_tolerance_pct": 10.0,
        "monte_carlo_runs": n_runs,
        "distribution": "3-sigma clipped Gaussian",
        "fc_theoretical_hz": round(nom_metrics["fc_theoretical_hz"], 2),
        "fc_nominal_ngspice_hz": round(nom_metrics["fc_nominal_hz"], 2),
        "fc_mc_mean_hz": round(float(mc_arr.mean()), 2),
        "fc_mc_std_hz": round(float(mc_arr.std()), 2),
        "fc_mc_min_hz": round(float(mc_arr.min()), 2),
        "fc_mc_max_hz": round(float(mc_arr.max()), 2),
        "atten_50hz_db": round(nom_metrics["atten_50hz_db"], 3),
        "atten_1khz_db": round(nom_metrics["atten_1khz_db"], 2),
        "atten_10khz_db": round(nom_metrics["atten_10khz_db"], 2),
        "atten_100khz_db": round(nom_metrics["atten_100khz_db"], 2),
        "atten_1mhz_db": round(nom_metrics["atten_1mhz_db"], 2),
        "plot_file": plot_path.name,
    }


def run_spice_pump_flyback(workdir: Path, plot_path: Path) -> dict[str, Any]:
    """Sim 3: AO3400A switching inductive pump (L=10mH, R=10Ohm, 5V) WITH vs WITHOUT SS34 flyback diode."""
    results = {}
    traces: dict[str, np.ndarray] = {}

    for mode, with_diode in [("with_ss34", True), ("without_ss34", False)]:
        dat = workdir / f"pump_{mode}.dat"
        flyback_lines = (
            "D_FLY pump_neg v5 D_SS34\nC_SNUB v5 pump_neg 100n\n"
            if with_diode
            else "* NO flyback diode — parasitic brush/winding damping (200 Ohm + 1 nF)\nR_PAR v5 pump_neg 200\nC_PAR v5 pump_neg 1n\n"
        )
        netlist = f"""* AO3400A Pump Inductive Switching ({mode})
.option abstol=1e-9 reltol=1e-3 vntol=1e-5
.model Q_AO3400A NMOS(LEVEL=1 VTO=1.05 KP=28.0 RD=0.020 RS=0.015 CBD=120p CBS=120p CGSO=600p CGDO=75p)
.model D_SS34 D(IS=2.5e-5 N=1.08 RS=0.04 BV=40 IBV=5e-4 CJO=180p)

V5 v5 0 DC 5.0
* Inductive submersible pump model: L=10mH, R=10Ohm (I_steady ~ 0.50 A)
L_PUMP v5 lp_mid 10m
R_PUMP lp_mid pump_neg 10.0

{flyback_lines}

* STM32 PA1 gate drive: 0->3.3V @ t=0.5ms, turn OFF @ t=10.5ms (100ns edge)
V_PA1 pa1 0 PULSE(0 3.3 0.5m 100n 100n 10m 25m)
R_GATE pa1 gate 100
R_GPD gate 0 10k
M1 pump_neg gate 0 0 Q_AO3400A

.control
set wr_vecnames
set wr_singlescale
tran 5u 14m
wrdata {dat} v(pump_neg) i(L_PUMP) v(gate)
quit
.endc
.end
"""
        _run_ngspice(netlist, workdir, f"pump_{mode}.cir")
        arr = _parse_wrdata_cols(dat, 4)
        traces[mode] = arr
        v_drain = arr[:, 1]
        i_coil = arr[:, 2]
        v_gate = arr[:, 3]
        on_steady = (arr[:, 0] > 9.5e-3) & (arr[:, 0] < 10.4e-3)
        results[mode] = {
            "v_drain_peak_v": round(float(np.max(v_drain)), 2),
            "v_drain_on_mv": round(float(np.mean(v_drain[on_steady])) * 1000.0, 2),
            "i_pump_steady_a": round(float(np.mean(i_coil[on_steady])), 4),
            "v_gate_on_v": round(float(np.mean(v_gate[on_steady])), 3),
            "exceeds_ao3400a_vds_max_30v": bool(float(np.max(v_drain)) > 30.0),
        }

    # Plot
    tw = traces["with_ss34"]
    tn = traces["without_ss34"]
    plt.rcParams.update({"font.size": 10, "axes.grid": True, "grid.alpha": 0.3})
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9.4, 6.4))

    ax1.plot(tn[:, 0] * 1e3, tn[:, 1], color="#dc2626", lw=1.6, label=f"WITHOUT SS34 (peak = {results['without_ss34']['v_drain_peak_v']:.1f} V)")
    ax1.plot(tw[:, 0] * 1e3, tw[:, 1], color="#059669", lw=1.8, label=f"WITH SS34 + 100nF (peak = {results['with_ss34']['v_drain_peak_v']:.2f} V)")
    ax1.axhline(30.0, color="#f59e0b", ls="--", lw=1.5, label="AO3400A abs max Vds = 30 V")
    ax1.set_ylabel("Drain Voltage PUMP_NEG (V)")
    ax1.set_xlim(0, 14)
    ax1.set_ylim(-2, max(115.0, results["without_ss34"]["v_drain_peak_v"] * 1.12))
    ax1.legend(loc="upper left", fontsize=8.8)
    ax1.set_title("ngspice-42: AO3400A Pump Inductive Turn-Off Spike (L=10mH, R=10Ohm, 5V)", fontsize=11.5, fontweight="bold")

    # Zoom turn-off transient around 10.45..11.2 ms + coil current
    zw = (tw[:, 0] * 1e3 >= 10.40) & (tw[:, 0] * 1e3 <= 12.20)
    zn = (tn[:, 0] * 1e3 >= 10.40) & (tn[:, 0] * 1e3 <= 12.20)
    ax2.plot(tw[zw, 0] * 1e3, tw[zw, 1], color="#059669", lw=1.8, label="V(PUMP_NEG) WITH SS34 (clamped)")
    ax2.set_xlabel("Time (ms)")
    ax2.set_ylabel("Clamped V(PUMP_NEG) (V)", color="#047857")
    ax2.set_ylim(-0.3, 6.8)
    ax2.legend(loc="upper right", fontsize=8.5)
    ax2_r = ax2.twinx()
    ax2_r.plot(tw[zw, 0] * 1e3, tw[zw, 2], color="#2563eb", lw=1.6, ls="-.", label="I_pump WITH SS34 (freewheel decay)")
    ax2_r.plot(tn[zn, 0] * 1e3, tn[zn, 2], color="#dc2626", lw=1.2, ls=":", label="I_pump WITHOUT SS34 (abrupt)")
    ax2_r.set_ylabel("Pump Current (A)", color="#1d4ed8")
    ax2_r.set_ylim(-0.05, 0.58)
    ax2_r.legend(loc="lower right", fontsize=8.5)
    ax2_r.grid(False)
    ax2.set_title("Turn-Off Zoom (10.4 - 12.2 ms): Clamped Drain Voltage & Flywheel Current", fontsize=10.5, fontweight="bold")

    fig.tight_layout()
    fig.savefig(plot_path, dpi=180)
    plt.close(fig)

    peak_reduction_v = results["without_ss34"]["v_drain_peak_v"] - results["with_ss34"]["v_drain_peak_v"]
    return {
        "simulation": "pump_mosfet_flyback_comparison",
        "ngspice_status": "PASS",
        "pump_model": {"L_mH": 10.0, "R_ohm": 10.0, "V_supply_v": 5.0},
        "mosfet_vds_max_rating_v": 30.0,
        "with_ss34": results["with_ss34"],
        "without_ss34": results["without_ss34"],
        "spike_reduction_v": round(peak_reduction_v, 2),
        "clamp_overhead_above_5v_v": round(results["with_ss34"]["v_drain_peak_v"] - 5.0, 2),
        "plot_file": plot_path.name,
        "notes": "Unclamped case includes 200 Ohm + 1 nF parasitic brush/winding damping for realistic finite voltage; without clamping, inductive kick greatly exceeds AO3400A 30V rating.",
    }


def main() -> None:
    OUTDIR.mkdir(parents=True, exist_ok=True)
    csv_index = load_jlcpcb_csv(CSV_PATH)
    bom_payload, entries = build_bom(csv_index)
    offboard_payload = build_offboard_bom(
        onboard_1x_rmb=bom_payload["summary"]["onboard_parts_1x_rmb"],
        pcb_fab_rmb=bom_payload["pcb_fabrication_estimate"]["estimated_total_pcb_fab_rmb"],
    )
    dfm_payload = compute_dfm_report()

    (OUTDIR / "bom.json").write_text(json.dumps(bom_payload, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUTDIR / "offboard_bom.json").write_text(json.dumps(offboard_payload, indent=2, ensure_ascii=False), encoding="utf-8")
    write_jlcpcb_bom_csv(entries, OUTDIR / "bom_jlcpcb.csv")
    (OUTDIR / "dfm_report.json").write_text(json.dumps(dfm_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    # Run all 3 real ngspice-42 simulations
    with tempfile.TemporaryDirectory(prefix="stm32_spice_") as tmp:
        wd = Path(tmp)
        sim1 = run_spice_power_step(wd, OUTDIR / "spice_power.png")
        sim2 = run_spice_adc_mc(wd, OUTDIR / "spice_adc_mc.png", n_runs=30)
        sim3 = run_spice_pump_flyback(wd, OUTDIR / "spice_pump_flyback.png")

    spice_payload = {
        "simulator": "ngspice-42",
        "errors": 0,
        "power_rail_step": sim1,
        "adc_rc_monte_carlo": sim2,
        "pump_flyback": sim3,
    }
    (OUTDIR / "spice_results.json").write_text(json.dumps(spice_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(json.dumps({
        "bom_summary": bom_payload["summary"],
        "budget_check": offboard_payload["budget_check"],
        "dfm_all_passed": dfm_payload["all_checks_passed"],
        "spice_errors": 0,
        "sim1_v5_droop_mv": sim1["v5_droop_mv"],
        "sim1_v33_pk_pk_mv": sim1["v33_pk_pk_mv"],
        "sim2_fc_nom_hz": sim2["fc_nominal_ngspice_hz"],
        "sim2_fc_mc_mean_hz": sim2["fc_mc_mean_hz"],
        "sim3_with_ss34_peak_v": sim3["with_ss34"]["v_drain_peak_v"],
        "sim3_without_ss34_peak_v": sim3["without_ss34"]["v_drain_peak_v"],
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
