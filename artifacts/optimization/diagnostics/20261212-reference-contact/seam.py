"""KiCad 9 synthetic control for a plane split into adjacent saved polygons."""
import json
from pathlib import Path
import subprocess
import sys
from collections import Counter
from kiutils.board import Board
from cloud_pcb.verify_gate.reference_pours import compare_reference_pours


def rect(a,b):
    return f'(pts (xy {a} 1) (xy {b} 1) (xy {b} 9) (xy {a} 9))'


def zone(layer,a,b,parts):
    fills = ''.join(f'(filled_polygon (layer "{layer}") {rect(x,y)})' for x,y in parts)
    return f'''(zone (net 1) (net_name "GND") (layer "{layer}") (hatch edge 0.5)
      (connect_pads yes (clearance 0.22)) (min_thickness 0.2) (filled_areas_thickness no)
      (fill yes (thermal_gap 0.3) (thermal_bridge_width 0.35))
      (polygon {rect(a,b)}) {fills})'''


def generate(parts,extra):
    return f'''(kicad_pcb (version 20231120) (generator pcbnew)
      (general (thickness 1.6))
      (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
      (net 0 "") (net 1 "GND")
      (gr_rect (start 0 0) (end 20 10) (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))
      (via (at 3 5) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (net 1))
      (via (at 17 5) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (net 1))
      {'(via (at 10 5) (size 0.8) (drill 0.4) (layers "F.Cu" "B.Cu") (net 1))' if extra else ''}
      {zone('F.Cu',1,19,parts)}
      {zone('B.Cu',1,5,[(1,5)])}
      {zone('B.Cu',15,19,[(15,19)])}
      {zone('B.Cu',8,12,[(8,12)])}
    )'''


out = Path(sys.argv[1])
out.mkdir()
results = {}
for label,parts in [('whole',[(1,19)]),('edge',[(1,10),(10,19)]),
                    ('middle',[(1,7),(7,13),(13,19)]),('gap',[(1,9.5),(10.5,19)])]:
    for extra in (False,True):
        name = label+('_via' if extra else '')
        path = out/(name+'.kicad_pcb')
        path.write_text(generate(parts,extra))
        board = Board.from_file(str(path))
        if name=='whole':
            base = board
        r = compare_reference_pours(base,board,'GND')
        assert r['status']=='MEASURED'
        entry = dict(front=r['layers']['F.Cu']['fill_topology'],
                     detached={layer:len(row['contact_screen']['candidate']['isolated_regions'])
                               for layer,row in r['layers'].items()},runs=[])
        for i in range(2):
            report = out/f'{name}-{i}.json'
            subprocess.run(['kicad-cli','pcb','drc','--all-track-errors','--format','json',
                            '-o',str(report),str(path)],check=True,stdout=subprocess.DEVNULL,timeout=20)
            d = json.loads(report.read_text())
            entry['runs'].append(dict(unconnected=len(d['unconnected_items']),
                errors=Counter(v['type'] for v in d['violations'] if v['severity']=='error'),
                warnings=Counter(v['type'] for v in d['violations'] if v['severity']=='warning')))
        results[name] = entry
        print(name,entry['runs'][0],entry['runs'][0]==entry['runs'][1],file=sys.stderr)
print(json.dumps(results,indent=2))
