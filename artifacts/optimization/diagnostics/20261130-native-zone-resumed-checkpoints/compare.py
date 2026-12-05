"""Compare native KiCad filled copper with the independent saved-polygon reader."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

GRID_MM = 0.000001


def native_read(pcb):
    import pcbnew

    board = pcbnew.LoadBoard(pcb)

    def ring(line_chain):
        return [(point.x, point.y) for point in (
            line_chain.CPoint(index) for index in range(line_chain.PointCount())
        )]

    zones = []
    for zone in board.Zones():
        if zone.GetIsRuleArea():
            continue
        for layer in zone.GetLayerSet().Seq():
            shapes = zone.GetFilledPolysList(layer)
            regions = [
                [
                    ring(shapes.COutline(index)),
                    [ring(shapes.CHole(index, hole)) for hole in range(shapes.HoleCount(index))],
                ]
                for index in range(shapes.OutlineCount())
            ]
            zones.append([zone.GetNetname(), board.GetLayerName(layer), regions])
    return {"native_version": pcbnew.Version(), "zones": zones}


def compare(manifest_path, case):
    from collections import defaultdict

    from kiutils.board import Board
    from shapely import set_precision
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    manifest = json.loads(manifest_path.read_text())
    checkpoint = next(
        record for record in manifest["cases"] if record["id"] == case and record["status"] == "complete"
    )
    pcb = Path(checkpoint["outdir"]) / "routed.kicad_pcb"
    digest = hashlib.sha256(pcb.read_bytes()).hexdigest()
    if digest != checkpoint["artifacts"][str(pcb)]:
        raise ValueError(f"Board hash does not match the completed checkpoint: {pcb}")

    result = subprocess.run(
        ["bash", "-c", 'source scripts/env.sh && exec /usr/bin/python3 "$@"', "native-reader", __file__, "--read-native", str(pcb)],
        check=True, capture_output=True, text=True, timeout=30,
    )
    native_data = json.loads(result.stdout)
    native, independent = defaultdict(list), defaultdict(list)
    for net, layer, regions in native_data["zones"]:
        for outline, holes in regions:
            def mm(ring):
                return [(x / 1_000_000, y / 1_000_000) for x, y in ring]
            native[net, layer].append(Polygon(mm(outline), [mm(hole) for hole in holes]))

    parsed = Board.from_file(str(pcb))
    for zone in parsed.zones:
        if zone.keepoutSettings:
            continue
        for fill in zone.filledPolygons:
            independent[zone.netName, fill.layer].append(Polygon([(p.X, p.Y) for p in fill.coordinates]))

    def aggregate(polygons):
        if any(not area.is_valid or area.is_empty or area.area <= 0 for area in polygons):
            raise ValueError("Parsed copper contains an invalid, empty or zero-area polygon")
        return unary_union([set_precision(area, GRID_MM) for area in polygons])

    copper = []
    for net, layer in sorted(native.keys() | independent.keys()):
        independent_cu = aggregate(independent[net, layer])
        native_cu = aggregate(native[net, layer])
        copper.append({
            "net": net, "layer": layer, "independent_area_mm2": independent_cu.area,
            "native_area_mm2": native_cu.area,
            "symmetric_difference_mm2": independent_cu.symmetric_difference(native_cu).area,
            "equal": not native_cu.is_empty and independent_cu.equals(native_cu),
        })

    return {
        "case": case, "board_sha256": digest, "native_version": native_data["native_version"],
        "grid_mm": GRID_MM, "native_stderr": result.stderr,
        "copper": copper, "passed": bool(copper) and all(row["equal"] for row in copper),
        "scope": "Saved zone fills only. Native KiCad API versus independent KiUtils/Shapely; no refill, DRC, or fabrication signoff.",
    }


if __name__ == "__main__":
    if sys.argv[1] == "--read-native":
        data = native_read(sys.argv[2])
    else:
        data = compare(Path(sys.argv[1]), sys.argv[2])
    print(json.dumps(data, indent=2))
