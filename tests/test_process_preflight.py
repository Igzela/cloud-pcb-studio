from itertools import product, permutations

import pytest
from shapely.geometry import Point

from cloud_pcb.general_solver.escape_capacity import escape_plan
from cloud_pcb.parts_dfm.process_limits import lead_budget, supply_audit


def plan(options, obstacles=(), pitch=1):
    lanes = {i: ("top", [(0, pitch*i), (3, pitch*i)]) for i in range(3)}
    return escape_plan(options, lanes, {"top": list(obstacles)}, width_mm=.2, gap_mm=.15)


def test_all_three_pin_graphs_against_exhaustive_search():
    for masks in product(range(8), repeat=3):
        graph = {p: [j for j in range(3) if m & (1 << j)] for p, m in enumerate(masks)}
        result = plan(graph)
        best = max(sum(j in graph[i] for i, j in enumerate(order))
                   for order in permutations(range(3)))
        assert len(result["assigned"]) == len(set(result["assigned"].values())) == best
        assert all(lane in graph[p] for p, lane in result["assigned"].items())
        assert len(result["bottleneck_pins"]) - len(result["bottleneck_lanes"]) == 3-best


def test_blocked_and_missing_capacity():
    result = plan({"p": [0, 1], "q": [1]}, [Point(1, .24)])
    assert result["blocked"] == [0]
    assert result["bottleneck_pins"] == ["p", "q"]
    assert result["bottleneck_lanes"] == [1]
    with pytest.raises(ValueError):
        plan({"p": [3]})
    with pytest.raises(ValueError):
        plan({"p": [1]}, pitch=.34)


def test_process_limits():
    p = {"pads": [dict(type="thru_hole", shape="rect", w_mm=2, h_mm=1.8, drill_mm=1)]}
    limits = dict(board_range=(1.4, 1.6), lead_range=(3, 3.2), standoff_range=(0, .2),
                  protrusion_range=(1, 2), registration=.05, drill_plus=.1,
                  land_loss=.1, ring_min=.2)
    result = lead_budget(p, **limits)
    assert result["passed"] and result["ring_min_mm"] == pytest.approx(.25)
    assert result["protrusion_mm"] == pytest.approx((1.2, 1.8))
    for change in [dict(registration=.15), dict(lead_range=(2, 3)), dict(lead_range=(3, 4))]:
        assert not lead_budget(p, **(limits | change))["passed"]
    with pytest.raises(ValueError):
        lead_budget(p, **(limits | dict(board_range=(2, 1))))


def test_explicit_power_paths():
    req = {"pin": ("s", "r", 1e-7, 6)}
    caps = {"a": ("r", "s", 1e-7), "b": ("s", "x", 1e-6)}
    assert supply_audit(req, {"b": caps["b"]}, {})["pin"]["status"] == "NO_CAP"
    assert supply_audit(req, caps, {})["pin"]["status"] == "UNKNOWN"
    for pair, status in [((2, 5), "TOO_LONG"), ((2, 4), "WITHIN_LIMIT")]:
        assert supply_audit(req, caps, {("pin", "a"): pair})["pin"]["status"] == status
    with pytest.raises(ValueError):
        supply_audit(req, caps, {("pin", "a"): (1, float('nan'))})
