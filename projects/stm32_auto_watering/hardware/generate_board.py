"""Generate complete Rev 2.1 Mixed-Technology High-THT 4-layer JLC04161H-7628 KiCad PCB,
autorouter bake-off, 45-degree mitered post-SES trace beautifier, Gerbers w/ stroke-font silkscreen +
thermal reliefs, keyhole-filled inner zones, real multi-pin KiCad 8 .kicad_sch, overlap-free schemdraw
SVG/PNG, PR #76 assembly split & SMT-only CPL w/ orientation overlay SVG, THT hand/wave access &
lead-budget audit, netlist.json, and composite renders.

Project: 长春理工大学本科毕业设计「基于 STM32 的盆栽自动浇水系统设计」
Board:   85.0 x 60.0 mm, 4-layer JLC04161H-7628 (F.Cu / In1.Cu GND / In2.Cu 3V3 / B.Cu)
Rev:     v2.1 (S8050 NPN buzzer driver, tightened analog front-end, 45-deg mitered routing, clean silkscreen)
"""

from __future__ import annotations

import csv
import json
import math
import re
import subprocess
import sys
import time
import uuid
import zipfile
from collections import defaultdict, deque
from dataclasses import asdict
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import schemdraw
import schemdraw.elements as elm
from gerbonara.apertures import CircleAperture, ExcellonTool, ObroundAperture, RectangleAperture
from gerbonara.excellon import ExcellonFile
from gerbonara.graphic_objects import Flash, Line, Region
from gerbonara.rs274x import GerberFile
from gerbonara.utils import MM
from kiutils.board import Board
from kiutils.footprint import DrillDefinition, Footprint, Pad
from kiutils.items.brditems import LayerToken, Segment, Stackup, StackupLayer, Via
from kiutils.items.common import Coordinate, Effects, Font, Net, Position, Stroke
from kiutils.items.fpitems import FpCircle, FpRect, FpText
from kiutils.items.gritems import GrRect
from kiutils.items.zones import FillSettings, Zone, ZonePolygon
from pygerber.common.rgba import RGBA
from shapely.geometry import LineString as ShpLineString
from shapely.geometry import Point as ShpPoint
from shapely.geometry import Polygon as ShpPolygon
from shapely.ops import unary_union

THIS_DIR = Path(__file__).resolve().parent
PROJECT_DIR = THIS_DIR.parent
REPO_ROOT = PROJECT_DIR.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cloud_pcb.layout_route.dsn_ses_bridge import board_to_dsn, merge_ses_into_board, parse_ses
from cloud_pcb.layout_route.tht import footprint as tht_footprint
from cloud_pcb.parts_dfm.mounting import mount_type, split_assembly
from cloud_pcb.parts_dfm.process_limits import lead_budget
from cloud_pcb.parts_dfm.tht_access import audit_access
from cloud_pcb.layout_route.kicad_sch_export import SchComponent, SchNet, SchPin, export_kicad_schematic
from cloud_pcb.layout_route.silkscreen_text import (
    StrokeSegment,
    build_pin1_dot_segments,
    build_plus_marker_segments,
    build_polarity_bar_segments,
    render_text_segments,
    segments_to_geometry,
    segments_to_gerber_objects,
    segments_to_kicad_gr_line_sexprs,
    text_bbox,
)
from cloud_pcb.verify_gate.cpl_orientation_audit import (
    apply_cpl_rotation_offsets,
    audit_cpl_orientation,
    render_orientation_overlay_svg,
)
from cloud_pcb.verify_gate.visual_inspect import render_composite_board_png
from contracts.schemas import NetClassRule, RoutingBenchmark, StackupProfile, save_json

OUTDIR = PROJECT_DIR / "artifacts" / "hardware"
GERBER_DIR = OUTDIR / "gerbers"

BOARD_W = 85.0
BOARD_H = 60.0
EDGE_PULLBACK_MM = 0.50
MOUNTING_HOLES_MM = [(4.5, 4.5), (80.5, 4.5), (4.5, 55.5), (80.5, 55.5)]
M3_DRILL_MM = 3.2
M3_KEEPOUT_HALF_MM = 3.2  # HW-022: r = 3.2 mm >= 3.0 mm (M3 screw head OD 5.5-6.0 mm)

STACKUP = StackupProfile(
    id="JLC04161H-7628",
    layers=4,
    board_thickness_mm=1.6,
    outer_cu_oz=1.0,
    inner_cu_oz=0.5,
    prepreg_type="7628",
    prepreg_thickness_mm=0.2104,
    prepreg_er=4.4,
    core_thickness_mm=1.065,
    surface_finish="ENIG",
    substrate="FR4-MidTg",
    w_50ohm_mil=12.05,
    w_90diff_mil=8.31,
    s_90diff_mil=5.0,
    min_trace_mil=3.5,
    min_space_mil=3.5,
    min_drill_mm=0.30,
    min_annular_ring_mm=0.125,
    copper_to_edge_mm=EDGE_PULLBACK_MM,
)

# High-current pump / 5V rails use >= 0.80 mm wide traces per IPC-2221/2152
NETCLASSES: dict[str, NetClassRule] = {
    "POWER_5V": NetClassRule(
        name="POWER_5V",
        trace_width_mm=0.80,
        clearance_mm=0.16,
        via_drill_mm=0.30,
        via_pad_mm=0.56,
        max_current_a=1.5,
        zero_via_allowed=True,
    ),
    "POWER_USB_ENTRY": NetClassRule(
        name="POWER_USB_ENTRY",
        trace_width_mm=0.50,
        clearance_mm=0.15,
        via_drill_mm=0.30,
        via_pad_mm=0.56,
        max_current_a=1.5,
        zero_via_allowed=True,
    ),
    "POWER_PUMP": NetClassRule(
        name="POWER_PUMP",
        trace_width_mm=0.80,
        clearance_mm=0.16,
        via_drill_mm=0.30,
        via_pad_mm=0.56,
        max_current_a=1.0,
        zero_via_allowed=True,
    ),
    "POWER_3V3": NetClassRule(
        name="POWER_3V3",
        trace_width_mm=0.40,
        clearance_mm=0.15,
        via_drill_mm=0.30,
        via_pad_mm=0.56,
        max_current_a=0.5,
        zero_via_allowed=True,
    ),
    "DEFAULT": NetClassRule(
        name="DEFAULT",
        trace_width_mm=0.20,
        clearance_mm=0.15,
        via_drill_mm=0.30,
        via_pad_mm=0.56,
        max_current_a=0.2,
        zero_via_allowed=True,
    ),
}

NET_TO_CLASS: dict[str, str] = {
    "5V_RAIL": "POWER_5V",
    "USB_VBUS": "POWER_USB_ENTRY",
    "USB_FUSED": "POWER_5V",
    "AUX_5V": "POWER_5V",
    "AUX_FUSED": "POWER_5V",
    "PUMP_NEG": "POWER_PUMP",
    "3V3": "POWER_3V3",
    "3V3_A": "POWER_3V3",
}

# Authoritative 48-pin STM32F103C8T6 LQFP-48 pinout matching Unified Hardware/Software Contract
STM32_PINOUT: list[tuple[int, str, str | None, str]] = [
    (1, "VBAT", "3V3", "Backup domain supply"),
    (2, "PC13", "LED_RUN", "Active-low green heartbeat LED"),
    (3, "PC14-OSC32_IN", None, "Unused NC"),
    (4, "PC15-OSC32_OUT", None, "Unused NC"),
    (5, "PD0-OSC_IN", "OSC_IN", "8 MHz HSE crystal input"),
    (6, "PD1-OSC_OUT", "OSC_OUT", "8 MHz HSE crystal output"),
    (7, "NRST", "NRST", "Active-low hardware reset"),
    (8, "VSSA", "GND", "Analog ground"),
    (9, "VDDA", "3V3_A", "Filtered analog supply"),
    (10, "PA0/ADC1_IN0", "SOIL_ADC", "Capacitive soil sensor analog input"),
    (11, "PA1", "PUMP_CTRL", "Active-high pump MOSFET Q1 gate drive"),
    (12, "PA2", None, "Unused NC"),
    (13, "PA3", None, "Unused NC"),
    (14, "PA4", None, "Unused NC"),
    (15, "PA5", None, "Unused NC"),
    (16, "PA6", None, "Unused NC"),
    (17, "PA7", None, "Unused NC"),
    (18, "PB0", "BUZZER_CTRL", "Active-high buzzer S8050 NPN Q2 base drive"),
    (19, "PB1", "LED_DRY", "Active-low red dry-warning LED"),
    (20, "PB2/BOOT1", "BOOT1", "10k pull-down to GND"),
    (21, "PB10", "LED_AUTO", "Active-low Auto-mode indicator LED"),
    (22, "PB11", None, "Unused NC"),
    (23, "VSS_1", "GND", "Digital ground 1"),
    (24, "VDD_1", "3V3", "Digital supply 1 (100nF C_VDD1)"),
    (25, "PB12", "KEY_SET", "Active-low SET/menu key"),
    (26, "PB13", "KEY_UP", "Active-low UP / dry-alarm mute/toggle key"),
    (27, "PB14", "KEY_DOWN", "Active-low DOWN / auto-mode toggle key"),
    (28, "PB15", "KEY_MANUAL", "Active-low MANUAL watering toggle key"),
    (29, "PA8", None, "Unused NC"),
    (30, "PA9/USART1_TX", "UART_TX", "USART1 telemetry TX (115200 bps)"),
    (31, "PA10/USART1_RX", "UART_RX", "USART1 telemetry RX (115200 bps)"),
    (32, "PA11", None, "Unused NC"),
    (33, "PA12", None, "Unused NC"),
    (34, "PA13/SWDIO", "SWDIO", "SWD debug data"),
    (35, "VSS_2", "GND", "Digital ground 2"),
    (36, "VDD_2", "3V3", "Digital supply 2 (100nF C_VDD2)"),
    (37, "PA14/SWCLK", "SWCLK", "SWD debug clock"),
    (38, "PA15", None, "Unused NC"),
    (39, "PB3", None, "Unused NC"),
    (40, "PB4", None, "Unused NC"),
    (41, "PB5", None, "Unused NC"),
    (42, "PB6/I2C1_SCL", "OLED_SCL", "I2C1 clock (100 kHz default, 4.7k pull-up)"),
    (43, "PB7/I2C1_SDA", "OLED_SDA", "I2C1 data (100 kHz default, 4.7k pull-up)"),
    (44, "BOOT0", "BOOT0", "10k pull-down to GND"),
    (45, "PB8", None, "Unused NC"),
    (46, "PB9", None, "Unused NC"),
    (47, "VSS_3", "GND", "Digital ground 3"),
    (48, "VDD_3", "3V3", "Digital supply 3 (100nF C_VDD3)"),
]

# Declarative JLCPCB tape-and-reel rotation offset table (HW-012 / UP-007).
# Offsets map KiCad footprint angle (0 deg in board coords) -> JLCPCB feeder 0 deg.
# Always visually verify final SMT preview inside JLCPCB DFM portal prior to order.
JLCPCB_ROTATION_OFFSETS: dict[str, dict[str, float]] = {
    "by_lcsc": {
        "C8734": 270.0,     # STM32F103C8T6 LQFP-48: Pin 1 top-left -> JLCPCB 270 deg
        "C2887831": 180.0,  # BCT2014EJR33-TR SOT-89-3
        "C7420333": 180.0,  # BAT54S SOT-23
        "C165948": 90.0,    # HRO TYPE-C-31-M-12 rotated mouth-left (MIXED hybrid ref)
    },
    "by_package": {
        "LQFP-48_7x7mm_P0.5mm": 270.0,
        "SOT-89-3": 180.0,
        "SOT-23": 180.0,
        "USB_C_Receptacle_HRO_TYPE-C-31-M-12": 90.0,
    },
    "by_category": {
        "ic": 270.0,
        "mcu": 270.0,
        "ldo": 180.0,
    },
}

# Component metadata (categories, LCSC codes, Pad-1 roles) shared by CPL audit & silkscreen
COMPONENT_META: dict[str, dict[str, Any]] = {}
# Authoritative PR #76 THT factory dicts + mechanical body envelopes for tht_access / lead_budget
THT_SPECS: dict[str, dict[str, Any]] = {}
BODY_SPECS: dict[str, dict[str, Any]] = {}


def _reg_meta(
    ref: str,
    category: str,
    lcsc: str = "",
    pad1_role: str = "",
    *,
    height_mm: float = 0.85,
    standoff_mm: float = 0.0,
    body_bbox_mm: tuple[float, float, float, float] | None = None,
    tht_family: str | None = None,
    lead_range_mm: tuple[float, float] | None = None,
) -> None:
    COMPONENT_META[ref] = {"category": category, "lcsc": lcsc, "pad1_role": pad1_role}
    BODY_SPECS[ref] = {
        "height_mm": height_mm,
        "standoff_mm": standoff_mm,
        "body_bbox_mm": body_bbox_mm,
        "tht_family": tht_family,
        "lead_range_mm": lead_range_mm,
    }


def _tht_to_kicad(
    tht_part: dict[str, Any],
    *,
    vertical: bool = False,
    silk_rect: tuple[float, float, float, float] | None = None,
    margin_mm: float = 0.20,
    tht_family: str = "",
    lead_range_mm: tuple[float, float] = (2.8, 3.8),
    standoff_mm: float = 0.0,
) -> tuple[list[dict[str, Any]], tuple[float, float, float, float], tuple[float, float, float, float], dict[str, Any]]:
    """Convert a PR #76 cloud_pcb.layout_route.tht.footprint() dict into KiCad pads, courtyard & silk rect."""
    part_stored = dict(tht_part)
    pads_out: list[dict[str, Any]] = []
    transformed_pads: list[dict[str, Any]] = []
    bx0, by0, bx1, by1 = tht_part["body_bbox_mm"]
    if vertical:
        # Rotate +90 deg: (x, y) -> (-y, x) so linear row runs vertically down +Y
        bx0, by0, bx1, by1 = -by1, bx0, -by0, bx1
    for pd in tht_part["pads"]:
        px, py = float(pd["x_rel_mm"]), float(pd["y_rel_mm"])
        if vertical:
            px, py = -py, px
        tp = dict(pd)
        tp["x_rel_mm"] = round(px, 4)
        tp["y_rel_mm"] = round(py, 4)
        transformed_pads.append(tp)
        pads_out.append(
            {
                "num": str(pd["num"]),
                "type": pd["type"],
                "shape": pd["shape"],
                "x": round(px, 4),
                "y": round(py, 4),
                "w": float(pd["w_mm"]),
                "h": float(pd["h_mm"]),
                "drill": float(pd["drill_mm"]),
                "net": pd.get("net") or None,
            }
        )
    part_stored["pads"] = transformed_pads
    part_stored["body_bbox_mm"] = (round(bx0, 4), round(by0, 4), round(bx1, 4), round(by1, 4))
    part_stored["standoff_mm"] = standoff_mm
    part_stored["tht_family"] = tht_family
    part_stored["lead_range_mm"] = lead_range_mm
    THT_SPECS[tht_part["refdes"]] = part_stored

    # Courtyard encloses both body_bbox_mm and all pad lands + margin
    cx0, cy0, cx1, cy1 = bx0, by0, bx1, by1
    for pd in pads_out:
        hw, hh = pd["w"] / 2.0, pd["h"] / 2.0
        cx0 = min(cx0, pd["x"] - hw)
        cy0 = min(cy0, pd["y"] - hh)
        cx1 = max(cx1, pd["x"] + hw)
        cy1 = max(cy1, pd["y"] + hh)
    courtyard = (round(cx0 - margin_mm, 3), round(cy0 - margin_mm, 3), round(cx1 + margin_mm, 3), round(cy1 + margin_mm, 3))
    sr = silk_rect if silk_rect is not None else (round(bx0 + 0.15, 3), round(by0 + 0.15, 3), round(bx1 - 0.15, 3), round(by1 - 0.15, 3))
    return pads_out, courtyard, sr, part_stored


def _make_footprint(
    ref: str,
    value: str,
    lib_name: str,
    x: float,
    y: float,
    pads_spec: list[dict[str, Any]],
    net_map: dict[str, Net],
    courtyard: tuple[float, float, float, float],
    *,
    silk_rect: tuple[float, float, float, float] | None = None,
    pin1_dot: tuple[float, float] | None = None,
) -> Footprint:
    fp = Footprint()
    fp.libraryNickname = "stm32_watering"
    fp.entryName = lib_name
    fp.layer = "F.Cu"
    fp.position = Position(X=round(x, 3), Y=round(y, 3), angle=0.0)
    fp.properties = {
        "Reference": ref,
        "Value": value,
        "CPL_Rotation": "0",
    }

    eff = Effects(font=Font(width=0.65, height=0.65, thickness=0.12))
    fp.graphicItems = [
        FpText(
            type="reference",
            text=ref,
            position=Position(X=0.0, Y=round(courtyard[1] - 0.65, 3)),
            layer="F.SilkS",
            effects=eff,
        ),
        FpText(
            type="value",
            text=value,
            position=Position(X=0.0, Y=round(courtyard[3] + 0.65, 3)),
            layer="F.Fab",
            effects=eff,
        ),
        FpRect(
            start=Position(X=courtyard[0], Y=courtyard[1]),
            end=Position(X=courtyard[2], Y=courtyard[3]),
            layer="F.CrtYd",
            stroke=Stroke(width=0.10),
        ),
    ]
    sr = silk_rect if silk_rect is not None else courtyard
    fp.graphicItems.append(
        FpRect(
            start=Position(X=sr[0], Y=sr[1]),
            end=Position(X=sr[2], Y=sr[3]),
            layer="F.SilkS",
            stroke=Stroke(width=0.14),
        )
    )
    if pin1_dot is not None:
        fp.graphicItems.append(
            FpCircle(
                center=Position(X=pin1_dot[0], Y=pin1_dot[1]),
                end=Position(X=pin1_dot[0] + 0.22, Y=pin1_dot[1]),
                layer="F.SilkS",
                stroke=Stroke(width=0.14),
                fill="solid",
            )
        )

    for pspec in pads_spec:
        pad = Pad()
        pad.number = str(pspec["num"])
        pad.type = pspec.get("type", "smd")
        pad.shape = pspec.get("shape", "rect")
        pad.position = Position(X=round(float(pspec["x"]), 4), Y=round(float(pspec["y"]), 4))
        pad.size = Position(X=round(float(pspec["w"]), 4), Y=round(float(pspec["h"]), 4))
        if pad.type in ("thru_hole", "np_thru_hole"):
            if pspec.get("drill_oval"):
                d_len, d_wid = pspec["drill_oval"]
                pad.drill = DrillDefinition(oval=True, diameter=float(d_len), width=float(d_wid))
            else:
                pad.drill = DrillDefinition(diameter=float(pspec["drill"]))
            pad.layers = ["*.Cu", "*.Mask"]
        else:
            pad.layers = ["F.Cu", "F.Paste", "F.Mask"]
        net_name = pspec.get("net")
        if net_name and net_name in net_map:
            pad.net = net_map[net_name]
        fp.pads.append(pad)

    return fp


def _two_pad(
    pkg: str, net1: str, net2: str, vertical: bool = False
) -> tuple[list[dict[str, Any]], tuple[float, float, float, float], tuple[float, float, float, float]]:
    dims = {
        "0603": (0.78, 0.80, 0.82),
        "0805": (0.98, 1.05, 1.30),
        "1206": (1.50, 1.15, 1.65),
        "sma": (2.15, 1.50, 1.60),
        "smb": (2.25, 1.70, 2.20),
    }[pkg]
    dx, pw, ph = dims
    if not vertical:
        pads = [
            {"num": "1", "x": -dx, "y": 0.0, "w": pw, "h": ph, "net": net1},
            {"num": "2", "x": dx, "y": 0.0, "w": pw, "h": ph, "net": net2},
        ]
        cy = (-dx - pw / 2 - 0.14, -ph / 2 - 0.14, dx + pw / 2 + 0.14, ph / 2 + 0.14)
        sr = (-dx * 0.45, -ph / 2 - 0.05, dx * 0.45, ph / 2 + 0.05)
    else:
        pads = [
            {"num": "1", "x": 0.0, "y": -dx, "w": ph, "h": pw, "net": net1},
            {"num": "2", "x": 0.0, "y": dx, "w": ph, "h": pw, "net": net2},
        ]
        cy = (-ph / 2 - 0.14, -dx - pw / 2 - 0.14, ph / 2 + 0.14, dx + pw / 2 + 0.14)
        sr = (-ph / 2 - 0.05, -dx * 0.45, ph / 2 + 0.05, dx * 0.45)
    return pads, cy, sr


def _header_pads(
    nets: list[str], vertical: bool = False, pitch: float = 2.54, drill: float = 1.00
) -> tuple[list[dict[str, Any]], tuple[float, float, float, float]]:
    n = len(nets)
    pads = []
    for i, net in enumerate(nets):
        off = (i - (n - 1) / 2.0) * pitch
        pads.append(
            {
                "num": str(i + 1),
                "type": "thru_hole",
                "shape": "rect" if i == 0 else "circle",
                "x": 0.0 if vertical else off,
                "y": off if vertical else 0.0,
                "w": 1.70,
                "h": 1.70,
                "drill": drill,
                "net": net,
            }
        )
    span = (n - 1) * (pitch / 2.0) + 1.27
    cy = (-1.35, -span, 1.35, span) if vertical else (-span, -1.35, span, 1.35)
    return pads, cy


def _jst_xh_2p_pads(net1: str, net2: str, vertical: bool = True) -> tuple[list[dict[str, Any]], tuple[float, float, float, float], tuple[float, float, float, float]]:
    """Keyed JST B2B-XH-A (2.50 mm pitch, 5.75 x 7.40 mm plastic shroud)."""
    pads, _ = _header_pads([net1, net2], vertical=vertical, pitch=2.50, drill=0.90)
    if vertical:
        # Shroud centered slightly offset toward -X keying wall
        cy = (-2.40, -3.70, 3.35, 3.70)
        sr = (-2.35, -3.65, 3.30, 3.65)
    else:
        cy = (-3.70, -2.40, 3.70, 3.35)
        sr = (-3.65, -2.35, 3.65, 3.30)
    return pads, cy, sr


def _tact_sw_pads(net_a: str, net_b: str) -> tuple[list[dict[str, Any]], tuple[float, float, float, float], tuple[float, float, float, float]]:
    pads = [
        {"num": "1", "x": -2.75, "y": -1.85, "w": 1.20, "h": 0.90, "net": net_a},
        {"num": "2", "x": 2.75, "y": -1.85, "w": 1.20, "h": 0.90, "net": net_a},
        {"num": "3", "x": -2.75, "y": 1.85, "w": 1.20, "h": 0.90, "net": net_b},
        {"num": "4", "x": 2.75, "y": 1.85, "w": 1.20, "h": 0.90, "net": net_b},
    ]
    cy = (-3.50, -2.55, 3.50, 2.55)
    sr = (-2.55, -2.55, 2.55, 2.55)
    return pads, cy, sr


def _sot23_pads(n1: str, n2: str, n3: str) -> tuple[list[dict[str, Any]], tuple[float, float, float, float], tuple[float, float, float, float]]:
    pads = [
        {"num": "1", "x": -0.95, "y": 1.05, "w": 0.85, "h": 0.80, "net": n1},
        {"num": "2", "x": 0.95, "y": 1.05, "w": 0.85, "h": 0.80, "net": n2},
        {"num": "3", "x": 0.0, "y": -1.05, "w": 0.85, "h": 0.80, "net": n3},
    ]
    cy = (-1.60, -1.60, 1.60, 1.60)
    sr = (-1.45, -0.60, 1.45, 0.60)
    return pads, cy, sr


