"""Board-agnostic schematic (.kicad_sch) and SVG layout/overlap auditor.

Two entry points:
- :func:`audit_kicad_schematic`: parses KiCad S-expression schematics, rejects
  pinless placeholder ``lib_symbols``, verifies every placed symbol has real
  pins and wire/label connectivity (no floating unattached labels or unmarked
  unconnected pins), and cross-checks schematic vs PCB netlist equivalence
  (plus optional BOM/CPL refdes parity).
- :func:`audit_svg_overlaps`: parses vector SVGs handling **both** standard
  ``<text>`` elements **and** path-converted matplotlib/schemdraw
  ``<g id="text_*">`` glyph groups (including ``<use>`` references into
  ``<defs>``), detecting text-on-text collisions, text-on-box-border crossings,
  and out-of-viewBox clipping.
"""

from __future__ import annotations

from collections import defaultdict
import math
from pathlib import Path
import re
from typing import Any, Iterable, Mapping, Sequence
import xml.etree.ElementTree as ET

from kiutils.utils.sexpr import parse_sexp

_SINGLE_PIN_DEFAULT_ROLES = frozenset(
    {"mounting_hole", "fiducial", "test_point", "mechanical", "npth", "logo", "tp"}
)

_POWER_LIB_PREFIXES = ("#PWR", "#FLG")

_COORD_SNAP = 0.05  # mm tolerance for matching pin tips, wire endpoints, and labels.


# ---------------------------------------------------------------------------
# S-expression helpers
# ---------------------------------------------------------------------------

def _as_list(node: Any) -> list[Any]:
    return node if isinstance(node, list) else []


def _find_child(node: Sequence[Any], head: str) -> list[Any] | None:
    for item in node[1:]:
        if isinstance(item, list) and item and item[0] == head:
            return item
    return None


def _find_children(node: Sequence[Any], head: str) -> list[list[Any]]:
    return [item for item in node[1:] if isinstance(item, list) and item and item[0] == head]


def _get_property(node: Sequence[Any], name: str) -> str | None:
    for prop in _find_children(node, "property"):
        if len(prop) >= 3 and str(prop[1]) == name:
            return str(prop[2])
    return None


def _parse_at(node: Sequence[Any]) -> tuple[float, float, float]:
    at = _find_child(node, "at")
    if not at or len(at) < 3:
        return (0.0, 0.0, 0.0)
    x = float(at[1])
    y = float(at[2])
    angle = float(at[3]) if len(at) >= 4 else 0.0
    return (x, y, angle)


def _snap_pt(x: float, y: float, tol: float = _COORD_SNAP) -> tuple[int, int]:
    return (round(x / tol), round(y / tol))


def _transform_pin_to_sheet(
    pin_x: float,
    pin_y: float,
    sym_x: float,
    sym_y: float,
    sym_angle_deg: float,
    mirror: str | None,
) -> tuple[float, float]:
    """Map a KiCad ``lib_symbol`` pin coordinate (Y-up) to sheet space (Y-down)."""
    lx, ly = pin_x, pin_y
    if mirror == "x":
        ly = -ly
    elif mirror == "y":
        lx = -lx
    rad = math.radians(sym_angle_deg)
    c, s = math.cos(rad), math.sin(rad)
    # Rotate in lib Y-up space, then flip Y for sheet Y-down space.
    rx = lx * c - ly * s
    ry = lx * s + ly * c
    return (round(sym_x + rx, 4), round(sym_y - ry, 4))


class _UnionFind:
    def __init__(self) -> None:
        self._parent: dict[Any, Any] = {}

    def find(self, x: Any) -> Any:
        if x not in self._parent:
            self._parent[x] = x
            return x
        while self._parent[x] != x:
            self._parent[x] = self._parent[self._parent[x]]
            x = self._parent[x]
        return x

    def union(self, a: Any, b: Any) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self._parent[rb] = ra


def _normalize_netlist(netlist: Any) -> tuple[dict[str, set[tuple[str, str]]], dict[str, set[str]]]:
    """Return ``(net_to_nodes, ref_to_pins)`` from flexible netlist structures."""
    net_to_nodes: dict[str, set[tuple[str, str]]] = defaultdict(set)
    ref_to_pins: dict[str, set[str]] = defaultdict(set)
    if netlist is None:
        return {}, {}

    if isinstance(netlist, Mapping):
        if "nets" in netlist and isinstance(netlist["nets"], (list, tuple, Mapping)):
            raw_nets = netlist["nets"]
            if "components" in netlist and isinstance(netlist["components"], Sequence):
                for comp in netlist["components"]:
                    if isinstance(comp, Mapping):
                        ref = str(comp.get("refdes", comp.get("ref", "")))
                        if not ref:
                            continue
                        for pin in comp.get("pins", comp.get("pads", [])) or []:
                            if isinstance(pin, Mapping):
                                pnum = str(pin.get("number", pin.get("pin", "")))
                                pnet = pin.get("net")
                            else:
                                pnum, pnet = str(pin), None
                            if pnum:
                                ref_to_pins[ref].add(pnum)
                                if pnet:
                                    net_to_nodes[str(pnet)].add((ref, pnum))
        else:
            raw_nets = netlist
    else:
        raw_nets = netlist

    def _add_node(net_name: str, entry: Any) -> None:
        if isinstance(entry, Mapping):
            ref = str(entry.get("refdes", entry.get("ref", "")))
            pin = str(entry.get("pin", entry.get("number", "")))
        elif isinstance(entry, (list, tuple)) and len(entry) == 2:
            ref, pin = str(entry[0]), str(entry[1])
        else:
            return
        if ref and pin:
            net_to_nodes[net_name].add((ref, pin))
            ref_to_pins[ref].add(pin)

    if isinstance(raw_nets, Mapping):
        for nname, nodes in raw_nets.items():
            if isinstance(nodes, (list, tuple, set)):
                for entry in nodes:
                    _add_node(str(nname), entry)
    elif isinstance(raw_nets, Sequence):
        for item in raw_nets:
            if isinstance(item, Mapping):
                nname = str(item.get("name", item.get("net", "")))
                if not nname:
                    continue
                for entry in item.get("nodes", item.get("pins", [])) or []:
                    _add_node(nname, entry)

    return dict(net_to_nodes), dict(ref_to_pins)


