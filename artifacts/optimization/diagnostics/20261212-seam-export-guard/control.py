"""Compare four-layer KiCad 9 exports. Ignore only the two creation times."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

from kiutils.board import Board

CASES = ('case1', 'case2', 'case3', 'case4', 'case5', 'case10', 'case11')
LAYERS = {'F.Cu': 'gtl', 'In1.Cu': 'g1', 'In2.Cu': 'g2', 'B.Cu': 'gbl'}
PRIOR = Path(__file__).resolve().parent.parent / '20261212-reference-seam-batch'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def commands(data):
    for pattern in (rb'(?m)^(%TF.CreationDate,)\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d(\*%)$',
                    rb'(?m)^(G04 Created by KiCad \(PCBNEW [^\n)]+\) date )\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(\*)$'):
        data, count = re.subn(pattern, rb'\1\2', data)
        if count != 1:
            raise ValueError('Unexpected Gerber time headers')
    if b'%FSLAX46Y46*%\n' not in data or b'%MOMM*%\n' not in data or not data.endswith(b'M02*\n'):
        raise ValueError('Unexpected Gerber format')
    return sha256(data).hexdigest()


def hashes(folder):
    files = {layer: folder / ('native-' + layer.replace('.', '_') + '.' + ext)
             for layer, ext in LAYERS.items()}
    if set(folder.iterdir()) != {*files.values(), folder/'native-job.gbrjob', folder/'native.kicad_pcb'}:
        raise ValueError('Unexpected file inventory')
    return {layer: commands(path.read_bytes()) for layer, path in files.items()}


def normalized(path):
    return path.read_bytes().replace(b'(fill yes (mode solid)', b'(fill yes')


def export(pcb, folder):
    folder.mkdir(parents=True)
    native = folder/'native.kicad_pcb'
    native.write_bytes(normalized(pcb))
    subprocess.run(['kicad-cli', 'pcb', 'export', 'gerbers', '-l', ','.join(LAYERS),
                    '-o', str(folder)+'/', str(native)], check=True, stdout=subprocess.DEVNULL)
    return hashes(folder)


def main(run, old, out):
    prior = json.loads((PRIOR/'commands.json').read_text())
    for case in CASES:
        source = run/case/'routed.kicad_pcb'
        folder = out/case
        folder.mkdir(parents=True)
        saved = folder/'copy.kicad_pcb'
        Board.from_file(str(source)).to_file(str(saved))
        if normalized(source) != (old/case/'original/native.kicad_pcb').read_bytes():
            raise ValueError('Original board mismatch')
        for name in (old/case/'original').glob('native-*.g*'):
            if name.suffix == '.gbrjob':
                continue
            pair = [digest(old/case/arm/name.name) for arm in ('original', 'merged')]
            if pair != prior[str(name.relative_to(old))]['raw_sha256']:
                raise ValueError('Archived export mismatch')
        ref = hashes(old/case/'original')
        merged = hashes(old/case/'merged')
        copy = export(saved, folder/'copy')
        result = dict(source=digest(source), saved=digest(saved), original=ref, merged=merged, copy=copy)
        (folder/'control.json').write_text(json.dumps(result, indent=2)+'\n')
        print(case, 'copy', copy == ref, 'changed', [k for k in ref if merged[k] != ref[k]], flush=True)


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))
