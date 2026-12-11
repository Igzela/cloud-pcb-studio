"""Verify a completed PCB manufacturing packet against its original archived source."""

import argparse
import json
from pathlib import Path

from pyparsing import ParseBaseException
from shapely.errors import GEOSException

from cloud_pcb.verify_gate.complete_fabrication_lands import verify_completed_fabrication_lands


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path, help="completed CAM directory containing receipt.json")
    parser.add_argument("case_dir", type=Path, help="archived case directory before completion")
    parser.add_argument("manifest", type=Path, help="trusted original solver run manifest")
    args = parser.parse_args()
    try:
        report = verify_completed_fabrication_lands(args.packet, args.case_dir, args.manifest)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError,
            SyntaxError, SyntaxWarning, ParseBaseException, GEOSException) as exc:
        print(json.dumps(dict(status="REJECTED", error=str(exc)), ensure_ascii=False))
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
