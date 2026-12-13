"""Independent endpoint length controls for a small, fully named pair."""

from kiutils.board import Board
from kiutils.footprint import DrillDefinition, Footprint, Pad
from kiutils.items.brditems import Segment, Stackup, StackupLayer, Via
from kiutils.items.common import Net, Position
import pytest

from cloud_pcb.verify_gate.differential_paths import measure_differential_paths


def point(xy):
    return Position(X=xy[0], Y=xy[1])


def segment(start, end, *, net=1, layer='F.Cu'):
    return Segment(start=point(start), end=point(end), layer=layer, width=.2, net=net)


@pytest.fixture
def pair_board():
    board = Board.create_new()
    board.nets = [Net(0, ''), Net(1, 'signal+'), Net(2, 'signal-')]
    for ref, xy, net in (('ap', (0, 1), 1), ('bp', (10, 1), 1), ('an', (0, 4), 2), ('bn', (10.1, 4), 2)):
        fp = Footprint(position=point(xy), properties={'Reference': ref})
        fp.pads.append(Pad(number='1', type='smd', shape='rect', position=point((0, 0)), size=point((.5, .5)),
                           net=board.nets[net], layers=['F.Cu']))
        board.footprints.append(fp)
    board.traceItems = [segment((0, 1), (10, 1)), segment((0, 4), (10.1, 4), net=2)]
    spec = {'nets': {'signal+': [['ap', '1'], ['bp', '1']], 'signal-': [['an', '1'], ['bn', '1']]},
            'design_requirements': {'differential_pairs': [dict(pos_net='signal+', neg_net='signal-', max_skew_mm=.2)]}}
    return board, spec


def test_endpoint_distance_excludes_a_joined_same_net_stub(pair_board):
    board, spec = pair_board
    board.traceItems.append(segment((5, 1), (5, 3)))
    report = measure_differential_paths(board, spec)
    pair = report['pairs'][0]
    assert report['passed']
    assert pair['paths']['signal+']['length_mm'] == 10.
    assert pair['skew_mm'] == pytest.approx(.1)


def test_stackup_adds_via_length_only_when_layers_connect(pair_board):
    board, spec = pair_board
    board.footprints[1].pads[0].layers = ['B.Cu']
    board.traceItems = [segment((0, 1), (5, 1)), segment((5, 1), (10, 1), layer='B.Cu'), board.traceItems[1]]
    disconnected = measure_differential_paths(board, spec)['pairs'][0]
    assert disconnected['status'] == 'UNKNOWN'
    assert 'connected path' in disconnected['paths']['signal+']['reason']

    board.traceItems.append(Via(position=point((5, 1)), size=.5, drill=.25, layers=['F.Cu', 'B.Cu'], net=1))
    assert measure_differential_paths(board, spec)['pairs'][0]['status'] == 'UNKNOWN'
    board.setup.stackup = Stackup(layers=[StackupLayer(name='F.Cu', type='copper', thickness=.035),
                                         StackupLayer(name='dielectric 1', type='core', thickness=1.),
                                         StackupLayer(name='B.Cu', type='copper', thickness=.035)])
    pair = measure_differential_paths(board, spec)['pairs'][0]
    assert pair['paths']['signal+']['length_mm'] == pytest.approx(11.035)
    assert pair['status'] == 'FAIL'


def test_loop_has_no_unique_electrical_path(pair_board):
    board, spec = pair_board
    board.traceItems.extend([segment((0, 1), (5, 3)), segment((5, 3), (10, 1))])
    pair = measure_differential_paths(board, spec)['pairs'][0]
    assert pair['status'] == 'UNKNOWN'
    assert 'multiple centerline paths' in pair['paths']['signal+']['reason']


def test_pad_alignment_uncertainty_spanning_threshold_stays_unknown(pair_board):
    board, spec = pair_board
    board.footprints[0].position.X = .0005
    spec['design_requirements']['differential_pairs'][0]['max_skew_mm'] = .1
    pair = measure_differential_paths(board, spec)['pairs'][0]
    assert pair['skew_interval_mm'] == pytest.approx([.0995, .1005])
    assert pair['status'] == 'UNKNOWN'