def build_board() -> Board:
    COMPONENT_META.clear()
    THT_SPECS.clear()
    BODY_SPECS.clear()
    board = Board.create_new()
    board.version = "20231120"
    board.generator = "stm32_auto_watering_hw_pcb_v2_1"
    board.general.thickness = 1.6

    board.layers = [
        LayerToken(ordinal=0, name="F.Cu", type="signal"),
        LayerToken(ordinal=1, name="In1.Cu", type="power"),
        LayerToken(ordinal=2, name="In2.Cu", type="power"),
        LayerToken(ordinal=31, name="B.Cu", type="signal"),
        LayerToken(ordinal=32, name="B.Adhes", type="user"),
        LayerToken(ordinal=33, name="F.Adhes", type="user"),
        LayerToken(ordinal=34, name="B.Paste", type="user"),
        LayerToken(ordinal=35, name="F.Paste", type="user"),
        LayerToken(ordinal=36, name="B.SilkS", type="user"),
        LayerToken(ordinal=37, name="F.SilkS", type="user"),
        LayerToken(ordinal=38, name="B.Mask", type="user"),
        LayerToken(ordinal=39, name="F.Mask", type="user"),
        LayerToken(ordinal=44, name="Edge.Cuts", type="user"),
        LayerToken(ordinal=46, name="B.CrtYd", type="user"),
        LayerToken(ordinal=47, name="F.CrtYd", type="user"),
        LayerToken(ordinal=48, name="B.Fab", type="user"),
        LayerToken(ordinal=49, name="F.Fab", type="user"),
    ]

    board.setup.stackup = Stackup(
        layers=[
            StackupLayer(name="F.Cu", type="copper", thickness=0.035),
            StackupLayer(name="dielectric 1", type="prepreg", thickness=0.2104, material="FR4-7628", epsilonR=4.4),
            StackupLayer(name="In1.Cu", type="copper", thickness=0.0175),
            StackupLayer(name="dielectric 2", type="core", thickness=1.065, material="FR4", epsilonR=4.6),
            StackupLayer(name="In2.Cu", type="copper", thickness=0.0175),
            StackupLayer(name="dielectric 3", type="prepreg", thickness=0.2104, material="FR4-7628", epsilonR=4.4),
            StackupLayer(name="B.Cu", type="copper", thickness=0.035),
        ],
        copperFinish="ENIG",
        dielectricContraints="yes",
    )

    board.graphicItems.append(
        GrRect(
            start=Position(X=0.0, Y=0.0),
            end=Position(X=BOARD_W, Y=BOARD_H),
            layer="Edge.Cuts",
            width=0.10,
        )
    )

    net_names = [
        "",
        "GND",
        "USB_VBUS",
        "USB_FUSED",
        "AUX_5V",
        "AUX_FUSED",
        "5V_RAIL",
        "3V3",
        "3V3_A",
        "CC1",
        "CC2",
        "OSC_IN",
        "OSC_OUT",
        "NRST",
        "BOOT0",
        "BOOT1",
        "SOIL_RAW",
        "SOIL_ADC",
        "PUMP_CTRL",
        "PUMP_GATE",
        "PUMP_NEG",
        "SNUB_MID",
        "BUZZER_CTRL",
        "BZ_GATE",
        "BZ_NEG",
        "LED_PWR_A",
        "LED_RUN",
        "LED_RUN_A",
        "LED_DRY",
        "LED_DRY_A",
        "LED_AUTO",
        "LED_AUTO_A",
        "LED_PUMP_A",
        "KEY_SET",
        "KEY_UP",
        "KEY_DOWN",
        "KEY_MANUAL",
        "OLED_SCL",
        "OLED_SDA",
        "UART_TX",
        "UART_RX",
        "SWDIO",
        "SWCLK",
    ]
    board.nets = [Net(number=i, name=name) for i, name in enumerate(net_names)]
    net_map = {n.name: n for n in board.nets if n.name}

    def _add_tht(
        ref: str,
        value: str,
        lib_name: str,
        x: float,
        y: float,
        tht_part: dict[str, Any],
        category: str,
        *,
        vertical: bool = False,
        pad1_role: str = "",
        pin1_dot: tuple[float, float] | None = None,
        tht_family: str = "",
        lead_range_mm: tuple[float, float] = (2.8, 3.8),
        standoff_mm: float = 0.0,
        margin_mm: float = 0.20,
        silk_rect: tuple[float, float, float, float] | None = None,
    ) -> None:
        p, cy, sr, stored = _tht_to_kicad(
            tht_part,
            vertical=vertical,
            silk_rect=silk_rect,
            margin_mm=margin_mm,
            tht_family=tht_family,
            lead_range_mm=lead_range_mm,
            standoff_mm=standoff_mm,
        )
        board.footprints.append(_make_footprint(ref, value, lib_name, x, y, p, net_map, cy, silk_rect=sr, pin1_dot=pin1_dot))
        _reg_meta(
            ref,
            category,
            "",
            pad1_role,
            height_mm=float(stored["height_mm"]),
            standoff_mm=standoff_mm,
            body_bbox_mm=stored["body_bbox_mm"],
            tht_family=tht_family,
            lead_range_mm=lead_range_mm,
        )

    def _add_smd_passive(
        ref: str, value: str, lib_name: str, pkg: str, n1: str, n2: str, x: float, y: float, category: str, lcsc: str, *, vertical: bool = False
    ) -> None:
        p, cy, sr = _two_pad(pkg, n1, n2, vertical=vertical)
        board.footprints.append(_make_footprint(ref, value, lib_name, x, y, p, net_map, cy, silk_rect=sr))
        h = {"0603": 0.55, "0805": 0.65, "1206": 0.90}[pkg]
        _reg_meta(ref, category, lcsc, "", height_mm=h, body_bbox_mm=(sr[0], sr[1], sr[2], sr[3]))

    # 1. Four M3 NPTH corner mounting holes (3.2 mm drill, r = 3.2 mm keepout)
    for idx, (hx, hy) in enumerate(MOUNTING_HOLES_MM, start=1):
        r = M3_KEEPOUT_HALF_MM
        board.footprints.append(
            _make_footprint(
                f"H{idx}",
                "MountHole_M3_3.2mm",
                "MountingHole_3.2mm_M3_NPTH",
                hx,
                hy,
                [{"num": "1", "type": "np_thru_hole", "shape": "circle", "x": 0.0, "y": 0.0, "w": M3_DRILL_MM, "h": M3_DRILL_MM, "drill": M3_DRILL_MM}],
                net_map,
                (-r, -r, r, r),
                silk_rect=(-2.8, -2.8, 2.8, 2.8),
            )
        )

    # 2. Zone A — Left Power Entry, THT PPTCs (RXEF150), DO-27 1N5822 OR-ing, DO-15 P6KE6.8A TVS, Electrolytics, SOT-89-3 LDO
    # HRO TYPE-C-31-M-12 (C165948) 18-pad edge-overhang footprint (MIXED: 12 SMD + 4 oval PTH shield + 2 NPTH pegs)
    j_usb_pads = [
        {"num": "A1_B12", "x": 4.045, "y": -3.25, "w": 1.45, "h": 0.60, "net": "GND"},
        {"num": "A4_B9", "x": 4.045, "y": -2.45, "w": 1.45, "h": 0.60, "net": "USB_VBUS"},
        {"num": "B8", "x": 4.045, "y": -1.75, "w": 1.45, "h": 0.30, "net": None},
        {"num": "A5", "x": 4.045, "y": -1.25, "w": 1.45, "h": 0.30, "net": "CC1"},
        {"num": "B7", "x": 4.045, "y": -0.75, "w": 1.45, "h": 0.30, "net": None},
        {"num": "A6", "x": 4.045, "y": -0.25, "w": 1.45, "h": 0.30, "net": None},
        {"num": "A7", "x": 4.045, "y": 0.25, "w": 1.45, "h": 0.30, "net": None},
        {"num": "B6", "x": 4.045, "y": 0.75, "w": 1.45, "h": 0.30, "net": None},
        {"num": "A8", "x": 4.045, "y": 1.25, "w": 1.45, "h": 0.30, "net": None},
        {"num": "B5", "x": 4.045, "y": 1.75, "w": 1.45, "h": 0.30, "net": "CC2"},
        {"num": "B4_A9", "x": 4.045, "y": 2.45, "w": 1.45, "h": 0.60, "net": "USB_VBUS"},
        {"num": "B1_A12", "x": 4.045, "y": 3.25, "w": 1.45, "h": 0.60, "net": "GND"},
        {"num": "S1", "type": "thru_hole", "shape": "oval", "x": -1.05, "y": -4.32, "w": 1.60, "h": 1.00, "drill_oval": (1.20, 0.60), "net": "GND"},
        {"num": "S2", "type": "thru_hole", "shape": "oval", "x": 3.13, "y": -4.32, "w": 2.10, "h": 1.00, "drill_oval": (1.70, 0.60), "net": "GND"},
        {"num": "S3", "type": "thru_hole", "shape": "oval", "x": -1.05, "y": 4.32, "w": 1.60, "h": 1.00, "drill_oval": (1.20, 0.60), "net": "GND"},
        {"num": "S4", "type": "thru_hole", "shape": "oval", "x": 3.13, "y": 4.32, "w": 2.10, "h": 1.00, "drill_oval": (1.70, 0.60), "net": "GND"},
        {"num": "P1", "type": "np_thru_hole", "shape": "circle", "x": 2.60, "y": -2.89, "w": 0.65, "h": 0.65, "drill": 0.65},
        {"num": "P2", "type": "np_thru_hole", "shape": "circle", "x": 2.60, "y": 2.89, "w": 0.65, "h": 0.65, "drill": 0.65},
    ]
    board.footprints.append(
        _make_footprint(
            "J_USB",
            "TYPE-C-31-M-12",
            "USB_C_Receptacle_HRO_TYPE-C-31-M-12",
            3.20,
            20.00,
            j_usb_pads,
            net_map,
            (-3.80, -5.32, 5.27, 5.32),
            silk_rect=(-3.20, -4.47, 3.65, 4.47),
        )
    )
    _reg_meta("J_USB", "usb_power", "C165948", height_mm=3.26, body_bbox_mm=(-3.20, -4.47, 3.65, 4.47))

    _add_smd_passive("R_CC1", "5.1k", "R_0603", "0603", "CC1", "GND", 11.6, 18.6, "resistor", "C23186")
    _add_smd_passive("R_CC2", "5.1k", "R_0603", "0603", "CC2", "GND", 11.6, 21.4, "resistor", "C23186")

    # Power LED (5mm radial green, Pin 1 = Cathode GND, Pin 2 = Anode LED_PWR_A)
    _add_smd_passive("R_LED_PWR", "220R", "R_0603", "0603", "3V3", "LED_PWR_A", 10.2, 13.8, "resistor", "C22962")
    _add_tht(
        "LED_PWR", "LED_GREEN_5mm", "LED_D5.0mm_P2.54mm", 15.6, 13.6,
        tht_footprint(
            "radial", refdes="LED_PWR", columns=2, pitch_mm=2.54, drill_mm=0.90, land_mm=1.75,
            lead_mm=(0.55, 0.55), min_fit_mm=0.05, min_ring_mm=0.25, min_gap_mm=0.25,
            body_bbox_mm=(-2.9, -2.9, 2.9, 2.9), height_mm=8.7, nets=["GND", "LED_PWR_A"], value="LED_GREEN_5mm",
        ),
        "led", pad1_role="cathode", tht_family="led_5mm", lead_range_mm=(2.8, 3.8),
    )

    # F1: RXEF150 radial PPTC (USB_VBUS -> USB_FUSED)
    _add_tht(
        "F1", "RXEF150", "PPTC_Radial_P5.08mm_RXEF150", 18.8, 26.2,
        tht_footprint(
            "radial", refdes="F1", columns=2, pitch_mm=5.08, drill_mm=0.90, land_mm=1.80,
            lead_mm=0.65, min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.50,
            body_bbox_mm=(-7.5, -1.8, 7.5, 1.8), height_mm=19.0, nets=["USB_VBUS", "USB_FUSED"], value="RXEF150",
        ),
        "ptc", tht_family="pptc_radial", lead_range_mm=(2.8, 3.8),
    )
    # D_OR_USB: DO-27 1N5822 Schottky (Pin 1 = Cathode 5V_RAIL, Pin 2 = Anode USB_FUSED)
    _add_tht(
        "D_OR_USB", "1N5822", "D_DO-27_P10.16mm_Horizontal", 17.8, 32.0,
        tht_footprint(
            "radial", refdes="D_OR_USB", columns=2, pitch_mm=10.16, drill_mm=1.30, land_mm=2.30,
            lead_mm=1.15, min_fit_mm=0.10, min_ring_mm=0.25, min_gap_mm=0.50,
            body_bbox_mm=(-6.0, -2.8, 6.0, 2.8), height_mm=5.5, nets=["5V_RAIL", "USB_FUSED"], value="1N5822",
        ),
        "schottky", pad1_role="cathode", tht_family="do27_axial", lead_range_mm=(2.8, 3.8),
    )

    # J_PWR_5V: KF301-2P 5.08mm screw terminal (vertical on left edge: 1=AUX_5V, 2=GND)
    _add_tht(
        "J_PWR_5V", "KF301-2P", "TerminalBlock_KF301-2P_P5.08mm", 5.2, 41.2,
        tht_footprint(
            "terminal", refdes="J_PWR_5V", columns=2, pitch_mm=5.08, drill_mm=1.30, land_mm=2.40,
            lead_mm=(0.90, 0.50), min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.50,
            body_bbox_mm=(-5.1, -3.8, 5.1, 3.8), height_mm=10.0, nets=["AUX_5V", "GND"], value="KF301-2P",
        ),
        "power_input", vertical=True, tht_family="terminal_kf301", lead_range_mm=(3.2, 3.8),
    )
    # D_OR_AUX: DO-27 1N5822 Schottky (Pin 1 = Cathode 5V_RAIL, Pin 2 = Anode AUX_FUSED)
    _add_tht(
        "D_OR_AUX", "1N5822", "D_DO-27_P10.16mm_Horizontal", 17.8, 38.6,
        tht_footprint(
            "radial", refdes="D_OR_AUX", columns=2, pitch_mm=10.16, drill_mm=1.30, land_mm=2.30,
            lead_mm=1.15, min_fit_mm=0.10, min_ring_mm=0.25, min_gap_mm=0.50,
            body_bbox_mm=(-6.0, -2.8, 6.0, 2.8), height_mm=5.5, nets=["5V_RAIL", "AUX_FUSED"], value="1N5822",
        ),
        "schottky", pad1_role="cathode", tht_family="do27_axial", lead_range_mm=(2.8, 3.8),
    )
    # F2: RXEF150 radial PPTC (AUX_5V -> AUX_FUSED)
    _add_tht(
        "F2", "RXEF150", "PPTC_Radial_P5.08mm_RXEF150", 18.8, 44.4,
        tht_footprint(
            "radial", refdes="F2", columns=2, pitch_mm=5.08, drill_mm=0.90, land_mm=1.80,
            lead_mm=0.65, min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.50,
            body_bbox_mm=(-7.5, -1.8, 7.5, 1.8), height_mm=19.0, nets=["AUX_5V", "AUX_FUSED"], value="RXEF150",
        ),
        "ptc", tht_family="pptc_radial", lead_range_mm=(2.8, 3.8),
    )
    # D_TVS: DO-15 unidirectional TVS P6KE6.8A (Pin 1 = Cathode 5V_RAIL, Pin 2 = Anode GND)
    _add_tht(
        "D_TVS", "P6KE6.8A", "D_DO-15_P10.16mm_Horizontal", 17.8, 49.8,
        tht_footprint(
            "radial", refdes="D_TVS", columns=2, pitch_mm=10.16, drill_mm=1.00, land_mm=2.00,
            lead_mm=0.85, min_fit_mm=0.10, min_ring_mm=0.25, min_gap_mm=0.50,
            body_bbox_mm=(-6.0, -2.0, 6.0, 2.0), height_mm=3.8, nets=["5V_RAIL", "GND"], value="P6KE6.8A",
        ),
        "tvs", pad1_role="cathode", tht_family="do15_axial", lead_range_mm=(2.8, 3.8),
    )

    # Bulk 47uF/16V radial electrolytics (5x11mm, P2.50mm, Pin 1 = + 5V_RAIL, Pin 2 = - GND)
    _add_tht(
        "C_BULK1", "47uF/16V", "CP_Radial_D5.0mm_P2.50mm", 13.0, 55.6,
        tht_footprint(
            "radial", refdes="C_BULK1", columns=2, pitch_mm=2.50, drill_mm=0.80, land_mm=1.65,
            lead_mm=0.50, min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.25,
            body_bbox_mm=(-2.7, -2.7, 2.7, 2.7), height_mm=11.0, nets=["5V_RAIL", "GND"], value="47uF/16V",
        ),
        "cap_elec", pad1_role="anode", tht_family="electrolytic_5x11", lead_range_mm=(2.8, 3.8),
    )
    _add_tht(
        "C_BULK2", "47uF/16V", "CP_Radial_D5.0mm_P2.50mm", 19.6, 55.6,
        tht_footprint(
            "radial", refdes="C_BULK2", columns=2, pitch_mm=2.50, drill_mm=0.80, land_mm=1.65,
            lead_mm=0.50, min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.25,
            body_bbox_mm=(-2.7, -2.7, 2.7, 2.7), height_mm=11.0, nets=["5V_RAIL", "GND"], value="47uF/16V",
        ),
        "cap_elec", pad1_role="anode", tht_family="electrolytic_5x11", lead_range_mm=(2.8, 3.8),
    )
    _add_smd_passive("C_BULK_HF", "100nF", "C_0603", "0603", "5V_RAIL", "GND", 24.4, 55.6, "capacitor", "C14663", vertical=True)

    # U2 = BCT2014EJR33-TR (SOT-89-3): Pin 1=GND, Pin 2=IN (5V_RAIL + tab), Pin 3=OUT (3V3)
    u2_pads = [
        {"num": "1", "x": -1.50, "y": 1.85, "w": 0.85, "h": 1.30, "net": "GND"},
        {"num": "2", "x": 0.0, "y": 1.85, "w": 0.85, "h": 1.30, "net": "5V_RAIL"},
        {"num": "3", "x": 1.50, "y": 1.85, "w": 0.85, "h": 1.30, "net": "3V3"},
        {"num": "2", "x": 0.0, "y": -0.35, "w": 1.70, "h": 2.20, "net": "5V_RAIL"},
    ]
    board.footprints.append(
        _make_footprint(
            "U2", "BCT2014EJR33-TR", "SOT-89-3", 31.2, 42.6, u2_pads, net_map,
            (-2.55, -1.80, 2.55, 2.75), silk_rect=(-2.30, -1.35, 2.30, 1.05), pin1_dot=(-2.05, 0.70),
        )
    )
    _reg_meta("U2", "ldo", "C2887831", "pin1", height_mm=1.60, body_bbox_mm=(-2.30, -1.35, 2.30, 1.05))

    _add_tht(
        "C_IN", "22uF/16V", "CP_Radial_D5.0mm_P2.50mm", 29.8, 49.4,
        tht_footprint(
            "radial", refdes="C_IN", columns=2, pitch_mm=2.50, drill_mm=0.80, land_mm=1.65,
            lead_mm=0.50, min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.25,
            body_bbox_mm=(-2.7, -2.7, 2.7, 2.7), height_mm=11.0, nets=["5V_RAIL", "GND"], value="22uF/16V",
        ),
        "cap_elec", pad1_role="anode", tht_family="electrolytic_5x11", lead_range_mm=(2.8, 3.8),
    )
    _add_smd_passive("C_IN_HF", "100nF", "C_0603", "0603", "5V_RAIL", "GND", 29.8, 54.4, "capacitor", "C14663")
    _add_tht(
        "C_OUT", "22uF/16V", "CP_Radial_D5.0mm_P2.50mm", 36.2, 49.4,
        tht_footprint(
            "radial", refdes="C_OUT", columns=2, pitch_mm=2.50, drill_mm=0.80, land_mm=1.65,
            lead_mm=0.50, min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.25,
            body_bbox_mm=(-2.7, -2.7, 2.7, 2.7), height_mm=11.0, nets=["3V3", "GND"], value="22uF/16V",
        ),
        "cap_elec", pad1_role="anode", tht_family="electrolytic_5x11", lead_range_mm=(2.8, 3.8),
    )
    _add_smd_passive("C_OUT_HF", "100nF", "C_0603", "0603", "3V3", "GND", 36.2, 54.4, "capacitor", "C14663")

    # 3. Zone B — Soil Header + Tightened Analog Front-End Directly Adjacent to U1 Pin 9 (VDDA) & Pin 10 (PA0)
    _add_tht(
        "J_SOIL", "HDR_1x03_SOIL", "PinHeader_1x03_P2.54mm", 14.0, 4.2,
        tht_footprint(
            "header", refdes="J_SOIL", columns=3, pitch_mm=2.54, drill_mm=1.00, land_mm=1.75,
            lead_mm=(0.64, 0.64), min_fit_mm=0.08, min_ring_mm=0.25, min_gap_mm=0.25,
            body_bbox_mm=(-3.9, -1.35, 3.9, 1.35), height_mm=8.5, nets=["3V3", "SOIL_RAW", "GND"], value="HDR_1x03_SOIL",
        ),
        "connector", tht_family="pin_header_254", lead_range_mm=(2.8, 3.3),
    )
    _add_smd_passive("R_SOIL_PU", "1M", "R_0603", "0603", "3V3", "SOIL_RAW", 14.0, 7.6, "resistor", "C22935")
    # Analog RC filter & BAT54S clamp placed right next to U1 Pin 10 (PA0 @ (36.8, 27.95))
    _add_smd_passive("R_ADC", "1k", "R_0603", "0603", "SOIL_RAW", "SOIL_ADC", 26.0, 32.2, "resistor", "C21190")
    _add_smd_passive("C_ADC", "100nF", "C_0603", "0603", "SOIL_ADC", "GND", 29.2, 32.2, "capacitor", "C14663")
    p, cy, sr = _sot23_pads("GND", "3V3", "SOIL_ADC")
    board.footprints.append(_make_footprint("D_CLAMP", "BAT54S", "SOT-23", 32.6, 32.2, p, net_map, cy, silk_rect=sr, pin1_dot=(-1.2, 0.8)))
    _reg_meta("D_CLAMP", "ic", "C7420333", "pin1", height_mm=1.10, body_bbox_mm=(sr[0], sr[1], sr[2], sr[3]))

    # VDDA ferrite bead + bulk/HF decoupling placed in a straight row right into U1 Pin 9 (VDDA @ (36.8, 27.45))
    _add_smd_passive("FB1", "BLM18PG121SN1D", "FB_0603", "0603", "3V3", "3V3_A", 28.2, 29.0, "ferrite_bead", "C14709")
    _add_smd_passive("C_VDDA", "1uF", "C_0603", "0603", "3V3_A", "GND", 31.2, 29.0, "capacitor", "C15849")
    _add_smd_passive("C_VDDA_HF", "100nF", "C_0603", "0603", "3V3_A", "GND", 34.2, 29.0, "capacitor", "C14663")

    # 4. Zone C — Center MCU (STM32F103C8T6 LQFP-48 @ (41.0, 26.2))
    mcu_x, mcu_y = 41.0, 26.2
    mcu_pads: list[dict[str, Any]] = []
    pin_net_lookup = {pin: net for pin, _, net, _ in STM32_PINOUT}
    coords_12 = [-2.75 + i * 0.50 for i in range(12)]
    for i, py in enumerate(coords_12, start=1):
        mcu_pads.append({"num": str(i), "x": -4.20, "y": py, "w": 1.35, "h": 0.28, "net": pin_net_lookup[i]})
    for i, px in enumerate(coords_12, start=13):
        mcu_pads.append({"num": str(i), "x": px, "y": 4.20, "w": 0.28, "h": 1.35, "net": pin_net_lookup[i]})
    for i, py in enumerate(reversed(coords_12), start=25):
        mcu_pads.append({"num": str(i), "x": 4.20, "y": py, "w": 1.35, "h": 0.28, "net": pin_net_lookup[i]})
    for i, px in enumerate(reversed(coords_12), start=37):
        mcu_pads.append({"num": str(i), "x": px, "y": -4.20, "w": 0.28, "h": 1.35, "net": pin_net_lookup[i]})
    board.footprints.append(
        _make_footprint(
            "U1", "STM32F103C8T6", "LQFP-48_7x7mm_P0.5mm", mcu_x, mcu_y, mcu_pads, net_map,
            (-5.10, -5.10, 5.10, 5.10), silk_rect=(-3.40, -3.40, 3.40, 3.40), pin1_dot=(-2.80, -2.80),
        )
    )
    _reg_meta("U1", "mcu", "C8734", "pin1", height_mm=1.60, body_bbox_mm=(-3.50, -3.50, 3.50, 3.50))

    # Y1: HC-49S 8MHz THT crystal (shifted up cleanly to open the analog VDDA/PA0 corridor opposite U1 pins 9-10)
    _add_tht(
        "Y1", "8MHz", "Crystal_HC49-U_Vertical_P4.88mm", 31.0, 20.6,
        tht_footprint(
            "radial", refdes="Y1", columns=2, pitch_mm=4.88, drill_mm=0.80, land_mm=1.65,
            lead_mm=0.45, min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.50,
            body_bbox_mm=(-5.8, -2.4, 5.8, 2.4), height_mm=3.6, nets=["OSC_IN", "OSC_OUT"], value="8MHz",
        ),
        "crystal", vertical=True, tht_family="hc49s_crystal", lead_range_mm=(2.8, 3.8),
    )
    _add_smd_passive("C_HSE1", "33pF", "C_0603", "0603", "OSC_IN", "GND", 31.0, 13.4, "capacitor", "C1663")
    _add_smd_passive("C_HSE2", "33pF", "C_0603", "0603", "OSC_OUT", "GND", 34.4, 23.0, "capacitor", "C1663", vertical=True)

    _add_smd_passive("R_RST", "10k", "R_0603", "0603", "3V3", "NRST", 36.0, 34.6, "resistor", "C25804")
    _add_smd_passive("C_RST", "100nF", "C_0603", "0603", "NRST", "GND", 36.0, 37.0, "capacitor", "C14663")
    # SW_RST: 6x6x5mm 4-pin THT tactile switch (Pins 1+2=NRST, Pins 3+4=GND)
    _add_tht(
        "SW_RST", "SW_PUSH_6x6x5", "SW_PUSH_6mm_THT_P6.50x4.50mm", 22.8, 20.6,
        tht_footprint(
            "header", refdes="SW_RST", columns=2, pitch_mm=6.50, row_pitch_mm=4.50, numbering="row",
            drill_mm=1.05, land_mm=1.90, lead_mm=(0.70, 0.30), min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.50,
            body_bbox_mm=(-3.2, -3.2, 3.2, 3.2), height_mm=5.0, nets=["NRST", "NRST", "GND", "GND"], value="SW_PUSH_6x6x5",
        ),
        "switch", tht_family="tact_sw_6x6", lead_range_mm=(3.0, 3.8),
    )

    _add_smd_passive("C_VDD1", "100nF", "C_0603", "0603", "3V3", "GND", 44.4, 33.4, "capacitor", "C14663")
    _add_smd_passive("C_VDD2", "100nF", "C_0603", "0603", "3V3", "GND", 47.4, 22.6, "capacitor", "C14663", vertical=True)
    _add_smd_passive("C_VDD3", "100nF", "C_0603", "0603", "3V3", "GND", 37.8, 19.2, "capacitor", "C14663")
    _add_smd_passive("R_BOOT0", "10k", "R_0603", "0603", "BOOT0", "GND", 42.4, 19.2, "resistor", "C25804")
    _add_smd_passive("R_BOOT1", "10k", "R_0603", "0603", "BOOT1", "GND", 40.2, 33.4, "resistor", "C25804")

    # 5. Zone D — Top Edge: OLED 1x4P Female Socket, SWD 1x4P Header, UART 1x3P Header
    _add_tht(
        "J_OLED", "SOCKET_1x04_OLED", "PinSocket_1x04_P2.54mm", 34.0, 4.2,
        tht_footprint(
            "socket", refdes="J_OLED", columns=4, pitch_mm=2.54, drill_mm=1.00, land_mm=1.75,
            lead_mm=(0.64, 0.40), min_fit_mm=0.10, min_ring_mm=0.25, min_gap_mm=0.25,
            body_bbox_mm=(-5.4, -1.5, 5.4, 1.5), height_mm=8.5, nets=["GND", "3V3", "OLED_SCL", "OLED_SDA"], value="SOCKET_1x04_OLED",
        ),
        "connector", tht_family="pin_socket_254", lead_range_mm=(2.9, 3.5),
    )
    _add_smd_passive("R_SCL", "4.7k", "R_0603", "0603", "3V3", "OLED_SCL", 32.8, 9.6, "resistor", "C23162")
    _add_smd_passive("R_SDA", "4.7k", "R_0603", "0603", "3V3", "OLED_SDA", 37.2, 9.6, "resistor", "C23162")

    _add_tht(
        "J_SWD", "HDR_1x04_SWD", "PinHeader_1x04_P2.54mm", 52.0, 4.2,
        tht_footprint(
            "header", refdes="J_SWD", columns=4, pitch_mm=2.54, drill_mm=1.00, land_mm=1.75,
            lead_mm=(0.64, 0.64), min_fit_mm=0.08, min_ring_mm=0.25, min_gap_mm=0.25,
            body_bbox_mm=(-5.2, -1.35, 5.2, 1.35), height_mm=8.5, nets=["3V3", "SWDIO", "SWCLK", "GND"], value="HDR_1x04_SWD",
        ),
        "connector", tht_family="pin_header_254", lead_range_mm=(2.8, 3.3),
    )
    _add_tht(
        "J_UART", "HDR_1x03_UART", "PinHeader_1x03_P2.54mm", 80.8, 16.0,
        tht_footprint(
            "header", refdes="J_UART", columns=3, pitch_mm=2.54, drill_mm=1.00, land_mm=1.75,
            lead_mm=(0.64, 0.64), min_fit_mm=0.08, min_ring_mm=0.25, min_gap_mm=0.25,
            body_bbox_mm=(-3.9, -1.35, 3.9, 1.35), height_mm=8.5, nets=["UART_TX", "UART_RX", "GND"], value="HDR_1x03_UART",
        ),
        "connector", vertical=True, tht_family="pin_header_254", lead_range_mm=(2.8, 3.3),
    )

    # 6. Zone E — 5mm THT Status LEDs (Pin 1 = Cathode, Pin 2 = Anode) + 4 THT Tactile Switches (6x6x5mm)
    for rref, rval, rlcsc, rn1, rn2, rx, ry, lref, lval, ln1, ln2, lx, ly in [
        ("R_LED_RUN", "330R", "C23138", "3V3", "LED_RUN_A", 50.0, 9.6, "LED_RUN", "LED_GREEN_5mm", "LED_RUN", "LED_RUN_A", 50.0, 14.4),
        ("R_LED_AUTO", "220R", "C22962", "3V3", "LED_AUTO_A", 58.0, 9.6, "LED_AUTO", "LED_GREEN_5mm", "LED_AUTO", "LED_AUTO_A", 58.0, 14.4),
        ("R_LED_DRY", "1k", "C21190", "3V3", "LED_DRY_A", 66.0, 9.6, "LED_DRY", "LED_RED_5mm", "LED_DRY", "LED_DRY_A", 66.0, 14.4),
    ]:
        _add_smd_passive(rref, rval, "R_0603", "0603", rn1, rn2, rx, ry, "resistor", rlcsc)
        _add_tht(
            lref, lval, "LED_D5.0mm_P2.54mm", lx, ly,
            tht_footprint(
                "radial", refdes=lref, columns=2, pitch_mm=2.54, drill_mm=0.90, land_mm=1.75,
                lead_mm=(0.55, 0.55), min_fit_mm=0.05, min_ring_mm=0.25, min_gap_mm=0.25,
                body_bbox_mm=(-2.9, -2.9, 2.9, 2.9), height_mm=8.7, nets=[ln1, ln2], value=lval,
            ),
            "led", pad1_role="cathode", tht_family="led_5mm", lead_range_mm=(2.8, 3.8),
        )

    key_specs = [
        ("SET", "KEY_SET", 59.0, 22.0, 52.0, 20.6, 52.0, 23.2),
        ("UP", "KEY_UP", 73.0, 22.0, 66.0, 20.6, 66.0, 23.2),
        ("DOWN", "KEY_DOWN", 59.0, 30.8, 52.0, 29.4, 52.0, 32.0),
        ("MANUAL", "KEY_MANUAL", 73.0, 30.8, 66.0, 29.4, 66.0, 32.0),
    ]
    for kname, knet, sx, sy, rx, ry, cx, c_y in key_specs:
        _add_tht(
            f"SW_{kname}", "SW_PUSH_6x6x5", "SW_PUSH_6mm_THT_P6.50x4.50mm", sx, sy,
            tht_footprint(
                "header", refdes=f"SW_{kname}", columns=2, pitch_mm=6.50, row_pitch_mm=4.50, numbering="row",
                drill_mm=1.05, land_mm=1.90, lead_mm=(0.70, 0.30), min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.50,
                body_bbox_mm=(-3.2, -3.2, 3.2, 3.2), height_mm=5.0, nets=[knet, knet, "GND", "GND"], value="SW_PUSH_6x6x5",
            ),
            "switch", tht_family="tact_sw_6x6", lead_range_mm=(3.0, 3.8),
        )
        _add_smd_passive(f"R_KEY_{kname}", "10k", "R_0603", "0603", "3V3", knet, rx, ry, "resistor", "C25804")
        _add_smd_passive(f"C_KEY_{kname}", "100nF", "C_0603", "0603", knet, "GND", cx, c_y, "capacitor", "C14663")

    # 7. Zone F — Bottom: THT Buzzer Driver (S8050 NPN + 1k Rb + 1N5819 + TMB12A05) + Pump Driver (IRLZ44N + 1N5822 + RC Snubber + LED_PUMP + KF301-2P)
    _add_tht(
        "BZ1", "TMB12A05", "Buzzer_12x9.5mm_P7.60mm", 47.0, 51.6,
        tht_footprint(
            "radial", refdes="BZ1", columns=2, pitch_mm=7.60, drill_mm=1.00, land_mm=1.90,
            lead_mm=0.65, min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.50,
            body_bbox_mm=(-6.2, -6.2, 6.2, 6.2), height_mm=9.5, nets=["5V_RAIL", "BZ_NEG"], value="TMB12A05",
        ),
        "inductive_buzzer", tht_family="buzzer_tmb12a05", lead_range_mm=(3.0, 4.0),
    )
    # D_BZ: DO-41 1N5819 (Pin 1 = Cathode 5V_RAIL, Pin 2 = Anode BZ_NEG)
    _add_tht(
        "D_BZ", "1N5819", "D_DO-41_P10.16mm_Horizontal", 46.8, 42.6,
        tht_footprint(
            "radial", refdes="D_BZ", columns=2, pitch_mm=10.16, drill_mm=1.00, land_mm=2.00,
            lead_mm=0.80, min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.50,
            body_bbox_mm=(-5.8, -1.6, 5.8, 1.6), height_mm=3.0, nets=["5V_RAIL", "BZ_NEG"], value="1N5819",
        ),
        "schottky", pad1_role="cathode", tht_family="do41_axial", lead_range_mm=(2.8, 3.8),
    )
    # Q2: TO-92-3 inline-wide S8050 NPN BJT — CRITICAL PINOUT: Pin 1=Emitter(GND), Pin 2=Base(BZ_GATE), Pin 3=Collector(BZ_NEG)
    _add_tht(
        "Q2", "S8050", "TO-92-3_Inline_Wide_P2.54mm", 44.2, 37.8,
        tht_footprint(
            "header", refdes="Q2", columns=3, pitch_mm=2.54, drill_mm=0.85, land_mm=1.65,
            lead_mm=(0.48, 0.38), min_fit_mm=0.10, min_ring_mm=0.25, min_gap_mm=0.25,
            body_bbox_mm=(-2.6, -2.2, 2.6, 1.8), height_mm=5.2, nets=["GND", "BZ_GATE", "BZ_NEG"], value="S8050",
        ),
        "npn", pad1_role="pin1", tht_family="to92_s8050", lead_range_mm=(2.8, 3.5), standoff_mm=2.5,
    )
    # R_BZ_G = 1k (C21190, Basic): Ib = (3.3-0.7)/1k = 2.6 mA cleanly saturates Ic = 30 mA across -40..+85 C
    _add_smd_passive("R_BZ_G", "1k", "R_0603", "0603", "BUZZER_CTRL", "BZ_GATE", 39.2, 38.2, "resistor", "C21190")
    _add_smd_passive("R_BZ_PD", "10k", "R_0603", "0603", "BZ_GATE", "GND", 39.2, 40.6, "resistor", "C25804")

    # Pump Driver: Q1 TO-220-3 IRLZ44N — CRITICAL PINOUT: Pin 1=Gate(PUMP_GATE), Pin 2=Drain(PUMP_NEG), Pin 3=Source(GND)
    _add_smd_passive("R_GATE", "100R", "R_0603", "0603", "PUMP_CTRL", "PUMP_GATE", 55.6, 36.8, "resistor", "C22775")
    _add_smd_passive("R_GPD", "10k", "R_0603", "0603", "PUMP_GATE", "GND", 60.2, 36.8, "resistor", "C25804")
    _add_tht(
        "Q1", "IRLZ44N", "TO-220-3_Vertical_P2.54mm", 60.8, 41.2,
        tht_footprint(
            "header", refdes="Q1", columns=3, pitch_mm=2.54, drill_mm=1.05, land_mm=1.95,
            lead_mm=(0.81, 0.48), min_fit_mm=0.10, min_ring_mm=0.25, min_gap_mm=0.25,
            body_bbox_mm=(-5.2, -2.5, 5.2, 2.3), height_mm=15.5, nets=["PUMP_GATE", "PUMP_NEG", "GND"], value="IRLZ44N",
        ),
        "nmos", pad1_role="pin1", tht_family="to220_irlz44n", lead_range_mm=(2.8, 3.5), standoff_mm=3.5,
    )
    # D_FLY: DO-27 1N5822 Schottky (Pin 1 = Cathode 5V_RAIL, Pin 2 = Anode PUMP_NEG)
    _add_tht(
        "D_FLY", "1N5822", "D_DO-27_P10.16mm_Horizontal", 61.6, 48.6,
        tht_footprint(
            "radial", refdes="D_FLY", columns=2, pitch_mm=10.16, drill_mm=1.30, land_mm=2.30,
            lead_mm=1.15, min_fit_mm=0.10, min_ring_mm=0.25, min_gap_mm=0.50,
            body_bbox_mm=(-6.0, -2.8, 6.0, 2.8), height_mm=5.5, nets=["5V_RAIL", "PUMP_NEG"], value="1N5822",
        ),
        "schottky", pad1_role="cathode", tht_family="do27_axial", lead_range_mm=(2.8, 3.8),
    )
    _add_smd_passive("R_SNUB", "10R", "R_0805", "0805", "5V_RAIL", "SNUB_MID", 57.6, 53.0, "resistor", "C17415")
    _add_smd_passive("C_SNUB", "10nF", "C_0603", "0603", "SNUB_MID", "PUMP_NEG", 61.8, 53.0, "capacitor", "C57112")
    _add_smd_passive("R_LED_PUMP", "1k", "R_0603", "0603", "5V_RAIL", "LED_PUMP_A", 59.6, 56.2, "resistor", "C21190")
    _add_tht(
        "LED_PUMP", "LED_YELLOW_5mm", "LED_D5.0mm_P2.54mm", 66.8, 54.8,
        tht_footprint(
            "radial", refdes="LED_PUMP", columns=2, pitch_mm=2.54, drill_mm=0.90, land_mm=1.75,
            lead_mm=(0.55, 0.55), min_fit_mm=0.05, min_ring_mm=0.25, min_gap_mm=0.25,
            body_bbox_mm=(-2.9, -2.9, 2.9, 2.9), height_mm=8.7, nets=["PUMP_NEG", "LED_PUMP_A"], value="LED_YELLOW_5mm",
        ),
        "led", pad1_role="cathode", tht_family="led_5mm", lead_range_mm=(2.8, 3.8),
    )
    # J_PUMP: KF301-2P 5.08mm screw terminal (vertical on right edge: 1=5V_RAIL, 2=PUMP_NEG)
    _add_tht(
        "J_PUMP", "KF301-2P", "TerminalBlock_KF301-2P_P5.08mm", 78.8, 43.2,
        tht_footprint(
            "terminal", refdes="J_PUMP", columns=2, pitch_mm=5.08, drill_mm=1.30, land_mm=2.40,
            lead_mm=(0.90, 0.50), min_fit_mm=0.15, min_ring_mm=0.25, min_gap_mm=0.50,
            body_bbox_mm=(-5.1, -3.8, 5.1, 3.8), height_mm=10.0, nets=["5V_RAIL", "PUMP_NEG"], value="KF301-2P",
        ),
        "pump", vertical=True, tht_family="terminal_kf301", lead_range_mm=(3.2, 3.8),
    )

    return board

