"""Resolve linear region interiors by odd-even crossing, independent of buffer(0)."""
from collections import defaultdict
from pathlib import Path
import json
import sys
from gerbonara import GerberFile
from gerbonara.graphic_objects import Region
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union
from ownership import inventory,compare,digest
from cloud_pcb.verify_gate.gerber_drc import _gerbonara_obj_to_shapely
from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs


def region_geometry(obj):
    pts = obj.outline
    if any(obj.arc_centers) or pts[0]!=pts[-1]:
        raise ValueError('expected closed linear contour')
    def inside(p):
        count = 0
        for (x,y),(u,v) in zip(pts,pts[1:]):
            if (y>p.y)!=(v>p.y) and p.x < x+(p.y-y)*(u-x)/(v-y):
                count += 1
        return count%2
    pieces = polygonize(unary_union(LineString(pts)))
    result = unary_union([g for g in pieces if inside(g.representative_point())])
    if result.is_empty:
        raise ValueError('empty region')
    return result


def read(path):
    names=[]
    net=None
    for cmd in path.read_text().splitlines():
        if cmd.startswith('%TO.N,'):
            net=cmd[6:-2]
        elif cmd in ('%TD*%','%TD.N*%'):
            net=None
        elif cmd=='G36*':
            if not net:
                raise ValueError('unassigned region')
            names.append(net)
    regions=defaultdict(list)
    objects=[o for o in GerberFile.open(path).objects if isinstance(o,Region)]
    for name,obj in zip(names,objects,strict=True):
        if not obj.polarity_dark:
            raise ValueError('subtractive region')
        regions[name].append(region_geometry(obj))
    pours={n:unary_union(gs) for n,gs in regions.items()}
    for obj in GerberFile.open(path).objects:
        if isinstance(obj,Region):
            continue
        if not obj.polarity_dark or not isinstance(obj.attrs,dict) or not obj.attrs.get(".N"):
            raise ValueError("unassigned or clear primitive")
        net,=obj.attrs[".N"]
        if net in pours:
            shape=_gerbonara_obj_to_shapely(obj)
            if shape is None or shape.is_empty:
                raise ValueError("unsupported geometry")
            regions[net].append(shape)
    return pours,{n:unary_union(gs) for n,gs in regions.items()}


if __name__=="__main__":
    root=Path(sys.argv[1])
    results={}
    for arm in sys.argv[2:] or ('test11','POWER_island','GND_In2_Cu','separate','holes'):
        folder=root/arm
        before=inventory(folder/'input.kicad_pcb')
        for stage in ('input','refilled'):
            cam,=(folder/stage).glob('*.g2')
            pcb=folder/(stage+'.kicad_pcb')
            regions,full=read(cam)
            u,v=full.values()
            if len(regions)!=2:
                raise ValueError(list(regions))
            a,b=regions.values()
            lvs=_check_kicad_drc_and_lvs(pcb)
            row=dict(sha256=digest(pcb),artwork=digest(cam),ownership=compare(before,inventory(pcb)),
                     full_overlap=u.intersection(v).area,full_distance=u.distance(v),area={k:g.area for k,g in regions.items()},overlap=a.intersection(b).area,
                     distance=a.distance(b),shorts=lvs['lvs_shorts'],opens=lvs['lvs_opens'])
            results[arm+'-'+stage]=row
            print(arm,stage,row["full_overlap"],row["full_distance"],row['overlap'],row['distance'],row['shorts'],file=sys.stderr)
    print(json.dumps(results,indent=2))
