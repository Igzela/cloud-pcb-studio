"""Replay the first eligible stitch per region in scratch copies only."""
from collections import Counter
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import NAMESPACE_URL, uuid5

from kiutils.board import Board
from kiutils.items.brditems import Via
from kiutils.items.common import Position
from cloud_pcb.general_solver.run_blind import _build_blind_kicad_board, _plane_ground_net
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory


def drc(path):
    native = path.with_suffix(".native.kicad_pcb")
    native.write_bytes(path.read_bytes().replace(b"(fill yes (mode solid)",b"(fill yes"))
    path = native
    target = path.with_suffix('.json')
    subprocess.run(['kicad-cli','pcb','drc','--all-track-errors','--format','json',
                    '-o',str(target),str(path)],check=True,stdout=sys.stderr,timeout=120)
    report = json.loads(target.read_text())
    def key(v):
        return v['type'],v['description'],tuple(sorted((i['description'],i['pos']['x'],i['pos']['y'])
                                                     for i in v['items']))
    return (Counter(key(v) for v in report['violations'] if v['severity']=='error'),
            Counter(v['type'] for v in report['violations'] if v['severity']=='warning'),
            len(report['unconnected_items']))


def trial(folder, dest, points):
    dest.mkdir()
    source = dest/'source.kicad_pcb'
    shutil.copyfile(folder/'routed.kicad_pcb', source)
    board = Board.from_file(str(source))
    net = _plane_ground_net(board)
    for i,xy in enumerate(points):
        assert all(math.dist(xy,p)>=2.5 for p in points[:i])
        board.traceItems.append(Via(position=Position(X=xy[0],Y=xy[1]),size=.60,drill=.30,
                                    layers=['F.Cu','B.Cu'],net=net.number,
                                    tstamp=str(uuid5(NAMESPACE_URL,str((net.name,xy))))))
    path = dest/'stitched.kicad_pcb'
    board.to_file(str(path))
    before,after = [Board.from_file(str(p)) for p in [source,path]]
    spec = json.loads((folder/'effective_spec.json').read_text())
    poses = {fp.properties['Reference']:(fp.position.X,fp.position.Y,fp.position.angle or 0)
             for fp in before.footprints}
    _,_,_,keepouts,_ = _build_blind_kicad_board(spec,poses)
    audit = [audit_general_board(p,spec,poses,keepouts) for p in (before,after)]
    ref = compare_reference_pours(before,after,net.name)
    assert ref['status']=='MEASURED'
    changes = {}
    for layer,row in ref['layers'].items():
        assert row['added_area_mm2']==row['removed_area_mm2']==0
        changes[layer] = [len(row['contact_screen'][side]['isolated_regions'])
                          for side in ('baseline','candidate')]
    return dict(points=points,regions=changes,inventory=audit_terminal_inventory(after,spec)['status'],
                unchanged={k:audit[0][k]==audit[1][k] for k in
                           ('lvs_opens','lvs_shorts','via_in_pad_violations','rf_keepout')},
                pairs_unchanged=measure_differential_paths(before,spec)==measure_differential_paths(after,spec),
                drc='NOT_TESTED')


def native_comparison(dest):
    (old,w0,u0),(new,w1,u1) = [drc(dest/name) for name in ('source.kicad_pcb','stitched.kicad_pcb')]
    return dict(errors=[sum(old.values()),sum(new.values())],added=list((new-old).elements()),
                removed=list((old-new).elements()),unconnected=[u0,u1],warnings=[w0,w1])


root,out = map(Path,sys.argv[1:3])
out.mkdir()
results = {}
for case,row in json.loads(Path(__file__).with_name('stitch_space.json').read_text()).items():
    points = [r['first_both'] for r in row.get('records',[]) if r.get('first_both')]
    if points:
        results[case] = trial(root/case,out/case,points)
        (out/(case+'.json')).write_text(json.dumps(results[case],indent=2))
for case,row in reversed(list(results.items())):
    if case in sys.argv[3:]:
        row["drc"] = dict(status="UNKNOWN",error="Previous original-board DRC exceeded 120 s")
        (out/(case+".json")).write_text(json.dumps(row,indent=2))
        continue
    try:
        row['drc'] = native_comparison(out/case)
    except (subprocess.TimeoutExpired,subprocess.CalledProcessError) as exc:
        row['drc'] = dict(status='UNKNOWN',error=str(exc))
    (out/(case+'.json')).write_text(json.dumps(row,indent=2))
print(json.dumps(results,indent=2,sort_keys=True))
