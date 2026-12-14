"""Compare saved raw SES imports. Ground fill and final post-processing are absent."""
import json
from pathlib import Path
import sys
from kiutils.board import Board
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory
from cloud_pcb.verify_gate.npth_tracks import audit_npth_tracks
from ownership import digest


def measure(case, folder):
    trial = json.loads((folder/'trial.json').read_text())
    path = folder/'routed.kicad_pcb'
    if trial['returncode'] or trial['ses'] != digest(folder/'board.ses') or trial['source'] != digest(case/'board.dsn'):
        raise ValueError('not a completed arm')
    check = audit_npth_tracks(path, .50)
    if json.loads(json.dumps(check)) != trial['npth'] or check['issues']:
        raise ValueError('inconsistent NPTH evidence')
    board = Board.from_file(str(path))
    spec = json.loads((case/'effective_spec.json').read_text())
    original = json.loads((case/'blind_run_report.json').read_text())
    audit = audit_general_board(board,spec,original['placed_positions'],original['keepouts'])
    pairs = measure_differential_paths(board,spec)
    terminals = audit_terminal_inventory(board,spec)
    return dict(trial=digest(folder/'trial.json'), terminals=terminals, unresolved=sum(
        not t.net for t in board.traceItems), opens=audit['lvs_opens'], shorts=audit['lvs_shorts'],
        via_in_pad=audit['via_in_pad_violations'], pairs=[{k:v for k,v in p.items() if k!='paths'}
        for p in pairs['pairs']])


if __name__ == '__main__':
    case, root = map(Path, sys.argv[1:])
    print(json.dumps({arm:measure(case, root/arm) for arm in ('control','protected')},indent=2))
