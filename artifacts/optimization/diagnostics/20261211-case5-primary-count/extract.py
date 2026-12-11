"""Summarize the two pre-registered count budgets without dropping stage boundaries."""

import hashlib
import json
from pathlib import Path
import re
import sys


PASS = re.compile(
    r"^\s*(\d+\.\d+) INFO +Auto-routing pass #(\d+) was completed in (\d+\.\d+) seconds "
    r"with score (\S+) \((\d+) unrouted and (\d+) violations?\) "
    r"\(routed (\d+), failed (\d+), ripped (\d+)\)\."
)


def read_arm(root, budget):
    directory = root / f"pass-{budget}"
    log = (directory / "router.log").read_text()
    stages = []
    stage = "pairs_fixed"
    for line in log.splitlines():
        if "diff pairs released:" in line:
            stage = "pairs_released"
        if "Auto-routing stage started with baseline score " in line:
            stages.append({"phase": stage, "passes": []})
        match = PASS.match(line)
        if match is None:
            continue
        elapsed, number, seconds, score, unrouted, violations, routed, failed, ripped = match.groups()
        rows = stages[-1]["passes"]
        if int(number) != len(rows) + 1:
            raise ValueError(f"Unexpected pass index in {directory}: {number}")
        rows.append(
            {"index": int(number), "elapsed_s": float(elapsed), "duration_s": float(seconds),
             "work": {"score": float(score), "unrouted": int(unrouted), "violations": int(violations),
                      "routed": int(routed), "failed": int(failed), "ripped": int(ripped)}}
        )
    report = directory / "report.json"
    ses = directory / "board.ses"
    return {
        "requested_passes": budget, "exit_code": int((directory / "exit.txt").read_text()),
        "count_mode": "board time limits: Count" in log,
        "stage_wall_clock_disabled": "stage wall clock limits: disabled" in log,
        "internal_limit_warning": bool(re.search(r"--max-time \(\d+ s\) reached:", log)),
        "stages": stages, "report": json.loads(report.read_text()) if report.is_file() else None,
        "ses_sha256": hashlib.sha256(ses.read_bytes()).hexdigest() if ses.is_file() else None,
    }


def compare(control, trial):
    stages = {}
    for left, right in zip(control["stages"], trial["stages"]):
        if left["phase"] != right["phase"]:
            break
        prefix = 0
        for before, after in zip(left["passes"], right["passes"]):
            if before["work"] != after["work"]:
                break
            prefix += 1
        stages[left["phase"]] = {
            "pass_counts": [len(left["passes"]), len(right["passes"])],
            "matching_work_prefix": prefix,
        }
    return stages


root = Path(sys.argv[1])
control, trial = (read_arm(root, budget) for budget in (8, 18))
print(json.dumps({"arms": [control, trial], "by_stage": compare(control, trial)}, indent=2))
