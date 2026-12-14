"""Read net-tagged KiCad copper artwork and resolve native GND regions."""
from collections import defaultdict
from pathlib import Path

from gerbonara import GerberFile
from gerbonara.graphic_objects import Region
from shapely.affinity import scale
from shapely.ops import unary_union

from cloud_pcb.verify_gate.gerber_drc import _gerbonara_obj_to_shapely

SUFFIX = {"F.Cu": "gtl", "In1.Cu": "g1", "In2.Cu": "g2", "B.Cu": "gbl"}


def copper_artwork(directory, layer):
    path, = Path(directory).glob(f"*.{SUFFIX[layer]}")
    net = None
    region_nets = []
    for command in path.read_text().splitlines():
        if command.startswith("%TO.N,") and command.endswith("*%"):
            net = command[len("%TO.N,"):-2]
        elif command in ("%TD*%", "%TD.N*%"):
            net = None
        elif command == "G36*":
            if net != "GND":
                raise ValueError(f"unproven region assignment in {path.name}")
            region_nets.append(net)
    shapes = defaultdict(list)
    ground_regions = []
    for primitive in GerberFile.open(path).objects:
        if not primitive.polarity_dark:
            raise ValueError(f"unexpected subtractive geometry in {path.name}")
        geometry = _gerbonara_obj_to_shapely(primitive)
        if geometry is None or geometry.is_empty:
            continue
        geometry = scale(geometry, xfact=1, yfact=-1, origin=(0, 0))
        if isinstance(primitive, Region):
            ground_regions.append(geometry)
        else:
            label = primitive.attrs.get(".N", [None])[0] if isinstance(primitive.attrs, dict) else None
            shapes[label].append(geometry)
    if not ground_regions or len(ground_regions) != len(region_nets):
        raise ValueError(f"mismatched region count in {path.name}")
    ground = unary_union(ground_regions)
    shapes["GND"].append(ground)
    return ground, {net: unary_union(geometries) for net, geometries in shapes.items()}
