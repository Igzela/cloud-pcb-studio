"""Saved copper, layer reach and physical gaps in the independent board gates."""
import pytest
from kiutils.board import Board
from kiutils.footprint import Footprint, Pad
from kiutils.items.brditems import Segment, Via
from kiutils.items.common import Net, Position
from kiutils.items.zones import FilledPolygon, Zone, ZonePolygon

from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs


def fixture_board(right_layer="F.Cu"):
    pcb = Board.create_new()
    pcb.nets = [Net(0, ""), Net(1, "return")]
    for i, (x, layer) in enumerate([(2, "F.Cu"), (8, right_layer)]):
        fp = Footprint(entryName="test", position=Position(X=x, Y=5), properties={"Reference": f"J{i}"})
        fp.pads.append(Pad(number="1", type="smd", shape="rect", size=Position(X=1, Y=1),
                           position=Position(X=0, Y=0), layers=[layer], net=pcb.nets[1]))
        pcb.footprints.append(fp)
    return pcb


def report(tmp_path, pcb):
    path = tmp_path / "test.kicad_pcb"
    pcb.to_file(str(path))
    return _check_kicad_drc_and_lvs(path)


def rectangle(a, b):
    return [Position(X=x, Y=y) for x, y in [(a, 4), (b, 4), (b, 6), (a, 6)]]


@pytest.mark.parametrize("parts,opened", [
    ([], True),
    ([(1, 9)], False),
    ([(1, 5), (5, 9)], False),
    ([(1, 5), (5.005, 9)], True),
])
def test_saved_copper_is_required_across_a_zone(tmp_path, parts, opened):
    pcb = fixture_board()
    pcb.zones.append(Zone(net=1, netName="return", layers=["F.Cu"],
                          polygons=[ZonePolygon(coordinates=rectangle(1, 9))],
                          filledPolygons=[FilledPolygon(layer="F.Cu", coordinates=rectangle(a, b))
                                          for a, b in parts]))
    assert bool(report(tmp_path, pcb)["lvs_opens"]) is opened


@pytest.mark.parametrize("span,opened", [
    (["F.Cu", "In1.Cu"], True),
    (["In2.Cu", "B.Cu"], True),
    (["F.Cu", "B.Cu"], False),
])
def test_only_declared_via_layers_connect(tmp_path, span, opened):
    pcb = fixture_board("B.Cu")
    for x, layer in ((2, "F.Cu"), (8, "B.Cu")):
        pcb.traceItems.append(Segment(start=Position(X=x, Y=5), end=Position(X=5, Y=5),
                                      width=.2, layer=layer, net=1, tstamp=f"seg-{x}"))
    pcb.traceItems.append(Via(type="blind" if opened else None, position=Position(X=5, Y=5),
                              size=.6, drill=.3, net=1, layers=span, tstamp="via-1"))
    assert bool(report(tmp_path, pcb)["lvs_opens"]) is opened


@pytest.mark.parametrize("drill", [0., .6, .8])
def test_invalid_barrel_cannot_certify_a_connection(tmp_path, drill):
    from cloud_pcb.verify_gate.serialized_electrical import recheck_electrical

    pcb = fixture_board()
    pcb.traceItems.append(Via(position=Position(X=5, Y=5), size=.6, drill=drill,
                              layers=["F.Cu", "B.Cu"], net=1, tstamp="invalid"))
    with pytest.raises(ValueError, match="Invalid via"):
        report(tmp_path, pcb)
    assert recheck_electrical(pcb, {})["status"] == "UNKNOWN"


@pytest.mark.parametrize("layer,short", [("In1.Cu", True), ("In2.Cu", False)])
def test_inner_layer_shorts_stop_at_blind_via_endpoint(tmp_path, layer, short):
    pcb = fixture_board()
    pcb.nets.append(Net(2, "other"))
    pcb.traceItems = [
        Via(type="blind", position=Position(X=5, Y=5), size=.6, drill=.3,
            layers=["F.Cu", "In1.Cu"], net=1, tstamp="blind"),
        Segment(start=Position(X=4, Y=5), end=Position(X=6, Y=5),
                width=.2, layer=layer, net=2, tstamp="crossing"),
    ]
    assert [v["layer"] for v in report(tmp_path, pcb)["lvs_shorts"]] == ([layer] if short else [])


