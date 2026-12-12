"""Compare retained claims with a saved board, then test stale clean claims on actual opens."""
import json
import sys
from hashlib import sha256
from pathlib import Path
from cloud_pcb.general_solver.optimization import report_metrics


def replay(folder):
    spec = json.loads((folder/'effective_spec.json').read_text())
    board = folder/'routed.kicad_pcb'
    report = json.loads((folder/'blind_run_report.json').read_text())

    def measure():
        result = report_metrics(report, board, spec, verify_drills=True)
        return dict(opens=result['values']['opens'], errors=result['evidence_errors'],
                    gates=result['failed_gates'], serialized=result.get('serialized_electrical'))

    result = dict(sha256=sha256(board.read_bytes()).hexdigest(), original=measure())
    evidence = report['audit']['independent_4layer']
    if evidence['lvs_opens']:
        evidence['lvs_opens'] = []
        report['hard_gates']['independent_lvs_opens_zero'] = True
        report['hard_gates_passed'] = all(report['hard_gates'].values())
        result['stale_open_claim'] = measure()
    return result


if __name__ == '__main__':
    results = {name: replay(Path(sys.argv[1])/name) for name in sys.argv[2:]}
    print(json.dumps(results, indent=2, sort_keys=True))
