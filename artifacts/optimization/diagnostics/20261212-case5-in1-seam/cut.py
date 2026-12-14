"""Preserve saved fills outside the new USB trace and via clearance envelope."""
import json
from pathlib import Path
import sys
import uuid
from kiutils.board import Board
from kiutils.items.brditems import Via
from kiutils.items.common import Position
from kiutils.items.zones import FilledPolygon
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from cloud_pcb.general_solver.run_blind import _saved_ground_fill_rings
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths

root = Path(sys.argv[1])
source = root / 'supplier-pad-clearance.kicad_pcb'
original = Board.from_file(str(source))
board = Board.from_file(str(source))
strict = Board.from_file(str(root / 'candidate-refilled.kicad_pcb'))
spec = json.loads((root / 'effective_spec.json').read_text())
report = json.loads((root / 'blind_run_report.json').read_text())
target = '/U2D_N'


def net_id(pcb):
    number, = [net.number for net in pcb.nets if net.name == target]
    return number


number = net_id(board)
selected = net_id(strict)
board.traceItems = [item for item in board.traceItems if item.net != number]
layers = ['F.Cu','In1.Cu','In2.Cu','B.Cu']
guards = {layer: [] for layer in layers}
for item in strict.traceItems:
    if item.net != selected:
        continue
    item.net = number
    item.tstamp = str(uuid.uuid5(uuid.NAMESPACE_URL, f"local-detour/{len(board.traceItems)}"))
    board.traceItems.append(item)
    if isinstance(item, Via):
        center = Point(item.position.X, item.position.Y)
        for layer in layers:
            guards[layer].append(center.buffer(item.size / 2 + .201, quad_segs=32))
    elif item.layer == 'B.Cu' or any(
        (point.X, point.Y) in {(40.9,10.7),(41.6,11.0)} for point in (item.start, item.end)
    ):
        line = LineString([(p.X,p.Y) for p in (item.start,item.end)])
        guards[item.layer].append(line.buffer(item.width / 2 + .201, quad_segs=32))
if [len(guards[key]) for key in layers] != [4,2,2,4]:
    raise ValueError('Unexpected detour')
excluded = {layer: unary_union(shapes) for layer, shapes in guards.items()}
for zone in board.zones:
    if zone.netName != 'GND' or zone.keepoutSettings:
        continue
    result = []
    for fill in zone.filledPolygons:
        copper = Polygon([(point.X, point.Y) for point in fill.coordinates])
        keepout = excluded[fill.layer]
        if not copper.intersects(keepout):
            result.append(fill)
            continue
        retained = copper.difference(keepout)
        if retained.is_empty:
            continue
        for ring in _saved_ground_fill_rings(retained):
            result.append(FilledPolygon(layer=fill.layer, coordinates=[Position(X=x,Y=y) for x,y in ring]))
    zone.filledPolygons = result
# Remove only the two measured isolated fragments in the native top copper.
from shapely.geometry import box
windows = [box(42.0314,10.8688,42.2177,10.9738), box(41.5904,11.4346,41.7194,11.8761)]
removed = []
for zone in board.zones:
    if zone.netName != "GND" or zone.keepoutSettings:
        continue
    retained = []
    for fill in zone.filledPolygons:
        shape = Polygon([(point.X,point.Y) for point in fill.coordinates])
        if fill.layer == "F.Cu" and any(window.covers(shape) for window in windows):
            removed.append(shape)
        else:
            retained.append(fill)
    zone.filledPolygons = retained
if abs(unary_union(removed).area - .033269395) > .000001:
    raise ValueError(f"Unexpected removed area {unary_union(removed).area}")
# Join the split fragment only where the exact planar union is a simple ring.
zone, = [z for z in board.zones if z.netName == 'GND' and 'In1.Cu' in z.layers and z.filledPolygons]
pieces = [(f, Polygon([(p.X,p.Y) for p in f.coordinates]))
          for f in zone.filledPolygons if f.layer == 'In1.Cu']
fragment, = [(f,g) for f,g in pieces if g.bounds == (40.5916,11.0289,41.5683,18.5)]
options = []
for fill, shape in pieces:
    if shape.touches(fragment[1]):
        merged = shape.union(fragment[1])
        if merged.geom_type == 'Polygon' and merged.is_valid and not merged.interiors:
            options.append((fill,merged))
neighbor, merged = options[0]
if len(options) != 1:
    raise ValueError("Expected one simple-ring neighbor")
neighbor.coordinates = [Position(X=x,Y=y) for x,y in merged.exterior.coords]
zone.filledPolygons.remove(fragment[0])
path = root / 'local.kicad_pcb'
board.to_file(str(path))
saved = Board.from_file(str(path))
audit = audit_general_board(saved, spec, report['placed_positions'], report['keepouts'])
diff = compare_reference_pours(original, saved, 'GND', layers)
pairs = measure_differential_paths(saved, spec)
print(json.dumps(dict(lvs={key: audit[key] for key in ('lvs_opens','lvs_shorts','via_in_pad_violations')},
                      reference=diff, differential=pairs), indent=2))
