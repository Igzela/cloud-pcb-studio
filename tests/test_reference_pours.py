from kiutils.board import Board
from kiutils.items.common import Net, Position
from kiutils.items.zones import FilledPolygon, Zone

from cloud_pcb.general_solver.optimization import write_review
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
    assert all(content['baseline_status'] == 'MEASURED' and content['candidate_status'] == 'UNKNOWN'
               for content in report['layers'].values())
    assert 'Invalid filled polygon 0' in report['layers']['F.Cu']['issues'][0]
    assert 'Self-intersection[2 2]' in report['layers']['F.Cu']['issues'][0]


def test_candidate_geometry_is_classified_even_when_the_baseline_is_invalid():
    invalid = [(0, 0), (4, 4), (0, 4), (4, 0)]
    before = board(zone('F.Cu', invalid))
    after = board(zone('F.Cu', invalid))
    layer = compare_reference_pours(before, after, 'GND')['layers']['F.Cu']
    assert layer['status'] == layer['baseline_status'] == layer['candidate_status'] == 'UNKNOWN'
    assert [issue.split(':')[0] for issue in layer['issues']] == ['Baseline', 'Candidate']


def test_selecting_a_layer_preserves_measurements_of_otherwise_partial_boards():
    piece = rectangle(0, 0, 4, 4)
    before = board(zone('F.Cu', piece), zone('In1.Cu', piece))
    after = board(zone('F.Cu', piece))
    report = compare_reference_pours(before, after, 'GND')
    assert report['status'] == 'UNKNOWN'
    assert report['layers']['In1.Cu']['baseline_status'] == 'MEASURED'
    assert report['layers']['In1.Cu']['candidate_status'] == 'MISSING'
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
    missing = tmp_path / 'missing.kicad_pcb'
    report = round_reference_pours(paths[0], missing)
    assert report['status'] == 'UNKNOWN' and report['candidate_issues'] and not report['baseline_issues']
    report = round_reference_pours(missing, missing)
    assert report['status'] == 'UNKNOWN' and report['candidate_issues'] and report['baseline_issues']


def test_round_report_shows_compensated_loss_and_unknown_layers(tmp_path):
    original = rectangle(0, 0, 4, 4)
    invalid = [(0, 0), (4, 4), (0, 4), (4, 0)]
    before = board(zone('F.Cu', original), zone('In1.Cu', original), zone('B.Cu', original))
    after = board(zone('F.Cu', rectangle(1, 0, 5, 4)), zone('In1.Cu', original), zone('B.Cu', invalid))
    comparison = compare_reference_pours(before, after, 'GND')
    comparison['file'] = 'artifacts/optimization/runs/sample/case1/reference_pour_comparison.json'
    result = dict(status='complete', tasks=[], measurements={}, case_details={
        'case1': {'reference_pour_comparison': comparison},
        'legacy': {'reference_pour_comparison': {'status': 'MEASURED', 'file': 'old.json'}},
    })
    write_review(tmp_path, result)
    for path in (tmp_path / 'review.md', tmp_path / 'review.html'):
        contents = path.read_text()
        assert '+0.000000（新增 4.000000，移除 4.000000）' in contents
        assert '+0.000000（新增 0.000000，移除 0.000000）' in contents
        assert contents.count('UNKNOWN') == 3  # Comparison status, absent In2, invalid B.Cu.
        assert 'case1/reference_pour_comparison.json' in contents
        assert 'old.json' not in contents
