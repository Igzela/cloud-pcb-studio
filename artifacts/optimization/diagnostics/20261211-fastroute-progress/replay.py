"""Replay the production progress parser on the four frozen Case 5 logs."""
import argparse
import hashlib
import json
from pathlib import Path

from cloud_pcb.general_solver.router_logs import fastroute_progress


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('logs', type=Path)
    base = parser.parse_args().logs
    expected = {'control': (25, 17), 'plated-lands': (13, 11)}
    evidence = {}
    for arm, counts in expected.items():
        rows = {}
        for stage, count in zip(('primary', 'individual'), counts, strict=True):
            path = base / arm / f'fastroute_{stage}.log'
            content = path.read_bytes()
            report = fastroute_progress(content.decode('utf-8'))
            if report is None or report['pass_reports'] != count or report['internal_time_limit']['seconds'] != 110:
                raise ValueError(f'unexpected frozen router evidence: {path}')
            if report['pass_reports_before_limit'] != count - 1:
                raise ValueError(f'unexpected count before the deadline: {path}')
            rows[stage] = dict(sha256=hashlib.sha256(content).hexdigest(), **report)
        evidence[arm] = rows
    print(json.dumps(evidence, indent=2))


if __name__ == '__main__':
    main()
