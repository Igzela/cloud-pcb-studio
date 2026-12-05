"""Verify native KiCad reads and plots the same frozen copper as KiUtils."""
import argparse
import ast
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

RUN = "20261202T171538050000Z-primary-micro-budget-full"
MANIFEST_SHA = "c2affa4a4a7c5857a64d3e98941e1e8e219149e70cce180356ccc0400b91e43b"
CASES = ("case1", "case2", "case3", "case4", "case5", "case10", "case11")
LAYERS = ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")
SERIALIZER = "cloud_pcb/general_solver/run_blind.py"
GRID_MM = 0.000001


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(condition, message):
    if not condition:
        raise ValueError(message)


def serializer_parity(archived, current):
    """Compare serialized-zone geometry, excluding the differing reporting statistics."""
    functions = ("_slit_polygon_no_holes", "_saved_ground_fill_rings", "_build_4layer_pours_and_stitching")

    def geometry_code(source):
        result = {}
        for node in ast.parse(source).body:
            if not isinstance(node, ast.FunctionDef) or node.name not in functions:
                continue
            if node.name == "_build_4layer_pours_and_stitching":
                stats = next(index for index, statement in enumerate(node.body) if (
                    isinstance(statement, ast.Assign) and any(
                        isinstance(target, ast.Name) and target.id == "board_area" for target in statement.targets
                    )
                ))
                node.body = node.body[:stats]
            result[node.name] = ast.dump(node)
        return result

    frozen = geometry_code(archived)
    measured = geometry_code(current)
    verify(frozen.keys() == measured.keys() == set(functions), "could not locate all serializer definitions")
    parity = {name: frozen[name] == measured[name] for name in functions}
    verify(all(parity.values()), "frozen geometry serializer differs from integration")
    return parity


def native_read(pcb):
    import pcbnew

    board = pcbnew.LoadBoard(str(pcb))
    rows = []

    def ring(chain):
        return [(point.x, point.y) for point in (
            chain.CPoint(index) for index in range(chain.PointCount())
        )]

    for zone in board.Zones():
        if zone.GetIsRuleArea():
            continue
        for layer in zone.GetLayerSet().Seq():
            fills = zone.GetFilledPolysList(layer)
            regions = [
                [ring(fills.COutline(index)), [ring(fills.CHole(index, hole))
                                               for hole in range(fills.HoleCount(index))]]
                for index in range(fills.OutlineCount())
            ]
            rows.append([zone.GetNetname(), board.GetLayerName(layer), regions])
    return {"version": pcbnew.Version(), "zones": rows}


def compare(pcb, raw_native):
    from kiutils.board import Board
    from shapely import set_precision
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    native = defaultdict(list)
    independent = defaultdict(list)
    for net, layer, regions in raw_native["zones"]:
        for outline, holes in regions:
            def mm(ring):
                return [(x / 1_000_000, y / 1_000_000) for x, y in ring]

            native[net, layer].append(Polygon(mm(outline), [mm(hole) for hole in holes]))

    for zone in Board.from_file(str(pcb)).zones:
        if zone.keepoutSettings:
            continue
        verify(zone.fillSettings.yes and zone.fillSettings.mode is None and zone.filledAreasThickness == "no",
               "saved native area metadata changed")
        for fill in zone.filledPolygons:
            independent[zone.netName, fill.layer].append(Polygon([(p.X, p.Y) for p in fill.coordinates]))

    def aggregate(shapes):
        verify(all(polygon.is_valid and not polygon.is_empty and polygon.area > 0 for polygon in shapes),
               "invalid or empty filled shape")
        return unary_union([set_precision(polygon, GRID_MM) for polygon in shapes])

    verify(set(independent) == set(native) and {layer for _, layer in native} == set(LAYERS),
           "expected four complete zone layers")
    rows = []
    for net, layer in sorted(native):
        actual, expected = aggregate(native[net, layer]), aggregate(independent[net, layer])
        symmetric_difference = actual.symmetric_difference(expected).area
        verify(not actual.is_empty and actual.equals(expected), f"native zone differs for {net} on {layer}")
        rows.append({"net": net, "layer": layer, "area_mm2": actual.area,
                     "symmetric_difference_mm2": symmetric_difference})
    return rows


