"""Rebuild one octilinear, same-layer Case 5 route with matched source control."""
from itertools import product
from math import copysign, isclose
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5
import json

from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
from kiutils.items.common import Position
from shapely.geometry import LineString, Polygon, Point
from shapely.ops import unary_union

from cloud_pcb.general_solver.direct_repair import _board_obstacles
from cloud_pcb.general_solver.run_blind import _plane_ground_net, _export_blind_gerbers, _rounded_rect_points
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.fabrication_lands import audit_fabrication_lands
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.trace_widths import MINIMUM_TRACK_WIDTH_MM, audit_trace_width_file
from scripts.verify_protected_routing import compare_protected_routing

from previous_replay import compact_lvs, measure_spacing, rebuild_pours
from screen import ACTIVE, BRANCH, CLOSED, coords, digest, load_json, saved_ground

HERE = Path(__file__).parent
WIDTH = .30
LAYER = 'In2.Cu'
ROUTE_CLEARANCE = .125
MARGIN = .002


def verdict(condition, message):
    if not condition:
        raise ValueError(message)


def octi_join(a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    span = min(abs(dx), abs(dy))
    if span < 1e-8 or isclose(abs(dx), abs(dy), abs_tol=1e-8, rel_tol=0):
        return [(a, b)]
    diag = copysign(span, dx), copysign(span, dy)
    corner_a = tuple(round(x+y, 4) for x, y in zip(a, diag))
    corner_b = tuple(round(x-y, 4) for x, y in zip(b, diag))
    return [(a, corner_a, b), (a, corner_b, b)]


def octilinear(path):
    def heading(a, b):
        return tuple(int(x-y > 1e-8)-int(x-y < -1e-8) for x, y in zip(b, a))
    condensed = []
    for point in path:
        if condensed and point == condensed[-1]:
            continue
        if len(condensed) > 1 and heading(condensed[-2], condensed[-1]) == heading(condensed[-1], point):
            condensed[-1] = point
        else:
            condensed.append(point)
    verdict(all(any(isclose(p, q, abs_tol=1e-8, rel_tol=0) for p, q in zip(a, b))
                or isclose(abs(b[0]-a[0]), abs(b[1]-a[1]), rel_tol=0, abs_tol=1e-8)
                for a, b in zip(condensed, condensed[1:])), 'non-octilinear segment')
    return condensed


def write_json(path, result):
    path.write_text(json.dumps(result, indent=2, allow_nan=False)+'\n')


def main():
    measures = load_json(HERE / 'result.json')
    for name, recorded in measures['source_sha256'].items():
        path = Path(name)
        verdict(digest(path) == recorded, f'input hash mismatch: {name}')
    spec = load_json(ACTIVE / 'effective_spec.json')
    frozen_report = load_json(ACTIVE / 'blind_run_report.json')
    bounds = spec['board_outline_mm']
    outline = Polygon(bounds.get('vertices_mm') or _rounded_rect_points(bounds['width'], bounds['height'], bounds.get('corner_radius_mm', 0)))
    keepouts = frozen_report['keepouts']
    source = Board.from_file(str(CLOSED))
    before = Board.from_file(str(ACTIVE / 'routed.kicad_pcb'))
    target = next(net.number for net in source.nets if net.name == '+3V3')
    other_by_id = {net.number: net.name for net in source.nets if net.name != '+3V3'}
    unchanged = {other_by_id[track.net] for track in source.traceItems if track.net in other_by_id}
    branch = [tuple(p) for p in load_json(BRANCH)['removed_trace_nodes'][1:-1]]
    endpoint_set = {branch[0], branch[-1]}
    cut_edges = {frozenset((a, b)) for a, b in zip(branch, branch[1:])}
    remove = [item for item in source.traceItems if isinstance(item, Segment) and item.net == target
              and item.layer == LAYER and frozenset((coords(item.start), coords(item.end))) in cut_edges]
    verdict(len(remove) == len(cut_edges), 'frozen branch identity changed')
    held = [item for item in source.traceItems if isinstance(item, Via) and item.net == target
            and coords(item.position) in endpoint_set]
    verdict(len(held) == 2 and all((item.size, item.drill) == (.42, .20) for item in held), 'frozen vitals changed')
    detached = Board.from_file(str(CLOSED))
    detached.zones = []
    _, obstacles = _board_obstacles(detached, keepouts)
    candidates, considered = [], []
    safe = outline.buffer(-.50-WIDTH/2-MARGIN)
    baseline_ground = saved_ground(before, LAYER)
    forbidden = unary_union([
        item.geometry.buffer(WIDTH/2+ROUTE_CLEARANCE+MARGIN+item.extra_radius_mm, quad_segs=32)
        for item in obstacles[LAYER] if item.net != '+3V3'
        and not (item.geometry.geom_type == 'Point' and (item.geometry.x, item.geometry.y) in endpoint_set)
    ])
    other_power = [LineString([coords(item.start), coords(item.end)]).buffer(item.width/2)
                   for item in source.traceItems if isinstance(item, Segment) and item.net == target
                   and item.layer == LAYER and item not in remove]
    other_power += [Point(coords(item.position)).buffer(item.size/2)
                    for item in source.traceItems if isinstance(item, Via) and item.net == target
                    and coords(item.position) not in endpoint_set]
    kept_power = unary_union(other_power)
    for choice in measures['corridor']['search']:
        path = [tuple(p) for p in choice['route_centerline_preview_mm']]
        for entry, exit_ in product(octi_join(path[0], path[1]), octi_join(path[-2], path[-1])):
            route = octilinear([*entry, *path[2:-2], *exit_])
            line = LineString(route)
            allowed = line.is_simple and safe.covers(line) and not line.intersects(forbidden)
            clear_power = not line.buffer(WIDTH/2).intersects(kept_power)
            reason = 'OK' if allowed and clear_power else 'bounds, clearance or self-contact' if not allowed else 'unintended same-net contact'
            overlap = line.buffer(WIDTH/2+.221, quad_segs=32).intersection(baseline_ground).area
            metadata = dict(proxy_penalty=choice['penalty'], status=reason, length_mm=line.length, overlap_mm2=overlap, path=route)
            considered.append(metadata)
            if allowed and clear_power:
                candidates.append(metadata)
    write_json(HERE / 'octilinear-screen.json', considered)
    verdict(candidates, 'no octilinear entry/exit variant passed independent geometry screening')
    selected = min(candidates, key=lambda row: (row['overlap_mm2'], row['length_mm'], row['path']))
    control = Board.from_file(str(CLOSED))
    candidate = source
    candidate.traceItems = [item for item in candidate.traceItems if id(item) not in {id(item) for item in remove}]
    cut = compact_lvs(audit_general_board(candidate, spec, frozen_report['placed_positions'], keepouts))
    verdict({row['net'] for row in cut['lvs_opens']} == {'+3V3'}, 'cut negative-control did not open only the expected power net')
    candidate.traceItems.extend(
        Segment(start=Position(X=a[0],Y=a[1]),end=Position(X=b[0],Y=b[1]),width=WIDTH,layer=LAYER,net=target,
                tstamp=str(uuid5(NAMESPACE_URL, f"case5-diagnostic:{a}:{b}")))
        for a, b in zip(selected['path'], selected['path'][1:]))
    for name, board in [('matched-control.kicad_pcb', control), ('in2-corridor.kicad_pcb', candidate)]:
        rebuild_pours(board, outline, spec, keepouts, .160)
        board.to_file(str(HERE / name))
    original = Board.from_file(str(CLOSED))
    control_again = Board.from_file(str(HERE / 'matched-control.kicad_pcb'))
    saved = Board.from_file(str(HERE / 'in2-corridor.kicad_pcb'))
    ground = _plane_ground_net(original).name
    control_equal = compare_reference_pours(original, control_again, ground)
    controlled_routes = compare_protected_routing(original, control_again, unchanged | {'+3V3'})
    verdict(control_equal['status'] == 'MEASURED' and controlled_routes['passed'] and
            all(row['added_area_mm2'] == 0 == row['removed_area_mm2'] for row in control_equal['layers'].values()),
            'repour did not exactly match archived source copper')
    original_spacing, old_below = measure_spacing(original, ROUTE_CLEARANCE-.0001)
    saved_spacing, new_below = measure_spacing(saved, ROUTE_CLEARANCE-.0001)
    failed_spacing = [dict(layer=key[0], pair=key[1:], source_mm=old_below.get(key), candidate_mm=value)
                      for key, value in new_below.items() if value < old_below.get(key, ROUTE_CLEARANCE-.0001)-.000001]
    lvs = compact_lvs(audit_general_board(saved, spec, frozen_report['placed_positions'], keepouts))
    protected = compare_protected_routing(original, saved, unchanged)
    differential_match = measure_differential_paths(original, spec) == measure_differential_paths(saved, spec)
    pcb = HERE / 'in2-corridor.kicad_pcb'
    widths = audit_trace_width_file(pcb, MINIMUM_TRACK_WIDTH_MM)
    # Reuse the exact saved geometry for export, rather than a regenerated mask.
    copper_pours = {layer: saved_ground(saved, layer) for layer in ('F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu')}
    gerbers = HERE / 'gerbers'
    gerbers.mkdir(exist_ok=True)
    _export_blind_gerbers(saved, outline, copper_pours, bounds['height'], gerbers)
    lands = audit_fabrication_lands(pcb, gerbers, y_flip_mm=bounds['height'])
    result = dict(
        status='SAVED_BOARD_DIAGNOSTIC',
        input_sha256=measures['source_sha256'], octilinear_screen_sha256=digest(HERE / 'octilinear-screen.json'),
        materializer_sha256=digest(Path(__file__)), matched_pour_control=control_equal,
        matched_control_board_sha256=digest(HERE / 'matched-control.kicad_pcb'),
        board_sha256=digest(pcb), route=selected, cut_negative_control=cut, lvs=lvs,
        protected_routes=protected, differential_paths_unchanged=differential_match,
        minimum_trace_widths=widths, new_spacing_below_limit=failed_spacing,
        original_spacing=original_spacing, candidate_spacing=saved_spacing,
        reference_copper_vs_closed=compare_reference_pours(original, saved, ground),
        reference_copper_vs_active=compare_reference_pours(before, saved, ground),
        plated_lands=lands,
        limitations=['Same-layer corridor, with both PTH via positions held.',
                     'Board audit does not establish power-current, return impedance, or removal of pre-existing input blockers.'])
    write_json(HERE / 'saved-board-comparison.json', result)


if __name__ == '__main__':
    main()
