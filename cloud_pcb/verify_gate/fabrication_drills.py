"""Cross-check native solver Excellon holes and slots against the KiCad board."""

import hashlib
import math
import re
import warnings
from collections import Counter, defaultdict

from gerbonara.excellon import ExcellonFile
from gerbonara.graphic_objects import Flash, Line
from gerbonara.utils import MM
from kiutils.board import Board
from kiutils.items.brditems import Via
from kiutils.utils.sexpr import parse_sexp

from cloud_pcb.general_solver.geometry import drill_centerline

FABRICATION_DRILL_GATE = 'fabrication_drills_match'
FABRICATION_DRILL_ARTIFACTS = dict(board='routed.kicad_pcb', PTH='gerbers/PTH.drl', NPTH='gerbers/NPTH.drl')


def audit_fabrication_drill_files(board_path, pth_path, npth_path, *, y_flip_mm):
    """Reconcile the serialized inputs and report unreadable evidence as UNKNOWN."""
    try:
        board_bytes, pth_bytes, npth_bytes = (path.read_bytes() for path in (board_path, pth_path, npth_path))
        root = parse_sexp(board_bytes.decode('utf-8'))
        if not isinstance(root, list) or not root or root[0] != 'kicad_pcb':
            raise ValueError('Expected a KiCad PCB S-expression')
        board = Board.from_sexpr(root)
        copper = [layer.name for layer in board.layers if layer.name.endswith('.Cu')]
        report = audit_fabrication_drills(
            board, _parse_fabrication_drill_file(pth_bytes.decode('utf-8'), pth_path, 'PTH', copper),
            _parse_fabrication_drill_file(npth_bytes.decode('utf-8'), npth_path, 'NPTH', copper),
            y_flip_mm=float(y_flip_mm),
        )
    except Exception as exc:
        # KiUtils also raises plain Exception for malformed files.
        return dict(status='UNKNOWN', passed=False, error=f'{type(exc).__name__}: {exc}')
    input_sha256 = {name: hashlib.sha256(content).hexdigest() for name, content in
                    zip(FABRICATION_DRILL_ARTIFACTS, (board_bytes, pth_bytes, npth_bytes), strict=True)}
    return dict(status='PASS' if report['passed'] else 'FAIL', input_sha256=input_sha256, **report)


def read_fabrication_drill_file(path):
    """Require complete native XNC framing, including on a zero-hole layer."""
    return _parse_fabrication_drill_file(path.read_text(encoding='utf-8'), path)


def _kicad_metric_drills(data, commands, path, group, copper):
    """Validate KiCad's absolute decimal hits and single straight slots before adapting G90."""
    def require(ok):
        if not ok:
            raise ValueError(f'{path.name}: unsupported or ambiguous KiCad drill syntax')

    comments = [line.strip() for line in data.splitlines() if line.lstrip().startswith(';')]
    functions = [line for line in comments if 'TF.FileFunction' in line]
    require(len(functions) == 1)
    match = re.fullmatch(r'; #@! TF.FileFunction,(Plated|NonPlated),1,([1-9][0-9]*),(PTH|NPTH)', functions[0])
    require(match is not None)
    role, last_layer, label = match.groups()
    if copper is not None:
        # KiCad FileFunction counts copper layers from 1, not the numeric B.Cu ID.
        require(len(copper) >= 2 and len(set(copper)) == len(copper))
        require(copper[0] == 'F.Cu' and copper[-1] == 'B.Cu')
        if last_layer != str(len(copper)):
            raise ValueError(f'{path.name}: drill span 1-{last_layer} disagrees with {len(copper)} copper layers')
    require(role == ('Plated' if label == 'PTH' else 'NonPlated'))
    require(group is None or group == label)
    for line in comments:
        if 'TA.AperFunction' in line:
            require(line.startswith(f'; #@! TA.AperFunction,{role},{label},'))
    require([line for line in comments if line.startswith('; FORMAT=')] ==
            ['; FORMAT={-:-/ absolute / metric / decimal}'])
    require(commands[:3] == ['M48', 'FMAT,2', 'METRIC'] and commands.count('%') == 1)
    split = commands.index('%')
    require(commands[split:split + 3] == ['%', 'G90', 'G05'] and commands[-1] == 'M30')
    tools = set()
    for line in commands[3:split]:
        tool = re.fullmatch(r'(T[1-9][0-9]*)C([0-9]+\.[0-9]+)', line)
        require(tool and tool[1] not in tools and 0 < float(tool[2]) < math.inf)
        tools.add(tool[1])
    xy = r'X(-?[0-9]+\.[0-9]+)Y(-?[0-9]+\.[0-9]+)'
    selected = False
    expected = []
    normalized = []
    body = iter(commands[split + 3:-1])
    for line in body:
        if line in tools:
            selected = True
            normalized.append(line)
            continue
        require(selected)
        if re.fullmatch(xy, line):
            normalized.append(line)
            expected.append(Flash)
            continue
        if line.startswith('G00'):
            start = line[3:]
            require(next(body, None) == 'M15')
            cut = next(body, '')
            require(cut.startswith('G01') and next(body, None) == 'M16')
            end = cut[3:]
        else:
            start, sep, end = line.partition('G85')
            require(sep)
        require(next(body, None) == 'G05')
        first, last = re.fullmatch(xy, start), re.fullmatch(xy, end)
        require(first and last and tuple(map(float, first.groups())) != tuple(map(float, last.groups())))
        # Gerbonara has no inline G85 reader. KiCad's route export uses
        # exactly this single tool-down segment for the same two endpoints.
        normalized.extend(['G00' + start, 'M15', 'G01' + end, 'M16', 'G05'])
        expected.append(Line)
    # Gerbonara expects absolute mode before the end of the header.
    lines = data.splitlines()
    markers = [i for i, line in enumerate(lines) if line.strip() == '%']
    require(len(markers) == 1)
    header = lines[:markers[0]]
    return '\n'.join([*header, 'G90', '%', 'G05', *normalized, 'M30', '']), expected


