"""Compare independent skew evidence on exposed boards, retaining every pair status."""
import importlib.util
import json
from collections import Counter
from pathlib import Path
import sys

from kiutils.board import Board
from cloud_pcb.verify_gate import differential_paths as current
from ownership import digest


def replay(base, old_file, study):
    spec = importlib.util.spec_from_file_location('before_branches', old_file)
    previous = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(previous)
    result = dict(old=digest(old_file), new=digest(Path(current.__file__)), cases={})
    for n in (1, 2, 3, 4, 5, 10, 11):
        src = base/f'case{n}'
        requirements = src/'effective_spec.json'
        contract = json.loads(requirements.read_text())
        files = {'original':src/'routed.kicad_pcb'}
        if n == 10:
            for stage in ('control','base-remove'):
                files[stage] = study/stage/'filled.kicad_pcb'
        rows = result['cases'][n] = dict(spec=digest(requirements), stages={})
        for label, path in files.items():
            board = Board.from_file(str(path))
            a,b = [module.measure_differential_paths(board,contract) for module in (previous,current)]
            assert len(a['pairs']) == len(b['pairs'])
            counts = Counter()
            changed = []
            for old,new in zip(a['pairs'],b['pairs']):
                counts[old['status']+'->'+new['status']] += 1
                if old != new:
                    changed.append(dict(before=old,after=new))
            rows['stages'][label] = dict(board=digest(path), transitions=counts, changed=changed)
            print(n,label,counts,len(changed),file=sys.stderr)
    return result


if __name__ == '__main__':
    print(json.dumps(replay(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
