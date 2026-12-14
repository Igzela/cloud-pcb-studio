"""Compare only foreign copper conflicts. Preserve all auxiliary DRC violations."""
import json
import sys
from pathlib import Path
from joint_escape_controls import Point, options, margin

rows = json.loads(Path(sys.argv[1]).read_text())
expected = []
for x in (None, .9, 1.2):
    sites = [[.7, 0]] + ([[x, -.45], [x, .45]] if x else [])
    expected.extend([[a, b] for a in sites for b in sites])
if [r['sites'] for r in rows] != expected:
    raise ValueError('wrong trial inventory')
for row in rows:
    arms = [next(options(Point(0, y), width, [Point(end)], .2, .21, .125))
            for y, width, end in zip((-.45, .45), (.30, .16), row['sites'], strict=True)]
    conflict = margin(*arms, .125) < 0
    reported = bool({'tracks_crossing', 'shorting_items', 'clearance'} & row['issues'].keys())
    if conflict != reported:
        raise ValueError(row)
print('19/19 native copper conflict classifications agree')
