"""Validate completeness and input identity of a paired native routing diagnostic."""
from hashlib import sha256
import json
from pathlib import Path
import sys

from cloud_pcb.layout_route.dsn_ses_bridge import parse_ses


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check(root):
    previous = Path(__file__).resolve().parent.parent/'20261212-blind-corridors'
    seeds = json.loads((previous/'seed.json').read_text())
    manifest = {}
    for case, rows in seeds.items():
        if not rows:
            continue
        seed, = rows
        folder = root/case
        audit = json.loads((folder/'audit.json').read_text())
        if audit['target'] != seed['net']:
            raise ValueError('target mismatch')
        if not audit['locked']['preserved']['passed']:
            raise ValueError('fixed copper changed')
        for name in ('options.txt', 'diff_pairs.txt'):
            if digest(folder/'source'/name) != digest(folder/'locked'/name):
                raise ValueError('arm inputs differ')
        for arm in ('source','locked'):
            p = folder/arm
            recorded = {line.split()[1]:line.split()[0] for line in (p/'inputs.sha256').read_text().splitlines()}
            if digest(p/'board.dsn') != seed[arm] or recorded != {'board.dsn':seed[arm], 'diff_pairs.txt':digest(p/'diff_pairs.txt')}:
                raise ValueError('design or pair drift')
            if (p/'exit.txt').read_text().strip() != '0':
                raise ValueError('run incomplete')
            native = json.loads((p/'report.json').read_text())
            if native['stats'] != audit[arm]['stats'] or native['stats']['unrouted_ignored_classes']:
                raise ValueError('report mismatch or ignored tasks')
            session = parse_ses(p/'result.ses')
            if not session['segments'] or (arm == 'locked' and seed['net'] in session['routed_net_names']):
                raise ValueError('missing routing or seed repeated by native router')
            for name in ('board.dsn','options.txt','diff_pairs.txt','inputs.sha256','exit.txt','native.log','report.json','result.ses'):
                manifest[str((p/name).relative_to(root))] = digest(p/name)
        manifest[str((folder/'audit.json').relative_to(root))] = digest(folder/'audit.json')
    return manifest


if __name__ == '__main__':
    print(json.dumps(check(Path(sys.argv[1])),sort_keys=True,indent=2))