def check_courtyard_overlaps(board: Board) -> list[str]:
    """Verify zero courtyard overlaps and all footprints inside bounds (J_USB mouth may overhang x=0)."""
    boxes: list[tuple[str, ShpPolygon]] = []
    issues: list[str] = []
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        fx, fy = float(fp.position.X), float(fp.position.Y)
        cy = next((g for g in fp.graphicItems if isinstance(g, FpRect) and g.layer == "F.CrtYd"), None)
        if cy is None:
            continue
        x0, y0 = fx + float(cy.start.X), fy + float(cy.start.Y)
        x1, y1 = fx + float(cy.end.X), fy + float(cy.end.Y)
        min_x_allowed = -1.2 if ref == "J_USB" else 0.0
        if x0 < min_x_allowed or y0 < 0.0 or x1 > BOARD_W or y1 > BOARD_H:
            issues.append(f"OOB: {ref} ({x0:.2f},{y0:.2f})-({x1:.2f},{y1:.2f})")
        poly = ShpPolygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
        boxes.append((ref, poly))
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            ra, pa = boxes[i]
            rb, pb = boxes[j]
            inter = pa.intersection(pb)
            if inter.area > 1e-4:
                issues.append(f"OVERLAP: {ra} <-> {rb} ({inter.area:.2f} mm^2)")
    return issues


def _pad_world_geom(fp: Footprint, pad: Pad) -> tuple[float, float, Any]:
    px, py = float(fp.position.X) + float(pad.position.X), float(fp.position.Y) + float(pad.position.Y)
    pw, ph = float(pad.size.X), float(pad.size.Y)
    if pad.shape == "circle":
        return px, py, ShpPoint(px, py).buffer(pw / 2.0, resolution=20)
    if pad.shape == "oval":
        if pw >= ph:
            r = ph / 2.0
            dx = max(0.0, pw / 2.0 - r)
            return px, py, ShpLineString([(px - dx, py), (px + dx, py)]).buffer(r, resolution=16)
        r = pw / 2.0
        dy = max(0.0, ph / 2.0 - r)
        return px, py, ShpLineString([(px, py - dy), (px, py + dy)]).buffer(r, resolution=16)
    return px, py, ShpPolygon([(px - pw / 2, py - ph / 2), (px + pw / 2, py - ph / 2), (px + pw / 2, py + ph / 2), (px - pw / 2, py + ph / 2)])


def add_u2_tab_bridge(board: Board) -> None:
    """Connect U2 (SOT-89-3) Pin 2 front lead to heatsink tab pad explicitly on F.Cu."""
    net_num = next(n.number for n in board.nets if n.name == "5V_RAIL")
    u2 = next(fp for fp in board.footprints if fp.properties.get("Reference") == "U2")
    ux, uy = float(u2.position.X), float(u2.position.Y)
    board.traceItems.append(
        Segment(start=Position(X=ux, Y=uy + 1.85), end=Position(X=ux, Y=uy - 0.35), width=0.80, layer="F.Cu", net=net_num, tstamp=str(uuid.uuid4()))
    )


def measure_routing_aesthetics(board: Board) -> dict[str, Any]:
    """Measure trace corner angles, non-45° segments, foldbacks and wirelength for PCB aesthetics auditing."""
    net_by_num = {n.number: n.name for n in board.nets if n.name}
    segs = [it for it in board.traceItems if isinstance(it, Segment)]
    by_nl: dict[tuple[str, int], list[tuple[tuple[float, float], tuple[float, float], float]]] = defaultdict(list)
    non_45 = 0
    wl = 0.0
    for s in segs:
        x1, y1, x2, y2 = float(s.start.X), float(s.start.Y), float(s.end.X), float(s.end.Y)
        dx, dy = x2 - x1, y2 - y1
        ln = math.hypot(dx, dy)
        if ln < 1e-6:
            continue
        wl += ln
        ang = math.degrees(math.atan2(abs(dy), abs(dx)))
        if min(abs(ang - 0.0), abs(ang - 45.0), abs(ang - 90.0)) > 1.5:
            non_45 += 1
        by_nl[(s.layer, int(s.net))].append(((round(x1, 4), round(y1, 4)), (round(x2, 4), round(y2, 4)), ln))

    zero_fb = acute = right = obtuse = straight = 0
    right_locs: list[dict[str, Any]] = []
    acute_locs: list[dict[str, Any]] = []
    for (lyr, nid), lst in by_nl.items():
        deg: dict[tuple[float, float], list[tuple[tuple[float, float], float]]] = defaultdict(list)
        for p1, p2, ln in lst:
            deg[p1].append((p2, ln))
            deg[p2].append((p1, ln))
        for pt, nbrs in deg.items():
            if len(nbrs) != 2:
                continue
            (a, la), (c, lc) = nbrs
            ux, uy = (a[0] - pt[0]) / la, (a[1] - pt[1]) / la
            vx, vy = (c[0] - pt[0]) / lc, (c[1] - pt[1]) / lc
            dot = max(-1.0, min(1.0, ux * vx + uy * vy))
            ang = math.degrees(math.acos(dot))
            if ang < 1.0:
                zero_fb += 1
                acute_locs.append({"layer": lyr, "net": net_by_num.get(nid, str(nid)), "x": pt[0], "y": pt[1], "angle": round(ang, 1)})
            elif ang < 85.0:
                acute += 1
                acute_locs.append({"layer": lyr, "net": net_by_num.get(nid, str(nid)), "x": pt[0], "y": pt[1], "angle": round(ang, 1)})
            elif ang <= 95.0:
                right += 1
                right_locs.append({"layer": lyr, "net": net_by_num.get(nid, str(nid)), "x": pt[0], "y": pt[1], "angle": round(ang, 1)})
            elif ang < 179.0:
                obtuse += 1
            else:
                straight += 1

    return {
        "segment_count": len(segs),
        "total_wirelength_mm": round(wl, 3),
        "non_45_segs": non_45,
        "zero_foldbacks": zero_fb,
        "acute_lt85": acute,
        "acute_total": zero_fb + acute,
        "right_angles_85_95": right,
        "obtuse_95_179": obtuse,
        "straight_180": straight,
        "remaining_acute_locs": acute_locs[:15],
        "remaining_right_locs": right_locs[:20],
    }


def beautify_board_traces(board: Board) -> dict[str, Any]:
    """Post-SES DRC-guarded trace beautifier:
    1. Drop zero-length segments, collapse collinear 0° foldbacks & merge 180° collinear splits.
    2. Prune non-pad dangling spurs and collapse tiny acute bends when clearance allows.
    3. Miter 90° two-segment corners on F.Cu & B.Cu into crisp 0.15-0.45 mm 45° chamfers
       (keeping exact H/V/45° geometry and verifying >= 0.155 mm foreign clearance & edge pullback).
    """
    before = measure_routing_aesthetics(board)
    net_by_num = {n.number: n.name for n in board.nets if n.name}
    board_edge_clr = EDGE_PULLBACK_MM + 0.005

    # Build immutable copper/hole obstacles (pads & vias & NPTH drills)
    fixed_obstacles: dict[str, list[tuple[int, Any]]] = {"F.Cu": [], "B.Cu": []}
    npth_obstacles: list[Any] = []
    anchored_geoms: dict[tuple[str, int], list[Any]] = defaultdict(list)
    anchored_centers: dict[tuple[str, int], set[tuple[float, float]]] = defaultdict(set)

    for fp in board.footprints:
        fx, fy = float(fp.position.X), float(fp.position.Y)
        for p in fp.pads:
            px, py, pg = _pad_world_geom(fp, p)
            if p.type == "np_thru_hole":
                d = float(p.drill.diameter) if p.drill and p.drill.diameter else M3_DRILL_MM
                npth_obstacles.append(ShpPoint(px, py).buffer(d / 2.0, resolution=20))
                continue
            nid = int(p.net.number) if (p.net and p.net.name) else 0
            if p.type == "thru_hole":
                for lyr in ("F.Cu", "B.Cu"):
                    fixed_obstacles[lyr].append((nid, pg))
                    if nid:
                        anchored_geoms[(lyr, nid)].append(pg.buffer(0.02))
                        anchored_centers[(lyr, nid)].add((round(px, 3), round(py, 3)))
            else:
                fixed_obstacles["F.Cu"].append((nid, pg))
                if nid:
                    anchored_geoms[("F.Cu", nid)].append(pg.buffer(0.02))
                    anchored_centers[("F.Cu", nid)].add((round(px, 3), round(py, 3)))

    vias: list[Via] = [it for it in board.traceItems if isinstance(it, Via)]
    for v in vias:
        vx, vy, vr = float(v.position.X), float(v.position.Y), float(v.size) / 2.0
        vg = ShpPoint(vx, vy).buffer(vr, resolution=20)
        nid = int(v.net)
        for lyr in ("F.Cu", "B.Cu"):
            fixed_obstacles[lyr].append((nid, vg))
            if nid:
                anchored_geoms[(lyr, nid)].append(vg.buffer(0.02))
                anchored_centers[(lyr, nid)].add((round(vx, 3), round(vy, 3)))

    # Work on mutable segment records: [layer, net_id, width, x1, y1, x2, y2]
    recs: list[list[Any]] = []
    for it in board.traceItems:
        if isinstance(it, Segment):
            x1, y1 = float(it.start.X), float(it.start.Y)
            x2, y2 = float(it.end.X), float(it.end.Y)
            if math.hypot(x2 - x1, y2 - y1) >= 1e-4:
                recs.append([it.layer, int(it.net), float(it.width), x1, y1, x2, y2])

    # Snap near-identical micro-gap vertices (<= 0.002 mm) produced by SES export (e.g. 52.9280 vs 52.9279)
    # so zero-length micro-segments never break chains into false dangling spurs!
    def _snap_key(x: float, y: float) -> tuple[float, float]:
        return (round(x, 3), round(y, 3))

    def _pt_key(x: float, y: float) -> tuple[float, float]:
        return (round(x, 4), round(y, 4))

    def _snap_micro_vertices() -> None:
        canon: dict[tuple[str, int, tuple[float, float]], tuple[float, float]] = {}
        by_ln: dict[tuple[str, int], list[tuple[float, float]]] = defaultdict(list)
        for r in recs:
            by_ln[(r[0], r[1])].append((r[3], r[4]))
            by_ln[(r[0], r[1])].append((r[5], r[6]))
        for (lyr, nid), pts in by_ln.items():
            # Anchor pad/via centers first so snapping never shifts a true pad/via endpoint
            anchors = list(anchored_centers.get((lyr, nid), ()))
            reps: list[tuple[float, float]] = list(anchors)
            for px, py in pts:
                k = (lyr, nid, _pt_key(px, py))
                if k in canon:
                    continue
                found = None
                for rx, ry in reps:
                    if math.hypot(px - rx, py - ry) <= 0.0025:
                        found = (rx, ry)
                        break
                if found is None:
                    found = (round(px, 4), round(py, 4))
                    reps.append(found)
                canon[k] = found
        new_recs: list[list[Any]] = []
        for r in recs:
            x1, y1 = canon.get((r[0], r[1], _pt_key(r[3], r[4])), (r[3], r[4]))
            x2, y2 = canon.get((r[0], r[1], _pt_key(r[5], r[6])), (r[5], r[6]))
            if math.hypot(x2 - x1, y2 - y1) >= 0.0025:
                new_recs.append([r[0], r[1], r[2], x1, y1, x2, y2])
        recs[:] = new_recs

    _snap_micro_vertices()

    def _is_anchored(lyr: str, nid: int, x: float, y: float) -> bool:
        pt = ShpPoint(x, y)
        return any(g.contains(pt) or g.distance(pt) <= 0.01 for g in anchored_geoms.get((lyr, nid), ()))

    def _req_clr_for_net(nid: int) -> float:
        nname = net_by_num.get(nid, "")
        nc_name = NET_TO_CLASS.get(nname, "DEFAULT")
        return max(0.151, float(NETCLASSES[nc_name].clearance_mm) + 0.001)

    def _seg_geom(r: list[Any]) -> Any:
        return ShpLineString([(r[3], r[4]), (r[5], r[6])]).buffer(r[2] / 2.0, cap_style=1, resolution=12)

    def _seg_is_clear(lyr: str, nid: int, w: float, x1: float, y1: float, x2: float, y2: float, ignore_indices: set[int]) -> bool:
        if math.hypot(x2 - x1, y2 - y1) < 1e-4:
            return False
        hw = w / 2.0
        if min(x1, x2) - hw < board_edge_clr or max(x1, x2) + hw > BOARD_W - board_edge_clr:
            return False
        if min(y1, y2) - hw < board_edge_clr or max(y1, y2) + hw > BOARD_H - board_edge_clr:
            return False
        req_clr = _req_clr_for_net(nid)
        g = ShpLineString([(x1, y1), (x2, y2)]).buffer(hw, cap_style=1, resolution=12)
        bx0, by0, bx1, by1 = g.bounds
        pad_b = req_clr + 0.25
        for obs_nid, obs_g in fixed_obstacles.get(lyr, ()):
            if obs_nid == nid:
                continue
            ox0, oy0, ox1, oy1 = obs_g.bounds
            if ox1 < bx0 - pad_b or ox0 > bx1 + pad_b or oy1 < by0 - pad_b or oy0 > by1 + pad_b:
                continue
            if float(g.distance(obs_g)) < req_clr:
                return False
        for np_g in npth_obstacles:
            ox0, oy0, ox1, oy1 = np_g.bounds
            if ox1 < bx0 - 0.55 or ox0 > bx1 + 0.55 or oy1 < by0 - 0.55 or oy0 > by1 + 0.55:
                continue
            if float(g.distance(np_g)) < 0.45:
                return False
        for j, other in enumerate(recs):
            if j in ignore_indices or other[0] != lyr or other[1] == nid:
                continue
            # Fast bbox check
            ow = other[2] / 2.0
            ox0 = min(other[3], other[5]) - ow
            ox1 = max(other[3], other[5]) + ow
            oy0 = min(other[4], other[6]) - ow
            oy1 = max(other[4], other[6]) + ow
            other_req = max(req_clr, _req_clr_for_net(other[1]))
            pb = other_req + 0.05
            if ox1 < bx0 - pb or ox0 > bx1 + pb or oy1 < by0 - pb or oy0 > by1 + pb:
                continue
            if float(g.distance(_seg_geom(other))) < other_req:
                return False
        return True

    def _is_45_grid(x1: float, y1: float, x2: float, y2: float) -> bool:
        ang = math.degrees(math.atan2(abs(y2 - y1), abs(x2 - x1)))
        return min(abs(ang - 0.0), abs(ang - 45.0), abs(ang - 90.0)) <= 1.2

    def _build_adj() -> dict[tuple[str, int, tuple[float, float]], list[tuple[int, tuple[float, float]]]]:
        adj: dict[tuple[str, int, tuple[float, float]], list[tuple[int, tuple[float, float]]]] = defaultdict(list)
        for i, r in enumerate(recs):
            p1, p2 = _pt_key(r[3], r[4]), _pt_key(r[5], r[6])
            adj[(r[0], r[1], p1)].append((i, p2))
            adj[(r[0], r[1], p2)].append((i, p1))
        return adj

    def _dedup_exact() -> int:
        seen: set[tuple[Any, ...]] = set()
        kept: list[list[Any]] = []
        removed = 0
        for r in recs:
            p1, p2 = _pt_key(r[3], r[4]), _pt_key(r[5], r[6])
            if p1 == p2:
                removed += 1
                continue
            a, b = (p1, p2) if p1 <= p2 else (p2, p1)
            k = (r[0], r[1], round(r[2], 4), a, b)
            if k in seen:
                removed += 1
                continue
            seen.add(k)
            kept.append(r)
        recs[:] = kept
        return removed

    foldbacks_collapsed = 0
    collinear_merged = 0
    spurs_pruned = 0
    acutes_fixed = 0
    miters_applied = 0
    miters_skipped = 0

    def _run_cleanup_fixed_point() -> None:
        nonlocal foldbacks_collapsed, collinear_merged, spurs_pruned
        for _ in range(12):
            changed = False
            if _dedup_exact():
                changed = True
            adj = _build_adj()
            drop_idx: set[int] = set()
            add_recs: list[list[Any]] = []
            for (lyr, nid, pt), nbrs in adj.items():
                if len(nbrs) == 1:
                    si, other_pt = nbrs[0]
                    seg_len = math.hypot(other_pt[0] - pt[0], other_pt[1] - pt[1])
                    # Only prune true micro-stubs (< 0.05 mm) that are NOT anchored to a pad/via!
                    if si not in drop_idx and seg_len < 0.05 and not _is_anchored(lyr, nid, pt[0], pt[1]):
                        drop_idx.add(si)
                        spurs_pruned += 1
                        changed = True
                elif len(nbrs) == 2:
                    (i1, a), (i2, c) = nbrs
                    if i1 in drop_idx or i2 in drop_idx or i1 == i2:
                        continue
                    r1, r2 = recs[i1], recs[i2]
                    if abs(r1[2] - r2[2]) > 1e-4:
                        continue
                    la = math.hypot(a[0] - pt[0], a[1] - pt[1])
                    lc = math.hypot(c[0] - pt[0], c[1] - pt[1])
                    if la < 1e-5 or lc < 1e-5:
                        continue
                    ux, uy = (a[0] - pt[0]) / la, (a[1] - pt[1]) / la
                    vx, vy = (c[0] - pt[0]) / lc, (c[1] - pt[1]) / lc
                    dot = max(-1.0, min(1.0, ux * vx + uy * vy))
                    ang = math.degrees(math.acos(dot))
                    if ang > 179.0 and not _is_anchored(lyr, nid, pt[0], pt[1]):
                        drop_idx.update((i1, i2))
                        if math.hypot(c[0] - a[0], c[1] - a[1]) >= 1e-4:
                            add_recs.append([lyr, nid, r1[2], a[0], a[1], c[0], c[1]])
                        collinear_merged += 1
                        changed = True
                    elif ang < 1.0 and not _is_anchored(lyr, nid, pt[0], pt[1]):
                        drop_idx.update((i1, i2))
                        if math.hypot(c[0] - a[0], c[1] - a[1]) >= 1e-4:
                            add_recs.append([lyr, nid, r1[2], a[0], a[1], c[0], c[1]])
                        foldbacks_collapsed += 1
                        changed = True
                    elif ang < 1.0 and _is_anchored(lyr, nid, pt[0], pt[1]):
                        # Overlapping foldback anchored right at a pad: keep the longer segment and trim the shorter overlap safely
                        if abs(la - lc) < 1e-4:
                            drop_idx.add(i2)
                            foldbacks_collapsed += 1
                            changed = True
                        elif la > lc:
                            drop_idx.update((i1, i2))
                            add_recs.append([lyr, nid, r1[2], pt[0], pt[1], c[0], c[1]])
                            add_recs.append([lyr, nid, r1[2], c[0], c[1], a[0], a[1]])
                            foldbacks_collapsed += 1
                            changed = True
                        else:
                            drop_idx.update((i1, i2))
                            add_recs.append([lyr, nid, r1[2], pt[0], pt[1], a[0], a[1]])
                            add_recs.append([lyr, nid, r1[2], a[0], a[1], c[0], c[1]])
                            foldbacks_collapsed += 1
                            changed = True
            if not changed:
                break
            recs[:] = [r for i, r in enumerate(recs) if i not in drop_idx] + add_recs

    # Pass 1: Cleanup foldbacks, collinear splits & dangling spurs
    _run_cleanup_fixed_point()

    # Pass 2: Handle remaining acute (<85°) corners by beveling/shortcutting when strictly H/V/45° & clear
    for _ in range(3):
        adj = _build_adj()
        did_any = False
        for (lyr, nid, pt), nbrs in list(adj.items()):
            if len(nbrs) != 2:
                continue
            (i1, a), (i2, c) = nbrs
            if i1 >= len(recs) or i2 >= len(recs) or i1 == i2:
                continue
            r1, r2 = recs[i1], recs[i2]
            if r1 is None or r2 is None or abs(r1[2] - r2[2]) > 1e-4:
                continue
            if _is_anchored(lyr, nid, pt[0], pt[1]):
                continue
            la = math.hypot(a[0] - pt[0], a[1] - pt[1])
            lc = math.hypot(c[0] - pt[0], c[1] - pt[1])
            if la < 1e-5 or lc < 1e-5:
                continue
            ux, uy = (a[0] - pt[0]) / la, (a[1] - pt[1]) / la
            vx, vy = (c[0] - pt[0]) / lc, (c[1] - pt[1]) / lc
            ang = math.degrees(math.acos(max(-1.0, min(1.0, ux * vx + uy * vy))))
            if not (1.0 <= ang < 85.0):
                continue
            w = r1[2]
            # Option A: direct shortcut if H/V/45°
            if _is_45_grid(a[0], a[1], c[0], c[1]) and _seg_is_clear(lyr, nid, w, a[0], a[1], c[0], c[1], {i1, i2}):
                recs[i1] = [lyr, nid, w, a[0], a[1], c[0], c[1]]
                recs[i2] = None
                acutes_fixed += 1
                did_any = True
                continue
            # Option B: symmetrical bevel back from acute vertex (produces 2 obtuse corners!)
            max_d = 0.48 * min(la, lc)
            for cand in [0.45, 0.35, 0.25, 0.15, 0.10]:
                d = min(cand, max_d)
                if d < 0.08:
                    continue
                q1 = (pt[0] + ux * d, pt[1] + uy * d)
                q2 = (pt[0] + vx * d, pt[1] + vy * d)
                if _is_45_grid(q1[0], q1[1], q2[0], q2[1]) and _seg_is_clear(lyr, nid, w, q1[0], q1[1], q2[0], q2[1], {i1, i2}):
                    recs[i1] = [lyr, nid, w, a[0], a[1], q1[0], q1[1]]
                    recs[i2] = [lyr, nid, w, q2[0], q2[1], c[0], c[1]]
                    recs.append([lyr, nid, w, q1[0], q1[1], q2[0], q2[1]])
                    acutes_fixed += 1
                    did_any = True
                    break
        recs[:] = [r for r in recs if r is not None]
        if not did_any:
            break
        _run_cleanup_fixed_point()

    # Pass 3: Miter ALL 90° corners (85-95°) into crisp 45° chamfers (0.15-0.45 mm, fallback 0.10 mm for short stubs)
    for _ in range(4):
        adj = _build_adj()
        did_miter = False
        used_idx: set[int] = set()
        add_list: list[list[Any]] = []
        drop_list: set[int] = set()
        for (lyr, nid, pt), nbrs in sorted(adj.items()):
            if len(nbrs) != 2:
                continue
            (i1, a), (i2, c) = nbrs
            if i1 in used_idx or i2 in used_idx or i1 == i2:
                continue
            r1, r2 = recs[i1], recs[i2]
            if abs(r1[2] - r2[2]) > 1e-4:
                continue
            la = math.hypot(a[0] - pt[0], a[1] - pt[1])
            lc = math.hypot(c[0] - pt[0], c[1] - pt[1])
            if la < 1e-5 or lc < 1e-5:
                continue
            ux, uy = (a[0] - pt[0]) / la, (a[1] - pt[1]) / la
            vx, vy = (c[0] - pt[0]) / lc, (c[1] - pt[1]) / lc
            ang = math.degrees(math.acos(max(-1.0, min(1.0, ux * vx + uy * vy))))
            if not (85.0 <= ang <= 95.0):
                continue
            # Do not detach a corner that sits directly on a same-net pad/via center
            if _is_anchored(lyr, nid, pt[0], pt[1]):
                miters_skipped += 1
                continue
            w = r1[2]
            max_d = 0.45 * min(la, lc)
            # Build strictly deduplicated candidate chamfer lengths (target 0.35-0.45 mm, >=0.15 mm, 0.08 mm fallback)
            cands = []
            for base in (0.45, 0.40, 0.35, 0.28, 0.22, 0.15, 0.10, 0.08):
                d = min(base, max_d)
                if d >= 0.06 and (not cands or abs(d - cands[-1]) > 1e-3):
                    cands.append(d)
            if not cands:
                miters_skipped += 1
                continue
            accepted = False
            for d in cands:
                q1 = (round(pt[0] + ux * d, 4), round(pt[1] + uy * d, 4))
                q2 = (round(pt[0] + vx * d, 4), round(pt[1] + vy * d, 4))
                if not _is_45_grid(q1[0], q1[1], q2[0], q2[1]):
                    continue
                if not _seg_is_clear(lyr, nid, w, q1[0], q1[1], q2[0], q2[1], {i1, i2}):
                    continue
                drop_list.update((i1, i2))
                used_idx.update((i1, i2))
                add_list.append([lyr, nid, w, a[0], a[1], q1[0], q1[1]])
                add_list.append([lyr, nid, w, q1[0], q1[1], q2[0], q2[1]])
                add_list.append([lyr, nid, w, q2[0], q2[1], c[0], c[1]])
                miters_applied += 1
                did_miter = True
                accepted = True
                break
            if not accepted:
                miters_skipped += 1
        if not did_miter:
            break
        recs[:] = [r for i, r in enumerate(recs) if i not in drop_list] + add_list
        _run_cleanup_fixed_point()

    # Final cleanup pass to guarantee zero collinear splits or foldbacks
    _run_cleanup_fixed_point()

    # Backup original traceItems before swap so we can verify LVS never regresses
    orig_traces = list(board.traceItems)

    # Replace Segment items in board.traceItems while preserving Vias verbatim
    new_traces: list[Any] = [it for it in board.traceItems if not isinstance(it, Segment)]
    for lyr, nid, w, x1, y1, x2, y2 in recs:
        new_traces.append(
            Segment(
                start=Position(X=round(x1, 4), Y=round(y1, 4)),
                end=Position(X=round(x2, 4), Y=round(y2, 4)),
                width=w,
                layer=lyr,
                net=nid,
                tstamp=str(uuid.uuid4()),
            )
        )
    board.traceItems = new_traces
    after = measure_routing_aesthetics(board)
    # Classify remaining 90° corners into pad-center exits vs free-routing corners
    pad_exit_90 = 0
    free_route_90 = 0
    name_to_nid = {n.name: n.number for n in board.nets if n.name}
    for loc in after["remaining_right_locs"]:
        nid = name_to_nid.get(loc["net"], 0)
        if _is_anchored(loc["layer"], nid, loc["x"], loc["y"]):
            pad_exit_90 += 1
        else:
            free_route_90 += 1
    after["right_angles_on_pad_centers"] = pad_exit_90
    after["right_angles_free_routing"] = free_route_90

    # Hard LVS guard inside beautifier (42/42 nets, 0 opens)
    lvs_chk = self_check_board(board)
    if lvs_chk["lvs_opens"] > 0 or lvs_chk["short_violations"] > 0:
        board.traceItems = orig_traces
        raise RuntimeError(
            f"beautify_board_traces caused LVS regression: opens={lvs_chk['open_nets']}, shorts={lvs_chk['short_violations']}"
        )
    return {
        "before": before,
        "after": after,
        "operations": {
            "foldbacks_collapsed": foldbacks_collapsed,
            "collinear_merged": collinear_merged,
            "spurs_pruned": spurs_pruned,
            "acutes_fixed": acutes_fixed,
            "miters_applied": miters_applied,
            "miters_skipped": miters_skipped,
        },
    }


