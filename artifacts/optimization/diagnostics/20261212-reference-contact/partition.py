"""A zero-area-change control for interpreting native isolated_copper warnings."""
from collections import Counter
from pathlib import Path
import json
import subprocess
import sys

from kiutils.board import Board
from kiutils.items.common import Position
from kiutils.items.zones import FilledPolygon
from shapely.geometry import Polygon, box
from shapely import get_parts
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.general_solver.run_blind import _plane_ground_net


def counts(path):
    report = path.with_suffix('.warnings.json')
    subprocess.run(['kicad-cli','pcb','drc','--severity-warning','--format','json',
                    '-o',str(report),str(path)],check=True,stdout=sys.stderr)
    rows = json.loads(report.read_text())['violations']
    return Counter(item['items'][0]['description'] for item in rows if item['type']=='isolated_copper')


def divide(pcb, net, layer):
    # Partition every original polygon once at a single shared x coordinate.
    for zone in pcb.zones:
        if zone.net != net.number or zone.keepoutSettings:
            continue
        result = []
        for fill in zone.filledPolygons:
            if fill.layer != layer:
                result.append(fill)
                continue
            poly = Polygon([(p.X,p.Y) for p in fill.coordinates])
            x,y,u,v = poly.bounds
            mid = round((x+u)/2,6)
            for window in [box(x-1,y-1,mid,v+1),box(mid,y-1,u+1,v+1)]:
                for part in get_parts(poly.intersection(window)):
                    if part.area>0:
                        assert not part.interiors
                        result.append(FilledPolygon(layer=layer,coordinates=[
                            Position(X=a,Y=b) for a,b in part.exterior.coords]))
        zone.filledPolygons = result


folder = Path(sys.argv[1])
source = folder/'result.kicad_pcb'
before = Board.from_file(str(source))
net = _plane_ground_net(before)
candidate = Board.from_file(str(source))
layer = 'F.Cu'
divide(candidate,net,layer)
target = folder/'partition.kicad_pcb'
candidate.to_file(str(target))
boards = {'result':source,'partition':target,'probe':folder/'probe.kicad_pcb',
          'weighted':folder/'weighted.kicad_pcb'}
summary = {}
for key,path in boards.items():
    board = Board.from_file(str(path))
    comparison = compare_reference_pours(before,board,net.name,[layer])
    summary[key] = dict(warnings=counts(path),layer=comparison['layers'][layer],
                        polygons=sum(f.layer==layer for z in board.zones if z.net==net.number
                                     for f in z.filledPolygons))
print(json.dumps(summary,indent=2,sort_keys=True))
