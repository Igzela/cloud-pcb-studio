"""Diagnostic only. Compare direct, Manhattan and 45 degree pad escapes without refilling."""
from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

from kiutils.board import Board
from kiutils.items.brditems import Segment
from kiutils.items.common import Position

from cloud_pcb.general_solver.run_blind import _pad_world_polygon_kicad
from replay import audit, digest


def paths(a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    length = min(abs(dx), abs(dy))
    step_x, step_y = (length if dx > 0 else -length), (length if dy > 0 else -length)
    return {'direct': [a, b], 'x_first': [a, (b[0], a[1]), b], 'y_first': [a, (a[0], b[1]), b],
            'diagonal_first': [a, (a[0]+step_x, a[1]+step_y), b],
            'diagonal_last': [a, (b[0]-step_x, b[1]-step_y), b]}


def probe(path):
    board = Board.from_file(str(path))
    evidence, locations = audit(board)
    if len(locations) != 1 or evidence['lvs_shorts']:
        raise ValueError('Require one open net and no initial shorts')
    net = locations[0]['net']
    pads = [(fp, p) for fp in board.footprints for p in fp.pads if p.net and p.net.name == net]
    if len(pads) != 2:
        raise ValueError('Require a two-terminal net')
    layer, = set(pads[0][1].layers) & set(pads[1][1].layers) & {'F.Cu', 'B.Cu'}
    centers = [tuple(round(x, 6) for x in _pad_world_polygon_kicad(fp, p).centroid.coords[0])
               for fp, p in pads]
    result = {}
    for name, points in paths(*centers).items():
        candidate = Board.from_file(str(path))
        for i, (a, b) in enumerate(zip(points, points[1:])):
            if a != b:
                candidate.traceItems.append(Segment(start=Position(X=a[0], Y=a[1]),
                    end=Position(X=b[0], Y=b[1]), width=.1, layer=layer, net=pads[0][1].net.number,
                    tstamp=str(uuid5(NAMESPACE_URL, f'planar-probe/{name}/{i}'))))
        with TemporaryDirectory() as tmp:
            saved = Path(tmp)/'probe.kicad_pcb'
            candidate.to_file(str(saved))
            findings, _ = audit(Board.from_file(str(saved)))
            result[name] = dict(points_mm=points, sha256=digest(saved), **findings)
    return dict(source_sha256=digest(path), net=net, layer=layer, width_mm=.1, probes=result)


if __name__ == '__main__':
    print(json.dumps(probe(Path(sys.argv[1])), indent=2, sort_keys=True, allow_nan=False))
