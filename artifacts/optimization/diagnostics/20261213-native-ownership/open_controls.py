"""Local cross-layer region and packing regressions."""
from shapely.geometry import box, Point
from open_layers import inspect, rules
from open_packing import packing

area = box(0,0,5,2)
wall = box(2,0,3,2)
left = box(0,0,1,1)
right = box(4,0,5,1)


def screen(inner, via, removed=()):
    model = ('top', [Point(.5,.5),Point(4.5,.5)],
             {'top':(area,{'test':wall}), 'inner':(inner,{})}, (via,{}))
    return inspect(model,set(removed))['status']


assert screen(area,area)=='TWO_VIA_REGION'
assert screen(area,left)=='SEPARATED'
assert screen(area.difference(wall),area)=='SEPARATED'
assert screen(area,left,['test'])=='PLANAR'
assert packing(left,left,2)['status']=='TOO_CLOSE'
assert packing(left,right,2)['status']=='UNRESOLVED'
assert packing(left,Point(),2)['status']=='NO_SITE'
sample = '(unit um)\n    (class D "signal (A)"\n      (circuit (use_via Via[0-3]_420:200_um) (use_layer F.Cu B.Cu))\n      (rule (width 160) (clearance 125))'
assert rules(sample,'signal (A)')['gap']==.125
for bad in (sample.replace('unit um','unit mm'),sample.replace('420:200','100:200'),
            sample+'\n'+sample,sample.replace('(A)','(B)')):
    try:
        rules(bad,'signal (A)')
    except ValueError:
        continue
    raise AssertionError('invalid DSN accepted')
print('cross-layer controls passed')
