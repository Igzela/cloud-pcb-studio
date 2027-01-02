"""Generic KiCad 9/10 native CLI audit wrapper (UP-012).

Wraps ``kicad-cli`` for:
  - ``pcb drc --format json`` (saved fill)
  - ``pcb drc --refill-zones --format json`` (native zone refill)
  - ``sch erc --format json`` (reporting errors vs warnings separately)
  - Optional ``sch export netlist --format kicadxml`` parity check against ``.kicad_pcb`` pads

Gracefully returns ``status="SKIPPED"`` when ``kicad-cli`` is unavailable so
minimal CI environments pass without failing.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable


def find_kicad_cli(kicad_cli_path: str | Path | None = None) -> str | None:
    """Resolve the ``kicad-cli`` executable path, or ``None`` if unavailable."""
    if kicad_cli_path is not None:
        p = Path(kicad_cli_path)
        return str(p) if p.exists() else None
    return shutil.which("kicad-cli")


def _summarize_drc_json(data: dict[str, Any]) -> dict[str, Any]:
    violations = list(data.get("violations", ()))
    unconnected = list(data.get("unconnected_items", ()))
    parity = list(data.get("schematic_parity", ()))
    errors = sum(1 for v in violations if str(v.get("severity", "")).lower() == "error")
    warnings = sum(1 for v in violations if str(v.get("severity", "")).lower() == "warning")
    return {
        "violation_count": len(violations),
        "error_count": errors,
        "warning_count": warnings,
        "unconnected_count": len(unconnected),
        "schematic_parity_count": len(parity),
        "passed": errors == 0 and len(unconnected) == 0,
    }


def _summarize_erc_json(data: dict[str, Any]) -> dict[str, Any]:
    errors = 0
    warnings = 0
    total = 0
    for sheet in data.get("sheets", ()):
        for v in sheet.get("violations", ()):
            total += 1
            sev = str(v.get("severity", "")).lower()
            if sev == "error":
                errors += 1
            elif sev == "warning":
                warnings += 1
    return {
        "violation_count": total,
        "error_count": errors,
        "warning_count": warnings,
        "passed": errors == 0,
    }


def compare_xml_netlist_to_pcb(xml_path: Path | str, pcb_path: Path | str) -> dict[str, Any]:
    """Compare KiCad XML schematic netlist pad assignments against a ``.kicad_pcb`` file."""
    from kiutils.board import Board

    tree = ET.parse(str(xml_path))
    root = tree.getroot()
    sch_pad_net: dict[tuple[str, str], str] = {}
    for net_el in root.findall("./nets/net"):
        net_name = str(net_el.attrib.get("name", ""))
        if not net_name or net_name.startswith("unconnected-"):
            continue
        for node in net_el.findall("./node"):
            ref = str(node.attrib.get("ref", ""))
            pin = str(node.attrib.get("pin", ""))
            if ref and pin:
                sch_pad_net[(ref, pin)] = net_name

    board = Board.from_file(str(pcb_path))
    pcb_pad_net: dict[tuple[str, str], str] = {}
    for fp in board.footprints:
        ref = fp.properties.get("Reference", "")
        if not ref:
            continue
        for pd in fp.pads:
            if pd.type == "np_thru_hole":
                continue
            nname = pd.net.name if (pd.net and pd.net.name) else ""
            if nname:
                pcb_pad_net[(ref, str(pd.number))] = nname

    missing_on_pcb = sorted(f"{r}.{p}:{n}" for (r, p), n in sch_pad_net.items() if (r, p) not in pcb_pad_net)
    extra_on_pcb = sorted(f"{r}.{p}:{n}" for (r, p), n in pcb_pad_net.items() if (r, p) not in sch_pad_net)
    net_mismatches = sorted(
        f"{r}.{p}: sch={n} pcb={pcb_pad_net[(r, p)]}"
        for (r, p), n in sch_pad_net.items()
        if (r, p) in pcb_pad_net and pcb_pad_net[(r, p)] != n
    )
    return {
        "sch_connected_pads": len(sch_pad_net),
        "pcb_connected_pads": len(pcb_pad_net),
        "missing_on_pcb": missing_on_pcb,
        "extra_on_pcb": extra_on_pcb,
        "net_mismatches": net_mismatches,
        "passed": not missing_on_pcb and not extra_on_pcb and not net_mismatches,
    }


def run_kicad_native_audit(
    *,
    pcb_path: Path | str | None = None,
    sch_path: Path | str | None = None,
    kicad_cli_path: str | Path | None = None,
    out_dir: Path | str | None = None,
    check_refill_zones: bool = True,
    check_netlist_parity: bool = False,
    timeout_s: int = 120,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Run native KiCad CLI DRC, zone-refill DRC, ERC, and optional netlist parity checks.

    Returns ``{"status": "SKIPPED", "kicad_cli_available": False, "passed": None, ...}``
    when ``kicad-cli`` is not found (and no ``runner`` override is supplied).
    """
    exec_fn = runner if runner is not None else subprocess.run
    cli = find_kicad_cli(kicad_cli_path) if runner is None else (str(kicad_cli_path) if kicad_cli_path else "kicad-cli")
    if cli is None:
        return {
            "status": "SKIPPED",
            "kicad_cli_available": False,
            "kicad_cli_version": None,
            "passed": None,
            "reason": "kicad-cli not found on PATH",
            "drc": None,
            "drc_refill": None,
            "erc": None,
            "netlist_parity": None,
        }

    ver_proc = exec_fn([cli, "version"], capture_output=True, text=True, timeout=timeout_s, check=False)
    version_str = (ver_proc.stdout or ver_proc.stderr or "").strip().splitlines()[0] if (ver_proc.stdout or ver_proc.stderr) else ""

    def _exec_with_dir(work_dir: Path) -> dict[str, Any]:
        drc_summary: dict[str, Any] | None = None
        drc_refill_summary: dict[str, Any] | None = None
        erc_summary: dict[str, Any] | None = None
        parity_summary: dict[str, Any] | None = None
        errors_seen: list[str] = []

        if pcb_path is not None:
            pcb = Path(pcb_path)
            drc_json = work_dir / "drc_saved.json"
            proc = exec_fn(
                [cli, "pcb", "drc", "--format", "json", "--output", str(drc_json), str(pcb)],
                capture_output=True, text=True, timeout=timeout_s, check=False,
            )
            if drc_json.exists():
                drc_summary = _summarize_drc_json(json.loads(drc_json.read_text(encoding="utf-8")))
            else:
                errors_seen.append(f"drc failed rc={proc.returncode}: {(proc.stderr or proc.stdout).strip()[:200]}")

            if check_refill_zones:
                drc_rf_json = work_dir / "drc_refill.json"
                proc_rf = exec_fn(
                    [cli, "pcb", "drc", "--refill-zones", "--format", "json", "--output", str(drc_rf_json), str(pcb)],
                    capture_output=True, text=True, timeout=timeout_s, check=False,
                )
                if drc_rf_json.exists():
                    drc_refill_summary = _summarize_drc_json(json.loads(drc_rf_json.read_text(encoding="utf-8")))
                else:
                    errors_seen.append(f"drc --refill-zones failed rc={proc_rf.returncode}: {(proc_rf.stderr or proc_rf.stdout).strip()[:200]}")

        if sch_path is not None:
            sch = Path(sch_path)
            erc_json = work_dir / "erc.json"
            proc_e = exec_fn(
                [cli, "sch", "erc", "--format", "json", "--output", str(erc_json), str(sch)],
                capture_output=True, text=True, timeout=timeout_s, check=False,
            )
            if erc_json.exists():
                erc_summary = _summarize_erc_json(json.loads(erc_json.read_text(encoding="utf-8")))
            else:
                errors_seen.append(f"erc failed rc={proc_e.returncode}: {(proc_e.stderr or proc_e.stdout).strip()[:200]}")

        if check_netlist_parity and sch_path is not None and pcb_path is not None:
            xml_out = work_dir / "netlist.xml"
            proc_n = exec_fn(
                [cli, "sch", "export", "netlist", "--format", "kicadxml", "--output", str(xml_out), str(sch_path)],
                capture_output=True, text=True, timeout=timeout_s, check=False,
            )
            if xml_out.exists():
                parity_summary = compare_xml_netlist_to_pcb(xml_out, pcb_path)
            else:
                errors_seen.append(f"netlist export failed rc={proc_n.returncode}: {(proc_n.stderr or proc_n.stdout).strip()[:200]}")

        checks = [c for c in (drc_summary, drc_refill_summary, erc_summary, parity_summary) if c is not None]
        passed = (not errors_seen) and bool(checks) and all(c["passed"] for c in checks)
        return {
            "status": "PASS" if passed else "FAIL",
            "kicad_cli_available": True,
            "kicad_cli_version": version_str,
            "passed": passed,
            "errors": errors_seen,
            "drc": drc_summary,
            "drc_refill": drc_refill_summary,
            "erc": erc_summary,
            "netlist_parity": parity_summary,
        }

    if out_dir is not None:
        od = Path(out_dir)
        od.mkdir(parents=True, exist_ok=True)
        return _exec_with_dir(od)
    with tempfile.TemporaryDirectory() as td:
        return _exec_with_dir(Path(td))
