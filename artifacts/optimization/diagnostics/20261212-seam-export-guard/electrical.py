"""Replay only independent connectivity and via-in-pad checks on both boards."""
from pathlib import Path
import json
import sys

from control import Board, CASES, digest
from cloud_pcb.verify_gate.gerber_drc import audit_general_board


def audit(path):
    data = audit_general_board(Board.from_file(str(path)), {'components': []}, {}, [])
    return {k: data[k] for k in ('lvs_opens', 'lvs_shorts', 'via_in_pad_violations')}



def verify(run, out, archive):
    for case in CASES:
        folder = out/case
        reference = archive/case
        result = json.loads((reference/'report.json').read_text())
        if json.loads((folder/'report.json').read_text()) != result:
            raise ValueError(f'{case} trial history mismatch')
        before = run/case/'routed.kicad_pcb'
        after = folder/'final.kicad_pcb'
        if digest(before) != result['control']['source'] or digest(after) != result['trials'][-1]['sha256']:
            raise ValueError(f'{case} board mismatch')
        pair = dict(original=audit(before), final=audit(after))
        expected = json.loads((reference/'electrical.json').read_text())
        if pair != expected or pair['original'] != pair['final']:
            raise ValueError(f'{case} electrical regression: {pair}')
        print(case, 'unchanged', [len(v) for v in pair['final'].values()], flush=True)


if __name__ == '__main__':
    verify(*map(Path, sys.argv[1:]), Path(__file__).parent/'results')
