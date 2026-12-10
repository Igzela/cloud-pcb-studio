"""Screen small movements of one existing Case 5 route via with fixed neighboring anchors."""
from argparse import ArgumentParser
from collections import Counter
import json
import math
from pathlib import Path
import sys

import networkx as nx
from kiutils.items.brditems import Segment, Via
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from cloud_pcb.general_solver.direct_repair import _keepout_polygon
from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad
from cloud_pcb.verify_gate.differential_paths import _trace_graph
from cloud_pcb.verify_gate.reference_pours import _collect_fills

GAP, GRID, EDGE = .18, .001, .50
RADIUS, STEP, PROJECTION = .50, .025, .10
ADJACENT = {'F.Cu': 'In1.Cu', 'B.Cu': 'In2.Cu'}
LAYERS = ('F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu')


def route_at_vias(board, pair):
    nets = {item.name: item.number for item in board.nets}
    for name, match in pair['paths'].items():
        number = nets[name]
        graph = _trace_graph(board, number)
        start, finish = [tuple(t['route_vertex']) for t in match['terminals']]
        path = nx.shortest_path(graph, start, finish)
        for before, left, right, after in zip(path, path[1:], path[2:], path[3:]):
            if left[0] == right[0]:
                continue
            if before[0] != left[0] or after[0] != right[0] or left[1:] != right[1:]:
                raise ValueError('expected a single via between two routed adjacent track segments')
            origin = left[1:]
            all_at_origin = [item for item in board.traceItems if isinstance(item, Via)
                             and (item.position.X, item.position.Y) == origin]
            via, = all_at_origin
            if via.net != number or set(via.layers) != set(ADJACENT):
                raise ValueError('expected one matching through via')
            segments = {}
            for layer, *anchor in (before, after):
                matches = [item for item in board.traceItems if isinstance(item, Segment)
                           and item.net == number and layer == item.layer
                           and {(item.start.X, item.start.Y), (item.end.X, item.end.Y)}
                           == {tuple(anchor), origin}]
                trace, = matches
                segments[layer] = (tuple(anchor), trace.width)
            yield name, via, origin, segments


