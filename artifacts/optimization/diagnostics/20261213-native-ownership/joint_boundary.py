"""Sweep rear track to via drill gaps around the diagnostic 0.25 mm rule."""
from pathlib import Path
import json
import sys
from joint_native import trial

out = Path(sys.argv[1])
out.mkdir()
rows = []
for nm in (249000, 249400, 249499, 249500, 249501, 249800, 250000, 250100):
    # 0.7 mm via center, 0.1 mm drill radius, 0.08 mm track half-width.
    x = (520000 - nm) / 1e6
    row = trial(out / f'{nm}.kicad_pcb', ((.7, 0), (1.2, .45)), ('rear', x))
    rows.append(dict(target_nm=nm, **row))
print(json.dumps(rows, indent=2))
