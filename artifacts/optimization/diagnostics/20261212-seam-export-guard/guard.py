"""Deterministic partition of failed join batches, using whole-board exports."""
from collections import defaultdict
import json
from pathlib import Path
import sys

from control import Board, CASES, PRIOR, digest, export

sys.path.insert(0, str(PRIOR))
from merge import Position, shape, unary_union, screen


def check(source, folder):
    control = json.loads((folder/'control.json').read_text())
    ref = control['original']
    if control['source'] != digest(source) or control['copy'] != ref:
        raise ValueError('Unstable control')
    candidates = screen(source)
    board = Board.from_file(str(source))
    original = {i: z.filledPolygons for i, z in enumerate(board.zones)}
    groups = defaultdict(list)
    for row in candidates['candidates']:
        groups[row['zone'], row['layer']].append(row)
    rows = [row for group in groups.values() for row in sorted(group, key=lambda r: -r['edge_mm'])]
    log = []

    def trial(selected, name):
        # Rebuild in canonical order every time, including combinations of adjacent joins.
        for i, zone in enumerate(board.zones):
            zone.filledPolygons = original[i].copy()
        fills = {(i, layer): [p for p in original[i] if p.layer == layer] for i, layer in groups}
        removed = set()
        touched = set()
        for n in sorted(selected):
            row = rows[n]
            key = row['zone'], row['layer']
            touched.add(key)
            parts = fills[key]
            part = parts[row['source']]
            target = parts[row['neighbor']]
            merged = shape(part).union(shape(target))
            if merged.geom_type != 'Polygon' or not merged.is_valid or merged.interiors:
                raise ValueError('Invalid subset')
            from copy import copy
            updated = copy(target)
            updated.coordinates = [Position(X=x, Y=y) for x, y in merged.exterior.coords]
            parts[row['neighbor']] = updated
            zone = board.zones[key[0]]
            zone.filledPolygons = [updated if p is target else p for p in zone.filledPolygons]
            removed.add(id(part))
        for zone in board.zones:
            zone.filledPolygons = [p for p in zone.filledPolygons if id(p) not in removed]
        path = folder/(name+'.kicad_pcb')
        if path.exists():
            raise FileExistsError(path)
        board.to_file(str(path))
        observed = export(path, folder/name)
        changed = [k for k in ref if observed[k] != ref[k]]
        log.append(dict(name=name, selected=sorted(selected), changed=changed, sha256=digest(path),
                        commands=observed))
        if name == 'final':
            saved = Board.from_file(str(path))
            if len(saved.zones) != len(original):
                raise ValueError('Zone inventory changed')
            for i, zone in enumerate(saved.zones):
                layers = {p.layer for p in original[i] + zone.filledPolygons}
                for layer in layers:
                    before, after = [[p for p in polygons if p.layer == layer]
                                     for polygons in (original[i], zone.filledPolygons)]
                    if (i, layer) not in touched:
                        if before != after:
                            raise ValueError('Untouched polygons changed')
                    elif not unary_union(list(map(shape, before))).equals(unary_union(list(map(shape, after)))):
                        raise ValueError('Saved copper changed')
        return changed

    bad = {k for k in ref if control['merged'][k] != ref[k]}
    accepted = {i for i, row in enumerate(rows) if row['layer'] not in bad}
    if trial(accepted, 'rollback'):
        raise ValueError('Whole layer rollback insufficient')
    initial = len(accepted)

    def refine(batch):
        if not batch:
            return
        if not trial(accepted.union(batch), f'test{len(log)}'):
            accepted.update(batch)
        elif len(batch) > 1:
            mid = len(batch)//2
            refine(batch[:mid])
            refine(batch[mid:])

    for layer in sorted(bad):
        refine([i for i, row in enumerate(rows) if row['layer'] == layer])
    if trial(accepted, 'final'):
        raise ValueError('Final verification failed')
    return dict(control=control, invalid=candidates['invalid_zone_layers'], screened=len(rows),
                rollback=initial, retained=len(accepted), rejected=[r for i, r in enumerate(rows)
                if i not in accepted], trials=log)


if __name__ == '__main__':
    run, out = map(Path, sys.argv[1:])
    for case in CASES:
        result = check(run/case/'routed.kicad_pcb', out/case)
        (out/case/'report.json').write_text(json.dumps(result, indent=2)+'\n')
        print(case, result['screened'], result['rollback'], result['retained'], len(result['trials']), flush=True)
