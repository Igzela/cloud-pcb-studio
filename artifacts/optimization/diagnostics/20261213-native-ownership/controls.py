"""Positive, negative and ambiguous changes to net assignment."""
import sys
from pathlib import Path
from ownership import compare,inventory

root=Path(sys.argv[1])
for arm in ('plain-guard','replanned-guard','automatic-guard','around-guard'):
    folder=root/arm
    a,b=[inventory(folder/(name+'.kicad_pcb')) for name in ('input','board')]
    result=compare(a,b)
    print(arm,result['status'],len(result['lost']))
    assert result['status']==('MATCH' if arm in ('plain-guard','replanned-guard') else 'FAIL')
    changed=a.copy()
    first,second=next((p,q) for p in a for q in a if p[1]!=q[1] and p[0]!=q[0])
    changed[first]-=1
    changed[second]-=1
    changed[first[0],second[1]]+=1
    changed[second[0],first[1]]+=1
    assert compare(a,changed)['status']=='FAIL'
    changed[first]+=1
    assert compare(a,changed)['status']=='UNKNOWN'
