"""Replay the open-net guard on hash-matched native refills, not a full promotion."""
import json
from pathlib import Path
import sys

from kiutils.board import Board
from cloud_pcb.general_solver.optimization import _compare_open_nets
from cloud_pcb.verify_gate.serialized_electrical import recheck_electrical
from ownership import digest
from stitch_anchor import require


def replay(folder, manifest, audit):
    report = json.loads(audit.read_text())
    require(report['edits'] == digest(manifest), 'wrong edit manifest')
    edits = json.loads(manifest.read_text())
    sources = {'control': edits['control'], **{r['layer']: r['source'] for r in edits['results']}}
    require(set(sources) == set(report['results']), 'arm inventory changed')
    measurements = {}
    for arm, sha in sources.items():
        row = report['results'][arm]
        path = folder / arm / 'base-remove' / 'filled.kicad_pcb'
        require(row['terminals']['status'] == 'PASS', 'unchecked terminal inventory')
        require(sha == row['source'] == digest(path.with_name('input.kicad_pcb')), 'wrong input')
        require(row['filled'] == digest(path), 'wrong saved board')
        claims = dict(lvs_opens=row['opens'], lvs_shorts=row['shorts'], via_in_pad_violations=row['via_in_pad'])
        check = recheck_electrical(Board.from_file(str(path)), claims)
        require(check['status'] == 'FAIL' and not check['mismatches'], 'unexpected LVS result')
        require(len(check['lvs_opens']) == 1 and not check['lvs_shorts'], 'not a neutral-count trial')
        measurements[arm] = dict(values=dict(opens=len(check['lvs_opens'])), serialized_electrical=check)
    changes = {}
    for arm, measurement in measurements.items():
        regressions, invalid = [], []
        _compare_open_nets(arm, measurements['control'], measurement, regressions, invalid)
        require(not invalid and len(regressions) == int(arm != 'control'), 'unexpected comparison')
        changes[arm] = regressions
    return dict(audit=digest(audit), regressions=changes)


if __name__ == '__main__':
    print(json.dumps(replay(*map(Path, sys.argv[1:])), indent=2))
