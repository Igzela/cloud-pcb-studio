from pathlib import Path
import json
import sys
from shapely.geometry import box
from stitch_plan import choose
from stitch_anchor import check

region = box(0,-2,2,0)
away = box(4,-6,6,-4)
rules = dict(size=.6,edge_radius=.8,obstacle_radius=.55)
assert choose(region,region,away,region,rules)[1]['x'] == 1
assert choose(region,region,away,away,rules)==(0,None)
assert choose(region,region,away,region.difference(box(.9,-1.1,1.1,-.9)),rules)==(0,None)
assert choose(region,region,away,region,dict(rules,edge_radius=1.))==(0,None)
assert choose(region,region,box(1.3,-2,2,0),region,rules)==(0,None)
assert choose(region,region,region,region,rules) == (0,None)
assert choose(region,away,away,region,rules) == (0,None)
assert choose(region,region,away,region,dict(rules,size=2)) == (0,None)
t = Path(sys.argv[1])
co, tr = t/'control/cam', t/'base-remove/cam'
plan = json.loads((t/'plan.json').read_text())
x,y = plan['site']['x'],plan['site']['y']
g = plan['ground']
for args in [(co,co,x,y,g),(tr,co,x,y,g),(co,tr,x+.01,y,g),(co,tr,x,y,g+'-missing')]:
    try:
        check(*args)
    except ValueError as exc:
        print(exc)
    else:
        raise AssertionError('bad witness accepted')
print('8 placement and 4 export controls passed')
