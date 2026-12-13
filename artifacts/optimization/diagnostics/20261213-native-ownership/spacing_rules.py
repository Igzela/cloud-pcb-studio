"""KiCad 9 scratch-project clearance observation only, never a design contract."""
import hashlib
import json
import math
from pathlib import Path


def _unique(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError(f'duplicate project field {key}')
        obj[key] = value
    return obj


def _mm(value):
    if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
        raise ValueError('invalid clearance in mm')
    return value


def _default(raw, name):
    """Accept only the generated single-class profile. No DRC-rule evaluation."""
    try:
        obj = json.loads(raw, object_pairs_hook=_unique, parse_constant=_invalid_constant)
        if obj['meta'] != {'version': 3, 'filename': name}:
            raise ValueError('unknown project source')
        net = obj['net_settings']
        if (net['meta'] != {'version': 4}
                or set(net) - {'classes','meta','net_colors','netclass_assignments','netclass_patterns'}
                or net['netclass_assignments'] not in (None, {})
                or net['netclass_patterns'] != []):
            raise ValueError('unsupported net class assignment or pattern')
        classes = net['classes']
        if not isinstance(classes, list) or len(classes) != 1 or classes[0]['name'] != 'Default':
            raise ValueError('requires only Default')
        if set(classes[0]) - {'name','clearance','priority','bus_width','diff_pair_gap',
                              'diff_pair_via_gap','diff_pair_width','line_style','microvia_diameter',
                              'microvia_drill','pcb_color','schematic_color','track_width',
                              'via_diameter','via_drill','wire_width'}:
            raise ValueError('unsupported class fields')
        settings = obj['board']['design_settings']
        # defaults.zones.min_clearance is for creating zones, not a board minimum.
        if (settings['meta'] != {'version': 2} or settings['drc_exclusions'] != []
                or settings['rule_severities']['clearance'] != 'error'
                or _mm(settings['rules']['min_clearance']) != 0):
            raise ValueError('unsupported board minimum or DRC override')
        for section in (obj, obj['board'], settings, settings['rules']):
            if any(k in section for k in ('custom_rules','overrides','net_classes','rule_overrides')):
                raise ValueError('unsupported project overrides')
        return _mm(classes[0]['clearance'])
    except (KeyError, TypeError, OverflowError, AttributeError) as exc:
        raise ValueError('incomplete or malformed KiCad project') from exc


def _invalid_constant(token):
    raise ValueError(f'invalid JSON number {token}')


def _check_board(raw):
    from kiutils.utils.sexpr import parse_sexp
    try:
        root = parse_sexp(raw.decode('utf8'))
    except Exception as exc:
        raise ValueError('cannot parse scratch input') from exc
    if not root or root[0] != 'kicad_pcb':
        raise ValueError('invalid scratch input')
    def visit(node, parent):
        if not isinstance(node, list) or not node:
            return
        if (node[0] in ('net_class','netclass','local_clearance','clearance_override')
                or (node[0]=='clearance' and parent!='connect_pads')):
            raise ValueError('local or embedded clearance override')
        for child in node[1:]:
            if isinstance(child,list):
                visit(child,node[0])
    visit(root,None)


def read_spacing(folder, zone_mm):
    """Return the observed max(class, zone). Missing/ambiguous evidence raises ValueError."""
    folder = Path(folder)
    projects = {}
    hashes = {}
    try:
        _mm(zone_mm)
        for path in folder.iterdir():
            if path.suffix.lower() in ('.kicad_dru','.pro'):
                raise ValueError('external project or custom rules present')
            if path.suffix.lower() != '.kicad_pro':
                continue
            if path.name not in ('loaded.kicad_pro','connected.kicad_pro','refilled.kicad_pro') or path.is_symlink():
                raise ValueError('unexpected project source')
            raw = path.read_bytes()
            projects[path.stem] = _default(raw,path.name)
            hashes[path.stem] = hashlib.sha256(raw).hexdigest()
        if 'refilled' not in projects or len(set(projects.values())) != 1:
            raise ValueError('missing refilled project or inconsistent stage clearances')
        board = folder/'input.kicad_pcb'
        if board.is_symlink():
            raise ValueError('indirect board source')
        _check_board(board.read_bytes())
    except (OSError,OverflowError,RecursionError) as exc:
        raise ValueError('scratch rule source unavailable') from exc
    value = projects['refilled']
    return dict(class_mm=value, zone_mm=zone_mm, spacing_mm=max(value,zone_mm),
                config=hashes['refilled'], stage_sha256=dict(sorted(hashes.items())),
                source='temporary_kicad_project', design_contract=False)


def controls():
    """No disk writes. Test the public function with synthetic snapshots."""
    from unittest.mock import patch
    folder = Path('synthetic')
    settings = dict(meta=dict(version=2),drc_exclusions=[],rules=dict(min_clearance=0),
                    defaults=dict(zones=dict(min_clearance=.5)),rule_severities=dict(clearance='error'))
    net = dict(meta=dict(version=4),classes=[dict(name='Default',clearance=.2)],
               netclass_assignments=None,netclass_patterns=[])
    def config(stage='refilled',classes=net,rules=settings):
        return json.dumps(dict(meta=dict(filename=stage+'.kicad_pro',version=3),
                               net_settings=classes,board=dict(design_settings=rules))).encode()
    samples = {folder/'input.kicad_pcb':b'(kicad_pcb (zone (connect_pads yes (clearance 0.16))))',
               folder/'refilled.kicad_pro':config()}
    def test(files,zone=.16):
        with patch.object(Path,'iterdir',lambda self:iter(files)), \
             patch.object(Path,'is_symlink',lambda self:False), \
             patch.object(Path,'read_bytes',lambda self:files[self]):
            return read_spacing(folder,zone)
    assert test(samples)['spacing_mm']==.2
    assert test(samples,.22)['spacing_mm']==.22
    assert not test({**samples,folder/'loaded.kicad_pro':config('loaded')})['design_contract']
    bad = [config(classes=dict(net,classes=net['classes']*2)),
           config(classes=dict(net,classes=[dict(name='Custom',clearance=.2)])),
           config(classes=dict(net,netclass_patterns=[{'pattern':'*'}])),
           config(classes=dict(net,netclass_assignments={'VCC':'Default'})),
           config(rules=dict(settings,rules=dict(min_clearance=.3))),
           config(rules=dict(settings,drc_exclusions=['item'])),
           config('wrong'),b'{}',b'{',config().replace(b'"clearance": 0.2',b'"clearance": 1,"clearance": 0.2')]
    bad.extend(config(classes=dict(net,classes=[dict(name='Default',clearance=v)]))
               for v in (True,-.1,'0.2',None,float('nan'),float('inf')))
    cases = [({**samples,folder/'refilled.kicad_pro':v},.16) for v in bad]
    cases.extend([(samples,v) for v in (-1,None,False,float('nan'),float('inf'))])
    cases.extend([({folder/'loaded.kicad_pro':config('loaded')},.16),
                  ({**samples,folder/'input.kicad_pro':config('input')},.16),
                  ({**samples,folder/'input.kicad_dru':b''},.16),
                  ({**samples,folder/'input.kicad_pcb':b'(kicad_pcb (pad (clearance 0.4)))'},.16),
                  ({**samples,folder/'connected.kicad_pro':config('connected').replace(b'0.2',b'0.3')},.16)])
    for i,(files,zone) in enumerate(cases):
        try:
            test(files,zone)
        except ValueError:
            continue
        raise AssertionError(f'accepted negative case {i}')
    return dict(valid=3,rejected=len(cases))


if __name__=='__main__':
    import sys
    print(json.dumps(controls()))
    for path in sys.argv[1:]:
        print(path,json.dumps(read_spacing(path,.16),sort_keys=True))
