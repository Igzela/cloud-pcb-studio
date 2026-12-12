"""Compare straight filled regions per native Gerber net and the remaining drawing commands."""
from collections import defaultdict
from pathlib import Path
import sys
import json
from shapely.geometry import Polygon
from shapely.ops import unary_union
from gerbonara import GerberFile
from gerbonara.graphic_objects import Region


def artwork(path):
    current = None
    labels = []
    for line in path.read_text().splitlines():
        if line.startswith('%TO.N,'):
            current = line[6:-2]
        elif line in ('%TD*%', '%TD.N*%'):
            current = None
        elif line == 'G36*':
            if not current:
                raise ValueError(f'No net on region in {path}')
            labels.append(current)
    regions = defaultdict(list)
    other = []
    objects = GerberFile.open(path).objects
    for item in objects:
        if not item.polarity_dark:
            raise ValueError('Subtractive artwork')
        if not isinstance(item, Region):
            other.append(item)
    for label,item in zip(labels, (o for o in objects if isinstance(o,Region)), strict=True):
        if any(item.arc_centers):
            raise ValueError('Curved region')
        poly = Polygon(item.outline)
        if not poly.is_valid:
            raise ValueError(f'Invalid native region {label}')
        regions[label].append(poly)
    return {name:unary_union(parts) for name,parts in regions.items()}, other


def compare(path):
    a,x = artwork(path)
    b,y = artwork(path.parent.parent/'merged'/path.name)
    if a.keys()!=b.keys():
        raise ValueError('Region nets differ')
    return dict(non_region_objects_equal=x==y, regions_mm2={name:a[name].symmetric_difference(b[name]).area for name in a})


root=Path(sys.argv[1])
for case in sys.argv[2:]:
    result={}
    for suffix in ('gtl','g1','g2','gbl'):
        path,=(root/case/'original').glob('*.'+suffix)
        try:
            result[suffix]=compare(path)
        except ValueError as exc:
            result[suffix]={'status':'UNKNOWN','reason':str(exc)}
    (root/case/'comparison.json').write_text(json.dumps(result,indent=2)+'\n')
    print(case,result,flush=True)
