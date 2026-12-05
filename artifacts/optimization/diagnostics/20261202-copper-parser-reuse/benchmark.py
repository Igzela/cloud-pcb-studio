import json
import subprocess
import sys
from pathlib import Path
from time import perf_counter, process_time

from cloud_pcb.verify_gate.fabrication_lands import StrictCopperParser, audit_fabrication_lands

case = Path(sys.argv[1]).resolve()
pcb = case / 'routed.kicad_pcb'
gerbers = case / 'gerbers'
outline = json.loads((case / 'effective_spec.json').read_text())['board_outline_mm']
height = float(outline['height'])
layers = ('F_Cu.gbr', 'In1_Cu.gbr', 'In2_Cu.gbr', 'B_Cu.gbr')

def measure(action):
    wall_start, cpu_start = perf_counter(), process_time()
    result = action()
    return result, {'wall_s': round(perf_counter() - wall_start, 6),
                    'cpu_s': round(process_time() - cpu_start, 6)}

parser = StrictCopperParser(reuse=True)

def prime():
    for name in layers:
        parser.parse((gerbers / name).read_bytes().decode('utf-8'))

_, first = measure(prime)
fresh, fresh_time = measure(lambda: audit_fabrication_lands(pcb, gerbers, y_flip_mm=height))
reuse, reuse_time = measure(lambda: audit_fabrication_lands(pcb, gerbers, y_flip_mm=height, copper_parser=parser))
assert fresh == reuse and fresh['status'] == 'PASS'
print(json.dumps({
    'case': case.name, 'scope': 'second strict CAM check on a real four-layer packet',
    'commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
    'identical_geometry_report': True, 'land_matches': sum(layer['matched_count'] for layer in fresh['layers'].values()),
    'inputs_sha256': {Path(path).name: digest for path, digest in fresh['sha256'].items()},
    'first_strict_pass': first, 'fresh_independent_audit': fresh_time, 'solver_reused_audit': reuse_time,
}, indent=2))
