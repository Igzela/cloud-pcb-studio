"""Measure exported NPTH slot endpoints against the actual DSN keepout."""
import json
from pathlib import Path
import re
import subprocess
import sys
import warnings

from gerbonara.excellon import ExcellonFile
from gerbonara.graphic_objects import Line
from kiutils.board import Board
from kiutils.footprint import DrillDefinition, Footprint, Pad
from kiutils.items.common import Position
from shapely.geometry import Point, Polygon

from cloud_pcb.layout_route.dsn_ses_bridge import board_to_dsn
from contracts.schemas import NetClassRule


out = Path(sys.argv[1])
out.mkdir()
board = Board.create_new()
board.footprints.append(Footprint(
    entryName='Native offset slot control', layer='F.Cu',
    position=Position(X=13.1234, Y=16.4567, angle=90), properties={'Reference': 'MH1'},
    pads=[Pad(number='1', type='np_thru_hole', shape='oval', layers=['*.Cu', '*.Mask'],
              position=Position(X=1, Y=2, angle=30), size=Position(X=3, Y=1.2),
              drill=DrillDefinition(oval=True, diameter=3, width=1.2,
                                    offset=Position(X=.3, Y=-.1)))],
))
saved = out / 'offset-slot.kicad_pcb'
board.to_file(str(saved))
subprocess.run(['kicad-cli', 'pcb', 'export', 'drill', '--excellon-separate-th',
                '--excellon-oval-format', 'route', '--output', str(out) + '/', str(saved)],
               check=True, capture_output=True)
pth = out / 'offset-slot-NPTH.drl'
with warnings.catch_warnings():
    warnings.filterwarnings('ignore', message='.*G90 header statement found after end of header',
                            category=SyntaxWarning)
    slot, = ExcellonFile.open(pth).objects
if not isinstance(slot, Line):
    raise ValueError('expected one native slot line')
endpoints = sorted([(slot.x1, slot.y1), (slot.x2, slot.y2)])
dsn = board_to_dsn(Board.from_file(str(saved)), out / 'offset-slot.dsn',
                   {'DEFAULT': NetClassRule('DEFAULT', .2, .15, .3, .55, .5)}, {},
                   protect_mechanical_holes=True)
guards = {}
for layer, coordinates in re.findall(r'\(keepout "" \(polygon (\S+) 0 ([^()]+)\)\)', dsn.read_text()):
    values = [int(value) / 1000 for value in coordinates.split()]
    guard = Polygon(zip(values[::2], values[1::2]))
    disks = [Point(endpoint) for endpoint in endpoints]
    if not all(guard.contains(point) for point in disks):
        raise ValueError(f'{layer}: native slot escapes DSN guard')
    smallest_clearance = min(guard.boundary.distance(point) for point in disks) - slot.aperture.diameter / 2
    guards[layer] = round(smallest_clearance, 6)
if set(guards) != {'F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu'} or min(guards.values()) < .5:
    raise ValueError(f'insufficient native slot protection: {guards}')
print(json.dumps(dict(native_slot_endpoints_xy_mm=endpoints, native_slot_diameter_mm=slot.aperture.diameter,
                      dsn_minimum_slot_clearance_mm=guards), indent=2))
