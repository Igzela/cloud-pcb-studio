"""Screen exchanging the order of two fixed-end segments. No board writes."""
import json
from pathlib import Path
import sys

from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from stitch_motion import measure, certify


def exchange(pair):
    (first, r), (second, s) = pair
    common = set(first.coords) & set(second.coords)
    if len(common) != 1 or r != s:
        return None
    joint, = common
    a, = set(first.coords) - common
    b, = set(second.coords) - common
    alt = tuple(x+y-z for x, y, z in zip(a, b, joint))
    if LineString([a, b]).distance(Point(joint)) < 1e-8:
        return None
    return [a, joint, b], [a, alt, b]


def evaluate(target, groups, q, radius):
    result = []
    for key, group in sorted(groups.items()):
        if key[0] == 'drill':
            continue
        lines = [(g, r) for g, r in group if isinstance(g, LineString) and g.length]
        pair = exchange(lines) if len(lines) == 2 else None
        if not pair:
            continue
        old, new = pair
        fixed = [(k, g, r) for k, values in groups.items() for g, r in values
                 if k != key or not isinstance(g, LineString)]
        def check(path):
            items = fixed + [(key, LineString(segment), lines[0][1])
                             for segment in zip(path, path[1:])]
            union = unary_union([g.buffer(r, quad_segs=q) for _, g, r in items])
            out = dict(covered=union.covers(target), uncovered=target.difference(union).area)
            if out['covered'] and q == 64:
                out['cells'] = certify(target, items, set(), 0)
                if not out['cells']:
                    raise ValueError('coverage unresolved')
            return out
        result.append(dict(group=key, original=old, exchanged=new, control=check(old),
                           removed=check([]), alternate=check(new)))
    return result


if __name__ == '__main__':
    print(json.dumps(measure(*map(Path, sys.argv[1:]), evaluate=evaluate),
                     indent=2, allow_nan=False))