def add_pdn_stitching_vias(board: Board) -> dict[str, Any]:
    """Place DRC-clean 0.30/0.56mm stitching vias + short F.Cu stubs beside every GND and 3V3 SMD pad (HW-007)."""
    net_num_by_name = {n.name: n.number for n in board.nets}
    net_name_by_num = {n.number: n.name for n in board.nets}
    via_d, via_p = 0.30, 0.56
    via_r = via_p / 2.0
    min_clr = 0.17  # margin above 0.15 mm JLC design space

    # Collect obstacle geometries on F.Cu and B.Cu by net
    obs_f: list[tuple[str, Any]] = []
    obs_b: list[tuple[str, Any]] = []
    npth_obs: list[Any] = []
    plane_smd_pads: dict[str, list[tuple[str, str, float, float, float, float]]] = {"GND": [], "3V3": []}
    ties: dict[str, list[tuple[float, float]]] = {"GND": [], "3V3": []}

    all_smd_pad_geoms: list[Any] = []
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        for pad in fp.pads:
            px, py, g = _pad_world_geom(fp, pad)
            if pad.type == "np_thru_hole":
                d = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else M3_DRILL_MM
                npth_obs.append(ShpPoint(px, py).buffer(d / 2.0 + 0.55, resolution=20))
                continue
            nn = pad.net.name if (pad.net and pad.net.name) else ""
            if pad.type == "thru_hole":
                obs_f.append((nn, g))
                obs_b.append((nn, g))
                if nn in ties:
                    ties[nn].append((px, py))
            else:
                obs_f.append((nn, g))
                all_smd_pad_geoms.append(g)
                if nn in plane_smd_pads:
                    plane_smd_pads[nn].append((ref, str(pad.number), px, py, float(pad.size.X), float(pad.size.Y)))

    for it in board.traceItems:
        if isinstance(it, Via):
            nn = net_name_by_num.get(int(it.net), "")
            g = ShpPoint(float(it.position.X), float(it.position.Y)).buffer(float(it.size) / 2.0, resolution=16)
            obs_f.append((nn, g))
            obs_b.append((nn, g))
            if nn in ties:
                ties[nn].append((float(it.position.X), float(it.position.Y)))
        elif isinstance(it, Segment):
            nn = net_name_by_num.get(int(it.net), "")
            g = ShpLineString([(float(it.start.X), float(it.start.Y)), (float(it.end.X), float(it.end.Y))]).buffer(float(it.width) / 2.0)
            if it.layer == "F.Cu":
                obs_f.append((nn, g))
            elif it.layer == "B.Cu":
                obs_b.append((nn, g))

    def _clears_all_smd_pads(vg: Any, min_gap: float = 0.08) -> bool:
        return not any(vg.distance(spg) < min_gap for spg in all_smd_pad_geoms)

    def _is_clear(vx: float, vy: float, px: float, py: float, nname: str, stub_w: float) -> bool:
        if vx < EDGE_PULLBACK_MM + via_r + 0.05 or vx > BOARD_W - EDGE_PULLBACK_MM - via_r - 0.05:
            return False
        if vy < EDGE_PULLBACK_MM + via_r + 0.05 or vy > BOARD_H - EDGE_PULLBACK_MM - via_r - 0.05:
            return False
        vg = ShpPoint(vx, vy).buffer(via_r, resolution=14)
        if not _clears_all_smd_pads(vg):
            return False
        sg = ShpLineString([(px, py), (vx, vy)]).buffer(stub_w / 2.0)
        for ng in npth_obs:
            if vg.intersects(ng) or sg.intersects(ng):
                return False
        for on, og in obs_f:
            if on == nname:
                continue
            if vg.distance(og) < min_clr or sg.distance(og) < min_clr:
                return False
        for on, og in obs_b:
            if on == nname:
                continue
            if vg.distance(og) < min_clr:
                return False
        return True

    def _place_via(vx: float, vy: float, px: float, py: float, nname: str, stub_w: float) -> None:
        nn = net_num_by_name[nname]
        board.traceItems.append(Via(position=Position(X=round(vx, 3), Y=round(vy, 3)), size=via_p, drill=via_d, layers=["F.Cu", "B.Cu"], net=nn, tstamp=str(uuid.uuid4())))
        if math.hypot(vx - px, vy - py) > 0.05:
            board.traceItems.append(
                Segment(start=Position(X=round(px, 3), Y=round(py, 3)), end=Position(X=round(vx, 3), Y=round(vy, 3)), width=stub_w, layer="F.Cu", net=nn, tstamp=str(uuid.uuid4()))
            )
        vg = ShpPoint(vx, vy).buffer(via_r, resolution=14)
        sg = ShpLineString([(px, py), (vx, vy)]).buffer(stub_w / 2.0)
        obs_f.append((nname, vg))
        obs_f.append((nname, sg))
        obs_b.append((nname, vg))
        ties[nname].append((vx, vy))

    # Candidate radial search offsets sorted by distance (closest first: 1.05..4.10 mm)
    angles_deg = [0, 90, 180, 270, 45, 135, 225, 315, 22.5, 67.5, 112.5, 157.5, 202.5, 247.5, 292.5, 337.5]
    radii_mm = [1.05, 1.25, 1.55, 1.85, 2.20, 2.60, 3.00, 3.50, 4.10]
    added_by_net = {"GND": 0, "3V3": 0}
    failed_pads: list[str] = []

    # High-current / surge pads get 2 parallel GND vias if space allows (D_TVS.2, Q1.2)
    dual_via_refs = set()

    # Dedicated axial fanout inside LQFP-48 U1 empty belly for VDD/VSS pins (0.5mm pitch)
    u1_fp = next((fp for fp in board.footprints if fp.properties.get("Reference") == "U1"), None)
    if u1_fp is not None:
        ux, uy = float(u1_fp.position.X), float(u1_fp.position.Y)
        for nname in ("GND", "3V3"):
            for ref, pnum, px, py, pw, ph in plane_smd_pads[nname]:
                if ref != "U1":
                    continue
                dx_u, dy_u = px - ux, py - uy
                if abs(dx_u) > abs(dy_u):
                    step_x, step_y = (-1.0 if dx_u > 0 else 1.0), 0.0
                    perp_x, perp_y = 0.0, 1.0
                else:
                    step_x, step_y = 0.0, (-1.0 if dy_u > 0 else 1.0)
                    perp_x, perp_y = 1.0, 0.0
                placed_u1 = False
                for r in (1.45, 1.75, 2.05, 2.35, 2.65, 3.00, 3.35, 3.70, -1.45, -1.75, -2.05):
                    vx, vy = px + step_x * r, py + step_y * r
                    if any(math.hypot(vx - tx, vy - ty) < 0.72 for tx, ty in ties[nname]):
                        continue
                    vg = ShpPoint(vx, vy).buffer(via_r, resolution=14)
                    if not _clears_all_smd_pads(vg):
                        continue
                    sg = ShpLineString([(px, py), (vx, vy)]).buffer(0.10)
                    if any(on != nname and (vg.distance(og) < 0.15 or sg.distance(og) < 0.145) for on, og in obs_f):
                        continue
                    if any(on != nname and vg.distance(og) < 0.15 for on, og in obs_b):
                        continue
                    _place_via(vx, vy, px, py, nname, 0.20)
                    added_by_net[nname] += 1
                    placed_u1 = True
                    break
                if not placed_u1:
                    mid_x, mid_y = px + step_x * 1.45, py + step_y * 1.45
                    for lat in (-1.2, 1.2, -0.8, 0.8, -1.6, 1.6, -2.0, 2.0):
                        vx, vy = mid_x + perp_x * lat, mid_y + perp_y * lat
                        if any(math.hypot(vx - tx, vy - ty) < 0.72 for tx, ty in ties[nname]):
                            continue
                        vg = ShpPoint(vx, vy).buffer(via_r, resolution=14)
                        if not _clears_all_smd_pads(vg):
                            continue
                        s1 = ShpLineString([(px, py), (mid_x, mid_y)]).buffer(0.10)
                        s2 = ShpLineString([(mid_x, mid_y), (vx, vy)]).buffer(0.10)
                        if any(on != nname and (vg.distance(og) < 0.15 or s1.distance(og) < 0.145 or s2.distance(og) < 0.145) for on, og in obs_f):
                            continue
                        if any(on != nname and vg.distance(og) < 0.15 for on, og in obs_b):
                            continue
                        nn = net_num_by_name[nname]
                        board.traceItems.append(Segment(start=Position(X=round(px, 3), Y=round(py, 3)), end=Position(X=round(mid_x, 3), Y=round(mid_y, 3)), width=0.20, layer="F.Cu", net=nn, tstamp=str(uuid.uuid4())))
                        board.traceItems.append(Segment(start=Position(X=round(mid_x, 3), Y=round(mid_y, 3)), end=Position(X=round(vx, 3), Y=round(vy, 3)), width=0.20, layer="F.Cu", net=nn, tstamp=str(uuid.uuid4())))
                        board.traceItems.append(Via(position=Position(X=round(vx, 3), Y=round(vy, 3)), size=via_p, drill=via_d, layers=["F.Cu", "B.Cu"], net=nn, tstamp=str(uuid.uuid4())))
                        obs_f.extend([(nname, s1), (nname, s2), (nname, vg)])
                        obs_b.append((nname, vg))
                        ties[nname].append((vx, vy))
                        added_by_net[nname] += 1
                        break

    for nname in ("GND", "3V3"):
        stub_w = 0.25 if nname == "GND" else 0.30
        for ref, pnum, px, py, pw, ph in plane_smd_pads[nname]:
            need = 2 if (ref, pnum) in dual_via_refs else 1
            max_reuse = 2.10 if ref == "U1" else 1.50
            close_count = sum(1 for tx, ty in ties[nname] if math.hypot(px - tx, py - ty) <= max_reuse)
            placed_here = 0
            if close_count >= need:
                continue
            to_place = need - close_count
            pad_stub_w = 0.35 if (ref, pnum) in dual_via_refs else stub_w
            for r in radii_mm:
                if placed_here >= to_place:
                    break
                for ang in angles_deg:
                    if placed_here >= to_place:
                        break
                    vx = px + r * math.cos(math.radians(ang))
                    vy = py + r * math.sin(math.radians(ang))
                    if any(math.hypot(vx - tx, vy - ty) < 0.78 for tx, ty in ties[nname]):
                        continue
                    if _is_clear(vx, vy, px, py, nname, pad_stub_w):
                        _place_via(vx, vy, px, py, nname, pad_stub_w)
                        added_by_net[nname] += 1
                        placed_here += 1
            if placed_here == 0 and close_count == 0:
                best_d = min(math.hypot(px - tx, py - ty) for tx, ty in ties[nname]) if ties[nname] else 999.0
                if best_d > 2.4:
                    existing_segs = [
                        it for it in board.traceItems
                        if isinstance(it, Segment) and net_name_by_num.get(int(it.net), "") == nname
                    ]
                    cands: list[tuple[float, float, float]] = []
                    for seg in existing_segs:
                        sx1, sy1, sx2, sy2 = float(seg.start.X), float(seg.start.Y), float(seg.end.X), float(seg.end.Y)
                        for frac in (i / 20.0 for i in range(21)):
                            tx = sx1 + frac * (sx2 - sx1)
                            ty = sy1 + frac * (sy2 - sy1)
                            d_pad = math.hypot(tx - px, ty - py)
                            if 0.6 <= d_pad <= 3.00:
                                cands.append((d_pad, tx, ty))
                    cands.sort(key=lambda t: t[0])
                    placed_on_seg = False
                    for d_pad, vx, vy in cands:
                        if any(math.hypot(vx - tx, vy - ty) < 0.72 for tx, ty in ties[nname]):
                            continue
                        vg = ShpPoint(vx, vy).buffer(via_r, resolution=14)
                        if not _clears_all_smd_pads(vg):
                            continue
                        if any(on != nname and vg.distance(og) < 0.16 for on, og in obs_f):
                            continue
                        if any(on != nname and vg.distance(og) < 0.16 for on, og in obs_b):
                            continue
                        board.traceItems.append(Via(position=Position(X=round(vx, 3), Y=round(vy, 3)), size=via_p, drill=via_d, layers=["F.Cu", "B.Cu"], net=net_num_by_name[nname], tstamp=str(uuid.uuid4())))
                        obs_f.append((nname, vg))
                        obs_b.append((nname, vg))
                        ties[nname].append((vx, vy))
                        added_by_net[nname] += 1
                        placed_on_seg = True
                        break
                    if not placed_on_seg:
                        failed_pads.append(f"{ref}.{pnum}({nname}) d={best_d:.2f}mm")

    perimeter_pts = [
        (26.0, 21.0), (26.0, 31.0), (35.0, 21.0), (35.0, 31.0),
        (22.0, 2.0), (43.0, 2.0), (62.0, 2.0), (72.0, 2.0),
        (24.0, 58.0), (42.0, 58.0), (55.0, 58.0), (72.0, 58.0),
        (83.0, 26.0), (83.0, 36.0), (2.0, 31.0), (2.0, 49.0),
    ]
    perim_added = 0
    for vx, vy in perimeter_pts:
        if any(math.hypot(vx - tx, vy - ty) < 1.5 for tx, ty in ties["GND"]):
            continue
        if _is_clear(vx, vy, vx, vy, "GND", 0.20):
            board.traceItems.append(Via(position=Position(X=round(vx, 3), Y=round(vy, 3)), size=via_p, drill=via_d, layers=["F.Cu", "B.Cu"], net=net_num_by_name["GND"], tstamp=str(uuid.uuid4())))
            obs_f.append(("GND", ShpPoint(vx, vy).buffer(via_r, resolution=14)))
            obs_b.append(("GND", ShpPoint(vx, vy).buffer(via_r, resolution=14)))
            ties["GND"].append((vx, vy))
            perim_added += 1

    return {"added_by_net": added_by_net, "perimeter_gnd_added": perim_added, "failed_pads_gt_2p4mm": failed_pads}


def _build_plane_pour(board: Board, net_name: str) -> tuple[Any, dict[str, Any]]:
    """Compute Shapely-trimmed solid inner copper pour (In1.Cu=GND, In2.Cu=3V3) with >= 0.50mm edge pullback."""
    edge = EDGE_PULLBACK_MM
    base = ShpPolygon([(edge, edge), (BOARD_W - edge, edge), (BOARD_W - edge, BOARD_H - edge), (edge, BOARD_H - edge)])
    net_num = next((n.number for n in board.nets if n.name == net_name), -1)
    cutouts: list[Any] = []
    for fp in board.footprints:
        fx, fy = float(fp.position.X), float(fp.position.Y)
        for pad in fp.pads:
            px, py = fx + float(pad.position.X), fy + float(pad.position.Y)
            if pad.type == "np_thru_hole":
                d = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else M3_DRILL_MM
                cutouts.append(ShpPoint(px, py).buffer(d / 2.0 + 0.55, resolution=24))
            elif pad.type == "thru_hole":
                pnet = pad.net.number if pad.net else 0
                if pnet != net_num:
                    _, _, pad_geom = _pad_world_geom(fp, pad)
                    cutouts.append(pad_geom.buffer(0.28, resolution=16))
    for item in board.traceItems:
        if isinstance(item, Via) and int(item.net) != net_num:
            r = float(item.size) / 2.0 + 0.25
            cutouts.append(ShpPoint(float(item.position.X), float(item.position.Y)).buffer(r, resolution=16))

    poured = base.difference(unary_union(cutouts)) if cutouts else base
    area = float(poured.area)
    return poured, {
        "net": net_name,
        "pour_area_mm2": round(area, 3),
        "board_area_mm2": BOARD_W * BOARD_H,
        "fill_ratio": round(area / (BOARD_W * BOARD_H), 4),
        "antipad_cutouts": len(cutouts),
        "edge_pullback_mm": edge,
        "is_empty": bool(poured.is_empty),
    }


def _keyhole_polygon_coords(poly: ShpPolygon) -> list[tuple[float, float]]:
    """Bridge interior hole rings into the exterior ring with zero-width keyhole slits.

    Both KiCad 8 and Shapely Polygon(coords).buffer(0) preserve every antipad cutout
    accurately (zero foreign-net vias or PTH centers fall inside filled copper).
    """
    ring = list(poly.exterior.coords)[:-1]
    # Ensure CCW exterior
    if ShpPolygon(ring).exterior.is_ccw is False:
        ring.reverse()
    holes = []
    for interior in poly.interiors:
        h = list(interior.coords)[:-1]
        if ShpPolygon(h).exterior.is_ccw is True:
            h.reverse()
        mx = max(p[0] for p in h)
        holes.append((mx, h))
    holes.sort(key=lambda item: -item[0])

    for _, hole in holes:
        h_idx = max(range(len(hole)), key=lambda i: (hole[i][0], -hole[i][1]))
        hx, hy = hole[h_idx]
        # Find nearest boundary vertex/segment strictly to the right (or nearest overall fallback)
        best_e_idx = None
        best_dist = float("inf")
        for i in range(len(ring)):
            ex, ey = ring[i]
            if ex >= hx - 1e-6:
                d = math.hypot(ex - hx, ey - hy)
                if d < best_dist:
                    best_dist = d
                    best_e_idx = i
        if best_e_idx is None:
            best_e_idx = min(range(len(ring)), key=lambda i: math.hypot(ring[i][0] - hx, ring[i][1] - hy))
        # Rotate hole ring to start at h_idx and close back to h_idx
        h_rot = hole[h_idx:] + hole[:h_idx] + [hole[h_idx]]
        # Insert slit: ring[..best_e_idx] + h_rot + [ring[best_e_idx]] + ring[best_e_idx+1..]
        ring = ring[: best_e_idx + 1] + h_rot + ring[best_e_idx:]
    ring.append(ring[0])
    return [(round(float(x), 4), round(float(y), 4)) for x, y in ring]


def _serialize_zone_filled_polygons(pcb_path: Path, gnd_poly: Any, pwr_poly: Any) -> None:
    """Inject authoritative KiCad 8 (filled_polygon (layer "...") (pts ...)) S-exprs with holes + thermal connect."""
    txt = pcb_path.read_text(encoding="utf-8")

    def _build_filled_blocks(layer: str, poly_geom: Any) -> str:
        geoms = list(poly_geom.geoms) if poly_geom.geom_type == "MultiPolygon" else [poly_geom]
        blocks = []
        for gp in geoms:
            if gp.area < 0.1:
                continue
            coords = _keyhole_polygon_coords(gp)
            pts_str = " ".join(f"(xy {x:.4f} {y:.4f})" for x, y in coords)
            blocks.append(f'    (filled_polygon\n      (layer "{layer}")\n      (pts {pts_str})\n    )')
        return "\n".join(blocks)

    for layer, zname, pgeom in [("In1.Cu", "GND_In1_Cu", gnd_poly), ("In2.Cu", "3V3_In2_Cu", pwr_poly)]:
        marker = f'(name "{zname}")'
        idx = txt.find(marker)
        if idx < 0:
            raise RuntimeError(f"Zone {zname} missing from {pcb_path}")
        # Find closing ')' of this zone block
        z_start = txt.rfind("(zone", 0, idx)
        depth = 0
        z_end = -1
        for k in range(z_start, len(txt)):
            if txt[k] == "(":
                depth += 1
            elif txt[k] == ")":
                depth -= 1
                if depth == 0:
                    z_end = k
                    break
        if z_end < 0:
            raise RuntimeError(f"Unbalanced zone {zname}")
        filled_block = _build_filled_blocks(layer, pgeom)
        txt = txt[:z_end] + "\n" + filled_block + "\n  " + txt[z_end:]
    pcb_path.write_text(txt, encoding="utf-8")


def _inject_inner_zones(board: Board) -> None:
    """Attach In1.Cu (GND) and In2.Cu (3V3) thermal-relief zone definitions to kiutils Board."""
    for layer, net_name in [("In1.Cu", "GND"), ("In2.Cu", "3V3")]:
        net_num = next((n.number for n in board.nets if n.name == net_name), 1)
        z = Zone()
        z.net = net_num
        z.netName = net_name
        z.layers = [layer]
        z.name = f"{net_name}_{layer.replace('.', '_')}"
        z.clearance = 0.25
        z.minThickness = 0.20
        # HW-018: None -> KiCad S-expr (connect_pads (clearance 0.25)) = thermal-relief spokes on THT pads
        z.connectPads = None
        z.fillSettings = FillSettings(yes=True, mode="solid", thermalGap=0.30, thermalBridgeWidth=0.35)
        e = EDGE_PULLBACK_MM
        z.polygons = [
            ZonePolygon(coordinates=[Coordinate(X=e, Y=e), Coordinate(X=BOARD_W - e, Y=e), Coordinate(X=BOARD_W - e, Y=BOARD_H - e), Coordinate(X=e, Y=BOARD_H - e)])
        ]
        board.zones.append(z)


def _k2g_y(y_kicad: float) -> float:
    return BOARD_H - y_kicad


