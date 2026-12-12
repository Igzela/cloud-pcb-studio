"""Compare the two serializations, including every GND and signal copper region."""
import json
from pathlib import Path
import sys
from native_copper import copper_artwork, SUFFIX

before, after = map(Path, sys.argv[1:])
delta = {}
for layer in SUFFIX:
    old, new = [copper_artwork(path, layer)[1] for path in (before, after)]
    if old.keys() != new.keys():
        raise ValueError(f'Net set changed on {layer}')
    delta[layer] = sum(old[name].symmetric_difference(new[name]).area for name in old)
print(json.dumps(delta, indent=2))
