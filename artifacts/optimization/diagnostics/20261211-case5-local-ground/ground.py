"""Compare GND copper regions, including pads and tracks, on each native output."""
import json
from pathlib import Path
import sys
from native_copper import copper_artwork, SUFFIX

root = Path(sys.argv[1])
results = {}
for layer in SUFFIX:
    before, after = [copper_artwork(root / f'{name}-gerber', layer)[1]['GND']
                     for name in ('original', 'candidate')]
    def parts(shape):
        return list(shape.geoms) if shape.geom_type == 'MultiPolygon' else [shape]
    splits = []
    for old in parts(before):
        children = [new for new in parts(after) if old.intersection(new).area > 1e-8]
        if len(children) > 1:
            splits.append([{"area": child.area, "bounds": child.bounds} for child in children])
    results[layer] = dict(before=len(parts(before)), after=len(parts(after)), splits=splits)
print(json.dumps(results, indent=2))