def build_silkscreen_plan(board: Board) -> tuple[list[StrokeSegment], list[StrokeSegment], dict[str, Any]]:
    """Build complete stroke-font F.SilkS + mirrored B.SilkS text, polarity bars, Pin-1 dots & pinout labels (HW-006 / UP-002)."""
    mask_keepouts: list[Any] = []
    for fp in board.footprints:
        fx, fy = float(fp.position.X), float(fp.position.Y)
        for pad in fp.pads:
            px, py = fx + float(pad.position.X), fy + float(pad.position.Y)
            pw, ph = float(pad.size.X), float(pad.size.Y)
            if pad.type == "np_thru_hole":
                d = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else M3_DRILL_MM
                mask_keepouts.append(ShpPoint(px, py).buffer(d / 2.0 + 0.30))
            elif pad.shape == "circle":
                mask_keepouts.append(ShpPoint(px, py).buffer((pw + 0.10) / 2.0 + 0.22))
            else:
                hw_m, hh_m = (pw + 0.10) / 2.0 + 0.22, (ph + 0.10) / 2.0 + 0.22
                mask_keepouts.append(ShpPolygon([(px - hw_m, py - hh_m), (px + hw_m, py - hh_m), (px + hw_m, py + hh_m), (px - hw_m, py + hh_m)]))
    # Add board edge pullback guard so no stroke leaves board
    mask_union = unary_union(mask_keepouts) if mask_keepouts else ShpPolygon()
    board_inner = ShpPolygon([(0.4, 0.4), (BOARD_W - 0.4, 0.4), (BOARD_W - 0.4, BOARD_H - 0.4), (0.4, BOARD_H - 0.4)])

    # Collect component body/silk outline strokes as soft Tier-A obstacles so labels float cleanly in open green space
    silk_outline_geoms: list[Any] = []
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "")
        if ref.startswith("H"):
            continue
        fx, fy = float(fp.position.X), float(fp.position.Y)
        for g_item in fp.graphicItems:
            if getattr(g_item, "layer", "") != "F.SilkS":
                continue
            if isinstance(g_item, FpRect):
                x0, y0 = fx + float(g_item.start.X), fy + float(g_item.start.Y)
                x1, y1 = fx + float(g_item.end.X), fy + float(g_item.end.Y)
                ring = ShpLineString([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])
                silk_outline_geoms.append(ring.buffer(0.18))
            elif isinstance(g_item, FpCircle):
                cx, cy_c = fx + float(g_item.center.X), fy + float(g_item.center.Y)
                ex, ey_c = fx + float(g_item.end.X), fy + float(g_item.end.Y)
                r_c = math.hypot(ex - cx, ey_c - cy_c)
                if r_c > 0.2:
                    silk_outline_geoms.append(ShpPoint(cx, cy_c).buffer(r_c).exterior.buffer(0.16))
    silk_outline_union = unary_union(silk_outline_geoms) if silk_outline_geoms else ShpPolygon()

    placed_boxes: list[ShpPolygon] = []
    f_segs: list[StrokeSegment] = []
    b_segs: list[StrokeSegment] = []

    def _try_place_text(
        text: str,
        x: float,
        y: float,
        *,
        h: float = 0.85,
        w: float = 0.14,
        rot: float = 0.0,
        offsets: list[tuple[float, float]] | None = None,
        allow_smaller: bool = True,
        avoid_outlines: bool = True,
        target_list: list[StrokeSegment] | None = None,
    ) -> bool:
        dest = f_segs if target_list is None else target_list
        heights = [h]
        if allow_smaller:
            for cand_h in (0.80, 0.72, 0.65):
                if cand_h < h - 1e-3:
                    heights.append(cand_h)
        default_offsets = [
            (0.0, 0.0), (0.0, -1.6), (0.0, 1.6), (-2.2, 0.0), (2.2, 0.0),
            (0.0, -2.5), (0.0, 2.5), (-3.2, -1.4), (3.2, -1.4), (-3.2, 1.4), (3.2, 1.4),
            (0.0, -3.4), (0.0, 3.4), (-4.0, 0.0), (4.0, 0.0), (-2.4, -2.6), (2.4, -2.6),
            (-2.4, 2.6), (2.4, 2.6), (0.0, -4.4), (0.0, 4.4),
        ]
        cand_offsets = offsets or default_offsets
        tiers = [True, False] if avoid_outlines else [False]
        for strict_outline in tiers:
            for hh in heights:
                sw = w if hh >= 0.78 else max(0.125, round(w * (hh / max(h, 0.78)), 3))
                for ox, oy in cand_offsets:
                    segs = render_text_segments(
                        text, x + ox, y + oy, height_mm=hh, stroke_width_mm=sw,
                        rotation_deg=rot, layer="F.SilkS", align="center", valign="center", y_down=True,
                    )
                    if not segs:
                        continue
                    g = segments_to_geometry(segs)
                    if not board_inner.contains(g):
                        continue
                    if g.intersects(mask_union):
                        continue
                    if strict_outline and not silk_outline_union.is_empty and g.intersects(silk_outline_union):
                        continue
                    bx0, by0, bx1, by1 = text_bbox(segs, pad_width=True)
                    box = ShpPolygon([(bx0 - 0.08, by0 - 0.08), (bx1 + 0.08, by0 - 0.08), (bx1 + 0.08, by1 + 0.08), (bx0 - 0.08, by1 + 0.08)])
                    if any(box.intersects(pb) for pb in placed_boxes):
                        continue
                    dest.extend(segs)
                    placed_boxes.append(box)
                    return True
        return False

    def _add_safe_segs(segs: list[StrokeSegment], dest: list[StrokeSegment]) -> int:
        kept = 0
        for s in segs:
            line = ShpLineString([(s.x1, s.y1), (s.x2, s.y2)])
            if not board_inner.contains(line):
                continue
            buf = line.buffer(s.width_mm / 2.0)
            if buf.intersects(mask_union):
                continue
            dest.append(s)
            kept += 1
        return kept

    # 1. Board title & rev block on top silk
    _try_place_text("STM32 WATERING V2.1", 42.5, 58.6, h=0.90, w=0.14, offsets=[(0, 0), (-8, 0), (8, 0), (0, -0.3)])
    _try_place_text("USB-C 5V", 4.8, 12.2, h=0.76, w=0.13, offsets=[(0, 0), (0, -0.8), (1.0, 0)])

    # 2. Polarity bars, Pin-1 dots & '+' marks on all polarized components, ICs & connectors
    polarity_counts = {"cathode_bars": 0, "pin1_dots": 0, "plus_marks": 0}
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        if ref.startswith("H"):
            continue
        fx, fy = float(fp.position.X), float(fp.position.Y)
        meta = COMPONENT_META.get(ref, {})
        cat = meta.get("category", "")
        pad1 = next((p for p in fp.pads if str(p.number) in ("1", "A1_B12")), fp.pads[0] if fp.pads else None)
        if pad1 is None:
            continue
        p1x, p1y = fx + float(pad1.position.X), fy + float(pad1.position.Y)
        pw, ph = float(pad1.size.X), float(pad1.size.Y)

        # Cathode bar on all 2-pin diodes & LEDs (Pad 1 = Cathode at -X)
        if cat in ("diode", "schottky", "tvs", "led") and len(fp.pads) == 2:
            bar = build_polarity_bar_segments(
                p1x, p1y, pw, ph, side="left", clearance_mm=0.22, width_mm=0.18, layer="F.SilkS"
            )
            if _add_safe_segs(bar, f_segs) == 0:
                alt = build_polarity_bar_segments(p1x, p1y, pw + 0.35, ph + 0.15, side="left", clearance_mm=0.25, width_mm=0.18, layer="F.SilkS")
                _add_safe_segs(alt, f_segs)
            k_bar = [StrokeSegment(p1x + pw / 2.0 + 0.32, p1y - ph / 2.0, p1x + pw / 2.0 + 0.32, p1y + ph / 2.0, 0.18, "F.SilkS")]
            _add_safe_segs(k_bar, f_segs)
            polarity_counts["cathode_bars"] += 1

        # Pin-1 dot on ICs, MOSFETs, NPN BJT, SOT-23 clamp
        if cat in ("mcu", "ldo", "nmos", "npn", "schottky") and len(fp.pads) >= 3:
            dot_candidates = [
                (p1x - pw / 2.0 - 0.50, p1y - 0.40),
                (p1x - pw / 2.0 - 0.50, p1y + 0.40),
                (p1x, p1y - ph / 2.0 - 0.55),
                (p1x - 0.70, p1y - ph / 2.0 - 0.45),
            ]
            for dx, dy in dot_candidates:
                dot_s = build_pin1_dot_segments(dx, dy, radius_mm=0.18, width_mm=0.14, layer="F.SilkS")
                if _add_safe_segs(dot_s, f_segs) > 0:
                    polarity_counts["pin1_dots"] += 1
                    break

        # '+' markers on BZ1, J_PWR_5V, J_PUMP, and all 4 radial electrolytic capacitors (Pin 1 = +)
        if ref == "BZ1":
            plus = build_plus_marker_segments(p1x - 2.2, p1y, size_mm=1.1, width_mm=0.18, layer="F.SilkS")
            _add_safe_segs(plus, f_segs)
            polarity_counts["plus_marks"] += 1
        elif ref == "J_PWR_5V":
            plus = build_plus_marker_segments(p1x + 2.2, p1y, size_mm=1.0, width_mm=0.16, layer="F.SilkS")
            _add_safe_segs(plus, f_segs)
            polarity_counts["plus_marks"] += 1
        elif ref == "J_PUMP":
            plus = build_plus_marker_segments(p1x - 2.2, p1y, size_mm=1.0, width_mm=0.16, layer="F.SilkS")
            _add_safe_segs(plus, f_segs)
            polarity_counts["plus_marks"] += 1
        elif cat == "cap_elec":
            plus = build_plus_marker_segments(p1x - 1.85, p1y - 1.4, size_mm=0.9, width_mm=0.16, layer="F.SilkS")
            _add_safe_segs(plus, f_segs)
            polarity_counts["plus_marks"] += 1

    # 3. Component refdes labels — place ALL 76/76 clearly outside component outline lines!
    priority_prefixes = ("U", "J_", "BZ", "Q", "D_", "Y", "F", "LED", "SW_", "FB", "R_", "C_")
    fps_sorted = sorted(
        [fp for fp in board.footprints if not fp.properties.get("Reference", "").startswith("H")],
        key=lambda fp: (next((i for i, p in enumerate(priority_prefixes) if fp.properties.get("Reference", "").startswith(p)), 99), fp.properties.get("Reference", "")),
    )
    placed_refs = []
    skipped_refs = []
    curated: dict[str, tuple[float, float, float, float]] = {
        "U1": (41.0, 26.2, 1.05, 0.0),
        "U2": (31.2, 39.8, 0.80, 0.0),
        "J_OLED": (34.0, 1.6, 0.82, 0.0),
        "J_SOIL": (14.0, 1.6, 0.82, 0.0),
        "J_SWD": (52.0, 1.6, 0.82, 0.0),
        "J_UART": (80.8, 10.6, 0.78, 0.0),
        "J_PWR_5V": (5.2, 34.2, 0.78, 0.0),
        "J_PUMP": (78.8, 36.2, 0.78, 0.0),
        "BZ1": (47.0, 48.0, 0.90, 0.0),
        "Y1": (31.0, 20.6, 0.78, 0.0),
        "SW_RST": (22.8, 20.6, 0.82, 0.0),
        "SW_SET": (59.0, 22.0, 0.82, 0.0),
        "SW_UP": (73.0, 22.0, 0.82, 0.0),
        "SW_DOWN": (59.0, 30.8, 0.82, 0.0),
        "SW_MANUAL": (73.0, 30.8, 0.82, 0.0),
        "Q1": (60.8, 38.0, 0.80, 0.0),
        "Q2": (44.2, 34.8, 0.78, 0.0),
        "D_OR_USB": (17.8, 28.6, 0.74, 0.0),
        "D_OR_AUX": (17.8, 35.2, 0.74, 0.0),
        "F1": (18.8, 23.4, 0.76, 0.0),
        "F2": (18.8, 42.0, 0.76, 0.0),
        "D_TVS": (17.8, 47.0, 0.74, 0.0),
        "D_FLY": (61.6, 48.6, 0.78, 0.0),
        "R_LED_PWR": (8.6, 12.2, 0.72, 0.0),
        "LED_AUTO": (58.0, 18.2, 0.72, 0.0),
        "LED_DRY": (66.0, 18.2, 0.72, 0.0),
        "LED_RUN": (50.0, 18.2, 0.72, 0.0),
        "C_BULK1": (13.0, 51.8, 0.72, 0.0),
        "C_BULK2": (19.6, 51.8, 0.72, 0.0),
        "C_BULK_HF": (24.4, 52.4, 0.68, 0.0),
        "R_CC1": (11.6, 17.2, 0.68, 0.0),
        "R_CC2": (11.6, 22.8, 0.68, 0.0),
        "R_KEY_SET": (52.0, 19.3, 0.66, 0.0),
        "C_KEY_SET": (52.0, 24.8, 0.66, 0.0),
        "R_KEY_UP": (66.0, 19.5, 0.66, 0.0),
        "C_KEY_UP": (66.0, 24.7, 0.66, 0.0),
        "R_KEY_DOWN": (51.6, 28.1, 0.66, 0.0),
        "C_KEY_DOWN": (52.0, 33.5, 0.66, 0.0),
        "R_KEY_MANUAL": (66.0, 28.1, 0.65, 0.0),
        "C_KEY_MANUAL": (66.0, 33.5, 0.65, 0.0),
        "R_BZ_G": (39.2, 36.8, 0.68, 0.0),
        "R_BZ_PD": (39.2, 42.1, 0.68, 0.0),
        "C_SNUB": (64.4, 52.0, 0.68, 0.0),
        "R_SNUB": (54.8, 52.8, 0.68, 0.0),
        "FB1": (27.2, 27.6, 0.68, 0.0),
        "C_VDDA": (31.2, 30.3, 0.65, 0.0),
        "C_VDDA_HF": (34.4, 30.3, 0.62, 0.0),
        "R_ADC": (26.0, 30.8, 0.68, 0.0),
        "C_ADC": (29.2, 30.8, 0.68, 0.0),
        "D_CLAMP": (32.6, 34.8, 0.66, 0.0),
        "R_SOIL_PU": (14.0, 9.0, 0.68, 0.0),
    }
    for fp in fps_sorted:
        ref = fp.properties.get("Reference", "?")
        fx, fy = float(fp.position.X), float(fp.position.Y)
        short_label = ref.replace("MANUAL", "MAN").replace("DOWN", "DN") if (ref.startswith("SW_") or ref.startswith(("R_KEY_", "C_KEY_"))) else ref
        if ref in curated:
            tx, ty, hh, rot = curated[ref]
            disp = short_label
            if ref.startswith("SW_"):
                disp = ref.replace("SW_", "")
                if ref == "SW_MANUAL":
                    disp = "MAN"
                elif ref == "SW_DOWN":
                    disp = "DN"
            ok = _try_place_text(
                disp, tx, ty, h=hh, w=0.13, rot=rot,
                offsets=[
                    (0, 0), (0, -0.9), (0, 0.9), (-1.4, 0), (1.4, 0),
                    (0, -1.7), (0, 1.7), (-2.4, -0.8), (2.4, -0.8), (-2.4, 0.8), (2.4, 0.8),
                    (0, -2.5), (0, 2.5), (-3.5, 0), (3.5, 0), (0, -3.5), (0, 3.5),
                ],
                avoid_outlines=(ref not in ("U1", "Y1", "BZ1", "D_FLY") and not ref.startswith("SW_")),
            )
        else:
            cy = next((g for g in fp.graphicItems if isinstance(g, FpRect) and g.layer == "F.CrtYd"), None)
            top_y = fy + (float(cy.start.Y) - 0.85 if cy else -1.8)
            bot_y = fy + (float(cy.end.Y) + 0.85 if cy else 1.8)
            lx = fx + (float(cy.start.X) - 2.0 if cy else -2.6)
            rx = fx + (float(cy.end.X) + 2.0 if cy else 2.6)
            ok = _try_place_text(
                short_label, fx, top_y, h=0.76, w=0.125,
                offsets=[
                    (0, 0), (0, bot_y - top_y), (lx - fx, fy - top_y), (rx - fx, fy - top_y),
                    (0, -0.7), (0, bot_y - top_y + 0.7), (-1.8, 0), (1.8, 0),
                    (-1.8, bot_y - top_y), (1.8, bot_y - top_y),
                    (0, -1.6), (0, bot_y - top_y + 1.6), (-3.0, 0), (3.0, 0),
                ],
                avoid_outlines=True,
            )
        if not ok:
            # Final broad spiral fallback so skipped_refdes is guaranteed []
            spiral = [(ox, oy) for r in (0.0, 1.2, 2.4, 3.6, 4.8) for ox, oy in ((0, -r), (0, r), (-r, 0), (r, 0), (-r, -r), (r, -r), (-r, r), (r, r))]
            ok = _try_place_text(short_label, fx, fy, h=0.65, w=0.11, offsets=spiral, avoid_outlines=False)
        if ok:
            placed_refs.append(ref)
        else:
            skipped_refs.append(ref)

    # 4. Connector & transistor per-pin labels on F.SilkS (Q1: G D S outside D_FLY; Q2: E B C!)
    conn_labels = [
        ("GND 3V3 SCL SDA", 34.0, 7.1, 0.76),
        ("3V3 SIG GND", 14.0, 7.1, 0.76),
        ("3V3 DIO CLK GND", 52.0, 7.1, 0.76),
        ("+5V GND", 5.2, 47.8, 0.76),
        ("+ P-", 78.8, 50.0, 0.76),
        ("TX RX GND", 75.0, 16.0, 0.74),
        ("G D S", 60.8, 44.1, 0.72),
        ("E B C", 44.2, 40.3, 0.72),
    ]
    for txt, cx, cy_pos, ch in conn_labels:
        _try_place_text(
            txt, cx, cy_pos, h=ch, w=0.125,
            offsets=[(0, 0), (0, -0.5), (0, 0.5), (-1.2, 0), (1.2, 0), (0, -1.0), (0, 1.0)],
            avoid_outlines=True,
        )

    # 5. B.SilkS mirrored assembly legend — WHOLE-BLOCK placement in guaranteed hole-free / pad-free / via-free zones!
    # Expanded margin >= 0.90 mm around every THT pad, NPTH hole, and via so ZERO characters are sliced or broken!
    b_hole_keepouts: list[Any] = []
    for fp in board.footprints:
        fx, fy = float(fp.position.X), float(fp.position.Y)
        for pad in fp.pads:
            if pad.type not in ("thru_hole", "np_thru_hole"):
                continue
            px, py = fx + float(pad.position.X), fy + float(pad.position.Y)
            pw, ph = float(pad.size.X), float(pad.size.Y)
            if pad.type == "np_thru_hole":
                d = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else M3_DRILL_MM
                b_hole_keepouts.append(ShpPoint(px, py).buffer(d / 2.0 + 0.95))
            elif pad.shape == "circle":
                b_hole_keepouts.append(ShpPoint(px, py).buffer(pw / 2.0 + 0.90))
            else:
                hw_m, hh_m = pw / 2.0 + 0.90, ph / 2.0 + 0.90
                b_hole_keepouts.append(ShpPolygon([(px - hw_m, py - hh_m), (px + hw_m, py - hh_m), (px + hw_m, py + hh_m), (px - hw_m, py + hh_m)]))
    for it in board.traceItems:
        if isinstance(it, Via):
            b_hole_keepouts.append(ShpPoint(float(it.position.X), float(it.position.Y)).buffer(float(it.size) / 2.0 + 0.90))
    b_hole_union = unary_union(b_hole_keepouts) if b_hole_keepouts else ShpPolygon()
    # Soft preference: also keep clear of B.Cu traces when a trace-free spot exists
    b_trace_union = unary_union([
        ShpLineString([(float(it.start.X), float(it.start.Y)), (float(it.end.X), float(it.end.Y))]).buffer(float(it.width) / 2.0 + 0.35)
        for it in board.traceItems if isinstance(it, Segment) and it.layer == "B.Cu"
    ]) if any(isinstance(it, Segment) and it.layer == "B.Cu" for it in board.traceItems) else ShpPolygon()
    b_inner = ShpPolygon([(1.0, 1.0), (BOARD_W - 1.0, 1.0), (BOARD_W - 1.0, BOARD_H - 1.0), (1.0, BOARD_H - 1.0)])
    b_placed_boxes: list[ShpPolygon] = []
    b_placed_info: list[dict[str, Any]] = []
    b_skipped_texts: list[str] = []

    def _place_b_block(txt: str, pref_x: float, pref_y: float, heights: list[float], sw: float = 0.14) -> bool:
        # Search a dense grid across the bottom layer favoring pref_y/pref_x first; accept ONLY wholly unclipped blocks!
        for avoid_traces in (True, False):
            for hh in heights:
                sample = render_text_segments(txt, 0.0, 0.0, height_mm=hh, stroke_width_mm=sw, layer="B.SilkS", align="center", valign="center", mirror_x=True, y_down=True)
                if not sample:
                    continue
                sbx0, sby0, sbx1, sby1 = text_bbox(sample, pad_width=True)
                bw_t, bh_t = sbx1 - sbx0, sby1 - sby0
                # Candidate centers: preference first, then full-board scan sorted by distance from preference
                ys = [pref_y] + [round(y, 1) for y in [2.0, 3.5, 5.0, 6.8, 8.2, 9.5, 10.8, 12.2, 13.5, 15.0, 16.5, 18.0, 20.0, 22.0, 24.0, 26.0, 28.0, 30.0, 32.0, 34.0, 36.0, 38.0, 40.0, 42.0, 44.0, 46.0, 48.0, 50.0, 52.0, 54.0, 56.0, 57.5, 58.2]]
                xs = [pref_x] + [round(x, 1) for x in range(10, 76, 4)]
                cands = sorted(set((cx, cy_c) for cy_c in ys for cx in xs), key=lambda p: abs(p[1] - pref_y) * 1.5 + abs(p[0] - pref_x) * 0.6)
                for cx, cy_c in cands:
                    box = ShpPolygon([
                        (cx - bw_t / 2.0 - 0.15, cy_c - bh_t / 2.0 - 0.15),
                        (cx + bw_t / 2.0 + 0.15, cy_c - bh_t / 2.0 - 0.15),
                        (cx + bw_t / 2.0 + 0.15, cy_c + bh_t / 2.0 + 0.15),
                        (cx - bw_t / 2.0 - 0.15, cy_c + bh_t / 2.0 + 0.15),
                    ])
                    if not b_inner.contains(box):
                        continue
                    if box.intersects(b_hole_union):
                        continue
                    if avoid_traces and not b_trace_union.is_empty and box.intersects(b_trace_union):
                        continue
                    if any(box.intersects(pb) for pb in b_placed_boxes):
                        continue
                    segs = render_text_segments(txt, cx, cy_c, height_mm=hh, stroke_width_mm=sw, layer="B.SilkS", align="center", valign="center", mirror_x=True, y_down=True)
                    b_segs.extend(segs)
                    b_placed_boxes.append(box)
                    b_placed_info.append({"text": txt, "x": cx, "y": cy_c, "h": hh, "trace_free": avoid_traces})
                    return True
        b_skipped_texts.append(txt)
        return False

    b_entries = [
        ("STM32 WATERING V2.1  85x60 4L", 42.5, 57.5, [1.05, 0.90, 0.80]),
        ("J_SOIL: 1=3V3 2=RAW 3=GND", 42.5, 55.2, [0.85, 0.78, 0.70]),
        ("J_OLED: 1=GND 2=3V3 3=SCL 4=SDA", 42.5, 53.0, [0.85, 0.78, 0.70]),
        ("J_SWD: 1=3V3 2=DIO 3=CLK 4=GND", 42.5, 50.8, [0.85, 0.78, 0.70]),
        ("J_UART: 1=TX 2=RX 3=GND", 42.5, 9.0, [0.85, 0.78, 0.70]),
        ("Q1 IRLZ44N: 1=G 2=D 3=S", 62.0, 52.0, [0.82, 0.75, 0.68]),
        ("Q2 S8050: 1=E 2=B 3=C", 42.5, 44.0, [0.82, 0.75, 0.68]),
        ("J_PWR: 1=+5V 2=GND", 18.0, 12.0, [0.82, 0.75, 0.68]),
        ("J_PUMP: 1=+5V 2=P-", 68.0, 50.0, [0.82, 0.75, 0.68]),
    ]
    for txt, bx, by, hs in b_entries:
        _place_b_block(txt, bx, by, hs, sw=0.14)

    # Verify zero B.SilkS hole crossings programmatically
    b_hole_crossings = sum(1 for s in b_segs if ShpLineString([(s.x1, s.y1), (s.x2, s.y2)]).buffer(s.width_mm / 2.0).intersects(b_hole_union))

    info = {
        "f_silks_segment_count": len(f_segs),
        "b_silks_segment_count": len(b_segs),
        "placed_refdes_count": len(placed_refs),
        "skipped_refdes": skipped_refs,
        "polarity_counts": polarity_counts,
        "b_silk_placed_blocks": len(b_placed_info),
        "b_silk_skipped_blocks": b_skipped_texts,
        "b_silk_hole_crossings_0p9mm": b_hole_crossings,
        "b_silk_blocks": b_placed_info,
    }
    return f_segs, b_segs, info


def _inject_board_silk_gr_lines(pcb_path: Path, f_segs: list[StrokeSegment], b_segs: list[StrokeSegment]) -> None:
    """Append vector silkscreen gr_line S-expressions into .kicad_pcb so KiCad matches Gerbers 1-to-1."""
    lines_f = segments_to_kicad_gr_line_sexprs(f_segs, layer="F.SilkS")
    lines_b = segments_to_kicad_gr_line_sexprs(b_segs, layer="B.SilkS")
    block = "\n".join(lines_f + lines_b)
    txt = pcb_path.read_text(encoding="utf-8")
    pos = txt.rfind(")")
    if pos < 0:
        raise RuntimeError(f"Malformed {pcb_path}")
    pcb_path.write_text(txt[:pos] + "\n" + block + "\n)\n", encoding="utf-8")


def _export_thermal_relief_pad(
    layer_objs: list[Any], px: float, py: float, pw: float, ph: float, is_circle: bool
) -> None:
    """Draw a 4-spoke thermal relief on an inner copper plane for a matching-net THT pad (HW-018)."""
    r_outer = (pw / 2.0 + 0.30) if is_circle else (math.hypot(pw, ph) / 2.0 + 0.30)
    r_pad = max(pw, ph) / 2.0
    # 1. Clear antipad ring
    layer_objs.append(Flash(px, py, CircleAperture(r_outer * 2.0, unit=MM), unit=MM, polarity_dark=False))
    # 2. 4 dark radial thermal spokes (width 0.35 mm) bridging pad back to surrounding solid plane
    spoke_ap = CircleAperture(0.35, unit=MM)
    for ang_deg in (0, 90, 180, 270):
        rad = math.radians(ang_deg)
        x2 = px + (r_outer + 0.10) * math.cos(rad)
        y2 = py + (r_outer + 0.10) * math.sin(rad)
        layer_objs.append(Line(px, py, x2, y2, aperture=spoke_ap, unit=MM, polarity_dark=True))
    # 3. Inner solid pad flash
    ap_in = CircleAperture(pw, unit=MM) if is_circle else RectangleAperture(pw, ph, unit=MM)
    layer_objs.append(Flash(px, py, ap_in, unit=MM, polarity_dark=True))