def _extract_lib_pins(lib_node: Sequence[Any]) -> list[dict[str, Any]]:
    pins: list[dict[str, Any]] = []

    def _walk(node: Sequence[Any]) -> None:
        for child in node[1:]:
            if not isinstance(child, list) or not child:
                continue
            head = child[0]
            if head == "pin":
                etype = str(child[1]) if len(child) >= 2 else "unspecified"
                px, py, pangle = _parse_at(child)
                num_node = _find_child(child, "number")
                name_node = _find_child(child, "name")
                num = str(num_node[1]) if num_node and len(num_node) >= 2 else ""
                pname = str(name_node[1]) if name_node and len(name_node) >= 2 else ""
                pins.append(
                    {
                        "number": num,
                        "name": pname,
                        "electrical_type": etype,
                        "x": px,
                        "y": py,
                        "angle": pangle,
                    }
                )
            elif head == "symbol":
                _walk(child)

    _walk(lib_node)
    return pins


def audit_kicad_schematic(
    sch_path: str | Path,
    netlist: Any = None,
    *,
    bom_refdes: Iterable[str] | None = None,
    cpl_refdes: Iterable[str] | None = None,
    min_pins_for_component: int = 2,
    single_pin_allow_roles: Iterable[str] | None = None,
    coord_tol_mm: float = 0.05,
) -> dict[str, Any]:
    """Audit a KiCad ``.kicad_sch`` file for real pins, connectivity, and netlist parity."""
    path = Path(sch_path)
    issues: list[str] = []
    findings: list[dict[str, Any]] = []

    def _add(severity: str, code: str, message: str, **detail: Any) -> None:
        rec = {"severity": severity, "code": code, "message": message}
        if detail:
            rec["detail"] = detail
        findings.append(rec)

    if not path.exists():
        return {
            "status": "UNKNOWN",
            "passed": False,
            "path": str(path),
            "counts": {},
            "pinless_lib_symbols": [],
            "floating_labels": [],
            "unconnected_pins": [],
            "netlist_diff": {},
            "findings": [{"severity": "CRITICAL", "code": "SCH_MISSING", "message": f"File not found: {path}"}],
            "issues": [f"Schematic file not found: {path}"],
        }

    try:
        root = parse_sexp(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "status": "UNKNOWN",
            "passed": False,
            "path": str(path),
            "counts": {},
            "pinless_lib_symbols": [],
            "floating_labels": [],
            "unconnected_pins": [],
            "netlist_diff": {},
            "findings": [{"severity": "CRITICAL", "code": "SCH_PARSE_ERROR", "message": str(exc)}],
            "issues": [f"Failed to parse S-expression: {exc}"],
        }

    if not isinstance(root, list) or not root or root[0] != "kicad_sch":
        issues.append("Root S-expression is not (kicad_sch ...)")
        return {
            "status": "UNKNOWN",
            "passed": False,
            "path": str(path),
            "counts": {},
            "pinless_lib_symbols": [],
            "floating_labels": [],
            "unconnected_pins": [],
            "netlist_diff": {},
            "findings": [],
            "issues": issues,
        }

    version_node = _find_child(root, "version")
    version = int(version_node[1]) if version_node and len(version_node) >= 2 else None

    # 1. Parse lib_symbols.
    lib_symbols: dict[str, list[dict[str, Any]]] = {}
    pinless_lib_symbols: list[str] = []
    lib_container = _find_child(root, "lib_symbols")
    if lib_container is not None:
        for sym in _find_children(lib_container, "symbol"):
            lib_id = str(sym[1]) if len(sym) >= 2 else ""
            pins = _extract_lib_pins(sym)
            lib_symbols[lib_id] = pins
            if len(pins) == 0:
                pinless_lib_symbols.append(lib_id)
                _add(
                    "CRITICAL",
                    "PINLESS_LIB_SYMBOL",
                    f"Library symbol {lib_id!r} has 0 pins (placeholder box)",
                    lib_id=lib_id,
                )
    else:
        _add("CRITICAL", "MISSING_LIB_SYMBOLS", "Schematic has no (lib_symbols ...) section")

    # 2. Parse wires, junctions, no_connects, labels.
    wires: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for wnode in _find_children(root, "wire"):
        pts_node = _find_child(wnode, "pts")
        if not pts_node:
            continue
        xys = _find_children(pts_node, "xy")
        for p0, p1 in zip(xys[:-1], xys[1:]):
            if len(p0) >= 3 and len(p1) >= 3:
                wires.append(((float(p0[1]), float(p0[2])), (float(p1[1]), float(p1[2]))))

    junctions: list[tuple[float, float]] = []
    for jnode in _find_children(root, "junction"):
        jx, jy, _ = _parse_at(jnode)
        junctions.append((jx, jy))

    no_connects: set[tuple[int, int]] = set()
    nc_coords: list[tuple[float, float]] = []
    for ncnode in _find_children(root, "no_connect"):
        nx, ny, _ = _parse_at(ncnode)
        nc_coords.append((nx, ny))
        no_connects.add(_snap_pt(nx, ny, coord_tol_mm))

    labels: list[dict[str, Any]] = []
    for kind in ("label", "global_label", "hierarchical_label"):
        for lnode in _find_children(root, kind):
            name = str(lnode[1]) if len(lnode) >= 2 else ""
            lx, ly, langle = _parse_at(lnode)
            labels.append({"kind": kind, "name": name, "x": lx, "y": ly, "angle": langle})

    # 3. Parse placed symbols & compute sheet pin positions.
    allow_single = set(_SINGLE_PIN_DEFAULT_ROLES)
    if single_pin_allow_roles is not None:
        allow_single.update(r.lower() for r in single_pin_allow_roles)

    placed_symbols: list[dict[str, Any]] = []
    sch_ref_to_pins: dict[str, set[str]] = defaultdict(set)
    seen_refs: dict[str, int] = defaultdict(int)
    pin_coord_records: list[dict[str, Any]] = []
    power_sym_count = 0

    for snode in _find_children(root, "symbol"):
        lib_id_node = _find_child(snode, "lib_id")
        lib_id = str(lib_id_node[1]) if lib_id_node and len(lib_id_node) >= 2 else ""
        ref = _get_property(snode, "Reference") or ""
        val = _get_property(snode, "Value") or ""
        fp = _get_property(snode, "Footprint") or ""
        role = (_get_property(snode, "Role") or "").lower()
        sx, sy, sangle = _parse_at(snode)
        mirror_node = _find_child(snode, "mirror")
        mirror = str(mirror_node[1]) if mirror_node and len(mirror_node) >= 2 else None

        is_power = ref.startswith(_POWER_LIB_PREFIXES) or lib_id.startswith("power:")
        if is_power:
            power_sym_count += 1

        if lib_id not in lib_symbols:
            _add(
                "CRITICAL",
                "UNDEFINED_LIB_SYMBOL",
                f"Placed symbol {ref or lib_id!r} references missing lib_id {lib_id!r}",
                refdes=ref,
                lib_id=lib_id,
            )
            lib_pins: list[dict[str, Any]] = []
        else:
            lib_pins = lib_symbols[lib_id]

        if not is_power:
            if ref:
                seen_refs[ref] += 1
            if len(lib_pins) == 0:
                _add(
                    "CRITICAL",
                    "PINLESS_PLACED_SYMBOL",
                    f"Placed component {ref!r} ({lib_id}) has 0 pins",
                    refdes=ref,
                    lib_id=lib_id,
                )
            elif len(lib_pins) < min_pins_for_component:
                fp_low = fp.lower()
                allowed = (
                    role in allow_single
                    or any(tok in fp_low for tok in ("mountinghole", "fiducial", "testpoint"))
                )
                if not allowed:
                    _add(
                        "HIGH",
                        "TOO_FEW_PINS",
                        f"Placed component {ref!r} ({lib_id}) has only {len(lib_pins)} pin(s)",
                        refdes=ref,
                        lib_id=lib_id,
                        pin_count=len(lib_pins),
                    )

        sym_pins_sheet = []
        for lp in lib_pins:
            px, py = _transform_pin_to_sheet(lp["x"], lp["y"], sx, sy, sangle, mirror)
            rec = {
                "refdes": ref,
                "pin": lp["number"],
                "electrical_type": lp["electrical_type"],
                "x": px,
                "y": py,
                "is_power": is_power,
                "power_net": val if is_power else None,
            }
            sym_pins_sheet.append(rec)
            pin_coord_records.append(rec)
            if not is_power and ref:
                sch_ref_to_pins[ref].add(lp["number"])

        placed_symbols.append(
            {
                "refdes": ref,
                "value": val,
                "footprint": fp,
                "lib_id": lib_id,
                "is_power": is_power,
                "pin_count": len(lib_pins),
                "pins": sym_pins_sheet,
            }
        )

    for ref, count in sorted(seen_refs.items()):
        if count > 1:
            _add("HIGH", "DUPLICATE_REFDES", f"Duplicate refdes {ref!r} placed {count} times", refdes=ref)

    # 4. Build geometric connectivity union-find (before label-name merging).
    uf_geom = _UnionFind()
    all_wire_pts: set[tuple[int, int]] = set()
    for (x1, y1), (x2, y2) in wires:
        k1 = _snap_pt(x1, y1, coord_tol_mm)
        k2 = _snap_pt(x2, y2, coord_tol_mm)
        uf_geom.union(k1, k2)
        all_wire_pts.add(k1)
        all_wire_pts.add(k2)

    for jx, jy in junctions:
        uf_geom.find(_snap_pt(jx, jy, coord_tol_mm))

    pin_by_key: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    for rec in pin_coord_records:
        key = _snap_pt(rec["x"], rec["y"], coord_tol_mm)
        pin_by_key[key].append(rec)
        uf_geom.find(key)

    # Also merge pin/label/junction points lying orthogonally on the interior of a wire segment.
    def _pt_on_seg(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> bool:
        minx, maxx = min(x1, x2) - coord_tol_mm, max(x1, x2) + coord_tol_mm
        miny, maxy = min(y1, y2) - coord_tol_mm, max(y1, y2) + coord_tol_mm
        if not (minx <= px <= maxx and miny <= py <= maxy):
            return False
        dx, dy = x2 - x1, y2 - y1
        seg_len = math.hypot(dx, dy)
        if seg_len < 1e-6:
            return math.hypot(px - x1, py - y1) <= coord_tol_mm
        dist = abs(dy * px - dx * py + x2 * y1 - y2 * x1) / seg_len
        return dist <= coord_tol_mm

    point_coords: dict[tuple[int, int], tuple[float, float]] = {}
    for rec in pin_coord_records:
        point_coords[_snap_pt(rec["x"], rec["y"], coord_tol_mm)] = (rec["x"], rec["y"])
    for lbl in labels:
        point_coords[_snap_pt(lbl["x"], lbl["y"], coord_tol_mm)] = (lbl["x"], lbl["y"])
    for jx, jy in junctions:
        point_coords[_snap_pt(jx, jy, coord_tol_mm)] = (jx, jy)

    for (x1, y1), (x2, y2) in wires:
        k1 = _snap_pt(x1, y1, coord_tol_mm)
        for pk, (px, py) in point_coords.items():
            if _pt_on_seg(px, py, x1, y1, x2, y2):
                uf_geom.union(k1, pk)

    geom_group_pins: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for rec in pin_coord_records:
        key = _snap_pt(rec["x"], rec["y"], coord_tol_mm)
        geom_group_pins[uf_geom.find(key)].append(rec)

    # Check floating/orphan labels (not attached to any pin via wire/direct contact).
    floating_labels: list[dict[str, Any]] = []
    uf_elec = _UnionFind()
    for rec in pin_coord_records:
        uf_elec.find(_snap_pt(rec["x"], rec["y"], coord_tol_mm))

    label_name_anchor: dict[str, Any] = {}
    for lbl in labels:
        lkey = _snap_pt(lbl["x"], lbl["y"], coord_tol_mm)
        root_g = uf_geom.find(lkey)
        attached_pins = geom_group_pins.get(root_g, [])
        if not attached_pins:
            floating_labels.append(lbl)
            _add(
                "HIGH",
                "FLOATING_LABEL",
                f"{lbl['kind']} {lbl['name']!r} at ({lbl['x']:.2f}, {lbl['y']:.2f}) is not connected to any pin",
                label=lbl["name"],
                kind=lbl["kind"],
                x=lbl["x"],
                y=lbl["y"],
            )
            continue
        # Connect all pins in this geometric group into electrical UF, and join same-name labels.
        anchor_key = _snap_pt(attached_pins[0]["x"], attached_pins[0]["y"], coord_tol_mm)
        for ap in attached_pins[1:]:
            uf_elec.union(anchor_key, _snap_pt(ap["x"], ap["y"], coord_tol_mm))
        if lbl["name"] in label_name_anchor:
            uf_elec.union(anchor_key, label_name_anchor[lbl["name"]])
        else:
            label_name_anchor[lbl["name"]] = anchor_key

    # Also unite pins joined geometrically directly (wire-to-wire without labels) and via power symbols.
    for pins_in_group in geom_group_pins.values():
        if len(pins_in_group) > 1:
            k0 = _snap_pt(pins_in_group[0]["x"], pins_in_group[0]["y"], coord_tol_mm)
            for p in pins_in_group[1:]:
                uf_elec.union(k0, _snap_pt(p["x"], p["y"], coord_tol_mm))
        for p in pins_in_group:
            if p["is_power"] and p["power_net"]:
                pname = p["power_net"]
                pk = _snap_pt(p["x"], p["y"], coord_tol_mm)
                if pname in label_name_anchor:
                    uf_elec.union(pk, label_name_anchor[pname])
                else:
                    label_name_anchor[pname] = pk

    # Collect label names per electrical root.
    root_label_names: dict[Any, set[str]] = defaultdict(set)
    for lname, lroot in label_name_anchor.items():
        root_label_names[uf_elec.find(lroot)].add(lname)

    # Check unconnected pins (neither wired to another pin/label nor marked no_connect).
    unconnected_pins: list[dict[str, Any]] = []
    sch_net_nodes: dict[str, set[tuple[str, str]]] = defaultdict(set)
    sch_pin_sets: dict[Any, set[tuple[str, str]]] = defaultdict(set)

    for rec in pin_coord_records:
        if rec["is_power"]:
            continue
        pkey = _snap_pt(rec["x"], rec["y"], coord_tol_mm)
        eroot = uf_elec.find(pkey)
        lnames = root_label_names.get(eroot, set())
        groot = uf_geom.find(pkey)
        gpins = geom_group_pins.get(groot, [])
        is_nc = pkey in no_connects
        if is_nc:
            continue
        if len(gpins) <= 1 and not lnames:
            unconnected_pins.append({"refdes": rec["refdes"], "pin": rec["pin"]})
            _add(
                "MEDIUM",
                "UNCONNECTED_PIN",
                f"Pin {rec['refdes']}.{rec['pin']} is neither connected nor marked no_connect",
                refdes=rec["refdes"],
                pin=rec["pin"],
            )
            continue
        sch_pin_sets[eroot].add((rec["refdes"], rec["pin"]))
        for ln in lnames:
            sch_net_nodes[ln].add((rec["refdes"], rec["pin"]))

    # 5. Cross-check schematic <-> PCB netlist equivalence.
    netlist_diff: dict[str, Any] = {}
    if netlist is not None:
        exp_nets, exp_ref_pins = _normalize_netlist(netlist)
        sch_refs = set(sch_ref_to_pins.keys())
        exp_refs = set(exp_ref_pins.keys())
        missing_refs = sorted(exp_refs - sch_refs)
        extra_refs = sorted(sch_refs - exp_refs)
        pin_count_mismatches = []
        for ref in sorted(sch_refs & exp_refs):
            s_pins = sch_ref_to_pins[ref]
            e_pins = exp_ref_pins[ref]
            if len(s_pins) < len(e_pins) or (e_pins - s_pins):
                pin_count_mismatches.append(
                    {
                        "refdes": ref,
                        "sch_pin_count": len(s_pins),
                        "netlist_pin_count": len(e_pins),
                        "missing_pins": sorted(e_pins - s_pins),
                    }
                )

        missing_nets = []
        net_member_mismatches = []
        # Build canonical connected-set lookup from schematic.
        sch_groups_by_node: dict[tuple[str, str], frozenset[tuple[str, str]]] = {}
        for members in sch_pin_sets.values():
            fset = frozenset(members)
            for m in members:
                sch_groups_by_node[m] = fset

        for nname, enodes in sorted(exp_nets.items()):
            if len(enodes) < 2 and not nname:
                continue
            snodes = sch_net_nodes.get(nname)
            if snodes is None:
                # Check if topologically equivalent under another name.
                sample = next(iter(enodes))
                topo_group = sch_groups_by_node.get(sample, frozenset())
                if enodes.issubset(topo_group) and len(enodes) >= 2:
                    net_member_mismatches.append(
                        {
                            "net": nname,
                            "issue": "net_name_mismatch",
                            "expected_nodes": sorted(enodes),
                            "schematic_nodes_for_name": [],
                        }
                    )
                else:
                    missing_nets.append(nname)
            elif enodes != snodes:
                net_member_mismatches.append(
                    {
                        "net": nname,
                        "issue": "member_mismatch",
                        "missing_nodes": sorted(enodes - snodes),
                        "extra_nodes": sorted(snodes - enodes),
                    }
                )

        netlist_diff = {
            "missing_refdes": missing_refs,
            "extra_refdes": extra_refs,
            "pin_count_mismatches": pin_count_mismatches,
            "missing_nets": missing_nets,
            "net_mismatches": net_member_mismatches,
        }
        if missing_refs:
            _add("CRITICAL", "NETLIST_MISSING_REFDES", f"Missing in schematic: {missing_refs}", refdes=missing_refs)
        if extra_refs:
            _add("HIGH", "NETLIST_EXTRA_REFDES", f"Extra in schematic: {extra_refs}", refdes=extra_refs)
        if pin_count_mismatches:
            _add(
                "CRITICAL",
                "NETLIST_PIN_MISMATCH",
                f"Pin mismatches on {len(pin_count_mismatches)} component(s)",
                mismatches=pin_count_mismatches,
            )
        if missing_nets:
            _add("HIGH", "NETLIST_MISSING_NETS", f"Missing nets in schematic: {missing_nets}", nets=missing_nets)
        if net_member_mismatches:
            _add(
                "HIGH",
                "NETLIST_NET_MISMATCH",
                f"{len(net_member_mismatches)} net name/membership mismatch(es)",
                mismatches=net_member_mismatches,
            )

    # Optional BOM / CPL refdes parity.
    sch_ref_set = set(sch_ref_to_pins.keys())
    if bom_refdes is not None:
        bom_set = set(bom_refdes)
        if bom_set - sch_ref_set:
            _add("HIGH", "BOM_MISSING_IN_SCH", f"BOM refs missing in schematic: {sorted(bom_set - sch_ref_set)}")
        if sch_ref_set - bom_set:
            _add("MEDIUM", "SCH_MISSING_IN_BOM", f"Schematic refs missing in BOM: {sorted(sch_ref_set - bom_set)}")
    if cpl_refdes is not None:
        cpl_set = set(cpl_refdes)
        if cpl_set - sch_ref_set:
            _add("HIGH", "CPL_MISSING_IN_SCH", f"CPL refs missing in schematic: {sorted(cpl_set - sch_ref_set)}")

    has_fail = any(f["severity"] in ("CRITICAL", "HIGH") for f in findings)
    return {
        "status": "FAIL" if has_fail else "PASS",
        "passed": not has_fail,
        "path": str(path),
        "version": version,
        "counts": {
            "lib_symbols": len(lib_symbols),
            "pinless_lib_symbols": len(pinless_lib_symbols),
            "placed_symbols": len(placed_symbols),
            "component_symbols": len(sch_ref_set),
            "power_symbols": power_sym_count,
            "pins": len(pin_coord_records),
            "wires": len(wires),
            "junctions": len(junctions),
            "no_connects": len(nc_coords),
            "labels": len(labels),
            "floating_labels": len(floating_labels),
            "unconnected_pins": len(unconnected_pins),
        },
        "pinless_lib_symbols": pinless_lib_symbols,
        "floating_labels": floating_labels,
        "unconnected_pins": unconnected_pins,
        "netlist_diff": netlist_diff,
        "findings": findings,
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# SVG Overlap Auditor (handles <text> AND matplotlib <g id="text_*"> paths)
# ---------------------------------------------------------------------------

_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_TRANSFORM_RE = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")
_PATH_TOKEN_RE = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
_NUM_RE = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")

# 2D affine matrix tuple: (a, b, c, d, e, f) representing:
# x' = a*x + c*y + e, y' = b*x + d*y + f
_Mat = tuple[float, float, float, float, float, float]
_IDENTITY: _Mat = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _mat_mul(m1: _Mat, m2: _Mat) -> _Mat:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def _apply_mat(m: _Mat, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def _parse_transform(raw: str | None) -> _Mat:
    if not raw:
        return _IDENTITY
    mat = _IDENTITY
    for name, args_str in _TRANSFORM_RE.findall(raw):
        vals = [float(v) for v in _NUM_RE.findall(args_str)]
        op = name.lower()
        cur: _Mat
        if op == "matrix" and len(vals) >= 6:
            cur = (vals[0], vals[1], vals[2], vals[3], vals[4], vals[5])
        elif op == "translate":
            tx = vals[0] if vals else 0.0
            ty = vals[1] if len(vals) >= 2 else 0.0
            cur = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif op == "scale":
            sx = vals[0] if vals else 1.0
            sy = vals[1] if len(vals) >= 2 else sx
            cur = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif op == "rotate" and vals:
            rad = math.radians(vals[0])
            co, si = math.cos(rad), math.sin(rad)
            rot = (co, si, -si, co, 0.0, 0.0)
            if len(vals) >= 3:
                cx, cy = vals[1], vals[2]
                cur = _mat_mul(_mat_mul((1, 0, 0, 1, cx, cy), rot), (1, 0, 0, 1, -cx, -cy))
            else:
                cur = rot
        elif op == "skewx" and vals:
            cur = (1.0, 0.0, math.tan(math.radians(vals[0])), 1.0, 0.0, 0.0)
        elif op == "skewy" and vals:
            cur = (1.0, math.tan(math.radians(vals[0])), 0.0, 1.0, 0.0, 0.0)
        else:
            continue
        mat = _mat_mul(mat, cur)
    return mat


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_float_attr(val: str | None, default: float = 0.0) -> float:
    if val is None:
        return default
    m = _NUM_RE.search(val)
    return float(m.group(0)) if m else default


def _parse_style(style_str: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not style_str:
        return out
    for part in style_str.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _sample_path_points(d: str) -> tuple[list[tuple[float, float]], bool]:
    """Parse an SVG path ``d`` string into vertex/sample points and ``is_closed`` flag."""
    tokens = _PATH_TOKEN_RE.findall(d or "")
    pts: list[tuple[float, float]] = []
    cx, cy = 0.0, 0.0
    sx, sy = 0.0, 0.0
    cmd = ""
    closed = False
    i = 0
    n = len(tokens)

    def _next_float() -> float:
        nonlocal i
        val = float(tokens[i])
        i += 1
        return val

    while i < n:
        tok = tokens[i]
        if tok.isalpha():
            cmd = tok
            i += 1
            if cmd in ("Z", "z"):
                closed = True
                cx, cy = sx, sy
                continue
        if not cmd:
            break
        try:
            if cmd == "M":
                cx, cy = _next_float(), _next_float()
                sx, sy = cx, cy
                pts.append((cx, cy))
                cmd = "L"
            elif cmd == "m":
                cx += _next_float()
                cy += _next_float()
                sx, sy = cx, cy
                pts.append((cx, cy))
                cmd = "l"
            elif cmd == "L":
                cx, cy = _next_float(), _next_float()
                pts.append((cx, cy))
            elif cmd == "l":
                cx += _next_float()
                cy += _next_float()
                pts.append((cx, cy))
            elif cmd == "H":
                cx = _next_float()
                pts.append((cx, cy))
            elif cmd == "h":
                cx += _next_float()
                pts.append((cx, cy))
            elif cmd == "V":
                cy = _next_float()
                pts.append((cx, cy))
            elif cmd == "v":
                cy += _next_float()
                pts.append((cx, cy))
            elif cmd == "C":
                x1, y1, x2, y2, x, y = (_next_float() for _ in range(6))
                pts.extend(((x1, y1), (x2, y2), (x, y)))
                cx, cy = x, y
            elif cmd == "c":
                x1, y1, x2, y2, x, y = (_next_float() for _ in range(6))
                pts.extend(((cx + x1, cy + y1), (cx + x2, cy + y2), (cx + x, cy + y)))
                cx, cy = cx + x, cy + y
            elif cmd == "S":
                x2, y2, x, y = (_next_float() for _ in range(4))
                pts.extend(((x2, y2), (x, y)))
                cx, cy = x, y
            elif cmd == "s":
                x2, y2, x, y = (_next_float() for _ in range(4))
                pts.extend(((cx + x2, cy + y2), (cx + x, cy + y)))
                cx, cy = cx + x, cy + y
            elif cmd == "Q":
                x1, y1, x, y = (_next_float() for _ in range(4))
                pts.extend(((x1, y1), (x, y)))
                cx, cy = x, y
            elif cmd == "q":
                x1, y1, x, y = (_next_float() for _ in range(4))
                pts.extend(((cx + x1, cy + y1), (cx + x, cy + y)))
                cx, cy = cx + x, cy + y
            elif cmd == "T":
                x, y = _next_float(), _next_float()
                pts.append((x, y))
                cx, cy = x, y
            elif cmd == "t":
                cx += _next_float()
                cy += _next_float()
                pts.append((cx, cy))
            elif cmd in ("A", "a"):
                _rx, _ry, _rot, _laf, _sf = (_next_float() for _ in range(5))
                x, y = _next_float(), _next_float()
                if cmd == "a":
                    cx += x
                    cy += y
                else:
                    cx, cy = x, y
                pts.append((cx, cy))
            else:
                i += 1
        except (IndexError, ValueError):
            break
    return pts, closed


def _bbox_of_points(pts: Sequence[tuple[float, float]]) -> tuple[float, float, float, float] | None:
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _union_bbox(boxes: Sequence[tuple[float, float, float, float]]) -> tuple[float, float, float, float] | None:
    if not boxes:
        return None
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _overlap_dims(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> tuple[float, float]:
    ow = min(a[2], b[2]) - max(a[0], b[0])
    oh = min(a[3], b[3]) - max(a[1], b[1])
    return (max(0.0, ow), max(0.0, oh))


def _is_axis_aligned_rect_path(pts: Sequence[tuple[float, float]], closed: bool, tol: float = 0.75) -> bool:
    """Return True if path points form a closed axis-aligned rectangular border."""
    if len(pts) < 4:
        return False
    # Check closure either by explicit Z or matching start/end point.
    if not closed and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) > tol:
        return False
    bb = _bbox_of_points(pts)
    if bb is None:
        return False
    x0, y0, x1, y1 = bb
    if x1 - x0 < 1e-3 or y1 - y0 < 1e-3:
        return False
    for px, py in pts:
        on_edge = (
            abs(px - x0) <= tol
            or abs(px - x1) <= tol
            or abs(py - y0) <= tol
            or abs(py - y1) <= tol
        )
        if not on_edge:
            return False
    return True


def _text_hits_box_edge(
    tb: tuple[float, float, float, float],
    bb: tuple[float, float, float, float],
    tol: float,
) -> str | None:
    """Return which edge of border box ``bb`` is crossed by text box ``tb``, if any."""
    tx0, ty0, tx1, ty1 = tb
    bx0, by0, bx1, by1 = bb
    # Quick disjoint reject.
    if tx1 < bx0 + tol or tx0 > bx1 - tol or ty1 < by0 + tol or ty0 > by1 - tol:
        return None
    # Strictly inside with margin does not cross an edge.
    if tx0 > bx0 + tol and tx1 < bx1 - tol and ty0 > by0 + tol and ty1 < by1 - tol:
        return None
    edges = []
    if tx0 < bx0 - tol < tx1 - tol and ty1 > by0 + tol and ty0 < by1 - tol:
        edges.append("left")
    if tx0 + tol < bx1 - tol < tx1 and ty1 > by0 + tol and ty0 < by1 - tol:
        edges.append("right")
    if ty0 < by0 - tol < ty1 - tol and tx1 > bx0 + tol and tx0 < bx1 - tol:
        edges.append("top")
    if ty0 + tol < by1 - tol < ty1 and tx1 > bx0 + tol and tx0 < bx1 - tol:
        edges.append("bottom")
    return ",".join(edges) if edges else None


def audit_svg_overlaps(
    svg_path: str | Path,
    *,
    viewbox_margin_px: float = 0.0,
    text_overlap_tol_px: float = 0.5,
    border_overlap_tol_px: float = 0.5,
    min_box_dim_px: float = 15.0,
    ignore_background_rect: bool = True,
    expected_refdes: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Audit vector SVG for text-text overlaps, border crossings, and viewBox clipping.

    Handles both standard ``<text>`` elements and path-converted glyph groups
    such as matplotlib/schemdraw ``<g id="text_*">`` (inline ``<path>`` or
    ``<use href="#glyph">`` referencing ``<defs>``).
    """
    path = Path(svg_path)
    if not path.exists():
        return {
            "status": "UNKNOWN",
            "passed": False,
            "path": str(path),
            "text_elements": 0,
            "glyph_text_groups": 0,
            "border_boxes": 0,
            "text_overlaps": [],
            "border_collisions": [],
            "viewbox_clips": [],
            "findings": [{"severity": "CRITICAL", "code": "SVG_MISSING", "message": f"File not found: {path}"}],
        }

    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except Exception as exc:
        return {
            "status": "UNKNOWN",
            "passed": False,
            "path": str(path),
            "text_elements": 0,
            "glyph_text_groups": 0,
            "border_boxes": 0,
            "text_overlaps": [],
            "border_collisions": [],
            "viewbox_clips": [],
            "findings": [{"severity": "CRITICAL", "code": "SVG_PARSE_ERROR", "message": str(exc)}],
        }

    # Parse viewBox (or width/height fallback).
    vb_raw = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    viewbox: tuple[float, float, float, float] | None = None
    if vb_raw:
        nums = [float(v) for v in _NUM_RE.findall(vb_raw)]
        if len(nums) == 4:
            viewbox = (nums[0], nums[1], nums[0] + nums[2], nums[1] + nums[3])
    elif "width" in root.attrib and "height" in root.attrib:
        w = _parse_float_attr(root.attrib.get("width"))
        h = _parse_float_attr(root.attrib.get("height"))
        if w > 0 and h > 0:
            viewbox = (0.0, 0.0, w, h)

    # Index <defs> path points (applying any per-path transform, e.g., matplotlib scale(0.015625)).
    defs_paths: dict[str, list[tuple[float, float]]] = {}
    for elem in root.iter():
        if _local_tag(elem.tag) == "defs":
            def_base = _parse_transform(elem.attrib.get("transform"))
            for child in elem.iter():
                cid = child.attrib.get("id")
                if not cid:
                    continue
                if _local_tag(child.tag) == "path" and "d" in child.attrib:
                    pts, _ = _sample_path_points(child.attrib["d"])
                    if pts:
                        pmat = _mat_mul(def_base, _parse_transform(child.attrib.get("transform")))
                        defs_paths[cid] = [_apply_mat(pmat, x, y) for x, y in pts]

    text_boxes: list[dict[str, Any]] = []
    border_boxes: list[dict[str, Any]] = []
    std_text_count = 0
    glyph_group_count = 0
    seen_text_strings: list[str] = []

    def _collect_group_glyph_points(node: ET.Element, ctm: _Mat) -> list[tuple[float, float]]:
        pts_all: list[tuple[float, float]] = []
        tag = _local_tag(node.tag)
        if tag in ("defs", "clipPath", "metadata"):
            return pts_all
        node_mat = _mat_mul(ctm, _parse_transform(node.attrib.get("transform")))
        if tag == "path" and "d" in node.attrib:
            raw_pts, _ = _sample_path_points(node.attrib["d"])
            for x, y in raw_pts:
                pts_all.append(_apply_mat(node_mat, x, y))
        elif tag == "use":
            href = node.attrib.get("href") or node.attrib.get(_XLINK_HREF) or ""
            ref_id = href[1:] if href.startswith("#") else href
            gpts = defs_paths.get(ref_id)
            if gpts:
                ux = _parse_float_attr(node.attrib.get("x"), 0.0)
                uy = _parse_float_attr(node.attrib.get("y"), 0.0)
                use_mat = _mat_mul(node_mat, (1.0, 0.0, 0.0, 1.0, ux, uy))
                for x, y in gpts:
                    pts_all.append(_apply_mat(use_mat, x, y))
        elif tag == "rect":
            rx = _parse_float_attr(node.attrib.get("x"), 0.0)
            ry = _parse_float_attr(node.attrib.get("y"), 0.0)
            rw = _parse_float_attr(node.attrib.get("width"), 0.0)
            rh = _parse_float_attr(node.attrib.get("height"), 0.0)
            for cx, cy in ((rx, ry), (rx + rw, ry), (rx + rw, ry + rh), (rx, ry + rh)):
                pts_all.append(_apply_mat(node_mat, cx, cy))
        for child in node:
            pts_all.extend(_collect_group_glyph_points(child, node_mat))
        return pts_all

    def _walk(node: ET.Element, ctm: _Mat, inherited_font_size: float) -> None:
        nonlocal std_text_count, glyph_group_count
        tag = _local_tag(node.tag)
        if tag in ("defs", "clipPath", "metadata", "title", "desc"):
            return
        style = _parse_style(node.attrib.get("style"))
        cur_font_size = inherited_font_size
        fs_raw = style.get("font-size") or node.attrib.get("font-size")
        if fs_raw:
            parsed_fs = _parse_float_attr(fs_raw, inherited_font_size)
            if parsed_fs > 0:
                cur_font_size = parsed_fs

        node_mat = _mat_mul(ctm, _parse_transform(node.attrib.get("transform")))
        nid = node.attrib.get("id", "")
        nclass = node.attrib.get("class", "")

        # Detect path-converted glyph text group (e.g. matplotlib/schemdraw id="text_12").
        if tag == "g" and (nid.startswith("text_") or nid == "text" or "text" in nclass.split()):
            # Avoid double-counting if it wraps a standard <text> element directly.
            has_std_text = any(_local_tag(ch.tag) == "text" for ch in node.iter())
            if not has_std_text:
                pts = _collect_group_glyph_points(node, ctm)
                bb = _bbox_of_points(pts)
                if bb is not None and (bb[2] - bb[0] > 0.1 or bb[3] - bb[1] > 0.1):
                    glyph_group_count += 1
                    label_hint = ""
                    for ch in node:
                        if isinstance(ch.text, str) and ch.text.strip():
                            label_hint = ch.text.strip()
                            break
                    text_boxes.append(
                        {
                            "id": nid or f"glyph_text_{glyph_group_count}",
                            "kind": "glyph_group",
                            "text": label_hint,
                            "bbox": tuple(round(v, 3) for v in bb),
                        }
                    )
                    return

        if tag == "text":
            raw_text = "".join(node.itertext()).strip()
            if raw_text:
                std_text_count += 1
                seen_text_strings.append(raw_text)
                tx = _parse_float_attr(node.attrib.get("x"), 0.0)
                ty = _parse_float_attr(node.attrib.get("y"), 0.0)
                anchor = style.get("text-anchor") or node.attrib.get("text-anchor") or "start"
                width_est = max(cur_font_size * 0.55, len(raw_text) * cur_font_size * 0.58)
                height_est = cur_font_size * 0.95
                if anchor == "middle":
                    lx0, lx1 = tx - width_est / 2.0, tx + width_est / 2.0
                elif anchor == "end":
                    lx0, lx1 = tx - width_est, tx
                else:
                    lx0, lx1 = tx, tx + width_est
                ly0, ly1 = ty - height_est * 0.85, ty + height_est * 0.15
                corners = [
                    _apply_mat(node_mat, lx0, ly0),
                    _apply_mat(node_mat, lx1, ly0),
                    _apply_mat(node_mat, lx1, ly1),
                    _apply_mat(node_mat, lx0, ly1),
                ]
                bb = _bbox_of_points(corners)
                if bb is not None:
                    text_boxes.append(
                        {
                            "id": nid or f"text_{std_text_count}",
                            "kind": "text",
                            "text": raw_text,
                            "bbox": tuple(round(v, 3) for v in bb),
                        }
                    )
            return

        if tag == "rect":
            rx = _parse_float_attr(node.attrib.get("x"), 0.0)
            ry = _parse_float_attr(node.attrib.get("y"), 0.0)
            rw = _parse_float_attr(node.attrib.get("width"), 0.0)
            rh = _parse_float_attr(node.attrib.get("height"), 0.0)
            stroke = style.get("stroke", node.attrib.get("stroke", "none")).lower()
            if rw >= min_box_dim_px and rh >= min_box_dim_px and stroke not in ("none", ""):
                corners = [
                    _apply_mat(node_mat, rx, ry),
                    _apply_mat(node_mat, rx + rw, ry),
                    _apply_mat(node_mat, rx + rw, ry + rh),
                    _apply_mat(node_mat, rx, ry + rh),
                ]
                bb = _bbox_of_points(corners)
                if bb is not None:
                    is_bg = False
                    if ignore_background_rect and viewbox is not None:
                        vbw, vbh = viewbox[2] - viewbox[0], viewbox[3] - viewbox[1]
                        if (bb[2] - bb[0]) >= 0.96 * vbw and (bb[3] - bb[1]) >= 0.96 * vbh:
                            is_bg = True
                    if not is_bg:
                        border_boxes.append(
                            {
                                "id": nid or f"rect_{len(border_boxes) + 1}",
                                "kind": "rect",
                                "bbox": tuple(round(v, 3) for v in bb),
                            }
                        )

        if tag == "path" and "d" in node.attrib:
            stroke = style.get("stroke", node.attrib.get("stroke", "")).lower()
            # Closed outlined paths form drawn block frames.
            if stroke not in ("none", ""):
                raw_pts, closed = _sample_path_points(node.attrib["d"])
                xpts = [_apply_mat(node_mat, x, y) for x, y in raw_pts]
                bb = _bbox_of_points(xpts)
                if (
                    bb is not None
                    and (bb[2] - bb[0]) >= min_box_dim_px
                    and (bb[3] - bb[1]) >= min_box_dim_px
                    and _is_axis_aligned_rect_path(xpts, closed)
                ):
                    is_bg = False
                    if ignore_background_rect and viewbox is not None:
                        vbw, vbh = viewbox[2] - viewbox[0], viewbox[3] - viewbox[1]
                        if (bb[2] - bb[0]) >= 0.96 * vbw and (bb[3] - bb[1]) >= 0.96 * vbh:
                            is_bg = True
                    if not is_bg:
                        border_boxes.append(
                            {
                                "id": nid or f"path_box_{len(border_boxes) + 1}",
                                "kind": "closed_path",
                                "bbox": tuple(round(v, 3) for v in bb),
                            }
                        )

        for child in node:
            _walk(child, node_mat, cur_font_size)

    _walk(root, _IDENTITY, 12.0)

    text_overlaps: list[dict[str, Any]] = []
    for i in range(len(text_boxes)):
        a = text_boxes[i]
        for j in range(i + 1, len(text_boxes)):
            b = text_boxes[j]
            ow, oh = _overlap_dims(a["bbox"], b["bbox"])
            if ow > text_overlap_tol_px and oh > text_overlap_tol_px:
                text_overlaps.append(
                    {
                        "a_id": a["id"],
                        "b_id": b["id"],
                        "a_text": a["text"],
                        "b_text": b["text"],
                        "a_bbox": a["bbox"],
                        "b_bbox": b["bbox"],
                        "overlap_w_px": round(ow, 3),
                        "overlap_h_px": round(oh, 3),
                        "overlap_area_px2": round(ow * oh, 3),
                    }
                )

    border_collisions: list[dict[str, Any]] = []
    for tb in text_boxes:
        for bb in border_boxes:
            edge = _text_hits_box_edge(tb["bbox"], bb["bbox"], border_overlap_tol_px)
            if edge:
                border_collisions.append(
                    {
                        "text_id": tb["id"],
                        "text": tb["text"],
                        "text_bbox": tb["bbox"],
                        "box_id": bb["id"],
                        "box_bbox": bb["bbox"],
                        "edges": edge,
                    }
                )

    viewbox_clips: list[dict[str, Any]] = []
    if viewbox is not None:
        vx0, vy0, vx1, vy1 = viewbox
        for tb in text_boxes:
            tx0, ty0, tx1, ty1 = tb["bbox"]
            sides = []
            if tx0 < vx0 - viewbox_margin_px:
                sides.append("left")
            if tx1 > vx1 + viewbox_margin_px:
                sides.append("right")
            if ty0 < vy0 - viewbox_margin_px:
                sides.append("top")
            if ty1 > vy1 + viewbox_margin_px:
                sides.append("bottom")
            if sides:
                viewbox_clips.append(
                    {
                        "text_id": tb["id"],
                        "text": tb["text"],
                        "text_bbox": tb["bbox"],
                        "viewbox": viewbox,
                        "clipped_sides": sides,
                    }
                )

    findings: list[dict[str, Any]] = []
    for ov in text_overlaps:
        findings.append(
            {
                "severity": "HIGH",
                "code": "SVG_TEXT_OVERLAP",
                "message": (
                    f"Text overlap between {ov['a_id']!r} and {ov['b_id']!r} "
                    f"({ov['overlap_w_px']}x{ov['overlap_h_px']} px)"
                ),
                "detail": ov,
            }
        )
    for bc in border_collisions:
        findings.append(
            {
                "severity": "MEDIUM",
                "code": "SVG_TEXT_BORDER_COLLISION",
                "message": f"Text {bc['text_id']!r} crosses {bc['edges']} edge of box {bc['box_id']!r}",
                "detail": bc,
            }
        )
    for vc in viewbox_clips:
        findings.append(
            {
                "severity": "HIGH",
                "code": "SVG_VIEWBOX_CLIP",
                "message": f"Text {vc['text_id']!r} clipped on {vc['clipped_sides']} outside viewBox",
                "detail": vc,
            }
        )

    missing_refdes: list[str] = []
    if expected_refdes is not None:
        if std_text_count == 0 and glyph_group_count > 0:
            findings.append(
                {
                    "severity": "INFO",
                    "code": "SVG_PATH_TEXT_UNVERIFIABLE_STRINGS",
                    "message": (
                        "SVG contains path-converted glyph text only; refdes string presence "
                        "cannot be confirmed from glyph paths alone."
                    ),
                }
            )
        else:
            joined = " ".join(seen_text_strings)
            for ref in expected_refdes:
                if not re.search(rf"(?<![A-Za-z0-9_]){re.escape(str(ref))}(?![A-Za-z0-9_])", joined):
                    missing_refdes.append(str(ref))
            if missing_refdes:
                findings.append(
                    {
                        "severity": "HIGH",
                        "code": "SVG_MISSING_REFDES",
                        "message": f"Expected refdes missing from SVG text: {missing_refdes}",
                        "detail": {"missing_refdes": missing_refdes},
                    }
                )

    has_fail = bool(text_overlaps or viewbox_clips or missing_refdes or border_collisions)
    return {
        "status": "FAIL" if has_fail else "PASS",
        "passed": not has_fail,
        "path": str(path),
        "viewbox": viewbox,
        "text_elements": std_text_count,
        "glyph_text_groups": glyph_group_count,
        "border_boxes": len(border_boxes),
        "text_overlaps": text_overlaps,
        "border_collisions": border_collisions,
        "viewbox_clips": viewbox_clips,
        "missing_refdes": missing_refdes,
        "findings": findings,
    }
