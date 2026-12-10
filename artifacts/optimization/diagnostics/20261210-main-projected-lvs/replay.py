"""Compare only the legacy projected LVS field on the frozen Case 5 CAM arms."""

import hashlib
import json
from pathlib import Path
import sys

from kiutils.board import Board
from shapely.geometry import Polygon
from shapely.ops import unary_union

from cloud_pcb.general_solver.run_blind import _audit_blind_output
from cloud_pcb.verify_gate.reference_pours import _collect_fills


def read(path):
    return json.loads(path.read_text())


def digest(content):
    return hashlib.sha256(content).hexdigest()


root = Path(sys.argv[1])
results = {}
for label in ("control", "plated-lands"):
    run = root / label
    board_path = run / "routed.kicad_pcb"
    board = Board.from_file(str(board_path))
    report = read(run / "blind_run_report.json")
    spec = read(run / "effective_spec.json")
    dimensions = spec["board_outline_mm"]
    fills, issues, errors = _collect_fills(board, "GND")
    if errors or any(issues.values()):
        raise ValueError(f"Unexpected GND saved zone issues: {errors} {issues}")
    pours = {layer: unary_union(shapes) for layer, shapes in fills.items()}
    current = _audit_blind_output(board, Polygon(dimensions["vertices_mm"]), pours, run / "gerbers", dimensions["height"])
    projected = current.pop("lvs_opens")
    results[label] = dict(board_sha256=digest(board_path.read_bytes()), projected_lvs_opens=projected,
                          rest_of_audit_sha256=digest(json.dumps(current, sort_keys=True).encode()),
                          independent_4layer_open_nets=sorted(item["net"] for item in report["audit"]["lvs_opens"]))
print(json.dumps(results, indent=2))
