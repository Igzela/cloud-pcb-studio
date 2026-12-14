"""Synthetic two-pad escape experiment. No solver input or board-specific coordinates."""
from itertools import product
import json
from shapely.geometry import LineString, Point
from shapely.ops import unary_union


def margin(a, b, gap):
    # Each primitive is a center geometry and a physical radius.
    return min(x.distance(y) - rx - ry - gap for x, rx in a for y, ry in b)


def options(start, width, sites, pad, via, gap):
    for end in sorted(sites, key=lambda site: (start.distance(site), site.x, site.y)):
        if start.distance(end) >= pad + via + gap:
            yield ((start, pad), (LineString([start, end]), width / 2), (end, via))


def experiment(starts, widths, sites, pad=.2, via=.21, gap=.125):
    arms = [list(options(start, width, sites, pad, via, gap))
            for start, width in zip(starts, widths, strict=True)]
    def feasible(a, b):
        slack = margin(a, b, gap)
        # Independent polygon construction for these controls, away from tangency.
        def copper(arm):
            return unary_union([g.buffer(r, quad_segs=64) for g, r in arm])
        measured = copper(a).distance(copper(b)) - gap
        if abs(slack) < 1e-5 or (slack >= 0) != (measured >= 0):
            raise ValueError('ambiguous or inconsistent clearance')
        return slack >= 0
    def greedy(first, second):
        # Reserve the other pad, then commit to the shortest legal escape.
        choice = next((a for a in first if margin(a, second[0][:1], gap) >= 0), None) if second else None
        return choice is not None and any(feasible(choice, b) for b in second)
    valid = [pair for pair in product(*arms) if feasible(*pair)]
    best = min(valid, key=lambda pair: sum(a[1][0].length for a in pair), default=None)
    return dict(greedy=[greedy(*arms), greedy(*arms[::-1])], legal_pairs=len(valid),
                best=None if not best else dict(sites=[list(a[2][0].coords[0]) for a in best],
                                                slack_mm=round(margin(*best, gap), 6)))


if __name__ == '__main__':
    results = {}
    for name, x, expected in [('blocked', None, (False, False)), ('shared', .9, (False, True)),
                              ('wide', 1.2, (True, True)), ('separate', .9, (True, True))]:
        for rotated, swap in product((False, True), repeat=2):
            def point(u, v):
                return Point(-v, u) if rotated else Point(u, v)
            starts = [point(0, y) for y in (-.45, .45)]
            sites = [] if name == 'separate' else [point(.7, 0)]
            if x:
                sites.extend(point(x, y) for y in (-.45, .45))
            row = experiment(starts, [.16, .30] if swap else [.30, .16], sites)
            greedy = [expected[0], name == 'separate']
            if row['greedy'] != (greedy[::-1] if swap else greedy) or bool(row['legal_pairs']) != expected[1]:
                raise ValueError((name, row))
            results[f'{name}-rotate{int(rotated)}-swap{int(swap)}'] = row
    print(json.dumps(results, indent=2))
