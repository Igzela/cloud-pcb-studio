"""Check native KiCad exposure commands on the integer nanometre grid."""
from pathlib import Path
import re
import sys
import json
from difflib import SequenceMatcher
from hashlib import sha256

def read(path):
    lines = [line for line in path.read_text().splitlines()
             if not line.startswith(('%TF.CreationDate,','G04 Created by KiCad '))]
    if '%FSLAX46Y46*%' not in lines or '%MOMM*%' not in lines:
        raise ValueError('Expected absolute metric nanometre output')
    return lines


def point(line):
    match = re.fullmatch(r'X(-?\d+)Y(-?\d+)D01\*',line)
    if not match:
        raise ValueError(line)
    return tuple(map(int,match.groups()))


def compare(path):
    other = path.parent.parent/'merged'/path.name
    a,b = read(path),read(other)
    result = {'raw_sha256':[sha256(p.read_bytes()).hexdigest() for p in (path,other)]}
    if a == b:
        return dict(result, status='IDENTICAL_EXCEPT_TIME')
    edits = []
    replacements = []
    for tag,i,j,k,m in SequenceMatcher(None,a,b,autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        if tag == "replace" and j-i == m-k:
            replacements.extend(dict(before_nm=point(x),after_nm=point(y)) for x,y in zip(a[i:j],b[k:m],strict=True))
            continue
        if tag != 'delete' or j-i != 1:
            return dict(result,status='UNKNOWN',change=[tag,i,j,k,m])
        start,mid,end = map(point,a[i-1:j+1])
        dx,dy = mid[0]-start[0],mid[1]-start[1]
        ex,ey = end[0]-mid[0],end[1]-mid[1]
        if dx*ex+dy*ey <= 0:
            raise ValueError('Reversed edge')
        edits.append(dict(points_nm=[start,mid,end],triangle_area_nm2=abs(dx*ey-dy*ex)/2))
    return dict(result, status='CHANGED' if replacements or any(row['triangle_area_nm2'] for row in edits)
                else 'COLLINEAR_ONLY', deletions=edits, replacements=replacements)


root = Path(sys.argv[1])
results = {str(p.relative_to(root)):compare(p) for p in sorted(p for p in root.glob('case*/original/*.g*') if p.suffix in {'.gtl','.gbl','.g1','.g2'})}
print(json.dumps(results,indent=2))
