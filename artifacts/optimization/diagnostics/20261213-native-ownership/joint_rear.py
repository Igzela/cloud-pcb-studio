"""Retest every copper-clear canonical escape against backside traces and a third via."""
from pathlib import Path
import json
import sys
from joint_native import trial

pairs = [((.9, -.45), (.9, .45)), ((.7, 0), (1.2, .45)), ((1.2, -.45), (1.2, .45))]
obstacles = [('rear', x) for x in (.1, .26, .28, .3, 1.55)] + [('hole', x) for x in (1.45, 1.70, 1.75)]
root = Path(sys.argv[1])
root.mkdir()
rows = []
for obstacle in obstacles:
    for pair in pairs:
        rows.append(dict(obstacle=obstacle, **trial(root / f'{len(rows)}.kicad_pcb', pair, obstacle)))
print(json.dumps(rows, indent=2))
