from neck_detour import path

line = dict(kind='Line', net='A', axis=[[0,0], [4,0]], diameter=.16)
pad = dict(kind='Flash', net='B', axis=[[2,.8]], diameter=.5)
for direction in (-1, 1):
    pts = path(dict(pad, axis=[[2,direction*.8]]), line, .2, .2)
    assert pts[0] == (0,0) and pts[-1] == (4,0)
    assert pts[2][1]*direction < 0
    for (x,y),(a,b) in zip(pts, pts[1:]):
        assert a > x and (y == b or abs(abs(y-b)-(a-x)) < 1e-9)
for p, t in [(dict(pad,net='A'), line), (pad,dict(line,axis=[[0,0],[4,1]])),
             (dict(pad,axis=[[2,2]]),line),(dict(pad,axis=[[.1,.8]]),line)]:
    try:
        path(p, t, .2, .2)
    except ValueError:
        continue
    raise AssertionError('unsafe edit')
print('2 detours, 4 exclusions passed')
