"""Independently check the two native Excellon exports of a KiCad board."""

import argparse
import json
from pathlib import Path

from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drill_files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('board', type=Path)
    parser.add_argument('pth', type=Path, help='Plated drill file')
    parser.add_argument('npth', type=Path, help='Non-plated drill file')
    parser.add_argument('--y-flip-mm', type=float, required=True, help='Value of H in the native export transform (x, H - y)')
    args = parser.parse_args()
    report = audit_fabrication_drill_files(args.board, args.pth, args.npth, y_flip_mm=args.y_flip_mm)
    print(json.dumps(report, indent=2))
    return {'PASS': 0, 'FAIL': 1, 'UNKNOWN': 2}[report['status']]


if __name__ == '__main__':
    raise SystemExit(main())