def screen_one(name, via, origin, segments, obstacles, outline, keepout, fills, tags, forbidden, forms, skew, positive):
    ox, oy = origin
    original = Point(origin)
    radii = {layer: width / 2 for layer, (_, width) in segments.items()}
    old = {layer: LineString([anchor, origin]) for layer, (anchor, _) in segments.items()}
    old_len = sum(line.length for line in old.values())
    old_gap = {layer: line.difference(fills[ADJACENT[layer]]).length for layer, line in old.items()}
    via_r = via.size / 2
    # Pre-filter far obstacles for the expanded changed area and retain exact distances.
    box = original.buffer(RADIUS + GAP + GRID + via_r + 1e-7)
    near_via, near_track = {}, {}
    for layer in LAYERS:
        near_via[layer] = []
        near_track[layer] = []
        reach = old[layer].buffer(RADIUS + radii[layer] + GAP + GRID + 1e-7) if layer in old else box
        for obj in obstacles[layer]:
            if obj.net == name:
                continue
            if (obj.net is None and obj.geometry.geom_type == 'Point' and obj.geometry.equals(original)
                    and math.isclose(obj.extra_radius_mm, via.drill / 2)):
                # The sole bore at the old site is removed with the moved via.
                continue
            kind = 'saved_fill' if obj.geometry.wkb in tags[layer] else 'fixed_geometry'
            row = (obj.geometry, obj.extra_radius_mm, obj.net, layer, kind)
            if box.distance(obj.geometry) <= obj.extra_radius_mm:
                near_via[layer].append(row)
            if layer in old and reach.distance(obj.geometry) <= obj.extra_radius_mm:
                near_track[layer].append(row)
    via_rows = [obj for layer in LAYERS for obj in near_via[layer]]
    counts = Counter()
    rejected_by = Counter()
    stats = {}
    full = []
    weaker = []
    limit = round(RADIUS / STEP)

    def min_gap(shape, radius, rows, remove_fill=False):
        vals = [(shape.distance(geom)-radius-extra, layer, net, kind, geom.bounds)
                for geom, extra, net, layer, kind in rows if not (remove_fill and kind=='saved_fill')]
        return min(vals, key=lambda value: value[0]) if vals else (None, None, None, None, None)

    def good(result):
        return result[0] is None or result[0] >= GAP + GRID

    def detail(gap):
        return dict(zip(('gap_mm', 'layer', 'net', 'kind', 'bounds'), gap))

    for i in range(-limit, limit + 1):
        for j in range(-limit, limit + 1):
            if (i, j) == (0, 0) or math.hypot(i, j) * STEP > RADIUS + 1e-9:
                continue
            xy = (round(ox + i * STEP, 4), round(oy + j * STEP, 4))
            at = Point(xy)
            if not outline.covers(at) or outline.boundary.distance(at) < via_r + EDGE + GRID:
                counts['via_edge_failure'] += 1
                continue
            counts['sites'] += 1
            frozen_via = min_gap(at, via_r, via_rows)
            weaker_via = min_gap(at, via_r, via_rows, remove_fill=True)
            if frozen_via[0] is not None and ('best_via_clearance' not in stats
                    or stats['best_via_clearance']['obstacle']['gap_mm'] < frozen_via[0]):
                stats['best_via_clearance'] = dict(site=xy, obstacle=detail(frozen_via))
            if not good(frozen_via):
                rejected_by[(frozen_via[1],frozen_via[2],frozen_via[3])] += 1
            if any(at.distance(region) <= via_r for region in keepout) or any(at.distance(region) <= via_r for region in forbidden):
                counts['via_reserved_or_in_pad'] += 1
                continue
            if good(frozen_via):
                counts['via_keeps_frozen_copper'] += 1
            if not good(weaker_via):
                continue
            counts['via_ignoring_fill_only'] += 1
            options = {}
            for layer, (anchor, width) in segments.items():
                rr = radii[layer]
                options[layer] = []
                for mode, coordinates in forms(anchor, xy):
                    line = LineString(coordinates)
                    if not line.is_simple or not outline.covers(line) or outline.boundary.distance(line) < rr + EDGE + GRID:
                        continue
                    raw = min_gap(line, rr, near_track[layer])
                    no_fill = min_gap(line, rr, near_track[layer], remove_fill=True)
                    if not good(no_fill):
                        continue
                    ref = fills[ADJACENT[layer]]
                    new = line.difference(old[layer].buffer(1e-6)).difference(ref).length
                    lack = line.difference(ref).length
                    options[layer].append((mode, line, raw, lack, new))
            if any(not group for group in options.values()):
                counts['failed_reconnect_even_ignoring_fills'] += 1
                continue
            counts['sites_with_geometric_reconnect_ignoring_fills'] += 1
            for first in options['F.Cu']:
                for back in options['B.Cu']:
                    chosen = (('F.Cu', first), ('B.Cu', back))
                    new_len = first[1].length + back[1].length
                    new_skew = abs(skew + (old_len - new_len) * (1 if positive else -1))
                    clears_frozen = good(frozen_via) and all(good(row[2]) for _, row in chosen)
                    gap_kept = all(row[3] <= old_gap[layer] + 1e-6 for layer, row in chosen)
                    fresh_ref = all(row[4] <= 1e-6 for _, row in chosen)
                    record = dict(site=xy, moved_mm=math.dist(origin,xy), predicted_skew_mm=new_skew,
                                  skew_improvement_mm=skew-new_skew, via_frozen_clearance=detail(frozen_via),
                                  frozen_clearance_ok=clears_frozen, projection_gaps_preserved=gap_kept,
                                  new_segments_continuously_covered=fresh_ref,
                                  reconnect={layer:dict(form=row[0], points=list(row[1].coords),
                                                        frozen_obstacle=detail(row[2]), uncovered_mm=row[3],
                                                        new_uncovered_mm=row[4]) for layer,row in chosen})
                    weaker.append(record)
                    if clears_frozen:
                        counts['both_reconnects_clear_frozen_copper'] += 1
                        if gap_kept:
                            counts['both_reconnects_keep_total_projection_gaps'] += 1
                        if gap_kept and fresh_ref:
                            full.append(record)
    full.sort(key=lambda row: row['predicted_skew_mm'])
    weaker.sort(key=lambda row: row['predicted_skew_mm'])
    a,b = (row[0] for row in segments.values())
    role_bound = (2 * RADIUS * math.sqrt(4 - 2 * math.sqrt(2))
                  + sum((abs(anchor[0]-ox) + abs(anchor[1]-oy)
                         - (2-math.sqrt(2))*min(abs(anchor[0]-ox),abs(anchor[1]-oy)))
                        - math.dist(anchor, origin) for anchor,_ in segments.values()) + .0006
                  if positive else min(2*RADIUS, old_len-math.dist(a,b)))
    best = full[0] if full else None
    return dict(net=name, origin=origin, drill_mm=via.drill, annulus_diameter_mm=via.size,
                segments=segments, baseline_uncovered_mm=old_gap, counts=counts,
                number_fully_legal_combinations=len(full), best_legal=best,
                legal_move_bbox_xy_mm=([min(r['site'][0] for r in full), min(r['site'][1] for r in full),
                                       max(r['site'][0] for r in full), max(r['site'][1] for r in full)] if full else None),
                optimistic_improvement_upper_bound_mm=role_bound,
                frozen_via_blockers=[dict(layer=layer,net=net,kind=kind,count=count)
                                     for (layer,net,kind),count in rejected_by.most_common()],
                best_ignoring_saved_fill_constraints=weaker[0] if weaker else None,
                **stats)