def test_missing_pad_geometry_cannot_satisfy_skew_limit(pair_board):
    board, spec = pair_board
    board.footprints[0].pads[0].size.X = 0
    pair = measure_differential_paths(board, spec)['pairs'][0]
    assert pair['status'] == 'UNKNOWN'
    assert 'lacks a supported copper pad shape' in pair['paths']['signal+']['reason']


def test_offset_terminal_does_not_measure_from_its_hole_anchor(pair_board):
    board, spec = pair_board
    pad = board.footprints[0].pads[0]
    pad.type = 'thru_hole'
    pad.drill = DrillDefinition(diameter=.2, offset=point((0, 0)))
    assert measure_differential_paths(board, spec)['passed']

    pad.drill.offset.X = .25
    result = measure_differential_paths(board, spec)
    assert not result['passed']
    assert result['pairs'][0]['status'] == 'UNKNOWN'
    assert 'ap-1 has an unsupported offset copper terminal' in result['pairs'][0]['paths']['signal+']['reason']


def test_pad_reentry_can_make_a_nominal_centerline_pass_ambiguous(pair_board):
    board, spec = pair_board
    board.footprints[0].pads[0].size = point((3., 1.))
    board.footprints[3].position.X = 11.6
    board.traceItems = [segment((0, 1), (0, 1.75)), segment((0, 1.75), (1, 1.75)),
                        segment((1, 1.75), (1, 1)), segment((1, 1), (10, 1)),
                        segment((0, 4), (11.6, 4), net=2)]
    result = measure_differential_paths(board, spec)
    row = result['pairs'][0]
    assert row['skew_mm'] == pytest.approx(.1)
    assert row['alternate_skew_mm'] == pytest.approx(1.6)
    assert row['status'] == 'UNKNOWN'
    assert row['reason_code'] == 'terminal_pad_bypass'
    witness, = row['paths']['signal+']['terminal_shortcuts']
    assert witness == dict(pad='ap-1', layer='F.Cu', point_xy_mm=[1.5, 1.],
                           route_prefix_mm=3., direct_inside_pad_mm=1.5)


def add_branch(board, spec, *, declare=True):
    fp = Footprint(position=point((5, 3)), properties={'Reference': 'tap'})
    fp.pads.append(Pad(number='1', type='smd', shape='rect', position=point((0, 0)),
                       size=point((.5, .5)), net=board.nets[1], layers=['F.Cu']))
    board.footprints.append(fp)
    board.traceItems.append(segment((5, 1), (5, 3)))
    if declare:
        spec['nets']['signal+'].append(['tap', '1'])


def test_undeclared_branch_pad_prevents_partial_pair_pass(pair_board):
    board, spec = pair_board
    add_branch(board, spec, declare=False)
    row = measure_differential_paths(board, spec)['pairs'][0]
    assert row['status'] == 'UNKNOWN'
    assert row['paths']['signal+']['undeclared_pads'] == [['tap', '1']]


def test_conflicting_numeric_pad_net_is_not_evidence(pair_board):
    board, spec = pair_board
    board.footprints[0].pads[0].net = Net(2, 'signal+')
    assert measure_differential_paths(board, spec)['pairs'][0]['status'] == 'UNKNOWN'


def test_all_branch_distances_are_diagnostic_only(pair_board):
    board, spec = pair_board
    add_branch(board, spec)
    row = measure_differential_paths(board, spec)['pairs'][0]
    assert row['status'] == 'UNKNOWN' and 'skew_mm' not in row
    path = row['paths']['signal+']
    assert path['length_mm'] is None
    assert [r['length_mm'] for r in path['terminal_paths']] == [10., 7., 7.]
    spec['nets']['signal+'].reverse()
    assert measure_differential_paths(board, spec)['pairs'][0] == row


def test_unresolved_branch_does_not_hide_other_evidence(pair_board):
    board, spec = pair_board
    add_branch(board, spec)
    board.traceItems.pop()
    row = measure_differential_paths(board, spec)['pairs'][0]
    assert row['status'] == 'UNKNOWN'
    first, *missing = row['paths']['signal+']['terminal_paths']
    assert first['length_mm'] == 10.
    assert len(missing) == 2
    assert all(p['length_mm'] is None and 'tap-1' in p['reason'] for p in missing)


