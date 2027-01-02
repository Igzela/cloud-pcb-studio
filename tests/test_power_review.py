from pathlib import Path
import shutil

import pytest
import yaml

from scripts.kicad_audit import drc
from scripts.power_review import compile_rules

TEMPLATE = Path(__file__).resolve().parents[1] / 'contracts/power-review.example.yaml'


def example():
    data = yaml.safe_load(TEMPLATE.read_text())
    data['environment'] = dict(working_voltage_v=1, impulse_voltage_v=2, altitude_m=0,
                               pollution_degree='synthetic', overvoltage_category='synthetic',
                               material_group='synthetic', insulation='synthetic', evidence='unit test')
    for domain in data['domains'].values():
        domain.update(minimum_width_mm=.5, edge_mm=.4)
    data['boundaries'][0].update(outer_mm=1, inner_mm=.5, creepage_mm=1)
    return data


def test_no_implicit_limits():
    with pytest.raises(ValueError):
        compile_rules(yaml.safe_load(TEMPLATE.read_text()))
    data = example()
    assert compile_rules(data).count('(rule ') == 8
    data['boundaries'] = []
    with pytest.raises(ValueError):
        compile_rules(data)


@pytest.mark.parametrize('change', [
    dict(nets=['DEMO_SENSE']), dict(nets=["a' || B"]), dict(nets=[]),
    dict(surface_only='false'), dict(edge_mm=float('nan')), dict(minimum_width_mm=0),
])
def test_bad_domain(change):
    data = example()
    data['domains']['primary'].update(change)
    with pytest.raises(ValueError):
        compile_rules(data)


@pytest.mark.skipif(not shutil.which("kicad-cli"), reason="requires KiCad")
def test_live_rules(tmp_path):
    board = tmp_path / 'control.kicad_pcb'
    board.write_text('''(kicad_pcb (version 20240108) (generator "test")
      (general (thickness 1))
      (layers (0 "F.Cu" signal) (1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu" signal))
      (gr_rect (start 0 0) (end 12 12) (stroke (width 0.1) (type default)) (fill none) (layer "Edge.Cuts"))
      (setup (pad_to_mask_clearance 0)) (net 0 "") (net 1 "DEMO_SOURCE") (net 2 "DEMO_SENSE")
      (segment (start 3 3) (end 8 3) (width 0.3) (layer "In1.Cu") (net 1))
      (segment (start 3 4) (end 8 4) (width 0.3) (layer "F.Cu") (net 1))
      (segment (start 3 5) (end 8 5) (width 0.3) (layer "F.Cu") (net 2)))''')
    board.with_suffix('.kicad_pro').write_text('{}')
    board.with_suffix('.kicad_dru').write_text(compile_rules(example()))
    result, code = drc(board)
    assert code == 5
    desc = str(result['violations'])
    for name in ('primary_surface', 'primary_width', 'pair_0_outer', 'pair_0_surface'):
        assert name in desc, desc
    assert not board.with_suffix(".kicad_prl").exists()