def main():
    cli=ArgumentParser(description=__doc__)
    cli.add_argument('source',type=Path)
    cli.add_argument('board',type=Path)
    cli.add_argument('receipt',type=Path)
    cli.add_argument('diff',type=Path)
    args=cli.parse_args()
    sys.path.insert(0,str(args.diff))
    from screen import state
    from shortcuts import candidate_routes,zones_from

    receipt=json.loads(args.receipt.read_text())
    if receipt['saved_board_sha256']!=digest(args.board):
        raise ValueError('board does not match verified double-lobe control')
    expected = json.loads((args.source/'diagnostic-receipt.json').read_text())['artifact_sha256']
    for name in ('effective_spec.json','blind_run_report.json'):
        if digest(args.source/name)!=expected[name]:
            raise ValueError('original specification or report changed')
    board,spec,report,outline,obstacles,pairs=state(args.source,args.board)
    pair=next(row for row in pairs['pairs'] if row['pos_net']=='/U2_P' and row['neg_net']=='/U2_N')
    if pair!=receipt['differential'][1]:
        raise ValueError('differential routing report changed')
    planes,issues,errors=_collect_fills(board,'GND')
    if errors or any(issues[layer] or layer not in planes for layer in ADJACENT.values()):
        raise ValueError('reference plane evidence missing')
    fills={layer:unary_union(planes[layer]).buffer(-PROJECTION) for layer in ADJACENT.values()}
    keepout=[_keepout_polygon(row) for row in report['keepouts'] if row.get('dsn_kind')=='via_keepout']
    forbidden=[_pad_world_polygon_kicad(fp,pad) for fp in board.footprints for pad in fp.pads
               if pad.type=='smd' and any(layer in ADJACENT for layer in pad.layers)]
    tags=zones_from(board)
    rows=[screen_one(name,via,where,segments,obstacles,outline,keepout,fills,tags,forbidden,
                     candidate_routes,pair['skew_mm'],name==pair['pos_net'])
          for name,via,where,segments in route_at_vias(board,pair)]
    print(json.dumps(dict(board_sha256=digest(args.board), source_receipt_sha256=digest(args.receipt),
                          baseline_diff_skew_mm=pair['skew_mm'], original_limit_mm=pair['max_skew_mm'],
                          max_via_move_mm=RADIUS, grid_pitch_mm=STEP, min_clearance_mm=GAP,
                          solver_grid_margin_mm=GRID, min_edge_mm=EDGE, reference_erosion_mm=PROJECTION,
                          scope='One existing through via; reconnect direct or axis and diagonal to immediate fixed track vertices.',
                          candidates=rows),indent=2))


if __name__=='__main__':
    main()