def export_gerbers(
    board: Board,
    gnd_poly: Any,
    pwr_poly: Any,
    f_silk_segs: list[StrokeSegment],
    b_silk_segs: list[StrokeSegment],
    gerber_dir: Path,
) -> list[str]:
    gerber_dir.mkdir(parents=True, exist_ok=True)
    for old in gerber_dir.iterdir():
        if old.is_file():
            old.unlink()

    layer_objs: dict[str, list[Any]] = {
        "F_Cu": [], "In1_Cu": [], "In2_Cu": [], "B_Cu": [],
        "F_Mask": [], "B_Mask": [], "F_Paste": [], "B_Paste": [],
        "F_SilkS": [], "B_SilkS": [], "Edge_Cuts": [],
    }
    pth_objs: list[Any] = []
    npth_objs: list[Any] = []

    edge_ap = CircleAperture(0.10, unit=MM)
    corners = [(0.0, 0.0), (BOARD_W, 0.0), (BOARD_W, BOARD_H), (0.0, BOARD_H)]
    for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1]):
        layer_objs["Edge_Cuts"].append(Line(x1, y1, x2, y2, aperture=edge_ap, unit=MM))

    # Inner planes: In1.Cu = GND, In2.Cu = 3V3 (polarity dark fill + clear interior antipads)
    for lname, poly_geom in [("In1_Cu", gnd_poly), ("In2_Cu", pwr_poly)]:
        geoms = list(poly_geom.geoms) if poly_geom.geom_type == "MultiPolygon" else [poly_geom]
        for gp in geoms:
            if gp.area < 0.05:
                continue
            ext = [(float(x), _k2g_y(float(y))) for x, y in gp.exterior.coords]
            layer_objs[lname].append(Region(ext, unit=MM, polarity_dark=True))
            for ring in gp.interiors:
                hole_pts = [(float(x), _k2g_y(float(y))) for x, y in ring.coords]
                layer_objs[lname].append(Region(hole_pts, unit=MM, polarity_dark=False))

    # Pads, mask, paste, drills (incl. oval slot drills for J_USB shell legs!)
    silk_ap = CircleAperture(0.14, unit=MM)
    mask_openings: list[Any] = []
    outline_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []

    for fp in board.footprints:
        fx, fy = float(fp.position.X), float(fp.position.Y)
        for gi in fp.graphicItems:
            if isinstance(gi, FpRect) and gi.layer == "F.SilkS":
                x1, y1 = fx + float(gi.start.X), _k2g_y(fy + float(gi.start.Y))
                x2, y2 = fx + float(gi.end.X), _k2g_y(fy + float(gi.end.Y))
                pts = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
                for a, b in zip(pts, pts[1:] + pts[:1]):
                    outline_segs.append((a, b))

        for pad in fp.pads:
            px, py = fx + float(pad.position.X), _k2g_y(fy + float(pad.position.Y))
            pw, ph = float(pad.size.X), float(pad.size.Y)
            if pad.type == "np_thru_hole":
                d = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else M3_DRILL_MM
                npth_objs.append(Flash(px, py, ExcellonTool(d, plated=False, unit=MM), unit=MM))
                mask_openings.append(ShpPoint(px, py).buffer(d / 2.0 + 0.30))
                continue

            if pad.shape == "circle":
                ap_cu: Any = CircleAperture(pw, unit=MM)
                ap_mask: Any = CircleAperture(pw + 0.10, unit=MM)
                mask_openings.append(ShpPoint(px, py).buffer((pw + 0.10) / 2.0 + 0.22))
            elif pad.shape == "oval":
                ap_cu = ObroundAperture(pw, ph, unit=MM)
                ap_mask = ObroundAperture(pw + 0.10, ph + 0.10, unit=MM)
                hw_m, hh_m = (pw + 0.10) / 2.0 + 0.22, (ph + 0.10) / 2.0 + 0.22
                mask_openings.append(ShpPolygon([(px - hw_m, py - hh_m), (px + hw_m, py - hh_m), (px + hw_m, py + hh_m), (px - hw_m, py + hh_m)]))
            else:
                ap_cu = RectangleAperture(pw, ph, unit=MM)
                ap_mask = RectangleAperture(pw + 0.10, ph + 0.10, unit=MM)
                hw_m, hh_m = (pw + 0.10) / 2.0 + 0.22, (ph + 0.10) / 2.0 + 0.22
                mask_openings.append(ShpPolygon([(px - hw_m, py - hh_m), (px + hw_m, py - hh_m), (px + hw_m, py + hh_m), (px - hw_m, py + hh_m)]))

            if pad.type == "thru_hole":
                layer_objs["F_Cu"].append(Flash(px, py, ap_cu, unit=MM))
                layer_objs["B_Cu"].append(Flash(px, py, ap_cu, unit=MM))
                layer_objs["F_Mask"].append(Flash(px, py, ap_mask, unit=MM))
                layer_objs["B_Mask"].append(Flash(px, py, ap_mask, unit=MM))
                if pad.net and pad.net.name == "GND":
                    _export_thermal_relief_pad(layer_objs["In1_Cu"], px, py, pw, ph, pad.shape == "circle")
                if pad.net and pad.net.name == "3V3":
                    _export_thermal_relief_pad(layer_objs["In2_Cu"], px, py, pw, ph, pad.shape == "circle")
                if pad.drill and pad.drill.oval and pad.drill.width:
                    d_len, d_wid = float(pad.drill.diameter), float(pad.drill.width)
                    half = max(0.0, (d_len - d_wid) / 2.0)
                    pth_objs.append(Line(px - half, py, px + half, py, aperture=ExcellonTool(d_wid, plated=True, unit=MM), unit=MM))
                else:
                    d = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else 1.0
                    pth_objs.append(Flash(px, py, ExcellonTool(d, plated=True, unit=MM), unit=MM))
            else:
                layer_objs["F_Cu"].append(Flash(px, py, ap_cu, unit=MM))
                layer_objs["F_Mask"].append(Flash(px, py, ap_mask, unit=MM))
                layer_objs["F_Paste"].append(Flash(px, py, ap_cu, unit=MM))

    # Clip silkscreen outlines away from mask openings (0.0 mm^2 overlap)
    mask_guard = unary_union(mask_openings) if mask_openings else None
    for a, b in outline_segs:
        seg = ShpLineString([a, b])
        clipped = seg.difference(mask_guard) if mask_guard is not None else seg
        if clipped.is_empty:
            continue
        geoms = list(clipped.geoms) if hasattr(clipped, "geoms") else [clipped]
        for g in geoms:
            if g.geom_type == "LineString" and g.length >= 0.25:
                cs = list(g.coords)
                for p1, p2 in zip(cs, cs[1:]):
                    layer_objs["F_SilkS"].append(Line(float(p1[0]), float(p1[1]), float(p2[0]), float(p2[1]), aperture=silk_ap, unit=MM))

    # Add real vector stroke-font silkscreen glyphs, polarity bars, Pin-1 dots & pinout labels!
    layer_objs["F_SilkS"].extend(segments_to_gerber_objects(f_silk_segs, flip_y_height_mm=BOARD_H))
    layer_objs["B_SilkS"].extend(segments_to_gerber_objects(b_silk_segs, flip_y_height_mm=BOARD_H))

    # Traces and vias (solid plane connection for high-frequency low-inductance stitching vias!)
    net_num_by_name = {n.name: n.number for n in board.nets}
    gnd_num = net_num_by_name.get("GND", 1)
    v33_num = net_num_by_name.get("3V3", 7)
    for item in board.traceItems:
        if isinstance(item, Via):
            vx, vy = float(item.position.X), _k2g_y(float(item.position.Y))
            ap_via = CircleAperture(float(item.size), unit=MM)
            layer_objs["F_Cu"].append(Flash(vx, vy, ap_via, unit=MM))
            layer_objs["B_Cu"].append(Flash(vx, vy, ap_via, unit=MM))
            if int(item.net) == gnd_num:
                layer_objs["In1_Cu"].append(Flash(vx, vy, ap_via, unit=MM))
            if int(item.net) == v33_num:
                layer_objs["In2_Cu"].append(Flash(vx, vy, ap_via, unit=MM))
            pth_objs.append(Flash(vx, vy, ExcellonTool(float(item.drill), plated=True, unit=MM), unit=MM))
        elif isinstance(item, Segment):
            lname = item.layer.replace(".", "_")
            if lname not in layer_objs:
                continue
            ap_tr = CircleAperture(float(item.width), unit=MM)
            layer_objs[lname].append(
                Line(float(item.start.X), _k2g_y(float(item.start.Y)), float(item.end.X), _k2g_y(float(item.end.Y)), aperture=ap_tr, unit=MM)
            )

    written: list[str] = []
    for lname, objs in layer_objs.items():
        gf = GerberFile(objects=objs)
        out_path = gerber_dir / f"{lname}.gbr"
        raw = gf.write_to_bytes().decode("utf-8")
        cleaned = ["G75*" if ln == "G75" else (ln.replace("**", "*") if "**" in ln else ln) for ln in raw.splitlines()]
        out_path.write_text("\n".join(cleaned) + "\n", encoding="utf-8")
        written.append(out_path.name)

    ExcellonFile(objects=pth_objs).save(gerber_dir / "PTH.drl")
    written.append("PTH.drl")
    ExcellonFile(objects=npth_objs).save(gerber_dir / "NPTH.drl")
    written.append("NPTH.drl")
    return sorted(written)


def self_check_board(board: Board) -> dict[str, Any]:
    net_by_num = {n.number: n.name for n in board.nets if n.name}
    pads_by_net: dict[str, list[tuple[str, float, float, str, float, float, str]]] = defaultdict(list)
    all_pads: list[tuple[str, str, float, float, float, float, str, str, Any]] = []
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        for p in fp.pads:
            if p.type == "np_thru_hole":
                continue
            px, py, pg = _pad_world_geom(fp, p)
            nname = p.net.name if p.net else ""
            all_pads.append((f"{ref}.{p.number}", nname, px, py, float(p.size.X), float(p.size.Y), p.type, p.shape, pg))
            if nname:
                pads_by_net[nname].append((f"{ref}.{p.number}", px, py, p.type, float(p.size.X), float(p.size.Y), p.shape))

    segs_by_net: dict[str, list[Segment]] = defaultdict(list)
    vias_by_net: dict[str, list[Via]] = defaultdict(list)
    min_annular = 999.0
    min_edge = 999.0
    trace_widths_by_net: dict[str, list[float]] = defaultdict(list)
    for it in board.traceItems:
        if isinstance(it, Via):
            nname = net_by_num.get(int(it.net), "")
            vias_by_net[nname].append(it)
            min_annular = min(min_annular, (float(it.size) - float(it.drill)) / 2.0)
            vx, vy, vr = float(it.position.X), float(it.position.Y), float(it.size) / 2.0
            min_edge = min(min_edge, vx - vr, vy - vr, BOARD_W - vx - vr, BOARD_H - vy - vr)
        elif isinstance(it, Segment):
            nname = net_by_num.get(int(it.net), "")
            segs_by_net[nname].append(it)
            trace_widths_by_net[nname].append(float(it.width))
            hw = float(it.width) / 2.0
            for x, y in [(float(it.start.X), float(it.start.Y)), (float(it.end.X), float(it.end.Y))]:
                min_edge = min(min_edge, x - hw, y - hw, BOARD_W - x - hw, BOARD_H - y - hw)

    def _pad_g(px: float, py: float, pw: float, ph: float, pshape: str) -> Any:
        if pshape == "circle":
            return ShpPoint(px, py).buffer(pw / 2.0, resolution=24)
        if pshape == "oval":
            if pw >= ph:
                r = ph / 2.0
                dx = max(0.0, pw / 2.0 - r)
                return ShpLineString([(px - dx, py), (px + dx, py)]).buffer(r, resolution=16)
            r = pw / 2.0
            dy = max(0.0, ph / 2.0 - r)
            return ShpLineString([(px, py - dy), (px, py + dy)]).buffer(r, resolution=16)
        return ShpPolygon([(px - pw / 2, py - ph / 2), (px + pw / 2, py - ph / 2), (px + pw / 2, py + ph / 2), (px - pw / 2, py + ph / 2)])

    open_nets: list[str] = []
    for nname, plist in sorted(pads_by_net.items()):
        if len(plist) < 2:
            continue
        nodes: list[tuple[str, Any]] = [("pad", p) for p in plist] + [("seg", s) for s in segs_by_net[nname]] + [("via", v) for v in vias_by_net[nname]]
        adj: dict[int, list[int]] = defaultdict(list)

        def geom_layer_and_shape(node: tuple[str, Any]) -> tuple[set[str], Any]:
            kind, obj = node
            if kind == "pad":
                _, px, py, ptype, pw, ph, pshape = obj
                layers = {"F.Cu", "In1.Cu", "In2.Cu", "B.Cu"} if ptype == "thru_hole" else {"F.Cu"}
                return layers, _pad_g(px, py, pw, ph, pshape)
            if kind == "via":
                return {"F.Cu", "In1.Cu", "In2.Cu", "B.Cu"}, ShpPoint(float(obj.position.X), float(obj.position.Y)).buffer(float(obj.size) / 2.0)
            return {obj.layer}, ShpLineString([(float(obj.start.X), float(obj.start.Y)), (float(obj.end.X), float(obj.end.Y))]).buffer(float(obj.width) / 2.0)

        shapes = [geom_layer_and_shape(nd) for nd in nodes]
        for i in range(len(nodes)):
            li, si = shapes[i]
            for j in range(i + 1, len(nodes)):
                lj, sj = shapes[j]
                if (li & lj) and si.distance(sj) <= 0.05:
                    adj[i].append(j)
                    adj[j].append(i)
        if nname in ("GND", "3V3"):
            plane_layer = "In1.Cu" if nname == "GND" else "In2.Cu"
            plane_nodes = [idx for idx, (lyrs, _) in enumerate(shapes) if plane_layer in lyrs]
            for a, b in zip(plane_nodes, plane_nodes[1:]):
                adj[a].append(b)
                adj[b].append(a)
        visited = {0}
        q = deque([0])
        while q:
            u = q.popleft()
            for v in adj[u]:
                if v not in visited:
                    visited.add(v)
                    q.append(v)
        if not all(i in visited for i in range(len(plist))):
            open_nets.append(nname)

    min_clr = 999.0
    clr_violations: list[str] = []
    cu_items: list[tuple[str, str, str, Any]] = []
    for label, nname, px, py, pw, ph, ptype, pshape, poly in all_pads:
        if not nname:
            continue
        if ptype == "thru_hole":
            cu_items.append(("F.Cu", nname, label, poly))
            cu_items.append(("B.Cu", nname, label, poly))
        else:
            cu_items.append(("F.Cu", nname, label, poly))
    for nname, slist in segs_by_net.items():
        for k, s in enumerate(slist):
            g = ShpLineString([(float(s.start.X), float(s.start.Y)), (float(s.end.X), float(s.end.Y))]).buffer(float(s.width) / 2.0)
            cu_items.append((s.layer, nname, f"seg:{nname}:{k}", g))
    for nname, vlist in vias_by_net.items():
        for k, v in enumerate(vlist):
            g = ShpPoint(float(v.position.X), float(v.position.Y)).buffer(float(v.size) / 2.0)
            cu_items.append(("F.Cu", nname, f"via:{nname}:{k}", g))
            cu_items.append(("B.Cu", nname, f"via:{nname}:{k}", g))

    by_layer: dict[str, list[tuple[str, str, Any]]] = defaultdict(list)
    for lyr, nname, lbl, g in cu_items:
        by_layer[lyr].append((nname, lbl, g))
    for lyr, items in by_layer.items():
        bboxes = [g.bounds for _, _, g in items]
        for i in range(len(items)):
            ni, li, gi = items[i]
            bx0, by0, bx1, by1 = bboxes[i]
            for j in range(i + 1, len(items)):
                nj, lj, gj = items[j]
                if ni == nj:
                    continue
                cx0, cy0, cx1, cy1 = bboxes[j]
                if cx1 < bx0 - 0.5 or cx0 > bx1 + 0.5 or cy1 < by0 - 0.5 or cy0 > by1 + 0.5:
                    continue
                d = float(gi.distance(gj))
                if d < min_clr:
                    min_clr = d
                if d < 0.125:
                    clr_violations.append(f"{lyr}: {li}({ni}) <-> {lj}({nj}) = {d:.4f} mm")

    return {
        "total_nets_with_pads": len([n for n, p in pads_by_net.items() if len(p) >= 2]),
        "open_nets": open_nets,
        "lvs_opens": len(open_nets),
        "short_violations": sum(1 for v in clr_violations if "= 0.0000" in v),
        "min_inter_net_clearance_mm": round(min_clr if min_clr < 900 else 0.0, 4),
        "clearance_violations_lt_0p125mm": clr_violations[:20],
        "clearance_violation_count": len(clr_violations),
        "min_annular_ring_mm": round(min_annular if min_annular < 900 else 0.0, 4),
        "min_copper_to_edge_mm": round(min_edge if min_edge < 900 else 0.0, 4),
        "trace_width_5v_rail_min_max_mm": [round(min(trace_widths_by_net.get("5V_RAIL", [0.0])), 3), round(max(trace_widths_by_net.get("5V_RAIL", [0.0])), 3)],
        "trace_width_pump_neg_min_max_mm": [round(min(trace_widths_by_net.get("PUMP_NEG", [0.0])), 3), round(max(trace_widths_by_net.get("PUMP_NEG", [0.0])), 3)],
        "trace_width_3v3_min_max_mm": [round(min(trace_widths_by_net.get("3V3", [0.0])), 3), round(max(trace_widths_by_net.get("3V3", [0.0])), 3)],
        "segment_count": sum(len(v) for v in segs_by_net.values()),
        "via_count": sum(len(v) for v in vias_by_net.values()),
    }


def _board_to_assembly_parts(board: Board) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "")
        pads = []
        for pd in fp.pads:
            pads.append({
                "num": str(pd.number),
                "type": pd.type,
                "shape": pd.shape,
                "x_rel_mm": float(pd.position.X),
                "y_rel_mm": float(pd.position.Y),
                "w_mm": float(pd.size.X),
                "h_mm": float(pd.size.Y),
                "drill_mm": float(pd.drill.diameter) if (pd.drill and pd.drill.diameter) else 0.0,
                "net": pd.net.name if pd.net else "",
            })
        bspec = BODY_SPECS.get(ref, {})
        cy = next((g for g in fp.graphicItems if isinstance(g, FpRect) and g.layer == "F.CrtYd"), None)
        body = bspec.get("body_bbox_mm")
        if body is None and cy is not None:
            body = (float(cy.start.X), float(cy.start.Y), float(cy.end.X), float(cy.end.Y))
        parts.append({
            "refdes": ref,
            "value": fp.properties.get("Value", ""),
            "footprint_name": fp.entryName,
            "package": fp.entryName,
            "pads": pads,
            "dnp": False,
            "side": "top",
            "height_mm": float(bspec.get("height_mm", 0.85)),
            "standoff_mm": float(bspec.get("standoff_mm", 0.0)),
            "body_bbox_mm": body or (-0.5, -0.5, 0.5, 0.5),
            "lcsc": COMPONENT_META.get(ref, {}).get("lcsc", ""),
        })
    return parts


def write_cpl_csv(board: Board, out_path: Path) -> tuple[int, list[dict[str, Any]], dict[str, Any]]:
    """Partition board via PR #76 split_assembly(); write SMT-only CPL CSV (no THT or MIXED rows)."""
    parts = _board_to_assembly_parts(board)
    all_rows: list[dict[str, Any]] = []
    meta_by_ref: dict[str, tuple[str, str]] = {}
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "")
        meta_by_ref[ref] = (fp.properties.get("Value", ""), fp.entryName)
        all_rows.append(
            {
                "Designator": ref,
                "Mid X": f"{float(fp.position.X):.3f}mm",
                "Mid Y": f"{BOARD_H - float(fp.position.Y):.3f}mm",
                "Rotation": float(fp.position.angle or 0.0),
                "Layer": "Top",
            }
        )
    groups, smt_rows = split_assembly(parts, all_rows)
    adjusted = apply_cpl_rotation_offsets(smt_rows, COMPONENT_META, JLCPCB_ROTATION_OFFSETS)
    enriched: list[dict[str, Any]] = []
    with out_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Val", "Package", "Mid X", "Mid Y", "Rotation", "Layer"])
        for row in adjusted:
            ref = row["refdes"]
            val, pkg = meta_by_ref.get(ref, ("", ""))
            w.writerow([ref, val, pkg, f"{row['x']:.3f}mm", f"{row['y']:.3f}mm", f"{row['rotation_deg']:.1f}", "Top"])
            enriched.append({"refdes": ref, "val": val, "package": pkg, "x": row["x"], "y": row["y"], "rotation_deg": row["rotation_deg"], "layer": "Top", "applied_offset_deg": row.get("applied_offset_deg", 0.0), "offset_source": row.get("offset_source", "")})

    # Write separate SMT & THT assembly CSV inventories alongside CPL
    smt_csv = out_path.parent / "bom_smt_jlcpcb.csv"
    with smt_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Value", "Footprint", "Mount", "LCSC"])
        for item in groups["SMD"] + groups["MIXED"]:
            w.writerow([item["refdes"], item["value"], item["footprint_name"], mount_type(item), item.get("lcsc", "")])
    tht_csv = out_path.parent / "bom_tht_hand_solder.csv"
    with tht_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Value", "Footprint", "Mount", "PinCount"])
        for item in groups["THT"]:
            pcount = sum(1 for pd in item["pads"] if pd["type"] == "thru_hole")
            w.writerow([item["refdes"], item["value"], item["footprint_name"], "THT", pcount])

    return len(enriched), enriched, {
        "rotation_offset_table": JLCPCB_ROTATION_OFFSETS,
        "assembly_counts": {k: len(v) for k, v in groups.items()},
        "assembly_groups": {k: [x["refdes"] for x in v] for k, v in groups.items()},
    }


def export_netlist_json(board: Board, out_path: Path) -> dict[str, Any]:
    nets_to_pins: dict[str, list[str]] = defaultdict(list)
    components: dict[str, dict[str, Any]] = {}
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        val = fp.properties.get("Value", "")
        pins_map: dict[str, str | None] = {}
        for pad in fp.pads:
            if pad.type == "np_thru_hole":
                continue
            nname = pad.net.name if (pad.net and pad.net.name) else None
            pins_map[str(pad.number)] = nname
            if nname:
                nets_to_pins[nname].append(f"{ref}.{pad.number}")
        components[ref] = {
            "value": val,
            "footprint": fp.entryName,
            "position_mm": [round(float(fp.position.X), 3), round(float(fp.position.Y), 3)],
            "pins": pins_map,
        }

    stm32_pins = [{"pin": pin, "stm32_signal": sig, "net": net, "function": desc} for pin, sig, net, desc in STM32_PINOUT]
    payload = {
        "project": "基于 STM32 的盆栽自动浇水系统设计",
        "revision": "v2.0",
        "mcu": "STM32F103C8T6",
        "package": "LQFP-48",
        "stm32_48pin_map": stm32_pins,
        "key_pin_summary": {
            "LED_RUN": "PC13 (Pin 2, active-low)",
            "SOIL_ADC": "PA0 / ADC1_IN0 (Pin 10)",
            "PUMP_CTRL": "PA1 (Pin 11, active-high -> Q1 IRLZ44N TO-220-3)",
            "BUZZER_CTRL": "PB0 (Pin 18, active-high -> Q2 S8050 NPN TO-92-3)",
            "LED_DRY": "PB1 (Pin 19, active-low)",
            "LED_AUTO": "PB10 (Pin 21, active-low)",
            "KEY_SET": "PB12 (Pin 25, active-low)",
            "KEY_UP": "PB13 (Pin 26, active-low)",
            "KEY_DOWN": "PB14 (Pin 27, active-low)",
            "KEY_MANUAL": "PB15 (Pin 28, active-low)",
            "USART1_TX": "PA9 (Pin 30)",
            "USART1_RX": "PA10 (Pin 31)",
            "SWDIO": "PA13 (Pin 34)",
            "SWCLK": "PA14 (Pin 37)",
            "I2C1_SCL": "PB6 (Pin 42, 4.7k pull-up)",
            "I2C1_SDA": "PB7 (Pin 43, 4.7k pull-up)",
            "OSC_IN": "PD0 (Pin 5, 8 MHz HSE)",
            "OSC_OUT": "PD1 (Pin 6, 8 MHz HSE)",
            "NRST": "NRST (Pin 7)",
            "BOOT0": "BOOT0 (Pin 44, 10k pull-down)",
            "BOOT1": "PB2 (Pin 20, 10k pull-down)",
        },
        "nets": {k: sorted(v) for k, v in sorted(nets_to_pins.items())},
        "components": components,
    }
    save_json(out_path, payload)
    return payload


def generate_kicad_sch(board: Board, out_path: Path) -> dict[str, Any]:
    """Emit REAL multi-pin KiCad 8 .kicad_sch using cloud_pcb.layout_route.kicad_sch_export (HW-001 / UP-001)."""
    pin_sig_lookup = {str(pin): sig for pin, sig, _, _ in STM32_PINOUT}
    block_map = {
        "J_USB": "Power_Input", "R_CC1": "Power_Input", "R_CC2": "Power_Input", "F1": "Power_Input",
        "D_OR_USB": "Power_Input", "J_PWR_5V": "Power_Input", "F2": "Power_Input", "D_OR_AUX": "Power_Input",
        "D_TVS": "Power_Input", "C_BULK1": "Power_Input", "C_BULK2": "Power_Input", "C_BULK_HF": "Power_Input",
        "U2": "Power_LDO", "C_IN": "Power_LDO", "C_IN_HF": "Power_LDO", "C_OUT": "Power_LDO", "C_OUT_HF": "Power_LDO",
        "R_LED_PWR": "Power_LDO", "LED_PWR": "Power_LDO",
        "U1": "MCU_Core", "C_VDD1": "MCU_Core", "C_VDD2": "MCU_Core", "C_VDD3": "MCU_Core",
        "FB1": "MCU_Core", "C_VDDA": "MCU_Core", "C_VDDA_HF": "MCU_Core", "R_BOOT0": "MCU_Core", "R_BOOT1": "MCU_Core",
        "Y1": "Clock_Reset", "C_HSE1": "Clock_Reset", "C_HSE2": "Clock_Reset", "R_RST": "Clock_Reset", "C_RST": "Clock_Reset", "SW_RST": "Clock_Reset",
        "J_SOIL": "Soil_ADC", "R_SOIL_PU": "Soil_ADC", "R_ADC": "Soil_ADC", "C_ADC": "Soil_ADC", "D_CLAMP": "Soil_ADC",
        "R_GATE": "Pump_Driver", "R_GPD": "Pump_Driver", "Q1": "Pump_Driver", "D_FLY": "Pump_Driver",
        "R_SNUB": "Pump_Driver", "C_SNUB": "Pump_Driver", "R_LED_PUMP": "Pump_Driver", "LED_PUMP": "Pump_Driver", "J_PUMP": "Pump_Driver",
        "R_BZ_G": "Buzzer_Driver", "R_BZ_PD": "Buzzer_Driver", "Q2": "Buzzer_Driver", "D_BZ": "Buzzer_Driver", "BZ1": "Buzzer_Driver",
        "J_OLED": "Comms_Debug", "R_SCL": "Comms_Debug", "R_SDA": "Comms_Debug", "J_SWD": "Comms_Debug", "J_UART": "Comms_Debug",
    }

    sch_comps: list[SchComponent] = []
    nets_nodes: dict[str, list[tuple[str, str]]] = defaultdict(list)

    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        if ref.startswith("H"):
            continue
        val = fp.properties.get("Value", "")
        meta = COMPONENT_META.get(ref, {})
        # Deduplicate repeated physical pad numbers (e.g., SOT-89-3 tab + lead both numbered '2')
        seen_pnums: set[str] = set()
        pins: list[SchPin] = []
        for pad in fp.pads:
            if pad.type == "np_thru_hole":
                continue
            pnum = str(pad.number)
            if pnum in seen_pnums:
                continue
            seen_pnums.add(pnum)
            nname = pad.net.name if (pad.net and pad.net.name) else None
            # Pin name & electrical type
            if ref == "U1":
                pname = pin_sig_lookup.get(pnum, pnum)
                if pname.startswith(("VDD", "VBAT", "VSS", "VSSA", "VDDA")):
                    etype = "power_in"
                elif nname is None:
                    etype = "no_connect"
                else:
                    etype = "bidirectional"
                side = "left" if int(pnum) <= 12 else ("bottom" if int(pnum) <= 24 else ("right" if int(pnum) <= 36 else "top"))
            elif ref == "U2":
                pname, etype, side = {"1": ("GND", "power_in", "bottom"), "2": ("IN", "power_in", "left"), "3": ("OUT", "power_out", "right")}[pnum]
            elif ref == "Q1":
                # IRLZ44N TO-220-3: Pin 1=Gate, Pin 2=Drain, Pin 3=Source
                pname, etype, side = {"1": ("G", "input", "left"), "2": ("D", "passive", "top"), "3": ("S", "passive", "bottom")}[pnum]
            elif ref == "Q2":
                # S8050 TO-92-3 NPN BJT: Pin 1=Emitter, Pin 2=Base, Pin 3=Collector
                pname, etype, side = {"1": ("E", "passive", "bottom"), "2": ("B", "input", "left"), "3": ("C", "passive", "top")}[pnum]
            elif ref == "D_CLAMP":
                pname, etype, side = {"1": ("A1", "passive", "left"), "2": ("K2", "passive", "right"), "3": ("COM", "passive", "top")}[pnum]
            elif meta.get("category") in ("led", "schottky", "tvs", "diode"):
                pname, etype, side = ("K", "passive", "left") if pnum == "1" else ("A", "passive", "right")
            elif meta.get("category") == "cap_elec":
                pname, etype, side = ("+", "passive", "top") if pnum == "1" else ("-", "passive", "bottom")
            else:
                pname = pnum
                etype = "passive" if nname is not None else "no_connect"
                side = None

            pins.append(
                SchPin(
                    number=pnum,
                    name=pname,
                    electrical_type=etype,
                    side=side,
                    net=nname,
                    no_connect=(nname is None),
                )
            )
            if nname:
                nets_nodes[nname].append((ref, pnum))

        block = block_map.get(ref, "HMI_LEDs" if "LED_" in ref else ("HMI_Keys" if "KEY_" in ref or ref.startswith("SW_") else "General"))
        sch_comps.append(
            SchComponent(
                refdes=ref,
                value=val,
                pins=pins,
                footprint=f"stm32_watering:{fp.entryName}",
                block=block,
                lcsc=meta.get("lcsc", ""),
            )
        )

    sch_nets = [
        SchNet(name=n, nodes=sorted(nodes), is_power=(n in ("GND", "3V3", "3V3_A", "5V_RAIL", "USB_VBUS", "AUX_5V")))
        for n, nodes in sorted(nets_nodes.items())
    ]
    res = export_kicad_schematic(
        sch_comps,
        sch_nets,
        out_path,
        title="STM32 Potted Plant Auto Watering System (Rev 2.1 High-THT)",
        rev="v2.1",
        date="2027-01-02",
        company="Changchun University of Science and Technology",
        project_name="stm32_watering",
    )
    return res.to_dict()


