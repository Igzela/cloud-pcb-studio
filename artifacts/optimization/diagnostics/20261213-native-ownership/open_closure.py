"""Measure whole-net cascade, without changing frozen boards or importing any zones."""
from collections import Counter
import json
from pathlib import Path
import re
import sys

from kiutils.board import Board
from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs
from stitch_anchor import require
from ownership import digest


def expand(selected, shorts):
    extra = set()
    for pair in shorts:
        ends = {pair['net1'], pair['net2']}
        require(len(ends & selected)==1, 'short not across donor boundary')
        extra.update(ends-selected)
    return extra


def rows(path):
    pcb = Board.from_file(str(path))
    nets = {n.number:n.name for n in pcb.nets}
    tracks = []
    other = []
    for line in path.read_text().splitlines():
        if line.startswith(('  (segment ', '  (via ')):
            num, = re.findall(r'\(net (\d+)\)',line)
            tracks.append((nets[int(num)],line))
        else:
            other.append(line)
    require(len(tracks)==len(pcb.traceItems), 'unsupported trace layout')
    return tracks, other


def run(base, donor, evidence, directory):
    record = json.loads(evidence.read_text())
    require(record['boards'][:2]==[digest(base),digest(donor)], 'different inputs')
    frozen, other = rows(base)
    replacement, _ = rows(donor)
    require(other[-1]==')', 'unexpected board end')
    directory.mkdir()
    selected = {record['base']['lvs_opens'][0]['net']}
    stages = []
    while True:
        kept = [line for net,line in frozen if net not in selected]
        added = [line for net,line in replacement if net in selected]
        path = directory/f"stage{len(stages)}.kicad_pcb"
        path.write_text('\n'.join(other[:-1]+kept+added+[')', '']))
        require(Counter(line for _,line in rows(path)[0])==Counter(kept+added), 'route mismatch')
        audit = _check_kicad_drc_and_lvs(path)
        if not stages:
            require(audit==record['trial'], 'single-net mismatch')
        internal = [s for s in audit['lvs_shorts'] if len({s['net1'],s['net2']} & selected)!=1]
        extra = set() if internal else expand(selected, audit['lvs_shorts'])
        stages.append(dict(board=digest(path), selected=sorted(selected), next_nets=sorted(extra), unresolved_internal=internal,
                           removed=len(frozen)-len(kept), added=len(added), audit=audit))
        if not extra:
            break
        selected.update(extra)
    return dict(source=digest(evidence), base_count=len(frozen), donor_count=len(replacement),
                routed_nets=len({n for n,_ in frozen+replacement}), stages=stages)


if __name__=='__main__':
    print(json.dumps(run(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
