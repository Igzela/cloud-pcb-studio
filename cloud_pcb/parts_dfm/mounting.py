"""Partition assembly operations by physical pad type, never by vendor tier."""
from __future__ import annotations

import csv
from dataclasses import asdict, is_dataclass
from pathlib import Path

TYPES = {"SMD", "THT", "NPTH", "MIXED"}


def mount_type(part):
    declared = part.get("mount_type")
    if declared is not None and declared not in TYPES:
        raise ValueError("unsupported mount type")
    pads = part.get("pads") or []
    types = {pad.get("type") for pad in pads}
    if types - {None, "smd", "thru_hole", "np_thru_hole"}:
        raise ValueError("unknown pad technology")
    if None in types:
        if types != {None}:
            raise ValueError("partial pad technology")
        types.clear()
    inferred = None
    if "thru_hole" in types:
        inferred = "MIXED" if "smd" in types else "THT"
    elif "smd" in types:
        inferred = "SMD"
    elif "np_thru_hole" in types:
        inferred = "NPTH"
    if inferred and declared and declared != inferred:
        raise ValueError("mount type conflicts with pads")
    return inferred or declared


def split_assembly(parts, placements):
    """Return per-process inventories and an SMT-only placement set."""
    groups = {k: [] for k in ("SMD", "THT", "NPTH", "MIXED", "DNP")}
    refs = set()
    required = set()
    for part in parts:
        if is_dataclass(part):
            part = asdict(part)
        ref = part["refdes"]
        if not isinstance(ref, str) or not ref.strip() or ref.strip() != ref or ref in refs:
            raise ValueError("invalid or duplicate designator")
        refs.add(ref)
        tech = mount_type(part)
        if tech is None or type(part.get("dnp", False)) is not bool:
            raise ValueError("explicit technology and boolean population state required")
        group = "DNP" if part.get("dnp") else tech
        groups[group].append(part)
        if group == "SMD":
            required.add(ref)
    smt, provided = [], set()
    for row in placements:
        ref = row.get("Designator", row.get("refdes"))
        if ref not in refs or ref in provided:
            raise ValueError("unknown or duplicate placement")
        provided.add(ref)
        if ref in required:
            smt.append(row)
    if required - provided:
        raise ValueError("missing SMD placement")
    return groups, smt


def export_assembly(parts, placements, directory):
    """Write separate process lists to a new, caller-supplied private directory."""
    groups, smt = split_assembly(parts, placements)
    fields = ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"]
    if any(not all(row.get(k) is not None and str(row[k]).strip() for k in fields) for row in smt):
        raise ValueError("incomplete placement row")
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=False)
    for tech, items in groups.items():
        with (target / f"{tech.lower()}.csv").open("x", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["Designator", "Footprint", "Value", "Mount"])
            for item in items:
                writer.writerow([item["refdes"], item.get("footprint_name") or item.get("package", ""),
                                 item.get("value", ""), mount_type(item)])
    with (target / "cpl.csv").open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows({k: row[k] for k in fields} for row in smt)
    return {key: len(value) for key, value in groups.items()}
