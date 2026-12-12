"""Optimistic planar screening on rectangular, straight-track boards. Never a route PASS."""
from collections import defaultdict
from itertools import combinations
import json
from pathlib import Path
import sys

from kiutils.board import Board
from kiutils.items.brditems import Segment, Via
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from planar import _pad_world_polygon_kicad, digest


def connected(outline, blocked, ends):
    free = outline.difference(blocked)
    regions = list(free.geoms) if hasattr(free, 'geoms') else [free]
    ids = [[i for i, region in enumerate(regions) if region.contains(p)] for p in ends]
    if any(not row for row in ids):
        return 'ENDPOINT_BLOCKED'
    return 'SAME_REGION' if set(ids[0]).intersection(ids[1]) else 'SEPARATED'


def geometry(path, probe, omit_tracks=(), omit_vias=()):
    if digest(path) != probe['source_sha256']:
        raise ValueError('Source mismatch')
    board = Board.from_file(str(path))
    net, layer = probe['net'], probe['layer']
    edges = [item for item in board.graphicItems if item.layer == 'Edge.Cuts']
    boundary = unary_union([LineString([(e.start.X,e.start.Y),(e.end.X,e.end.Y)]) for e in edges])
    outline = box(*boundary.bounds)
    if len(edges) != 4 or not outline.boundary.equals(boundary):
        raise ValueError('Require a rectangular outline')
    pads, routes, zones, ends = [], defaultdict(list), [], []
    names = {n.number:n.name for n in board.nets}
    for fp in board.footprints:
        for pad in fp.pads:
            if not {layer, '*.Cu'}.intersection(pad.layers):
                continue
            g = _pad_world_polygon_kicad(fp, pad)
            if pad.net and pad.net.name == net:
                ends.append(g.centroid)
            else:
                pads.append(g)
    if len(ends) != 2:
        raise ValueError('Require two endpoints')
    for t in board.traceItems:
        name = names[t.net]
        if name == net:
            continue
        if isinstance(t, Via):
            if layer in t.layers and name not in omit_vias:
                routes[name].append(Point(t.position.X,t.position.Y).buffer(t.size/2))
        elif isinstance(t, Segment):
            if t.layer == layer and name not in omit_tracks:
                routes[name].append(LineString([(t.start.X,t.start.Y),(t.end.X,t.end.Y)]).buffer(t.width/2))
        else:
            raise ValueError('Unsupported track')
    for z in board.zones:
        if z.netName != net:
            zones.extend(Polygon([(p.X,p.Y) for p in f.coordinates])
                         for f in z.filledPolygons if f.layer == layer)
    if any(not g.is_valid for g in zones):
        raise ValueError('Invalid zone')
    return outline, pads, routes, zones, ends


def measure(path, probe):
    outline, pads, routes, zones, ends = geometry(path, probe)
    results = {}
    for clearance in (0, .1, .2):
        radius = probe['width_mm']/2 + clearance
        def expanded(items):
            return unary_union([g.buffer(radius, quad_segs=32) for g in items])
        fixed = expanded(pads)
        copper = {name: expanded(items) for name,items in routes.items()}
        no_zones = unary_union([fixed, *copper.values()])
        row = dict(pads_only=connected(outline, fixed, ends),
                   without_zones=connected(outline, no_zones, ends),
                   all_saved=connected(outline, no_zones.union(expanded(zones)), ends))
        if row['pads_only'] == 'SAME_REGION' and row['without_zones'] != 'SAME_REGION':
            row['single_net_removals'] = {
                name: connected(outline, unary_union([fixed, *(g for k,g in copper.items() if k != name)]), ends)
                for name in sorted(copper)}
            if "SAME_REGION" not in row["single_net_removals"].values():
                pairs = list(combinations(sorted(copper), 2))
                row["tested_pairs"] = len(pairs)
                row["same_region_pairs"] = [pair for pair in pairs if connected(
                    outline, unary_union([fixed, *(g for k,g in copper.items() if k not in pair)]),
                    ends) == "SAME_REGION"]
        results[str(clearance)] = row
    return results


if __name__ == '__main__':
    data = json.loads(Path(__file__).with_name('planar.json').read_text())
    print(json.dumps(measure(Path(sys.argv[1]), data), indent=2))
