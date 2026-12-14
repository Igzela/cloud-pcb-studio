"""Measure exported front copper with Gerbonara and assert a true-gap control."""
from pathlib import Path
import subprocess
import sys
import json

from cloud_pcb.verify_gate.gerber_drc import _gerber_layer_union

out = Path(sys.argv[1])
results = {}
for name in ['whole','whole_via','edge','edge_via','middle','middle_via','gap','gap_via']:
    board = out/(name+'.kicad_pcb')
    subprocess.run(['kicad-cli','pcb','export','gerbers','-l','F.Cu','-o',str(out)+'/',str(board)],
                   check=True,stdout=subprocess.DEVNULL,timeout=20)
    copper, flashes, _ = _gerber_layer_union(out/(name+'-F_Cu.gtl'))
    assert copper.is_valid and len(flashes)==(3 if name.endswith('_via') else 2)
    if name=='whole':
        baseline = copper
        assert abs(baseline.area-144)<1e-6
    delta = copper.symmetric_difference(baseline).area
    if name.startswith('gap'):
        assert delta>7
    else:
        assert delta<1e-6
    results[name] = dict(area_mm2=copper.area,delta_mm2=delta,flashes=len(flashes))
print(json.dumps(results,indent=2))
