"""Geometric clearance invariants, physical fanout parity and router evidence."""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess

import pytest
from kiutils.board import Board
from kiutils.footprint import Footprint, Pad
from kiutils.items.brditems import Segment, Via
from kiutils.items.common import Net, Position
from shapely.geometry import Point, Polygon, box

from cloud_pcb.general_solver import router_logs, run_blind
from cloud_pcb.general_solver.routing_guards import conservative_via_guard
from cloud_pcb.general_solver.router_logs import save_router_log
from cloud_pcb.general_solver.run_blind import _add_gnd_fanout_vias
from cloud_pcb.layout_route.dsn_ses_bridge import board_to_dsn
from contracts.schemas import NetClassRule


@pytest.mark.parametrize('x,y,radius', [(0, 0, .420), (-3.127, 7.859, .395),
                                      (19.361, -22.613, .333)])
def test_guard_contains_full_circle_and_recovers_only_square_corners(x, y, radius):
    guard = conservative_via_guard(x, y, radius, ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu'])
    polygon = Polygon(guard['polygon_mm'])
    center = Point(x, y)
    # Minimum distance to EVERY boundary edge certifies the continuous disk,
    # rather than relying on an inscribed polygon approximation of a circle.
    assert polygon.contains(center)
    assert center.distance(polygon.boundary) >= radius - 1e-12
    assert polygon.equals(polygon.convex_hull)
    assert polygon.difference(box(x-radius, y-radius, x+radius, y+radius)).area < 1e-12
    assert polygon.area < 4 * radius ** 2 * .84
    assert len(polygon.exterior.coords) == 9
    assert all(abs(v * 1000 - round(v * 1000)) < 1e-8
               for point in guard['polygon_mm'] for v in point)
    for i in range(720):
        angle = math.tau * i / 720
        assert polygon.buffer(1e-12).covers(Point(x+radius*math.cos(angle), y+radius*math.sin(angle)))


@pytest.mark.parametrize('x,y,radius', [(.00049, -.00049, .42001),
                                      (-9.1236, 5.2346, .3952), (2, 3, .0001)])
def test_quantization_never_undercuts_non_grid_protection(x, y, radius):
    polygon = Polygon(conservative_via_guard(x, y, radius, ['B.Cu'])['polygon_mm'])
    assert polygon.contains(Point(x, y))
    assert polygon.boundary.distance(Point(x, y)) >= radius - 1e-12


@pytest.mark.parametrize('x,y,radius', [(float('nan'), 0, .4), (0, float('inf'), .4),
                                      (0, 0, -.1), (0, 0, 0), (True, 0, .4)])
def test_invalid_guard_input_is_rejected(x, y, radius):
    with pytest.raises(ValueError):
        conservative_via_guard(x, y, radius, ['F.Cu'])


def fanout_board():
    board = Board.create_new()
    board.nets = [Net(0, ''), Net(1, 'GND'), Net(2, 'signal')]
    # Ordinary SMD ground and an interior thermal pad exercise both layer sets.
    for name, x, pad_data in [
        ('passive', 8, [(-.8, 0, .6, .8, 1), (.8, 0, .6, .8, 2)]),
        ('chip', 22, [(-2, -2, .4, .6, 2), (-2, 0, .4, .6, 2),
                      (-2, 2, .4, .6, 2), (2, -2, .4, .6, 2),
                      (2, 0, .4, .6, 2), (2, 2, .4, .6, 2), (0, 0, 2, 2, 1)])]:
        fp = Footprint()
        fp.entryName = 'synthetic'
        fp.position = Position(X=x, Y=15)
        fp.properties = {'Reference': name}
        for i, (px, py, w, h, net) in enumerate(pad_data):
            pad = Pad()
            pad.number = str(i+1)
            pad.type, pad.shape = 'smd', 'rect'
            pad.position, pad.size = Position(X=px, Y=py), Position(X=w, Y=h)
            pad.net, pad.layers = board.nets[net], ['F.Cu']
            fp.pads.append(pad)
        board.footprints.append(fp)
    return board


def copper_signature(board):
    result = []
    for item in board.traceItems:
        if isinstance(item, Via):
            result.append(('via', item.position.X, item.position.Y, item.size,
                           item.drill, tuple(item.layers), item.net))
        elif isinstance(item, Segment):
            result.append(('segment', item.start.X, item.start.Y, item.end.X,
                           item.end.Y, item.width, item.layer, item.net))
    return result


def test_fanout_preserves_copper_connectivity_and_thermal_layer_exception():
    legacy, candidate = fanout_board(), fanout_board()
    old_guards, new_guards = [], []
    old = _add_gnd_fanout_vias(legacy, box(0, 0, 40, 30), old_guards)
    new = _add_gnd_fanout_vias(candidate, box(0, 0, 40, 30), new_guards, octagonal_keepouts=True)
    assert copper_signature(legacy) == copper_signature(candidate)
    assert old[:2] == new[:2]
    for key in ('fanout_vias_added', 'gnd_smd_pads_total', 'unvia_gnd_pins'):
        assert old[2][key] == new[2][key]
    assert new[2]['fanout_vias_added'] == 2
    guards = [g for g in new_guards if g.get('kind') == 'fixed_ground_via']
    assert {tuple(g['layers']) for g in guards} == {
        ('F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu'), ('B.Cu', 'In1.Cu', 'In2.Cu')}
    assert all(g['dsn_kind'] == 'keepout' for g in guards)
    assert new[2]['via_guard_area_reclaimed_sum_mm2'] > 0
    # The pre-routed stub guards must remain byte-for-byte identical.
    assert [g for g in old_guards if g.get('kind') == 'fixed_ground_stub'] == [
        g for g in new_guards if g.get('kind') == 'fixed_ground_stub']


def test_exported_dsn_polygons_protect_disk_after_coordinate_quantization(tmp_path):
    board = fanout_board()
    guard = conservative_via_guard(12.345, 9.876, .420, ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu'])
    original = deepcopy(guard)
    rule = NetClassRule('DEFAULT', .25, .15, .3, .55, 2)
    path = board_to_dsn(board, tmp_path/'guard.dsn', {'DEFAULT': rule},
                        {'GND': 'DEFAULT', 'signal': 'DEFAULT'}, keepouts_mm=[guard])
    matches = re.findall(r'\(keepout "" \(polygon (\S+) 0 ([^()]+)\)\)', path.read_text())
    assert {layer for layer, _ in matches} == set(guard['layers'])
    assert len(matches) == 4
    for _, coordinates in matches:
        values = [int(n) for n in coordinates.split()]
        polygon = Polygon([(values[i]/1000, -values[i+1]/1000) for i in range(0, len(values), 2)])
        center = Point(12.345, 9.876)
        assert polygon.contains(center)
        assert center.distance(polygon.boundary) >= .420 - 1e-12
    assert guard == original


def test_router_log_preserves_actual_failure_and_timeout_evidence(tmp_path):
    path = tmp_path/'router.log'
    result = save_router_log(path, ['router', '--route'], 7, 'partial routing', 'blocked by pins')
    assert result['returncode'] == 7 and not result['timed_out']
    assert 'blocked by pins' in path.read_text()
    result = save_router_log(path, ['router'], -1, b'partial\xff', b'timeout stderr', timed_out=True)
    assert result['returncode'] is None and result['timed_out']
    assert 'partial\ufffd' in path.read_text() and 'timeout stderr' in path.read_text()
    assert 'partial output preserved' in path.read_text()
    assert save_router_log(path, ['router'], 0)['returncode'] == 0


def test_fastroute_internal_limit_distinct_from_wrapper_timeout(tmp_path):
    path = tmp_path / 'fastroute_primary.log'
    stdout = ('   42.399 INFO  Auto-routing pass #1 was completed in 8.61 seconds\n'
              '  110.343 INFO  Auto-routing pass #2 was completed in 2.06 seconds\n')
    stderr = b'  110.038 WARN  --max-time (110 s) reached: finishing with the best result so far\n'
    record = save_router_log(path, ['/opt/router/fastroute'], 0, stdout, stderr)

    assert record['returncode'] == 0 and not record['timed_out']
    assert record['fastroute_progress'] == {
        'pass_reports': 2, 'last_reported_pass': 2, 'last_pass_report_time_s': 110.343,
        'internal_time_limit': {'seconds': 110, 'reported_at_s': 110.038},
        'pass_reports_before_limit': 1,
    }
    partial = save_router_log(path, ['fastroute'], -1, stdout, timed_out=True)
    assert partial['returncode'] is None and partial['timed_out']
    assert 'internal_time_limit' not in partial['fastroute_progress']
    assert 'fastroute_progress' not in save_router_log(path, ['fastroute'], 0, 'unrecognized output')
    assert 'fastroute_progress' not in save_router_log(path, ['other-router'], 0, stdout, stderr)


def test_fastroute_reports_work_before_and_after_differential_release(tmp_path):
    path = tmp_path / 'fastroute_primary.log'
    stdout = ('   20.004 INFO  Auto-routing pass #1 was completed in 8.14 seconds\n'
              '   24.126 INFO  Auto-routing pass #2 was completed in 4.12 seconds\n'
              '   29.971 INFO  Auto-routing pass #1 was completed in 5.51 seconds\n')
    stderr = '   24.126 INFO  diff pairs released: 20 connections unrouted with the pairs fixed, routing again\n'
    record = save_router_log(path, ['fastroute'], 0, stdout, stderr)

    assert record['fastroute_progress']['pass_reports'] == 3
    assert record['fastroute_progress']['last_reported_pass'] == 1
    assert record['fastroute_progress']['pair_release'] == {
        'reported_at_s': 24.126, 'unrouted_with_pairs_fixed': 20,
        'pass_reports_before_release': 2, 'pass_reports_after_release': 1,
    }


def test_initial_fastroute_input_survives_winner_overwrite(tmp_path, monkeypatch):
    nets = ('signal_P', 'signal_N')
    input_spec = dict(
        project_name='DSN snapshot control', board_outline_mm=dict(width=20, height=18),
        components=[
            dict(refdes=ref, value='fixture', height_mm=1., body_bbox_mm=[-1, -1, 1, 1],
                 pads=[dict(num=str(index), net=net, x_rel_mm=0., y_rel_mm=y,
                            w_mm=.6, h_mm=.6, type='smd', shape='rect', layers=['F.Cu'])
                       for index, (net, y) in enumerate(zip(nets, (-1., 1.)), 1)])
            for ref in ('J1', 'J2')
        ],
        nets={net: [['J1', str(index)], ['J2', str(index)]]
              for index, net in enumerate(nets, 1)},
        edge_connectors=[], mounting_holes=[],
        design_requirements=dict(power_rails=[], differential_pairs=[
            dict(pos_net=nets[0], neg_net=nets[1], target_diff_impedance_ohm=100., max_skew_mm=.2)
        ]),
    )
    placements = dict(placements={
        ref: dict(x_mm=x, y_mm=9., angle_deg=0., side='top')
        for ref, x in (('J1', 4.), ('J2', 16.))
    })
    spec_path = tmp_path / 'input.json'
    spec_path.write_text(json.dumps(input_spec))
    outdir = tmp_path / 'case'
    evidence = []
    observed_inputs = []

    class StopAfterInitialAttempts(Exception):
        pass

    def record(*args, **kwargs):
        row = save_router_log(*args, **kwargs)
        evidence.append(row)
        return row

    def route(command, **kwargs):
        if command[0] == 'freerouting-cli':
            raise StopAfterInitialAttempts()
        assert command[0] == 'fastroute'
        dsn = Path(command[command.index('-de') + 1])
        assert dsn == outdir / 'board.dsn'
        data = dsn.read_bytes()
        snapshot = json.loads((outdir / 'fastroute_initial_input.json').read_text())
        assert (outdir / snapshot['path']).read_bytes() == data
        assert snapshot['sha256'] == hashlib.sha256(data).hexdigest()
        observed_inputs.append(data)
        if len(observed_inputs) == 1:
            report_arg = next(arg for arg in command if arg.startswith('--report='))
            Path(report_arg.split('=', 1)[1]).write_text('{"stats": {"unrouted": 1}}')
            return subprocess.CompletedProcess(command, 0, '', '')
        raise subprocess.TimeoutExpired(command, kwargs['timeout'], output='partial individual route')

    monkeypatch.setattr(router_logs, 'save_router_log', record)
    monkeypatch.setattr(run_blind.subprocess, 'run', route)
    with pytest.raises(StopAfterInitialAttempts):
        run_blind.run_blind_solver(spec_path, outdir, external_placement=placements)

    assert [row['log'] for row in evidence] == ['fastroute_primary.log', 'fastroute_individual.log']
    assert evidence[1]['timed_out'] and evidence[1]['returncode'] is None
    assert observed_inputs[0] == observed_inputs[1]
    (outdir / 'board.dsn').write_bytes(b'replacement candidate')
    for row in evidence:
        snapshot = row['input_dsn']
        assert (outdir / snapshot['path']).read_bytes() == observed_inputs[0]
        assert snapshot['sha256'] == hashlib.sha256(observed_inputs[0]).hexdigest()
