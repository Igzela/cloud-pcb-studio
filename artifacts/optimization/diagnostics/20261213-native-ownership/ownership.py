"""Compare trace geometry and net assignment across independent KiCad saves."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from kiutils.board import Board
from kiutils.items.brditems import Segment, Via, Arc


def nm(v):
    return round(v*1_000_000)


def point(p):
    return (nm(p.X),nm(p.Y))


def inventory(path):
    board = Board.from_file(str(path))
    nets = {n.number:n.name for n in board.nets}
    if len(nets)!=len(board.nets) or len(set(nets.values()))!=len(nets):
        raise ValueError('ambiguous net table')
    items = Counter()
    for t in board.traceItems:
        if isinstance(t, Via):
            g = ('via',point(t.position),nm(t.size),nm(t.drill),tuple(sorted(t.layers)))
        elif isinstance(t,(Segment,Arc)):
            g = ('arc' if isinstance(t,Arc) else 'segment',t.layer,nm(t.width),
                 *sorted((point(t.start),point(t.end))))
            if isinstance(t,Arc):
                g += (point(t.mid),)
        else:
            raise ValueError(type(t))
        items[g,nets[t.net]] += 1
    if not items:
        raise ValueError('empty trace inventory')
    return items


def compare(a,b):
    def delta(items):
        return [{'geometry':g,'net':n,'count':c} for (g,n),c in sorted(items.items())]
    def shape(items):
        counts = Counter()
        for (g,n),c in items.items():
            counts[g] += c
        return counts
    status = 'MATCH' if a==b else ('FAIL' if shape(a)==shape(b) else 'UNKNOWN')
    return dict(status=status,count=b.total(),lost=delta(a-b),added=delta(b-a))


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


if __name__=='__main__':
    results = {}
    for folder in map(Path,sys.argv[1:]):
        before = folder/'input.kicad_pcb'
        a = inventory(before)
        row = results[folder.name] = dict(input_sha256=digest(before),count=a.total())
        for stage in ('loaded','connected','refilled'):
            p = folder/(stage+'.kicad_pcb')
            row[stage] = dict(sha256=digest(p),**compare(a,inventory(p)))
            print(folder.name,stage,row[stage]['status'],len(row[stage]['lost']),file=sys.stderr)
    print(json.dumps(results,indent=2))
