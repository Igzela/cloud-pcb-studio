"""Positive, negative and boundary controls for the stitching outline diagnostic."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from shapely.geometry import Point, box
from stitch_edges import outline


def edge(start, end, kind='gr_line'):
    return f'({kind} (start {start}) (end {end}) (layer "Edge.Cuts"))'


RECT = edge('0 0', '10 8', 'gr_rect')
LINES = ''.join(edge(a, b) for a, b in [('0 0','10 0'), ('10 8','10 0'),
                                       ('0 8','0 0'), ('10 8','0 8')])


class OutlineControls(unittest.TestCase):
    def read(self, items):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'test.kicad_pcb'
            path.write_text(f'(kicad_pcb (layers (25 "Edge.Cuts" user)) {items})')
            return outline(path)

    def test_orientation_and_holes(self):
        self.assertTrue(self.read(LINES).equals(box(0, -8, 10, 0)))
        self.assertTrue(self.read(RECT).equals(self.read(LINES)))
        result = self.read(LINES + edge('4 6','2 2','gr_rect') + edge('6 4','7 5','gr_rect'))
        self.assertEqual(result.area, 71)
        self.assertFalse(result.covers(Point(3, -4)))
        self.assertTrue(result.contains(Point(5, -4)))
        self.assertEqual(result.boundary.distance(Point(5,-4)), 1)

    def test_bad_geometry(self):
        bow = ''.join(edge(a,b) for a,b in [('0 0','4 4'), ('4 4','0 4'),
                                            ('0 4','4 0'), ('4 0','0 0')])
        hole = edge('1 1','4 4','gr_rect')
        for items in ['', bow, LINES.replace('10 8', '10 8.000001', 1),
                      RECT + edge('0 0','1 1'), RECT + edge('0 0','10 0'),
                      RECT + edge('1 1','1 1'), RECT + edge('0 1','1 3','gr_rect'),
                      RECT + edge('12 1','14 3','gr_rect'),
                      RECT + hole + edge('2 2','3 3','gr_rect'),
                      RECT + hole + edge('4 2','6 3','gr_rect')]:
            with self.subTest(items=items), self.assertRaises(ValueError):
                self.read(items)

    def test_unsupported(self):
        for extra in [edge('1 1','2 2','gr_arc'), '(gr_circle (layer "Edge.Cuts"))',
                      '(footprint "X" (fp_line (layer "Edge.Cuts")))',
                      '(zone (keepout (vias not_allowed)))',
                      '(footprint "Y" (zone (keepout (tracks not_allowed))))']:
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, 'unsupported'):
                self.read(RECT + extra)


if __name__ == '__main__':
    unittest.main()
