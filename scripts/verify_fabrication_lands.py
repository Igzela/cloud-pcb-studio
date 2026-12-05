"""Check a saved PCB against a general solver's copper Gerber packet."""

import argparse
import json
from pathlib import Path

from cloud_pcb.verify_gate.fabrication_lands import audit_fabrication_lands


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcb", type=Path, help="saved routed.kicad_pcb")
    parser.add_argument("gerbers", type=Path, help="directory with solver *_Cu.gbr output")
    parser.add_argument("--y-flip-mm", required=True, type=float,
                        help="solver Y datum, typically effective_spec.json board_outline_mm.height")
    args = parser.parse_args()
    report = audit_fabrication_lands(args.pcb, args.gerbers, y_flip_mm=args.y_flip_mm)
    print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
    return {"PASS": 0, "FAIL": 1, "UNKNOWN": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
