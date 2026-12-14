"""Report the denominator for compensation segments near via clearance holes."""
import json
from pathlib import Path
import sys
from shapely.geometry import LineString, Point
from shapely.ops import unary_union
from native_copper import copper_artwork

root = Path(sys.argv[1])
measurement = json.loads((root / 'native.json').read_text())
zones = unary_union([Point(via['center_mm']).buffer(.55) for via in measurement['new_vias']])
result = {}
for layer, reference in [('F.Cu', 'In1.Cu'), ('B.Cu', 'In2.Cu')]:
    copper = copper_artwork(root/'candidate-gerber', reference)[0].buffer(-.1)
    segments = [LineString(segment['centerline_mm']) for segment in measurement['changed_tracks']
                if segment['layer'] == layer]
    route = unary_union(segments)
    tested = route.difference(zones)
    result[layer] = {
        'total_mm': route.length,
        'excluded_mm': route.intersection(zones).length,
        'eligible_mm': tested.length,
        'missing_whole_mm': route.difference(copper).length,
        'missing_eligible_mm': tested.difference(copper).length if tested.length else None,
        'outside_transition_status': 'MEASURED' if tested.length else 'NOT_TESTED',
    }
print(json.dumps(result, indent=2))
