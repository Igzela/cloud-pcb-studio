import hashlib
import json
import re
from pathlib import Path

scratch = Path('.run/primary-route-budget')
design = Path('artifacts/optimization/runs/20261202T060303549673Z-primary-route-budget-full/case5/dense_escape_candidate/micro_escape')
binary = Path('bin/fastroute')
trials = [
    ('case5-micro120-control', 120, 'wall', 'unrestricted'),
    ('case5-micro145', 145, 'wall', 'unrestricted'),
    ('case5-micro-count', 145, 'count', 'unrestricted'),
    ('case5-micro-count-one-cpu', 145, 'count', 'cpu0'),
    ('case5-micro-wall-one-cpu', 145, 'wall', 'cpu0'),
    ('case5-micro-wall120-one-cpu', 120, 'wall', 'cpu0'),
]
phases = re.compile(r'Auto-routing stage completed: .*? completed in ([\d.]+) seconds, final score: ([\d.]+) \((\d+) unrouted and (\d+) violations\)')

def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()

inputs = {name: digest(design / name) for name in ('board.dsn', 'pair_tuning.txt')}
verified = {}
for name, deadline, mode, cpus in trials:
    path = scratch / name
    assert {input_name: digest(path / input_name) for input_name in inputs} == inputs
    report = json.loads((path / 'fastroute_report.json').read_text())
    log = (path / 'router.log').read_text()
    verified[name] = dict(deadline_s=deadline, subprocess_timeout_s=160, budget_mode=mode, cpu_affinity=cpus,
                          ses_sha256=digest(path / 'board_fastroute.ses'), router_report_sha256=digest(path / 'fastroute_report.json'),
                          raw_unrouted=report['stats']['unrouted'], raw_spacing=report['stats']['violations'],
                          route_s=report['time_s']['route'], open_nets=[entry['net'] for entry in report['unrouted']],
                          phases=[dict(seconds=float(sec), score=float(score), unrouted=int(opens), violations=int(violations))
                                  for sec, score, opens, violations in phases.findall(log)])
print(json.dumps(dict(scope='fixed-DSN raw route comparison at documented CPU affinities',
                      case='case5', source_case=str(design), input_sha256=inputs, fastroute_sha256=digest(binary),
                      trials=verified), ensure_ascii=False, indent=2))
