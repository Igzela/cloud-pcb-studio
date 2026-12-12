import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

from cloud_pcb.general_solver.run_blind import run_blind_solver


class PrimaryInputsReady(Exception):
    pass


def main():
    root = Path(sys.argv[1]).resolve()
    source = root / "case5.json"
    prepared = root / "prepared"
    expected_source = sys.argv[2]
    if hashlib.sha256(source.read_bytes()).hexdigest() != expected_source:
        raise ValueError("Case 5 spec digest mismatch")

    def capture(args, **kwargs):
        if args[0] != "fastroute" or args[1:3] != ["-de", str(prepared / "board.dsn")]:
            raise RuntimeError(f"Unexpected subprocess while preparing primary input: {args[0]}")
        receipt = json.loads((prepared / "fastroute_initial_input.json").read_text())
        real_input = Path(args[2]).read_bytes()
        saved_input = (prepared / receipt["path"]).read_bytes()
        if saved_input != real_input or hashlib.sha256(saved_input).hexdigest() != receipt["sha256"]:
            raise ValueError("Initial DSN was not captured exactly")
        (root / "prepared-command.json").write_text(json.dumps(args, indent=2) + "\n")
        raise PrimaryInputsReady

    try:
        with patch("cloud_pcb.general_solver.run_blind.subprocess.run", side_effect=capture):
            run_blind_solver(source, prepared, dense_escape_repair=True)
    except PrimaryInputsReady:
        return
    raise RuntimeError("Did not reach FastRoute primary invocation")


if __name__ == "__main__":
    main()
