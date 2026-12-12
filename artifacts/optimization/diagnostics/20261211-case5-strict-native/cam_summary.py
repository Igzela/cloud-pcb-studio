"""Compare archived, identically-refilled control and candidate native CAM output."""
from collections import Counter
import json
from pathlib import Path
import re
import sys

from gerbonara import GerberFile
from gerbonara.graphic_objects import Flash, Line
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union

from cloud_pcb.verify_gate.gerber_drc import _gerber_layer_union
from native_copper import SUFFIX, copper_artwork


def round6(value):
    return round(value, 6)


def paths(directory, extension):
    path, = directory.glob(f"*{extension}")
    return path


def copper_cuts(directory):
    artwork = GerberFile.open(paths(directory, ".gm1"))
    if any(not isinstance(obj, Line) for obj in artwork.objects):
        raise ValueError("unexpected outline geometry")
    lines = [LineString([(obj.x1, -obj.y1), (obj.x2, -obj.y2)]) for obj in artwork.objects]
    outline, = polygonize(lines)
    return outline


def summarize_components(shape):
    areas = sorted((part.area for part in (shape.geoms if hasattr(shape, "geoms") else (shape,))), reverse=True)
    area = sum(areas)
    return {"area_mm2": round6(area), "components": len(areas), "components_at_least_0.01_mm2": sum(part >= .01 for part in areas),
            "largest_component_mm2": round6(areas[0]), "largest_component_area_fraction": round6(areas[0] / area)}


def difference(before, after):
    return {"added_mm2": round6(after.difference(before).area), "removed_mm2": round6(before.difference(after).area)}


def drill_items(directory, plating):
    lines = paths(directory, f"-{plating}.drl").read_text().splitlines()
    if "METRIC" not in lines or "G90" not in lines or not any("absolute / metric / decimal" in row for row in lines):
        raise ValueError("expected native decimal absolute metric drill program")
    tools = {}
    active = None
    hits = Counter()
    coordinate = r"X(-?\d+(?:\.\d+)?)Y(-?\d+(?:\.\d+)?)"
    for line in lines:
        if not line or line.startswith(";") or line in {"M48", "FMAT,2", "METRIC", "%", "G90", "G05", "M30"}:
            continue
        if definition := re.fullmatch(r"T(\d+)C(\d+(?:\.\d+)?)", line):
            tools[definition[1]] = float(definition[2])
        elif selection := re.fullmatch(r"T(\d+)", line):
            active = tools[selection[1]]
        elif hit := re.fullmatch(coordinate, line):
            hits[(float(hit[1]), -float(hit[2]), active)] += 1
        elif slot := re.fullmatch(coordinate + "G85" + coordinate, line):
            start, finish = sorted(((float(slot[1]), -float(slot[2])), (float(slot[3]), -float(slot[4]))))
            hits[(*start, *finish, active)] += 1
        else:
            raise ValueError(f"unsupported native command {line}")
    return hits


def describe_delta(before, after):
    return {"before_count": sum(before.values()), "after_count": sum(after.values()),
            "removed": list(sorted((before - after).elements())), "added": list(sorted((after - before).elements()))}


def drc_signature(item):
    return (item["type"], item["description"], tuple(sorted((row["pos"]["x"], row["pos"]["y"], row["description"])
                                                           for row in item["items"])))


def drill_ring(directory, via, layer):
    flashes = [obj for obj in GerberFile.open(paths(directory, f".{SUFFIX[layer]}")).objects
               if isinstance(obj, Flash) and (obj.x, -obj.y) == via[:2] and obj.attrs.get(".N") == ("/U2D_N",)]
    flash, = flashes
    return {"diameter_mm": round6(flash.aperture.diameter),
            "radial_annulus_mm": round6((flash.aperture.diameter - via[2]) / 2)}


run = Path(sys.argv[1])
directories = {tag: run / (tag + "-gerber") for tag in ("original", "control", "candidate")}
board_edges = {tag: copper_cuts(directory) for tag, directory in directories.items()}
controls_equal_outline = board_edges["original"].equals(board_edges["control"]) and board_edges["control"].equals(board_edges["candidate"])
cam_geometry = {}
for layer in SUFFIX:
    state = {tag: copper_artwork(directory, layer) for tag, directory in directories.items()}
    rows = {}
    for tag, (ground, copper) in state.items():
        whole = unary_union(list(copper.values()))
        rows[tag] = {"ground_region": summarize_components(ground),
                     "ground_region_and_tagged_gnd_copper": summarize_components(copper["GND"]),
                     "all_copper_area_mm2": round6(whole.area),
                     "copper_to_edge_mm": round6(whole.distance(board_edges[tag].boundary)),
                     "copper_outside_outline_mm2": round6(whole.difference(board_edges[tag]).area)}
    cam_geometry[layer] = {"measurements": rows,
                           "ground_change_original_to_refilled_control": difference(state["original"][0], state["control"][0]),
                           "ground_change_refilled_control_to_candidate": difference(state["control"][0], state["candidate"][0])}
for extension in (".gts", ".gtp"):
    masks = {tag: _gerber_layer_union(paths(directory, extension))[0] for tag, directory in directories.items()}
    cam_geometry[extension] = {"original_to_refilled_control": difference(masks["original"], masks["control"]),
                              "refilled_control_to_candidate": difference(masks["control"], masks["candidate"])}
drills = {plating: {tag: drill_items(directory, plating) for tag, directory in directories.items()} for plating in ("PTH", "NPTH")}
drill_deltas = {plating: {"original_to_control": describe_delta(items["original"], items["control"]),
                         "control_to_candidate": describe_delta(items["control"], items["candidate"])} for plating, items in drills.items()}
added_pth = drill_deltas["PTH"]["control_to_candidate"]["added"]
if any(len(row) != 3 for row in added_pth):
    raise ValueError("expected new circular PTH only")
control_drc = json.loads((run / "native-control-drc.json").read_text())
candidate_drc = json.loads((run / "native-candidate-drc.json").read_text())
counts = {tag: Counter(row["type"] for row in report["violations"]) for tag, report in (("control", control_drc), ("candidate", candidate_drc))}
old_signatures = {drc_signature(item) for item in control_drc["violations"]}
new_rows = [item for item in candidate_drc["violations"] if drc_signature(item) not in old_signatures]
new_via_locations = {item[:2] for item in added_pth}
native_new_via_violations = [{"type": item["type"], "description": item["description"], "items": item["items"]}
                             for item in new_rows if any((row["pos"]["x"], row["pos"]["y"]) in new_via_locations
                                                         and row["description"].startswith("Via [/U2D_N]") for row in item["items"])]
print(json.dumps({"same_native_edge_outline": controls_equal_outline, "native_cam": cam_geometry,
                  "native_drill_and_annulus": {"programs": drill_deltas,
                      "new_pth_with_four_layer_annulus": [{"drill_xy_diameter_mm": via,
                          "artwork_flash": {layer: drill_ring(directories["candidate"], via, layer) for layer in SUFFIX}}
                          for via in added_pth]},
                  "native_drc": {"same_physical_drc_multiset": Counter(map(drc_signature,control_drc["violations"])) == Counter(map(drc_signature,candidate_drc["violations"])),"violation_counts": counts,
                      "unconnected_items": {"control": len(control_drc["unconnected_items"]), "candidate": len(candidate_drc["unconnected_items"])},
                      "new_violation_rows_after_normalization": len(new_rows), "new_via_violations": native_new_via_violations}}, indent=2))