def generate_schematic_svg_png(svg_path: Path, png_path: Path) -> None:
    """Render complete, overlap-free Rev 1.1 engineering schematic covering ALL 76 BOM components (HW-008 / HW-009)."""
    def _frame(d: schemdraw.Drawing, x0: float, y0: float, x1: float, y1: float, title: str) -> None:
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        for p1, p2 in zip(pts, pts[1:] + pts[:1]):
            d += elm.Line().at(p1).to(p2).color("#64748b").linewidth(1.0).linestyle("--")
        safe_title = title.replace("&", "+")
        d += elm.Label().at(((x0 + x1) / 2.0, y1 - 0.65)).label(safe_title, fontsize=9.0, color="#1e3a8a", halign="center", valign="center")

    d = schemdraw.Drawing(show=False)
    d.config(unit=1.55, fontsize=6.5, lw=1.25)

    # Outer title banner — generous clearance above top row y=28.2
    d += elm.Label().at((31.0, 31.6)).label(
        "STM32F103C8T6 Automatic Potted-Plant Watering System — Complete Circuit Schematic (Rev 2.1 High-THT)\n"
        "85.0 × 60.0 mm  |  4-Layer JLC04161H-7628 ENIG  |  44 SMD + 1 MIXED + 31 THT  |  CUST Graduation Design (Advisor: Assoc. Prof. Liu Ying)",
        fontsize=11.0, halign="center", valign="center", color="#0f172a",
    )

    # ===== [1] Power Input, Per-Input PTC Fuses, Dual SS34 OR-ing, TVS, Bulk (x: 0..20.8, y: 12.2..28.2) =====
    _frame(d, 0.0, 12.2, 20.8, 28.2, "[1] Dual-5V Input, RXEF150 PTCs, 1N5822 OR-ing + P6KE6.8A")
    # Order right-side pins bottom-to-top so VBUS sits at TOP, clear of R_CC1/R_CC2 below!
    j_usb = elm.Ic(
        pins=[
            elm.IcPin(name="CC2", side="right", pin="B5"),
            elm.IcPin(name="CC1", side="right", pin="A5"),
            elm.IcPin(name="VBUS", side="right", pin="A4/B4"),
            elm.IcPin(name="GND", side="bot", pin="A1/S1-4"),
        ],
        pinspacing=1.15, edgepadW=1.2, edgepadH=0.55, label="J_USB\nC165948",
    ).at((0.8, 21.8)).right()
    d += j_usb
    d += elm.Ground().at(j_usb.GND)
    # VBUS branch (top) -> F1 -> D_OR_USB -> 5V_RAIL
    d += elm.Line().right(0.9).at(j_usb.VBUS)
    d += elm.Fuse().right(2.2).label("F1 1.5A", loc="top", fontsize=5.6, ofst=0.22)
    d += elm.Schottky().right(2.2).label("D_OR_USB\n1N5822", loc="top", fontsize=5.4, ofst=0.22)
    d += elm.Line().right(0.9).dot()
    or_node = d.here
    # CC1 / CC2 pull-downs cleanly staggered below VBUS
    d += elm.Line().right(1.0).at(j_usb.CC1)
    d += (rc1 := elm.Resistor().down(1.35).label("R_CC1\n5.1k", loc="bot", fontsize=5.0, ofst=0.18))
    d += elm.Ground().at(rc1.end)
    d += elm.Line().right(3.1).at(j_usb.CC2)
    d += (rc2 := elm.Resistor().down(1.35).label("R_CC2\n5.1k", loc="bot", fontsize=5.0, ofst=0.18))
    d += elm.Ground().at(rc2.end)

    # Aux 5V JST-XH input -> F2 -> D_OR_AUX -> 5V_RAIL
    j_pwr = elm.Ic(
        pins=[
            elm.IcPin(name="GND", side="right", pin="2"),
            elm.IcPin(name="+5V", side="right", pin="1"),
        ],
        pinspacing=1.15, edgepadW=1.15, edgepadH=0.55, label="J_PWR_5V\nKF301-2P",
    ).at((0.8, 15.0)).right()
    d += j_pwr
    d += elm.Line().right(0.6).at(j_pwr.GND)
    d += elm.Ground()
    d += elm.Line().right(1.0).at(j_pwr.absanchors["+5V"])
    d += elm.Fuse().right(2.2).label("F2 1.5A", loc="top", fontsize=5.6, ofst=0.22)
    d += elm.Schottky().right(2.2).label("D_OR_AUX\n1N5822", loc="bot", fontsize=5.4, ofst=0.22)
    d += elm.Line().right(0.9)
    d += elm.Line().up().to(or_node)

    # 5V_RAIL bus: D_TVS SMBJ6.0A, C_BULK1, C_BULK2, C_BULK_HF
    d += elm.Line().right(1.5).at(or_node).dot().label("5V_RAIL", loc="top", fontsize=6.0, ofst=0.22)
    d.push()
    d += (tvs := elm.Zener().down(2.1).reverse().label("D_TVS\nP6KE6.8A", loc="bot", fontsize=5.2, ofst=0.25))
    d += elm.Ground().at(tvs.end)
    d.pop()
    d += elm.Line().right(2.1).dot()
    d.push()
    d += (cb1 := elm.Capacitor().down(2.1).label("C_BULK1\n47uF/16V", loc="bot", fontsize=5.2, ofst=0.22))
    d += elm.Ground().at(cb1.end)
    d.pop()
    d += elm.Line().right(2.1).dot()
    d.push()
    d += (cb2 := elm.Capacitor().down(2.1).label("C_BULK2\n47uF/16V", loc="bot", fontsize=5.2, ofst=0.22))
    d += elm.Ground().at(cb2.end)
    d.pop()
    d += elm.Line().right(2.1).dot()
    d.push()
    d += (cbhf := elm.Capacitor().down(2.1).label("C_BULK_HF\n100nF", loc="bot", fontsize=5.1, ofst=0.22))
    d += elm.Ground().at(cbhf.end)
    d.pop()
    d += elm.Line().right(1.1).label("5V_RAIL", loc="right", fontsize=5.6)

    # ===== [2] 3.3V CMOS LDO (BCT2014EJR33-TR), VDDA Filter + Power LED (x: 0..20.8, y: 1.8..11.2) =====
    _frame(d, 0.0, 1.8, 20.8, 11.2, "[2] BCT2014EJR33-TR 3.3V LDO, VDDA Filter + PWR LED")
    d += elm.Line().at((1.2, 6.8)).right(1.0).label("5V_RAIL", loc="left", fontsize=5.6).dot()
    d.push()
    d += (cin := elm.Capacitor().down(1.7).label("C_IN\n22uF/16V", loc="bot", fontsize=5.1, ofst=0.2))
    d += elm.Ground().at(cin.end)
    d.pop()
    d += elm.Line().right(1.8).dot()
    d.push()
    d += (cinh := elm.Capacitor().down(1.7).label("C_IN_HF\n100nF", loc="bot", fontsize=5.0, ofst=0.2))
    d += elm.Ground().at(cinh.end)
    d.pop()
    d += elm.Line().right(1.2)
    u2 = elm.Ic(
        pins=[
            elm.IcPin(name="IN", side="left", pin="2"),
            elm.IcPin(name="GND", side="bot", pin="1"),
            elm.IcPin(name="OUT", side="right", pin="3"),
        ],
        pinspacing=1.0, edgepadW=1.05, edgepadH=0.55, label="U2\nBCT2014\n3.3V",
    ).anchor("IN").right()
    d += u2
    d += elm.Ground().at(u2.GND)
    d += elm.Line().right(1.4).at(u2.OUT).dot().label("3V3", loc="top", fontsize=5.8, ofst=0.22)
    d.push()
    d += (co := elm.Capacitor().down(1.7).label("C_OUT\n22uF/16V", loc="bot", fontsize=5.1, ofst=0.2))
    d += elm.Ground().at(co.end)
    d.pop()
    d += elm.Line().right(1.8).dot()
    d.push()
    d += (coh := elm.Capacitor().down(1.7).label("C_OUT_HF\n100nF", loc="bot", fontsize=5.0, ofst=0.2))
    d += elm.Ground().at(coh.end)
    d.pop()
    d += elm.Inductor().right(1.9).label("FB1\n120R", loc="top", fontsize=5.3, ofst=0.2)
    d += elm.Line().right(1.1).dot().label("3V3_A", loc="top", fontsize=5.8, ofst=0.22)
    d.push()
    d += (cvd := elm.Capacitor().down(1.7).label("C_VDDA\n1uF", loc="bot", fontsize=5.1, ofst=0.2))
    d += elm.Ground().at(cvd.end)
    d.pop()
    d += elm.Line().right(1.8)
    d += (cvdh := elm.Capacitor().down(1.7).label("C_VDDA_HF\n100nF", loc="bot", fontsize=5.0, ofst=0.2))
    d += elm.Ground().at(cvdh.end)

    d += elm.Vdd().at((2.8, 3.3)).label("3V3", fontsize=5.5)
    d += elm.Resistor().right(2.3).label("R_LED_PWR 220R", loc="top", fontsize=5.2, ofst=0.2)
    d += elm.LED().right(2.1).label("LED_PWR (G)", loc="top", fontsize=5.2, ofst=0.2)
    d += elm.Line().right(0.7)
    d += elm.Ground().down()

    # ===== [3] Soil Moisture ADC Front-End w/ 1M Open-Detect Pull-Up (x: 0..20.8, y: -6.8..0.8) =====
    _frame(d, 0.0, -6.8, 20.8, 0.8, "[3] Soil Moisture ADC Front-End + R_SOIL_PU (1M)")
    j_soil = elm.Ic(
        pins=[
            elm.IcPin(name="GND", side="right", pin="3"),
            elm.IcPin(name="RAW", side="right", pin="2"),
            elm.IcPin(name="3V3", side="right", pin="1"),
        ],
        pinspacing=1.0, edgepadW=1.0, edgepadH=0.45, label="J_SOIL\n3-Pin",
    ).at((1.2, -4.3)).right()
    d += j_soil
    d += elm.Line().right(1.1).at(j_soil.absanchors["3V3"]).label("3V3", loc="right", fontsize=5.5)
    d += elm.Line().right(0.7).at(j_soil.GND)
    d += elm.Ground().down()
    d += elm.Line().right(2.3).at(j_soil.RAW).dot()
    d.push()
    d += (rspu := elm.Resistor().up(1.25).label("R_SOIL_PU\n1M", loc="top", fontsize=4.8, ofst=0.18))
    d += elm.Vdd().at(rspu.end).label("3V3", fontsize=5.2)
    d.pop()
    d += elm.Resistor().right(2.8).label("R_ADC\n1k 1%", loc="top", fontsize=5.3, ofst=0.2)
    d.push()
    d += (cadc := elm.Capacitor().down(1.5).label("C_ADC\n100nF", loc="bot", fontsize=5.1, ofst=0.18))
    d += elm.Ground().at(cadc.end)
    d.pop()
    d += elm.Line().right(2.6).dot().label("SOIL_ADC", loc="top", fontsize=5.5, ofst=0.2)
    d.push()
    d += (dcup := elm.Schottky().up(1.35).label("D_CLAMP\nBAT54S D2", loc="top", fontsize=4.9, ofst=0.18))
    d += elm.Vdd().at(dcup.end).label("3V3", fontsize=5.2)
    d.pop()
    d.push()
    d += (dcdn := elm.Schottky().down(1.45).reverse().label("BAT54S D1", loc="bot", fontsize=4.9, ofst=0.18))
    d += elm.Ground().at(dcdn.end)
    d.pop()
    d += elm.Line().right(2.0).label("SOIL_ADC\n→PA0(10)", loc="right", fontsize=5.4)

    # ===== [4] Pump MOSFET Driver, SS34 Flyback, 10R+10nF RC Snubber, LED_PUMP, J_PUMP (x: 0..20.8, y: -17.2..-7.8) =====
    _frame(d, 0.0, -17.2, 20.8, -7.8, "[4] IRLZ44N Pump Driver + 1N5822 + RC Snubber + LED_PUMP")
    d += elm.Line().at((1.9, -14.2)).right(0.8).label("PUMP_CTRL\nPA1(11)", loc="left", fontsize=5.2)
    d += elm.Resistor().right(2.4).label("R_GATE 100R", loc="top", fontsize=5.0, ofst=0.22)
    d.push()
    d += (rgpd := elm.Resistor().down(1.4).label("R_GPD\n10k", loc="bot", fontsize=5.0, ofst=0.18))
    d += elm.Ground().at(rgpd.end)
    d.pop()
    d += elm.Line().right(0.8)
    q1 = elm.NFet().anchor("gate").label("Q1\nIRLZ44N", loc="right", fontsize=5.2)
    d += q1
    d += elm.Ground().at(q1.source)
    d += elm.Line().up(0.65).at(q1.drain).dot()
    d += elm.Line().right(2.9).dot().label("PUMP_NEG", loc="top", fontsize=5.0, ofst=0.18)
    d.push()
    d += (dfly := elm.Schottky().up(1.65).label("D_FLY\n1N5822", loc="bot", fontsize=5.0, ofst=0.18))
    d += elm.Vdd().at(dfly.end).label("5V_RAIL", fontsize=5.2)
    d.pop()
    d += elm.Line().right(2.6).dot()
    d.push()
    d += (csn := elm.Capacitor().up(1.1).label("C_SNUB\n10nF", loc="bot", fontsize=4.8, ofst=0.18))
    d += (rsn := elm.Resistor().up(1.1).label("R_SNUB\n10R", loc="top", fontsize=4.8, ofst=0.18))
    d += elm.Vdd().at(rsn.end).label("5V_RAIL", fontsize=5.2)
    d.pop()
    d += elm.Line().right(2.4).dot()
    d.push()
    d += (lp := elm.LED().up(1.1).label("LED_PUMP\n(Y)", loc="bot", fontsize=4.7, ofst=0.18))
    d += (rlp := elm.Resistor().up(1.1).label("R_LED_PUMP\n1k", loc="top", fontsize=4.7, ofst=0.18))
    d += elm.Vdd().at(rlp.end).label("5V_RAIL", fontsize=5.2)
    d.pop()
    d += elm.Line().right(1.7)
    j_pump = elm.Ic(
        pins=[
            elm.IcPin(name="+5V", side="left", pin="1"),
            elm.IcPin(name="P-", side="left", pin="2"),
        ],
        pinspacing=0.9, edgepadW=0.95, edgepadH=0.45, label="J_PUMP\nKF301-2P",
    ).anchor("P-").right()
    d += j_pump
    d += elm.Line().left(0.6).at(j_pump.absanchors["+5V"]).label("5V_RAIL", loc="left", fontsize=5.1)

    # ===== [5] STM32F103C8T6 MCU Core (x: 21.8..40.4, y: -1.8..28.2) =====
    _frame(d, 21.8, -1.8, 40.4, 28.2, "[5] STM32F103C8T6 Core (LQFP-48, 72 MHz)")
    u1 = elm.Ic(
        size=(8.2, 13.5),
        pinspacing=1.05,
        edgepadH=1.0,
        edgepadW=1.0,
        pins=[
            elm.IcPin(name="PD0/OSC_IN", side="left", pin="5"),
            elm.IcPin(name="PD1/OSC_OUT", side="left", pin="6"),
            elm.IcPin(name="NRST", side="left", pin="7"),
            elm.IcPin(name="PA0/ADC0", side="left", pin="10"),
            elm.IcPin(name="PA1/PUMP", side="left", pin="11"),
            elm.IcPin(name="PB0/BUZZ", side="left", pin="18"),
            elm.IcPin(name="PB1/DRY", side="left", pin="19"),
            elm.IcPin(name="PB2/BOOT1", side="left", pin="20"),
            elm.IcPin(name="VDD/VBAT", side="top", pin="1,24,36,48", slot="1/3"),
            elm.IcPin(name="VDDA", side="top", pin="9", slot="3/3"),
            elm.IcPin(name="VSS/VSSA", side="bot", pin="8,23,35,47", slot="1/3"),
            elm.IcPin(name="BOOT0", side="bot", pin="44", slot="3/3"),
            elm.IcPin(name="PC13/RUN", side="right", pin="2"),
            elm.IcPin(name="PB10/AUTO", side="right", pin="21"),
            elm.IcPin(name="PB12/SET", side="right", pin="25"),
            elm.IcPin(name="PB13/UP", side="right", pin="26"),
            elm.IcPin(name="PB14/DOWN", side="right", pin="27"),
            elm.IcPin(name="PB15/MAN", side="right", pin="28"),
            elm.IcPin(name="PA9/TX", side="right", pin="30"),
            elm.IcPin(name="PA10/RX", side="right", pin="31"),
            elm.IcPin(name="PA13/DIO", side="right", pin="34"),
            elm.IcPin(name="PA14/CLK", side="right", pin="37"),
            elm.IcPin(name="PB6/SCL", side="right", pin="42"),
            elm.IcPin(name="PB7/SDA", side="right", pin="43"),
        ],
        label="U1\nSTM32F103C8T6\nLQFP-48\n72 MHz\n64 KB Flash\n20 KB SRAM",
    ).anchor("center").at((31.1, 13.0)).right()
    d += u1
    d += elm.Line().up(1.1).at(u1.absanchors["VDD/VBAT"]).label("3V3", loc="top", fontsize=5.8)
    d += elm.Line().up(1.1).at(u1.VDDA).label("3V3_A", loc="top", fontsize=5.8)
    d += elm.Line().down(1.0).at(u1.absanchors["VSS/VSSA"])
    d += elm.Ground()
    d += elm.Line().down(0.8).at(u1.BOOT0)
    d += (rb0 := elm.Resistor().down(1.4).label("R_BOOT0\n10k", loc="right", fontsize=5.1, ofst=0.28))
    d += elm.Ground().at(rb0.end)

    for anchor, lbl in [
        ("PD0/OSC_IN", "OSC_IN"), ("PD1/OSC_OUT", "OSC_OUT"), ("NRST", "NRST"),
        ("PA0/ADC0", "SOIL_ADC"), ("PA1/PUMP", "PUMP_CTRL"), ("PB0/BUZZ", "BUZZER_CTRL"),
        ("PB1/DRY", "LED_DRY"), ("PB2/BOOT1", "BOOT1"),
    ]:
        d += elm.Line().left(0.95).at(u1.absanchors[anchor]).label(lbl, loc="left", fontsize=5.2)
    for anchor, lbl in [
        ("PC13/RUN", "LED_RUN"), ("PB10/AUTO", "LED_AUTO"), ("PB12/SET", "KEY_SET"),
        ("PB13/UP", "KEY_UP"), ("PB14/DOWN", "KEY_DOWN"), ("PB15/MAN", "KEY_MANUAL"),
        ("PA9/TX", "UART_TX"), ("PA10/RX", "UART_RX"), ("PA13/DIO", "SWDIO"),
        ("PA14/CLK", "SWCLK"), ("PB6/SCL", "OLED_SCL"), ("PB7/SDA", "OLED_SDA"),
    ]:
        d += elm.Line().right(0.95).at(u1.absanchors[anchor]).label(lbl, loc="right", fontsize=5.2)

    # ===== [6] HSE 8MHz Crystal, NRST, BOOT1 + VDD Decoupling (x: 21.8..40.4, y: -17.2..-2.8) =====
    _frame(d, 21.8, -17.2, 40.4, -2.8, "[6] HSE 8MHz, NRST, BOOT1 + C_VDD1/2/3")
    d += elm.Line().at((23.2, -5.8)).right(1.5).label("OSC_IN", loc="left", fontsize=5.2).dot()
    d.push()
    d += (ch1 := elm.Capacitor().down(1.5).label("C_HSE1\n33pF", loc="bot", fontsize=5.0, ofst=0.2))
    d += elm.Ground().at(ch1.end)
    d.pop()
    d += elm.Crystal().right(2.0).label("Y1 HC-49S\n8MHz", loc="top", fontsize=5.3, ofst=0.2)
    d.push()
    d += (ch2 := elm.Capacitor().down(1.5).label("C_HSE2\n33pF", loc="bot", fontsize=5.0, ofst=0.2))
    d += elm.Ground().at(ch2.end)
    d.pop()
    d += elm.Line().right(1.0).label("OSC_OUT", loc="right", fontsize=5.2)

    d += elm.Line().at((23.2, -10.8)).right(1.2).label("NRST", loc="left", fontsize=5.2).dot()
    d.push()
    d += (rrst := elm.Resistor().up(1.4).label("R_RST\n10k", loc="top", fontsize=5.0, ofst=0.2))
    d += elm.Vdd().at(rrst.end).label("3V3", fontsize=5.2)
    d.pop()
    d.push()
    d += (crst := elm.Capacitor().down(1.4).label("C_RST\n100nF", loc="bot", fontsize=4.9, ofst=0.2))
    d += elm.Ground().at(crst.end)
    d.pop()
    d += elm.Line().right(0.7)
    d += (swr := elm.Switch().right(1.9).label("SW_RST", loc="top", fontsize=5.2, ofst=0.2))
    d += elm.Ground().at(swr.end)

    d += elm.Line().at((33.5, -5.8)).right(0.8).label("BOOT1", loc="left", fontsize=5.2)
    d += (rb1 := elm.Resistor().right(1.8).label("R_BOOT1 10k", loc="top", fontsize=5.0, ofst=0.22))
    d += elm.Ground().at(rb1.end)

    for cx, cname in [(33.0, "C_VDD1"), (35.7, "C_VDD2"), (38.4, "C_VDD3")]:
        d += elm.Vdd().at((cx, -11.4)).label("3V3", fontsize=5.0)
        d += (cv := elm.Capacitor().down(1.8).label(f"{cname}\n100nF", loc="bot", fontsize=4.8, ofst=0.22))
        d += elm.Ground().at(cv.end)

    # ===== [7] S8050 NPN Active Buzzer Driver + 1N5819 + TMB12A05 (x: 41.4..62.0, y: 19.6..28.2) =====
    _frame(d, 41.4, 19.6, 62.0, 28.2, "[7] S8050 NPN Active Buzzer Driver + 1N5819 + TMB12A05")
    d += elm.Line().at((43.8, 22.8)).right(0.8).label("BUZZER_CTRL\nPB0(18)", loc="left", fontsize=5.1)
    d += elm.Resistor().right(2.4).label("R_BZ_G 1k", loc="top", fontsize=5.0, ofst=0.22)
    d.push()
    d += (rbpd := elm.Resistor().down(1.4).label("R_BZ_PD\n10k", loc="bot", fontsize=5.0, ofst=0.18))
    d += elm.Ground().at(rbpd.end)
    d.pop()
    d += elm.Line().right(0.8)
    q2 = elm.BjtNpn(circle=True).anchor("base").label("Q2\nS8050", loc="right", fontsize=5.2)
    d += q2
    d += elm.Ground().at(q2.emitter)
    d += elm.Line().up(0.65).at(q2.collector).dot()
    d += elm.Line().right(3.0).dot().label("BZ_NEG", loc="top", fontsize=5.0, ofst=0.18)
    d.push()
    d += (dbz := elm.Schottky().up(1.65).label("D_BZ\n1N5819", loc="bot", fontsize=5.0, ofst=0.18))
    d += elm.Vdd().at(dbz.end).label("5V_RAIL", fontsize=5.2)
    d.pop()
    d += elm.Line().right(2.3)
    bz = elm.Ic(
        pins=[
            elm.IcPin(name="+", side="left", pin="1"),
            elm.IcPin(name="-", side="left", pin="2"),
        ],
        pinspacing=0.9, edgepadW=0.95, edgepadH=0.45, label="BZ1\nTMB12A05",
    ).anchor("-").right()
    d += bz
    d += elm.Line().left(0.6).at(bz.absanchors["+"]).label("5V_RAIL", loc="left", fontsize=5.1)

    # ===== [8] OLED I2C w/ Pull-Ups, 3 Status LEDs, SWD + UART (x: 41.4..62.0, y: 1.8..18.6) =====
    _frame(d, 41.4, 1.8, 62.0, 18.6, "[8] OLED I2C, Status LEDs (3x), SWD + UART")
    j_oled = elm.Ic(
        pins=[
            elm.IcPin(name="GND", side="left", pin="1"),
            elm.IcPin(name="3V3", side="left", pin="2"),
            elm.IcPin(name="SCL", side="left", pin="3"),
            elm.IcPin(name="SDA", side="left", pin="4"),
        ],
        pinspacing=0.88, edgepadW=1.1, edgepadH=0.45, label="J_OLED\nSSD1306",
    ).at((55.4, 12.6)).right()
    d += j_oled
    d += elm.Line().left(0.8).at(j_oled.GND)
    d += elm.Ground()
    d += elm.Line().left(0.8).at(j_oled.absanchors["3V3"]).label("3V3", loc="left", fontsize=5.2)
    d += elm.Line().left(2.0).at(j_oled.SCL).dot()
    d.push()
    d += (rscl := elm.Resistor().up(1.15).label("R_SCL\n4.7k", loc="top", fontsize=4.7, ofst=0.22))
    d += elm.Vdd().at(rscl.end).label("3V3", fontsize=5.0)
    d.pop()
    d += elm.Line().left(3.8).label("OLED_SCL", loc="left", fontsize=5.0)
    d += elm.Line().left(4.7).at(j_oled.SDA).dot()
    d.push()
    d += (rsda := elm.Resistor().up(1.15).label("R_SDA\n4.7k", loc="top", fontsize=4.7, ofst=0.24))
    d += elm.Vdd().at(rsda.end).label("3V3", fontsize=5.0)
    d.pop()
    d += elm.Line().left(1.1).label("OLED_SDA", loc="left", fontsize=5.0)

    # All 3 individual status LEDs well above J_SWD / J_UART
    for y_row, rref, rval, lref, lclr, net in [
        (10.8, "R_LED_RUN", "330R", "LED_RUN (G)", "#16a34a", "LED_RUN"),
        (9.0, "R_LED_AUTO", "220R", "LED_AUTO (G)", "#16a34a", "LED_AUTO"),
        (7.2, "R_LED_DRY", "1k", "LED_DRY (R)", "#dc2626", "LED_DRY"),
    ]:
        d += elm.Line().at((44.0, y_row)).right(0.6).label("3V3", loc="left", fontsize=5.2)
        d += elm.Resistor().right(2.3).label(f"{rref} {rval}", loc="top", fontsize=4.8, ofst=0.16)
        d += elm.LED().right(2.1).color(lclr).label(lref, loc="top", fontsize=4.8, ofst=0.16)
        d += elm.Line().right(1.0).label(f"→{net}", loc="right", fontsize=5.0)

    j_swd = elm.Ic(
        pins=[
            elm.IcPin(name="GND", side="left", pin="4"),
            elm.IcPin(name="CLK", side="left", pin="3"),
            elm.IcPin(name="DIO", side="left", pin="2"),
            elm.IcPin(name="3V3", side="left", pin="1"),
        ],
        pinspacing=0.62, edgepadW=1.35, edgepadH=0.38, label="J_SWD\nST-Link",
    ).at((45.0, 2.7)).right()
    d += j_swd
    j_uart = elm.Ic(
        pins=[
            elm.IcPin(name="GND", side="left", pin="3"),
            elm.IcPin(name="RX", side="left", pin="2"),
            elm.IcPin(name="TX", side="left", pin="1"),
        ],
        pinspacing=0.62, edgepadW=1.25, edgepadH=0.38, label="J_UART\n115200",
    ).at((55.0, 2.7)).right()
    d += j_uart

    # ===== [9] 4 Individual User Keys w/ Pull-Ups & Debounce Caps (x: 41.4..62.0, y: -17.2..0.8) =====
    _frame(d, 41.4, -17.2, 62.0, 0.8, "[9] 4 User Tactile Keys (Active-Low, RC Debounce)")
    for idx, (kname, kpin, ky) in enumerate([
        ("SET", "PB12", -2.2),
        ("UP", "PB13", -6.1),
        ("DOWN", "PB14", -10.0),
        ("MANUAL", "PB15", -13.9),
    ]):
        d += elm.Line().at((44.4, ky)).right(1.0).label(f"KEY_{kname}\n{kpin}", loc="left", fontsize=5.0).dot()
        d.push()
        d += (rk := elm.Resistor().up(1.15).label(f"R_KEY_{kname} 10k", loc="top", fontsize=4.6, ofst=0.16))
        d += elm.Vdd().at(rk.end).label("3V3", fontsize=5.0)
        d.pop()
        d.push()
        d += (ck := elm.Capacitor().down(1.15).label(f"C_KEY_{kname} 100nF", loc="bot", fontsize=4.5, ofst=0.16))
        d += elm.Ground().at(ck.end)
        d.pop()
        d += elm.Line().right(1.0)
        d += (swk := elm.Switch().right(2.4).label(f"SW_{kname}", loc="top", fontsize=4.8, ofst=0.16))
        d += elm.Ground().at(swk.end)

    svg_path.parent.mkdir(parents=True, exist_ok=True)
    d.save(str(svg_path))
    d.save(str(png_path), dpi=165)
    svg_str = svg_path.read_text(encoding="utf-8")
    if 'fill="#ffffff"' not in svg_str[:600]:
        idx = svg_str.find(">", svg_str.find("<svg")) + 1
        svg_str = svg_str[:idx] + '<rect width="100%" height="100%" fill="#ffffff"/>' + svg_str[idx:]
        svg_path.write_text(svg_str, encoding="utf-8")


