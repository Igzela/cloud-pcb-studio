"""Board-agnostic, role- and attribute-driven Electrical Rule Checks (ERC).

Operates exclusively on abstract component roles, pin electrical types,
component/net attributes, and net connectivity graphs — zero project-specific
reference designators, net names, or coordinates.
"""

from __future__ import annotations

from collections import defaultdict, deque
import math
from typing import Any, Iterable, Mapping, Sequence

_PASS_THROUGH_ROLES = frozenset(
    {"fuse", "ptc", "polyfuse", "ferrite", "ferrite_bead", "shunt", "jumper_closed", "zero_ohm"}
)

_ISOLATION_ROLES = frozenset(
    {
        "diode",
        "schottky",
        "flyback_diode",
        "fast_diode",
        "ideal_diode",
        "power_mux",
        "load_switch",
        "switch",
        "jumper",
        "relay",
        "mosfet",
        "nmos",
        "pmos",
        "fet",
        "bjt",
        "transistor",
        "ldo",
        "regulator",
        "linear_regulator",
        "buck",
        "boost",
        "dc_dc",
        "tvs",
    }
)

_POWER_INPUT_ROLES = frozenset({"power_input", "usb_power", "dc_input", "ac_dc_input", "battery_input"})
_INDUCTIVE_ROLES = frozenset(
    {"inductive_load", "motor", "pump", "relay", "relay_coil", "coil", "solenoid", "inductive_buzzer"}
)
_FET_ROLES = frozenset({"mosfet", "nmos", "pmos", "fet"})
_SWITCH_ROLES = frozenset({"mosfet", "nmos", "pmos", "fet", "bjt", "npn", "pnp", "transistor"})
_DIODE_ROLES = frozenset({"diode", "schottky", "flyback_diode", "fast_diode", "rectifier", "tvs"})
_IC_ROLES = frozenset({"ic", "mcu", "soc", "fpga", "opamp", "adc", "dac", "sensor_ic", "controller"})
_LDO_ROLES = frozenset({"ldo", "regulator", "linear_regulator"})
_OPEN_DRAIN_NET_ROLES = frozenset({"open_drain", "i2c_scl", "i2c_sda", "i2c", "one_wire", "smbus"})
_OPEN_DRAIN_PIN_ROLES = frozenset({"open_drain", "scl", "sda", "i2c_scl", "i2c_sda", "smbus_clk", "smbus_dat"})
_GROUND_ROLES = frozenset({"gnd", "ground", "vss", "return", "ref", "agnd", "dgnd", "pgnd"})
_SUPPLY_PIN_ROLES = frozenset({"vdd", "vdda", "vcc", "avdd", "dvdd", "vddio", "vin", "supply", "power"})


def _finding(severity: str, rule: str, message: str, **detail: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"severity": severity, "rule": rule, "message": message}
    if detail:
        out["detail"] = detail
    return out


def _norm_comp(raw: Mapping[str, Any]) -> dict[str, Any]:
    ref = str(raw.get("refdes", raw.get("ref", "")))
    role = str(raw.get("role", raw.get("category", ""))).strip().lower()
    attrs = dict(raw.get("attrs", raw.get("attributes", {})) or {})
    pins_raw = raw.get("pins", raw.get("pads", [])) or []
    pins: list[dict[str, Any]] = []
    if isinstance(pins_raw, Mapping):
        for pnum, pinfo in pins_raw.items():
            if isinstance(pinfo, Mapping):
                p = dict(pinfo)
                p.setdefault("number", str(pnum))
                pins.append(p)
            else:
                pins.append({"number": str(pnum), "net": str(pinfo) if pinfo else None})
    else:
        for pinfo in pins_raw:
            if isinstance(pinfo, Mapping):
                p = dict(pinfo)
                p["number"] = str(p.get("number", p.get("pin", "")))
                pins.append(p)
            else:
                pins.append({"number": str(pinfo)})
    return {
        "refdes": ref,
        "role": role,
        "value": str(raw.get("value", "")),
        "footprint": str(raw.get("footprint", "")),
        "lcsc": str(raw.get("lcsc", "")),
        "mpn": str(raw.get("mpn", "")),
        "attrs": attrs,
        "pins": pins,
    }


def _norm_graph(
    components: Sequence[Mapping[str, Any]],
    nets: Sequence[Mapping[str, Any]] | Mapping[str, Any] | None,
) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    dict[str, list[tuple[str, str]]],
    dict[tuple[str, str], str],
    dict[str, set[str]],
]:
    comp_map: dict[str, dict[str, Any]] = {}
    for raw in components:
        c = _norm_comp(raw)
        comp_map[c["refdes"]] = c

    net_meta: dict[str, dict[str, Any]] = {}
    net_nodes: dict[str, list[tuple[str, str]]] = defaultdict(list)
    pin_to_net: dict[tuple[str, str], str] = {}
    comp_nets: dict[str, set[str]] = defaultdict(set)

    def _register(net_name: str, ref: str, pin: str) -> None:
        key = (ref, pin)
        if key not in net_nodes[net_name]:
            net_nodes[net_name].append(key)
        pin_to_net[key] = net_name
        comp_nets[ref].add(net_name)

    if isinstance(nets, Mapping):
        for nname, raw_nodes in nets.items():
            ns = str(nname)
            net_meta.setdefault(ns, {})
            if isinstance(raw_nodes, Sequence):
                for entry in raw_nodes:
                    if isinstance(entry, Mapping):
                        _register(ns, str(entry.get("refdes", entry.get("ref", ""))), str(entry.get("pin", entry.get("number", ""))))
                    elif isinstance(entry, (list, tuple)) and len(entry) == 2:
                        _register(ns, str(entry[0]), str(entry[1]))
    elif isinstance(nets, Sequence):
        for nraw in nets:
            if not isinstance(nraw, Mapping):
                continue
            ns = str(nraw.get("name", nraw.get("net", "")))
            if not ns:
                continue
            meta = dict(nraw)
            meta.pop("nodes", None)
            meta.pop("pins", None)
            net_meta[ns] = meta
            for entry in nraw.get("nodes", nraw.get("pins", [])) or []:
                if isinstance(entry, Mapping):
                    _register(ns, str(entry.get("refdes", entry.get("ref", ""))), str(entry.get("pin", entry.get("number", ""))))
                elif isinstance(entry, (list, tuple)) and len(entry) == 2:
                    _register(ns, str(entry[0]), str(entry[1]))

    # Merge pin-level ``net`` annotations if present.
    for ref, comp in comp_map.items():
        for pin in comp["pins"]:
            pnet = pin.get("net")
            if pnet:
                _register(str(pnet), ref, str(pin["number"]))
                net_meta.setdefault(str(pnet), {})

    return comp_map, net_meta, dict(net_nodes), pin_to_net, dict(comp_nets)


