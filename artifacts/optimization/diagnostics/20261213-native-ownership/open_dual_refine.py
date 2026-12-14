"""Separate individual obstacles on unresolved nets. Indices refer to release.reconnect."""
from functools import partial
import json
from pathlib import Path
import sys
from open_dual_release import sweep, evaluate, require
from ownership import digest


if __name__=='__main__':
    root,folder,q = sys.argv[1:]
    source = Path(folder)/f'open_dual_release{q}.json'
    release = json.loads(source.read_text())
    targets = {t['net'] for row in release['results'] for t in row['trials']
               if any(r['reason']=='UNKNOWN' for r in t['result']['records'])}
    require(targets,'no unresolved branches')
    report = evaluate(Path(root),Path(folder),int(q),partial(sweep,targets=targets))
    require(release['source']==report['source'],'path drift')
    for old,new in zip(release['results'],report['results'],strict=True):
        require(old['control']==json.loads(json.dumps(new['control'])),'control drift')
    print(json.dumps(dict(**report,release=digest(source)),indent=2,allow_nan=False))
