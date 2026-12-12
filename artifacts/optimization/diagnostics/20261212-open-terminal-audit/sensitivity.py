"""Separate track and via contributions for every successful relaxed pair."""
import json
from pathlib import Path
import sys

from free_space import geometry, connected, unary_union


def sweep(path, probe, pair):
    results = {}
    for scenario, omit_tracks, omit_vias in (
        ('tracks_only', pair, ()), ('vias_only', (), pair), ('both', pair, pair)
    ):
        outline, pads, routes, zones, ends = geometry(path, probe, omit_tracks, omit_vias)
        obstacles = pads + [shape for pieces in routes.values() for shape in pieces]
        results[scenario] = {}
        for clearance_um in (100, 105, 110, 120, 125, 150, 175, 200):
            radius = probe['width_mm']/2 + clearance_um/1000
            blocked = unary_union([shape.buffer(radius, quad_segs=32) for shape in obstacles])
            results[scenario][clearance_um] = connected(outline, blocked, ends)
    return dict(pair=pair, by_removed_features=results)


if __name__ == '__main__':
    folder = Path(__file__).parent
    probe = json.loads((folder/'planar.json').read_text())
    screen = json.loads((folder/'free-space.json').read_text())
    print(json.dumps([sweep(Path(sys.argv[1]), probe, pair)
                      for pair in screen['0.1']['same_region_pairs']], indent=2))
