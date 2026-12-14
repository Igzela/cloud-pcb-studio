"""Enumerate every four-object local power relaxation without changing via rules."""
from pathlib import Path
import json
import sys
from math import comb
from open_shadow import screen, factory


def run(root,folder,q):
    layers,packing = [folder/f'open_{s}{q}.json' for s in ('layers','packing')]
    report = screen(root,layers,packing,factory,sizes=(4,))
    for gap,data in report['results'].items():
        tests = data['tests'][4]
        if tests['tested']!=comb(len(data['objects'])-1,4):
            raise ValueError('missing trial')
        trials = []
        for hit in tests.pop('hits'):
            options = hit['return_check']['options']
            counts = {layer:[row['witness']['counts'] for row in group]
                      for layer,group in options.items()}
            trials.append(dict(keys=hit['omitted'], counts=counts))
        tests['packing_hits'] = trials
        tests['unresolved'] = [trial['keys'] for trial in trials if any(
            c['unresolved'] for group in trial['counts'].values() for c in group)]
    return report


if __name__=='__main__':
    print(json.dumps(run(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3])),indent=2,allow_nan=False))
