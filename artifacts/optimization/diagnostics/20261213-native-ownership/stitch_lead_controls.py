"""Distance equality must never be reported as separated."""
from shapely.geometry import box, Polygon
from stitch_lead import reach

board = box(0,0,5,2)
island = box(.2,.2,.8,.8)
wall = box(1,0,2,2)


def test(x, barrier=wall):
    return reach(board, island, box(x,0,4,1), barrier, .2, .3, box(1.1,0,4,1))


assert test(1.4)['status'] == 'UNRESOLVED'
assert not test(1.4)['existing_separated']
assert test(1.401)['status'] == 'SEPARATED'
assert test(3, Polygon())['center_area_mm2'] > 0
assert test(3, board)['status'] == 'NO_REGION'
assert test(3, box(1,0,2,1.99))['status'] == 'UNRESOLVED'
print('lead controls passed')
