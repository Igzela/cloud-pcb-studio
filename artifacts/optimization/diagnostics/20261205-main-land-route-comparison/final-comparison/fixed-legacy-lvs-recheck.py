"""Recheck the projected LVS diagnostic from a pinned fix on saved pilot boards."""
from argparse import ArgumentParser
import ast
import hashlib
import json
from pathlib import Path
import subprocess

from kiutils.board import Board

from cloud_pcb.general_solver import run_blind


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('pilot', type=Path)
    args = parser.parse_args()
    revision = '21e970576d95f1fb13ef62c15072f14e926f0517'
    source_path = 'cloud_pcb/general_solver/run_blind.py'
    code = subprocess.check_output(['git', 'show', f'{revision}:{source_path}'])
    function = next(item for item in ast.parse(code).body if isinstance(item, ast.FunctionDef)
                    and item.name == '_legacy_projected_lvs_opens')
    namespace = dict(vars(run_blind))
    exec(compile(ast.Module(body=[function], type_ignores=[]), source_path, 'exec'), namespace)
    corrected = namespace[function.name]

    arms = {}
    for arm in ('control', 'plated-lands'):
        root = args.pilot / arm
        pcb = root / 'routed.kicad_pcb'
        report = json.loads((root / 'blind_run_report.json').read_text())
        height = float(json.loads((root / 'effective_spec.json').read_text())['board_outline_mm']['height'])
        original = report['audit']['legacy_projected_lvs_opens']
        rechecked = sorted(corrected(Board.from_file(str(pcb)), height))
        arms[arm] = dict(board_sha256=sha(pcb.read_bytes()), as_reported=sorted(original),
                         rechecked=rechecked, removed=sorted(set(original) - set(rechecked)),
                         added=sorted(set(rechecked) - set(original)),
                         independent_4layer_open_nets=sorted(row['net'] for row in report['audit']['lvs_opens']))
    print(json.dumps(dict(fixed_revision=revision, fixed_source_sha256=sha(code), arms=arms), indent=2))


if __name__ == '__main__':
    main()
