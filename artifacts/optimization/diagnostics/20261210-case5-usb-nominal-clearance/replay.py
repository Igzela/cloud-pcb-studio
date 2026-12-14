"""Remove the USB pad-bypassed compensation and remeasure the nominal-pad control."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from kiutils.board import Board
from kiutils.utils.sexpr import parse_sexp
from shapely.geometry import LineString

from cloud_pcb.general_solver.direct_repair import _board_obstacles
from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.trace_widths import MINIMUM_TRACK_WIDTH_MM, audit_trace_width_file


expected = {
    'fb36cc5b-94f8-4019-a133-7a250679c8fe': ((46.3192, 10.5), (46.3192, 10.95)),
    'b8eb872a-b98b-4553-8321-1d8d5152ec5b': ((46.3192, 10.95), (45.9142, 10.95)),
    '3793b561-24b0-4e2e-a5dd-3bd731a04a05': ((45.9142, 10.95), (45.9142, 10.5)),
}
replacement_id = 'b8eb872a-b98b-4553-8321-1d8d5152ec5b'
shortcut = '  (segment (start 46.3192 10.5) (end 45.9142 10.5) (width 0.28) (layer "F.Cu") (net 14) (tstamp ' + replacement_id + '))'


def check(ok, cause):
    if not ok:
        raise ValueError(cause)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def field(node, tag):
    result, = [entry[1:] for entry in node if isinstance(entry, list) and entry and entry[0] == tag]
    return result


def write_pair(source, output):
    check(sha(source) == 'f6128ec4a57fcb3f88acaeb3970c66d0529ed581c6ae9577406e9f49719f18e0',
          'source board changed')
    source_text = source.read_text()
    lines = source_text.splitlines(keepends=True)
    edited = set()
    for index, line in enumerate(lines):
        match = re.search(r'\(tstamp ([a-f0-9-]+)\)', line)
        if not match or match[1] not in expected:
            continue
        key = match[1]
        segment = parse_sexp(line)
        check(segment[0] == 'segment' and tuple(field(segment, 'start')) == expected[key][0]
              and tuple(field(segment, 'end')) == expected[key][1]
              and field(segment, 'layer') == ['F.Cu'] and field(segment, 'net') == [14]
              and field(segment, 'width') == [.28], 'unexpected nominal pad segment')
        edited.add(key)
        lines[index] = shortcut + '\n' if key == replacement_id else ''
    check(edited == set(expected), 'not all three compensation tracks found')
    output.write_text(''.join(lines))


def inspect(path, spec, report):
    board = Board.from_file(str(path))
    usb, = [fp for fp in board.footprints if fp.properties.get('Reference') == 'USB1']
    box8, = [_pad_world_polygon_kicad(usb, pad) for pad in usb.pads if pad.number == '8']
    box2, = [_pad_world_polygon_kicad(usb, pad) for pad in usb.pads if pad.number == '2']
    check(box2.covers(LineString([(46.3192, 10.5), (45.9142, 10.5)])), 'replacement does not lie in existing same-net copper')
    _, obstacles = _board_obstacles(board, report['keepouts'])
    opposing = [(box8.distance(item.geometry) - item.extra_radius_mm, item.net)
                for item in obstacles['F.Cu'] if item.net not in (None, '/U3SRX_N')]
    nearest = min(opposing)
    lvs = audit_general_board(board, spec, report['placed_positions'], report['keepouts'])
    paths = measure_differential_paths(board, spec)['pairs']
    widths = audit_trace_width_file(path, MINIMUM_TRACK_WIDTH_MM)
    return board, dict(board_sha256=sha(path), interfering_net=nearest[1], nearest_foreign_clearance_mm=round(nearest[0], 6),
                       opens=lvs['lvs_opens'], shorts=lvs['lvs_shorts'], via_in_pad=lvs['via_in_pad_violations'],
                       difference_paths=paths, trace_widths=widths)


directory = Path(sys.argv[1])
source, candidate = (directory / f'{name}.kicad_pcb' for name in ('supplier-signal-width', 'supplier-pad-clearance'))
write_pair(source, candidate)
spec, report = (read(directory/'source'/name) for name in ('effective_spec.json', 'blind_run_report.json'))
dimensions = spec['board_outline_mm']
dimensions['width'] = 51.85
for vertex in dimensions['vertices_mm']:
    if vertex[0] == 51.5:
        vertex[0] = 51.85
old, previous = inspect(source, spec, report)
new, modified = inspect(candidate, spec, report)
check(not any(modified[key] for key in ('opens','shorts','via_in_pad')), 'LVS/connectivity failed after removing bypass')
check(previous['nearest_foreign_clearance_mm'] == .06 and modified['nearest_foreign_clearance_mm'] >= .125,
      'nominal pad clearance was not restored')
compare = compare_reference_pours(old, new, 'GND')
check(compare['status'] == 'MEASURED' and all(entry['added_area_mm2']==entry['removed_area_mm2']==0.
                                              for entry in compare['layers'].values()), 'saved reference copper changed')
print(json.dumps(dict(control=previous, candidate=modified, reference_pours=compare), indent=2))
