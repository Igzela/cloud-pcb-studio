from kiutils.board import Board
from kiutils.items.common import Net, Position
from kiutils.items.zones import FilledPolygon, Zone

from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from scripts.optimize_pcb import round_reference_pours


def rectangle(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def zone(layer, *polygons, net=1, name='GND'):
    return Zone(
        net=net, netName=name, layers=[layer],
        filledPolygons=[
            FilledPolygon(layer=layer, coordinates=[Position(X=x, Y=y) for x, y in points])
            for points in polygons
        ],
    )


def board(*zones):
    return Board(nets=[Net(number=1, name='GND'), Net(number=2, name='VCC')], zones=list(zones))


def test_equal_area_can_hide_a_local_loss():
    before = board(zone('F.Cu', rectangle(0, 0, 4, 4)))
    after = board(zone('F.Cu', rectangle(1, 0, 5, 4)))
    result = compare_reference_pours(before, after, 'GND')
    assert result['status'] == 'MEASURED'
    front = result['layers']['F.Cu']
    assert front['change_mm2'] == 0
    assert front['added_area_mm2'] == front['removed_area_mm2'] == 4
    assert front['largest_removed_regions'] == [{'area_mm2': 4, 'bounds_xyxy_mm': [0, 0, 1, 4]}]


def test_same_net_overlap_is_unioned_and_other_nets_are_excluded():
    primary = rectangle(0, 0, 2, 2)
    before = board(zone('In1.Cu', primary))
    after = board(zone('In1.Cu', primary, rectangle(1, 0, 3, 2)),
                  zone('In1.Cu', rectangle(10, 0, 12, 2), net=2, name='VCC'))
    layer = compare_reference_pours(before, after, 'GND')['layers']['In1.Cu']
    assert layer['baseline_area_mm2'] == 4
    assert layer['candidate_area_mm2'] == 6
    assert layer['added_area_mm2'] == 2


def test_unfilled_or_invalid_geometry_is_unknown():
    before = board(zone('In1.Cu', rectangle(0, 0, 4, 4)), zone('F.Cu', rectangle(0, 0, 4, 4)))
    outside = [(0, 0), (4, 4), (0, 4), (4, 0)]
    after = board(zone('In1.Cu'), zone('F.Cu', outside))
    report = compare_reference_pours(before, after, 'GND')
    assert report['status'] == 'UNKNOWN'
    assert all(content['status'] == 'UNKNOWN' for content in report['layers'].values())
    assert 'Invalid filled polygon 0' in report['layers']['F.Cu']['issues'][0]
    assert 'Self-intersection[2 2]' in report['layers']['F.Cu']['issues'][0]


def test_selecting_a_layer_preserves_measurements_of_otherwise_partial_boards():
    piece = rectangle(0, 0, 4, 4)
    before = board(zone('F.Cu', piece), zone('In1.Cu', piece))
    after = board(zone('F.Cu', piece))
    assert compare_reference_pours(before, after, 'GND')['status'] == 'UNKNOWN'
    selected = compare_reference_pours(before, after, 'GND', layers=['F.Cu'])
    assert selected['status'] == 'MEASURED' and list(selected['layers']) == ['F.Cu']


def test_round_compares_the_baselines_saved_ground_domain(tmp_path):
    paths = [tmp_path / name for name in ('before.kicad_pcb', 'after.kicad_pcb')]
    for path, right in zip(paths, (3, 4), strict=True):
        pcb = Board(version='20240108', generator='pcbnew', nets=[Net(number=1, name='PGND')],
                    zones=[zone('F.Cu', rectangle(0, 0, right, 2), name='PGND')])
        pcb.to_file(str(path))
    report = round_reference_pours(*paths)
    assert report['status'] == 'MEASURED' and report['net'] == 'PGND'
    assert report['layers']['F.Cu']['added_area_mm2'] == 2
    assert round_reference_pours(paths[0], tmp_path / 'missing.kicad_pcb')['status'] == 'UNKNOWN'


def test_split_and_merge_can_hide_behind_equal_area_and_region_counts():
    before = board(zone('In1.Cu', rectangle(0, 0, 5, 2), rectangle(7, 0, 9, 2)))
    after = board(zone('In1.Cu', rectangle(0, 0, 1, 2), rectangle(3, 0, 9, 2)))
    layer = compare_reference_pours(before, after, 'GND')['layers']['In1.Cu']
    assert layer['change_mm2'] == 0
    assert layer['fill_topology'] == {
        'new_regions': [], 'disappeared_regions': [],
        'baseline_regions': 2, 'candidate_regions': 2, 'merged_regions': 1,
        'splits': [{'baseline_bounds_xyxy_mm': [0, 0, 5, 2], 'candidate_regions': 2,
                    'smallest_region_bounds_xyxy_mm': [0, 0, 1, 2], 'smallest_region_area_mm2': 2}],
    }


def test_shared_cuts_are_unioned_and_boundary_contact_is_not_a_split():
    before = board(zone('F.Cu', rectangle(0, 0, 4, 2)))
    after = board(zone('F.Cu', rectangle(0, 0, 1, 2), rectangle(1, 0, 2, 2),
                       rectangle(4, 0, 5, 2), rectangle(4, 2, 6, 3)))
    layer = compare_reference_pours(before, after, 'GND')['layers']['F.Cu']
    assert layer['fill_topology'] == {
        'new_regions': [{'area_mm2': 4, 'bounds_xyxy_mm': [4, 0, 6, 3]}],
        'disappeared_regions': [],
        'baseline_regions': 1, 'candidate_regions': 2, 'merged_regions': 0, 'splits': [],
    }


def test_whole_region_replacement_even_when_area_and_counts_match():
    before = board(zone('F.Cu', rectangle(0, 0, 1, 1), rectangle(3, 0, 4, 1)))
    after = board(zone('F.Cu', rectangle(1, 0, 2, 1), rectangle(3.99999, 0, 4.99999, 1)))
    layer = compare_reference_pours(before, after, 'GND')['layers']['F.Cu']
    assert layer['change_mm2'] == 0
    topology = layer['fill_topology']
    assert topology['disappeared_regions'] == [{'area_mm2': 1, 'bounds_xyxy_mm': [0, 0, 1, 1]}]
    assert topology['new_regions'] == [{'area_mm2': 1, 'bounds_xyxy_mm': [1, 0, 2, 1]}]


def test_contact_screen_finds_split_child_without_same_net_contact():
    from kiutils.items.brditems import Segment, Via

    before = board(zone('F.Cu', rectangle(0, 0, 5, 1)))
    after = board(zone('F.Cu', rectangle(0, 0, 1, 1), rectangle(2, 0, 3, 1), rectangle(4, 0, 5, 1)))
    for pcb in (before, after):
        pcb.traceItems = [
            Via(position=Position(X=.5, Y=.5), net=1, layers=['F.Cu', 'B.Cu'], size=.5, drill=.2),
            Segment(start=Position(X=2, Y=1.1), end=Position(X=3, Y=1.1), width=.2, layer='F.Cu', net=1),
            Segment(start=Position(X=4, Y=.5), end=Position(X=5, Y=.5), width=.2, layer='F.Cu', net=2),
            Segment(start=Position(X=4, Y=.5), end=Position(X=5, Y=.5), width=.2, layer='B.Cu', net=1),
        ]
    screen = compare_reference_pours(before, after, 'GND')['layers']['F.Cu']['contact_screen']
    assert screen['baseline']['isolated_regions'] == []
    assert screen['candidate']['isolated_regions'] == [
        {'area_mm2': 1, 'bounds_xyxy_mm': [4, 0, 5, 1]}]
    assert len(after.zones[0].filledPolygons) == 3


def test_nearby_fill_and_unsupported_objects_do_not_prove_isolation():
    pcb = board(zone('F.Cu', rectangle(0, 0, 1, 1), rectangle(1.0005, 0, 2, 1)))
    other = board(zone('F.Cu', rectangle(0, 0, 1, 1)))
    other.traceItems.append(object())
    layer = compare_reference_pours(pcb, other, 'GND')['layers']['F.Cu']
    assert layer['status'] == 'MEASURED'
    assert layer['contact_screen']['baseline']['isolated_regions'] == []
    assert layer['contact_screen']['candidate']['status'] == 'UNKNOWN'


def test_contact_screen_includes_pad_and_rejects_unknown_route_net():
    from kiutils.footprint import Footprint, Pad
    from kiutils.items.brditems import Segment

    pcb = board(zone('F.Cu', rectangle(0, 0, 2, 2)))
    pcb.footprints.append(Footprint(position=Position(X=1, Y=1), properties={'Reference': 'J1'},
        pads=[Pad(number='1', type='smd', shape='rect', size=Position(X=1, Y=1),
                  position=Position(X=0, Y=0), layers=['F.Cu'], net=pcb.nets[0])]))
    other = board(zone('F.Cu', rectangle(0, 0, 2, 2)))
    other.traceItems.append(Segment(net=99, width=.2, layer='F.Cu'))
    screen = compare_reference_pours(pcb, other, 'GND')['layers']['F.Cu']['contact_screen']
    assert screen['baseline']['isolated_regions'] == []
    assert screen['candidate']['status'] == 'UNKNOWN'


def test_native_fractured_fill_preserves_void_and_works_in_both_directions():
    # A native outline visits a hole by traversing one horizontal edge twice.
    outline = [(0, 0), (8, 0), (8, 6), (0, 6), (0, 2),
               (2, 2), (2, 4), (6, 4), (6, 2), (2, 2), (0, 2)]
    full = board(zone('In1.Cu', rectangle(0, 0, 8, 6)))
    for walk in (outline, list(reversed(outline)), outline[6:] + outline[:6]):
        candidate = board(zone('In1.Cu', walk))
        layer = compare_reference_pours(full, candidate, 'GND')['layers']['In1.Cu']
        assert layer['status'] == 'MEASURED'
        assert layer['candidate_area_mm2'] == 40
        assert layer['largest_removed_regions'] == [{'area_mm2': 8, 'bounds_xyxy_mm': [2, 2, 6, 4]}]


def test_fracture_detection_rejects_ambiguous_walks():
    shell = [(0, 0), (8, 0), (8, 6), (0, 6), (0, 2)]
    for excursion in (
        [(2, 2)],  # stray spike without an interior
        [(2, 2), (6, 2), (6, 4), (2, 4), (2, 2)],  # same winding
        [(2, 2), (2, 4), (9, 4), (9, 2), (2, 2)],  # crosses shell
        [(2, 2), (2, 4), (6, 4), (6, 2), (2, 2.000001)],  # inexact return
        [(6, 2), (4, 1), (4, 3), (6, 2)],  # bridge crosses its own hole
    ):
        invalid = board(zone('In1.Cu', shell + excursion + [(0, 2)]))
        assert compare_reference_pours(invalid, invalid, 'GND')['status'] == 'UNKNOWN'


def test_chained_bridges_keep_both_holes_and_do_not_change_solver_input():
    from cloud_pcb.verify_gate.reference_pours import _collect_fills

    outline = [(0, 0), (10, 0), (10, 6), (0, 6), (0, 2),
               (2, 2), (2, 4), (4, 4), (4, 3),
               (6, 3), (6, 4), (8, 4), (8, 2), (6, 2), (6, 3),
               (4, 3), (4, 2), (2, 2), (0, 2)]
    candidate = board(zone('In2.Cu', outline))
    full = board(zone('In2.Cu', rectangle(0, 0, 10, 6)))
    result = compare_reference_pours(full, candidate, 'GND')['layers']['In2.Cu']
    assert result['removed_area_mm2'] == 8
    assert len(result['largest_removed_regions']) == 2
    assert _collect_fills(candidate, 'GND')[1]['In2.Cu']


def outlined(layer, outer, *holes, net=1, name='GND', priority=None):
    from kiutils.items.zones import ZonePolygon
    z = zone(layer, rectangle(0, 0, 1, 1), net=net, name=name)
    z.priority = priority
    z.polygons = [ZonePolygon(coordinates=[Position(X=x, Y=y) for x, y in pts])
                  for pts in (outer, *holes)]
    return z


def test_distinct_saved_fills_can_still_have_competing_zone_outlines():
    ground = outlined('In2.Cu', rectangle(0, 0, 10, 10))
    power = outlined('In2.Cu', rectangle(3, 3, 6, 5), net=2, name='VCC', priority=0)
    power.filledPolygons = []
    tied = board(ground, power)
    explicit = board(ground, outlined('In2.Cu', rectangle(3, 3, 6, 5), net=2, name='VCC', priority=1))
    report = compare_reference_pours(tied, explicit, 'GND')
    layer = report['layers']['In2.Cu']
    assert layer['change_mm2'] == 0 and layer['baseline_area_mm2'] == 1
    screen = layer['refill_priority']
    assert screen['baseline']['status'] == 'TIED'
    assert screen['baseline']['ties'] == [dict(other_net='VCC', priority=0, overlap_mm2=6,
                                              bounds_xyxy_mm=[3, 3, 6, 5])]
    assert screen['candidate']['status'] == 'NO_TIES'


def test_refill_screen_respects_holes_touching_same_net_and_other_layers():
    outer = rectangle(0, 0, 10, 10)
    pcb = board(outlined('In2.Cu', outer, rectangle(2, 2, 7, 7)),
                outlined('In2.Cu', rectangle(3, 3, 6, 5), net=2, name='VCC'),
                outlined('In2.Cu', rectangle(10, 0, 12, 1), net=2, name='VCC'),
                outlined('In1.Cu', outer, net=2, name='VCC'),
                outlined('In2.Cu', rectangle(0, 0, 1, 1)))
    layer = compare_reference_pours(pcb, pcb, 'GND')['layers']['In2.Cu']
    assert layer['refill_priority']['baseline']['status'] == 'NO_TIES'


def test_refill_screen_keeps_unreadable_outline_separate_from_saved_geometry():
    outer = rectangle(0, 0, 10, 10)
    malformed = outlined('In2.Cu', outer, rectangle(12, 0, 13, 2), net=2, name='VCC')
    before = board(outlined('In2.Cu', outer), malformed)
    after = board(zone('In2.Cu', outer))
    layer = compare_reference_pours(before, after, 'GND')['layers']['In2.Cu']
    assert layer['status'] == 'MEASURED'
    assert all(item['status'] == 'UNKNOWN' for item in layer['refill_priority'].values())


def test_refill_screen_keeps_tie_evidence_if_another_outline_is_unknown():
    outer = rectangle(0, 0, 8, 8)
    pcb = board(outlined('F.Cu', outer), outlined('F.Cu', outer, net=2, name='VCC'),
                zone('F.Cu', outer, net=2, name='VCC'))
    layer = compare_reference_pours(pcb, pcb, 'GND')['layers']['F.Cu']
    screen = layer['refill_priority']['candidate']
    assert screen['status'] == 'UNKNOWN' and screen['issues']
    assert screen['ties'][0]['overlap_mm2'] == 64
