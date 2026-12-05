"""Replay saved exposed PCB copper through unchanged and experimental Gerber exporters."""
import argparse
import ast
from collections import Counter, defaultdict
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess

from kiutils.board import Board
from shapely.geometry import Polygon
from shapely.ops import unary_union

from cloud_pcb.general_solver import run_blind
from cloud_pcb.verify_gate.fabrication_lands import audit_fabrication_lands
from cloud_pcb.verify_gate.gerber_drc import _gerber_layer_union

MAIN = '0a05ff96b652adcfae841bf46866ed184bd8a090'
EXPORTER = 'cloud_pcb/general_solver/run_blind.py'
RUN = '20261202T171538050000Z-primary-micro-budget-full'
RUN_HASH = 'c2affa4a4a7c5857a64d3e98941e1e8e219149e70cce180356ccc0400b91e43b'
BASELINE_RUN = '20261122T134458373666Z-exact-geometry-and-micro-escape'
BASELINE_HASH = '7309e96543ef15e2d5c2fa1afe3e53f37665e7d9bbe80f76fa3940542f46c418'
CASES = ('case1', 'case2', 'case3', 'case4', 'case5', 'case10', 'case11')
LAYERS = ('F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu')
INNER = ('In1_Cu.gbr', 'In2_Cu.gbr')


def need(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_text())


def verify(root, entry, path):
    name = str(path.relative_to(root))
    need(sha(path) == entry['artifacts'][name], f'changed archived artifact: {name}')
    return path


def entries(root, run, checksum):
    manifest = root / 'artifacts/optimization/runs' / run / 'manifest.json'
    need(sha(manifest) == checksum, f'changed manifest: {run}')
    result = {entry['id']: entry for entry in load(manifest)['cases'] if entry['status'] == 'complete'}
    need(set(result) == set(CASES), 'wrong exposed case set')
    return result


def old_exporter():
    source = subprocess.check_output(['git', 'show', f'{MAIN}:{EXPORTER}'], text=True)
    module = ast.parse(source)
    old = next(node for node in module.body if isinstance(node, ast.FunctionDef)
               and node.name == '_export_blind_gerbers')
    current = ast.parse(Path(EXPORTER).read_text())
    a = {node.name: ast.dump(node) for node in module.body if isinstance(node, ast.FunctionDef)}
    b = {node.name: ast.dump(node) for node in current.body if isinstance(node, ast.FunctionDef)}
    need(a.keys() == b.keys() and [name for name in a if a[name] != b[name]] == [old.name],
         'something besides the experimental exporter changed')
    namespace = dict(vars(run_blind))
    exec(compile(ast.Module(body=[old], type_ignores=[]), EXPORTER, 'exec'), namespace)
    return namespace[old.name]


def copper(board):
    pieces = defaultdict(list)
    for zone in board.zones:
        if not zone.keepoutSettings:
            for fill in zone.filledPolygons:
                polygon = Polygon([(point.X, point.Y) for point in fill.coordinates])
                need(polygon.is_valid, 'invalid archived zone polygon')
                pieces[fill.layer].append(polygon)
    need(set(pieces) == set(LAYERS), 'missing archived copper fill')
    return {layer: unary_union(polygons) for layer, polygons in pieces.items()}


def edge_distance(loop, directory):
    return {name: round(loop.distance(_gerber_layer_union(directory / name)[0]), 4) for name in INNER}


def compact(evidence):
    return dict(status=evidence['status'], issues=evidence['issues'], hashes=evidence['sha256'],
                layers={layer: dict(expected=data['expected_count'], matched=data['matched_count'],
                                    findings=dict(Counter(row['reason'] for row in data['findings'])))
                        for layer, data in evidence['layers'].items()})


def negative_control(board, folder, output, H, old_evidence):
    destination = output / 'omitted-land'
    shutil.copytree(folder, destination)
    path = destination / INNER[0]
    raw = path.read_bytes()
    flashes = defaultdict(list)
    for match in re.finditer(rb'^X(-?\d+)Y(-?\d+)D03\*\n', raw, re.MULTILINE):
        flashes[(int(match[1]), int(match[2]))].append(match[0])
    for datum in old_evidence['layers']['In1.Cu']['findings']:
        if datum['reason'] != 'missing_land':
            continue
        x, y = datum['land_xy_mm']
        commands = flashes[(round(x * 100000), round(y * 100000))]
        if len(commands) != 1:
            continue
        needle = commands[0]
        path.write_bytes(raw.replace(needle, b'', 1))
        result = audit_fabrication_lands(board, destination, y_flip_mm=H)
        bad = [(layer, row) for layer, data in result['layers'].items() for row in data['findings']]
        need(result['status'] == 'FAIL' and not result['issues'] and len(bad) == 1, 'control did not isolate one omitted land')
        layer, finding = bad[0]
        need(layer == 'In1.Cu' and finding['source'] == datum['source'] and finding['reason'] == 'missing_land',
             'control identified the wrong omitted land')
        return dict(case='case3', removed_command=needle.decode('ascii').strip(), finding=finding, evidence=compact(result))
    raise RuntimeError('could not locate one exact flash command for negative control')


