"""Apply compatible shared-edge joins to a separate candidate file."""
from collections import defaultdict
import json
from pathlib import Path
import sys
from kiutils.board import Board
from kiutils.items.common import Position
from shapely.geometry import Polygon
from shapely.ops import unary_union
from seams import screen


def shape(fill):
    return Polygon([(p.X,p.Y) for p in fill.coordinates])


def merge(source, destination):
    if destination.exists():
        raise FileExistsError(destination)
    board = Board.from_file(str(source))
    groups = defaultdict(list)
    rows = screen(source)['candidates']
    for row in rows:
        groups[row['zone'],row['layer']].append(row)
    accepted = 0
    for (index, layer), candidates in groups.items():
        zone = board.zones[index]
        fills = [f for f in zone.filledPolygons if f.layer == layer]
        removed = set()
        for row in sorted(candidates, key=lambda c: -c['edge_mm']):
            part = fills[row['source']]
            other = fills[row['neighbor']]
            merged = shape(part).union(shape(other))
            if merged.geom_type != 'Polygon' or not merged.is_valid or merged.interiors:
                continue
            other.coordinates = [Position(X=x,Y=y) for x,y in merged.exterior.coords]
            removed.add(id(part))
            accepted += 1
        zone.filledPolygons = [f for f in zone.filledPolygons if id(f) not in removed]
    board.to_file(str(destination))
    original = Board.from_file(str(source))
    saved = Board.from_file(str(destination))
    for index, layer in groups:
        a,b = [unary_union([shape(f) for f in pcb.zones[index].filledPolygons if f.layer==layer])
               for pcb in (original,saved)]
        if not a.equals(b):
            raise ValueError(f'Saved copper changed in zone {index}, layer {layer}')
    print(json.dumps(dict(screened=len(rows), accepted=accepted, zone_layers=len(groups))))


if __name__ == '__main__':
    merge(*map(Path,sys.argv[1:]))
