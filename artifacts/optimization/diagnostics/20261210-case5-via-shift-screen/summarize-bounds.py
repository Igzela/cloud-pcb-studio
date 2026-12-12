"""Bound untested via coordinates and measure the relaxed proposal's minimum saved-plane loss."""
from argparse import ArgumentParser
import json
import math
from pathlib import Path

from kiutils.board import Board
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from cloud_pcb.general_solver.optimization import digest
from cloud_pcb.verify_gate.reference_pours import _collect_fills


def main():
    cli = ArgumentParser(description=__doc__)
    cli.add_argument('grid_report', type=Path)
    cli.add_argument('board', type=Path)
    args = cli.parse_args()
    raw = json.loads(args.grid_report.read_text())
    if digest(args.board) != raw['board_sha256']:
        raise ValueError('board hash mismatch')
    step, radius = (raw[name] for name in ('grid_pitch_mm','max_via_move_mm'))
    extent = int(round(radius / step))
    site_count = sum(1 for i in range(-extent, extent + 1) for j in range(-extent, extent + 1)
                     if (i,j) != (0,0) and math.hypot(i,j)*step <= radius + 1e-9)
    # Truncating displacement components toward their grid origin produces an
    # in-disk sample no farther than the cell diagonal. In the near-origin
    # cell, the three nonzero grid vertices include an equally close sample.
    if radius < math.sqrt(2) * step:
        raise ValueError('near-origin grid vertices must be inside the search disk')
    error = math.sqrt(2) * step + 1e-9
    rows = []
    for via in raw['candidates']:
        if via['counts']['sites'] != site_count:
            raise ValueError('the distance bound requires the entire grid')
        maximum = via['best_via_clearance']['obstacle']['gap_mm'] + error
        rows.append(dict(net=via['net'], site=via['origin'], continuous_disk_clearance_upper_mm=maximum,
                         ruled_out=maximum < raw['min_clearance_mm']))
    # Positive exact 0/45-degree shapes use separate immediate fixed neighbors;
    # the optimistic endpoint bounds then add even if all four vias were free.
    best_improvement = sum(via['optimistic_improvement_upper_bound_mm'] for via in raw['candidates'])
    best_via = max((row for row in raw['candidates'] if row['best_ignoring_saved_fill_constraints']),
                   key=lambda row:row['best_ignoring_saved_fill_constraints']['skew_improvement_mm'])
    relaxed = best_via['best_ignoring_saved_fill_constraints']
    board = Board.from_file(str(args.board))
    fills,issues,errors = _collect_fills(board,'GND')
    layers = ('F.Cu','In1.Cu','In2.Cu','B.Cu')
    if errors or any(layer not in fills or issues[layer] for layer in layers):
        raise ValueError('missing valid saved GND geometry')
    stats = {}
    radius = best_via['annulus_diameter_mm']/2 + raw['min_clearance_mm']
    for layer in layers:
        forbidden = [Point(relaxed['site']).buffer(radius, quad_segs=32)]
        if layer in relaxed['reconnect']:
            width = best_via['segments'][layer][1]
            route = LineString(relaxed['reconnect'][layer]['points'])
            forbidden.append(route.buffer(width/2 + raw['min_clearance_mm'], quad_segs=32))
        stats[layer] = unary_union(forbidden).intersection(unary_union(fills[layer])).area
    print(json.dumps(dict(grid_report_sha256=digest(args.grid_report), samples_per_via=site_count,
                          distance_lipschitz_grid_slack_mm=error, via_clearance_bounds=rows,
                          optimistic_skew_lower_with_all_four_independent_improvements_mm=
                          raw['baseline_diff_skew_mm']-best_improvement,
                          relaxed_site=relaxed['site'],
                          minimum_saved_gnd_cutout_mm2_by_layer=stats),indent=2))


if __name__ == '__main__':
    main()
