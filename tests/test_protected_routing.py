"""Protected copper is compared independently of routing object serialization."""

from copy import deepcopy

from kiutils.board import Board
from kiutils.items.brditems import Arc, Segment, Via
from kiutils.items.common import Net, Position
import pytest

from scripts.verify_protected_routing import compare_protected_routing


def segment(start, end, *, net=1, layer='F.Cu', width=.2):
    return Segment(start=Position(X=start[0], Y=start[1]), end=Position(X=end[0], Y=end[1]),
                   width=width, net=net, layer=layer)


@pytest.fixture
def protected_board():
    board = Board.create_new()
    board.nets = [Net(0, ''), Net(1, 'clock'), Net(2, 'other')]
    board.traceItems = [segment((0, 0), (4, 4)),
                        Via(position=Position(X=4, Y=4), size=.5, drill=.25, layers=['F.Cu', 'B.Cu'], net=1)]
    return board


def test_collinear_splits_reversal_and_other_net_edits_preserve_protected_geometry(protected_board):
    candidate = deepcopy(protected_board)
    candidate.traceItems = [candidate.traceItems[1], segment((4, 4), (2, 2)), segment((0, 0), (2, 2)),
                            segment((0, 6), (4, 6), net=2)]
    assert compare_protected_routing(protected_board, candidate, {'clock'})['passed']


@pytest.mark.parametrize('change', ('trace_width', 'trace_layer', 'trace_move', 'via_move', 'via_drill', 'via_layer'))
def test_protected_path_width_layer_and_via_edits_are_measured(protected_board, change):
    candidate = deepcopy(protected_board)
    trace, via = candidate.traceItems
    if change == 'trace_width':
        trace.width -= .01
    elif change == 'trace_layer':
        trace.layer = 'B.Cu'
    elif change == 'trace_move':
        trace.end.X += .01
    elif change == 'via_move':
        via.position.X += .01
    elif change == 'via_drill':
        via.drill += .01
    elif change == 'via_layer':
        via.layers[-1] = 'In2.Cu'
    report = compare_protected_routing(protected_board, candidate, {'clock'})
    detail = report['protected_nets']['clock']
    assert not report['passed'] and not detail['issues']
    if change.startswith('via'):
        assert detail['removed_vias'] and detail['added_vias']
    else:
        assert detail['changed_trace_groups']


def test_missing_and_unsupported_route_data_fail_closed(protected_board):
    candidate = deepcopy(protected_board)
    candidate.traceItems.append(Arc(net=1, width=.2))
    report = compare_protected_routing(protected_board, candidate, {'clock', 'other'})
    assert not report['passed']
    assert report['protected_nets']['clock']['issues'] == ['candidate: unsupported routing item: Arc']
    assert len(report['protected_nets']['other']['issues']) == 2


@pytest.mark.parametrize('extra', [
    [((4, 4), (0, 0))],
    [((1, 1), (3, 3))],
    [((1, 1), (1.000001, 1.000001))],
])
def test_overlapping_segments_cannot_hide_in_equal_trace_union(protected_board, extra):
    candidate = deepcopy(protected_board)
    for start, end in extra:
        candidate.traceItems.append(segment(start, end))
    for before, after in [(protected_board, candidate), (candidate, protected_board)]:
        result = compare_protected_routing(before, after, {'clock'})
        assert not result['passed']
        change, = result['protected_nets']['clock']['changed_trace_groups']
        assert change['multiplicity_changes']


def test_relocated_overlap_preserves_total_length_but_fails(protected_board):
    candidate = deepcopy(protected_board)
    protected_board.traceItems.append(segment((0, 0), (2, 2)))
    candidate.traceItems.append(segment((2, 2), (4, 4)))
    assert not compare_protected_routing(protected_board, candidate, {'clock'})['passed']


def test_split_reverse_and_crossing_preserve_local_multiplicity(protected_board):
    protected_board.traceItems.extend([segment((1, 1), (3, 3)), segment((2, 0), (2, 4))])
    candidate = deepcopy(protected_board)
    candidate.traceItems = [candidate.traceItems[1], segment((4, 4), (1, 1)),
                            segment((3, 3), (0, 0)), segment((2, 4), (2, 2)), segment((2, 2), (2, 0))]
    assert compare_protected_routing(protected_board, candidate, {'clock'})['passed']


def test_decimal_diagonal_reports_exact_interval_and_counts(protected_board):
    protected_board.traceItems = [segment((.1, .2), (.7, .8))]
    candidate = deepcopy(protected_board)
    candidate.traceItems = [segment((.1, .2), (.3, .4)), segment((.7, .8), (.3, .4))]
    assert compare_protected_routing(protected_board, candidate, {'clock'})['passed']
    candidate.traceItems.append(segment((.6, .7), (.2, .3)))
    report = compare_protected_routing(protected_board, candidate, {'clock'})
    change, = report['protected_nets']['clock']['changed_trace_groups']
    assert change['multiplicity_changes'] == [
        dict(start_mm=[.2, .3], end_mm=[.3, .4], before_count=1, after_count=2),
        dict(start_mm=[.3, .4], end_mm=[.6, .7], before_count=1, after_count=2),
    ]
