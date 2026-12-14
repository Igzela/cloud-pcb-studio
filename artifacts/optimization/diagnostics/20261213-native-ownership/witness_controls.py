"""Synthetic positive and exclusion controls for local copper loss."""
from gerbonara.apertures import CircleAperture
from gerbonara.graphic_objects import Flash, Line
from gerbonara.utils import MM
from shapely.geometry import LineString, box
from loss_witness import witness

ap = CircleAperture(diameter=1, unit=MM)
far = Flash(3, 3, ap, unit=MM)
center = Flash(0, 0, ap, unit=MM)
tangent = Line(-2, 0.5, 2, 0.5, ap, unit=MM)
region = box(-1, -1, 1, 1)
axis = LineString([(-1, 0), (1, 0)])
base = dict(part=box(-.1, -.1, .1, .1), axes=[(axis, .2)], original=region,
            updated=box(2, 2, 4, 4), fixed=[far], holes=[far])
assert witness(**base)['status'] == 'WITNESS'
for change in [dict(updated=region), dict(original=base['updated']), dict(fixed=[center]),
               dict(holes=[center]), dict(fixed=[tangent]), dict(holes=[tangent]),
               dict(axes=[(axis, 1e-12)])]:
    assert witness(**(base | change))['status'] == 'UNKNOWN'
print('1 positive, 7 exclusions')
