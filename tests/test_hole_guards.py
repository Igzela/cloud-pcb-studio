import math

import pytest
from kiutils.board import Board
from kiutils.footprint import DrillDefinition, Footprint, Pad
from kiutils.items.common import Position, Net
from shapely.geometry import Point, Polygon, LineString

from cloud_pcb.general_solver.direct_repair import _board_obstacles
from cloud_pcb.general_solver.hole_guards import drill_guards
from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad
from cloud_pcb.layout_route.dsn_ses_bridge import board_to_dsn, _parse_sexpr
from contracts.schemas import NetClassRule


@pytest.mark.parametrize("slot", [True, False])
@pytest.mark.parametrize("near", [True, False])
def test_quantized_four_layer_obstacles(tmp_path, slot, near):
    b = Board.create_new()
    net = Net(1, "sense")
    b.nets.append(net)
    hole = Pad(number="", type="np_thru_hole", shape="oval" if slot else "circle",
               position=Position(X=0, Y=0, angle=45), size=Position(X=3 if slot else 1, Y=1),
               layers=["*.Cu"], drill=DrillDefinition(oval=slot, diameter=3 if slot else 1,
                                                      width=1 if slot else None))
    land = Pad(number="1", type="smd", shape="rect", size=Position(X=.5, Y=.5),
               position=Position(X=1.2 if near else 5, Y=0), net=net, layers=["B.Cu"])
    b.footprints.append(Footprint(position=Position(X=10, Y=10),
                                  properties={"Reference": "X"}, pads=[hole, land]))
    guards = list(drill_guards(b, _pad_world_polygon_kicad))
    guard, = guards
    limit = .25 if near else .50
    assert guard["clearance_mm"] == limit
    path = board_to_dsn(b, tmp_path / "probe.dsn",
                        {"DEFAULT": NetClassRule("DEFAULT", .2, .15, .3, .55, .5)},
                        {}, keepouts_mm=guards)
    structure = next(x for x in _parse_sexpr(path.read_text())[0] if isinstance(x, list) and x[0] == "structure")
    polys = [x[2] for x in structure if isinstance(x, list) and x[0] == "keepout"]
    assert {x[1] for x in polys} == {"F.Cu", "In1.Cu", "In2.Cu", "B.Cu"}
    delta = math.sqrt(.5)
    axis = LineString([(10-delta, 10+delta), (10+delta, 10-delta)]) if slot else Point(10, 10)
    _, obstacles = _board_obstacles(b, guards)
    for _, layer, _, *coords in polys:
        shape = Polygon([(int(x)/1000, -int(y)/1000) for x, y in zip(coords[::2], coords[1::2])])
        assert shape.contains(axis)
        assert shape.boundary.distance(axis) >= .5 + limit
        assert any(ob.geometry.hausdorff_distance(shape) < .001 for ob in obstacles[layer])


def test_unknown_drill():
    board = Board.create_new()
    board.footprints.append(Footprint(pads=[Pad(type='np_thru_hole')]))
    with pytest.raises(ValueError):
        list(drill_guards(board, _pad_world_polygon_kicad))


def test_grazing_slit_repartition_preserves_both_voids():
    from shapely.geometry import box
    from shapely.ops import unary_union
    from cloud_pcb.general_solver.run_blind import _saved_ground_fill_rings
    a = box(.8, .5, 1.2, 1.5)
    b = box(1.00000001, 2, 2, 3)
    original = box(0, 0, 4, 4).difference(a).difference(b)
    shapes = [Polygon(ring) for ring in _saved_ground_fill_rings(original)]
    assert all(shape.is_valid for shape in shapes)
    saved = unary_union(shapes)
    assert saved.is_valid and saved.geom_type == 'Polygon' and len(saved.interiors) == 2
    assert saved.symmetric_difference(original).area < 1e-6
    assert not saved.covers(a.centroid) and not saved.covers(b.centroid)


def test_single_radial_guard_for_dedicated_mount():
    from cloud_pcb.general_solver.run_blind import _build_blind_kicad_board
    spec = dict(project_name="synthetic", repo_url="", commit_sha="",
                board_outline_mm=dict(width=20, height=20), components=[], nets={},
                design_requirements=dict(power_rails=[], differential_pairs=[]),
                mounting_holes=[dict(x_mm=10, y_mm=10, drill_mm=2)], edge_connectors=[])
    _, _, _, guards, _ = _build_blind_kicad_board(spec, {}, guard_holes=True)
    guard, = guards
    shape = Polygon(guard["polygon_mm"])
    assert shape.boundary.distance(Point(10, 10)) >= 1.55
    assert not shape.covers(Point(11.4, 11.4))
    assert set(guard["layers"]) == {"F.Cu", "In1.Cu", "In2.Cu", "B.Cu"}
    _, _, _, stable, _ = _build_blind_kicad_board(spec, {})
    assert stable == [dict(x_min=8.45, x_max=11.55, y_min=8.45, y_max=11.55,
                           layers=["F.Cu", "B.Cu"])]
