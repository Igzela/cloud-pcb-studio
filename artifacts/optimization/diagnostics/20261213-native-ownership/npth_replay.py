"""Compare public serialized boards with two explicitly scoped NPTH screens."""
import json
from pathlib import Path
import sys

from kiutils.utils.sexpr import parse_sexp
from cloud_pcb.verify_gate.npth_tracks import audit_npth_tracks
from ownership import digest


def screen(board):
    report = audit_npth_tracks(board, .50)
    rows = report['violations']
    return dict(sha256=report['board_sha256'], holes=report['holes'], segments=report['segments'],
                issues=report['issues'], min_mm=report['measured_min_mm'],
                overlaps=sum(r['clearance_mm'] < 0 for r in rows),
                below_025=sum(r['clearance_mm'] < .25 for r in rows), below_050=len(rows),
                status_050=report['status'])


def native(folder, saved):
    board = folder/'base-remove/filled.kicad_pcb'
    drc = folder/'drc.json'
    if digest(board) != saved['filled'] or digest(drc) != saved['drc']:
        raise ValueError('refill or DRC hash mismatch')
    root = parse_sexp(board.read_text())
    def nodes(parent, key):
        return [i for i in parent[1:] if isinstance(i, list) and i and i[0] == key]
    def uid(node):
        (field,) = nodes(node, 'uuid')
        return field[1]
    tracks = nodes(root, 'segment')
    footprints = nodes(root, 'footprint')
    report = audit_npth_tracks(board, .25)
    if report['issues']:
        raise ValueError(report['issues'])
    computed = []
    for row in report['violations']:
        pad = nodes(footprints[row['footprint_index']], 'pad')[row['pad_index']]
        computed.append(sorted([uid(tracks[row['segment_index']]), uid(pad)]))
    observed = [sorted(i['uuid'] for i in v['items']) for v in json.loads(drc.read_text())['violations']
                if v['type'] == 'hole_clearance' and
                sorted(i['description'].split()[0] for i in v['items']) == ['NPTH', 'Track']]
    if not observed or sorted(computed) != sorted(observed):
        raise ValueError('native object pairs differ')
    return dict(board=saved['filled'], drc=saved['drc'], agreed_pairs=len(observed))


if __name__ == '__main__':
    base, scratch, evidence = map(Path, sys.argv[1:])
    public = {str(i): screen(base/f'case{i}/routed.kicad_pcb') for i in (1,2,3,4,5,10,11)}
    replay = {}
    for q in (16, 64):
        audit = json.loads((evidence/f'open_feed_audit{q}.json').read_text())
        replay[q] = {k:native(scratch/f'partial{q}'/k, v) for k,v in audit['results'].items()}
    print(json.dumps(dict(public=public, replay=replay), indent=2))