def test_terminal_diagnostics_are_bounded_without_sampling(pair_board):
    board, spec = pair_board
    spec['nets']['signal+'].extend([f'tap{i}', 1] for i in range(15))
    row = measure_differential_paths(board, spec)['pairs'][0]
    path = row['paths']['signal+']
    assert row['status'] == 'UNKNOWN' and path['terminal_count'] == 17
    assert path['diagnostic_limit'] == 16 and 'terminal_paths' not in path


def test_duplicate_identity_with_numeric_pin_is_unknown(pair_board):
    board, spec = pair_board
    spec['nets']['signal+'].append(['ap', 1])
    path = measure_differential_paths(board, spec)['pairs'][0]['paths']['signal+']
    assert path['length_mm'] is None and 'terminal_paths' not in path


def test_multi_terminal_loop_does_not_choose_shortest_path(pair_board):
    board, spec = pair_board
    add_branch(board, spec)
    board.traceItems.extend([segment((0, 1), (5, 0)), segment((5, 0), (10, 1))])
    path = measure_differential_paths(board, spec)['pairs'][0]['paths']['signal+']
    assert path['centerline_components'] == [{'vertices': 5, 'independent_cycles': 1}]
    assert all(p['length_mm'] is None for p in path['terminal_paths'])


def add_parallel_layer(board, layer, y, *, span=('F.Cu', 'B.Cu')):
    board.setup.stackup = Stackup(layers=[
        StackupLayer(name=name, type='copper', thickness=.035)
        for name in ('F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu')])
    for x in (2, 8):
        board.traceItems.append(Via(position=point((x, 1)), size=.5, drill=.25,
                                    layers=list(span), net=1))
    board.traceItems.append(segment((1, y), (9, y), layer=layer))


@pytest.mark.parametrize('layer,y', [('In1.Cu', 1), ('In2.Cu', 1.30), ('In2.Cu', 1.35), ('B.Cu', 1.30)])
def test_unmodeled_barrel_contacts_cannot_pass(pair_board, layer, y):
    board, spec = pair_board
    add_parallel_layer(board, layer, y)
    row = measure_differential_paths(board, spec)['pairs'][0]
    assert row['status'] == 'UNKNOWN'
    assert row['paths']['signal+']['length_mm'] is None
    assert layer in row['paths']['signal+']['reason']


def test_parallel_copper_beyond_via_land_is_not_a_contact(pair_board):
    board, spec = pair_board
    add_parallel_layer(board, 'In1.Cu', 1.351)
    assert measure_differential_paths(board, spec)['passed']


def test_trace_outside_blind_via_span_does_not_close_loop(pair_board):
    board, spec = pair_board
    add_parallel_layer(board, 'B.Cu', 1, span=('F.Cu', 'In1.Cu'))
    for item in board.traceItems:
        if isinstance(item, Via):
            item.type = 'blind'
    assert measure_differential_paths(board, spec)['passed']


def test_unmodeled_inner_contact_without_stackup_cannot_pass(pair_board):
    board, spec = pair_board
    add_parallel_layer(board, 'In1.Cu', 1)
    board.setup.stackup = None
    assert measure_differential_paths(board, spec)['pairs'][0]['status'] == 'UNKNOWN'


@pytest.mark.parametrize('split', [False, True])
def test_same_copper_has_same_result_across_inner_layer_segmentation(pair_board, split):
    board, spec = pair_board
    board.setup.stackup = Stackup(layers=[
        StackupLayer(name=name, type=kind, thickness=thickness)
        for name, kind, thickness in [('F.Cu', 'copper', .035), ('outer', 'core', .165),
                                      ('In1.Cu', 'copper', .035), ('inner', 'core', 1.265),
                                      ('B.Cu', 'copper', .035)]])
    board.footprints[1].position.X = 4
    board.footprints[3].position.X = 7
    board.traceItems = [segment((0, 1), (1, 1)), segment((1, 1), (3, 1), layer='B.Cu'),
                        segment((3, 1), (4, 1)), segment((0, 4), (7, 4), net=2)]
    for x in (1, 3):
        board.traceItems.append(Via(position=point((x, 1)), size=.5, drill=.25,
                                    layers=['F.Cu', 'B.Cu'], net=1))
    # The back route is 7 mm. The extra inner path is only 4.4 mm.
    assert measure_differential_paths(board, spec)['passed']
    xs = [.5, 1, 3, 3.5] if split else [.5, 3.5]
    board.traceItems.extend(segment((x, 1), (y, 1), layer='In1.Cu') for x, y in zip(xs, xs[1:]))
    row = measure_differential_paths(board, spec)['pairs'][0]
    assert row['status'] == 'UNKNOWN'
    assert 'In1.Cu' in row['paths']['signal+']['reason']


