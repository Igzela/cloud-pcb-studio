"""Exercise the saved initial DSN with real FastRoute on an open synthetic board."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from cloud_pcb.general_solver.run_blind import run_blind_solver


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


root = Path(sys.argv[1])
nets = ('signal_P', 'signal_N')
source = dict(
    project_name='Initial DSN smoke fixture',
    repo_url='', commit_sha='',
    board_outline_mm=dict(width=20, height=18),
    components=[
        dict(refdes=ref, value='fixture', height_mm=1., body_bbox_mm=[-1, -1, 1, 1],
             pads=[dict(num=str(index), net=net, x_rel_mm=0., y_rel_mm=y, w_mm=.65,
                        h_mm=.65, type='smd', shape='rect', layers=['F.Cu'])
                   for index, (net, y) in enumerate(zip(nets, (-.5, .5)), 1)])
        for ref in ('J1', 'J2')
    ],
    nets={net: [['J1', str(index)], ['J2', str(index)]]
          for index, net in enumerate(nets, 1)},
    edge_connectors=[], mounting_holes=[],
    design_requirements=dict(power_rails=[], differential_pairs=[
        dict(pos_net=nets[0], neg_net=nets[1], target_diff_impedance_ohm=100., max_skew_mm=.2)
    ]),
)
placements = dict(placements={
    ref: dict(x_mm=x, y_mm=9., angle_deg=0., side='top')
    for ref, x in (('J1', 4.), ('J2', 16.))
})
spec_path = root / 'spec.json'
spec_path.write_text(json.dumps(source, indent=2) + '\n')
out = root / 'run'
run_blind_solver(spec_path, out, external_placement=placements)
report = json.loads((out / 'blind_run_report.json').read_text())
sidecar = json.loads((out / 'fastroute_initial_input.json').read_text())
processes = json.loads((out / 'router_processes.json').read_text())
assert report['router_processes'] == processes
first = next(proc for proc in processes if proc['log'] == 'fastroute_primary.log')
assert first['returncode'] == 0 and not first['timed_out']
assert first['input_dsn'] == sidecar
assert sha(out / sidecar['path']) == sidecar['sha256']
assert sha(out / 'board.dsn') == sidecar['sha256']
assert Path(first['command'][first['command'].index('-de') + 1]).name == 'board.dsn'
print(json.dumps(dict(
    source_revision=subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
    fixture_sha256=sha(spec_path), initial_dsn=sidecar, selected_dsn_sha256=sha(out / 'board.dsn'),
    router_records=[dict(log=proc['log'], returncode=proc['returncode'], timed_out=proc['timed_out'],
                         input_dsn=proc.get('input_dsn')) for proc in processes],
    routing_mode=report['routing_mode'],
    native_router_log_sha256=sha(out / first['log']),
    saved_pcb_sha256=sha(out / 'routed.kicad_pcb'),
    gates=report['hard_gates'],
), indent=2))
