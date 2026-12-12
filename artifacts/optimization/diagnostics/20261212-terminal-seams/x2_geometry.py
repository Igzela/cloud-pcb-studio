"""KiCad 9 X2 diagnostic subset. Integer geometry in nm."""
from collections import Counter
import re

from gerbonara.graphic_objects import Flash, Line
from kiutils.items.brditems import Via
from cloud_pcb.general_solver.geometry import drill_centerline


def nm(mm):
    return round(mm * 1_000_000)


def raw_hits(lines, plated, copper):
    """Trace each explicit aperture selection to one flash or a two-point slot."""
    if len(copper) < 2 or len(set(copper)) != len(copper) or copper[0] != 'F.Cu' or copper[-1] != 'B.Cu':
        raise ValueError('ambiguous copper stack')
    prefix = f'Plated,1,{len(copper)},PTH' if plated else f'NonPlated,1,{len(copper)},NPTH'
    header = []
    tools = {}
    if not plated and "%TA.AperFunction,ViaDrill*%" in lines:
        raise ValueError("non-plated via")
    selected = start = None
    hits = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if re.fullmatch(r'G04 [^*%]*\*', line):
            continue
        if not tools:
            if re.fullmatch(r'%TF\.(GenerationSoftware|CreationDate|ProjectId|SameCoordinates),[^*%]+\*%', line):
                continue
            if line.startswith(('%TF.', '%FS', '%MO', '%LP', 'G01')):
                header.append(line)
                continue
        if selected is None and (attr := re.fullmatch(r'%TA[.]AperFunction,(ViaDrill|ComponentDrill)\*%', line)):
            if i + 1 >= len(lines) or lines[i+1] != '%TD*%':
                raise ValueError('incomplete aperture definition')
            tool = re.fullmatch(r'%ADD([1-9]\d{1,2})C,(\d+)\.(\d{6})\*%', lines[i])
            if not tool or tool[1] in tools or int(tool[2]+tool[3]) == 0:
                raise ValueError('invalid or duplicate aperture')
            tools[tool[1]] = (int(tool[2]+tool[3]), attr[1])
            i += 2
            continue
        if start is None:
            if match := re.fullmatch(r'D(\d+)\*', line):
                selected = tools.get(match[1])
                if selected is None:
                    raise ValueError('undeclared aperture')
                continue
            if selected and re.fullmatch(r'%TO\.C,[^*%]+\*%', line):
                continue
        op = re.fullmatch(r'X(-?\d{1,10})Y(-?\d{1,10})D0([123])\*', line)
        if not op or not selected:
            raise ValueError(f'unsupported statement {i}')
        point = int(op[1]), int(op[2])
        if op[3] == '2' and start is None:
            start = point
        elif op[3] == '1' and start is not None and point != start and selected[1] == 'ComponentDrill':
            hits.append((*selected, start, point))
            start = None
        elif op[3] == '3' and start is None:
            hits.append((*selected, point, point))
        else:
            raise ValueError('invalid drill operation')
    if start is not None or (tools and not hits):
        raise ValueError('incomplete geometry')
    kinds = {a == b for _, _, a, b in hits}
    mode = 'Mixed' if len(kinds) == 2 else ('Drill' if True in kinds else 'Rout')
    suffix = ',' + mode if hits else ''
    if header != [f'%TF.FileFunction,{prefix}{suffix}*%', '%TF.FilePolarity,Positive*%',
                  '%FSLAX46Y46*%', '%MOMM*%', '%LPD*%', 'G01*']:
        raise ValueError('unsupported format or inconsistent drill group')
    return hits


def points(obj):
    if type(obj) is Flash:
        return ((nm(obj.x), nm(obj.y)),) * 2
    if type(obj) is Line:
        return (nm(obj.x1), nm(obj.y1)), (nm(obj.x2), nm(obj.y2))
    raise ValueError('unsupported object')


def mismatches(board, plated, unplated):
    """Compare board geometry on the X2 grid, preserving multiplicity and plating."""
    expected, actual = Counter(), Counter()

    def add(pth, width, a, b, role='ComponentDrill'):
        ends = sorted((nm(x), nm(-y)) for x, y in (a, b or a))
        expected[pth, role, nm(width), *ends] += 1

    for fp in board.footprints:
        for pad in fp.pads:
            if pad.type in ('thru_hole', 'np_thru_hole'):
                add(pad.type == 'thru_hole', *drill_centerline(fp, pad))
    for via in board.traceItems:
        if isinstance(via, Via):
            add(True, via.drill, (via.position.X, via.position.Y), None, 'ViaDrill')
    for pth, group in [(True, plated), (False, unplated)]:
        for obj in group.objects:
            role = dict(obj.aperture.attrs)['.AperFunction'][0]
            actual[pth, role, nm(obj.aperture.diameter), *sorted(points(obj))] += 1
    return {name: [{'key': key, 'count': count} for key, count in delta.items()]
            for name, delta in [('missing', expected-actual), ('unexpected', actual-expected)] if delta}