def test_end_layer_anchor_does_not_mask_a_second_land_contact(pair_board):
    board, spec = pair_board
    add_parallel_layer(board, 'F.Cu', 1.30)
    row = measure_differential_paths(board, spec)['pairs'][0]
    assert row['status'] == 'UNKNOWN'
    assert 'F.Cu' in row['paths']['signal+']['reason']


def test_short_connected_segments_near_via_keep_the_same_path(pair_board):
    board, spec = pair_board
    board.traceItems[0:1] = [segment((a, 1), (b, 1)) for a, b in
                             [(0, 5), (5, 5.1), (5.1, 5.2), (5.2, 10)]]
    board.traceItems.append(Via(position=point((5, 1)), size=.5, drill=.25,
                                layers=['F.Cu', 'B.Cu'], net=1))
    assert measure_differential_paths(board, spec)['passed']


@pytest.mark.parametrize('y', [1., 1.30, 1.35, 1.351])
def test_through_pad_detects_second_layer_path_even_without_vertex(pair_board, y):
    board, spec = pair_board
    for fp in board.footprints[:2]:
        pad = fp.pads[0]
        pad.type, pad.shape = 'thru_hole', 'circle'
        pad.layers = ['*.Cu', '*.Mask']
        pad.drill = DrillDefinition(diameter=.25)
    assert measure_differential_paths(board, spec)['passed']
    board.traceItems.append(segment((-1, y), (11, y), layer='B.Cu'))
    row = measure_differential_paths(board, spec)['pairs'][0]
    if y > 1.35:
        assert row['status'] == 'PASS'
    else:
        assert row['status'] == 'UNKNOWN'
        assert 'B.Cu' in row['paths']['signal+']['reason']


def test_smd_terminal_does_not_bridge_to_another_layer(pair_board):
    board, spec = pair_board
    board.traceItems.append(segment((-1, 1), (11, 1), layer='B.Cu'))
    assert measure_differential_paths(board, spec)['passed']


@pytest.mark.parametrize('shape', ['rect', 'oval', 'roundrect'])
def test_rotated_through_pad_guard_reports_layer_and_anchor(pair_board, shape):
    board, spec = pair_board
    pad = board.footprints[0].pads[0]
    pad.type, pad.shape = 'thru_hole', shape
    pad.size = point((1.2, .5))
    pad.position.angle = 90
    pad.drill = DrillDefinition(diameter=.25)
    pad.layers = ['*.Cu', '*.Mask']
    board.traceItems.append(segment((-1, 1.5), (1, 1.5), layer='In1.Cu'))
    path = measure_differential_paths(board, spec)['pairs'][0]['paths']['signal+']
    assert path['length_mm'] is None
    assert path['possible_contact_layers'] == ['In1.Cu']
    assert path['route_vertex'] == ['F.Cu', 0, 1]
    pad.position.angle = 0
    assert measure_differential_paths(board, spec)['passed']


@pytest.mark.parametrize('shape,y,expected', [('oval', .30, 'PASS'), ('oval', .19, 'UNKNOWN'),
                                               ('roundrect', .34, 'PASS'), ('roundrect', .29, 'UNKNOWN')])
def test_through_pad_corner_is_not_a_square(pair_board, shape, y, expected):
    board, spec = pair_board
    pad = board.footprints[0].pads[0]
    pad.type, pad.shape = 'thru_hole', shape
    pad.size = point((1.2, .6))
    pad.roundrectRatio = .25
    pad.drill = DrillDefinition(diameter=.25)
    pad.layers = ['*.Cu', '*.Mask']
    board.traceItems.append(segment((.65, 1+y), (1, 1+y), layer='B.Cu'))
    assert measure_differential_paths(board, spec)['pairs'][0]['status'] == expected