@pytest.mark.parametrize("layer,hit", [("F.Cu", True), ("B.Cu", False)])
def test_blind_via_only_hits_pads_on_its_span(tmp_path, layer, hit):
    from cloud_pcb.verify_gate.gerber_drc import audit_general_board

    pcb = fixture_board(layer)
    pcb.traceItems.append(Via(type="blind", position=Position(X=8, Y=5),
                              size=.6, drill=.3, layers=["F.Cu", "In1.Cu"], net=1, tstamp="blind"))
    assert bool(report(tmp_path, pcb)["via_in_pad_violations"]) is hit
    general = audit_general_board(pcb, {"components": []}, {}, [])
    assert bool(general["via_in_pad_violations"]) is hit


@pytest.mark.parametrize("layers", [[], ["F.Cu"], ["F.Cu", "F.Cu"]])
def test_missing_or_degenerate_layer_span_is_not_a_through_via(tmp_path, layers):
    from cloud_pcb.verify_gate.serialized_electrical import recheck_electrical

    pcb = fixture_board()
    pcb.traceItems.append(Via(position=Position(X=5, Y=5), size=.6, drill=.3,
                              layers=layers, net=1, tstamp="no-span"))
    with pytest.raises(ValueError, match="Invalid via layer span"):
        report(tmp_path, pcb)
    assert recheck_electrical(pcb, {})["status"] == "UNKNOWN"


@pytest.mark.parametrize("height,short", [(1., False), (3**.5, True)])
def test_inner_arc_uses_curve_not_chords(tmp_path, height, short):
    from kiutils.items.brditems import Arc

    pcb = fixture_board()
    pcb.nets.append(Net(2, "other"))
    pcb.traceItems = [
        Arc(start=Position(X=0, Y=0), mid=Position(X=2, Y=2), end=Position(X=4, Y=0),
            width=.1, layer="In1.Cu", net=1, tstamp="curve"),
        Segment(start=Position(X=.95, Y=height), end=Position(X=1.05, Y=height),
                width=.1, layer="In1.Cu", net=2, tstamp="probe"),
    ]
    assert bool(report(tmp_path, pcb)["lvs_shorts"]) is short


def cut_board(diameter=1., y=5, layer="F.Cu", slot=None):
    from kiutils.footprint import DrillDefinition

    pcb = fixture_board(layer)
    pcb.footprints[0].pads[0].layers = [layer]
    hole = Footprint(entryName="mount", position=Position(X=5, Y=y))
    hole.pads.append(Pad(number="", type="np_thru_hole", shape="circle", layers=["*.Cu"],
                         position=Position(X=0, Y=0), size=Position(X=diameter, Y=diameter),
                         drill=DrillDefinition(diameter=diameter, oval=slot is not None, width=slot)))
    pcb.footprints.append(hole)
    pcb.traceItems.append(Segment(start=Position(X=2, Y=5), end=Position(X=8, Y=5),
                                  width=.2, layer=layer, net=1, tstamp="trace"))
    return pcb


