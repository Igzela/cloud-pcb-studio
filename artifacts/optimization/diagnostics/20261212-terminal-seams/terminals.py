"""KiCad 9 synthetic control for a plane split into adjacent saved polygons."""
import json
from pathlib import Path
import subprocess
import sys
from collections import Counter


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


from cloud_pcb.verify_gate.gerber_drc import _check_kicad_drc_and_lvs, _gerber_layer_union
from cloud_pcb.verify_gate.fabrication_drills import audit_fabrication_drill_files, read_fabrication_drill_file
from shapely.geometry import Point
from shapely import get_parts
import networkx as nx


def fixture(parts, bridge):
    raw = generate(parts, False)
    # Two B.Cu SMD terminals. Their only possible path goes via F.Cu.
    raw = raw.replace(zone('B.Cu',8,12,[(8,12)]),'')
    added = ''
    for number,x in enumerate((2,18),1):
        added += f'''(footprint "Terminal" (layer "B.Cu") (at {x} 5)
          (property "Reference" "J{number}" (at 0 2) (layer "B.SilkS") hide)
          (pad "1" smd rect (at 0 0) (size 0.8 0.8) (layers "B.Cu") (net 1 "GND")))'''
    if bridge:
        added += '''(segment (start 3 5) (end 17 5) (width 0.2) (layer "F.Cu")
                    (net 1) (tstamp 7e679306-d222-43b0-8bce-48a2a14895f8))'''
    return raw.rstrip()[:-1]+added+')'


def run(*args):
    subprocess.run(['kicad-cli','pcb',*map(str,args)],check=True,stdout=subprocess.DEVNULL,timeout=30)


def cam_connected(copper, plated):
    # Fixed synthetic coupon coordinates, KiCad plot y points down in board space.
    pieces = {(side,i):p for side,g in copper.items() for i,p in enumerate(get_parts(g))}
    graph = nx.Graph()
    for hole in read_fabrication_drill_file(plated).objects:
        assert str(hole.unit)=='mm' and abs(hole.aperture.diameter-.4)<1e-6
        point = Point(hole.x,hole.y)
        ring = point.buffer(.39).difference(point.buffer(.21))
        for key,polygon in pieces.items():
            if polygon.covers(ring):
                graph.add_edge((hole.x,hole.y),key)
    for x in (2,18):
        graph.add_node(x)
        for key,polygon in pieces.items():
            if key[0]=='B' and polygon.covers(Point(x,-5).buffer(.3)):
                graph.add_edge(x,key)
    return nx.has_path(graph,2,18)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    root.mkdir()
    results = {}
    for name,parts,bridge in [('whole',[(1,19)],False),('edge',[(1,10),(10,19)],False),
                              ('overlap',[(1,10.01),(9.99,19)],False),
                              ('strap',[(1,10),(10,19)],True),
                              ('gap',[(1,9.5),(10.5,19)],False),
                              ('microgap',[(1,10),(10.005,19)],False)]:
        out = root/name
        out.mkdir()
        path = out/'board.kicad_pcb'
        path.write_text(fixture(parts,bridge))
        native = []
        for i in range(2):
            file = out/f'drc{i}.json'
            run('drc','--all-track-errors','--format','json','-o',file,path)
            data = json.loads(file.read_text())
            native.append(dict(opens=len(data['unconnected_items']),
                               violations=Counter((v['severity']+' '+v['type']) for v in data['violations'])))
        run('export','gerbers','-l','F.Cu,B.Cu','-o',str(out)+'/',path)
        run('export','drill','--excellon-separate-th','-o',str(out)+'/',path)
        pth,npth = (out/('board-'+s+'.drl') for s in ('PTH','NPTH'))
        strict = audit_fabrication_drill_files(path,pth,npth,y_flip_mm=0)
        assert strict["passed"], strict
        copper = {side:_gerber_layer_union(out/f'board-{side}_Cu.{ext}')[0]
                  for side,ext in [('F','gtl'),('B','gbl')]}
        if name=='whole':
            reference = copper
        delta = {side:round(g.symmetric_difference(reference[side]).area,8) for side,g in copper.items()}
        connected = cam_connected(copper,pth)
        saved = _check_kicad_drc_and_lvs(path)
        assert connected==(name not in ('gap','microgap'))
        assert connected==bool(not saved['lvs_opens'])
        assert native[0]==native[1]
        assert not native[0]["violations"]
        assert delta["B"] == 0 and delta["F"] == {"gap":8.0,"microgap":.04}.get(name,0.)
        negative = out/"missing.drl"
        negative.write_bytes(pth.read_bytes().replace(b"X17.0Y-5.0",b""))
        assert audit_fabrication_drill_files(path,negative,npth,y_flip_mm=0)["status"]=="FAIL"
        assert not cam_connected(copper,negative)
        results[name] = dict(native=native,strict_xnc=strict['status'],delta_mm2=delta,cam_connected=connected,
                             lvs_opens=saved['lvs_opens'],drills=strict['groups'])
        print(name,native[0],delta,connected,file=sys.stderr)
    print(json.dumps(results,indent=2))
