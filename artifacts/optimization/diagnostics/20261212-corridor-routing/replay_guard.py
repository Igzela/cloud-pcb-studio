"""Run the open-net comparison in isolation. Do not infer overall eligibility from partial evidence."""
import json
from pathlib import Path
import sys

from cloud_pcb.general_solver.optimization import _compare_open_nets


def guard(case, data):
    def snapshot(arm):
        rows = data[arm]['lvs_opens']
        return dict(values=dict(opens=len(rows)), serialized_electrical=dict(status='FAIL', lvs_opens=rows))

    regressions, invalid = [], []
    _compare_open_nets(case, snapshot('source'), snapshot('locked'), regressions, invalid)
    if invalid:
        raise ValueError(invalid)
    return regressions


root = Path(sys.argv[1])
print(json.dumps({case:guard(case,json.loads((root/case/'audit.json').read_text()))
                  for case in ('case1','case4','case5')},indent=2))
