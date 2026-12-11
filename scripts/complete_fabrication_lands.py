"""Complete missing inner-layer lands in a frozen PCB manufacturing packet."""

import argparse
import json
from pathlib import Path

from pyparsing import ParseBaseException
from shapely.errors import GEOSException

from cloud_pcb.verify_gate.complete_fabrication_lands import complete_fabrication_lands


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case_dir", type=Path, help="completed case directory from a frozen solver run")
    parser.add_argument("manifest", type=Path, help="the original solver run manifest")
    parser.add_argument("destination", type=Path, help="new directory for the PCB, CAM, and evidence")
    args = parser.parse_args()
    try:
        report = complete_fabrication_lands(args.case_dir, args.manifest, args.destination)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError,
            SyntaxError, SyntaxWarning, ParseBaseException, GEOSException) as exc:
        print(json.dumps(dict(status="REJECTED", error=str(exc)), ensure_ascii=False))
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
