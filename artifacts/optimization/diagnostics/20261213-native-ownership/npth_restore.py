"""Recreate raw trial inputs from retained SES files, without rerunning routing."""
import json
from pathlib import Path
import gzip
import sys
from npth_trial import Board, merge_ses_into_board, digest, audit_npth_tracks

base, archive, out = map(Path, sys.argv[1:])
out.mkdir()
for i in (5, 11):
    case = base/f'case{i}'
    for arm in ('control', 'protected'):
        trial = json.loads((archive/f'{i}-{arm}.json').read_text())
        folder = out/str(i)/arm
        folder.mkdir(parents=True)
        ses = folder/"board.ses"
        ses.write_bytes(gzip.decompress((archive/f"{i}-{arm}.ses.gz").read_bytes()))
        if digest(ses) != trial['ses'] or digest(case/'board.dsn') != trial['source']:
            raise ValueError('wrong SES or DSN')
        board = Board.from_file(str(case/'board_unrouted.kicad_pcb'))
        routed, _ = merge_ses_into_board(board, ses)
        path = folder/'routed.kicad_pcb'
        routed.to_file(str(path))
        check = json.loads(json.dumps(audit_npth_tracks(path,.50)))
        # SES import assigns fresh object UUIDs. Check everything except the file hash.
        trial['npth']['board_sha256'] = digest(path)
        if check != trial['npth']:
            raise ValueError('NPTH replay mismatch')
        (folder/'trial.json').write_text(json.dumps(trial,indent=2))
        print(i,arm,check['measured_min_mm'])
