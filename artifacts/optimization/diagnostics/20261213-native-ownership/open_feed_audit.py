"""Measure incomplete boards after native refill, retaining every failed check."""
from collections import Counter
import json
from pathlib import Path
import sys
from kiutils.board import Board
from cloud_pcb.verify_gate.gerber_drc import audit_general_board
from cloud_pcb.verify_gate.differential_paths import measure_differential_paths
from cloud_pcb.verify_gate.terminal_inventory import audit_terminal_inventory
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours
from ownership import inventory,digest
from stitch_anchor import require


def audit(root,out,manifest):
    edits = json.loads(manifest.read_text())
    spec = json.loads((root/'effective_spec.json').read_text())
    report = json.loads((root/'blind_run_report.json').read_text())
    protected = {p[k] for p in spec['design_requirements']['differential_pairs'] for k in ('pos_net','neg_net')}
    expected = {'control':edits['control'],**{arm['layer']:arm['source'] for arm in edits['results']}}
    results = {}
    for key,sha in expected.items():
        folder = out/key
        source = out/(key+'.kicad_pcb')
        saved = folder/'base-remove/filled.kicad_pcb'
        require(digest(source)==digest(saved.with_name('input.kicad_pcb'))==sha,'input mismatch')
        items = inventory(saved)
        require(items==inventory(source),'refill changed routes')
        pairs = {k:v for k,v in items.items() if k[1] in protected}
        board = Board.from_file(str(saved))
        measured = measure_differential_paths(board,spec)
        if key=='control':
            require(items==inventory(root/'routed.kicad_pcb'),'wrong control')
            initial,original,reference = board,pairs,measured
        check = audit_general_board(board,spec,report['placed_positions'],report['keepouts'])
        delta = compare_reference_pours(initial,board,'GND')
        drc = json.loads((folder/'drc.json').read_text())
        results[key] = dict(source=sha,filled=digest(saved),drc=digest(folder/'drc.json'),
            violations=len(drc['violations']),by_type=Counter(v['type'] for v in drc['violations']),
            errors=sum(v['severity']=='error' for v in drc['violations']),
            missing=drc['unconnected_items'],terminals=audit_terminal_inventory(board,spec),
            opens=check['lvs_opens'],shorts=check['lvs_shorts'],via_in_pad=check['via_in_pad_violations'],
            pair_copper_same=pairs==original,pair_metrics_same=measured==reference,
            ground={l:{k:v for k,v in item.items() if k in ('status','change_mm2','issues')}
                    for l,item in delta['layers'].items()})
    return dict(edits=digest(manifest),spec=digest(root/'effective_spec.json'),
                saved_report=digest(root/'blind_run_report.json'),results=results)


if __name__=='__main__':
    print(json.dumps(audit(*map(Path,sys.argv[1:])),indent=2,allow_nan=False))
