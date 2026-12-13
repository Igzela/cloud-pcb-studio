"""Exercise region metadata transitions and disjoint contact classification."""
from shapely.geometry import box
from isolation_cam import labels
from isolation_score import partition

dark = '%TA.AperFunction,Conductor*%'
island = '%TA.AperFunction,NonConductor*%'
net = '%TO.N,REF*%'
clear = '%TD*%'
start = 'G36*'
assert list(labels([dark, net, start, clear, island, start])) == ['REF', None]
assert list(labels([net, dark, start, '%TD.AperFunction*%', dark, start])) == ['REF', 'REF']
for invalid in ([start], [dark, start], [net, island, start], [dark, net, clear, start],
                [net, dark, '%TD.N*%', start], [net, '%TA.AperFunction,Other*%', start]):
    try:
        list(labels(invalid))
    except ValueError:
        continue
    raise AssertionError(invalid)
assert partition(box(0, 0, 3, 1), box(1, 0, 3, 1), box(2, 0, 3, 1)) == {
    'missing': 1, 'backed': 1, 'unbacked': 1}
print('2 state transitions, 6 rejections and 1 area partition passed')
