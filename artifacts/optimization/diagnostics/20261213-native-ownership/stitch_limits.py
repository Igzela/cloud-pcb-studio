"""KiCad scratch-project rule limits, not a board-house profile."""
from decimal import Decimal
from pathlib import Path
import json
import math

from spacing_rules import _check_board, _default, _mm
from stitch_anchor import require
from ownership import digest


def limits(raw, zone):
    gap = max(_default(raw, 'filled.kicad_pro'), _mm(zone))
    doc = json.loads(raw)
    profile, = doc['net_settings']['classes']
    settings = doc['board']['design_settings']
    severity = settings['rule_severities']
    for key in ('annular_width','copper_edge_clearance','drill_out_of_range','hole_clearance','hole_to_hole'):
        require(severity.get(key) in ('warning','error'), 'ignored or missing rule: '+key)

    def dimension(obj,key):
        val = _mm(obj.get(key))
        require(0 < val <= 100 and math.isfinite(val), 'invalid '+key)
        return Decimal(str(val))

    rules = settings['rules']
    size = dimension(profile,'via_diameter')
    drill = dimension(profile,'via_drill')
    ring = (size-drill)/2
    require(size >= dimension(rules,'min_via_diameter'), 'undersized via')
    require(drill >= dimension(rules,'min_through_hole_diameter'), 'undersized drill')
    require(ring >= dimension(rules,'min_via_annular_width'), 'annular margin too small')
    edge = dimension(rules,'min_copper_edge_clearance')
    hole_gap = dimension(rules,'min_hole_clearance')
    drill_gap = dimension(rules,'min_hole_to_hole')
    # The same conservative obstruction union contains both drill and copper
    # extents, so enforce both radii against it, including pad to existing drill.
    keep = max(size/2+max(Decimal(str(gap)),hole_gap),drill/2+drill_gap)
    return dict(size=float(size),drill=float(drill),ring=float(ring),gap=gap,
                edge=float(edge),hole_clearance=float(hole_gap),hole_to_hole=float(drill_gap),
                edge_radius=float(size/2+edge),obstacle_radius=float(keep))


def read_limits(control, source, isolation, zone):
    manifest=json.loads(isolation.read_text())['results']['base']['arms']['remove']['files']
    for name in ('filled.kicad_pcb','filled.kicad_pro'):
        require(digest(control/name)==manifest[name], 'changed '+name)
    for folder in (control,source):
        for p in folder.iterdir():
            if p.suffix.lower() in ('.kicad_dru','.pro'):
                raise ValueError('unsupported rule sidecar')
    for p in (source/'loaded.kicad_pcb',control/'filled.kicad_pcb'):
        _check_board(p.read_bytes())
    project=control/'filled.kicad_pro'
    result=limits(project.read_bytes(),zone)
    original=source/'loaded.kicad_pro'
    raw=original.read_bytes()
    _default(raw,original.name)
    doc=json.loads(raw)
    doc['meta']['filename']=project.name
    require(result==limits(json.dumps(doc).encode(),zone),'scratch rules changed')
    return dict(result,project=digest(project),original=digest(original))