def _pin_role(pin: Mapping[str, Any]) -> str:
    return str(pin.get("role", "")).strip().lower()


def _pin_name(pin: Mapping[str, Any]) -> str:
    return str(pin.get("name", "")).strip().lower()


def _pin_etype(pin: Mapping[str, Any]) -> str:
    return str(pin.get("electrical_type", pin.get("type", ""))).strip().lower()


def _identify_ground_nets(
    comp_map: Mapping[str, dict[str, Any]],
    net_meta: Mapping[str, dict[str, Any]],
    pin_to_net: Mapping[tuple[str, str], str],
    explicit_ground_nets: Iterable[str] | None = None,
) -> set[str]:
    gnd: set[str] = set(explicit_ground_nets or ())
    for nname, meta in net_meta.items():
        nrole = str(meta.get("role", "")).strip().lower()
        if nrole in _GROUND_ROLES or meta.get("is_ground") is True:
            gnd.add(nname)
    for ref, comp in comp_map.items():
        for pin in comp["pins"]:
            pnum = str(pin["number"])
            if _pin_role(pin) in _GROUND_ROLES or _pin_name(pin) in _GROUND_ROLES:
                net = pin_to_net.get((ref, pnum))
                if net:
                    gnd.add(net)
    return gnd


def _identify_power_nets(
    comp_map: Mapping[str, dict[str, Any]],
    net_meta: Mapping[str, dict[str, Any]],
    pin_to_net: Mapping[tuple[str, str], str],
    ground_nets: set[str],
) -> set[str]:
    pwr: set[str] = set()
    for nname, meta in net_meta.items():
        if nname in ground_nets:
            continue
        nrole = str(meta.get("role", "")).strip().lower()
        if nrole in {"power", "supply", "logic_rail", "rail", "vbus", "vin"} or meta.get("is_power") is True:
            pwr.add(nname)
        elif meta.get("voltage_v") is not None and float(meta["voltage_v"]) > 0:
            pwr.add(nname)
    for ref, comp in comp_map.items():
        for pin in comp["pins"]:
            net = pin_to_net.get((ref, str(pin["number"])))
            if not net or net in ground_nets:
                continue
            if _pin_etype(pin) in {"power_in", "power_out"} or _pin_role(pin) in _SUPPLY_PIN_ROLES:
                pwr.add(net)
    return pwr


def _component_resistance(comp: Mapping[str, Any]) -> float | None:
    attrs = comp["attrs"]
    for key in ("resistance_ohm", "value_ohm", "r_ohm"):
        if key in attrs and attrs[key] is not None:
            return float(attrs[key])
    return None


def _is_transparent_series(comp: Mapping[str, Any]) -> bool:
    role = comp["role"]
    if role in _PASS_THROUGH_ROLES:
        return True
    if role == "resistor":
        r = _component_resistance(comp)
        if r is not None and r <= 1.0:
            return True
    return False


def _other_net_of_two_pin(
    comp: Mapping[str, Any],
    pin_to_net: Mapping[tuple[str, str], str],
    start_net: str,
) -> str | None:
    nets = [pin_to_net.get((comp["refdes"], str(p["number"]))) for p in comp["pins"]]
    unique = [n for n in dict.fromkeys(nets) if n]
    if len(unique) == 2:
        return unique[1] if unique[0] == start_net else unique[0]
    return None


def _collect_two_pin_nets(
    comp: Mapping[str, Any],
    pin_to_net: Mapping[tuple[str, str], str],
) -> list[str]:
    nets = []
    for p in comp["pins"]:
        n = pin_to_net.get((comp["refdes"], str(p["number"])))
        if n and n not in nets:
            nets.append(n)
    return nets


