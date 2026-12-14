from shapely.geometry import LineString, box
from open_reserve import cuts, policy

sample = '(unit um)\n    (class P rail\n      (circuit (use_via Via[0-3]_420:200_um) (use_layer F.Cu In2.Cu B.Cu))\n      (rule (width 300) (clearance 125))'
segments = {'a':[(LineString([(0,0),(1,0)]),.05,'front')],
            'b':[(LineString([(2,0),(1,0)]),.05,'front')]}
selector = policy(sample,64)('rail',list(segments),segments,.125,dict(size=.42))
sites = [box(.4,-.01,.45,.01),box(3,0,4,1),box(6,0,7,1)]
assert selector(sites,.545)['trial'] is None
sites[0] = box(.7,-.1,1.3,.1)
assert selector(sites,.545)['trial'] is not None
sites[0] = box(1.9,-.01,2.1,.01)
assert selector(sites,.545)['areas'][0]==0
print('reservation controls passed')
