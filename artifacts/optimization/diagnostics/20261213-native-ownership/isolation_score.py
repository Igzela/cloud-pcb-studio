"""Compare physical and contact-backed coverage without treating retained islands as a fix."""
import json
import sys
from pathlib import Path

from kiutils.board import Board
from shapely import get_parts
from shapely.ops import unary_union
from planes import plane, traces, digest
from ownership import inventory, compare
from spacing_rules import _default
from isolation_cam import artwork


def partition(loss, retained, connected):
    raw = loss.intersection(retained)
    backed = raw.intersection(connected)
    missing = loss.difference(retained)
    floating = raw.difference(connected)
    values = dict(missing=missing.area, unbacked=floating.area, backed=backed.area)
    if abs(sum(values.values()) - loss.area) > 1e-9:
        raise ValueError('area imbalance')
    return values


def score(src, root, spec, evidence):
    record = json.loads(evidence.read_text())
    ground = record['ground']
    original = src / 'input.kicad_pcb'
    ids = inventory(original)
    files = [original, spec]
    pairs = traces(original, json.loads(spec.read_text()))
    mask = unary_union([v['B.Cu'] for v in pairs.values() if 'B.Cu' in v])
    assert mask.area > 0
    def measure(folder, name):
        cam, = folder.glob('*.g2')
        drills = [(k == 'PTH', folder / f'{name}-{k}.drl') for k in ('PTH', 'NPTH')]
        files.extend([cam, *(f for _, f in drills)])
        return artwork(cam, drills, ground) if name == 'filled' else plane(cam, drills, ground)
    _, before, _ = measure(src / 'input', 'input')
    baseline, previous, _ = measure(src / 'refilled', 'refilled')
    assert record['files'] == {p.name:digest(p) for p in files}
    prior = before.difference(previous).intersection(mask)
    assert abs(prior.area - record['measured']) < 1e-9
    largest = max(get_parts(prior), key=lambda g:g.area)
    loaded = digest(src / 'loaded.kicad_pcb')
    rows = {}
    for setting in ('base', 'width', 'gap'):
        data = {}
        for mode in ('remove', 'retain'):
            folder = root / f'{setting}-{mode}'
            pcb = folder / 'filled.kicad_pcb'
            project = folder / 'filled.kicad_pro'
            assert digest(folder / 'input.kicad_pcb') == loaded
            assert compare(ids, inventory(pcb))['status'] == 'MATCH'
            zone, = [z for z in Board.from_file(str(pcb)).zones
                     if z.layers == ['In2.Cu'] and z.netName == ground]
            assert (zone.fillSettings.islandRemovalMode or 0) == int(mode == 'retain')
            assert abs(zone.minThickness - record['width'] - .01*(setting == 'width')) < 1e-9
            assert abs(zone.clearance - record['gap'] - .01*(setting == 'gap')) < 1e-9
            start = len(files)
            copper, backed, hits, anonymous = measure(folder, 'filled')
            data[mode] = dict(files={p.name:digest(p) for p in [pcb, project, *files[start:]]},
                              class_mm=_default(project.read_bytes(), project.name), gap=zone.clearance,
                              width=zone.minThickness, contacts=hits, area=copper.area, anonymous=anonymous.area,
                              floating=copper.difference(backed).area,
                              projection_loss=before.difference(backed).intersection(mask).area)
            if mode == 'remove':
                removed, connected = copper, backed
        assert data['remove']['class_mm'] == data['retain']['class_mm']
        loss = before.difference(connected).intersection(mask)
        rows[setting] = dict(arms=data, anonymous_overlap=loss.intersection(anonymous).area,
                             largest_anonymous=largest.intersection(anonymous).area, loss_partition=partition(loss, copper, backed),
                             largest_prior_partition=partition(largest, copper, backed),
                             retained_only=copper.difference(removed).area,
                             removed_only=removed.difference(copper).area,
                             compared_to_prior=removed.symmetric_difference(baseline).area)
        print(src.name, setting, rows[setting]['loss_partition'], rows[setting]['compared_to_prior'], file=sys.stderr)
    return dict(source=digest(evidence), loaded=loaded, prior_largest=largest.area, results=rows)


if __name__ == '__main__':
    print(json.dumps(score(*map(Path, sys.argv[1:])), indent=2, allow_nan=False))
