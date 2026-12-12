"""Reconstruct the same board-side seed before importing routed SES and rebuilding pours."""
from pathlib import Path
from hashlib import sha256
from uuid import NAMESPACE_URL, uuid5
import sys
import json
from kiutils.board import Board
from kiutils.items.brditems import Segment
from kiutils.items.common import Position
from cloud_pcb.general_solver.run_blind import (
    _build_blind_kicad_board, _build_4layer_pours_and_stitching, power_islands, _plane_ground_net)
from cloud_pcb.layout_route.dsn_ses_bridge import merge_ses_into_board
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory
from scripts.verify_protected_routing import compare_protected_routing


def read(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f'input drift: {path}')
    return raw


def measure(inputs, folder, entry, seed):
    board_path = inputs/'board_unrouted.kicad_pcb'
    read(board_path,entry['source'])
    spec = json.loads(read(inputs/'effective_spec.json',entry['spec']))
    net = seed['net']
    row, = [r for r in entry['candidates'] if r['net']==net and r['0.16']['count']]
    result = dict(target=net)
    boards = []
    for arm in ('source','locked'):
        path = folder/arm
        if (path/'exit.txt').read_text().strip() != '0':
            raise ValueError('native run failed')
        read(path/'board.dsn',seed[arm])
        if (path/'diff_pairs.txt').read_bytes() != (inputs/'diff_pairs.txt').read_bytes():
            raise ValueError('pair drift')
        report = json.loads((path/'report.json').read_text())
        board = Board.from_file(str(board_path))
        poses = {fp.properties['Reference']:(fp.position.X,fp.position.Y,fp.position.angle or 0)
                 for fp in board.footprints}
        _,_,_,keepouts,outline = _build_blind_kicad_board(spec,poses)
        if arm == 'locked':
            number, = [n.number for n in board.nets if n.name==net]
            points = row['0.16']['points']
            for i,((x,y),(u,v)) in enumerate(zip(points,points[1:])):
                board.traceItems.append(Segment(start=Position(X=x,Y=y),end=Position(X=u,Y=v),
                    width=.16, layer=row['layer'], net=number, tstamp=str(uuid5(NAMESPACE_URL,f'seed/{net}/{i}'))))
        from copy import deepcopy
        fixed = deepcopy(board)
        board, parsed = merge_ses_into_board(board,path/'result.ses')
        islands = power_islands(board,outline,spec,keepouts)
        _build_4layer_pours_and_stitching(board,outline,keepouts=keepouts,islands=islands)
        saved = path/'result.kicad_pcb'
        board.to_file(str(saved))
        pcb = Board.from_file(str(saved))
        boards.append(pcb)
        electrical = audit_general_board(pcb,spec,poses,keepouts)
        inventory = audit_terminal_inventory(pcb,spec)
        evidence = dict(stats=report['stats'], target_in_ses=net in parsed['routed_net_names'],
                        inventory=inventory, pairs=measure_differential_paths(pcb,spec)['pairs'],
                        **{k:electrical[k] for k in ('lvs_opens','lvs_shorts','via_in_pad_violations','rf_keepout')})
        if arm == 'locked':
            evidence['preserved'] = compare_protected_routing(fixed,pcb,{net})
        result[arm] = evidence
        print(folder.name,arm,report['stats']['unrouted'],len(electrical['lvs_opens']),
              len(electrical['lvs_shorts']),evidence.get('preserved',{}).get('passed'),
              [p['status'] for p in evidence['pairs']],flush=True)
    result['reference'] = compare_reference_pours(*boards,_plane_ground_net(boards[0]).name)
    return result


run, out = map(Path,sys.argv[1:])
prior = Path(__file__).resolve().parent.parent/'20261212-blind-corridors'
info = json.loads((prior/'screen.json').read_text())
for case, seeds in json.loads((prior/'seed.json').read_text()).items():
    if seeds:
        data = measure(run/case,out/case,info[case],seeds[0])
        (out/case/'audit.json').write_text(json.dumps(data,indent=2,allow_nan=False)+'\n')
