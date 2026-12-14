"""Test a via-only morphological closing hypothesis on bottom differential masks."""
import json
import sys
from pathlib import Path

from kiutils.board import Board
from kiutils.items.brditems import Via
from shapely.geometry import Point
from shapely.ops import unary_union
from planes import traces, plane, digest
from island import read


def corners(vias, gap, r, q):
    def exclusion(extra):
        return unary_union([p.buffer(radius + gap + extra, quad_segs=q) for p, radius in vias])
    return exclusion(r).buffer(-r, quad_segs=q).difference(exclusion(0))


def evaluate(root, spec):
    pcb = root / 'input.kicad_pcb'
    board = Board.from_file(str(pcb))
    zone, = [z for z in board.zones if z.layers == ['In2.Cu'] and z.netName.endswith('GND')]
    vias = [(Point(t.position.X, -t.position.Y), t.size/2) for t in board.traceItems
            if isinstance(t, Via) and t.net != zone.net and t.layers == ['F.Cu', 'B.Cu']
            and not t.removeUnusedLayers]
    pairs = traces(pcb, json.loads(spec.read_text()))
    masks = unary_union([s['B.Cu'] for s in pairs.values() if 'B.Cu' in s])
    paths = []
    def anchored(stage):
        path, = (root / stage).glob('*.g2')
        drills = [(k == 'PTH', root / stage / f'{stage}-{k}.drl') for k in ('PTH', 'NPTH')]
        paths.extend([path] + [f for _, f in drills])
        return plane(path, drills, zone.netName)[1]
    original = anchored('input')
    actual = original.difference(anchored('refilled')).intersection(masks)
    pours = read(paths[0])[0][zone.netName]
    rows = {}
    for q in (32, 128):
        shape = corners(vias, zone.clearance, zone.minThickness/2, q)
        predicted = shape.intersection(pours).intersection(original).intersection(masks)
        rows[q] = dict(predicted=predicted.area, overlap=predicted.intersection(actual).area,
                       missed=actual.difference(predicted).area, false=predicted.difference(actual).area)
    return dict(files={p.name:digest(p) for p in [pcb, spec, *paths]}, via_count=len(vias),
                ground=zone.netName, gap=zone.clearance, width=zone.minThickness,
                mask=masks.area, measured=actual.area, scores=rows)


if __name__ == '__main__':
    print(json.dumps(evaluate(*map(Path, sys.argv[1:])), indent=2))
