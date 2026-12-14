"""Compare worst track gaps to the same unchanged obstacle before/after editing, without a DRC report cap."""
from collections import defaultdict
from pathlib import Path
import json
import sys

from kiutils.board import Board
from kiutils.items.brditems import Segment
from shapely.geometry import Point
from cloud_pcb.general_solver.direct_repair import _board_obstacles
from npth_contacts import axis
from ownership import inventory,digest


def screen(case, root, arm):
    spec = json.loads((case/'effective_spec.json').read_text())
    protected = {p[k] for p in spec['design_requirements']['differential_pairs'] for k in ('pos_net','neg_net')}
    before,after = [root/k/'routed.kicad_pcb' for k in ('control',arm)]
    first,second = inventory(before),inventory(after)
    diff = (first-second)+(second-first)
    changed = {net for shape,net in diff}
    if changed & protected or not changed or any(shape[0]!='segment' for shape,net in diff):
        raise ValueError('unexpected non-segment or differential changes')
    board = Board.from_file(str(before))
    names = {n.number:n.name for n in board.nets}
    old = [s for s in board.traceItems if isinstance(s,Segment) and names[s.net] in changed]
    new = [s for s in Board.from_file(str(after)).traceItems if isinstance(s,Segment) and names[s.net] in changed]
    board.traceItems = [s for s in board.traceItems if s not in old]
    _, obstacles = _board_obstacles(board,[])
    plated = {id(p): p.net.name for fp in board.footprints for p in fp.pads if p.type=='thru_hole' and p.net}
    npth = {id(p) for fp in board.footprints for p in fp.pads if p.type=='np_thru_hole'}
    def gaps(items):
        result = defaultdict(lambda:float('inf'))
        for i,seg in enumerate(items):
            net = names[seg.net]
            line = axis(seg)
            for j,o in enumerate(obstacles[seg.layer]):
                if net==o.net or plated.get(o.drill_owner)==net:
                    continue
                if o.drill_owner in npth:
                    kind='npth'
                elif o.drill_owner is not None or (isinstance(o.geometry,Point) and o.net is None):
                    kind='drill'
                else:
                    kind='copper'
                key = kind,seg.layer,net,j
                distance = line.distance(o.geometry)-seg.width/2-o.extra_radius_mm
                result[key]=min(result[key],distance)
            for peer in items[:i]:
                if peer.net!=seg.net and peer.layer==seg.layer:
                    key = ('pair',seg.layer,*sorted((net,names[peer.net])))
                    result[key]=min(result[key],line.distance(axis(peer))-(seg.width+peer.width)/2)
        return result
    prior,current = gaps(old),gaps(new)
    limits = {'npth':.50,'drill':.25,'copper':.20,'pair':.20}
    findings = []
    for key,value in sorted(current.items()):
        if value<limits[key[0]]-1e-8 and value<prior[key]-1e-8:
            findings.append(dict(key=key,prior_mm=prior.get(key) if prior[key]!=float('inf') else None,
                                 current_mm=value))
    return dict(control=digest(before), candidate=digest(after), nets=sorted(changed),
                limits=limits, worse=findings)


if __name__=='__main__':
    print(json.dumps(screen(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3]),indent=2,allow_nan=False))