def check_dual_supply_backfeed(
    components: Sequence[Mapping[str, Any]],
    nets: Sequence[Mapping[str, Any]] | Mapping[str, Any],
    *,
    ground_nets: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Flag 2+ power-input ports sharing a power rail without isolating devices."""
    comp_map, net_meta, net_nodes, pin_to_net, _ = _norm_graph(components, nets)
    gnds = _identify_ground_nets(comp_map, net_meta, pin_to_net, ground_nets)

    power_ports: list[dict[str, Any]] = [
        c for c in comp_map.values() if c["role"] in _POWER_INPUT_ROLES or c["attrs"].get("is_power_port") is True
    ]
    findings: list[dict[str, Any]] = []

    def _port_supply_nets(port: Mapping[str, Any]) -> set[str]:
        out: set[str] = set()
        for pin in port["pins"]:
            net = pin_to_net.get((port["refdes"], str(pin["number"])))
            if not net or net in gnds:
                continue
            pr = _pin_role(pin)
            pt = _pin_etype(pin)
            if pr in {"cc", "data", "shield", "nc", "d_p", "d_n", "dp", "dm"} or pt == "no_connect":
                continue
            if pr in {"power", "supply", "vbus", "vin", "pos", "anode", "+"} or pt in {"power_out", "power_in"}:
                out.add(net)
            elif not pr:
                out.add(net)
        return out

    # Track which conductive domain (crossing pass-through parts only) each port reaches.
    port_domains: list[tuple[str, set[str]]] = []
    for port in power_ports:
        starts = _port_supply_nets(port)
        if not starts:
            continue
        visited: set[str] = set()
        q: deque[str] = deque(starts)
        while q:
            cur = q.popleft()
            if cur in visited or cur in gnds:
                continue
            visited.add(cur)
            for ref, _pnum in net_nodes.get(cur, ()):
                comp = comp_map.get(ref)
                if comp and _is_transparent_series(comp):
                    nxt = _other_net_of_two_pin(comp, pin_to_net, cur)
                    if nxt and nxt not in visited and nxt not in gnds:
                        q.append(nxt)
        port_domains.append((port["refdes"], visited))

        # Check reverse-polarity protection on unkeyed external power ports.
        if port["attrs"].get("keyed") is False:
            has_series_isolation = False
            for start_net in starts:
                for ref, _pnum in net_nodes.get(start_net, ()):
                    if ref == port["refdes"]:
                        continue
                    c = comp_map.get(ref)
                    if c and c["role"] in {"diode", "schottky", "ideal_diode", "power_mux", "pmos", "mosfet"}:
                        other = _other_net_of_two_pin(c, pin_to_net, start_net) if len(c["pins"]) == 2 else "multi"
                        if other and other not in gnds:
                            has_series_isolation = True
                            break
            if not has_series_isolation:
                findings.append(
                    _finding(
                        "HIGH",
                        "UNKEYED_POWER_NO_REVERSE_POLARITY",
                        f"Unkeyed power input {port['refdes']!r} lacks series reverse-polarity protection",
                        refdes=port["refdes"],
                        nets=sorted(starts),
                    )
                )

    reported_pairs: set[tuple[str, str]] = set()
    for i in range(len(port_domains)):
        ref_a, dom_a = port_domains[i]
        for j in range(i + 1, len(port_domains)):
            ref_b, dom_b = port_domains[j]
            shared = sorted(dom_a & dom_b)
            if shared:
                pair = tuple(sorted((ref_a, ref_b)))
                if pair not in reported_pairs:
                    reported_pairs.add(pair)
                    findings.append(
                        _finding(
                            "CRITICAL",
                            "DUAL_SUPPLY_BACKFEED",
                            f"Power inputs {ref_a!r} and {ref_b!r} share rail(s) {shared} "
                            f"without isolating diode/OR-ing/switch/jumper",
                            ports=[ref_a, ref_b],
                            shared_nets=shared,
                        )
                    )
    return findings


def check_inductive_flyback(
    components: Sequence[Mapping[str, Any]],
    nets: Sequence[Mapping[str, Any]] | Mapping[str, Any],
    *,
    ground_nets: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Flag inductive actuator outputs driven by a transistor/MOSFET without antiparallel clamp diode."""
    comp_map, net_meta, net_nodes, pin_to_net, _ = _norm_graph(components, nets)
    gnds = _identify_ground_nets(comp_map, net_meta, pin_to_net, ground_nets)
    findings: list[dict[str, Any]] = []

    for comp in comp_map.values():
        if comp["role"] not in _INDUCTIVE_ROLES and comp["attrs"].get("inductive") is not True:
            continue
        load_nets = _collect_two_pin_nets(comp, pin_to_net)
        if len(load_nets) != 2:
            continue
        na, nb = load_nets

        # Identify whether either side is driven by a transistor/MOSFET drain/collector.
        switched_net: str | None = None
        supply_net: str | None = None
        driver_ref: str | None = None
        for cand_sw, cand_sup in ((na, nb), (nb, na)):
            for ref, pnum in net_nodes.get(cand_sw, ()):
                drv = comp_map.get(ref)
                if not drv or drv["role"] not in _SWITCH_ROLES:
                    continue
                pin = next((p for p in drv["pins"] if str(p["number"]) == pnum), {})
                pr = _pin_role(pin)
                pn = _pin_name(pin)
                if pr in {"drain", "collector", "output"} or pn in {"d", "drain", "c", "collector"} or not pr:
                    if cand_sw not in gnds:
                        switched_net = cand_sw
                        supply_net = cand_sup
                        driver_ref = ref
                        break
            if switched_net:
                break

        if not switched_net or not supply_net:
            continue

        clamp_diode: dict[str, Any] | None = None
        for ref, _pnum in net_nodes.get(switched_net, ()):
            d = comp_map.get(ref)
            if not d or d["role"] not in _DIODE_ROLES:
                continue
            dnets = set(_collect_two_pin_nets(d, pin_to_net))
            if {switched_net, supply_net}.issubset(dnets):
                clamp_diode = d
                break

        if clamp_diode is None:
            findings.append(
                _finding(
                    "CRITICAL",
                    "MISSING_FLYBACK_DIODE",
                    f"Inductive load {comp['refdes']!r} (switched by {driver_ref!r} on {switched_net!r}) "
                    f"lacks antiparallel clamp diode to {supply_net!r}",
                    load=comp["refdes"],
                    driver=driver_ref,
                    switched_net=switched_net,
                    supply_net=supply_net,
                )
            )
        else:
            # Verify orientation when cathode/anode roles are annotated.
            cathode_nets = {
                pin_to_net.get((clamp_diode["refdes"], str(p["number"])))
                for p in clamp_diode["pins"]
                if _pin_role(p) == "cathode" or _pin_name(p) in {"k", "cathode", "cat"}
            }
            anode_nets = {
                pin_to_net.get((clamp_diode["refdes"], str(p["number"])))
                for p in clamp_diode["pins"]
                if _pin_role(p) == "anode" or _pin_name(p) in {"a", "anode"}
            }
            if cathode_nets and anode_nets:
                if switched_net in cathode_nets and supply_net in anode_nets:
                    findings.append(
                        _finding(
                            "CRITICAL",
                            "FLYBACK_DIODE_REVERSED",
                            f"Clamp diode {clamp_diode['refdes']!r} across {comp['refdes']!r} "
                            f"is forward-biased (reversed cathode/anode)",
                            load=comp["refdes"],
                            diode=clamp_diode["refdes"],
                            switched_net=switched_net,
                            supply_net=supply_net,
                        )
                    )
    return findings


def _find_pull_resistor(
    net_name: str,
    target_nets: set[str],
    comp_map: Mapping[str, dict[str, Any]],
    net_nodes: Mapping[str, Sequence[tuple[str, str]]],
    pin_to_net: Mapping[tuple[str, str], str],
    *,
    min_ohm: float = 500.0,
    max_ohm: float = 2_000_000.0,
) -> list[tuple[dict[str, Any], float | None]]:
    hits: list[tuple[dict[str, Any], float | None]] = []
    for ref, _pnum in net_nodes.get(net_name, ()):
        c = comp_map.get(ref)
        if not c or c["role"] != "resistor":
            continue
        other = _other_net_of_two_pin(c, pin_to_net, net_name)
        if not other or other not in target_nets:
            continue
        r = _component_resistance(c)
        if r is None or (min_ohm <= r <= max_ohm):
            hits.append((c, r))
    return hits


def check_gate_pulldown(
    components: Sequence[Mapping[str, Any]],
    nets: Sequence[Mapping[str, Any]] | Mapping[str, Any],
    *,
    ground_nets: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Flag MOSFET/FET gates driven by MCU/IC GPIO without pull-down (or PMOS pull-up) resistor."""
    comp_map, net_meta, net_nodes, pin_to_net, _ = _norm_graph(components, nets)
    gnds = _identify_ground_nets(comp_map, net_meta, pin_to_net, ground_nets)
    pwrs = _identify_power_nets(comp_map, net_meta, pin_to_net, gnds)
    findings: list[dict[str, Any]] = []

    for comp in comp_map.values():
        if comp["role"] not in _FET_ROLES:
            continue
        is_pmos = comp["role"] == "pmos" or str(comp["attrs"].get("channel", "")).lower() == "p"
        gate_pin = next(
            (p for p in comp["pins"] if _pin_role(p) == "gate" or _pin_name(p) in {"g", "gate"}),
            None,
        )
        if gate_pin is None:
            continue
        gate_net = pin_to_net.get((comp["refdes"], str(gate_pin["number"])))
        if not gate_net:
            continue

        # Trace through optional small series gate resistor (<= 1 kOhm) to detect GPIO driver.
        driver_nets = {gate_net}
        for ref, _pnum in net_nodes.get(gate_net, ()):
            rcomp = comp_map.get(ref)
            if not rcomp or rcomp["role"] != "resistor":
                continue
            rval = _component_resistance(rcomp)
            other = _other_net_of_two_pin(rcomp, pin_to_net, gate_net)
            if other and other not in gnds and other not in pwrs and (rval is None or rval <= 2000.0):
                driver_nets.add(other)

        gpio_driver: str | None = None
        for dnet in driver_nets:
            for ref, pnum in net_nodes.get(dnet, ()):
                drv = comp_map.get(ref)
                if not drv or drv["refdes"] == comp["refdes"]:
                    continue
                if drv["role"] in {"mcu", "soc", "fpga", "ic", "controller"}:
                    pin = next((p for p in drv["pins"] if str(p["number"]) == pnum), {})
                    if _pin_role(pin) == "gpio" or _pin_etype(pin) in {"output", "bidirectional", "tri_state"} or drv["role"] == "mcu":
                        gpio_driver = f"{ref}.{pnum}"
                        break
            if gpio_driver:
                break

        if not gpio_driver:
            continue

        target_ref_nets = pwrs if is_pmos else gnds
        has_pull = False
        for dnet in driver_nets:
            if _find_pull_resistor(dnet, target_ref_nets, comp_map, net_nodes, pin_to_net):
                has_pull = True
                break

        if not has_pull:
            expected_kind = "pull-up to supply" if is_pmos else "pull-down to ground"
            findings.append(
                _finding(
                    "HIGH",
                    "MISSING_GATE_PULLDOWN" if not is_pmos else "MISSING_GATE_PULLUP",
                    f"FET {comp['refdes']!r} gate ({gate_net!r}) driven by {gpio_driver} "
                    f"lacks a {expected_kind} resistor",
                    fet=comp["refdes"],
                    gate_net=gate_net,
                    driver=gpio_driver,
                )
            )
    return findings


def check_ic_decoupling(
    components: Sequence[Mapping[str, Any]],
    nets: Sequence[Mapping[str, Any]] | Mapping[str, Any],
    *,
    ground_nets: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Flag IC/MCU supply pins lacking a decoupling capacitor to ground on the same supply net."""
    comp_map, net_meta, net_nodes, pin_to_net, _ = _norm_graph(components, nets)
    gnds = _identify_ground_nets(comp_map, net_meta, pin_to_net, ground_nets)
    findings: list[dict[str, Any]] = []

    for comp in comp_map.values():
        if comp["role"] not in _IC_ROLES:
            continue
        checked_nets: set[str] = set()
        for pin in comp["pins"]:
            pr = _pin_role(pin)
            pn = _pin_name(pin)
            pt = _pin_etype(pin)
            if pr in _GROUND_ROLES or pn in _GROUND_ROLES:
                continue
            if not (pr in _SUPPLY_PIN_ROLES or pt == "power_in"):
                continue
            snet = pin_to_net.get((comp["refdes"], str(pin["number"])))
            if not snet or snet in gnds or snet in checked_nets:
                continue
            checked_nets.add(snet)

            has_cap = False
            for ref, _pnum in net_nodes.get(snet, ()):
                c = comp_map.get(ref)
                if c and c["role"] == "capacitor":
                    other = _other_net_of_two_pin(c, pin_to_net, snet)
                    if other in gnds:
                        has_cap = True
                        break
            if not has_cap:
                findings.append(
                    _finding(
                        "HIGH",
                        "MISSING_IC_DECOUPLING",
                        f"IC {comp['refdes']!r} supply pin {pin['number']} on net {snet!r} "
                        f"has no decoupling capacitor to ground",
                        ic=comp["refdes"],
                        pin=str(pin["number"]),
                        supply_net=snet,
                    )
                )
    return findings


def check_open_drain_pullups(
    components: Sequence[Mapping[str, Any]],
    nets: Sequence[Mapping[str, Any]] | Mapping[str, Any],
    *,
    ground_nets: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Flag open-drain / I2C bus nets missing pull-up resistors or violating rise-time limit."""
    comp_map, net_meta, net_nodes, pin_to_net, _ = _norm_graph(components, nets)
    gnds = _identify_ground_nets(comp_map, net_meta, pin_to_net, ground_nets)
    pwrs = _identify_power_nets(comp_map, net_meta, pin_to_net, gnds)
    findings: list[dict[str, Any]] = []

    od_nets: set[str] = set()
    for nname, meta in net_meta.items():
        if str(meta.get("role", "")).strip().lower() in _OPEN_DRAIN_NET_ROLES or meta.get("is_open_drain") is True:
            od_nets.add(nname)
    for ref, comp in comp_map.items():
        for pin in comp["pins"]:
            if _pin_etype(pin) in {"open_collector", "open_emitter"} or _pin_role(pin) in _OPEN_DRAIN_PIN_ROLES:
                net = pin_to_net.get((ref, str(pin["number"])))
                if net and net not in gnds:
                    od_nets.add(net)

    for nname in sorted(od_nets):
        pulls = _find_pull_resistor(nname, pwrs, comp_map, net_nodes, pin_to_net, min_ohm=100.0, max_ohm=200_000.0)
        if not pulls:
            findings.append(
                _finding(
                    "HIGH",
                    "MISSING_OPEN_DRAIN_PULLUP",
                    f"Open-drain bus net {nname!r} has no pull-up resistor to a logic supply rail",
                    net=nname,
                )
            )
            continue

        meta = net_meta.get(nname, {})
        c_bus_pf = meta.get("bus_cap_pf")
        max_tr_ns = meta.get("max_rise_time_ns")
        if c_bus_pf is not None and max_tr_ns is not None:
            r_vals = [r for _, r in pulls if r is not None and r > 0]
            if r_vals:
                r_eff = 1.0 / sum(1.0 / r for r in r_vals)
                t_r_ns = 0.8473 * r_eff * (float(c_bus_pf) * 1e-12) * 1e9
                if t_r_ns > float(max_tr_ns):
                    findings.append(
                        _finding(
                            "MEDIUM",
                            "OPEN_DRAIN_RISE_TIME_SLOW",
                            f"Open-drain net {nname!r} estimated rise time {t_r_ns:.1f} ns exceeds "
                            f"limit {float(max_tr_ns):.1f} ns (R_eff={r_eff:.0f} Ω, C_bus={c_bus_pf} pF)",
                            net=nname,
                            r_eff_ohm=round(r_eff, 1),
                            t_r_ns=round(t_r_ns, 2),
                            max_rise_time_ns=float(max_tr_ns),
                        )
                    )
    return findings


def check_ldo_esr_and_dropout(
    components: Sequence[Mapping[str, Any]],
    nets: Sequence[Mapping[str, Any]] | Mapping[str, Any] | None = None,
    *,
    ground_nets: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Flag linear regulators with insufficient dropout headroom or output-cap ESR instability."""
    comp_map, net_meta, net_nodes, pin_to_net, _ = _norm_graph(components, nets)
    gnds = _identify_ground_nets(comp_map, net_meta, pin_to_net, ground_nets)
    findings: list[dict[str, Any]] = []

    for comp in comp_map.values():
        attrs = comp["attrs"]
        is_ldo = comp["role"] in _LDO_ROLES or any(
            k in attrs for k in ("min_esr_ohm", "max_esr_ohm", "dropout_v", "cout_esr_ohm")
        )
        if not is_ldo:
            continue

        # Resolve input/output nets from pin roles if connected.
        vin_net = next(
            (
                pin_to_net.get((comp["refdes"], str(p["number"])))
                for p in comp["pins"]
                if _pin_role(p) in {"vin", "in", "input"} or _pin_etype(p) == "power_in"
            ),
            None,
        )
        vout_net = next(
            (
                pin_to_net.get((comp["refdes"], str(p["number"])))
                for p in comp["pins"]
                if _pin_role(p) in {"vout", "out", "output"} or _pin_etype(p) == "power_out"
            ),
            None,
        )

        # Dropout check.
        vin_min = attrs.get("vin_min_v")
        if vin_min is None and vin_net and vin_net in net_meta:
            vin_min = net_meta[vin_net].get("voltage_min_v", net_meta[vin_net].get("voltage_v"))
        vout = attrs.get("vout_v")
        if vout is None and vout_net and vout_net in net_meta:
            vout = net_meta[vout_net].get("voltage_v")
        dropout = attrs.get("dropout_v")

        if vin_min is not None and vout is not None and dropout is not None:
            headroom = float(vin_min) - float(vout)
            if headroom < float(dropout) - 1e-6:
                findings.append(
                    _finding(
                        "CRITICAL",
                        "LDO_DROPOUT_MARGIN_FAIL",
                        f"Regulator {comp['refdes']!r} headroom ({headroom:.3f} V = {vin_min} - {vout}) "
                        f"is below dropout ({float(dropout):.3f} V)",
                        refdes=comp["refdes"],
                        vin_min_v=float(vin_min),
                        vout_v=float(vout),
                        dropout_v=float(dropout),
                        headroom_v=round(headroom, 4),
                    )
                )

        # Output capacitor ESR stability check.
        min_esr = attrs.get("min_esr_ohm")
        max_esr = attrs.get("max_esr_ohm")
        if min_esr is None and max_esr is None:
            continue

        eff_esr: float | None = None
        cap_details: list[dict[str, Any]] = []
        if attrs.get("cout_esr_ohm") is not None:
            eff_esr = float(attrs["cout_esr_ohm"])
        elif vout_net:
            esr_values: list[float] = []
            for ref, _pnum in net_nodes.get(vout_net, ()):
                c = comp_map.get(ref)
                if not c or c["role"] != "capacitor":
                    continue
                other = _other_net_of_two_pin(c, pin_to_net, vout_net)
                if other in gnds:
                    esr = c["attrs"].get("esr_ohm")
                    if esr is None:
                        ctype = str(c["attrs"].get("cap_type", "")).lower()
                        if ctype in {"mlcc", "ceramic", "x5r", "x7r", "c0g", "np0"}:
                            esr = 0.02
                        elif ctype in {"tantalum", "electrolytic"}:
                            esr = 1.0
                    if esr is not None:
                        esr_f = float(esr)
                        esr_values.append(esr_f)
                        cap_details.append({"refdes": ref, "esr_ohm": esr_f})
            if esr_values:
                # Parallel combination of output capacitor ESRs.
                eff_esr = 1.0 / sum(1.0 / max(e, 1e-6) for e in esr_values)

        if eff_esr is not None:
            if min_esr is not None and eff_esr < float(min_esr) - 1e-9:
                findings.append(
                    _finding(
                        "CRITICAL",
                        "LDO_COUT_ESR_TOO_LOW",
                        f"Regulator {comp['refdes']!r} output cap ESR ({eff_esr:.4f} Ω) is below "
                        f"required minimum ({float(min_esr):.4f} Ω) — oscillation risk with pure MLCC",
                        refdes=comp["refdes"],
                        cout_esr_ohm=round(eff_esr, 5),
                        min_esr_ohm=float(min_esr),
                        caps=cap_details,
                    )
                )
            elif max_esr is not None and eff_esr > float(max_esr) + 1e-9:
                findings.append(
                    _finding(
                        "HIGH",
                        "LDO_COUT_ESR_TOO_HIGH",
                        f"Regulator {comp['refdes']!r} output cap ESR ({eff_esr:.4f} Ω) exceeds "
                        f"maximum ({float(max_esr):.4f} Ω)",
                        refdes=comp["refdes"],
                        cout_esr_ohm=round(eff_esr, 5),
                        max_esr_ohm=float(max_esr),
                        caps=cap_details,
                    )
                )
    return findings


def check_crystal_load_caps(
    components: Sequence[Mapping[str, Any]],
    nets: Sequence[Mapping[str, Any]] | Mapping[str, Any],
    *,
    ground_nets: Iterable[str] | None = None,
    rel_tol: float = 0.15,
    default_c_stray_pf: float = 4.0,
) -> list[dict[str, Any]]:
    """Verify crystal load capacitance ``CL_eff = (C1*C2)/(C1+C2) + C_stray`` vs rated ``cl_pf``."""
    comp_map, net_meta, net_nodes, pin_to_net, _ = _norm_graph(components, nets)
    gnds = _identify_ground_nets(comp_map, net_meta, pin_to_net, ground_nets)
    findings: list[dict[str, Any]] = []

    for comp in comp_map.values():
        if comp["role"] != "crystal" or comp["attrs"].get("cl_pf") is None:
            continue
        cl_req = float(comp["attrs"]["cl_pf"])
        c_stray = float(comp["attrs"].get("c_stray_pf", default_c_stray_pf))
        x_nets = _collect_two_pin_nets(comp, pin_to_net)
        if len(x_nets) != 2:
            continue
        cap_pf_list: list[float] = []
        for xn in x_nets:
            val_pf = None
            for ref, _pnum in net_nodes.get(xn, ()):
                c = comp_map.get(ref)
                if not c or c["role"] != "capacitor":
                    continue
                if _other_net_of_two_pin(c, pin_to_net, xn) in gnds:
                    if c["attrs"].get("capacitance_pf") is not None:
                        val_pf = float(c["attrs"]["capacitance_pf"])
                    elif c["attrs"].get("capacitance_f") is not None:
                        val_pf = float(c["attrs"]["capacitance_f"]) * 1e12
                    break
            if val_pf is not None:
                cap_pf_list.append(val_pf)
        if len(cap_pf_list) == 2:
            c1, c2 = cap_pf_list
            cl_eff = (c1 * c2) / (c1 + c2) + c_stray
            if abs(cl_eff - cl_req) > cl_req * rel_tol:
                findings.append(
                    _finding(
                        "HIGH",
                        "CRYSTAL_CL_MISMATCH",
                        f"Crystal {comp['refdes']!r} effective load cap {cl_eff:.2f} pF deviates from "
                        f"spec {cl_req:.2f} pF (C1={c1} pF, C2={c2} pF, C_stray={c_stray} pF)",
                        refdes=comp["refdes"],
                        cl_spec_pf=cl_req,
                        cl_eff_pf=round(cl_eff, 2),
                    )
                )
    return findings


def check_led_drive_current(
    components: Sequence[Mapping[str, Any]],
    nets: Sequence[Mapping[str, Any]] | Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Verify LED series-resistor drive current against ``vf_min_v``/``vf_max_v`` and limits."""
    comp_map, net_meta, net_nodes, pin_to_net, _ = _norm_graph(components, nets)
    findings: list[dict[str, Any]] = []

    for comp in comp_map.values():
        if comp["role"] != "led":
            continue
        attrs = comp["attrs"]
        vf_max = attrs.get("vf_max_v")
        vf_min = attrs.get("vf_min_v", vf_max)
        v_supply = attrs.get("v_supply_v")
        r_series = attrs.get("series_r_ohm")
        if r_series is None and nets is not None:
            for ln in _collect_two_pin_nets(comp, pin_to_net):
                for ref, _pnum in net_nodes.get(ln, ()):
                    rc = comp_map.get(ref)
                    if rc and rc["role"] == "resistor":
                        rv = _component_resistance(rc)
                        if rv is not None:
                            r_series = rv
                            break
                if r_series is not None:
                    break
        if vf_max is None or v_supply is None or r_series is None or float(r_series) <= 0:
            continue
        i_min_ma = (float(v_supply) - float(vf_max)) / float(r_series) * 1000.0
        i_max_ma = (float(v_supply) - float(vf_min)) / float(r_series) * 1000.0
        min_ma = float(attrs.get("min_current_ma", 0.8))
        max_ma = float(attrs.get("max_current_ma", 20.0))
        if i_min_ma < min_ma:
            findings.append(
                _finding(
                    "HIGH",
                    "LED_CURRENT_TOO_LOW",
                    f"LED {comp['refdes']!r} min forward current {i_min_ma:.2f} mA < {min_ma:.2f} mA "
                    f"(V_supply={v_supply} V, Vf_max={vf_max} V, R={r_series} Ω)",
                    refdes=comp["refdes"],
                    i_min_ma=round(i_min_ma, 3),
                    i_max_ma=round(i_max_ma, 3),
                )
            )
        if i_max_ma > max_ma:
            findings.append(
                _finding(
                    "HIGH",
                    "LED_CURRENT_TOO_HIGH",
                    f"LED {comp['refdes']!r} max forward current {i_max_ma:.2f} mA > {max_ma:.2f} mA",
                    refdes=comp["refdes"],
                    i_max_ma=round(i_max_ma, 3),
                    max_current_ma=max_ma,
                )
            )
    return findings


def check_tvs_standoff(
    components: Sequence[Mapping[str, Any]],
    nets: Sequence[Mapping[str, Any]] | Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Flag TVS diodes whose standoff voltage ``vrwm_v`` lacks margin above ``v_rail_max_v``."""
    comp_map, net_meta, _, pin_to_net, _ = _norm_graph(components, nets)
    findings: list[dict[str, Any]] = []
    for comp in comp_map.values():
        if comp["role"] != "tvs":
            continue
        vrwm = comp["attrs"].get("vrwm_v")
        v_max = comp["attrs"].get("v_rail_max_v")
        if v_max is None and nets is not None:
            for ln in _collect_two_pin_nets(comp, pin_to_net):
                if net_meta.get(ln, {}).get("voltage_max_v") is not None:
                    v_max = net_meta[ln]["voltage_max_v"]
                    break
        if vrwm is not None and v_max is not None and float(vrwm) < float(v_max):
            findings.append(
                _finding(
                    "HIGH",
                    "TVS_VRWM_BELOW_RAIL_MAX",
                    f"TVS {comp['refdes']!r} standoff VRWM={float(vrwm):.2f} V < rail max {float(v_max):.2f} V",
                    refdes=comp["refdes"],
                    vrwm_v=float(vrwm),
                    v_rail_max_v=float(v_max),
                )
            )
    return findings


def check_bare_snubber_cap(
    components: Sequence[Mapping[str, Any]],
    nets: Sequence[Mapping[str, Any]] | Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Flag capacitors directly across a transistor-switched inductive node without series damping R."""
    comp_map, net_meta, net_nodes, pin_to_net, _ = _norm_graph(components, nets)
    findings: list[dict[str, Any]] = []
    for comp in comp_map.values():
        if comp["role"] != "capacitor":
            continue
        cnets = _collect_two_pin_nets(comp, pin_to_net)
        if len(cnets) != 2:
            continue
        # Only flag if explicitly tagged snubber OR directly parallels a switched inductive load.
        is_snub = comp["attrs"].get("is_snubber") is True
        if not is_snub:
            has_load = False
            has_switch = False
            for ref, _ in net_nodes.get(cnets[0], ()) + net_nodes.get(cnets[1], ()):
                peer = comp_map.get(ref)
                if not peer:
                    continue
                if peer["role"] in _INDUCTIVE_ROLES and set(_collect_two_pin_nets(peer, pin_to_net)) == set(cnets):
                    has_load = True
                if peer["role"] in _SWITCH_ROLES:
                    has_switch = True
            is_snub = has_load and has_switch
        if is_snub:
            findings.append(
                _finding(
                    "HIGH",
                    "BARE_SNUBBER_CAPACITOR",
                    f"Capacitor {comp['refdes']!r} sits directly across switched inductive nets "
                    f"{cnets} with no series damping resistor (turn-on inrush spike risk)",
                    refdes=comp["refdes"],
                    nets=cnets,
                )
            )
    return findings


def check_bom_footprint_consistency(
    components: Sequence[Mapping[str, Any]],
    nets: Sequence[Mapping[str, Any]] | Mapping[str, Any] | None = None,
    *,
    footprint_pad_counts: Mapping[str, int] | None = None,
    vendor_catalog: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Check BOM pin counts vs footprint pad counts and detect missing/ambiguous metadata."""
    comp_map, _, _, pin_to_net, _ = _norm_graph(components, nets)
    findings: list[dict[str, Any]] = []

    net_pins_by_ref: dict[str, set[str]] = defaultdict(set)
    for ref, pnum in pin_to_net:
        net_pins_by_ref[ref].add(pnum)

    for ref, comp in sorted(comp_map.items()):
        attrs = comp["attrs"]
        if not comp["value"]:
            findings.append(_finding("MEDIUM", "BOM_MISSING_VALUE", f"Component {ref!r} has empty value", refdes=ref))
        if not comp["footprint"]:
            findings.append(
                _finding("HIGH", "BOM_MISSING_FOOTPRINT", f"Component {ref!r} has empty footprint", refdes=ref)
            )

        counts: dict[str, int] = {}
        if comp["pins"]:
            counts["bom_pins"] = len(comp["pins"])
        if attrs.get("pad_count") is not None:
            counts["declared_pad_count"] = int(attrs["pad_count"])
        if attrs.get("csv_pin_count") is not None:
            counts["csv_pin_count"] = int(attrs["csv_pin_count"])
        if footprint_pad_counts is not None and ref in footprint_pad_counts:
            counts["footprint_pads"] = int(footprint_pad_counts[ref])
        if net_pins_by_ref.get(ref):
            counts["netlist_pins"] = len(net_pins_by_ref[ref])

        if len(set(counts.values())) > 1:
            # Allow netlist_pins <= footprint_pads if unconnected pads exist, but flag pad_count/csv/bom mismatches.
            hard_counts = {k: v for k, v in counts.items() if k != "netlist_pins"}
            if len(set(hard_counts.values())) > 1 or (
                "netlist_pins" in counts
                and hard_counts
                and counts["netlist_pins"] > max(hard_counts.values())
            ):
                findings.append(
                    _finding(
                        "CRITICAL",
                        "BOM_FOOTPRINT_PIN_MISMATCH",
                        f"Component {ref!r} pin/pad count mismatch: {counts}",
                        refdes=ref,
                        counts=counts,
                    )
                )

        if vendor_catalog is not None and comp["lcsc"]:
            entry = vendor_catalog.get(comp["lcsc"])
            if entry is None:
                findings.append(
                    _finding(
                        "MEDIUM",
                        "BOM_LCSC_NOT_IN_CATALOG",
                        f"Component {ref!r} LCSC code {comp['lcsc']!r} not found in vendor catalog",
                        refdes=ref,
                        lcsc=comp["lcsc"],
                    )
                )
            else:
                desc = str(entry.get("description", "")).strip()
                if not desc:
                    findings.append(
                        _finding(
                            "LOW",
                            "BOM_CATALOG_EMPTY_DESC",
                            f"Component {ref!r} ({comp['lcsc']}) has blank description in vendor catalog",
                            refdes=ref,
                            lcsc=comp["lcsc"],
                        )
                    )
                cat_mpn = str(entry.get("mpn", "")).strip()
                if comp["mpn"] and cat_mpn and comp["mpn"].upper() != cat_mpn.upper():
                    findings.append(
                        _finding(
                            "CRITICAL",
                            "BOM_LCSC_MPN_MISMATCH",
                            f"Component {ref!r} MPN {comp['mpn']!r} disagrees with catalog "
                            f"{comp['lcsc']!r} MPN {cat_mpn!r}",
                            refdes=ref,
                            lcsc=comp["lcsc"],
                            bom_mpn=comp["mpn"],
                            catalog_mpn=cat_mpn,
                        )
                    )
                cat_pins = entry.get("pin_count")
                if cat_pins is not None and comp["pins"] and int(cat_pins) != len(comp["pins"]):
                    findings.append(
                        _finding(
                            "CRITICAL",
                            "BOM_CATALOG_PIN_MISMATCH",
                            f"Component {ref!r} has {len(comp['pins'])} pins, catalog {comp['lcsc']!r} specifies {cat_pins}",
                            refdes=ref,
                            lcsc=comp["lcsc"],
                            bom_pins=len(comp["pins"]),
                            catalog_pins=int(cat_pins),
                        )
                    )
    return findings


def run_circuit_erc(
    design: Mapping[str, Any],
    *,
    ground_nets: Iterable[str] | None = None,
    footprint_pad_counts: Mapping[str, int] | None = None,
    vendor_catalog: Mapping[str, Mapping[str, Any]] | None = None,
    fail_severities: Iterable[str] = ("CRITICAL", "HIGH"),
) -> dict[str, Any]:
    """Run all role- and attribute-driven circuit ERC checks on ``design``."""
    components = design.get("components", [])
    nets = design.get("nets", [])

    by_check = {
        "dual_supply_backfeed": check_dual_supply_backfeed(components, nets, ground_nets=ground_nets),
        "inductive_flyback": check_inductive_flyback(components, nets, ground_nets=ground_nets),
        "gate_pulldown": check_gate_pulldown(components, nets, ground_nets=ground_nets),
        "ic_decoupling": check_ic_decoupling(components, nets, ground_nets=ground_nets),
        "open_drain_pullups": check_open_drain_pullups(components, nets, ground_nets=ground_nets),
        "ldo_esr_and_dropout": check_ldo_esr_and_dropout(components, nets, ground_nets=ground_nets),
        "crystal_load_caps": check_crystal_load_caps(components, nets, ground_nets=ground_nets),
        "led_drive_current": check_led_drive_current(components, nets),
        "tvs_standoff": check_tvs_standoff(components, nets),
        "bare_snubber_cap": check_bare_snubber_cap(components, nets),
        "bom_footprint_consistency": check_bom_footprint_consistency(
            components,
            nets,
            footprint_pad_counts=footprint_pad_counts,
            vendor_catalog=vendor_catalog,
        ),
    }

    all_findings = [f for items in by_check.values() for f in items]
    fail_set = set(fail_severities)
    summary: dict[str, int] = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0, "INFO": 0, "total": len(all_findings)}
    for f in all_findings:
        sev = f.get("severity", "INFO")
        summary[sev] = summary.get(sev, 0) + 1
    failed = any(f.get("severity") in fail_set for f in all_findings)
    return {
        "status": "FAIL" if failed else "PASS",
        "passed": not failed,
        "summary": summary,
        "by_check": by_check,
        "findings": all_findings,
    }
