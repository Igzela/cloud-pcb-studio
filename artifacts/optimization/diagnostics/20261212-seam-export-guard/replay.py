"""Fresh replay with frozen command hashes, independent of export timestamps."""
import json
from pathlib import Path
import sys

from control import Board, CASES, digest, export
from guard import check

run, out = map(Path, sys.argv[1:])
for case in CASES:
    report = json.loads((Path(__file__).parent/'results'/case/'report.json').read_text())
    expected = report['control']
    folder = out/case
    folder.mkdir(parents=True)
    source = run/case/'routed.kicad_pcb'
    copy = folder/'copy.kicad_pcb'
    if digest(source) != expected['source'] or export(source, folder/'original') != expected['original']:
        raise ValueError('Original source or export mismatch')
    Board.from_file(str(source)).to_file(str(copy))
    if digest(copy) != expected['saved'] or export(copy, folder/'copy') != expected['copy']:
        raise ValueError('Serialization drift')
    (folder/'control.json').write_text(json.dumps(expected, indent=2)+'\n')
    actual = check(source, folder)
    (folder/'report.json').write_text(json.dumps(actual, indent=2)+'\n')
    if json.loads(json.dumps(actual)) != report:
        raise ValueError(f'{case} trial history mismatch')
    print(case, actual['retained'])
