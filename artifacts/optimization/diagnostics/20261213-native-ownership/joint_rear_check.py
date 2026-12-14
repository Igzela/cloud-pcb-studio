"""Independent projected checks for the specified synthetic backside and through-via obstacles."""
from collections import Counter
import json
from pathlib import Path
import sys
from shapely.geometry import LineString, Point
from joint_escape_controls import margin, options


def conflicts(pair, obstacle):
    kind, x = obstacle
    arms = [next(options(Point(0, y), width, [Point(end)], .2, .21, .125))
            for y, width, end in zip((-.45, .45), (.30, .16), pair, strict=True)]
    holes = [(arm[2][0], .1) for arm in arms]
    if kind == 'rear':
        copper = [arm[2] for arm in arms]
        foreign = [(LineString([(x, -1), (x, 1)]), .08)]
        drills = []
    elif kind == 'hole':
        copper = [shape for arm in arms for shape in arm]
        foreign = [(Point(x, .45), .21)]
        drills = [(Point(x, .45), .1)]
    else:
        raise ValueError(kind)
    return dict(copper=margin(copper, foreign, .125) < 0,
                hole=margin(holes, foreign, .25) < 0 or bool(drills and margin(copper, drills, .25) < 0),
                drill=bool(drills and margin(holes, drills, .25) < 0))


rows = json.loads(Path(sys.argv[1]).read_text())
pairs = {((.9, -.45), (.9, .45)), ((.7, 0), (1.2, .45)), ((1.2, -.45), (1.2, .45))}
obstacles = {('rear', x) for x in (.1, .26, .28, .3, 1.55)} | {('hole', x) for x in (1.45, 1.70, 1.75)}
pending = {(pair, obs) for pair in pairs for obs in obstacles}
counts = Counter()
for row in rows:
    pair, obs = tuple(map(tuple, row['sites'])), tuple(row['obstacle'])
    pending.remove((pair, obs))
    predicted = conflicts(pair, obs)
    issues = row['issues']
    reported = bool({'shorting_items', 'clearance', 'tracks_crossing', 'hole_clearance',
                     'hole_to_hole', 'holes_co_located'} & issues.keys())
    # KiCad may report only the hole-to-hole error for overlapping via lands.
    if reported != any(predicted.values()):
        raise ValueError(row)
    counts['blocked' if reported else 'clear'] += 1
    if reported and not predicted['copper']:
        counts['missed_by_copper_only'] += 1
if pending:
    raise ValueError(pending)
print(dict(counts))
