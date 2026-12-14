"""Matched single-start screen on exposed inputs. No placement changes or retries."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
from kiutils.board import Board
from cloud_pcb.layout_route.dsn_ses_bridge import _npth_keepout_lines, merge_ses_into_board
from cloud_pcb.verify_gate.npth_tracks import audit_npth_tracks
from ownership import digest


def run(case, dest, protect):
    dest.mkdir()
    board = Board.from_file(str(case/'board_unrouted.kicad_pcb'))
    original = (case/'board.dsn').read_text()
    lines = [line for fp in board.footprints for p in fp.pads if p.type == 'np_thru_hole'
             for line in _npth_keepout_lines(fp, p)]
    if not lines or original.count('  (structure\n') != 1:
        raise ValueError('missing holes or ambiguous DSN')
    if protect:
        marker = '    (via '
        if marker not in original:
            raise ValueError('missing stack declaration')
        original = original.replace(marker, '\n'.join(lines)+'\n'+marker, 1)
    dsn = dest/'board.dsn'
    dsn.write_text(original)
    ses = dest/'board.ses'
    report = dest/'report.json'
    args = ['fastroute', '-de', str(dsn), '-do', str(ses), f'--report={report}',
            '--max-time=45', '--multi-start=1', '--router.autorouter.max_threads=1',
            '--router.neck_width_um=160', '--router.min_trace_width_um=125',
            '--layer-heights=0.035,0.245,1.328,1.591', '--router.copper_to_edge_clearance_um=500']
    prior = json.loads((case/'blind_run_report.json').read_text())['router_processes'][0]['command']
    args.extend(a for a in prior if a.startswith('--no-neckdown-classes='))
    args.append(f'--pairs={case}/diff_pairs.txt')
    with (dest/'router.log').open('w') as log:
        result = subprocess.run(['bash','-c','source scripts/env.sh && "$@"','route',*args],
                                stdout=log, stderr=subprocess.STDOUT, timeout=90)
    record = dict(protected=protect, returncode=result.returncode, dsn=digest(dsn),
                  source=digest(case/'board.dsn'), tool=digest(Path(shutil.which('fastroute'))))
    if report.exists():
        record['stats'] = json.loads(report.read_text()).get('stats')
    if ses.exists():
        routed, _ = merge_ses_into_board(board, ses)
        output = dest/'routed.kicad_pcb'
        routed.to_file(str(output))
        record['ses'] = digest(ses)
        record['npth'] = audit_npth_tracks(output, .5)
    (dest/'trial.json').write_text(json.dumps(record, indent=2, allow_nan=False))


if __name__ == '__main__':
    case, dest = map(Path, sys.argv[1:])
    dest.mkdir()
    for name in ('control', 'protected'):
        run(case, dest/name, name == 'protected')
