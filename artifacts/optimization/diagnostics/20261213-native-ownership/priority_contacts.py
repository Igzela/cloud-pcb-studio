"""Score every ID permutation against the original input with a fixed drill mask."""
import json
import sys
from pathlib import Path

from ownership import compare, inventory
from planes import delta, digest, plane, traces


def score(source, variants, spec, proof):
    board = source / 'input.kicad_pcb'
    original = inventory(board)
    paths = traces(board, json.loads(spec.read_text()))
    masks = {net: sides['B.Cu'] for net, sides in paths.items() if 'B.Cu' in sides}
    drills = [(kind == 'PTH', source / 'input' / f'input-{kind}.drl') for kind in ('PTH', 'NPTH')]
    cam, = (source / 'input').glob('*.g2')
    _, reference, count = plane(cam, drills)
    replay = json.loads(proof.read_text())
    assert replay['manifest'] == json.loads((variants / 'manifest.json').read_text())
    assert replay['manifest']['variants'].keys() == replay['results'].keys()
    results = {}
    first = {}
    for name, hashes in replay['results'].items():
        folder = variants / name
        saved = folder / 'refilled.kicad_pcb'
        path, = folder.glob('*.g2')
        assert digest(path) == hashes['cam'] and digest(saved) == hashes['saved']
        assert compare(original, inventory(saved))['status'] == 'MATCH'
        _, anchored, hits = plane(path, drills)
        tracks = {net: delta(reference, anchored, mask) for net, mask in masks.items()}
        for net, mask in masks.items():
            covered = anchored.intersection(mask)
            initial = first.setdefault(net, covered)
            tracks[net]["delta_from_first"] = initial.symmetric_difference(covered).area
        results[name] = dict(hits=hits, area=anchored.area, tracks=tracks)
        print(source.name, name, hits, round(anchored.area, 6), len(tracks),
              [round(sum(t[k] for t in tracks.values()), 6) for k in ('lost', 'gained')], file=sys.stderr)
    return dict(board=digest(board), spec=digest(spec), cam=digest(cam), proof=digest(proof),
                drills={p.name: digest(p) for _, p in drills}, hits=count, area=reference.area,
                results=results)


if __name__ == '__main__':
    print(json.dumps(score(*map(Path, sys.argv[1:])), indent=2))
