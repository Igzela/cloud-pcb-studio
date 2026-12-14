"""Compare both fixed runs without filtering changes to geometric or DRC evidence."""
from pathlib import Path
import json
import sys
from stitch_anchor import require
from ownership import digest

def normalize(data):
    return {k:v for k,v in data.items() if k not in ('files','anchor')}, {
        k:v for k,v in data['anchor'].items() if k not in ('control','trial')}

def compare(a,b):
    def read(rel):
        return [json.loads((folder/rel).read_text()) for folder in (a,b)]
    files = {}
    for path in sorted(a.glob('test*/plan.json')):
        rel = path.relative_to(a)
        lhs,rhs = read(rel)
        require(lhs == rhs, f'different candidate: {rel}')
        files[str(rel)] = digest(path)
        n = rel.parent.name.removeprefix('test')
        if lhs['status'] != 'NO_OVERLAP':
            first,second = read(f'space{n}.json')
            require(first==second,'space changed')
        if lhs['status'] != 'TRIAL':
            continue
        trial = rel.parent/'score.json'
        r,s = read(trial)
        require(normalize(r)==normalize(s), 'geometric or DRC mismatch')
        first,second = read(f'audit{n}.json')
        for audit,folder in [(first,a),(second,b)]:
            require(audit['score']==digest(folder/trial),'audit not bound to score')
            for arm in audit['results'].values():
                arm.pop('board')
        require(first['results']==second['results'], 'LVS or path mismatch')
        files[str(trial)] = [digest(folder/trial) for folder in (a,b)]
    require(len(files)>0 and set(p.parent.name for p in a.glob('test*/plan.json'))==
            set(p.parent.name for p in b.glob('test*/plan.json')), 'case mismatch')
    return files

if __name__=='__main__':
    print(json.dumps(compare(*map(Path,sys.argv[1:])),indent=2))