@pytest.mark.parametrize("layer", ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"])
def test_saved_npth_splits_trace_on_every_layer(tmp_path, layer):
    assert report(tmp_path, cut_board(layer=layer))["lvs_opens"] == [
        dict(net="return", pad_count=2, components=2)]


def test_npth_nick_does_not_sever_remaining_strip(tmp_path):
    assert not report(tmp_path, cut_board(y=5.45))["lvs_opens"]


def test_npth_slot_reaches_track_beyond_round_cap(tmp_path):
    assert not report(tmp_path, cut_board(diameter=.4, y=5.6))["lvs_opens"]
    assert report(tmp_path, cut_board(diameter=.4, y=5.6, slot=2.0))["lvs_opens"]


def test_npth_does_not_disconnect_redundant_copper(tmp_path):
    pcb = cut_board()
    pcb.zones.append(Zone(net=1, netName="return", layers=["F.Cu"],
                          polygons=[ZonePolygon(coordinates=rectangle(1, 9))],
                          filledPolygons=[FilledPolygon(layer="F.Cu", coordinates=rectangle(1, 9))]))
    assert not report(tmp_path, pcb)["lvs_opens"]
    pcb.footprints[-1].pads[0].drill.diameter = 2.4
    assert report(tmp_path, pcb)["lvs_opens"]


def test_npth_keeps_nominal_short_evidence(tmp_path):
    pcb = cut_board()
    pcb.nets.append(Net(2, "foreign"))
    pcb.traceItems.append(Segment(start=Position(X=5, Y=3), end=Position(X=5, Y=7),
                                  width=.2, layer="F.Cu", net=2, tstamp="crossing"))
    result = report(tmp_path, pcb)
    assert result["lvs_opens"] and result["lvs_shorts"]


def test_npth_cannot_use_damaged_via_as_bridge(tmp_path):
    pcb = cut_board()
    pcb.traceItems.append(Via(position=Position(X=5, Y=5), size=.6, drill=.3,
                              layers=["F.Cu", "B.Cu"], net=1, tstamp="via"))
    with pytest.raises(ValueError, match="NPTH intersects"):
        report(tmp_path, pcb)


def test_npth_missing_drill_is_not_clean(tmp_path):
    pcb = cut_board()
    pcb.footprints[-1].pads[0].drill = None
    with pytest.raises(ValueError, match="Missing NPTH"):
        report(tmp_path, pcb)


def test_marginal_cut_has_no_confident_verdict(tmp_path):
    with pytest.raises(ValueError, match="Ambiguous NPTH"):
        report(tmp_path, cut_board(diameter=.19999))


def test_serialized_recheck_distinguishes_nominal_claim_from_drilled_open():
    from cloud_pcb.verify_gate.serialized_electrical import recheck_electrical

    claimed = dict(lvs_opens=[], lvs_shorts=[], via_in_pad_violations=[])
    result = recheck_electrical(cut_board(), claimed)
    assert result['status'] == 'FAIL'
    assert result['nominal_lvs_opens'] == [] and result['mismatches'] == []
    assert result['lvs_opens'][0]['components'] == 2
    assert result['lvs_open_locations'][0]['net'] == 'return'
    assert recheck_electrical(cut_board(y=6), claimed)['status'] == 'PASS'
    assert recheck_electrical(cut_board(diameter=.19999), claimed)['status'] == 'UNKNOWN'
    assert recheck_electrical(cut_board(diameter=6), claimed)['status'] == 'UNKNOWN'


def test_drilled_path_can_use_a_plated_detour(tmp_path):
    from cloud_pcb.verify_gate.serialized_electrical import recheck_electrical

    pcb = cut_board()
    for x in (3, 7):
        pcb.traceItems.append(Via(position=Position(X=x, Y=5), size=.6, drill=.3, net=1,
                                  layers=["F.Cu", "B.Cu"], tstamp=f"via{x}"))
    path = [(3, 5), (3, 7), (7, 7), (7, 5)]
    for index, (a, b) in enumerate(zip(path, path[1:])):
        pcb.traceItems.append(Segment(start=Position(X=a[0], Y=a[1]), end=Position(X=b[0], Y=b[1]),
                                      width=.2, layer="B.Cu", net=1, tstamp=f"bottom{index}"))
    claimed = dict(lvs_opens=[], lvs_shorts=[], via_in_pad_violations=[])
    assert not report(tmp_path, pcb)["lvs_opens"]
    assert recheck_electrical(pcb, claimed)["status"] == "PASS"
    pcb.traceItems[1].layers = ["F.Cu", "In1.Cu"]
    assert report(tmp_path, pcb)["lvs_opens"]
    assert recheck_electrical(pcb, claimed)["status"] == "FAIL"


def test_identical_labels_on_separate_layers_are_not_a_plated_bridge(tmp_path):
    pcb = fixture_board()
    for fp in pcb.footprints:
        fp.pads[0].layers = ["F.Cu", "B.Cu"]
    for layer in ("F.Cu", "B.Cu"):
        pcb.traceItems.append(Segment(start=Position(X=2, Y=5), end=Position(X=8, Y=5),
                                      width=.2, layer=layer, net=1, tstamp=layer))
    assert report(tmp_path, pcb)["lvs_opens"][0]["components"] == 2


def test_npth_over_single_terminal_cannot_pass(tmp_path):
    pcb = cut_board()
    del pcb.footprints[1]
    pcb.footprints[-1].position.X = 2
    with pytest.raises(ValueError, match="NPTH intersects"):
        report(tmp_path, pcb)


def test_one_self_touching_fill_record_can_contain_separate_islands(tmp_path):
    pcb = fixture_board()
    ring = rectangle(1, 4) + rectangle(1, 4)[:1] + rectangle(6, 9) + rectangle(6, 9)[:1]
    pcb.zones.append(Zone(net=1, netName="return", layers=["F.Cu"],
                          polygons=[ZonePolygon(coordinates=rectangle(1, 9))],
                          filledPolygons=[FilledPolygon(layer="F.Cu", coordinates=ring)]))
    assert report(tmp_path, pcb)["lvs_opens"][0]["components"] == 2
