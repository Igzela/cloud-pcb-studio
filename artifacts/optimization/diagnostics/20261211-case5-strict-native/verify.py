"""Remeasure route, clearance and reference copper independently from saved PCB."""
import json
import math
import sys
from collections import Counter
from pathlib import Path

from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from bounds import NEG, POS, sha, terminal_land
from detour import LAYERS, VIA_REFERENCE_MARGIN
from native_copper import copper_artwork
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.trace_widths import MINIMUM_TRACK_WIDTH_MM, audit_trace_width_file


def track_key(item, net_names=None):
    net = item.net if net_names is None else net_names[item.net]
    if isinstance(item, Segment):
        ends = sorted([(round(position.X, 6), round(position.Y, 6)) for position in (item.start, item.end)])
        return (net, item.layer, "line", tuple(ends), item.width)
    if isinstance(item, Via):
        return (net, tuple(sorted(item.layers)), "via", (round(item.position.X, 6), round(item.position.Y, 6)), item.size, item.drill)
    raise ValueError("unexpected routed geometry")


def foreign_track_keys(board):
    net_names = {net.number: net.name for net in board.nets}
    return Counter(track_key(item, net_names) for item in board.traceItems if net_names[item.net] != NEG)


def lines_clearance(geom, radius, artwork):
    clearance, name = min((geom.distance(copper) - radius, net or "unassigned artwork")
                          for net, copper in artwork.items() if net != NEG)
    return {"actual_mm": clearance, "near_net": name}


def lvs(board, spec, report):
    record = audit_general_board(board, spec, report["placed_positions"], report["keepouts"])
    return {key: record[key] for key in ("lvs_opens", "lvs_shorts", "via_in_pad_violations")}


control_path, refilled_control_path, candidate_path, spec_path, report_path, search_path, control_art, candidate_art = map(Path, sys.argv[1:])
control, refilled_control, candidate = [Board.from_file(str(path)) for path in (control_path, refilled_control_path, candidate_path)]
spec, report, search = [json.loads(path.read_text()) for path in (spec_path, report_path, search_path)]
outline = spec["board_outline_mm"]
outline["width"] = 51.85
for vertex in outline["vertices_mm"]:
    if vertex[0] == 51.5:
        vertex[0] = 51.85
search_winner = search["top_candidates"][0]
artwork = {layer: copper_artwork(candidate_art, layer) for layer in LAYERS}
unchanged_artwork = {layer: copper_artwork(control_art, layer)[0] for layer in LAYERS}
net = next(net.number for net in candidate.nets if net.name == NEG)
old_keys, refilled_keys, new_keys = map(foreign_track_keys, (control, refilled_control, candidate))
pair, = [item for item in measure_differential_paths(candidate, spec)["pairs"] if item["pos_net"] == POS]
lands = unary_union([terminal_land(candidate, ref, pin) for name in (POS, NEG) for ref, pin in spec["nets"][name]])
vias = [item for item in candidate.traceItems if item.net == net and isinstance(item, Via)]
via_points = [Point(item.position.X, item.position.Y) for item in vias]
preexisting_vias = [item for item in control.traceItems if item.net == net and isinstance(item, Via)]
if len(vias) != 2 or preexisting_vias:
    raise ValueError("saved board does not have just two added N vias")
via_ref_moats = unary_union([point.buffer(VIA_REFERENCE_MARGIN) for point in via_points])
reference = {layer: artwork[plane][0].buffer(-.10) for layer, plane in (("F.Cu", "In1.Cu"), ("B.Cu", "In2.Cu"))}
changes = []
for layer in ("F.Cu", "B.Cu"):
    expected = search_winner["front_leads_xy_mm"] if layer == "F.Cu" else list(zip(search_winner["bottom_xy_mm"], search_winner["bottom_xy_mm"][1:]))
    for a, b in expected:
        key = tuple(sorted((tuple(round(c, 6) for c in a), tuple(round(c, 6) for c in b))))
        saved, = [track for track in candidate.traceItems if track.net == net and isinstance(track, Segment)
                  and track.layer == layer and track_key(track)[3] == key]
        line = LineString(key)
        changes.append({"layer": layer, "centerline_mm": key,
                        "off_pad_mm": line.distance(lands) - saved.width / 2,
                        "plane_gap_outside_transition_mm": line.difference(via_ref_moats).difference(reference[layer]).length,
                        **lines_clearance(line, saved.width / 2, artwork[layer][1])})
via_clearances = [{"center_mm": point.coords[0], "off_pad_mm": point.distance(lands) - via.size / 2,
                   "layers": {layer: lines_clearance(point, via.size / 2, artwork[layer][1]) for layer in LAYERS}}
                  for point, via in zip(via_points, vias)]
ground_delta = {layer: {"added_mm2": artwork[layer][0].difference(unchanged_artwork[layer]).area,
                        "removed_mm2": unchanged_artwork[layer].difference(artwork[layer][0]).area}
                for layer in LAYERS}
print(json.dumps({"source_sha256": sha(control_path), "filled_control_sha256": sha(refilled_control_path),
                  "candidate_sha256": sha(candidate_path),
                  "source_lvs": lvs(control, spec, report), "filled_control_lvs": lvs(refilled_control, spec, report),
                  "candidate_lvs": lvs(candidate, spec, report),
                  "all_foreign_tracks_and_vias_unchanged": old_keys == new_keys == refilled_keys,
                  "unchanged_foreign_tracks_and_vias": sum((old_keys & new_keys).values()),
                  "nominal_pair": pair, "changed_tracks": changes, "new_vias": via_clearances,
                  "via_spacing_mm": via_points[0].distance(via_points[1]),
                  "full_board_width": audit_trace_width_file(candidate_path, MINIMUM_TRACK_WIDTH_MM),
                  "native_artwork_ground_delta_refill_control_to_candidate_mm2": ground_delta,
                  "control_refill_ground_copper": compare_reference_pours(control, refilled_control, "GND"),
                  "candidate_vs_control_refill_ground_copper": compare_reference_pours(refilled_control, candidate, "GND")}, indent=2))
