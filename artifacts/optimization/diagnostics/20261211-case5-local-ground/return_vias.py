"""Identify nearby through-via copper witnesses on the saved Case 5 layouts."""
import json
import re
import sys
from pathlib import Path
from math import dist
from kiutils.board import Board
from kiutils.items.brditems import Via
from shapely.geometry import Point
from native_copper import copper_artwork, SUFFIX


def inspect(board_path, cam):
    board = Board.from_file(str(board_path))
    nets = {net.number: net.name for net in board.nets}
    drill, = cam.glob('*-PTH.drl')
    text = drill.read_text()
    if 'METRIC' not in text or 'G90' not in text or 'Plated,1,4,PTH' not in text:
        raise ValueError('Unknown drill frame')
    diameters = dict(re.findall(r'^T(\d+)C([0-9.]+)$', text, re.M))
    holes = []
    for line in text.splitlines():
        if re.fullmatch(r'T\d+', line):
            tool = line[1:]
        if match := re.fullmatch(r'X(-?[0-9.]+)Y(-?[0-9.]+)', line):
            holes.append(((float(match[1]), -float(match[2])), float(diameters[tool])))
    ground = {layer: copper_artwork(cam, layer)[1]['GND'] for layer in SUFFIX}
    inner = ground['In1.Cu']
    if inner.geom_type != 'Polygon':
        raise ValueError('Expected one In1 ground component')
    witnesses = []
    for via in board.traceItems:
        if not isinstance(via, Via) or nets[via.net] != 'GND':
            continue
        center = via.position.X, via.position.Y
        matches = [xy for xy, dia in holes if dia == via.drill and dist(xy, center) <= .000708]
        if len(matches) != 1:
            raise ValueError(f'No unique native round drill for {center}')
        disk = Point(matches[0]).buffer(via.drill / 2 + .01, quad_segs=64)
        layers = [layer for layer, copper in ground.items() if copper.covers(disk)]
        if len(layers) == 4:
            witnesses.append(center)
    return {'in1_ground_components': 1, 'four_layer_ground_via_witnesses': len(witnesses),
            'nearest': [{'signal_center': target, 'gnd_center': min(witnesses, key=lambda xy: dist(xy,target)),
                         'center_distance_mm': min(dist(xy,target) for xy in witnesses)}
                        for target in [(40.9,10.7),(41.6,11.0)]]}


root = Path(sys.argv[1])
print(json.dumps({name: inspect(root / board, root / (name + '-gerber'))
                  for name, board in [('original','supplier-pad-clearance.kicad_pcb'),
                                     ('candidate','local.kicad_pcb')]}, indent=2))
