"""Keep a net's ground fill separate from unrelated copper artwork."""

from kiutils.board import Board
from kiutils.items.brditems import Via
from kiutils.items.common import Coordinate, Net, Position
from kiutils.items.zones import FilledPolygon, Zone

from cloud_pcb.general_solver.run_blind import _legacy_projected_lvs_opens


def _fill(number, name, vertices):
    polygon = FilledPolygon(layer="In1.Cu", coordinates=[Coordinate(X=x, Y=y) for x, y in vertices])
    return Zone(net=number, netName=name, layers=["In1.Cu"], filledPolygons=[polygon])


def test_projected_lvs_uses_only_the_ground_nets_own_saved_copper():
    board = Board.create_new()
    board.nets = [Net(1, "GND"), Net(2, "signal"), Net(3, "AGND")]
    for net, y in ((1, 2), (2, 6), (3, 10)):
        for x in (2, 5):
            board.traceItems.append(Via(position=Position(X=x, Y=y), layers=["F.Cu", "B.Cu"],
                                        size=.6, drill=.3, net=net))
    board.zones = [
        _fill(1, "GND", [(1.5, 1.5), (5.5, 1.5), (5.5, 2.5), (1.5, 2.5)]),
        _fill(2, "signal", [(8, 7), (9, 7), (9, 8), (8, 8)]),
        _fill(3, "AGND", [(1.5, 9.5), (2.5, 9.5), (2.5, 10.5), (1.5, 10.5)]),
    ]
    assert _legacy_projected_lvs_opens(board, 12) == ["signal (2 islands)", "AGND (2 islands)"]
