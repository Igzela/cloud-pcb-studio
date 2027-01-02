"""Compile reviewed explicit net boundaries into KiCad custom rules, in mm."""
import argparse
from itertools import combinations
import math
from pathlib import Path
import re

import yaml


def number(value, allow_zero=False):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or value < 0 or (not allow_zero and value == 0)):
        raise ValueError("missing or invalid dimension / operating condition")
    return value


def dim(value):
    text = f"{number(value):.6f}"
    if float(text) != value:
        raise ValueError("specify dimensions to six decimal places or less")
    return text.rstrip("0").rstrip(".") + "mm"


def compile_rules(spec):
    if set(spec) != {"environment", "domains", "boundaries"}:
        raise ValueError("expected environment, domains and boundaries")
    env = spec["environment"]
    for key in ("working_voltage_v", "impulse_voltage_v", "altitude_m"):
        number(env.get(key), allow_zero=key == "altitude_m")
    for key in ("pollution_degree", "overvoltage_category", "material_group", "insulation", "evidence"):
        value = env.get(key)
        if not isinstance(value, str) or value.strip().lower() in ("", "unknown", "tbd"):
            raise ValueError("missing reviewed context: " + key)
    lines = ["(version 1)", "# Verify net coverage and rule precedence in the target project."]
    domains = spec["domains"]
    if len(domains) < 2:
        raise ValueError("at least two domains required")
    seen = set()

    def match(side, name):
        return "(" + " || ".join(f"{side}.NetName == '{net}'" for net in domains[name]["nets"]) + ")"

    def rule(name, condition, constraint, layer=None):
        lines.append(f'(rule "{name}"')
        if layer:
            lines.append(f'  (layer {layer})')
        lines.append(f'  (condition "{condition}")')
        lines.append(f'  (constraint {constraint}))')

    for name, data in domains.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
            raise ValueError("invalid domain name")
        if set(data) != {"nets", "surface_only", "minimum_width_mm", "edge_mm"}:
            raise ValueError("incomplete domain or unknown field")
        if type(data["surface_only"]) is not bool or not isinstance(data["nets"], list) or not data["nets"]:
            raise ValueError("invalid domain policy")
        for net in data["nets"]:
            if not isinstance(net, str) or not re.fullmatch(r"[-a-zA-Z0-9_./+]+", net) or net in seen:
                raise ValueError("ambiguous or unsupported net name")
            seen.add(net)
        cond = match("A", name)
        rule(name+"_width", cond, "track_width (min " + dim(data["minimum_width_mm"]) + ")")
        rule(name+"_edge", cond, "edge_clearance (min " + dim(data["edge_mm"]) + ")")
        if data["surface_only"]:
            rule(name+"_surface", cond, "disallow track", "inner")
    pending = {frozenset(pair) for pair in combinations(domains, 2)}
    for i, entry in enumerate(spec["boundaries"]):
        if set(entry) != {"between", "outer_mm", "inner_mm", "creepage_mm"}:
            raise ValueError("invalid boundary fields")
        left, right = entry["between"]
        pair = frozenset((left, right))
        if pair not in pending:
            raise ValueError("duplicate or unknown boundary")
        pending.remove(pair)
        cond = " || ".join(f"({match('A', a)} && {match('B', b)})"
                           for a, b in ((left, right), (right, left)))
        for layer in ("outer", "inner"):
            rule(f"pair_{i}_{layer}", cond, "clearance (min " + dim(entry[layer+"_mm"]) + ")", layer)
        rule(f"pair_{i}_surface", cond, "creepage (min " + dim(entry["creepage_mm"]) + ")", "outer")
    if pending:
        raise ValueError("unreviewed domain pair")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    rules = compile_rules(yaml.safe_load(args.profile.read_text(encoding="utf-8")))
    if args.output.suffix != ".kicad_dru":
        parser.error("expected .kicad_dru output")
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(rules)