def checkpoint(path, result):
    pending = path.with_suffix('.tmp')
    pending.write_text(json.dumps(result, indent=2) + '\n')
    pending.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('scratch', type=Path)
    parser.add_argument('proof', type=Path)
    parser.add_argument('--cases', nargs='+', choices=CASES, default=CASES)
    args = parser.parse_args()
    root, scratch, proof = args.root, args.scratch, args.proof
    probing = importlib.util.spec_from_file_location('native_land_probe', proof / 'native-land-probe.py')
    native = importlib.util.module_from_spec(probing)
    probing.loader.exec_module(native)
    historical = old_exporter()
    native_log = load(root / '.run/native-main-integration/native-replay.json')
    need(native_log['manifest_sha256'] == RUN_HASH, 'native baseline used a different frozen run')
    active_entries = entries(root, BASELINE_RUN, BASELINE_HASH)
    running = entries(root, RUN, RUN_HASH)
    native_version = subprocess.check_output(['kicad-cli', 'version'], text=True).strip()
    need(native_version == native_log['native_command_version'] == '9.0.2', 'KiCad version changed')
    result = dict(main=MAIN, experiment_source_sha256=sha(Path(EXPORTER)), run_manifest_sha256=RUN_HASH,
                  active_manifest_sha256=BASELINE_HASH, native_version=native_version, boards={})
    for case in args.cases:
        entry = running[case]
        origin = root / entry['outdir']
        pcb = verify(root, entry, origin / 'routed.kicad_pcb')
        board = Board.from_file(str(pcb))
        need(sha(pcb) == native_log['boards'][case]['pcb_sha256'], 'different board than reviewed native proof')
        outline = load(verify(root, entry, origin / 'effective_spec.json'))['board_outline_mm']
        H = float(outline['height'])
        W = float(outline['width'])
        polygon = Polygon(outline.get('vertices_mm') or run_blind._rounded_rect_points(W, H, float(outline.get('corner_radius_mm', 0))))
        pours = copper(board)
        base, new, native_output = (scratch / case / folder for folder in ('unchanged', 'new', 'native'))
        names = historical(board, polygon, pours, H, base)
        need(names == run_blind._export_blind_gerbers(board, polygon, pours, H, new), 'changed CAM file set')
        unchanged = {name: sha(new / name) for name in names if sha(new / name) == sha(base / name)}
        need(set(names) - unchanged.keys() == set(INNER), 'unrelated controlled export file changed')
        active = root / active_entries[case]['outdir']
        active_pcb = verify(root, active_entries[case], active / 'routed.kicad_pcb')
        active_H = float(load(verify(root, active_entries[case], active / 'effective_spec.json'))['board_outline_mm']['height'])
        for layer in LAYERS:
            name = layer.replace('.', '_') + '.gbr'
            verify(root, entry, origin / 'gerbers' / name)
            verify(root, active_entries[case], active / 'gerbers' / name)
        old_evidence = audit_fabrication_lands(pcb, base, y_flip_mm=H)
        new_evidence = audit_fabrication_lands(pcb, new, y_flip_mm=H)
        archived_old = audit_fabrication_lands(active_pcb, active / 'gerbers', y_flip_mm=active_H)
        archived_new = audit_fabrication_lands(pcb, origin / 'gerbers', y_flip_mm=H)
        for expected, evidence in (('FAIL', old_evidence), ('PASS', new_evidence),
                                   ('FAIL', archived_old), ('PASS', archived_new)):
            need(evidence['status'] == expected and not evidence['issues'], f'{case}: expected clean {expected}: {compact(evidence)}')
        for layer in (old_evidence['layers']['F.Cu'], old_evidence['layers']['B.Cu'],
                      archived_old['layers']['F.Cu'], archived_old['layers']['B.Cu']):
            need(not layer['findings'], f'{case}: outward copper fails old packet')
        native_output.mkdir()
        plotted = subprocess.run(['kicad-cli', 'pcb', 'export', 'gerbers', '--no-protel-ext',
                                  '--layers', ','.join(LAYERS), '--output', str(native_output), str(pcb)],
                                 check=True, capture_output=True, text=True, timeout=90)
        native_files = {layer: native_output / f'routed-{layer.replace(".", "_")}.gbr' for layer in LAYERS}
        need(set(p.name for p in native_files.values()) == set(native_log['boards'][case]['plots']), 'native plot name set changed')
        native_check = native.evaluate(board, 0, native_files, native=True)
        for layer, data in native_check.items():
            need(not data['failures'] and sum(data['expected'].values()) == new_evidence['layers'][layer]['matched_count'],
                 f'{case}: native/external mismatch on {layer}')
        loop = Polygon([(x, H - y) for x, y in polygon.exterior.coords]).exterior
        margins = dict(before=edge_distance(loop, base), after=edge_distance(loop, new))
        result['boards'][case] = dict(pcb_sha256=sha(pcb), archived_baseline_old=compact(archived_old),
                                      archived_candidate_new=compact(archived_new), control_old=compact(old_evidence),
                                      control_new=compact(new_evidence), unchanged_hashed_files=unchanged,
                                      edge_margins_mm=margins, native={layer: dict(sha256=row['sha256'], expected=row['expected'])
                                                                     for layer, row in native_check.items()},
                                      native_exit=plotted.returncode)
        checkpoint(proof / 'replay.partial.json', result)
        print(f'{case}: old FAIL / corrected PASS / native PASS, preserved {len(unchanged)} files, margins {margins}', flush=True)
        if case == 'case3':
            result['negative_control'] = negative_control(pcb, new, scratch, H, old_evidence)
            checkpoint(proof / 'replay.partial.json', result)
    result['complete'] = True
    checkpoint(proof / 'replay.json', result)


if __name__ == '__main__':
    main()
