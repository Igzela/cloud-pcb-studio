"""Screen same-layer repairs on saved boards. Never change or re-route the input."""
from collections import defaultdict, Counter
from itertools import combinations, product
from pathlib import Path
import json
import sys

from shapely import STRtree
from shapely.geometry import LineString
from kiutils.board import Board
from cloud_pcb.general_solver.direct_repair import _board_obstacles, _can_fit
from cloud_pcb.general_solver.run_blind import _build_blind_kicad_board, _pad_world_polygon_kicad

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'20261212-blind-corridors'))
from screen import paths


def screen(board, spec, evidence):
    poses = {fp.properties['Reference']:(fp.position.X,fp.position.Y,fp.position.angle or 0)
             for fp in board.footprints}
    _, rules, mapping, keepouts, outline = _build_blind_kicad_board(spec,poses)
    limits = defaultdict(lambda:.2)
    for n,c in mapping.items():
        limits[n] = max(.2,rules[c].clearance_mm)
    excluded = set(spec['design_requirements'].get('high_speed_or_clock_nets',[]))
    excluded.update(p[k] for p in spec['design_requirements']['differential_pairs'] for k in ('pos_net','neg_net'))
    pads = defaultdict(list)
    for fp in board.footprints:
        for p in fp.pads:
            if p.net and p.net.name:
                pads[p.net.name, fp.properties['Reference']+'-'+p.number].append((fp,p))
    layers = ('F.Cu','B.Cu')
    _, obstacles = _board_obstacles(board,keepouts)
    trees = {k:STRtree([item.geometry for item in obstacles[k]]) for k in layers}
    margin = max([.2,*limits.values()]) + max(
        obs.extra_radius_mm for layer in layers for obs in obstacles[layer]) + .002
    results = {}
    for opening in evidence['lvs_opens']:
        net = opening['net']
        if net in excluded:
            results[net] = dict(status='PROTECTED')
            continue
        rule = rules[mapping.get(net,'DEFAULT')]
        width = rule.trace_width_mm
        groups = [sorted(set(raw)) for raw in opening['pad_groups'].values()]
        skips = probes = fits = 0
        best = None
        for group_a,group_b in combinations(groups,2):
            for a,b in product(group_a,group_b):
                if len(pads[net,a]) != 1 or len(pads[net,b]) != 1:
                    skips += 1
                    continue
                (f,p),(g,q) = pads[net,a][0],pads[net,b][0]
                u,v = _pad_world_polygon_kicad(f,p).centroid, _pad_world_polygon_kicad(g,q).centroid
                if not 0 < u.distance(v) <= 6:
                    continue
                for layer in layers:
                    if not all(layer in pad.layers or '*.Cu' in pad.layers for pad in (p,q)):
                        continue
                    if layer == 'B.Cu' and not rule.zero_via_allowed:
                        continue
                    for line in paths(u.coords[0],v.coords[0]):
                        probes += 1
                        ids = trees[layer].query(line,predicate='dwithin',distance=margin+width/2)
                        nearby = {layer:[obstacles[layer][i] for i in ids]}
                        if not _can_fit(line,layer,net,width,{id(p),id(q)},outline,nearby,limits):
                            continue
                        fits += 1
                        key = (line.length,a,b,layer,list(line.coords))
                        if best is None or key < best:
                            best = key
        if best is not None:
            length,a,b,layer,points = best
            if not _can_fit(LineString(points),layer,net,width,{id(pads[net,a][0][1]),id(pads[net,b][0][1])},
                            outline,obstacles,limits):
                raise ValueError('spatial filter mismatch')
        results[net] = dict(status='CANDIDATE' if best else ('NO_FIT_IN_SAMPLE' if probes else 'NOT_TESTED'),
                            ambiguous_skips=skips, probes=probes, fits=fits, width_mm=width, shortest=best)
    return results


if __name__ == '__main__':
    run,out = map(Path,sys.argv[1:])
    results = {}
    for case in ('case1','case4','case5'):
        spec = json.loads((run/case/'effective_spec.json').read_text())
        audit = json.loads((out/case/'audit.json').read_text())
        for arm in ('source','locked'):
            board = Board.from_file(str(out/case/arm/'result.kicad_pcb'))
            try:
                data = screen(board,spec,audit[arm])
            except ValueError as exc:
                data = {'error':str(exc)}
            results[case,arm] = data
            print(case,arm,data.get('error') or Counter(r['status'] for r in data.values()),flush=True)
    print(json.dumps({case+'/'+arm:v for (case,arm),v in results.items()},indent=2),file=sys.stderr)
