"""Screen simple shared-edge merges with a direct same-net through via."""
import json
from pathlib import Path
import sys

from kiutils.board import Board
from kiutils.items.brditems import Via
from shapely import STRtree
from shapely.geometry import Point, Polygon


def screen(path):
    board = Board.from_file(str(path))
    rows = []
    invalid = []
    for index, zone in enumerate(board.zones):
        if zone.keepoutSettings or not zone.net:
            continue
        vias = [Point(v.position.X, v.position.Y) for v in board.traceItems
                if isinstance(v, Via) and v.net == zone.net and set(v.layers) == {'F.Cu','B.Cu'}]
        if not vias:
            continue
        via_tree = STRtree(vias)
        for layer in sorted({fill.layer for fill in zone.filledPolygons}):
            parts = [Polygon([(p.X,p.Y) for p in fill.coordinates])
                     for fill in zone.filledPolygons if fill.layer == layer]
            if any(not p.is_valid or p.is_empty for p in parts):
                invalid.append([index, layer])
                continue
            tree = STRtree(parts)
            anchored = [len(via_tree.query(p, predicate='contains')) > 0 for p in parts]
            for i, part in enumerate(parts):
                if anchored[i]:
                    continue
                options = []
                for j in tree.query(part, predicate='touches'):
                    if not anchored[j]:
                        continue
                    contact = part.intersection(parts[j]).length
                    if contact <= 0:
                        continue
                    merged = part.union(parts[j])
                    if merged.geom_type == 'Polygon' and merged.is_valid and not merged.interiors:
                        options.append((contact, int(j)))
                if options:
                    length, target = max(options)
                    rows.append(dict(zone=index, layer=layer, net=zone.netName,
                                     source=i, neighbor=target, bounds=part.bounds,
                                     edge_mm=round(length, 9)))
    return dict(invalid_zone_layers=invalid, candidates=rows)


if __name__ == '__main__':
    print(json.dumps([screen(Path(path)) for path in sys.argv[1:]], indent=2))
