"""Compare KiCad DRC records independent of UUID and affected-item order."""
from collections import Counter
import json
from pathlib import Path
import sys
from native_copper import copper_artwork, SUFFIX

root = Path(sys.argv[1])


def read_drc(name):
    data = json.loads((root / f'{name}-drc.json').read_text())
    entries = Counter()
    for issue in data['violations']:
        for item in issue['items']:
            item.pop('uuid', None)
        issue['items'].sort(key=lambda item: json.dumps(item, sort_keys=True))
        entries[json.dumps(issue, sort_keys=True)] += 1
    return entries, len(data['unconnected_items'])


old, before_opens = read_drc('original')
new, after_opens = read_drc('candidate')
result = dict(drc_counts=[old.total(), new.total()], unconnected=[before_opens, after_opens],
              common=(old & new).total(), added=[json.loads(item) for item in (new-old).elements()],
              removed=[json.loads(item) for item in (old-new).elements()])
result['non_target_copper_delta_mm2'] = {}
for layer in SUFFIX:
    a,b = [copper_artwork(root / f'{name}-gerber', layer)[1] for name in ('original','candidate')]
    if (a.keys() ^ b.keys()) - {'/U2D_N'}:
        raise ValueError(f'Copper net set changed on {layer}')
    result['non_target_copper_delta_mm2'][layer] = sum(
        a[name].symmetric_difference(b[name]).area for name in a.keys() - {'GND','/U2D_N'})
print(json.dumps(result, indent=2))
