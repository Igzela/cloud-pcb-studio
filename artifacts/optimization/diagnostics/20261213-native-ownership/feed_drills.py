"""Independent via-drill to foreign straight-track distance on saved four-layer trials."""
from collections import Counter
import json
from math import hypot
from pathlib import Path
import sys
from kiutils.utils.sexpr import parse_sexp
from ownership import digest
from stitch_anchor import require


def distance(p, a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    x, y = p[0]-a[0], p[1]-a[1]
    length2 = dx*dx + dy*dy
    t = max(0., min(1., (x*dx+y*dy)/length2)) if length2 else 0.
    return hypot(x-t*dx, y-t*dy)


def compare(folder, row):
    board = folder/'base-remove/filled.kicad_pcb'
    profile = board.with_suffix('.kicad_pro')
    drc = folder/'drc.json'
    require(digest(board)==row['filled'] and digest(drc)==row['drc'], 'input mismatch')
    gap = json.loads(profile.read_text())['board']['design_settings']['rules']['min_hole_clearance']
    require(gap == .25, 'unexpected temporary project profile')
    tracks, vias = {}, {}
    for obj in parse_sexp(board.read_text())[1:]:
        if not isinstance(obj, list):
            continue
        require(obj[0] != 'arc', 'track arc unsupported')
        if obj[0] not in ('segment', 'via'):
            continue
        data = {item[0]: item[1:] for item in obj[1:] if isinstance(item, list)}
        uid, = data['uuid']
        require(uid not in tracks and uid not in vias and data['net'][0] > 0, 'invalid identity')
        if obj[0] == 'via':
            require(data['layers']==['F.Cu','B.Cu'], 'partial via')
            vias[uid] = data
        else:
            tracks[uid] = data
    expected = set()
    for violation in json.loads(drc.read_text())['violations']:
        if violation['type'] != 'hole_clearance':
            continue
        ids = {i['uuid'] for i in violation['items']}
        if sorted(i['description'].split()[0] for i in violation['items']) == ['Track','Via']:
            require(len(ids & vias.keys())==len(ids & tracks.keys())==1, 'unknown DRC item')
            expected.add((next(iter(ids & vias.keys())), next(iter(ids & tracks.keys()))))
    measured = {}
    for vid, via in vias.items():
        for tid, track in tracks.items():
            if via['net'] == track['net']:
                continue
            clearance = distance(via['at'], track['start'], track['end']) - (via['drill'][0]+track['width'][0])/2
            if clearance < gap-1e-9:
                measured[vid, tid] = clearance
    return dict(profile=digest(profile), vias=len(vias), tracks=len(tracks), native=len(expected),
                computed=len(measured), layers=Counter(tracks[t]['layer'][0] for v,t in measured),
                native_only=sorted(expected-measured.keys()),
                computed_only=[[v,t,round(measured[v,t],7)] for v,t in sorted(measured.keys()-expected)])


if __name__ == '__main__':
    root, audit = map(Path, sys.argv[1:])
    print(json.dumps(dict(audit=digest(audit), results={
        k:compare(root/k, row) for k,row in json.loads(audit.read_text())['results'].items()
    }), indent=2))
