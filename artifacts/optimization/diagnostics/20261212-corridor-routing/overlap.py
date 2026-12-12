"""Baseline self-comparison, reverse-copy mutation and redundant segment removal."""
from copy import deepcopy
from pathlib import Path
import json
import sys

from scripts.verify_protected_routing import Board, Segment, LineString, unary_union, compare_protected_routing


def replay(folder):
    board = Board.from_file(str(folder/'routed.kicad_pcb'))
    req = json.loads((folder/'effective_spec.json').read_text())['design_requirements']
    nets = set(req['high_speed_or_clock_nets'])
    nets.update(pair[side] for pair in req['differential_pairs'] for side in ('pos_net','neg_net'))
    names = {n.number:n.name for n in board.nets}
    result = dict(self_check=compare_protected_routing(board,board,nets)['passed'], protected=sorted(nets))
    segments = [s for s in board.traceItems if isinstance(s,Segment) and names[s.net] in nets]
    if not segments:
        return result
    other = deepcopy(board)
    duplicate = deepcopy(segments[0])
    duplicate.start,duplicate.end = duplicate.end,duplicate.start
    other.traceItems.append(duplicate)
    result['duplicate_detected'] = not compare_protected_routing(board,other,{names[duplicate.net]})['passed']
    def line(t):
        return LineString([(t.start.X,t.start.Y),(t.end.X,t.end.Y)])
    for t in segments:
        rest = [line(s) for s in segments if s is not t and (s.net,s.layer,s.width)==(t.net,t.layer,t.width)]
        if not unary_union(rest).covers(line(t)):
            continue
        other = deepcopy(board)
        other.traceItems.pop(board.traceItems.index(t))
        name = names[t.net]
        result['redundant_removed'] = compare_protected_routing(board,other,{name})
        break
    return result


print(json.dumps({p.name:replay(p) for p in map(Path,sys.argv[1:])},indent=2))
