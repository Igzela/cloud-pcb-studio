"""Compare every reported native DRC row, retaining repetitions and physical coordinates."""
from collections import Counter
import json
from pathlib import Path
import sys

from native_copper import SUFFIX, copper_artwork

root = Path(sys.argv[1])


def signatures(kind):
    report = json.loads((root / f"native-{kind}-drc.json").read_text())
    return Counter((row["type"], row["severity"], row["description"],
                    tuple(sorted((item["description"], item["pos"]["x"], item["pos"]["y"])
                                 for item in row["items"]))) for row in report["violations"])


def unchanged_copper(layer):
    control, candidate = (copper_artwork(root / f"{kind}-gerber", layer)[1]
                          for kind in ("control", "candidate"))
    kept = (set(control) | set(candidate)) - {"GND", "/U2D_N"}
    changes = {}
    for name in kept:
        if not control[name].equals(candidate[name]):
            changes[str(name)] = control[name].symmetric_difference(candidate[name]).area
    return {"checked_net_count": len(kept), "changed_geometry_mm2": changes}


before, after = (signatures(kind) for kind in ("control", "candidate"))
print(json.dumps({
    "retained_rows": sum((before & after).values()),
    "additional_rows": sorted((after - before).elements()),
    "absent_rows": sorted((before - after).elements()),
    "fixed_non_ground_nets": {layer: unchanged_copper(layer) for layer in SUFFIX},
}, indent=2))
