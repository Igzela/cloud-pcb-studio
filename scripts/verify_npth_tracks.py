"""Check straight routed segments against round and slotted NPTH edges."""

import argparse
import json
from pathlib import Path

from cloud_pcb.verify_gate.npth_tracks import audit_npth_tracks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('board', type=Path)
    parser.add_argument('--min-clearance-mm', type=float, required=True)
    args = parser.parse_args()
    report = audit_npth_tracks(args.board, args.min_clearance_mm)
    print(json.dumps(report, indent=2, allow_nan=False))
    return {'PASS': 0, 'FAIL': 1, 'UNKNOWN': 2}[report['status']]


if __name__ == '__main__':
    raise SystemExit(main())
