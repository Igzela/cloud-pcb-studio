"""Board-agnostic KiCad 8 (.kicad_sch) schematic exporter.

Emits valid KiCad 8 S-expression schematics (``version 20231120``) with real
per-package ``(lib_symbols ...)`` entries containing typed electrical ``(pin ...)``
definitions, collision-free auto-grid block placement, stub wires, ``(no_connect ...)``
markers on unconnected pins, net-matched ``(global_label ...)`` / ``(label ...)``
tags, deterministic UUIDs, ``(sheet_instances ...)``, and ``(symbol_instances ...)``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
import uuid

KICAD8_SCH_VERSION = 20231120

VALID_ELECTRICAL_TYPES = frozenset(
    {
        "input",
        "output",
        "bidirectional",
        "tri_state",
        "passive",
        "free",
        "unspecified",
        "power_in",
        "power_out",
        "open_collector",
        "open_emitter",
        "no_connect",
    }
)

VALID_PIN_SIDES = frozenset({"left", "right", "top", "bottom"})

VALID_GRAPHIC_STYLES = frozenset(
    {
        "line",
        "inverted",
        "clock",
        "inverted_clock",
        "input_low",
        "clock_low",
        "output_low",
        "edge_clock_high",
        "non_logic",
    }
)

# Standard ISO paper sizes in mm (landscape: width x height).
PAPER_SIZES_MM: tuple[tuple[str, float, float], ...] = (
    ("A4", 297.0, 210.0),
    ("A3", 420.0, 297.0),
    ("A2", 594.0, 420.0),
    ("A1", 841.0, 594.0),
    ("A0", 1189.0, 841.0),
)

_PIN_SIDE_TO_ANGLE = {
    # In KiCad lib_symbols (Y-up), pin angle points from the tip inward.
    "left": 0,
    "right": 180,
    "top": 270,
    "bottom": 90,
}

_UUID_NAMESPACE = uuid.UUID("7f3d5a92-4c1b-4e8a-9b60-2d8f0c3e7a11")


@dataclass
class SchPin:
    """Electrical pin specification for a schematic symbol."""

    number: str
    name: str = ""
    electrical_type: str = "passive"
    side: str | None = None
    length_mm: float = 2.54
    graphic_style: str = "line"
    net: str | None = None
    no_connect: bool = False

    def __post_init__(self) -> None:
        self.number = str(self.number)
        self.name = str(self.name) if self.name is not None else ""
        if self.electrical_type not in VALID_ELECTRICAL_TYPES:
            raise ValueError(
                f"Invalid electrical_type {self.electrical_type!r} on pin {self.number!r}; "
                f"expected one of {sorted(VALID_ELECTRICAL_TYPES)}"
            )
        if self.side is not None and self.side not in VALID_PIN_SIDES:
            raise ValueError(
                f"Invalid pin side {self.side!r} on pin {self.number!r}; "
                f"expected one of {sorted(VALID_PIN_SIDES)}"
            )
        if self.graphic_style not in VALID_GRAPHIC_STYLES:
            raise ValueError(
                f"Invalid graphic_style {self.graphic_style!r} on pin {self.number!r}"
            )
        if self.length_mm <= 0 or not math.isfinite(self.length_mm):
            raise ValueError(f"Pin length_mm must be finite and positive, got {self.length_mm!r}")


@dataclass
class SchComponent:
    """Component placed in the exported KiCad 8 schematic."""

    refdes: str
    value: str
    pins: list[SchPin]
    footprint: str = ""
    lib_id: str | None = None
    block: str = "General"
    lcsc: str = ""
    description: str = ""
    datasheet: str = "~"
    symbol_width_mm: float | None = None
    symbol_height_mm: float | None = None
    extra_properties: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.refdes or not str(self.refdes).strip():
            raise ValueError("Component refdes must be non-empty")
        if not self.pins:
            raise ValueError(f"Component {self.refdes!r} must define at least one real pin")
        seen: set[str] = set()
        for pin in self.pins:
            if pin.number in seen:
                raise ValueError(f"Duplicate pin number {pin.number!r} on component {self.refdes!r}")
            seen.add(pin.number)


@dataclass
class SchNet:
    """Electrical net linking ``(refdes, pin_number)`` pairs."""

    name: str
    nodes: list[tuple[str, str]]
    is_power: bool = False
    label_kind: str | None = None


@dataclass
class SchExportResult:
    """Summary metrics for an exported KiCad 8 schematic."""

    path: Path
    version: int
    symbol_count: int
    lib_symbol_count: int
    pin_count: int
    wire_count: int
    label_count: int
    no_connect_count: int
    paper: str
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "version": self.version,
            "symbol_count": self.symbol_count,
            "lib_symbol_count": self.lib_symbol_count,
            "pin_count": self.pin_count,
            "wire_count": self.wire_count,
            "label_count": self.label_count,
            "no_connect_count": self.no_connect_count,
            "paper": self.paper,
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class _LibPinGeom:
    pin: SchPin
    side: str
    # Outer connection point in lib_symbol coordinates (Y-up).
    tip_x: float
    tip_y: float
    angle_deg: int


@dataclass(frozen=True)
class _LibSymbolDef:
    lib_id: str
    short_name: str
    ref_prefix: str
    half_w: float
    half_h: float
    pins: tuple[_LibPinGeom, ...]
    pin_len: float
    # Max horizontal/vertical protrusion of labels beyond body edge (for layout spacing).
    pad_left: float
    pad_right: float
    pad_top: float
    pad_bottom: float


def _quote(text: str) -> str:
    escaped = (
        str(text)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )
    return f'"{escaped}"'


def _fmt(val: float) -> str:
    rounded = round(float(val), 4)
    if rounded == -0.0:
        rounded = 0.0
    text = f"{rounded:.4f}".rstrip("0").rstrip(".")
    return text if text else "0"


def _det_uuid(*parts: str) -> str:
    return str(uuid.uuid5(_UUID_NAMESPACE, "|".join(parts)))


def _snap(val: float, grid: float) -> float:
    return round(round(val / grid) * grid, 4)


def _sanitize_ident(raw: str) -> str:
    out = "".join(ch if (ch.isalnum() or ch in ("_", "-", ".")) else "_" for ch in str(raw))
    out = out.strip("_") or "Part"
    return out


def _ref_prefix(refdes: str) -> str:
    prefix = ""
    for ch in refdes:
        if ch.isalpha():
            prefix += ch
        else:
            break
    return prefix or "U"


def _coerce_pin(raw: SchPin | Mapping[str, Any]) -> SchPin:
    if isinstance(raw, SchPin):
        return SchPin(
            number=raw.number,
            name=raw.name,
            electrical_type=raw.electrical_type,
            side=raw.side,
            length_mm=raw.length_mm,
            graphic_style=raw.graphic_style,
            net=raw.net,
            no_connect=raw.no_connect,
        )
    if not isinstance(raw, Mapping):
        raise TypeError(f"Expected SchPin or dict, got {type(raw).__name__}")
    return SchPin(
        number=str(raw.get("number", raw.get("pin", ""))),
        name=str(raw.get("name", raw.get("pin_name", ""))),
        electrical_type=str(raw.get("electrical_type", raw.get("type", "passive"))),
        side=raw.get("side"),
        length_mm=float(raw.get("length_mm", 2.54)),
        graphic_style=str(raw.get("graphic_style", raw.get("style", "line"))),
        net=raw.get("net"),
        no_connect=bool(raw.get("no_connect", False)),
    )


def _coerce_component(raw: SchComponent | Mapping[str, Any]) -> SchComponent:
    if isinstance(raw, SchComponent):
        return SchComponent(
            refdes=raw.refdes,
            value=raw.value,
            pins=[_coerce_pin(p) for p in raw.pins],
            footprint=raw.footprint,
            lib_id=raw.lib_id,
            block=raw.block,
            lcsc=raw.lcsc,
            description=raw.description,
            datasheet=raw.datasheet,
            symbol_width_mm=raw.symbol_width_mm,
            symbol_height_mm=raw.symbol_height_mm,
            extra_properties=dict(raw.extra_properties),
        )
    if not isinstance(raw, Mapping):
        raise TypeError(f"Expected SchComponent or dict, got {type(raw).__name__}")
    raw_pins = raw.get("pins") or raw.get("pads") or []
    pins = [_coerce_pin(p) for p in raw_pins]
    extra = dict(raw.get("extra_properties") or {})
    return SchComponent(
        refdes=str(raw.get("refdes", raw.get("ref", ""))),
        value=str(raw.get("value", "")),
        pins=pins,
        footprint=str(raw.get("footprint", "")),
        lib_id=raw.get("lib_id"),
        block=str(raw.get("block", raw.get("group", "General"))),
        lcsc=str(raw.get("lcsc", "")),
        description=str(raw.get("description", "")),
        datasheet=str(raw.get("datasheet", "~")),
        symbol_width_mm=raw.get("symbol_width_mm"),
        symbol_height_mm=raw.get("symbol_height_mm"),
        extra_properties=extra,
    )


def _coerce_nets(raw_nets: Sequence[SchNet | Mapping[str, Any]] | Mapping[str, Any]) -> list[SchNet]:
    result: list[SchNet] = []
    if isinstance(raw_nets, Mapping):
        for net_name, raw_nodes in raw_nets.items():
            nodes = _coerce_nodes(raw_nodes)
            result.append(SchNet(name=str(net_name), nodes=nodes))
        return result
    for item in raw_nets:
        if isinstance(item, SchNet):
            result.append(item)
        elif isinstance(item, Mapping):
            name = str(item.get("name", item.get("net", "")))
            nodes = _coerce_nodes(item.get("nodes", item.get("pins", [])))
            result.append(
                SchNet(
                    name=name,
                    nodes=nodes,
                    is_power=bool(item.get("is_power", False)),
                    label_kind=item.get("label_kind"),
                )
            )
        else:
            raise TypeError(f"Expected SchNet or dict, got {type(item).__name__}")
    return result


def _coerce_nodes(raw_nodes: Iterable[Any]) -> list[tuple[str, str]]:
    nodes: list[tuple[str, str]] = []
    for entry in raw_nodes:
        if isinstance(entry, Mapping):
            nodes.append((str(entry.get("refdes", entry.get("ref"))), str(entry.get("pin", entry.get("number")))))
        elif isinstance(entry, (tuple, list)) and len(entry) == 2:
            nodes.append((str(entry[0]), str(entry[1])))
        else:
            raise ValueError(f"Invalid net node entry {entry!r}; expected (refdes, pin) pair")
    return nodes


def _assign_pin_sides(pins: Sequence[SchPin]) -> dict[str, str]:
    sides: dict[str, str] = {}
    unassigned: list[SchPin] = []
    for pin in pins:
        if pin.side is not None:
            sides[pin.number] = pin.side
        else:
            unassigned.append(pin)

    if not unassigned:
        return sides

    total = len(pins)
    if total == 1:
        sides[unassigned[0].number] = "right"
        return sides
    if total == 2 and not sides:
        sides[unassigned[0].number] = "left"
        sides[unassigned[1].number] = "right"
        return sides
    if total == 3 and not sides:
        sides[unassigned[0].number] = "left"
        sides[unassigned[1].number] = "right"
        sides[unassigned[2].number] = "bottom"
        return sides

    # Balanced multi-pin assignment driven purely by electrical_type.
    left_count = sum(1 for s in sides.values() if s == "left")
    right_count = sum(1 for s in sides.values() if s == "right")
    for pin in unassigned:
        if pin.electrical_type in {"input", "power_in"}:
            sides[pin.number] = "left"
            left_count += 1
        elif pin.electrical_type in {"output", "power_out", "open_collector", "open_emitter", "tri_state"}:
            sides[pin.number] = "right"
            right_count += 1
        else:
            if left_count <= right_count:
                sides[pin.number] = "left"
                left_count += 1
            else:
                sides[pin.number] = "right"
                right_count += 1
    return sides


def _pin_signature(comp: SchComponent, sides: Mapping[str, str]) -> tuple[Any, ...]:
    return tuple(
        (
            p.number,
            p.name,
            p.electrical_type,
            sides[p.number],
            round(p.length_mm, 3),
            p.graphic_style,
        )
        for p in comp.pins
    )


def _build_lib_symbol(
    lib_id: str,
    comp: SchComponent,
    sides: Mapping[str, str],
    *,
    grid_mm: float,
    stub_length_mm: float,
    pin_pitch_mm: float = 2.54,
) -> _LibSymbolDef:
    grouped: dict[str, list[SchPin]] = {"left": [], "right": [], "top": [], "bottom": []}
    for pin in comp.pins:
        grouped[sides[pin.number]].append(pin)

    max_vert = max(len(grouped["left"]), len(grouped["right"]), 1)
    max_horiz = max(len(grouped["top"]), len(grouped["bottom"]), 0)

    longest_left_name = max((len(p.name) for p in grouped["left"]), default=0)
    longest_right_name = max((len(p.name) for p in grouped["right"]), default=0)
    body_w_auto = max(
        5.08 if len(comp.pins) <= 2 else 7.62,
        (longest_left_name + longest_right_name) * 1.15 + 3.81,
        (max_horiz + 1) * pin_pitch_mm,
        len(comp.value) * 0.65 if len(comp.pins) <= 4 else 10.16,
    )
    body_h_auto = max(
        5.08,
        (max_vert + 1) * pin_pitch_mm,
    )
    if comp.symbol_width_mm is not None:
        body_w_auto = max(body_w_auto, float(comp.symbol_width_mm))
    if comp.symbol_height_mm is not None:
        body_h_auto = max(body_h_auto, float(comp.symbol_height_mm))

    half_w = max(grid_mm, _snap(body_w_auto / 2.0, grid_mm))
    half_h = max(grid_mm, _snap(body_h_auto / 2.0, grid_mm))
    pin_len = max(1.27, round(max(p.length_mm for p in comp.pins), 4))

    lib_pins: list[_LibPinGeom] = []

    def _vertical_positions(count: int) -> list[float]:
        if count == 0:
            return []
        if count == 1:
            return [0.0]
        span = (count - 1) * pin_pitch_mm
        start = span / 2.0
        # Snap to half-grid (1.27 mm) or grid_mm while preserving spacing.
        top_y = _snap(start, 1.27)
        return [round(top_y - i * pin_pitch_mm, 4) for i in range(count)]

    def _horizontal_positions(count: int) -> list[float]:
        if count == 0:
            return []
        if count == 1:
            return [0.0]
        span = (count - 1) * pin_pitch_mm
        start = -span / 2.0
        left_x = _snap(start, 1.27)
        return [round(left_x + i * pin_pitch_mm, 4) for i in range(count)]

    for side in ("left", "right"):
        plist = grouped[side]
        ys = _vertical_positions(len(plist))
        for pin, py in zip(plist, ys):
            px = -(half_w + pin.length_mm) if side == "left" else (half_w + pin.length_mm)
            lib_pins.append(
                _LibPinGeom(
                    pin=pin,
                    side=side,
                    tip_x=round(px, 4),
                    tip_y=round(py, 4),
                    angle_deg=_PIN_SIDE_TO_ANGLE[side],
                )
            )

    for side in ("top", "bottom"):
        plist = grouped[side]
        xs = _horizontal_positions(len(plist))
        for pin, px in zip(plist, xs):
            py = (half_h + pin.length_mm) if side == "top" else -(half_h + pin.length_mm)
            lib_pins.append(
                _LibPinGeom(
                    pin=pin,
                    side=side,
                    tip_x=round(px, 4),
                    tip_y=round(py, 4),
                    angle_deg=_PIN_SIDE_TO_ANGLE[side],
                )
            )

    max_left_lbl = max((len(p.net) for p in grouped["left"] if p.net), default=2)
    max_right_lbl = max((len(p.net) for p in grouped["right"] if p.net), default=2)
    max_top_lbl = max((len(p.net) for p in grouped["top"] if p.net), default=2)
    max_bot_lbl = max((len(p.net) for p in grouped["bottom"] if p.net), default=2)

    pad_left = pin_len + stub_length_mm + max_left_lbl * 1.15 + 2.54
    pad_right = pin_len + stub_length_mm + max_right_lbl * 1.15 + 2.54
    pad_top = (pin_len + stub_length_mm + max_top_lbl * 1.15 if grouped["top"] else 0.0) + 5.08
    pad_bottom = (pin_len + stub_length_mm + max_bot_lbl * 1.15 if grouped["bottom"] else 0.0) + 5.08

    short_name = lib_id.split(":", 1)[1] if ":" in lib_id else lib_id
    return _LibSymbolDef(
        lib_id=lib_id,
        short_name=short_name,
        ref_prefix=_ref_prefix(comp.refdes),
        half_w=half_w,
        half_h=half_h,
        pins=tuple(lib_pins),
        pin_len=pin_len,
        pad_left=pad_left,
        pad_right=pad_right,
        pad_top=pad_top,
        pad_bottom=pad_bottom,
    )


def _select_paper(width_mm: float, height_mm: float, requested: str | None) -> tuple[str, float, float]:
    if requested:
        for name, pw, ph in PAPER_SIZES_MM:
            if name.upper() == requested.upper():
                return name, pw, ph
        raise ValueError(
            f"Unsupported paper size {requested!r}; expected one of {[p[0] for p in PAPER_SIZES_MM]}"
        )
    for name, pw, ph in PAPER_SIZES_MM:
        if width_mm <= pw and height_mm <= ph:
            return name, pw, ph
    # Exceeds A0: return A0 metadata with a warning handled by caller.
    return PAPER_SIZES_MM[-1]


def _render_lib_symbol_sexpr(sym: _LibSymbolDef) -> list[str]:
    lines: list[str] = []
    lines.append(f"    (symbol {_quote(sym.lib_id)} (pin_names (offset 1.016)) (in_bom yes) (on_board yes)")
    lines.append(
        f'      (property "Reference" {_quote(sym.ref_prefix)} (at 0 {_fmt(sym.half_h + 1.905)} 0)'
    )
    lines.append("        (effects (font (size 1.27 1.27)))")
    lines.append("      )")
    lines.append(
        f'      (property "Value" {_quote(sym.short_name)} (at 0 {_fmt(-sym.half_h - 1.905)} 0)'
    )
    lines.append("        (effects (font (size 1.27 1.27)))")
    lines.append("      )")
    lines.append('      (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))')
    lines.append('      (property "Datasheet" "~" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))')

    lines.append(f"      (symbol {_quote(sym.short_name + '_0_1')}")
    lines.append(
        f"        (rectangle (start {_fmt(-sym.half_w)} {_fmt(sym.half_h)}) "
        f"(end {_fmt(sym.half_w)} {_fmt(-sym.half_h)})"
    )
    lines.append("          (stroke (width 0.254) (type default))")
    lines.append("          (fill (type background))")
    lines.append("        )")
    lines.append("      )")

    lines.append(f"      (symbol {_quote(sym.short_name + '_1_1')}")
    for lp in sym.pins:
        p = lp.pin
        pin_name = p.name if p.name else "~"
        lines.append(
            f"        (pin {p.electrical_type} {p.graphic_style} "
            f"(at {_fmt(lp.tip_x)} {_fmt(lp.tip_y)} {lp.angle_deg}) "
            f"(length {_fmt(p.length_mm)})"
        )
        lines.append(f"          (name {_quote(pin_name)} (effects (font (size 1.016 1.016))))")
        lines.append(f"          (number {_quote(p.number)} (effects (font (size 1.016 1.016))))")
        lines.append("        )")
    lines.append("      )")
    lines.append("    )")
    return lines


def export_kicad_schematic(
    components: Sequence[SchComponent | Mapping[str, Any]],
    nets: Sequence[SchNet | Mapping[str, Any]] | Mapping[str, Any] | None = None,
    out_path: str | Path | None = None,
    *,
    title: str = "Generated Schematic",
    rev: str = "1.0",
    date: str = "",
    company: str = "",
    project_name: str = "cloud_pcb_project",
    paper: str | None = None,
    label_kind: str = "global",
    stub_length_mm: float = 5.08,
    grid_mm: float = 2.54,
    sheet_margin_mm: float = 15.24,
    block_gap_mm: float = 15.24,
    comp_gap_x_mm: float = 10.16,
    comp_gap_y_mm: float = 10.16,
    max_row_width_mm: float | None = None,
) -> SchExportResult:
    """Export components and connectivity as a valid KiCad 8 ``.kicad_sch`` file.

    Args:
        components: Sequence of :class:`SchComponent` or compatible dictionaries.
        nets: Optional sequence/mapping of net connections overriding/populating
            ``pin.net`` values.
        out_path: Target ``.kicad_sch`` output path. Required.
        label_kind: Default label style (``"global"`` or ``"local"``).
        stub_length_mm: Orthogonal wire stub length from every connected pin tip.
        grid_mm: Grid snap quantum in millimeters (default ``2.54``).

    Returns:
        :class:`SchExportResult` with counts and warnings.
    """
    if out_path is None:
        raise ValueError("out_path is required")
    if label_kind not in ("global", "local"):
        raise ValueError(f"label_kind must be 'global' or 'local', got {label_kind!r}")
    if stub_length_mm < grid_mm:
        raise ValueError("stub_length_mm must be >= grid_mm")

    target = Path(out_path)
    comps = [_coerce_component(c) for c in components]
    if not comps:
        raise ValueError("Cannot export schematic with zero components")

    comp_map: dict[str, SchComponent] = {}
    for comp in comps:
        if comp.refdes in comp_map:
            raise ValueError(f"Duplicate component refdes {comp.refdes!r}")
        comp_map[comp.refdes] = comp

    warnings: list[str] = []
    net_label_kind_map: dict[str, str] = {}
    if nets is not None:
        coerced_nets = _coerce_nets(nets)
        for net in coerced_nets:
            if not net.name:
                warnings.append("Skipping unnamed net entry")
                continue
            if net.label_kind in ("global", "local"):
                net_label_kind_map[net.name] = net.label_kind
            for ref, pin_num in net.nodes:
                if ref not in comp_map:
                    warnings.append(f"Net {net.name!r} references missing component {ref!r}")
                    continue
                matched = next((p for p in comp_map[ref].pins if p.number == pin_num), None)
                if matched is None:
                    warnings.append(
                        f"Net {net.name!r} references missing pin {ref}.{pin_num}"
                    )
                    continue
                if matched.net and matched.net != net.name:
                    warnings.append(
                        f"Pin {ref}.{pin_num} net conflict: {matched.net!r} vs {net.name!r}; using {net.name!r}"
                    )
                matched.net = net.name
                matched.no_connect = False

    # Build unique per-package/pinout lib_symbols.
    lib_symbols: dict[str, _LibSymbolDef] = {}
    sig_to_lib_id: dict[tuple[Any, ...], str] = {}
    comp_lib_id: dict[str, str] = {}
    used_lib_ids: set[str] = set()

    for comp in comps:
        sides = _assign_pin_sides(comp.pins)
        sig = (
            _sanitize_ident(comp.footprint) if comp.footprint else "",
            _pin_signature(comp, sides),
        )
        if comp.lib_id:
            lib_id = comp.lib_id
            if ":" not in lib_id:
                lib_id = f"AutoLib:{_sanitize_ident(lib_id)}"
            if lib_id in lib_symbols and sig_to_lib_id.get(sig) != lib_id:
                existing_sig = tuple(
                    (
                        lp.pin.number,
                        lp.pin.name,
                        lp.pin.electrical_type,
                        lp.side,
                        round(lp.pin.length_mm, 3),
                        lp.pin.graphic_style,
                    )
                    for lp in lib_symbols[lib_id].pins
                )
                if existing_sig != sig[1]:
                    suffix = _det_uuid(lib_id, comp.refdes)[:6]
                    lib_id = f"{lib_id}_{suffix}"
        elif sig in sig_to_lib_id:
            lib_id = sig_to_lib_id[sig]
        else:
            base = _sanitize_ident(comp.footprint or f"P{len(comp.pins)}_{_ref_prefix(comp.refdes)}")
            candidate = f"AutoLib:{base}"
            if candidate in used_lib_ids:
                candidate = f"AutoLib:{base}_{len(used_lib_ids) + 1}"
            lib_id = candidate
            sig_to_lib_id[sig] = lib_id

        used_lib_ids.add(lib_id)
        if lib_id not in lib_symbols:
            lib_symbols[lib_id] = _build_lib_symbol(
                lib_id,
                comp,
                sides,
                grid_mm=grid_mm,
                stub_length_mm=stub_length_mm,
            )
        comp_lib_id[comp.refdes] = lib_id

    # Update pad extents on shared lib_symbols to fit the longest net label of any instance.
    extents_by_lib: dict[str, list[float]] = {
        lid: [sym.pad_left, sym.pad_right, sym.pad_top, sym.pad_bottom]
        for lid, sym in lib_symbols.items()
    }
    for comp in comps:
        lid = comp_lib_id[comp.refdes]
        sym = lib_symbols[lid]
        side_map = {lp.pin.number: lp.side for lp in sym.pins}
        for p in comp.pins:
            lbl_len = len(p.net) if p.net else 0
            side = side_map[p.number]
            if side == "left":
                extents_by_lib[lid][0] = max(
                    extents_by_lib[lid][0], p.length_mm + stub_length_mm + lbl_len * 1.15 + 2.54
                )
            elif side == "right":
                extents_by_lib[lid][1] = max(
                    extents_by_lib[lid][1], p.length_mm + stub_length_mm + lbl_len * 1.15 + 2.54
                )
            elif side == "top":
                extents_by_lib[lid][2] = max(
                    extents_by_lib[lid][2], p.length_mm + stub_length_mm + lbl_len * 1.15 + 5.08
                )
            elif side == "bottom":
                extents_by_lib[lid][3] = max(
                    extents_by_lib[lid][3], p.length_mm + stub_length_mm + lbl_len * 1.15 + 5.08
                )

    # Group components by block preserving insertion order.
    blocks: dict[str, list[SchComponent]] = {}
    for comp in comps:
        blocks.setdefault(comp.block or "General", []).append(comp)

    block_boxes: dict[str, tuple[float, float, dict[str, tuple[float, float]]]] = {}
    for block_name, bcomps in blocks.items():
        cols = max(1, math.ceil(math.sqrt(len(bcomps))))
        # Estimate cell sizes per component (relative to symbol origin).
        cells = []
        for comp in bcomps:
            sym = lib_symbols[comp_lib_id[comp.refdes]]
            pl, pr, pt, pb = extents_by_lib[sym.lib_id]
            full_w = sym.half_w * 2.0 + pl + pr
            full_h = sym.half_h * 2.0 + pt + pb
            cells.append((comp, sym, pl, pt, full_w, full_h))

        rel_positions: dict[str, tuple[float, float]] = {}
        cur_x = 0.0
        cur_y = 7.62  # Leave room for block title header.
        row_h = 0.0
        block_w = 0.0
        for idx, (comp, sym, pl, pt, fw, fh) in enumerate(cells):
            if idx > 0 and idx % cols == 0:
                cur_x = 0.0
                cur_y += row_h + comp_gap_y_mm
                row_h = 0.0
            cx = _snap(cur_x + pl + sym.half_w, grid_mm)
            cy = _snap(cur_y + pt + sym.half_h, grid_mm)
            rel_positions[comp.refdes] = (cx, cy)
            cur_x += fw + comp_gap_x_mm
            block_w = max(block_w, cur_x - comp_gap_x_mm)
            row_h = max(row_h, fh)

        block_h = cur_y + row_h + 5.08
        block_boxes[block_name] = (_snap(block_w + 5.08, grid_mm), _snap(block_h, grid_mm), rel_positions)

    # Pack blocks into non-overlapping rows on the sheet.
    target_row_w = max_row_width_mm
    if target_row_w is None:
        total_area = sum(bw * bh for bw, bh, _ in block_boxes.values())
        widest = max(bw for bw, _, _ in block_boxes.values())
        target_row_w = max(widest, math.sqrt(total_area * 1.45), 240.0)

    placed_blocks: list[tuple[str, float, float, float, float]] = []
    placed_comps: dict[str, tuple[float, float]] = {}
    bx = sheet_margin_mm
    by = sheet_margin_mm + 12.7  # Reserve space for sheet header text.
    row_max_h = 0.0
    max_x_used = bx
    max_y_used = by

    for block_name, (bw, bh, rel_pos) in block_boxes.items():
        if bx > sheet_margin_mm and bx + bw > sheet_margin_mm + target_row_w:
            bx = sheet_margin_mm
            by = _snap(by + row_max_h + block_gap_mm, grid_mm)
            row_max_h = 0.0
        ox = _snap(bx, grid_mm)
        oy = _snap(by, grid_mm)
        placed_blocks.append((block_name, ox, oy, bw, bh))
        for ref, (rx, ry) in rel_pos.items():
            placed_comps[ref] = (_snap(ox + rx, grid_mm), _snap(oy + ry, grid_mm))
        bx = _snap(ox + bw + block_gap_mm, grid_mm)
        row_max_h = max(row_max_h, bh)
        max_x_used = max(max_x_used, ox + bw + sheet_margin_mm)
        max_y_used = max(max_y_used, oy + bh + sheet_margin_mm)

    paper_name, paper_w, paper_h = _select_paper(max_x_used, max_y_used + 20.0, paper)
    if max_x_used > paper_w or max_y_used > paper_h:
        warnings.append(
            f"Schematic content ({max_x_used:.1f} x {max_y_used:.1f} mm) exceeds {paper_name} "
            f"({paper_w:.1f} x {paper_h:.1f} mm); consider larger custom sheet."
        )

    root_uuid = _det_uuid("root", project_name, title)
    lines: list[str] = []
    lines.append(
        f'(kicad_sch (version {KICAD8_SCH_VERSION}) (generator "cloud_pcb.kicad_sch_export") '
        f'(generator_version "1.0")'
    )
    lines.append(f"  (uuid {root_uuid})")
    lines.append(f'  (paper "{paper_name}")')

    lines.append("  (title_block")
    lines.append(f"    (title {_quote(title)})")
    if date:
        lines.append(f"    (date {_quote(date)})")
    if rev:
        lines.append(f"    (rev {_quote(rev)})")
    if company:
        lines.append(f"    (company {_quote(company)})")
    lines.append("  )")

    # Library symbols.
    lines.append("  (lib_symbols")
    for lid in sorted(lib_symbols):
        lines.extend(_render_lib_symbol_sexpr(lib_symbols[lid]))
    lines.append("  )")

    # Subtle functional block frames (graphical only).
    for block_name, ox, oy, bw, bh in placed_blocks:
        lines.append("  (rectangle")
        lines.append(f"    (start {_fmt(ox)} {_fmt(oy)})")
        lines.append(f"    (end {_fmt(ox + bw)} {_fmt(oy + bh)})")
        lines.append("    (stroke (width 0.1524) (type dash) (color 120 130 145 1))")
        lines.append("    (fill (type none))")
        lines.append(f"    (uuid {_det_uuid('block_rect', project_name, block_name)})")
        lines.append("  )")
        lines.append(f"  (text {_quote(block_name)}")
        lines.append(f"    (at {_fmt(ox + 2.54)} {_fmt(oy + 3.81)} 0)")
        lines.append("    (effects (font (size 2.0 2.0) bold) (justify left))")
        lines.append(f"    (uuid {_det_uuid('block_title', project_name, block_name)})")
        lines.append("  )")

    # Emit placed symbols, stub wires, no_connect markers, and labels.
    wire_count = 0
    label_count = 0
    nc_count = 0
    pin_count = 0
    symbol_instance_rows: list[tuple[str, str, str, str]] = []

    for comp in comps:
        cx, cy = placed_comps[comp.refdes]
        lid = comp_lib_id[comp.refdes]
        sym = lib_symbols[lid]
        sym_uuid = _det_uuid("symbol", project_name, comp.refdes)
        symbol_instance_rows.append((sym_uuid, comp.refdes, comp.value, comp.footprint))

        lines.append(
            f"  (symbol (lib_id {_quote(lid)}) (at {_fmt(cx)} {_fmt(cy)} 0) (unit 1)"
        )
        lines.append("    (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no)")
        lines.append(f"    (uuid {sym_uuid})")
        lines.append(
            f'    (property "Reference" {_quote(comp.refdes)} '
            f"(at {_fmt(cx)} {_fmt(cy - sym.half_h - 2.54)} 0)"
        )
        lines.append("      (effects (font (size 1.27 1.27)))")
        lines.append("    )")
        lines.append(
            f'    (property "Value" {_quote(comp.value)} '
            f"(at {_fmt(cx)} {_fmt(cy + sym.half_h + 2.54)} 0)"
        )
        lines.append("      (effects (font (size 1.27 1.27)))")
        lines.append("    )")
        lines.append(
            f'    (property "Footprint" {_quote(comp.footprint)} '
            f"(at {_fmt(cx)} {_fmt(cy)} 0)"
        )
        lines.append("      (effects (font (size 1.27 1.27)) hide)")
        lines.append("    )")
        lines.append(
            f'    (property "Datasheet" {_quote(comp.datasheet)} '
            f"(at {_fmt(cx)} {_fmt(cy)} 0)"
        )
        lines.append("      (effects (font (size 1.27 1.27)) hide)")
        lines.append("    )")
        if comp.lcsc:
            lines.append(
                f'    (property "LCSC" {_quote(comp.lcsc)} (at {_fmt(cx)} {_fmt(cy)} 0)'
            )
            lines.append("      (effects (font (size 1.27 1.27)) hide)")
            lines.append("    )")
        if comp.description:
            lines.append(
                f'    (property "Description" {_quote(comp.description)} (at {_fmt(cx)} {_fmt(cy)} 0)'
            )
            lines.append("      (effects (font (size 1.27 1.27)) hide)")
            lines.append("    )")
        for prop_k, prop_v in sorted(comp.extra_properties.items()):
            lines.append(
                f"    (property {_quote(prop_k)} {_quote(prop_v)} (at {_fmt(cx)} {_fmt(cy)} 0)"
            )
            lines.append("      (effects (font (size 1.27 1.27)) hide)")
            lines.append("    )")

        comp_pin_lookup = {p.number: p for p in comp.pins}
        for lp in sym.pins:
            pin_uuid = _det_uuid("sympin", project_name, comp.refdes, lp.pin.number)
            lines.append(f"    (pin {_quote(lp.pin.number)} (uuid {pin_uuid}))")
            pin_count += 1

        lines.append("    (instances")
        lines.append(f"      (project {_quote(project_name)}")
        lines.append(f'        (path "/{root_uuid}"')
        lines.append(f"          (reference {_quote(comp.refdes)}) (unit 1)")
        lines.append("        )")
        lines.append("      )")
        lines.append("    )")
        lines.append("  )")

        # Wire stubs, labels, and no_connect markers on sheet coordinates (Y-down).
        for lp in sym.pins:
            pin = comp_pin_lookup[lp.pin.number]
            sx = round(cx + lp.tip_x, 4)
            sy = round(cy - lp.tip_y, 4)

            if pin.net and not pin.no_connect:
                if lp.side == "left":
                    ex, ey = round(sx - stub_length_mm, 4), sy
                    lbl_angle, justify = 180, "right"
                elif lp.side == "right":
                    ex, ey = round(sx + stub_length_mm, 4), sy
                    lbl_angle, justify = 0, "left"
                elif lp.side == "top":
                    ex, ey = sx, round(sy - stub_length_mm, 4)
                    lbl_angle, justify = 90, "left"
                else:
                    ex, ey = sx, round(sy + stub_length_mm, 4)
                    lbl_angle, justify = 270, "right"

                wire_uuid = _det_uuid("wire", project_name, comp.refdes, pin.number, pin.net)
                lines.append(
                    f"  (wire (pts (xy {_fmt(sx)} {_fmt(sy)}) (xy {_fmt(ex)} {_fmt(ey)}))"
                )
                lines.append("    (stroke (width 0) (type default))")
                lines.append(f"    (uuid {wire_uuid})")
                lines.append("  )")
                wire_count += 1

                kind = net_label_kind_map.get(pin.net, label_kind)
                lbl_uuid = _det_uuid("label", project_name, comp.refdes, pin.number, pin.net)
                if kind == "global":
                    lines.append(
                        f"  (global_label {_quote(pin.net)} (shape passive) "
                        f"(at {_fmt(ex)} {_fmt(ey)} {lbl_angle}) (fields_autoplaced)"
                    )
                    lines.append(
                        f"    (effects (font (size 1.016 1.016)) (justify {justify}))"
                    )
                    lines.append(f"    (uuid {lbl_uuid})")
                    lines.append(
                        f'    (property "Intersheetrefs" "${{INTERSHEET_REFS}}" '
                        f"(at {_fmt(ex)} {_fmt(ey)} 0) (effects (font (size 1.016 1.016)) hide))"
                    )
                    lines.append("  )")
                else:
                    lines.append(
                        f"  (label {_quote(pin.net)} (at {_fmt(ex)} {_fmt(ey)} {lbl_angle}) "
                        f"(fields_autoplaced)"
                    )
                    lines.append(
                        f"    (effects (font (size 1.016 1.016)) (justify {justify}))"
                    )
                    lines.append(f"    (uuid {lbl_uuid})")
                    lines.append("  )")
                label_count += 1
            else:
                nc_uuid = _det_uuid("nc", project_name, comp.refdes, pin.number)
                lines.append(f"  (no_connect (at {_fmt(sx)} {_fmt(sy)}) (uuid {nc_uuid}))")
                nc_count += 1

    lines.append("  (sheet_instances")
    lines.append('    (path "/" (page "1"))')
    lines.append("  )")

    lines.append("  (symbol_instances")
    for sym_uuid, ref, val, fp in symbol_instance_rows:
        lines.append(
            f'    (path "/{sym_uuid}" (reference {_quote(ref)}) (unit 1) '
            f"(value {_quote(val)}) (footprint {_quote(fp)}))"
        )
    lines.append("  )")
    lines.append(")")

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return SchExportResult(
        path=target,
        version=KICAD8_SCH_VERSION,
        symbol_count=len(comps),
        lib_symbol_count=len(lib_symbols),
        pin_count=pin_count,
        wire_count=wire_count,
        label_count=label_count,
        no_connect_count=nc_count,
        paper=paper_name,
        warnings=warnings,
    )
