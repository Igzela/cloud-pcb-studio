"""Local, read-only KiCad diagnostics. No solver or baseline changes."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile

from defusedxml import ElementTree
from kiutils.utils.sexpr import parse_sexp


def partitions(path):
    root = ElementTree.parse(path, forbid_dtd=True).getroot()
    if root.tag != 'export' or len(root.findall('nets')) != 1:
        raise ValueError('expected one KiCad nets section')
    groups = set()
    seen = set()
    for net in root.find('nets'):
        if net.tag != 'net' or not len(net):
            raise ValueError('missing net endpoints')
        group = set()
        for node in net:
            pin = (node.get('ref'), node.get('pin'))
            if node.tag != 'node' or not all(v and v.strip() == v for v in pin):
                raise ValueError('invalid terminal')
            if pin in seen:
                raise ValueError('repeated terminal')
            seen.add(pin)
            group.add(pin)
        groups.add(tuple(sorted(group)))
    if not groups:
        raise ValueError('empty connectivity')
    return groups


def compare(before, after):
    a, b = partitions(before), partitions(after)
    return dict(equivalent=a == b, removed_groups=len(a-b), added_groups=len(b-a))


def children(node, name):
    return [x for x in node[1:] if isinstance(x, list) and x and x[0] == name]


def field(node, name):
    value, = children(node, name)
    return value[1:]


def point(node, name):
    x, y = map(float, field(node, name))
    if not all(map(math.isfinite, (x, y))):
        raise ValueError('non-finite coordinate')
    return complex(x, y)


def length(track):
    start, end = point(track, 'start'), point(track, 'end')
    if track[0] == 'segment':
        return abs(end-start)
    mid = point(track, 'mid')
    # The inscribed angle at mid subtends the complementary arc.
    z = (start-mid).conjugate() * (end-mid)
    if z.imag == 0:
        raise ValueError('degenerate arc')
    radius = abs(end-start) * abs(z) / (2 * abs(z.imag))
    return 2 * radius * math.atan2(abs(z.imag), -z.real)


def review_boxes(boxes, gap_mm):
    """Check rendered annotation envelopes per sheet, in drawing coordinates."""
    if type(gap_mm) not in (int, float) or not math.isfinite(gap_mm) or gap_mm < 0:
        raise ValueError('invalid annotation gap')
    previous = {}
    findings = []
    for index, entry in enumerate(boxes):
        sheet = entry['sheet']
        x0, y0, x1, y1 = entry['bounds_mm']
        if (not isinstance(sheet, str) or not sheet.strip()
                or not all(type(v) in (int, float) and math.isfinite(v) for v in (x0, y0, x1, y1))
                or x0 >= x1 or y0 >= y1):
            raise ValueError('invalid rendered bounds')
        for other, a, b, c, d in previous.setdefault(sheet, []):
            dx, dy = max(x0-c, a-x1), max(y0-d, b-y1)
            if (dx <= 0 and dy <= 0) or math.hypot(max(0, dx), max(0, dy)) < gap_mm:
                findings.append([other, index])
        previous[sheet].append((index, x0, y0, x1, y1))
    if not previous:
        raise ValueError('no rendered annotations')
    return dict(conflicts=findings)


def metrics(path, surface_only=()):
    root, = parse_sexp('(' + path.read_text(encoding='utf-8') + ')')
    if root[0] != 'kicad_pcb':
        raise ValueError('expected KiCad PCB')
    pads = Counter()
    static_copper = Counter()
    for poly in children(root, 'gr_poly'):
        layer, = field(poly, 'layer')
        if layer.endswith('.Cu'):
            static_copper[layer] += 1
    for fp in children(root, 'footprint') + children(root, 'module'):
        for pad in children(fp, 'pad'):
            if pad[2] == 'smd':
                copper, = [layer for layer in field(pad, 'layers') if layer.endswith('.Cu')]
                if copper not in ('F.Cu', 'B.Cu'):
                    raise ValueError('ambiguous SMD copper')
                pads[copper] += 1
    names = {}
    for net in children(root, 'net'):
        if len(net) == 3:
            if net[1] in names:
                raise ValueError('duplicate net id')
            names[net[1]] = net[2]
    totals = Counter()
    seen = set()
    violations = 0
    for track in children(root, 'segment') + children(root, 'arc'):
        layer, = field(track, 'layer')
        totals[layer] += length(track)
        if surface_only:
            key, = field(track, 'net')
            name = names[key] if isinstance(key, int) else key
            seen.add(name)
            if name in surface_only and layer not in ('F.Cu', 'B.Cu'):
                violations += 1
    return dict(static_polygons=dict(static_copper), track_mm=dict(totals), vias=len(children(root, 'via')),
                smd_pads=dict(pads), inner_track_violations=violations,
                unmatched_surface_nets=len(set(surface_only)-seen))


def delta(before, after):
    a, b = metrics(before), metrics(after)
    return dict(vias=b['vias']-a['vias'], track_mm={
        layer: b['track_mm'].get(layer, 0)-a['track_mm'].get(layer, 0)
        for layer in sorted(a['track_mm'].keys() | b['track_mm'].keys())})


def drc(path):
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / 'report.json'
        # KiCad can write project-local preferences even without --save-board.
        target = Path(tmp) / path.name
        shutil.copyfile(path, target)
        for ext in ('.kicad_pro', '.kicad_dru'):
            sidecar = path.with_suffix(ext)
            if sidecar.is_file():
                shutil.copyfile(sidecar, target.with_suffix(ext))
        proc = subprocess.run(['kicad-cli', 'pcb', 'drc', '--format', 'json',
                               '--exit-code-violations', '--output', str(report),
                               str(target)], capture_output=True, timeout=180)
        if proc.returncode not in (0, 5):
            raise RuntimeError(f'DRC failed with code {proc.returncode}')
        result = json.loads(report.read_text(encoding='utf-8'))
        for key in ('violations', 'unconnected_items'):
            if not isinstance(result.get(key), list):
                raise ValueError('incomplete DRC report')
        return result, proc.returncode


def erc(path):
    """Use the native schematic hierarchy so relative child sheets resolve."""
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / 'erc.json'
        proc = subprocess.run(['kicad-cli', 'sch', 'erc', '--format', 'json',
                               '--exit-code-violations', '--output', str(report),
                               str(path.resolve())], capture_output=True, timeout=180)
        if proc.returncode not in (0, 5):
            raise RuntimeError(f'ERC failed with code {proc.returncode}')
        result = json.loads(report.read_text(encoding='utf-8'))
        sheets = result.get('sheets')
        if not isinstance(sheets, list) or not sheets or any(
                not isinstance(sheet.get('violations'), list) for sheet in sheets):
            raise ValueError('incomplete ERC report')
        return result, bool(proc.returncode or any(s['violations'] for s in sheets))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    for name in ('netlists', 'delta', 'metrics', 'drc', 'erc', 'annotations'):
        command = modes.add_parser(name)
        command.add_argument('input', type=Path)
        if name in ('netlists', 'delta'):
            command.add_argument('after', type=Path)
        if name == 'annotations':
            command.add_argument('--gap-mm', type=float, required=True)
        if name == 'metrics':
            command.add_argument('--surface-only', action='append', default=[])
    args = parser.parse_args()
    if args.mode == 'netlists':
        result = compare(args.input, args.after)
        failed = not result['equivalent']
    elif args.mode == 'annotations':
        result = review_boxes(json.loads(args.input.read_text(encoding='utf-8')), args.gap_mm)
        failed = bool(result['conflicts'])
    elif args.mode == 'metrics':
        result = metrics(args.input, args.surface_only)
        failed = bool(result['inner_track_violations'] or result['unmatched_surface_nets'])
    elif args.mode == 'delta':
        result, failed = delta(args.input, args.after), False
    elif args.mode == 'erc':
        result, failed = erc(args.input)
    else:
        result, code = drc(args.input)
        failed = bool(code or result['violations'] or result['unconnected_items'])
    print(json.dumps(result, allow_nan=False))
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
