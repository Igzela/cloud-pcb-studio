"""Compare each differential route's outer-layer projection to native GND."""
import json
from pathlib import Path
import sys

from kiutils.board import Board
from shapely.geometry import LineString

from bounds import centerline, measure_differential_paths
from native_copper import copper_artwork


def coverage(board_path, spec, cam):
    board = Board.from_file(str(board_path))
    ref = {outer: copper_artwork(cam, inner)[0].buffer(-.10)
           for outer, inner in (("F.Cu", "In1.Cu"), ("B.Cu", "In2.Cu"))}
    measured = {}
    for pair in measure_differential_paths(board, spec)["pairs"]:
        for net, result in pair["paths"].items():
            if result["length_mm"] is None:
                measured[net] = None
                continue
            missing = dict.fromkeys(ref, 0.)
            route_mm = dict.fromkeys(ref, 0.)
            route = centerline(board, pair, net)
            for a, b in zip(route, route[1:]):
                if a[0] != b[0] or a[0] not in ref:
                    continue
                line = LineString([a[1:], b[1:]])
                route_mm[a[0]] += line.length
                missing[a[0]] += line.difference(ref[a[0]]).length
            measured[net] = {"outer_path_mm": route_mm, "missing_native_projection_mm": missing}
    return measured


run, original_board, spec_file = map(Path, sys.argv[1:])
spec = json.loads(spec_file.read_text())
results = {"original": coverage(original_board, spec, run / "original-gerber")}
for tag in ("control", "candidate"):
    results[tag] = coverage(run / (tag + "-refilled.kicad_pcb"), spec, run / (tag + "-gerber"))
print(json.dumps(results, indent=2))
