"""Generate complete 4-layer JLC04161H-7628 KiCad PCB, autorouter bake-off, Gerbers,
schematics (schemdraw SVG/PNG + KiCad .kicad_sch), netlist.json, CPL, and composite renders.

Project: 长春理工大学本科毕业设计「基于 STM32 的盆栽自动浇水系统设计」
Board:   70.0 x 50.0 mm, 4-layer JLC04161H-7628 (F.Cu / In1.Cu GND / In2.Cu 3V3 / B.Cu)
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
import resvg_py
import schemdraw
import schemdraw.elements as elm
from gerbonara.apertures import CircleAperture, ExcellonTool, RectangleAperture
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
from PIL import Image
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
from cloud_pcb.verify_gate.visual_inspect import render_composite_board_png
from contracts.schemas import NetClassRule, RoutingBenchmark, StackupProfile, save_json

OUTDIR = PROJECT_DIR / "artifacts" / "hardware"
GERBER_DIR = OUTDIR / "gerbers"

BOARD_W = 70.0
BOARD_H = 50.0
EDGE_PULLBACK_MM = 0.50
MOUNTING_HOLES_MM = [(4.0, 4.0), (66.0, 4.0), (4.0, 46.0), (66.0, 46.0)]
M3_DRILL_MM = 3.2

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
    "VBUS_IN": "POWER_5V",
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
    (18, "PB0", "BUZZER_CTRL", "Active-high buzzer MOSFET Q2 gate drive"),
    (19, "PB1", "LED_DRY", "Active-low red dry-warning LED"),
    (20, "PB2/BOOT1", "BOOT1", "10k pull-down to GND"),
    (21, "PB10", "LED_AUTO", "Active-low Auto-mode indicator LED"),
    (22, "PB11", None, "Unused NC"),
    (23, "VSS_1", "GND", "Digital ground 1"),
    (24, "VDD_1", "3V3", "Digital supply 1 (100nF C_VDD1)"),
    (25, "PB12", "KEY_SET", "Active-low SET/menu key"),
    (26, "PB13", "KEY_UP", "Active-low UP / dry-alarm toggle key"),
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
    (42, "PB6/I2C1_SCL", "OLED_SCL", "I2C1 clock (400 kHz, 4.7k pull-up)"),
    (43, "PB7/I2C1_SDA", "OLED_SDA", "I2C1 data (400 kHz, 4.7k pull-up)"),
    (44, "BOOT0", "BOOT0", "10k pull-down to GND"),
    (45, "PB8", None, "Unused NC"),
    (46, "PB9", None, "Unused NC"),
    (47, "VSS_3", "GND", "Digital ground 3"),
    (48, "VDD_3", "3V3", "Digital supply 3 (100nF C_VDD3)"),
]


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
    rotation_label: float = 0.0,
) -> Footprint:
    fp = Footprint()
    fp.libraryNickname = "stm32_watering"
    fp.entryName = lib_name
    fp.layer = "F.Cu"
    fp.position = Position(X=round(x, 3), Y=round(y, 3), angle=0.0)
    fp.properties = {
        "Reference": ref,
        "Value": value,
        "CPL_Rotation": str(rotation_label),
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
    # (pad_center_dx, pad_w, pad_h)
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


def _header_pads(nets: list[str], vertical: bool = False) -> tuple[list[dict[str, Any]], tuple[float, float, float, float]]:
    n = len(nets)
    pads = []
    for i, net in enumerate(nets):
        off = (i - (n - 1) / 2.0) * 2.54
        pads.append(
            {
                "num": str(i + 1),
                "type": "thru_hole",
                "shape": "rect" if i == 0 else "circle",
                "x": 0.0 if vertical else off,
                "y": off if vertical else 0.0,
                "w": 1.70,
                "h": 1.70,
                "drill": 1.00,
                "net": net,
            }
        )
    span = (n - 1) * 1.27 + 1.27
    cy = (-1.35, -span, 1.35, span) if vertical else (-span, -1.35, span, 1.35)
    return pads, cy


def _tact_sw_pads(net_a: str, net_b: str) -> tuple[list[dict[str, Any]], tuple[float, float, float, float], tuple[float, float, float, float]]:
    # TS-1187A-B-A-B (5.1x5.1 mm SMD-4P): left/right pairs internally bridged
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
    # Standard SOT-23: Pin 1 (-0.95, +1.05), Pin 2 (+0.95, +1.05), Pin 3 (0.0, -1.05)
    pads = [
        {"num": "1", "x": -0.95, "y": 1.05, "w": 0.85, "h": 0.80, "net": n1},
        {"num": "2", "x": 0.95, "y": 1.05, "w": 0.85, "h": 0.80, "net": n2},
        {"num": "3", "x": 0.0, "y": -1.05, "w": 0.85, "h": 0.80, "net": n3},
    ]
    cy = (-1.60, -1.60, 1.60, 1.60)
    sr = (-1.45, -0.60, 1.45, 0.60)
    return pads, cy, sr


def build_board() -> Board:
    board = Board.create_new()
    board.version = "20231120"
    board.generator = "stm32_auto_watering_hw_pcb"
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
        "VBUS_IN",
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

    # 1. Four M3 NPTH corner mounting holes (3.2 mm drill)
    for idx, (hx, hy) in enumerate(MOUNTING_HOLES_MM, start=1):
        board.footprints.append(
            _make_footprint(
                f"H{idx}",
                "MountHole_M3_3.2mm",
                "MountingHole_3.2mm_M3_NPTH",
                hx,
                hy,
                [{"num": "1", "type": "np_thru_hole", "shape": "circle", "x": 0.0, "y": 0.0, "w": M3_DRILL_MM, "h": M3_DRILL_MM, "drill": M3_DRILL_MM}],
                net_map,
                (-2.2, -2.2, 2.2, 2.2),
                silk_rect=(-2.0, -2.0, 2.0, 2.0),
            )
        )

    # 2. Zone A — Left Power Entry & 3.3V LDO Regulation
    # J_USB: USB-C 5V power receptacle (left edge, clean >= 0.8mm spaced pads for GND/VBUS_IN/CC1/CC2 + 4 shield PTH)
    j_usb_pads = [
        {"num": "A1", "x": 2.4, "y": -3.2, "w": 1.6, "h": 0.9, "net": "GND"},
        {"num": "A4", "x": 2.4, "y": -1.6, "w": 1.6, "h": 1.1, "net": "VBUS_IN"},
        {"num": "A5", "x": 2.4, "y": -0.45, "w": 1.4, "h": 0.55, "net": "CC1"},
        {"num": "B5", "x": 2.4, "y": 0.45, "w": 1.4, "h": 0.55, "net": "CC2"},
        {"num": "B4", "x": 2.4, "y": 1.6, "w": 1.6, "h": 1.1, "net": "VBUS_IN"},
        {"num": "B1", "x": 2.4, "y": 3.2, "w": 1.6, "h": 0.9, "net": "GND"},
        {"num": "S1", "type": "thru_hole", "shape": "circle", "x": -1.4, "y": -4.6, "w": 1.5, "h": 1.5, "drill": 0.9, "net": "GND"},
        {"num": "S2", "type": "thru_hole", "shape": "circle", "x": 1.9, "y": -4.6, "w": 1.5, "h": 1.5, "drill": 0.9, "net": "GND"},
        {"num": "S3", "type": "thru_hole", "shape": "circle", "x": -1.4, "y": 4.6, "w": 1.5, "h": 1.5, "drill": 0.9, "net": "GND"},
        {"num": "S4", "type": "thru_hole", "shape": "circle", "x": 1.9, "y": 4.6, "w": 1.5, "h": 1.5, "drill": 0.9, "net": "GND"},
    ]
    board.footprints.append(
        _make_footprint("J_USB", "TYPE-C-31-M-12", "USB_C_Power_Receptacle", 4.6, 22.8, j_usb_pads, net_map, (-2.8, -5.5, 3.4, 5.5), silk_rect=(-2.6, -4.0, 2.0, 4.0))
    )
    p, cy, sr = _two_pad("0603", "CC1", "GND")
    board.footprints.append(_make_footprint("R_CC1", "5.1k", "R_0603", 10.6, 21.8, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "CC2", "GND")
    board.footprints.append(_make_footprint("R_CC2", "5.1k", "R_0603", 10.6, 24.4, p, net_map, cy, silk_rect=sr))

    # J_PWR_5V: 2-pin 5V aux input header (left-lower)
    p, cy = _header_pads(["VBUS_IN", "GND"], vertical=True)
    board.footprints.append(_make_footprint("J_PWR_5V", "HDR_1x02_2.54", "PinHeader_1x02_P2.54mm", 4.8, 34.0, p, net_map, cy))

    # F1 (1.5A PTC 1206), D_TVS (SMBJ5.0A SMB), C_BULK1/2 (1206), C_BULK_HF (0603)
    p, cy, sr = _two_pad("1206", "VBUS_IN", "5V_RAIL")
    board.footprints.append(_make_footprint("F1", "PTC_1.5A_1206", "F_1206", 10.8, 31.2, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("smb", "5V_RAIL", "GND")
    board.footprints.append(_make_footprint("D_TVS", "SMBJ5.0A", "DO-214AA_SMB", 11.4, 36.6, p, net_map, cy, silk_rect=sr, pin1_dot=(-1.0, -0.7)))
    p, cy, sr = _two_pad("1206", "5V_RAIL", "GND", vertical=True)
    board.footprints.append(_make_footprint("C_BULK1", "22uF", "C_1206", 17.5, 34.8, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("1206", "5V_RAIL", "GND", vertical=True)
    board.footprints.append(_make_footprint("C_BULK2", "22uF", "C_1206", 20.6, 34.8, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "5V_RAIL", "GND", vertical=True)
    board.footprints.append(_make_footprint("C_BULK_HF", "100nF", "C_0603", 17.5, 39.8, p, net_map, cy, silk_rect=sr))

    # U2 = AMS1117-3.3 (SOT-223): Pin1=GND, Pin2=3V3, Pin3=5V_RAIL, Pin4(tab)=3V3
    u2_pads = [
        {"num": "1", "x": -2.30, "y": 2.85, "w": 0.95, "h": 1.65, "net": "GND"},
        {"num": "2", "x": 0.0, "y": 2.85, "w": 0.95, "h": 1.65, "net": "3V3"},
        {"num": "3", "x": 2.30, "y": 2.85, "w": 0.95, "h": 1.65, "net": "5V_RAIL"},
        {"num": "4", "x": 0.0, "y": -2.85, "w": 3.20, "h": 1.65, "net": "3V3"},
    ]
    board.footprints.append(
        _make_footprint("U2", "AMS1117-3.3", "SOT-223", 17.4, 21.8, u2_pads, net_map, (-3.4, -3.9, 3.4, 3.9), silk_rect=(-3.3, -1.7, 3.3, 1.7), pin1_dot=(-2.8, 1.3))
    )
    p, cy, sr = _two_pad("0805", "5V_RAIL", "GND", vertical=False)
    board.footprints.append(_make_footprint("C_IN", "10uF", "C_0805", 17.4, 27.6, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "5V_RAIL", "GND", vertical=False)
    board.footprints.append(_make_footprint("C_IN_HF", "100nF", "C_0603", 17.4, 30.2, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0805", "3V3", "GND", vertical=False)
    board.footprints.append(_make_footprint("C_OUT", "10uF", "C_0805", 22.8, 17.2, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "3V3", "GND", vertical=False)
    board.footprints.append(_make_footprint("C_OUT_HF", "100nF", "C_0603", 22.8, 19.6, p, net_map, cy, silk_rect=sr))

    # Power LED (always-on 3V3 indicator)
    p, cy, sr = _two_pad("0603", "3V3", "LED_PWR_A")
    board.footprints.append(_make_footprint("R_LED_PWR", "1k", "R_0603", 10.6, 15.8, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0805", "LED_PWR_A", "GND")
    board.footprints.append(_make_footprint("LED_PWR", "LED_GREEN", "LED_0805", 14.5, 15.8, p, net_map, cy, silk_rect=sr))

    # 3. Zone B — Top-Left Analog Soil Moisture Front-End (far from pump!)
    p, cy = _header_pads(["3V3", "SOIL_RAW", "GND"], vertical=False)
    board.footprints.append(_make_footprint("J_SOIL", "HDR_1x03_SOIL", "PinHeader_1x03_P2.54mm", 13.0, 4.8, p, net_map, cy))
    p, cy, sr = _two_pad("0603", "SOIL_RAW", "SOIL_ADC")
    board.footprints.append(_make_footprint("R_ADC", "1k", "R_0603", 13.0, 9.6, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "SOIL_ADC", "GND")
    board.footprints.append(_make_footprint("C_ADC", "100nF", "C_0603", 17.0, 9.6, p, net_map, cy, silk_rect=sr))
    # BAT54S: Pin 1=A1(GND), Pin 2=K2(3V3), Pin 3=Common(SOIL_ADC)
    p, cy, sr = _sot23_pads("GND", "3V3", "SOIL_ADC")
    board.footprints.append(_make_footprint("D_CLAMP", "BAT54S", "SOT-23", 17.0, 12.8, p, net_map, cy, silk_rect=sr, pin1_dot=(-1.2, 0.8)))

    # VDDA analog supply filter (FB1 + 1uF + 100nF)
    p, cy, sr = _two_pad("0603", "3V3", "3V3_A")
    board.footprints.append(_make_footprint("FB1", "BLM18PG121SN1D", "FB_0603", 23.0, 11.4, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "3V3_A", "GND")
    board.footprints.append(_make_footprint("C_VDDA", "1uF", "C_0603", 26.8, 11.4, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "3V3_A", "GND")
    board.footprints.append(_make_footprint("C_VDDA_HF", "100nF", "C_0603", 26.8, 13.8, p, net_map, cy, silk_rect=sr))

    # 4. Zone C — Center MCU (STM32F103C8T6 LQFP-48 @ (34.5, 24.5))
    mcu_x, mcu_y = 34.5, 24.5
    mcu_pads: list[dict[str, Any]] = []
    # Left (1..12 top->bot), Bottom (13..24 left->right), Right (25..36 bot->top), Top (37..48 right->left)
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
            "U1",
            "STM32F103C8T6",
            "LQFP-48_7x7mm_P0.5mm",
            mcu_x,
            mcu_y,
            mcu_pads,
            net_map,
            (-5.10, -5.10, 5.10, 5.10),
            silk_rect=(-3.40, -3.40, 3.40, 3.40),
            pin1_dot=(-2.80, -2.80),
        )
    )

    # Crystal Y1 (SMD5032-2P) + load caps C_HSE1/C_HSE2 right beside PD0/PD1
    y1_pads = [
        {"num": "1", "x": 0.0, "y": -1.85, "w": 2.40, "h": 1.30, "net": "OSC_IN"},
        {"num": "2", "x": 0.0, "y": 1.85, "w": 2.40, "h": 1.30, "net": "OSC_OUT"},
    ]
    board.footprints.append(
        _make_footprint("Y1", "8MHz", "SMD5032-2P", 26.2, 24.4, y1_pads, net_map, (-1.75, -2.75, 1.75, 2.75), silk_rect=(-1.60, -1.00, 1.60, 1.00), rotation_label=90.0)
    )
    p, cy, sr = _two_pad("0603", "OSC_IN", "GND")
    board.footprints.append(_make_footprint("C_HSE1", "20pF", "C_0603", 26.4, 20.1, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "OSC_OUT", "GND")
    board.footprints.append(_make_footprint("C_HSE2", "20pF", "C_0603", 26.4, 28.6, p, net_map, cy, silk_rect=sr))

    # NRST pull-up, filter cap, and reset button
    p, cy, sr = _two_pad("0603", "3V3", "NRST")
    board.footprints.append(_make_footprint("R_RST", "10k", "R_0603", 26.4, 31.2, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "NRST", "GND")
    board.footprints.append(_make_footprint("C_RST", "100nF", "C_0603", 26.4, 33.6, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _tact_sw_pads("NRST", "GND")
    board.footprints.append(_make_footprint("SW_RST", "TS-1187A-B-A-B", "SW-SMD-4P", 22.8, 43.2, p, net_map, cy, silk_rect=sr))

    # MCU VDD decoupling caps (100nF right next to each VDD pin) + BOOT0/BOOT1 pull-downs
    p, cy, sr = _two_pad("0603", "3V3", "GND")
    board.footprints.append(_make_footprint("C_VDD1", "100nF", "C_0603", 39.2, 31.8, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "3V3", "GND")
    board.footprints.append(_make_footprint("C_VDD2", "100nF", "C_0603", 42.0, 21.6, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "3V3", "GND")
    board.footprints.append(_make_footprint("C_VDD3", "100nF", "C_0603", 31.4, 17.6, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "BOOT0", "GND")
    board.footprints.append(_make_footprint("R_BOOT0", "10k", "R_0603", 35.6, 17.6, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "BOOT1", "GND")
    board.footprints.append(_make_footprint("R_BOOT1", "10k", "R_0603", 34.5, 31.8, p, net_map, cy, silk_rect=sr))

    # 5. Zone D — Top Edge: OLED I2C, SWD Debug, UART Telemetry
    p, cy = _header_pads(["GND", "3V3", "OLED_SCL", "OLED_SDA"], vertical=False)
    board.footprints.append(_make_footprint("J_OLED", "HDR_1x04_OLED", "PinHeader_1x04_P2.54mm", 34.0, 4.8, p, net_map, cy))
    p, cy, sr = _two_pad("0603", "3V3", "OLED_SCL")
    board.footprints.append(_make_footprint("R_SCL", "4.7k", "R_0603", 33.0, 10.2, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "3V3", "OLED_SDA")
    board.footprints.append(_make_footprint("R_SDA", "4.7k", "R_0603", 37.2, 10.2, p, net_map, cy, silk_rect=sr))

    p, cy = _header_pads(["3V3", "SWDIO", "SWCLK", "GND"], vertical=False)
    board.footprints.append(_make_footprint("J_SWD", "HDR_1x04_SWD", "PinHeader_1x04_P2.54mm", 51.0, 4.8, p, net_map, cy))

    p, cy = _header_pads(["UART_TX", "UART_RX", "GND"], vertical=True)
    board.footprints.append(_make_footprint("J_UART", "HDR_1x03_UART", "PinHeader_1x03_P2.54mm", 65.2, 14.0, p, net_map, cy))

    # 6. Zone E — Status LEDs + 4 User Tactile Switches
    p, cy, sr = _two_pad("0603", "3V3", "LED_RUN_A")
    board.footprints.append(_make_footprint("R_LED_RUN", "1k", "R_0603", 43.0, 11.4, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0805", "LED_RUN_A", "LED_RUN")
    board.footprints.append(_make_footprint("LED_RUN", "LED_GREEN", "LED_0805", 47.0, 11.4, p, net_map, cy, silk_rect=sr))

    p, cy, sr = _two_pad("0603", "3V3", "LED_AUTO_A")
    board.footprints.append(_make_footprint("R_LED_AUTO", "1k", "R_0603", 43.0, 14.4, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0805", "LED_AUTO_A", "LED_AUTO")
    board.footprints.append(_make_footprint("LED_AUTO", "LED_GREEN", "LED_0805", 47.0, 14.4, p, net_map, cy, silk_rect=sr))

    p, cy, sr = _two_pad("0603", "3V3", "LED_DRY_A")
    board.footprints.append(_make_footprint("R_LED_DRY", "1k", "R_0603", 52.8, 12.8, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "LED_DRY_A", "LED_DRY")
    board.footprints.append(_make_footprint("LED_DRY", "LED_RED", "LED_0603", 56.6, 12.8, p, net_map, cy, silk_rect=sr))

    # 4 user keys (2x2 array, generous clearance for RC debounce parts)
    key_specs = [
        ("SET", "KEY_SET", 52.2, 21.8, 46.5, 20.6, 46.5, 23.0),
        ("UP", "KEY_UP", 63.4, 21.8, 57.9, 20.6, 57.9, 23.0),
        ("DOWN", "KEY_DOWN", 52.2, 29.8, 46.5, 28.6, 46.5, 31.0),
        ("MANUAL", "KEY_MANUAL", 63.4, 29.8, 57.9, 28.6, 57.9, 31.0),
    ]
    for kname, knet, sx, sy, rx, ry, cx, c_y in key_specs:
        p, cy, sr = _tact_sw_pads(knet, "GND")
        board.footprints.append(_make_footprint(f"SW_{kname}", "TS-1187A-B-A-B", "SW-SMD-4P", sx, sy, p, net_map, cy, silk_rect=sr))
        p, cy, sr = _two_pad("0603", "3V3", knet)
        board.footprints.append(_make_footprint(f"R_KEY_{kname}", "10k", "R_0603", rx, ry, p, net_map, cy, silk_rect=sr))
        p, cy, sr = _two_pad("0603", knet, "GND")
        board.footprints.append(_make_footprint(f"C_KEY_{kname}", "100nF", "C_0603", cx, c_y, p, net_map, cy, silk_rect=sr))

    # 7. Zone F — Bottom: Active 5V Buzzer Driver + Bottom-Right Pump MOSFET & Terminal
    # Active 5V buzzer BZ1 (12 mm diameter round THT, pitch 7.6 mm)
    bz_pads = [
        {"num": "1", "type": "thru_hole", "shape": "rect", "x": -3.8, "y": 0.0, "w": 1.80, "h": 1.80, "drill": 1.00, "net": "5V_RAIL"},
        {"num": "2", "type": "thru_hole", "shape": "circle", "x": 3.8, "y": 0.0, "w": 1.80, "h": 1.80, "drill": 1.00, "net": "BZ_NEG"},
    ]
    board.footprints.append(
        _make_footprint("BZ1", "BUZZER_5V_ACT", "Buzzer_12x9.5mm_P7.6mm", 38.0, 42.2, bz_pads, net_map, (-6.2, -6.2, 6.2, 6.2), silk_rect=(-5.8, -5.8, 5.8, 5.8))
    )
    p, cy, sr = _two_pad("sma", "5V_RAIL", "BZ_NEG")
    board.footprints.append(_make_footprint("D_BZ", "SS14", "DO-214AC_SMA", 40.2, 34.4, p, net_map, cy, silk_rect=sr, pin1_dot=(-0.9, -0.6)))
    p, cy, sr = _sot23_pads("BZ_GATE", "GND", "BZ_NEG")
    board.footprints.append(_make_footprint("Q2", "AO3400A", "SOT-23", 29.8, 37.8, p, net_map, cy, silk_rect=sr, pin1_dot=(-1.2, 0.8)))
    p, cy, sr = _two_pad("0603", "BUZZER_CTRL", "BZ_GATE")
    board.footprints.append(_make_footprint("R_BZ_G", "100R", "R_0603", 25.8, 37.2, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "BZ_GATE", "GND")
    board.footprints.append(_make_footprint("R_BZ_PD", "10k", "R_0603", 25.8, 39.6, p, net_map, cy, silk_rect=sr))

    # Pump low-side driver Q1 + flyback SS34 + 100nF snubber + LED_PUMP + J_PUMP
    p, cy, sr = _two_pad("0603", "PUMP_CTRL", "PUMP_GATE")
    board.footprints.append(_make_footprint("R_GATE", "100R", "R_0603", 46.8, 37.6, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "PUMP_GATE", "GND")
    board.footprints.append(_make_footprint("R_GPD", "10k", "R_0603", 46.8, 40.2, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _sot23_pads("PUMP_GATE", "GND", "PUMP_NEG")
    board.footprints.append(_make_footprint("Q1", "AO3400A", "SOT-23", 50.8, 39.8, p, net_map, cy, silk_rect=sr, pin1_dot=(-1.2, 0.8)))
    p, cy, sr = _two_pad("sma", "5V_RAIL", "PUMP_NEG")
    board.footprints.append(_make_footprint("D_FLY", "SS34", "DO-214AC_SMA", 56.2, 37.4, p, net_map, cy, silk_rect=sr, pin1_dot=(-0.9, -0.6)))
    p, cy, sr = _two_pad("0603", "5V_RAIL", "PUMP_NEG")
    board.footprints.append(_make_footprint("C_SNUB", "100nF", "C_0603", 56.2, 41.2, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0603", "5V_RAIL", "LED_PUMP_A")
    board.footprints.append(_make_footprint("R_LED_PUMP", "1k", "R_0603", 49.0, 44.8, p, net_map, cy, silk_rect=sr))
    p, cy, sr = _two_pad("0805", "LED_PUMP_A", "PUMP_NEG")
    board.footprints.append(_make_footprint("LED_PUMP", "LED_YELLOW", "LED_0805", 53.0, 44.8, p, net_map, cy, silk_rect=sr))
    p, cy = _header_pads(["5V_RAIL", "PUMP_NEG"], vertical=True)
    board.footprints.append(_make_footprint("J_PUMP", "HDR_1x02_PUMP", "PinHeader_1x02_P2.54mm", 62.0, 39.2, p, net_map, cy))

    return board


def check_courtyard_overlaps(board: Board) -> list[str]:
    """Verify zero courtyard overlaps and all footprints inside board bounds."""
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
        if x0 < 0.0 or y0 < 0.0 or x1 > BOARD_W or y1 > BOARD_H:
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
                cutouts.append(ShpPoint(px, py).buffer(d / 2.0 + 0.55, resolution=32))
            elif pad.type == "thru_hole":
                pnet = pad.net.number if pad.net else 0
                if pnet != net_num:
                    r = max(float(pad.size.X), float(pad.size.Y)) / 2.0 + 0.25
                    cutouts.append(ShpPoint(px, py).buffer(r, resolution=24))
    for item in board.traceItems:
        if isinstance(item, Via) and int(item.net) != net_num:
            r = float(item.size) / 2.0 + 0.25
            cutouts.append(ShpPoint(float(item.position.X), float(item.position.Y)).buffer(r, resolution=24))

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


def _inject_inner_zones(board: Board, gnd_poly: Any, pwr_poly: Any) -> None:
    for layer, net_name, poly in [("In1.Cu", "GND", gnd_poly), ("In2.Cu", "3V3", pwr_poly)]:
        net_num = next((n.number for n in board.nets if n.name == net_name), 1)
        z = Zone()
        z.net = net_num
        z.netName = net_name
        z.layers = [layer]
        z.name = f"{net_name}_{layer.replace('.', '_')}"
        z.clearance = 0.25
        z.minThickness = 0.20
        z.connectPads = "yes"
        z.fillSettings = FillSettings(yes=True, mode="solid", thermalGap=0.30, thermalBridgeWidth=0.35)
        e = EDGE_PULLBACK_MM
        z.polygons = [
            ZonePolygon(coordinates=[Coordinate(X=e, Y=e), Coordinate(X=BOARD_W - e, Y=e), Coordinate(X=BOARD_W - e, Y=BOARD_H - e), Coordinate(X=e, Y=BOARD_H - e)])
        ]
        geoms = list(poly.geoms) if poly.geom_type == "MultiPolygon" else [poly]
        for gp in geoms:
            if gp.area < 0.1:
                continue
            z.filledPolygons.append(ZonePolygon(coordinates=[Coordinate(X=round(x, 4), Y=round(y, 4)) for x, y in gp.exterior.coords]))
        board.zones.append(z)


def _k2g_y(y_kicad: float) -> float:
    return BOARD_H - y_kicad


def export_gerbers(board: Board, gnd_poly: Any, pwr_poly: Any, gerber_dir: Path) -> list[str]:
    gerber_dir.mkdir(parents=True, exist_ok=True)
    for old in gerber_dir.iterdir():
        if old.is_file():
            old.unlink()

    layer_objs: dict[str, list[Any]] = {
        "F_Cu": [], "In1_Cu": [], "In2_Cu": [], "B_Cu": [],
        "F_Mask": [], "B_Mask": [], "F_Paste": [], "B_Paste": [],
        "F_SilkS": [], "B_SilkS": [], "Edge_Cuts": [],
    }
    pth_objs: list[Flash] = []
    npth_objs: list[Flash] = []

    # Outline
    edge_ap = CircleAperture(0.10, unit=MM)
    corners = [(0.0, 0.0), (BOARD_W, 0.0), (BOARD_W, BOARD_H), (0.0, BOARD_H)]
    for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1]):
        layer_objs["Edge_Cuts"].append(Line(x1, y1, x2, y2, aperture=edge_ap, unit=MM))

    # Inner planes: In1.Cu = GND, In2.Cu = 3V3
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

    # Pads, mask, paste, drills, silkscreen candidates
    silk_ap = CircleAperture(0.14, unit=MM)
    mask_openings: list[Any] = []
    silk_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    silk_dots: list[tuple[float, float]] = []

    for fp in board.footprints:
        fx, fy = float(fp.position.X), float(fp.position.Y)
        for gi in fp.graphicItems:
            if isinstance(gi, FpRect) and gi.layer == "F.SilkS":
                x1, y1 = fx + float(gi.start.X), _k2g_y(fy + float(gi.start.Y))
                x2, y2 = fx + float(gi.end.X), _k2g_y(fy + float(gi.end.Y))
                pts = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
                for a, b in zip(pts, pts[1:] + pts[:1]):
                    silk_segs.append((a, b))
            elif isinstance(gi, FpCircle) and gi.layer == "F.SilkS":
                silk_dots.append((fx + float(gi.center.X), _k2g_y(fy + float(gi.center.Y))))

        for pad in fp.pads:
            px, py = fx + float(pad.position.X), _k2g_y(fy + float(pad.position.Y))
            pw, ph = float(pad.size.X), float(pad.size.Y)
            if pad.type == "np_thru_hole":
                d = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else M3_DRILL_MM
                npth_objs.append(Flash(px, py, ExcellonTool(d, plated=False, unit=MM), unit=MM))
                mask_openings.append(ShpPoint(px, py).buffer(d / 2.0 + 0.30))
                continue

            if pad.shape == "circle":
                ap_cu = CircleAperture(pw, unit=MM)
                ap_mask = CircleAperture(pw + 0.10, unit=MM)
                mask_openings.append(ShpPoint(px, py).buffer((pw + 0.10) / 2.0 + 0.22))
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
                    layer_objs["In1_Cu"].append(Flash(px, py, ap_cu, unit=MM))
                if pad.net and pad.net.name == "3V3":
                    layer_objs["In2_Cu"].append(Flash(px, py, ap_cu, unit=MM))
                d = float(pad.drill.diameter) if pad.drill and pad.drill.diameter else 1.0
                pth_objs.append(Flash(px, py, ExcellonTool(d, plated=True, unit=MM), unit=MM))
            else:
                layer_objs["F_Cu"].append(Flash(px, py, ap_cu, unit=MM))
                layer_objs["F_Mask"].append(Flash(px, py, ap_mask, unit=MM))
                layer_objs["F_Paste"].append(Flash(px, py, ap_cu, unit=MM))

    # Strictly clip silkscreen away from solder mask openings (0 silk-to-mask overlap)
    mask_guard = unary_union(mask_openings) if mask_openings else None
    for a, b in silk_segs:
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
    dot_ap = CircleAperture(0.32, unit=MM)
    for dx, dy in silk_dots:
        if mask_guard is None or not mask_guard.intersects(ShpPoint(dx, dy).buffer(0.20)):
            layer_objs["F_SilkS"].append(Flash(dx, dy, dot_ap, unit=MM))

    # Traces and vias
    net_num_by_name = {n.name: n.number for n in board.nets}
    gnd_num = net_num_by_name.get("GND", 1)
    v33_num = net_num_by_name.get("3V3", 4)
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
    """Run independent electrical connectivity (LVS), clearance, annular ring, edge, and trace-width checks."""
    net_by_num = {n.number: n.name for n in board.nets if n.name}
    pads_by_net: dict[str, list[tuple[str, float, float, str, float, float, str]]] = defaultdict(list)
    all_pads: list[tuple[str, str, float, float, float, float, str, str]] = []
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        fx, fy = float(fp.position.X), float(fp.position.Y)
        for p in fp.pads:
            px, py = fx + float(p.position.X), fy + float(p.position.Y)
            if p.type == "np_thru_hole":
                continue
            nname = p.net.name if p.net else ""
            all_pads.append((f"{ref}.{p.number}", nname, px, py, float(p.size.X), float(p.size.Y), p.type, p.shape))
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
            ann = (float(it.size) - float(it.drill)) / 2.0
            min_annular = min(min_annular, ann)
            vx, vy, vr = float(it.position.X), float(it.position.Y), float(it.size) / 2.0
            min_edge = min(min_edge, vx - vr, vy - vr, BOARD_W - vx - vr, BOARD_H - vy - vr)
        elif isinstance(it, Segment):
            nname = net_by_num.get(int(it.net), "")
            segs_by_net[nname].append(it)
            trace_widths_by_net[nname].append(float(it.width))
            hw = float(it.width) / 2.0
            for x, y in [(float(it.start.X), float(it.start.Y)), (float(it.end.X), float(it.end.Y))]:
                min_edge = min(min_edge, x - hw, y - hw, BOARD_W - x - hw, BOARD_H - y - hw)

    def _pad_geom(px: float, py: float, pw: float, ph: float, pshape: str) -> Any:
        if pshape == "circle":
            return ShpPoint(px, py).buffer(pw / 2.0, resolution=32)
        return ShpPolygon([(px - pw / 2, py - ph / 2), (px + pw / 2, py - ph / 2), (px + pw / 2, py + ph / 2), (px - pw / 2, py + ph / 2)])

    open_nets: list[str] = []
    for nname, plist in sorted(pads_by_net.items()):
        if len(plist) < 2:
            continue
        nodes: list[tuple[str, Any]] = [("pad", p) for p in plist]
        nodes += [("seg", s) for s in segs_by_net[nname]]
        nodes += [("via", v) for v in vias_by_net[nname]]
        adj: dict[int, list[int]] = defaultdict(list)

        def geom_layer_and_shape(node: tuple[str, Any]) -> tuple[set[str], Any]:
            kind, obj = node
            if kind == "pad":
                _, px, py, ptype, pw, ph, pshape = obj
                layers = {"F.Cu", "In1.Cu", "In2.Cu", "B.Cu"} if ptype == "thru_hole" else {"F.Cu"}
                return layers, _pad_geom(px, py, pw, ph, pshape)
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
        # Plane bridges: all GND PTH pads/vias connect via In1.Cu; all 3V3 PTH pads/vias connect via In2.Cu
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
        pad_indices = range(len(plist))
        if not all(i in visited for i in pad_indices):
            open_nets.append(nname)

    # Inter-net clearance check on F.Cu & B.Cu (exact pad shapes: circle vs rect)
    min_clr = 999.0
    clr_violations: list[str] = []
    cu_items: list[tuple[str, str, str, Any]] = []  # (layer, net, label, geom)
    for label, nname, px, py, pw, ph, ptype, pshape in all_pads:
        if not nname:
            continue
        poly = _pad_geom(px, py, pw, ph, pshape)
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
        "trace_width_5v_rail_min_max_mm": [
            round(min(trace_widths_by_net.get("5V_RAIL", [0.0])), 3),
            round(max(trace_widths_by_net.get("5V_RAIL", [0.0])), 3),
        ],
        "trace_width_pump_neg_min_max_mm": [
            round(min(trace_widths_by_net.get("PUMP_NEG", [0.0])), 3),
            round(max(trace_widths_by_net.get("PUMP_NEG", [0.0])), 3),
        ],
        "trace_width_3v3_min_max_mm": [
            round(min(trace_widths_by_net.get("3V3", [0.0])), 3),
            round(max(trace_widths_by_net.get("3V3", [0.0])), 3),
        ],
        "segment_count": sum(len(v) for v in segs_by_net.values()),
        "via_count": sum(len(v) for v in vias_by_net.values()),
    }


def write_cpl_csv(board: Board, out_path: Path) -> int:
    """Write JLCPCB Pick-and-Place CPL CSV strictly derived from placed kiutils footprint coordinates."""
    skip_refs = {"H1", "H2", "H3", "H4"}
    rows = 0
    with out_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Val", "Package", "Mid X", "Mid Y", "Rotation", "Layer"])
        for fp in board.footprints:
            ref = fp.properties.get("Reference", "")
            if ref in skip_refs:
                continue
            val = fp.properties.get("Value", "")
            rot = fp.properties.get("CPL_Rotation", "0")
            # KiCad Y-down -> JLCPCB bottom-left origin Y-up
            mx = f"{float(fp.position.X):.3f}mm"
            my = f"{BOARD_H - float(fp.position.Y):.3f}mm"
            w.writerow([ref, val, fp.entryName, mx, my, rot, "Top"])
            rows += 1
    return rows


def export_netlist_json(board: Board, out_path: Path) -> dict[str, Any]:
    """Export authoritative complete pin-to-net map, including all 48 STM32F103C8T6 pins."""
    nets_to_pins: dict[str, list[str]] = defaultdict(list)
    components: dict[str, dict[str, Any]] = {}
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        val = fp.properties.get("Value", "")
        pins_map: dict[str, str | None] = {}
        for pad in fp.pads:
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

    stm32_pins = [
        {"pin": pin, "stm32_signal": sig, "net": net, "function": desc}
        for pin, sig, net, desc in STM32_PINOUT
    ]
    payload = {
        "project": "基于 STM32 的盆栽自动浇水系统设计",
        "mcu": "STM32F103C8T6",
        "package": "LQFP-48",
        "stm32_48pin_map": stm32_pins,
        "key_pin_summary": {
            "LED_RUN": "PC13 (Pin 2, active-low)",
            "SOIL_ADC": "PA0 / ADC1_IN0 (Pin 10)",
            "PUMP_CTRL": "PA1 (Pin 11, active-high -> Q1 AO3400A)",
            "BUZZER_CTRL": "PB0 (Pin 18, active-high -> Q2 AO3400A)",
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


def generate_kicad_sch(board: Board, out_path: Path) -> Path:
    """Emit a valid, balanced KiCad 8 S-expression schematic (.kicad_sch) listing all blocks & nets."""
    def _u() -> str:
        return str(uuid.uuid4())

    lines: list[str] = [
        '(kicad_sch (version 20231120) (generator "stm32_auto_watering_hw_pcb")',
        f'  (uuid "{_u()}")',
        '  (paper "A3")',
        '  (title_block',
        '    (title "STM32 Potted Plant Auto Watering System")',
        '    (date "2027-01-01")',
        '    (rev "v1.0")',
        '    (company "Changchun University of Science and Technology")',
        '    (comment 1 "Advisor: Prof. Liu Ying")',
        '    (comment 2 "MCU: STM32F103C8T6 LQFP-48 | 4L JLC04161H-7628 70x50mm")',
        '  )',
        '  (lib_symbols',
        '    (symbol "Device:Component_Generic" (in_bom yes) (on_board yes)',
        '      (property "Reference" "U" (at 0 2.54 0) (effects (font (size 1.27 1.27))))',
        '      (property "Value" "VAL" (at 0 -2.54 0) (effects (font (size 1.27 1.27))))',
        '      (symbol "Component_Generic_0_1"',
        '        (rectangle (start -3.81 1.905) (end 3.81 -1.905) (stroke (width 0.254) (type default)) (fill (type background)))',
        '      )',
        '    )',
        '  )',
    ]

    # Place every electrical component organized into a neat grid with labels for all connected nets
    col_x0, row_y0 = 25.4, 30.48
    dx, dy = 40.64, 20.32
    cols = 9
    idx = 0
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "?")
        if ref.startswith("H"):
            continue
        val = fp.properties.get("Value", "")
        r, c = divmod(idx, cols)
        sx = col_x0 + c * dx
        sy = row_y0 + r * dy
        nets_str = ", ".join(sorted({p.net.name for p in fp.pads if p.net and p.net.name}))
        lines.extend([
            f'  (symbol (lib_id "Device:Component_Generic") (at {sx:.2f} {sy:.2f} 0) (unit 1)',
            '    (in_bom yes) (on_board yes)',
            f'    (uuid "{_u()}")',
            f'    (property "Reference" "{ref}" (at {sx:.2f} {sy - 3.2:.2f} 0) (effects (font (size 1.27 1.27))))',
            f'    (property "Value" "{val}" (at {sx:.2f} {sy + 3.2:.2f} 0) (effects (font (size 1.10 1.10))))',
            f'    (property "Footprint" "stm32_watering:{fp.entryName}" (at {sx:.2f} {sy:.2f} 0) (effects (font (size 1.0 1.0)) hide))',
            '  )',
            f'  (text "{nets_str}" (at {sx:.2f} {sy + 5.6:.2f} 0) (effects (font (size 0.9 0.9))))',
        ])
        idx += 1

    # Add explicit global labels for key MCU interface nets
    key_nets = [
        "5V_RAIL", "3V3", "3V3_A", "GND", "SOIL_ADC", "PUMP_CTRL", "PUMP_NEG",
        "BUZZER_CTRL", "LED_RUN", "LED_DRY", "LED_AUTO", "KEY_SET", "KEY_UP",
        "KEY_DOWN", "KEY_MANUAL", "OLED_SCL", "OLED_SDA", "UART_TX", "UART_RX",
        "SWDIO", "SWCLK", "NRST", "OSC_IN", "OSC_OUT",
    ]
    for k, net in enumerate(key_nets):
        lx = 25.4 + (k % 8) * 42.0
        ly = 215.0 + (k // 8) * 10.0
        lines.append(
            f'  (global_label "{net}" (shape bidirectional) (at {lx:.2f} {ly:.2f} 0) '
            f'(effects (font (size 1.2 1.2))) (uuid "{_u()}"))'
        )

    lines.append(")")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def generate_schematic_svg_png(svg_path: Path, png_path: Path) -> None:
    """Render clean full-system engineering schematic via schemdraw (SVG + high-res PNG, zero overlaps)."""
    def _frame(d: schemdraw.Drawing, x0: float, y0: float, x1: float, y1: float, title: str) -> None:
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        for p1, p2 in zip(pts, pts[1:] + pts[:1]):
            d += elm.Line().at(p1).to(p2).color("#64748b").linewidth(1.0).linestyle("--")
        d += elm.Label().at(((x0 + x1) / 2.0, y1 - 0.55)).label(title, fontsize=9.2, color="#1e3a8a", halign="center")

    d = schemdraw.Drawing(show=False)
    d.config(unit=1.6, fontsize=6.8, lw=1.3)

    # Outer title banner (clear above all frames)
    d += elm.Label().at((24.6, 20.2)).label(
        "STM32F103C8T6 Automatic Potted-Plant Watering System — Full Circuit Schematic (Rev 1.0)\n"
        "Board: 70.0 × 50.0 mm, 4-Layer JLC04161H-7628  |  CUST Graduation Design (Advisor: Assoc. Prof. Liu Ying)",
        fontsize=11.0, halign="center", color="#0f172a",
    )

    # ===== [1] Power Input, Protection + 3.3V LDO (Col 1 Top) =====
    _frame(d, 0.0, 8.2, 16.2, 18.4, "[1] Power Input, Protection + 3.3V LDO + VDDA Filter")
    j_usb = elm.Ic(
        pins=[
            elm.IcPin(name="VBUS", side="right", pin="A4/B4"),
            elm.IcPin(name="CC1", side="right", pin="A5"),
            elm.IcPin(name="CC2", side="right", pin="B5"),
            elm.IcPin(name="GND", side="bot", pin="A1/B1"),
        ],
        pinspacing=1.0, edgepadW=1.0, edgepadH=0.55, label="J_USB\nUSB-C",
    ).at((0.6, 13.0)).right()
    d += j_usb
    d += elm.Ground().at(j_usb.GND)
    d += elm.Line().right(0.6).at(j_usb.CC1)
    d += (rc1 := elm.Resistor().down(1.4).label("R_CC1\n5.1k", loc="bot", fontsize=5.8, ofst=0.18))
    d += elm.Ground().at(rc1.end)
    d += elm.Line().right(1.55).at(j_usb.CC2)
    d += (rc2 := elm.Resistor().down(1.0).label("R_CC2\n5.1k", loc="bot", fontsize=5.8, ofst=0.18))
    d += elm.Ground().at(rc2.end)

    d += elm.Line().right(0.45).at(j_usb.VBUS)
    d += elm.Fuse().right(1.55).label("F1\n1.5A PTC", loc="top", fontsize=6.0, ofst=0.18)
    d += elm.Line().right(0.4).dot()
    d.push()
    d += (tvs := elm.Zener().down(1.55).reverse().label("D_TVS\nSMBJ5.0A", loc="bot", fontsize=5.7, ofst=0.18))
    d += elm.Ground().at(tvs.end)
    d.pop()
    d += elm.Line().right(1.25).label("5V_RAIL", loc="top", fontsize=6.3, ofst=0.15)
    d.push()
    d += (cb := elm.Capacitor().down(1.55).label("C_BULK\n2×22uF", loc="bot", fontsize=5.3, ofst=0.22))
    d += elm.Ground().at(cb.end)
    d.pop()
    d += elm.Line().right(1.25)
    u2 = elm.Ic(
        pins=[
            elm.IcPin(name="IN", side="left", pin="3"),
            elm.IcPin(name="G", side="bot", pin="1"),
            elm.IcPin(name="OUT", side="right", pin="2,4"),
        ],
        pinspacing=1.0, edgepadW=0.95, edgepadH=0.55, label="U2\n1117\n3.3V",
    ).anchor("IN").right()
    d += u2
    d += elm.Ground().at(u2.G)
    d += elm.Line().right(0.95).at(u2.OUT).label("3V3", loc="top", fontsize=6.3, ofst=0.15)
    d.push()
    d += (co := elm.Capacitor().down(1.55).label("C_OUT\n10u+100n", loc="top", fontsize=5.2, ofst=0.25))
    d += elm.Ground().at(co.end)
    d.pop()
    d += elm.Inductor().right(1.3).label("FB1\n120Ω", loc="top", fontsize=5.9, ofst=0.16)
    d += elm.Line().right(0.55).label("3V3_A", loc="top", fontsize=6.1, ofst=0.15)
    d += (cv := elm.Capacitor().down(1.55).label("1u+100n", loc="bot", fontsize=5.2, ofst=0.22))
    d += elm.Ground().at(cv.end)
    d += elm.Label().at((8.1, 9.2)).label(
        "Aux Input: J_PWR_5V (1=VBUS_IN, 2=GND)  |  C_IN: 10uF+100nF  |  C_BULK_HF: 100nF\n"
        "Power LED: 3V3 → R_LED_PWR (1k) → LED_PWR (Green) → GND",
        fontsize=6.2, halign="center", color="#334155",
    )

    # ===== [2] Soil ADC Front-End (Col 1 Middle) =====
    _frame(d, 0.0, -0.3, 16.2, 7.2, "[2] Capacitive Soil Moisture ADC Front-End")
    j_soil = elm.Ic(
        pins=[
            elm.IcPin(name="3V3", side="right", pin="1"),
            elm.IcPin(name="RAW", side="right", pin="2"),
            elm.IcPin(name="GND", side="right", pin="3"),
        ],
        pinspacing=1.0, edgepadW=1.0, edgepadH=0.5, label="J_SOIL\n3-Pin",
    ).at((1.2, 2.3)).right()
    d += j_soil
    d += elm.Line().right(1.0).at(j_soil.absanchors["3V3"]).label("3V3", loc="right", fontsize=6.2)
    d += elm.Line().right(0.6).at(j_soil.GND)
    d += elm.Ground().down()
    d += elm.Resistor().right(2.3).at(j_soil.RAW).label("R_ADC\n1 kΩ ±1%", loc="top", fontsize=6.2, ofst=0.18)
    d.push()
    d += (cadc := elm.Capacitor().down(1.35).label("C_ADC\n100 nF ±10%", loc="bot", fontsize=5.7, ofst=0.18))
    d += elm.Ground().at(cadc.end)
    d.pop()
    d += elm.Line().right(2.3).label("SOIL_ADC", loc="top", fontsize=6.3, ofst=0.15)
    d += elm.Dot()
    d.push()
    d += (dc_up := elm.Schottky().up(1.35).label("BAT54S (D2)", loc="top", fontsize=5.7, ofst=0.18))
    d += elm.Vdd().at(dc_up.end).label("3V3", fontsize=6.0)
    d.pop()
    d.push()
    d += (dc_dn := elm.Schottky().down(1.35).reverse().label("BAT54S (D1)", loc="bot", fontsize=5.7, ofst=0.18))
    d += elm.Ground().at(dc_dn.end)
    d.pop()
    d += elm.Line().right(1.6).label("→ PA0\n(Pin 10)", loc="right", fontsize=6.3)
    d += elm.Label().at((8.1, 0.35)).label(
        "Anti-aliasing fc = 1591.5 Hz  |  D_CLAMP = BAT54S (Pin1=GND, Pin2=3V3, Pin3=SOIL_ADC)",
        fontsize=6.1, halign="center", color="#334155",
    )

    # ===== [4] Pump Low-Side MOSFET Driver + SS34 Flyback (Col 1 Bottom) =====
    _frame(d, 0.0, -9.4, 16.2, -1.2, "[4] Pump MOSFET Driver + SS34 Flyback Clamp")
    d += elm.Line().at((1.6, -6.0)).right(0.6).label("PA1\n(Pin 11)", loc="left", fontsize=6.2)
    d += elm.Resistor().right(2.0).label("R_GATE 100 Ω", loc="bot", fontsize=5.8, ofst=0.22)
    d.push()
    d += (rpd := elm.Resistor().down(1.45).label("R_GPD\n10 kΩ", loc="bot", fontsize=5.9, ofst=0.18))
    d += elm.Ground().at(rpd.end)
    d.pop()
    d += elm.Line().right(0.6)
    q1 = elm.NFet().anchor("gate").label("Q1\nAO3400A", loc="right", fontsize=6.2)
    d += q1
    d += elm.Ground().at(q1.source)
    d += elm.Line().up(0.95).at(q1.drain).label("PUMP_NEG", loc="top", fontsize=5.9, ofst=0.22)
    d += elm.Dot()
    d += elm.Line().right(2.1)
    d.push()
    d += (dfly := elm.Schottky().up(1.55).label("D_FLY\nSS34", loc="bot", fontsize=5.8, ofst=0.18))
    d += elm.Vdd().at(dfly.end).label("5V_RAIL", fontsize=6.1)
    d.pop()
    d += elm.Line().right(2.1)
    d.push()
    d += (csn := elm.Capacitor().up(1.55).label("C_SNUB\n100 nF", loc="bot", fontsize=5.8, ofst=0.18))
    d += elm.Vdd().at(csn.end).label("5V_RAIL", fontsize=6.1)
    d.pop()
    d += elm.Line().right(1.8).label("J_PUMP Pin 2\n(Pin 1 = 5V_RAIL)", loc="right", fontsize=6.1)
    d += elm.Label().at((8.1, -8.8)).label(
        "Indicator: 5V_RAIL → R_LED_PUMP (1k) → LED_PUMP (Yellow) → PUMP_NEG  |  Peak clamped ~5.30 V",
        fontsize=6.0, halign="center", color="#334155",
    )

    # ===== [3] STM32F103C8T6 MCU Core (Col 2 Full Height) =====
    _frame(d, 17.2, -9.4, 33.6, 18.4, "[3] STM32F103C8T6 Core (LQFP-48, 72 MHz HSE)")
    u1 = elm.Ic(
        size=(8.0, 14.8),
        edgepadH=1.45,
        edgepadW=1.2,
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
    ).at((25.4, 3.0)).right()
    d += u1
    d += elm.Line().up(0.75).at(u1.absanchors["VDD/VBAT"]).label("3V3 (+3×100nF)", loc="top", fontsize=5.6)
    d += elm.Line().up(0.75).at(u1.VDDA).label("3V3_A", loc="top", fontsize=5.6)
    d += elm.Line().down(0.6).at(u1.absanchors["VSS/VSSA"])
    d += elm.Ground()
    d += elm.Resistor().down(1.15).at(u1.BOOT0).label("R_BOOT0\n10 kΩ", loc="right", fontsize=5.5)
    d += elm.Ground()

    left_net_labels = [
        ("PD0/OSC_IN", "OSC_IN"),
        ("PD1/OSC_OUT", "OSC_OUT"),
        ("NRST", "NRST"),
        ("PA0/ADC0", "SOIL_ADC"),
        ("PA1/PUMP", "PUMP_CTRL"),
        ("PB0/BUZZ", "BUZZ_CTRL"),
        ("PB1/DRY", "LED_DRY"),
        ("PB2/BOOT1", "10k→GND"),
    ]
    for anchor_name, lbl in left_net_labels:
        d += elm.Line().left(0.85).at(u1.absanchors[anchor_name]).label(lbl, loc="left", fontsize=5.9)

    right_net_labels = [
        ("PC13/RUN", "LED_RUN"),
        ("PB10/AUTO", "LED_AUTO"),
        ("PB12/SET", "KEY_SET"),
        ("PB13/UP", "KEY_UP"),
        ("PB14/DOWN", "KEY_DOWN"),
        ("PB15/MAN", "KEY_MAN"),
        ("PA9/TX", "UART_TX"),
        ("PA10/RX", "UART_RX"),
        ("PA13/DIO", "SWDIO"),
        ("PA14/CLK", "SWCLK"),
        ("PB6/SCL", "OLED_SCL"),
        ("PB7/SDA", "OLED_SDA"),
    ]
    for anchor_name, lbl in right_net_labels:
        d += elm.Line().right(0.85).at(u1.absanchors[anchor_name]).label(lbl, loc="right", fontsize=5.9)

    d += elm.Label().at((25.4, -8.35)).label(
        "HSE: Y1 8 MHz (±10 ppm) + C_HSE1/C_HSE2 (20 pF C0G)\n"
        "Reset: R_RST (10k→3V3) + C_RST (100nF→GND) + SW_RST\n"
        "Decoupling: C_VDD1/2/3 (3×100nF X7R at Pins 24/36/48)",
        fontsize=6.0, halign="center", color="#334155",
    )

    # ===== [5] Active 5V Buzzer Driver (Col 3 Top) =====
    _frame(d, 34.6, 10.6, 49.4, 18.4, "[5] Active 5V Buzzer Driver + SS14")
    d += elm.Line().at((36.1, 13.6)).right(0.6).label("PB0\n(Pin 18)", loc="left", fontsize=6.1)
    d += elm.Resistor().right(1.9).label("R_BZ_G 100 Ω", loc="bot", fontsize=5.8, ofst=0.22)
    d.push()
    d += (rbpd := elm.Resistor().down(1.4).label("R_BZ_PD\n10 kΩ", loc="bot", fontsize=5.8, ofst=0.18))
    d += elm.Ground().at(rbpd.end)
    d.pop()
    d += elm.Line().right(0.55)
    q2 = elm.NFet().anchor("gate").label("Q2\nAO3400A", loc="right", fontsize=6.1)
    d += q2
    d += elm.Ground().at(q2.source)
    d += elm.Line().up(0.85).at(q2.drain).label("BZ_NEG", loc="top", fontsize=5.9, ofst=0.22)
    d += elm.Line().right(1.8)
    d.push()
    d += (dbz := elm.Schottky().up(1.45).label("D_BZ\nSS14", loc="bot", fontsize=5.8, ofst=0.18))
    d += elm.Vdd().at(dbz.end).label("5V_RAIL", fontsize=6.0)
    d.pop()
    d += elm.Line().right(1.4).label("BZ1 (5V Act)\n→ 5V_RAIL", loc="right", fontsize=6.1)

    # ===== [6] HMI: OLED, Keys, LEDs, SWD + UART (Col 3 Lower) =====
    _frame(d, 34.6, -9.4, 49.4, 9.8, "[6] OLED I2C, Keys, LEDs, SWD + UART")
    j_oled = elm.Ic(
        pins=[
            elm.IcPin(name="GND", side="left", pin="1"),
            elm.IcPin(name="3V3", side="left", pin="2"),
            elm.IcPin(name="SCL", side="left", pin="3"),
            elm.IcPin(name="SDA", side="left", pin="4"),
        ],
        pinspacing=0.85, edgepadW=1.1, edgepadH=0.5, label="J_OLED\nSSD1306\n0x3C",
    ).at((42.5, 5.4)).right()
    d += j_oled
    d += elm.Label().at((38.2, 6.0)).label("R_SCL/SDA = 4.7kΩ → 3V3\nPB6=SCL, PB7=SDA", fontsize=6.1, halign="center", color="#334155")

    # Keys visual schematic snippet
    d += elm.Line().at((36.6, 1.4)).right(0.8).label("KEY_x", loc="left", fontsize=6.1)
    d.push()
    d += (rpu := elm.Resistor().up(1.15).label("10k", loc="top", fontsize=5.7, ofst=0.15))
    d += elm.Vdd().at(rpu.end).label("3V3", fontsize=5.9)
    d.pop()
    d.push()
    d += (ckey := elm.Capacitor().down(1.15).label("100n", loc="bot", fontsize=5.7, ofst=0.15))
    d += elm.Ground().at(ckey.end)
    d.pop()
    d += (sw := elm.Switch().right(1.8).label("SW_x (×4)", loc="top", fontsize=6.0))
    d += elm.Ground().at(sw.end)
    d += elm.Label().at((44.6, 1.4)).label(
        "SET=PB12 | UP=PB13\nDOWN=PB14 | MAN=PB15\n(active-low, 20 ms deb.)",
        fontsize=6.0, halign="center", color="#334155",
    )

    # Status LEDs snippet
    d += elm.Vdd().at((36.4, -2.5)).label("3V3", fontsize=5.9)
    d += elm.Resistor().right(1.6).label("1 kΩ", loc="top", fontsize=5.7, ofst=0.15)
    d += elm.LED().right(1.6).label("LED (×3)", loc="top", fontsize=5.9, ofst=0.15)
    d += elm.Line().right(0.8).label("→ MCU (active-low)", loc="right", fontsize=5.9)
    d += elm.Label().at((42.0, -3.7)).label(
        "LED_RUN=PC13 (Green)  |  LED_AUTO=PB10 (Green)  |  LED_DRY=PB1 (Red)",
        fontsize=6.0, halign="center", color="#334155",
    )

    # Debug / Telemetry Headers
    j_swd = elm.Ic(
        pins=[
            elm.IcPin(name="3V3", side="left", pin="1"),
            elm.IcPin(name="SWDIO", side="left", pin="2"),
            elm.IcPin(name="SWCLK", side="left", pin="3"),
            elm.IcPin(name="GND", side="left", pin="4"),
        ],
        pinspacing=0.72, edgepadW=1.35, edgepadH=0.45, label="J_SWD\nST-Link",
    ).at((37.6, -7.0)).right()
    d += j_swd

    j_uart = elm.Ic(
        pins=[
            elm.IcPin(name="TX", side="left", pin="1"),
            elm.IcPin(name="RX", side="left", pin="2"),
            elm.IcPin(name="GND", side="left", pin="3"),
        ],
        pinspacing=0.72, edgepadW=1.05, edgepadH=0.45, label="J_UART\n115200",
    ).at((44.8, -7.0)).right()
    d += j_uart

    svg_path.parent.mkdir(parents=True, exist_ok=True)
    d.save(str(svg_path))
    d.save(str(png_path), dpi=165)
    svg_str = svg_path.read_text(encoding="utf-8")
    if 'fill="#ffffff"' not in svg_str[:600]:
        idx = svg_str.find(">", svg_str.find("<svg")) + 1
        svg_str = svg_str[:idx] + '<rect width="100%" height="100%" fill="#ffffff"/>' + svg_str[idx:]
        svg_path.write_text(svg_str, encoding="utf-8")


def _run_autorouter_bakeoff(board: Board, workdir: Path) -> tuple[dict[str, Any], Path, str]:
    """Export DSN, run fastroute v0.1.14 and freerouting-cli v2.5.0, pick winning 0-unrouted SES."""
    # Pre-check DSN export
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

    # A. Rust fastroute v0.1.14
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
            "--no-neckdown-classes=POWER_5V,POWER_PUMP",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    fr_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    fr_bench: RoutingBenchmark
    fr_ok = False
    total_nets_est = 38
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
            board_name="stm32_watering_70x50",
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
            board_name="stm32_watering_70x50",
            success=False,
            runtime_ms=fr_ms,
            total_nets=total_nets_est,
            routed_nets=0,
            unrouted_nets=total_nets_est,
            via_count=0,
            total_wirelength_mm=0.0,
            notes=f"rc={fr_proc.returncode}: {(fr_proc.stderr or fr_proc.stdout)[:160]}",
        )

    # B. freerouting-cli v2.5.0 (strip keepouts/mechanical hole keepout per GraalVM v2.5.0 limitation note)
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
    free_ok = False
    if free_proc.returncode == 0 and free_ses.exists():
        finfo = parse_ses(free_ses)
        f_unr = max(0, total_nets_est - finfo["routed_nets"])
        for ln in (free_proc.stdout + "\n" + free_proc.stderr).splitlines():
            if "final score:" in ln and "unrouted" in ln:
                m = re.search(r"\((\d+)\s+unrouted", ln)
                if m:
                    f_unr = max(f_unr, int(m.group(1)))
        free_ok = (f_unr == 0)
        free_bench = RoutingBenchmark(
            engine="freerouting_cli_v2.5.0",
            board_name="stm32_watering_70x50",
            success=free_ok,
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
            board_name="stm32_watering_70x50",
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
        "board": "stm32_watering_70x50",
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

    # 3. Merge winning SES into board + add Shapely L2 (In1.Cu GND) & L3 (In2.Cu 3V3) planes
    routed_board, merged_ses = merge_ses_into_board(board, winner_ses)
    gnd_poly, gnd_stats = _build_plane_pour(routed_board, "GND")
    pwr_poly, pwr_stats = _build_plane_pour(routed_board, "3V3")
    _inject_inner_zones(routed_board, gnd_poly, pwr_poly)

    routed_pcb = OUTDIR / "stm32_watering.kicad_pcb"
    routed_board.to_file(str(routed_pcb))

    # Round-trip re-parse verification
    verified_board = Board.from_file(str(routed_pcb))
    self_check = self_check_board(verified_board)

    # 4. Export RS-274X Gerbers + Excellon drills + ZIP
    gerber_files = export_gerbers(verified_board, gnd_poly, pwr_poly, GERBER_DIR)
    zip_path = OUTDIR / "stm32_watering_gerbers.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in gerber_files:
            zf.write(GERBER_DIR / fname, arcname=fname)

    # 5. Export authoritative CPL, netlist.json, board_manifest.json
    cpl_count = write_cpl_csv(verified_board, OUTDIR / "cpl_jlcpcb.csv")
    netlist_data = export_netlist_json(verified_board, OUTDIR / "netlist.json")

    # 6. Export schematics (schemdraw SVG/PNG + KiCad .kicad_sch)
    sch_svg = OUTDIR / "schematic.svg"
    sch_png = OUTDIR / "schematic.png"
    generate_schematic_svg_png(sch_svg, sch_png)
    sch_kicad = generate_kicad_sch(verified_board, OUTDIR / "stm32_watering.kicad_sch")

    # 7. Render high-res composite Gerber PNGs
    renders = {
        "pcb_top": render_composite_board_png(
            GERBER_DIR, OUTDIR / "pcb_top.png",
            copper_layer="F_Cu.gbr", mask_layer="F_Mask.gbr", silk_layer="F_SilkS.gbr",
            substrate_hex="#0a3622", copper_rgba=RGBA(r=214, g=168, b=62, a=240), width_px=1600,
        ),
        "pcb_bottom": render_composite_board_png(
            GERBER_DIR, OUTDIR / "pcb_bottom.png",
            copper_layer="B_Cu.gbr", mask_layer="B_Mask.gbr", silk_layer="B_SilkS.gbr",
            substrate_hex="#082c1c", copper_rgba=RGBA(r=214, g=168, b=62, a=240), width_px=1600,
        ),
        "pcb_inner1_gnd": render_composite_board_png(
            GERBER_DIR, OUTDIR / "pcb_inner1_gnd.png",
            copper_layer="In1_Cu.gbr", mask_layer=None, silk_layer=None,
            substrate_hex="#0f172a", copper_rgba=RGBA(r=45, g=212, b=191, a=235), width_px=1600,
        ),
        "pcb_inner2_pwr": render_composite_board_png(
            GERBER_DIR, OUTDIR / "pcb_inner2_pwr.png",
            copper_layer="In2_Cu.gbr", mask_layer=None, silk_layer=None,
            substrate_hex="#0f172a", copper_rgba=RGBA(r=251, g=146, b=60, a=235), width_px=1600,
        ),
    }

    manifest = {
        "project": "基于 STM32 的盆栽自动浇水系统设计",
        "board_name": "stm32_watering",
        "dimensions_mm": [BOARD_W, BOARD_H],
        "thickness_mm": 1.6,
        "stackup": asdict(STACKUP),
        "layer_assignment": {
            "L1_F_Cu": "Signal & high-current power traces (1 oz Cu)",
            "L2_In1_Cu": "Solid GND reference plane (0.5 oz Cu)",
            "L3_In2_Cu": "Solid 3V3 power plane (0.5 oz Cu)",
            "L4_B_Cu": "Signal & return traces (1 oz Cu)",
        },
        "mounting_holes_npth_m3": {"count": 4, "drill_mm": M3_DRILL_MM, "coords_mm": MOUNTING_HOLES_MM},
        "component_count_electrical": cpl_count,
        "component_count_total_footprints": len(verified_board.footprints),
        "net_count": len(netlist_data["nets"]),
        "router_winner": winner_name,
        "merged_ses_stats": {
            "routed_nets": merged_ses["routed_nets"],
            "via_count": merged_ses["via_count"],
            "total_wirelength_mm": merged_ses["total_wirelength_mm"],
            "layers_used": merged_ses["layers_used"],
        },
        "plane_pours": {"In1_Cu_GND": gnd_stats, "In2_Cu_3V3": pwr_stats},
        "self_check": self_check,
        "gerber_files": gerber_files,
        "gerber_zip": zip_path.name,
        "schematics": [sch_svg.name, sch_png.name, sch_kicad.name],
        "renders": renders,
        "cpl_rows": cpl_count,
    }
    save_json(OUTDIR / "board_manifest.json", manifest)
    print(json.dumps({
        "winner": winner_name,
        "self_check": self_check,
        "gnd_fill_ratio": gnd_stats["fill_ratio"],
        "pwr_fill_ratio": pwr_stats["fill_ratio"],
        "cpl_rows": cpl_count,
        "renders_non_blank": {k: v["non_blank"] for k, v in renders.items()},
    }, indent=2))


if __name__ == "__main__":
    main()
