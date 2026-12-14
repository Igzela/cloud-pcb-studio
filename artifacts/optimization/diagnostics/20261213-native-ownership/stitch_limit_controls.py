"""Mutation controls for the narrow scratch-profile reader."""
from copy import deepcopy
from pathlib import Path
import json
import sys
from stitch_limits import limits

doc=json.loads(Path(sys.argv[1]).read_text())


def sample(profile=None,rules=None,severity=None):
    obj=deepcopy(doc)
    obj['net_settings']['classes'][0].update(profile or {})
    settings=obj['board']['design_settings']
    settings['rules'].update(rules or {})
    settings['rule_severities'].update(severity or {})
    return json.dumps(obj).encode()


def reject(raw):
    try:
        limits(raw,.2)
    except ValueError:
        return
    raise AssertionError('invalid control accepted')


assert limits(sample(),.22)['edge_radius']==.8
assert limits(sample(profile=dict(via_diameter=.5)),.22)['ring']==.1
assert limits(sample(rules=dict(min_hole_to_hole=.6)),.22)['obstacle_radius']==.75
assert limits(sample(),.3)['obstacle_radius']==.6
bad=[sample(profile=dict(via_diameter=.49)),sample(profile=dict(via_drill=.29)),
     sample(profile=dict(via_drill=.41)),sample(profile=dict(via_diameter=.3)),
     sample(severity=dict(copper_edge_clearance='ignore')),
     sample(rules=dict(min_via_annular_width=.16))]
for name in ('min_copper_edge_clearance','min_hole_clearance','min_hole_to_hole',
             'min_via_diameter','min_through_hole_diameter','min_via_annular_width'):
    for value in (None,True,-1,0,'0.5',float('nan')):
        bad.append(sample(rules={name:value}))
for raw in bad:
    reject(raw)
print(4,'positive limits and',len(bad),'rejections')
