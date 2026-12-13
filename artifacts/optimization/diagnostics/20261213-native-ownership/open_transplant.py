"""Isolate what happens if only the missing route is transferred from another saved board."""
import json
from pathlib import Path
import sys
from kiutils.board import Board
from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs
from stitch_anchor import require
from ownership import digest


def run(base, donor, out):
    spec = base/'effective_spec.json'
    require(digest(spec)==digest(donor/spec.name), 'different input')
    a, b = [p/'routed.kicad_pcb' for p in (base, donor)]
    boards = [Board.from_file(str(p)) for p in (a,b)]
    nets = [{n.name:n.number for n in pcb.nets} for pcb in boards]
    require(nets[0]==nets[1], 'different net IDs')
    def placement(pcb):
        return sorted((fp.properties['Reference'],fp.layer,fp.position.X,fp.position.Y,
                       (fp.position.angle or 0)%360) for fp in pcb.footprints)
    require(placement(boards[0])==placement(boards[1]), 'different placement')
    before, after = [_check_kicad_drc_and_lvs(p) for p in (a,b)]
    require(not before['lvs_shorts'] and not after['lvs_shorts'] and not after['lvs_opens'],
            'unexpected source connectivity')
    missing, = before['lvs_opens']
    net = missing['net']
    num = nets[0][net]
    def route(pcb):
        return [g for g in pcb.traceItems if g.net==num]
    require(not route(boards[0]), 'partial route')
    expected = route(boards[1])
    require(expected and all(type(g).__name__=='Segment' for g in expected), 'segments only')
    lines = [line for line in b.read_text().splitlines() if line.startswith('  (segment ')
             and f'(net {num})' in line]
    require(len(lines)==len(expected), 'unsupported segment format')
    text = a.read_text().rstrip()
    require(text.endswith(')'), 'bad board')
    with out.open('x') as f:
        f.write(text[:-1]+'\n'.join(lines)+'\n)\n')
    saved = Board.from_file(str(out))
    require(route(saved)==expected and len(saved.traceItems)==len(boards[0].traceItems)+len(lines),
            'route mismatch')
    trial = _check_kicad_drc_and_lvs(out)
    return dict(spec=digest(spec), boards=[digest(p) for p in (a,b,out)],
                added=lines, base=before, donor=after, trial=trial)


if __name__=='__main__':
    print(json.dumps(run(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
