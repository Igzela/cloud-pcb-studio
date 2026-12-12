"""Test the supplier's nine nominal signal lands on the board-edge diagnostic."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

from kiutils.board import Board
from kiutils.utils.sexpr import parse_sexp
from cloud_pcb.general_solver.direct_repair import _board_obstacles
from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.gerber_drc import _gerber_layer_union, audit_general_board

root = Path(sys.argv[1])
source = Path(sys.argv[2])
left = root / 'outline-extension.kicad_pcb'
right = root / 'supplier-signal-width.kicad_pcb'
report = json.loads((source / 'blind_run_report.json').read_text())
spec = json.loads((source / 'effective_spec.json').read_text())
spec['board_outline_mm']['width'] = 51.85
for xy in spec['board_outline_mm']['vertices_mm']:
    if xy[0] == 51.5:
        xy[0] = 51.85


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def children(tree, tag):
    return [row for row in tree if isinstance(row, list) and row and row[0] == tag]


def connector(tree):
    matches = [node for node in children(tree, 'footprint')
               if ['property', 'Reference', 'USB1'] in children(node, 'property')]
    check(len(matches) == 1, 'expected exactly one nominal USB connector')
    return matches[0]


text = left.read_text()
pattern = r'(\(pad "[1-9]" smd rect \(at -?\d 5\.15 270\) \(size )0\.5( 1\.8\))'
patched, replaced = re.subn(pattern, r'\g<1>0.7\g<2>', text)
check(replaced == 9, 'wrong number of edited signal pads')
old, new = parse_sexp(text), parse_sexp(patched)
for pad in children(connector(new), 'pad'):
    if pad[1] in '123456789' and pad[2] == 'smd':
        size, = children(pad, 'size')
        check(size == ['size', .7, 1.8], 'unexpected nominal signal dimensions')
        size[1] = .5
check(old == new, 'changes extend outside the nine specified pad widths')
right.write_text(patched)

def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def measure(board):
    pcb = Board.from_file(str(board))
    usb, = [fp for fp in pcb.footprints if fp.properties.get('Reference') == 'USB1']
    _, foreign = _board_obstacles(pcb, report['keepouts'])
    rows = {}
    for pad in usb.pads:
        if pad.type != 'smd':
            continue
        shape = _pad_world_polygon_kicad(usb, pad)
        nearby = min(((shape.distance(item.geometry) - item.extra_radius_mm, item.net or '(hole or keepout)')
                     for item in foreign['F.Cu'] if item.net != pad.net.name))
        rows[pad.number] = dict(net=pad.net.name, conservative_clearance_mm=round(nearby[0], 6),
                                opposing_net=nearby[1], pad_center_mm=list(shape.centroid.coords[0]))
    lvs = audit_general_board(pcb, spec, report['placed_positions'], report['keepouts'])
    return dict(sha256=digest(board), lvs_opens=lvs['lvs_opens'], lvs_shorts=lvs['lvs_shorts'],
                nearby_foreign_geometry=rows, differential=measure_differential_paths(pcb,spec))


previous, candidate = (measure(board) for board in (left, right))
check(previous['differential'] == candidate['differential'], 'end-to-end paths changed')
cam = {}
for board in (left, right):
    base = board.stem
    path = root / base
    subprocess.run(['kicad-cli', 'pcb', 'export', 'gerbers', '--layers',
                    'F.Cu,In1.Cu,In2.Cu,B.Cu,F.Mask,F.Paste,Edge.Cuts',
                    '-o', str(path) + '/', str(board)], check=True, capture_output=True)
    cam[base] = path

layers = {}
for layer in ('F_Cu.gtl', 'In1_Cu.g1', 'In2_Cu.g2', 'B_Cu.gbl', 'F_Mask.gts', 'F_Paste.gtp'):
    before, after = [_gerber_layer_union(cam[name] / f'{name}-{layer}')[0]
                     for name in (left.stem, right.stem)]
    layers[layer] = dict(added_mm2=round(after.difference(before).area, 6),
                         removed_mm2=round(before.difference(after).area, 6))
print(json.dumps(dict(control=previous, candidate=candidate, native_artwork=layers), indent=2))