def _parse_fabrication_drill_file(data, path, group=None, copper=None):
    commands = [line.partition(';')[0].strip() for line in data.splitlines()]
    commands = [command for command in commands if command]
    expected = None
    if commands[:2] == ['M48', 'FMAT,2']:
        data, expected = _kicad_metric_drills(data, commands, path, group, copper)
    elif (len(commands) < 4 or commands[0] != 'M48' or '%' not in commands
            or commands[-1] != 'M30' or not commands[1].startswith(('METRIC', 'INCH'))):
        raise ValueError(f'{path.name}: missing native XNC header or end-of-program command')
    with warnings.catch_warnings():
        warnings.simplefilter('error', SyntaxWarning)
        try:
            parsed = ExcellonFile.from_string(data, filename=path)
            if expected is not None and [type(obj) for obj in parsed.objects] != expected:
                raise ValueError(f'{path.name}: incomplete KiCad drill parsing')
            return parsed
        except (SyntaxError, SyntaxWarning) as exc:
            raise ValueError(f'{path.name}: {exc}') from exc


def _drill_key(diameter, start, end):
    values = (diameter, *start, *end)
    if not all(math.isfinite(value) for value in values) or diameter <= 0:
        raise ValueError('non-finite drill geometry or non-positive diameter')
    # Native XNC stores 5 decimal places in mm. Compare physical tool and
    # coordinates at that resolution, ignoring slot direction and file order.
    width, x1, y1, x2, y2 = (round(float(f'{value:.5f}') * 100000) for value in values)
    if width == 0:
        raise ValueError('drill diameter below the XNC grid')
    return width, *sorted(((x1, y1), (x2, y2)))


def _describe(key):
    diameter, start, end = key
    return {'diameter_mm': diameter / 100000,
            'start_mm': [value / 100000 for value in start],
            'end_mm': [value / 100000 for value in end]}


def audit_fabrication_drills(board, plated, unplated, *, y_flip_mm):
    """Measure both drill files separately and reconcile their exact geometry."""
    if not math.isfinite(y_flip_mm):
        raise ValueError('non-finite board coordinate transform')
    expected = {True: defaultdict(list), False: defaultdict(list)}
    issues = []

    def add_expected(is_plated, source, geometry):
        diameter, start, end = geometry
        if end is None:
            end = start
        try:
            key = _drill_key(diameter, (start[0], y_flip_mm - start[1]), (end[0], y_flip_mm - end[1]))
        except ValueError as exc:
            issues.append({'source': source, 'reason': str(exc)})
        else:
            expected[is_plated][key].append(source)

    for footprint in board.footprints:
        for pad in footprint.pads:
            if pad.type not in ('thru_hole', 'np_thru_hole') and pad.drill is None:
                continue
            source = {'refdes': footprint.properties.get('Reference'), 'pad': pad.number}
            if pad.type not in ('thru_hole', 'np_thru_hole') or pad.drill is None:
                issues.append({'source': source, 'reason': 'missing or unsupported pad drill'})
                continue
            add_expected(pad.type == 'thru_hole', source, drill_centerline(footprint, pad))
    for item in board.traceItems:
        if isinstance(item, Via):
            point = (float(item.position.X), float(item.position.Y))
            source = {'via_xy_mm': list(point), 'net_number': item.net}
            if set(item.layers) != {'F.Cu', 'B.Cu'}:
                issues.append({'source': source, 'reason': 'non-through via requires a separate drill group'})
                continue
            add_expected(True, source, (float(item.drill), point, point))

    groups = {}
    for label, drill_file, is_plated in (('PTH', plated, True), ('NPTH', unplated, False)):
        actual = Counter()
        for index, obj in enumerate(drill_file.objects):
            try:
                if isinstance(obj, Flash):
                    start = end = (MM(obj.x, obj.unit), MM(obj.y, obj.unit))
                elif isinstance(obj, Line):
                    start = (MM(obj.x1, obj.unit), MM(obj.y1, obj.unit))
                    end = (MM(obj.x2, obj.unit), MM(obj.y2, obj.unit))
                else:
                    raise ValueError('unsupported Excellon drill object')
                tool = obj.aperture
                if tool.plated is not None and tool.plated != is_plated:
                    raise ValueError('explicit plating disagrees with drill file group')
                actual[_drill_key(MM(tool.diameter, tool.unit), start, end)] += 1
            except (AttributeError, TypeError, ValueError) as exc:
                issues.append({'source': {'file': label, 'object': index}, 'reason': str(exc)})

        expected_counts = Counter({key: len(sources) for key, sources in expected[is_plated].items()})
        missing = [{'drill': _describe(key), 'count': count, 'sources': expected[is_plated][key]}
                   for key, count in sorted((expected_counts - actual).items())]
        unexpected = [{'drill': _describe(key), 'count': count}
                      for key, count in sorted((actual - expected_counts).items())]
        groups[label] = {'expected_count': expected_counts.total(), 'observed_count': len(drill_file.objects),
                         'missing': missing, 'unexpected': unexpected}
    passed = not issues and all(not group['missing'] and not group['unexpected'] for group in groups.values())
    return {'passed': passed, 'groups': groups, 'issues': issues}