def plot(pcb, output):
    output.mkdir()
    return subprocess.run(
        ["kicad-cli", "pcb", "export", "gerbers", "--no-protel-ext", "--layers", ",".join(LAYERS),
         "--output", str(output), str(pcb)],
        capture_output=True, text=True, timeout=90,
    )


def replay(archive_root, scratch, receipt_dir):
    directory = archive_root / "artifacts" / "optimization" / "runs" / RUN
    manifest_path = directory / "manifest.json"
    verify(sha256(manifest_path) == MANIFEST_SHA, "frozen manifest hash changed")
    manifest = json.loads(manifest_path.read_text())
    source_archive = directory / "source.tar.gz"
    verify(sha256(source_archive) == manifest["source_archive_sha256"], "frozen source archive hash changed")
    with tarfile.open(source_archive) as source:
        archived = source.extractfile(SERIALIZER).read()
    verify(hashlib.sha256(archived).hexdigest() == manifest["code"][SERIALIZER], "frozen serializer hash changed")
    parity = serializer_parity(archived, Path(SERIALIZER).read_bytes())

    result = {"manifest_sha256": MANIFEST_SHA, "source_archive_sha256": manifest["source_archive_sha256"],
              "same_geometry_serializer": parity, "native_command_version":
              subprocess.check_output(["kicad-cli", "version"], text=True).strip(),
              "grid_mm": GRID_MM, "boards": {}}
    for case in CASES:
        entry = next(row for row in manifest["cases"] if row["id"] == case and row["status"] == "complete")
        relative = Path(entry["outdir"]) / "routed.kicad_pcb"
        pcb = archive_root / relative
        board_hash = sha256(pcb)
        verify(board_hash == entry["artifacts"][str(relative)], f"frozen {case} board hash changed")
        native_result = subprocess.run(
            ["bash", "-c", 'source scripts/env.sh && exec /usr/bin/python3 "$@"',
             "native-reader", __file__, "--native", str(pcb)],
            check=True, capture_output=True, text=True, timeout=90,
        )
        raw_native = json.loads(native_result.stdout)
        measured = compare(pcb, raw_native)

        destination = scratch / case
        plotted = plot(pcb, destination)
        diagnostics = plotted.stdout + plotted.stderr
        verify(plotted.returncode == 0 and "Legacy zone fill strategy" not in diagnostics, f"{case}: {diagnostics}")
        gerbers = sorted(destination.glob("*.gbr"))
        verify(len(gerbers) == 4 and all(item.stat().st_size > 0 for item in gerbers), "missing Gerber output")
        verify(sha256(pcb) == board_hash, "frozen source board changed during the smoke")
        result["boards"][case] = {"pcb_sha256": board_hash, "native_reader_version": raw_native["version"],
                                   "zones": measured, "plots": [item.name for item in gerbers],
                                   "native_messages": native_result.stderr, "plot_messages": diagnostics}
        print(f"{case}: {len(measured)} matched saved zone/net layers and {len(gerbers)} native copper plots", flush=True)
        (receipt_dir / "native-replay.partial.json").write_text(json.dumps(result, indent=2) + "\n")

    original = directory / "case11" / "routed.kicad_pcb"
    mutant = scratch / "case11-legacy-token.kicad_pcb"
    altered, count = re.subn(r"\(fill yes ", "(fill yes (mode solid) ", original.read_text(), count=1)
    verify(count == 1, "negative control did not change one native fill token")
    mutant.write_text(altered)
    rejected = plot(mutant, scratch / "legacy-token-output")
    diagnostics = rejected.stdout + rejected.stderr
    verify(rejected.returncode != 0 and not list((scratch / "legacy-token-output").glob("*.gbr")),
           "native parser accepted the old solid mode on the same board")
    result["legacy_token_negative"] = {"case": "case11", "old_token": "(mode solid)",
                                       "exit_code": rejected.returncode, "plot_messages": diagnostics}
    (receipt_dir / "native-replay.json").write_text(json.dumps(result, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("archive_root", type=Path)
    parser.add_argument("scratch", type=Path)
    parser.add_argument("receipt_dir", type=Path)
    args = parser.parse_args()
    replay(args.archive_root, args.scratch, args.receipt_dir)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--native":
        print(json.dumps(native_read(sys.argv[2])))
    else:
        main()
