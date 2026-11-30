"""Measure the exposed Case 4 routing change using retained artifacts only."""
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
import sys

from kiutils.board import Board
from kiutils.items.brditems import Arc, Segment, Via

from cloud_pcb.general_solver.geometry import arc_length_mm
from cloud_pcb.layout_route.dsn_ses_bridge import parse_ses

BASE = "artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape"
CANDIDATE = "artifacts/optimization/runs/20261130T012722811412Z-native-zones-resumed"
CASE = "case4"
IMMUTABLE_FILES = (
    "effective_spec.json", "board.dsn", "board_freerouting.dsn",
    "diff_pairs.txt", "pair_tuning.txt", "board_fastroute_individual.ses",
    "board_freerouting.ses", "direct_repair_replay/fixed.dsn",
)
EVIDENCE_FILES = IMMUTABLE_FILES + (
    "routed.kicad_pcb", "board_unrouted.kicad_pcb", "board_fastroute.ses",
    "fastroute_primary.log", "direct_repair_replay/fixed.ses",
    "fastroute_before_direct_repair_report.json", "blind_run_report.json", "metrics.json",
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def xy(position):
    return (position.X, position.Y)


def pose(position):
    return (position.X, position.Y, position.angle or 0)


def length_totals(rows):
    by_net, by_layer = defaultdict(float), defaultdict(float)
    for net, layer, length in rows:
        by_net[net] += length
        by_layer[layer] += length
    return (by_net, by_layer)


def pcb_geometry(path):
    board = Board.from_file(str(path))
    nets = {net.number: net.name for net in board.nets}
    footprint_state = Counter()
    for fp in board.footprints:
        pads = tuple(sorted((
            str(p.number), p.type, p.shape, pose(p.position), xy(p.size), tuple(p.layers),
            p.net.name if p.net else "",
        ) for p in fp.pads))
        footprint_state[fp.properties.get("Reference"), fp.layer, pose(fp.position), pads] += 1
    copper = Counter()
    rows = []
    for item in board.traceItems:
        net = nets[item.net]
        if isinstance(item, Segment):
            end_points = tuple(sorted((xy(item.start), xy(item.end))))
            copper[net, "segment", item.layer, item.width, end_points] += 1
            length = math.dist(*end_points)
        elif isinstance(item, Arc):
            copper[net, "arc", item.layer, item.width,
                   tuple(sorted((xy(item.start), xy(item.end)))), xy(item.mid)] += 1
            length = arc_length_mm(xy(item.start), xy(item.mid), xy(item.end))
        elif isinstance(item, Via):
            copper[net, "via", tuple(item.layers), item.size, item.drill, xy(item.position)] += 1
            continue
        else:
            raise ValueError(type(item))
        rows.append((net, item.layer, length))
    return footprint_state, copper, length_totals(rows)


def ses_geometry(path):
    sample = parse_ses(path)
    return length_totals((
        s["net"], s["layer"], math.dist((s["x1"], s["y1"]), (s["x2"], s["y2"])),
    ) for s in sample["segments"])


def delta_rows(old, new):
    keys = old.keys() | new.keys()
    return sorted((
        {"name": key, "baseline": round(old.get(key, 0), 6), "candidate": round(new.get(key, 0), 6),
         "delta": round(new.get(key, 0) - old.get(key, 0), 6)}
        for key in keys if abs(new.get(key, 0) - old.get(key, 0)) > 1e-7
    ), key=lambda row: (-abs(row["delta"]), row["name"]))


def router_command(archived, directory):
    root = str(directory) + "/"
    return [re.sub(r"/(?:[^/]+/)*artifacts/optimization/runs/[^/]+/case4/", root, flag)
            for flag in archived]


def relevant_log(directory):
    rx = re.compile(r"Multi-start variant|Optimization stage|Optimizer time budget|Optimizer pass #\d+ (?:was completed|candidate rejected)|Stage timed out|Optimizer stage timed out|--max-time|routing finished|diff pairs? .*finished|diff pair .*length difference")
    return [line for line in (directory / "fastroute_primary.log").read_text().splitlines() if rx.search(line)]


def main():
    baseline, candidate = (Path(directory) / CASE for directory in (BASE, CANDIDATE))
    manifests = [read(p.parent / "manifest.json") for p in (baseline, candidate)]
    before, after = (read(p / "blind_run_report.json") for p in (baseline, candidate))
    old_pcb, new_pcb = (pcb_geometry(p / "routed.kicad_pcb") for p in (baseline, candidate))
    old_ses, new_ses = (ses_geometry(p / "board_fastroute.ses") for p in (baseline, candidate))
    if old_pcb[0] != new_pcb[0]:
        raise ValueError("saved footprint pose or pad declarations differ")
    for filename in IMMUTABLE_FILES:
        if (baseline / filename).read_bytes() != (candidate / filename).read_bytes():
            raise ValueError(f"expected matched inputs and controls, differed for {filename}")
    if before["direct_repair"] != after["direct_repair"] or before["routing_mode"] != after["routing_mode"]:
        raise ValueError("route mode or direct repair changed")
    commands = [
        router_command(report["router_processes"][0]["command"], Path("<case4-sandbox>"))
        for report in (before, after)
    ]
    if commands[0] != commands[1]:
        raise ValueError("primary command flags differ")
    stats_names = ("unrouted", "violations", "vias", "traces", "trace_length_mm", "router_score", "optimizer_score")
    changed_copper_net = set((old_pcb[1] - new_pcb[1]) | (new_pcb[1] - old_pcb[1]))
    pcb_by_net_old, pcb_by_layer_old = old_pcb[2]
    pcb_by_net_new, pcb_by_layer_new = new_pcb[2]
    report = {
        "case": CASE,
        "scope": "Read-only audit of two exposed Case 4 artifact sets. No rerouting or changes to either board.",
        "hashes": {
            label: {
                "directory": str(directory),
                "fastroute_executable_sha256": manifest["code"]["bin/fastroute"],
                "platform": manifest["platform"],
                "python": manifest["python"],
                "artifacts_sha256": {file: sha(directory / file) for file in EVIDENCE_FILES},
            }
            for label, directory, manifest in zip(("baseline", "candidate"), (baseline, candidate), manifests)
        },
        "identical_file_content": list(IMMUTABLE_FILES),
        "footprint_poses_and_pad_declarations_identical": True,
        "footprint_count": sum(old_pcb[0].values()),
        "primary_command_flags": commands[0],
        "selected_routing_mode": before["routing_mode"],
        "identical_direct_repair": before["direct_repair"],
        "observed_primary_log_phases": {
            label: relevant_log(directory)
            for label, directory in zip(("baseline", "candidate"), (baseline, candidate))
        },
        "before_direct_repair_router_stats": {
            label: {name: report["stats"][name] for name in stats_names}
            for label, report in (
                (label, read(directory / "fastroute_before_direct_repair_report.json"))
                for label, directory in zip(("baseline", "candidate"), (baseline, candidate))
            )
        },
        "saved_board_metrics": {
            label: read(directory / "metrics.json")["values"]
            for label, directory in zip(("baseline", "candidate"), (baseline, candidate))
        },
        "saved_tracks_length_mm": {
            "baseline": round(sum(pcb_by_net_old.values()), 6),
            "candidate": round(sum(pcb_by_net_new.values()), 6),
            "net_deltas": delta_rows(pcb_by_net_old, pcb_by_net_new),
            "layer_deltas": delta_rows(pcb_by_layer_old, pcb_by_layer_new),
            "changed_copper_net_count": len({row[0] for row in changed_copper_net}),
            "changed_segment_arc_via_multiset_count": len(changed_copper_net),
        },
        "primary_ses_tracks_length_mm": {
            "baseline": round(sum(old_ses[0].values()), 6),
            "candidate": round(sum(new_ses[0].values()), 6),
            "net_deltas": delta_rows(old_ses[0], new_ses[0]),
            "layer_deltas": delta_rows(old_ses[1], new_ses[1]),
        },
    }
    json.dump(report, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
