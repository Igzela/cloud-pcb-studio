"""Re-measure archived candidates using their saved input and actual optimization review."""
from pathlib import Path
import json
import sys

from cloud_pcb.general_solver.optimization import report_metrics

run = Path(sys.argv[1])
results = {}
for case in ('case1','case2','case3','case4','case5','case10','case11'):
    root = run/case
    result = report_metrics(json.loads((root/'blind_run_report.json').read_text()),
                            root/'routed.kicad_pcb', json.loads((root/'effective_spec.json').read_text()),
                            verify_drills=True)
    results[case] = {key: result[key] for key in ('terminal_inventory','hard_pass','failed_gates','evidence_errors')}
print(json.dumps(results, indent=2, sort_keys=True))
