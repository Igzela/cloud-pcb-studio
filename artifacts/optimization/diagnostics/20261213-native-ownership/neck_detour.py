"""Diagnostic only. Replace one horizontal segment on a scratch save, preserving both ends."""
import json
import re
import sys
import uuid
from pathlib import Path
from island import digest


def path(flash, line, gap, width):
    if (flash['kind'], line['kind']) != ('Flash', 'Line') or flash['net'] == line['net']:
        raise ValueError('expected opposing pad and stroke')
    (x, y), = flash['axis']
    (a, v), (b, w) = line['axis']
    if v != w or not a < x < b or (v-y)*(width) == 0 or width < 0 or gap < 0:
        raise ValueError('unsupported geometry')
    target = (flash['diameter']+line['diameter'])/2 + 2*gap + width + .03
    shift = round(target-abs(v-y), 6)
    half = 2*width
    if shift <= 0 or x-half-shift <= a or x+half+shift >= b:
        raise ValueError('no deficit or insufficient span')
    u = v + (shift if v > y else -shift)
    return [(a,v), (x-half-shift,v), (x-half,u), (x+half,u), (x+half+shift,v), (b,v)]


def edit(src, evidence, nearby, dest):
    control = json.loads(evidence.read_text())
    assert digest(src) == control['loaded']
    arm = control['results']['base']['arms']['remove']
    ordering = json.loads(nearby.read_text())['candidates']
    flash, line = ordering['64'][:2]
    for candidate in ordering.values():
        assert [x['axis'] for x in candidate[:2]] == [flash['axis'], line['axis']]
    pts = path(flash, line, max(arm['gap'], arm['class_mm']), arm['width'])
    raw = src.read_text()
    def xy(p):
        return ' '.join(f'{x:.6f}'.rstrip('0').rstrip('.') for x in p)
    segments = re.findall(r'\t\(segment\n.*?\n\t\)', raw, re.S)
    start, end = f'(start {xy(pts[0])})', f'(end {xy(pts[-1])})'
    original, = [s for s in segments if start in s and end in s and '(layer "In2.Cu")' in s]
    assert '(locked' not in original and f"(width {line['diameter']})" in original
    net = re.search(r'\(net (\d+)\)', original)[1]
    assert f'(net {net} "{line["net"]}")' in raw
    uid = re.search(r'\(uuid "([^"]+)"\)', original)[1]
    assert raw.count(uid) == 1
    parts = []
    for i, (p, q) in enumerate(zip(pts, pts[1:])):
        segment = original.replace(start, f'(start {xy(p)})').replace(end, f'(end {xy(q)})')
        parts.append(segment.replace(uid, str(uuid.uuid5(uuid.UUID(uid), str(i)))))
    with dest.open('x') as f:
        f.write(raw.replace(original, '\n'.join(parts)))
    print(json.dumps(dict(input=digest(src), output=digest(dest), nearby=digest(nearby),
                          control=digest(evidence), net=line['net'], points=pts), indent=2))


if __name__ == '__main__':
    edit(*map(Path, sys.argv[1:]))
