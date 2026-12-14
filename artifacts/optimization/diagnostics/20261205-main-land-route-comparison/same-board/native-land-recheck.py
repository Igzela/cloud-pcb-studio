"""Plot the pilot's saved board in KiCad and independently compare plated-land counts."""
from argparse import ArgumentParser
import importlib.util
import json
from pathlib import Path
import subprocess

from kiutils.board import Board


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('pcb', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('reference_probe', type=Path)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location('native_land_probe', args.reference_probe)
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    version = subprocess.check_output(['kicad-cli', 'version'], text=True).strip()
    if version != '9.0.2':
        raise ValueError(f'expected KiCad 9.0.2, found {version}')
    args.destination.mkdir()
    raw_log = subprocess.run(['kicad-cli', 'pcb', 'export', 'gerbers', '--no-protel-ext',
                              '--layers', ','.join(probe.LAYERS), '--output', str(args.destination),
                              str(args.pcb)], check=True, capture_output=True, text=True, timeout=90)
    charts = {layer: args.destination / f'{args.pcb.stem}-{layer.replace(".", "_")}.gbr'
              for layer in probe.LAYERS}
    result = probe.evaluate(Board.from_file(str(args.pcb)), 0, charts, native=True)
    passed = all(not data['failures'] for data in result.values())
    print(json.dumps(dict(kicad_version=version, board_sha256=probe.sha(args.pcb),
                          output=raw_log.stdout, passed=passed, layers=result), indent=2))


if __name__ == '__main__':
    main()
