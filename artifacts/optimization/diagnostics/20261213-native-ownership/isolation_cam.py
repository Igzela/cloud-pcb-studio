"""KiCad 9 control exports only. Anonymous NonConductor artwork never counts as ground."""
from gerbonara import GerberFile
from gerbonara.graphic_objects import Region
from shapely.ops import unary_union
from island import region_geometry, _gerbonara_obj_to_shapely
from planes import contact_copper


def labels(lines):
    net = function = None
    for cmd in lines:
        if cmd.startswith('%TO.N,'):
            net = cmd[6:-2]
        elif cmd.startswith('%TA.AperFunction,'):
            function = cmd.split(',', 1)[1][:-2]
        elif cmd == '%TD*%':
            net = function = None
        elif cmd == '%TD.N*%':
            net = None
        elif cmd == '%TD.AperFunction*%':
            function = None
        elif cmd == 'G36*':
            if function == 'NonConductor' and net is None:
                yield None
            elif function == 'Conductor' and net:
                yield net
            else:
                raise ValueError('ambiguous KiCad region attribution')


def artwork(cam, drills, ground):
    objects = GerberFile.open(cam).objects
    regions = [obj for obj in objects if isinstance(obj, Region)]
    named, anonymous = [], []
    for obj, net in zip(regions, labels(cam.read_text().splitlines()), strict=True):
        if not obj.polarity_dark:
            raise ValueError('clear region')
        if net is None:
            anonymous.append(region_geometry(obj))
        elif net == ground:
            named.append(region_geometry(obj))
    if not named:
        raise ValueError('missing ground region')
    for obj in objects:
        if isinstance(obj, Region):
            continue
        if not obj.polarity_dark or not obj.attrs.get('.N'):
            raise ValueError('clear or unassigned object')
        net, = obj.attrs['.N']
        if net == ground:
            shape = _gerbonara_obj_to_shapely(obj)
            if shape is None or shape.is_empty:
                raise ValueError('unsupported fixed copper')
            named.append(shape)
    return (*contact_copper(unary_union(named), drills), unary_union(anonymous))
