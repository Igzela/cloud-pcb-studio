"""Make the stricter existing KiCad class spacing explicit in the scratch zone settings."""
from pathlib import Path
import json
import sys
from kiutils.board import Board
from ownership import compare,inventory,digest
from cloud_pcb.verify_gate.reference_pours import _collect_fills
from shapely.ops import unary_union

folder=Path(sys.argv[1])
source=folder/'input.kicad_pcb'
native=folder/'refilled.kicad_pcb'
variant=folder/'explicit.kicad_pcb'
updated=folder/'explicit/refilled.kicad_pcb'
if sys.argv[2]=='prepare':
    default,=json.loads((folder/'refilled.kicad_pro').read_text())['net_settings']['classes']
    assert default['name']=='Default'
    text=source.read_text()
    board=Board.from_file(str(source))
    for width in {z.clearance for z in board.zones if z.filledPolygons}:
        if width<default['clearance']:
            text=text.replace(f'(connect_pads yes (clearance {width}))',
                              f"(connect_pads yes (clearance {default['clearance']}))")
    assert text!=source.read_text()
    with variant.open('x') as handle:
        handle.write(text)
elif sys.argv[2]=='check':
    reports={'base':digest(native),'explicit':digest(updated),'ownership':compare(inventory(native),inventory(updated))}
    old,new=[Board.from_file(str(p)) for p in (native,updated)]
    def layers(board):
        ground,={z.netName for z in board.zones if z.filledPolygons and z.netName.endswith('GND')}
        pieces,issues,errors=_collect_fills(board,ground,read_bridges=True)
        assert not issues and not errors
        return {k:unary_union(v) for k,v in pieces.items()}
    a,b=layers(old),layers(new)
    assert a.keys()==b.keys()
    reports['delta_mm2']={k:a[k].symmetric_difference(b[k]).area for k in a}
    reports['rule_changes']=[(x.name,x.clearance,y.clearance) for x,y in zip(old.zones,new.zones,strict=True)
                             if x.clearance!=y.clearance]
    print(json.dumps(reports,indent=2))
else:
    raise ValueError('unknown stage')
