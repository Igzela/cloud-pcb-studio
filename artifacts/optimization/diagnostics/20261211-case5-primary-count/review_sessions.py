"""Measure connectivity and differential paths on the two unpoured primary results."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from kiutils.board import Board

from cloud_pcb.layout_route.dsn_ses_bridge import merge_ses_into_board
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.gerber_drc import audit_general_board


def review(root, budget):
    arm = root / f"pass-{budget}"
    if int((arm / "exit.txt").read_text()) != 0:
        return {"status": "NOT_TESTED", "reason": "router did not exit cleanly"}
    source = root / "prepared"
    board = Board.from_file(str(source / "board_unrouted.kicad_pcb"))
    known = {net.name for net in board.nets}
    board, session = merge_ses_into_board(board, arm / "board.ses")
    nets = {item["net"] for kind in ("segments", "vias") for item in session[kind]}
    if nets - known:
        raise ValueError(f"Session references unknown nets: {sorted(nets - known)}")
    with TemporaryDirectory(prefix="primary-route-audit-") as temp:
        saved = Path(temp) / "routed.kicad_pcb"
        board.to_file(str(saved))
        board = Board.from_file(str(saved))
    spec = json.loads((source / "effective_spec.json").read_text())
    placed = {
        fp.properties["Reference"]: (fp.position.X, fp.position.Y, fp.position.angle or 0.0)
        for fp in board.footprints
    }
    actual = audit_general_board(board, spec, placed, [])
    return {
        "status": "MEASURED",
        "scope": "pre-pour LVS, via-in-pad and differential geometry",
        "lvs_opens": actual["lvs_opens"], "lvs_shorts": actual["lvs_shorts"],
        "via_in_pad_violations": actual["via_in_pad_violations"],
        "differential": measure_differential_paths(board, spec),
    }


def main():
    root = Path(sys.argv[1])
    print(json.dumps({budget: review(root, budget) for budget in (8, 18)}, indent=2))


if __name__ == "__main__":
    main()
