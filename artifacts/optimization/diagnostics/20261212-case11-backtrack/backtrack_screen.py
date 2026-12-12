"""Find exact adjacent reversals in KiCad filled contours in exact decimal coordinates."""
import json
from decimal import Decimal, getcontext
from pathlib import Path
import sys
from math import dist
from kiutils.board import Board


def nanometres(value):
    units = Decimal(str(value)) * 1_000_000
    if not units.is_finite():
        raise ValueError(f'Non-finite coordinate {value}')
    return units


def overlaps(vertices):
    if vertices and vertices[0] == vertices[-1]:
        vertices = vertices[:-1]
    for index, b in enumerate(vertices):
        a = vertices[index-1]
        c = vertices[(index+1) % len(vertices)]
        x1, y1 = b[0]-a[0], b[1]-a[1]
        x2, y2 = c[0]-b[0], c[1]-b[1]
        if x1*y2 == x2*y1 and x1*x2 + y1*y2 < 0:
            yield dict(index=index, points_nm=[[str(v) for v in point] for point in (a,b,c)], overlap_nm=min(dist(a,b),dist(b,c)))


def screen(path):
    board = Board.from_file(str(path))
    findings = []
    count = 0
    for zone in board.zones:
        for index, fill in enumerate(zone.filledPolygons):
            count += 1
            vertices = [(nanometres(p.X),nanometres(p.Y)) for p in fill.coordinates]
            for row in overlaps(vertices):
                findings.append(dict(zone=zone.name, layer=fill.layer, polygon=index, **row))
    return dict(contours=count, reversals=findings)


if __name__ == '__main__':
    getcontext().prec = 80
    root = Path(sys.argv[1])
    print(json.dumps({case: screen(root / case / 'routed.kicad_pcb')
                      for case in sys.argv[2:]},indent=2))
