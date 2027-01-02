import math
import shutil

import pytest

from scripts.kicad_audit import compare, delta, drc, metrics, partitions


def write(path, text):
    path.write_text(text, encoding='utf-8')
    return path


def test_partitions(tmp_path):
    a = '<node ref="X" pin="1"/>'
    b = '<node ref="Y" pin="2"/>'
    c = '<node ref="Y" pin="3"/>'

    def netlist(name, groups):
        nets = ''.join(f'<net name="{name}{i}">{g}</net>' for i, g in enumerate(groups))
        return write(tmp_path / name, f'<export><nets>{nets}</nets></export>')

    original = netlist('old', [a+b, c])
    assert compare(original, netlist('new', [c, b+a]))['equivalent']
    for groups in ([a, b, c], [a+b+c], [a+b], [a+c, b]):
        assert not compare(original, netlist('other', groups))['equivalent']
    for groups in ([], [''], [a, a+b], ['<node pin="1"/>']):
        with pytest.raises(ValueError):
            partitions(netlist('bad', groups))


def test_saved_back_pad_and_inner_track(tmp_path):
    path = write(tmp_path / 'input', '''(kicad_pcb
        (net 1 "outer")
        (footprint "test" (layer "B.Cu")
          (pad "1" smd rect (layers "B.Cu" "B.Mask")))
        (segment (start 0 0) (end 3 4) (layer "In1.Cu") (net 1))
        (via))''')
    data = metrics(path, ['outer', 'unknown'])
    assert data['smd_pads'] == {'B.Cu': 1}
    assert data['unmatched_surface_nets'] == data['inner_track_violations'] == 1
    after = write(tmp_path / 'after', '''(kicad_pcb
        (arc (start 1 0) (mid -1 0) (end 0 1) (layer "F.Cu") (net "outer")))''')
    assert metrics(after, ['outer'])['unmatched_surface_nets'] == 0
    change = delta(path, after)
    assert change['vias'] == -1
    assert change['track_mm'] == pytest.approx({'In1.Cu': -5, 'F.Cu': 1.5*math.pi})


@pytest.mark.parametrize('text', [
    '(kicad_pcb)(kicad_pcb)', '(something)',
    '(kicad_pcb (arc (start 1 0) (mid 0 0) (end -1 0) (layer "F.Cu")))',
    '(kicad_pcb (footprint "test" (pad "1" smd rect (layers "F.Cu" "B.Cu"))))',
])
def test_bad_geometry(tmp_path, text):
    with pytest.raises(ValueError):
        metrics(write(tmp_path / 'input', text))


@pytest.mark.skipif(not shutil.which('kicad-cli'), reason='KiCad CLI unavailable')
def test_native_drc_preserves_input(tmp_path):
    path = write(tmp_path / 'test.kicad_pcb', '''(kicad_pcb (version 20240108)
        (generator "test") (general (thickness 1))
        (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
        (setup (pad_to_mask_clearance 0)) (net 0 ""))''')
    before = path.read_bytes()
    result, code = drc(path)
    assert path.read_bytes() == before
    assert code == 5
    assert any(v['type'] == 'invalid_outline' for v in result['violations'])


@pytest.mark.skipif(not shutil.which('kicad-cli'), reason='KiCad CLI unavailable')
def test_native_erc(tmp_path):
    from scripts.kicad_audit import erc
    path = write(tmp_path / 'blank.kicad_sch', '''(kicad_sch (version 20231120)
       (generator "test") (uuid 11111111-2222-3333-4444-555555555555)
       (paper "A4") (lib_symbols) (sheet_instances (path "/" (page "1"))))''')
    before = path.read_bytes()
    result, failed = erc(path)
    assert path.read_bytes() == before
    assert result['sheets'] and not failed


def test_static_polygon_is_not_zone_fill(tmp_path):
    path = write(tmp_path / 'test', '''(kicad_pcb (gr_poly (layer "B.Cu"))
        (gr_poly (layer "F.SilkS")) (zone (layer "B.Cu") (filled_polygon (layer "B.Cu"))))''')
    assert metrics(path)['static_polygons'] == {'B.Cu': 1}


def test_rendered_annotation_clearance():
    from scripts.kicad_audit import review_boxes
    a = dict(sheet='a', bounds_mm=[0, 0, 2, 1])
    b = dict(sheet='a', bounds_mm=[2.25, 0, 4, 1])
    assert review_boxes([a, b, dict(a, sheet='b')], .25)['conflicts'] == []
    assert review_boxes([a, b], .3)['conflicts'] == [[0, 1]]
    assert review_boxes([a, a], 0)['conflicts'] == [[0, 1]]
    with pytest.raises(ValueError):
        review_boxes([], 0)
