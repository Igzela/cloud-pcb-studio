"""Analytic and adversarial controls for motion screens."""
from shapely.geometry import box, Point, LineString
from stitch_motion import bound, certify


def main():
    target = box(-.1, -.1, .1, .1)
    key = ('g2', 'test')
    axis = LineString([(-1, 0), (1, 0)])
    item = (key, axis, .3005)
    assert certify(target, [item], {0}, .200)
    assert certify(target, [item], {0}, .201, depth=4) is None
    assert certify(target, [item], set(), 1)
    for q in (16, 64):
        run = bound(target, {key: [(axis, .3005)]}, q, .3)
        assert run['all_lines']['still_covered_at_um'] == 200
        assert not run['direct_overlap_check'].get('cells')
        fixed = bound(target, {key: [(axis, .3005), (Point(0, 0), .2)]}, q, .3)
        assert fixed['all_lines']['fixed_cover']
        assert not fixed['all_objects']['fixed_cover']
        gap = bound(target, {key: [(Point(0, 0), .11)]}, q, .3)
        assert not gap['covered'] and 'still_covered_at_um' not in gap['all_objects']
        assert not bound(target, {}, q, .3)['covered']
    print('motion controls passed')


if __name__ == '__main__':
    main()