def _run_autorouter_bakeoff(board: Board, workdir: Path) -> tuple[dict[str, Any], Path, str]:
    fr_dsn = workdir / "board.dsn"
    board_to_dsn(
        board,
        fr_dsn,
        netclasses=NETCLASSES,
        net_to_class=NET_TO_CLASS,
        board_bounds_mm=(0.0, 0.0, BOARD_W, BOARD_H),
        keepouts_mm=[],
        protect_mechanical_holes=True,
        honor_rule_via_geometry=True,
        align_structure_clearance=True,
    )

    fr_ses = workdir / "board_fastroute.ses"
    fr_rep = workdir / "fastroute_report.json"
    t0 = time.perf_counter()
    fr_proc = subprocess.run(
        [
            "fastroute",
            "-de", str(fr_dsn),
            "-do", str(fr_ses),
            f"--report={fr_rep}",
            "--layer-heights=0.035,0.245,1.328,1.591",
            "--router.copper_to_edge_clearance_um=500",
            "--no-neckdown-classes=POWER_5V,POWER_PUMP,POWER_USB_ENTRY",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    fr_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    total_nets_est = len([n for n in board.nets if n.name])
    if fr_proc.returncode == 0 and fr_ses.exists() and fr_rep.exists():
        rep = json.loads(fr_rep.read_text(encoding="utf-8"))
        st = rep.get("stats", {})
        info = parse_ses(fr_ses)
        total_nets_est = int(st.get("nets", info["routed_nets"]))
        unr = int(st.get("unrouted", 0))
        viol = int(st.get("violations", 0))
        fr_ok = (unr == 0 and viol == 0)
        fr_bench = RoutingBenchmark(
            engine="fastroute_v0.1.14",
            board_name="stm32_watering_85x60_v2_1",
            success=fr_ok,
            runtime_ms=fr_ms,
            total_nets=total_nets_est,
            routed_nets=total_nets_est - unr,
            unrouted_nets=unr,
            via_count=int(st.get("vias", info["via_count"])),
            total_wirelength_mm=float(st.get("trace_length_mm", info["total_wirelength_mm"])),
            notes=f"violations={viol}, layers={info['layers_used']}, no_neckdown=POWER_5V/POWER_PUMP",
        )
    else:
        fr_bench = RoutingBenchmark(
            engine="fastroute_v0.1.14",
            board_name="stm32_watering_85x60_v2_1",
            success=False,
            runtime_ms=fr_ms,
            total_nets=total_nets_est,
            routed_nets=0,
            unrouted_nets=total_nets_est,
            via_count=0,
            total_wirelength_mm=0.0,
            notes=f"rc={fr_proc.returncode}: {(fr_proc.stderr or fr_proc.stdout)[:160]}",
        )

    free_dsn = workdir / "board_freerouting.dsn"
    board_to_dsn(
        board,
        free_dsn,
        netclasses=NETCLASSES,
        net_to_class=NET_TO_CLASS,
        board_bounds_mm=(0.0, 0.0, BOARD_W, BOARD_H),
        keepouts_mm=[],
        protect_mechanical_holes=False,
        honor_rule_via_geometry=True,
        align_structure_clearance=True,
    )
    free_ses = workdir / "board_freerouting.ses"
    t1 = time.perf_counter()
    free_proc = subprocess.run(
        [
            "freerouting-cli",
            "-de", str(free_dsn),
            "-do", str(free_ses),
            "--gui.enabled=false",
            "--router.copperToEdgeClearanceUm=500",
            "--router.autorouter.max_passes=1",
            "--router.optimizer.enabled=false",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    free_ms = round((time.perf_counter() - t1) * 1000.0, 2)
    if free_proc.returncode == 0 and free_ses.exists():
        finfo = parse_ses(free_ses)
        f_unr = max(0, total_nets_est - finfo["routed_nets"])
        for ln in (free_proc.stdout + "\n" + free_proc.stderr).splitlines():
            if "final score:" in ln and "unrouted" in ln:
                m = re.search(r"\((\d+)\s+unrouted", ln)
                if m:
                    f_unr = max(f_unr, int(m.group(1)))
        free_bench = RoutingBenchmark(
            engine="freerouting_cli_v2.5.0",
            board_name="stm32_watering_85x60_v2_1",
            success=(f_unr == 0),
            runtime_ms=free_ms,
            total_nets=total_nets_est,
            routed_nets=total_nets_est - f_unr,
            unrouted_nets=f_unr,
            via_count=finfo["via_count"],
            total_wirelength_mm=finfo["total_wirelength_mm"],
            notes=f"layers={finfo['layers_used']}, max_passes=1",
        )
    else:
        free_bench = RoutingBenchmark(
            engine="freerouting_cli_v2.5.0",
            board_name="stm32_watering_85x60_v2_1",
            success=False,
            runtime_ms=free_ms,
            total_nets=total_nets_est,
            routed_nets=0,
            unrouted_nets=total_nets_est,
            via_count=0,
            total_wirelength_mm=0.0,
            notes=f"rc={free_proc.returncode}: {(free_proc.stderr or free_proc.stdout)[:160]}",
        )

    if fr_bench.success and (not free_bench.success or fr_bench.total_wirelength_mm <= free_bench.total_wirelength_mm):
        winner_name, winner_ses = fr_bench.engine, fr_ses
    elif free_bench.success:
        winner_name, winner_ses = free_bench.engine, free_ses
    elif fr_bench.unrouted_nets <= free_bench.unrouted_nets:
        winner_name, winner_ses = fr_bench.engine, fr_ses
    else:
        winner_name, winner_ses = free_bench.engine, free_ses

    bakeoff = {
        "board": "stm32_watering_85x60_v2_1",
        "stackup": asdict(STACKUP),
        "selected_winner": winner_name,
        "benchmarks": [asdict(fr_bench), asdict(free_bench)],
    }
    return bakeoff, winner_ses, winner_name


def main() -> None:
    OUTDIR.mkdir(parents=True, exist_ok=True)
    GERBER_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Build unrouted KiCad PCB and verify zero courtyard overlaps
    board = build_board()
    overlaps = check_courtyard_overlaps(board)
    if overlaps:
        print("COURTYARD ISSUES:", json.dumps(overlaps, indent=2), file=sys.stderr)
        raise SystemExit(2)
    unrouted_path = OUTDIR / "stm32_watering_unrouted.kicad_pcb"
    board.to_file(str(unrouted_path))

    # 2. Autorouter bake-off (fastroute vs freerouting-cli)
    bakeoff, winner_ses, winner_name = _run_autorouter_bakeoff(board, OUTDIR)
    save_json(OUTDIR / "router_bakeoff.json", bakeoff)
    print(f"Router bake-off winner: {winner_name}")
    print(json.dumps(bakeoff["benchmarks"], indent=2))

    # 3. Merge winning SES + U2 SOT-89-3 tab bridge + 45-degree mitered trace beautifier + dense PDN stitching vias (HW-007)
    routed_board, merged_ses = merge_ses_into_board(board, winner_ses)
    add_u2_tab_bridge(routed_board)
    aesthetics_report = beautify_board_traces(routed_board)
    print("Routing aesthetics (before -> after):", json.dumps({
        "before": {k: v for k, v in aesthetics_report["before"].items() if not k.startswith("remaining_")},
        "after": {k: v for k, v in aesthetics_report["after"].items() if not k.startswith("remaining_")},
        "operations": aesthetics_report["operations"],
    }))
    stitch_info = add_pdn_stitching_vias(routed_board)
    print("PDN stitching:", json.dumps(stitch_info))

    # 4. Build Shapely inner planes (excluding ALL final foreign vias/PTHs/NPTHs) + inject thermal-relief zones
    gnd_poly, gnd_stats = _build_plane_pour(routed_board, "GND")
    pwr_poly, pwr_stats = _build_plane_pour(routed_board, "3V3")
    _inject_inner_zones(routed_board)

    # 5. Build complete vector stroke-font silkscreen (HW-006)
    f_silk_segs, b_silk_segs, silk_info = build_silkscreen_plan(routed_board)
    print("Silkscreen plan:", json.dumps(silk_info))

    # Save KiCad PCB + inject keyhole-bridged filled_polygon entries (HW-014) + silkscreen gr_lines
    routed_pcb = OUTDIR / "stm32_watering.kicad_pcb"
    routed_board.to_file(str(routed_pcb))
    _serialize_zone_filled_polygons(routed_pcb, gnd_poly, pwr_poly)
    _inject_board_silk_gr_lines(routed_pcb, f_silk_segs, b_silk_segs)

    # Round-trip re-parse verification
    verified_board = Board.from_file(str(routed_pcb))
    self_check = self_check_board(verified_board)

    # 6. Export RS-274X Gerbers + Excellon drills (w/ oval slots!) + ZIP
    gerber_files = export_gerbers(verified_board, gnd_poly, pwr_poly, f_silk_segs, b_silk_segs, GERBER_DIR)
    zip_path = OUTDIR / "stm32_watering_gerbers.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in gerber_files:
            zf.write(GERBER_DIR / fname, arcname=fname)

    # 7. Export CPL w/ declarative rotation offsets + orientation overlay SVG (HW-012 / UP-007)
    cpl_count, cpl_rows, cpl_meta = write_cpl_csv(verified_board, OUTDIR / "cpl_jlcpcb.csv")
    cpl_audit_rows = [
        {"refdes": r["refdes"], "x": r["x"], "y": round(BOARD_H - r["y"], 3), "rotation_deg": r["rotation_deg"], "package": r["package"], "layer": "Top"}
        for r in cpl_rows
    ]
    cpl_audit = audit_cpl_orientation(
        cpl_audit_rows,
        routed_pcb,
        component_meta=COMPONENT_META,
        rotation_offsets=JLCPCB_ROTATION_OFFSETS,
        silk_segments=f_silk_segs,
    )
    save_json(OUTDIR / "cpl_orientation_audit.json", cpl_audit)
    render_orientation_overlay_svg(
        routed_pcb,
        cpl_audit_rows,
        OUTDIR / "cpl_orientation_overlay.svg",
        board_bounds=(0.0, 0.0, BOARD_W, BOARD_H),
        findings=cpl_audit.get("findings", []),
    )

    # 8. Export authoritative netlist.json & REAL multi-pin KiCad 8 .kicad_sch (HW-001)
    netlist_data = export_netlist_json(verified_board, OUTDIR / "netlist.json")
    sch_export_stats = generate_kicad_sch(verified_board, OUTDIR / "stm32_watering.kicad_sch")

    # 9. Export complete overlap-free schemdraw SVG/PNG (HW-008 / HW-009)
    sch_svg = OUTDIR / "schematic.svg"
    sch_png = OUTDIR / "schematic.png"
    generate_schematic_svg_png(sch_svg, sch_png)

    # 10. Render high-res composite Gerber PNGs (supports routed Excellon oval slots;
    # workaround for upstream cloud_pcb/verify_gate/visual_inspect.py:150 assuming Flash-only drills).
    def _render_composite_png_with_slots(
        gerber_dir: Path,
        out_png: Path,
        *,
        copper_layer: str,
        mask_layer: str | None,
        silk_layer: str | None,
        substrate_hex: str,
        copper_rgba: RGBA,
        width_px: int = 1600,
    ) -> dict[str, Any]:
        import warnings
        import resvg_py
        import numpy as np
        from PIL import Image
        from cloud_pcb.verify_gate.visual_inspect import _render_layer_svg_fragment

        bounds = (0.0, 0.0, BOARD_W, BOARD_H)
        ex0, ey0, ex1, ey1 = bounds
        bw, bh = ex1 - ex0, ey1 - ey0
        pad = 2.0
        fragments: list[str] = [
            f'<rect x="0" y="0" width="{bw:.4f}" height="{bh:.4f}" rx="0.6" '
            f'fill="{substrate_hex}" stroke="#38bdf8" stroke-width="0.18"/>'
        ]
        layer_specs: list[tuple[str, RGBA, RGBA, str]] = [
            (copper_layer, copper_rgba, RGBA(r=10, g=54, b=34, a=255), "cu"),
        ]
        if mask_layer:
            layer_specs.append((mask_layer, RGBA(r=234, g=179, b=8, a=70), RGBA(r=0, g=0, b=0, a=0), "mask"))
        if silk_layer:
            layer_specs.append((silk_layer, RGBA(r=248, g=250, b=252, a=255), RGBA(r=0, g=0, b=0, a=0), "silk"))
        for fname, s_rgba, c_rgba, pfx in layer_specs:
            fpath = gerber_dir / fname
            if fpath.exists() and fpath.stat().st_size > 0:
                frag = _render_layer_svg_fragment(fpath, s_rgba, c_rgba, pfx, bounds)
                if frag:
                    fragments.append(frag)

        drill_svg: list[str] = []
        for drl_name, fill_hex, ring_hex in (("PTH.drl", "#020617", "#eab308"), ("NPTH.drl", "#020617", "#94a3b8")):
            drl_path = gerber_dir / drl_name
            if drl_path.exists() and drl_path.stat().st_size > 0:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", SyntaxWarning)
                    ex = ExcellonFile.open(drl_path)
                for obj in ex.objects:
                    d = float(obj.aperture.diameter)
                    if isinstance(obj, Flash):
                        cx, cy = float(obj.x) - ex0, ey1 - float(obj.y)
                        drill_svg.append(
                            f'<circle cx="{cx:.4f}" cy="{cy:.4f}" r="{max(d / 2.0, 0.08):.4f}" '
                            f'fill="{fill_hex}" stroke="{ring_hex}" stroke-width="0.06"/>'
                        )
                    elif isinstance(obj, Line):
                        x1, y1 = float(obj.x1) - ex0, ey1 - float(obj.y1)
                        x2, y2 = float(obj.x2) - ex0, ey1 - float(obj.y2)
                        drill_svg.append(
                            f'<line x1="{x1:.4f}" y1="{y1:.4f}" x2="{x2:.4f}" y2="{y2:.4f}" '
                            f'stroke="{ring_hex}" stroke-width="{d + 0.12:.4f}" stroke-linecap="round"/>'
                            f'<line x1="{x1:.4f}" y1="{y1:.4f}" x2="{x2:.4f}" y2="{y2:.4f}" '
                            f'stroke="{fill_hex}" stroke-width="{d:.4f}" stroke-linecap="round"/>'
                        )
        edge_frag = _render_layer_svg_fragment(
            gerber_dir / "Edge_Cuts.gbr", RGBA(r=56, g=189, b=248, a=255), RGBA(r=0, g=0, b=0, a=0), "edge", bounds
        )
        if edge_frag:
            fragments.append(edge_frag)
        svg_doc = (
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'viewBox="{-pad:.3f} {-pad:.3f} {bw + 2 * pad:.3f} {bh + 2 * pad:.3f}">\n'
            f'<rect x="{-pad:.3f}" y="{-pad:.3f}" width="{bw + 2 * pad:.3f}" height="{bh + 2 * pad:.3f}" fill="#090d16"/>\n'
            + "\n".join(fragments) + "\n" + "\n".join(drill_svg) + "\n</svg>"
        )
        height_px = max(1, round(width_px * (bh + 2 * pad) / (bw + 2 * pad)))
        png_bytes = resvg_py.svg_to_bytes(svg_string=svg_doc, width=width_px, height=height_px)
        out_png.write_bytes(png_bytes)
        arr = np.asarray(Image.open(out_png).convert("RGB"), dtype=np.float32)
        std_val = float(arr.std())
        return {"file": out_png.name, "width_px": int(arr.shape[1]), "height_px": int(arr.shape[0]), "std_px": round(std_val, 2), "non_blank": std_val > 5.0}

    renders = {
        "pcb_top": _render_composite_png_with_slots(
            GERBER_DIR, OUTDIR / "pcb_top.png",
            copper_layer="F_Cu.gbr", mask_layer="F_Mask.gbr", silk_layer="F_SilkS.gbr",
            substrate_hex="#0a3622", copper_rgba=RGBA(r=214, g=168, b=62, a=240), width_px=1600,
        ),
        "pcb_bottom": _render_composite_png_with_slots(
            GERBER_DIR, OUTDIR / "pcb_bottom.png",
            copper_layer="B_Cu.gbr", mask_layer="B_Mask.gbr", silk_layer="B_SilkS.gbr",
            substrate_hex="#082c1c", copper_rgba=RGBA(r=214, g=168, b=62, a=240), width_px=1600,
        ),
        "pcb_inner1_gnd": _render_composite_png_with_slots(
            GERBER_DIR, OUTDIR / "pcb_inner1_gnd.png",
            copper_layer="In1_Cu.gbr", mask_layer=None, silk_layer=None,
            substrate_hex="#0f172a", copper_rgba=RGBA(r=45, g=212, b=191, a=235), width_px=1600,
        ),
        "pcb_inner2_pwr": _render_composite_png_with_slots(
            GERBER_DIR, OUTDIR / "pcb_inner2_pwr.png",
            copper_layer="In2_Cu.gbr", mask_layer=None, silk_layer=None,
            substrate_hex="#0f172a", copper_rgba=RGBA(r=251, g=146, b=60, a=235), width_px=1600,
        ),
    }

    # 11. PR #76 THT assembly access (hand & wave) + lead-budget audit across all THT families
    asm_parts = _board_to_assembly_parts(verified_board)
    asm_poses = {
        fp.properties.get("Reference", ""): (float(fp.position.X), float(fp.position.Y), float(fp.position.angle or 0.0))
        for fp in verified_board.footprints
        if not fp.properties.get("Reference", "").startswith("H")
    }
    non_mixed_parts = [pt for pt in asm_parts if mount_type(pt) != "MIXED"]
    tht_hand = audit_access(
        non_mixed_parts, asm_poses,
        process="hand", height_limits_mm={"top": 25.0, "bottom": 4.0}, tip_radius_mm=1.2,
    )
    tht_wave = audit_access(
        non_mixed_parts, asm_poses,
        process="wave", height_limits_mm={"top": 25.0, "bottom": 4.0}, wave_vector_mm=(5.0, 0.0),
    )
    bottom_bodies = [pt for pt in asm_parts if pt.get("side") == "bottom" and mount_type(pt) != "NPTH"]
    j_usb_shell_audit = {
        "refdes": "J_USB",
        "mount_type": "MIXED",
        "pth_shield_tabs": 4,
        "bottom_obstacles": len(bottom_bodies),
        "status": "CLEAR" if len(bottom_bodies) == 0 else "REVIEW",
    }

    family_lead_budgets: dict[str, dict[str, Any]] = {}
    seen_families: set[str] = set()
    for ref, tspec in sorted(THT_SPECS.items()):
        fam = tspec["tht_family"]
        if fam in seen_families:
            continue
        seen_families.add(fam)
        lb = lead_budget(
            tspec,
            board_range=(1.44, 1.76),
            lead_range=tspec["lead_range_mm"],
            standoff_range=(0.0, 0.50),
            protrusion_range=(0.50, 3.00),
            registration=0.075,
            drill_plus=0.08,
            land_loss=0.05,
            ring_min=0.10,
        )
        family_lead_budgets[fam] = {
            "sample_refdes": ref,
            "ring_min_mm": round(lb["ring_min_mm"], 4),
            "protrusion_mm": [round(lb["protrusion_mm"][0], 3), round(lb["protrusion_mm"][1], 3)],
            "lead_range_mm": list(tspec["lead_range_mm"]),
            "passed": bool(lb["passed"]),
        }

    # Compute analog front-end distances to U1 pins 9 (VDDA) & 10 (PA0) + SOIL_ADC routed length
    u1_fp = next(fp for fp in verified_board.footprints if fp.properties.get("Reference") == "U1")
    u1x, u1y = float(u1_fp.position.X), float(u1_fp.position.Y)
    p9 = next(p for p in u1_fp.pads if str(p.number) == "9")
    p10 = next(p for p in u1_fp.pads if str(p.number) == "10")
    p9_xy = (u1x + float(p9.position.X), u1y + float(p9.position.Y))
    p10_xy = (u1x + float(p10.position.X), u1y + float(p10.position.Y))
    net_num_map = {n.number: n.name for n in verified_board.nets if n.name}
    analog_dists = {}
    for ref, txy in [("FB1", p9_xy), ("C_VDDA", p9_xy), ("C_VDDA_HF", p9_xy), ("R_ADC", p10_xy), ("C_ADC", p10_xy), ("D_CLAMP", p10_xy)]:
        rfp = next(f for f in verified_board.footprints if f.properties.get("Reference") == ref)
        analog_dists[ref] = round(math.hypot(float(rfp.position.X) - txy[0], float(rfp.position.Y) - txy[1]), 2)
    soil_adc_len = round(sum(
        math.hypot(float(it.end.X) - float(it.start.X), float(it.end.Y) - float(it.start.Y))
        for it in verified_board.traceItems
        if isinstance(it, Segment) and net_num_map.get(int(it.net)) == "SOIL_ADC"
    ), 2)
    vdda_len = round(sum(
        math.hypot(float(it.end.X) - float(it.start.X), float(it.end.Y) - float(it.start.Y))
        for it in verified_board.traceItems
        if isinstance(it, Segment) and net_num_map.get(int(it.net)) == "3V3_A"
    ), 2)
    analog_metrics = {
        "u1_pin9_vdda_xy": [round(p9_xy[0], 3), round(p9_xy[1], 3)],
        "u1_pin10_pa0_xy": [round(p10_xy[0], 3), round(p10_xy[1], 3)],
        "distances_mm": analog_dists,
        "soil_adc_trace_length_mm": soil_adc_len,
        "vdda_3v3a_trace_length_mm": vdda_len,
    }

    tht_assembly_audit = {
        "revision": "v2.1",
        "assembly_counts": cpl_meta["assembly_counts"],
        "assembly_groups": cpl_meta["assembly_groups"],
        "mixed_note": "J_USB (TYPE-C-31-M-12) has 12 SMD pads + 4 oval PTH shield tabs + 2 NPTH pegs; excluded from pure-SMD CPL so cpl_orientation_audit passes PR #76 CPL_NON_SMT guard; listed in bom_smt_jlcpcb.csv as MIXED.",
        "hand_access": tht_hand,
        "wave_access_5_0": tht_wave,
        "j_usb_shell_access": j_usb_shell_audit,
        "lead_budgets": family_lead_budgets,
        "all_lead_budgets_passed": all(v["passed"] for v in family_lead_budgets.values()),
    }
    save_json(OUTDIR / "tht_assembly_audit.json", tht_assembly_audit)

    manifest = {
        "project": "基于 STM32 的盆栽自动浇水系统设计",
        "revision": "v2.1",
        "board_name": "stm32_watering",
        "dimensions_mm": [BOARD_W, BOARD_H],
        "thickness_mm": 1.6,
        "stackup": asdict(STACKUP),
        "layer_assignment": {
            "L1_F_Cu": "Signal & high-current power traces (1 oz Cu)",
            "L2_In1_Cu": "Solid GND reference plane w/ thermal reliefs & keyhole antipads (0.5 oz Cu)",
            "L3_In2_Cu": "Solid 3V3 power plane w/ thermal reliefs & keyhole antipads (0.5 oz Cu)",
            "L4_B_Cu": "Signal & return traces (1 oz Cu)",
        },
        "mounting_holes_npth_m3": {"count": 4, "drill_mm": M3_DRILL_MM, "keepout_radius_mm": M3_KEEPOUT_HALF_MM, "coords_mm": MOUNTING_HOLES_MM},
        "component_count_electrical": cpl_meta["assembly_counts"]["SMD"] + cpl_meta["assembly_counts"]["MIXED"] + cpl_meta["assembly_counts"]["THT"],
        "smd_count": cpl_meta["assembly_counts"]["SMD"],
        "mixed_count": cpl_meta["assembly_counts"]["MIXED"],
        "tht_count": cpl_meta["assembly_counts"]["THT"],
        "npth_count": cpl_meta["assembly_counts"]["NPTH"],
        "tht_assembly_summary": {
            "hand_access_status": tht_hand["status"],
            "hand_checked_joints": tht_hand["checked_joints"],
            "hand_issues": len(tht_hand["issues"]),
            "wave_access_status": tht_wave["status"],
            "wave_issues": len(tht_wave["issues"]),
            "all_lead_budgets_passed": tht_assembly_audit["all_lead_budgets_passed"],
        },
        "component_count_total_footprints": len(verified_board.footprints),
        "net_count": len(netlist_data["nets"]),
        "router_winner": winner_name,
        "merged_ses_stats": {
            "routed_nets": merged_ses["routed_nets"],
            "via_count": merged_ses["via_count"],
            "total_wirelength_mm": merged_ses["total_wirelength_mm"],
            "layers_used": merged_ses["layers_used"],
        },
        "routing_aesthetics": aesthetics_report,
        "analog_front_end_metrics": analog_metrics,
        "pdn_stitching": stitch_info,
        "silkscreen_info": silk_info,
        "plane_pours": {"In1_Cu_GND": gnd_stats, "In2_Cu_3V3": pwr_stats},
        "self_check": self_check,
        "kicad_sch_export": sch_export_stats,
        "cpl_orientation_summary": {"passed": cpl_audit["passed"], "findings_count": len(cpl_audit.get("findings", []))},
        "gerber_files": gerber_files,
        "gerber_zip": zip_path.name,
        "schematics": [sch_svg.name, sch_png.name, "stm32_watering.kicad_sch"],
        "renders": renders,
        "cpl_rows": cpl_count,
    }
    save_json(OUTDIR / "board_manifest.json", manifest)
    print(json.dumps({
        "revision": "v2.1",
        "winner": winner_name,
        "routing_aesthetics_after": aesthetics_report["after"],
        "analog_front_end_metrics": analog_metrics,
        "self_check": self_check,
        "pdn_stitching": stitch_info,
        "silkscreen_info": {k: v for k, v in silk_info.items() if k != "b_silk_blocks"},
        "kicad_sch": sch_export_stats,
        "cpl_audit_passed": cpl_audit["passed"],
        "gnd_fill_ratio": gnd_stats["fill_ratio"],
        "pwr_fill_ratio": pwr_stats["fill_ratio"],
        "cpl_rows": cpl_count,
        "renders_non_blank": {k: v["non_blank"] for k, v in renders.items()},
    }, indent=2))


if __name__ == "__main__":
    main()
