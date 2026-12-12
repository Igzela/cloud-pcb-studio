"""Check class and keepout constraints and build a synthetic protected-wire input fixture."""
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory
import json
import sys

from screen import Board, LineString
from cloud_pcb.general_solver.run_blind import _build_blind_kicad_board
from cloud_pcb.general_solver.direct_repair import BOARD_COPPER_CLEARANCE_MM, _board_obstacles, _can_fit
from cloud_pcb.layout_route.dsn_ses_bridge import _parse_sexpr, _quote, parse_ses
from scripts.prepare_protected_seed import _section, prepare_protected_seed


def grid(value):
    n = Decimal(str(value))*10000
    if n != int(n):
        raise ValueError('not representable on 0.1 micron grid')
    return int(n)


def fixture(net, layer, width, points):
    coords = ' '.join(f'{grid(x)} {-grid(y)}' for x,y in points)
    return ('(session synthetic\n  (routes\n    (resolution um 10)\n    (network_out \n'
            f'      (net {_quote(net)}\n        (wire (path {layer} {grid(width)} {coords}))\n'
            '      )\n    )\n  )\n)')


def evaluate(folder, data, row):
    def read(name, field):
        raw = (folder/name).read_bytes()
        if sha256(raw).hexdigest() != data[field]:
            raise ValueError('input drift')
        return raw
    read('board_unrouted.kicad_pcb','source')
    board = Board.from_file(str(folder/'board_unrouted.kicad_pcb'))
    spec = json.loads(read('effective_spec.json','spec'))
    poses = {fp.properties['Reference']:(fp.position.X,fp.position.Y,fp.position.angle or 0)
             for fp in board.footprints}
    _, classes, mapping, keepouts, outline = _build_blind_kicad_board(spec, poses)
    net, layer = row['net'], row['layer']
    rule = classes[mapping.get(net,'DEFAULT')]
    width = rule.trace_width_mm
    design = (folder/'board.dsn').read_text()
    tree, = _parse_sexpr(design)
    group, = [item for item in _section(tree,'network')[1:]
              if item[0]=='class' and net in item[2:]]
    dsn_rule = _section(group,'rule')
    if (group[1] != mapping.get(net,'DEFAULT') or int(_section(dsn_rule,'width')[1]) != grid(width)/10
            or int(_section(dsn_rule,'clearance')[1]) != grid(rule.clearance_mm)/10
            or layer not in _section(_section(group,'circuit'),'use_layer')[1:]):
        raise ValueError('class mismatch')
    points = row[str(width)]['points']
    _, obstacles = _board_obstacles(board, keepouts)
    def check(floor):
        minimum = max(floor, classes['DEFAULT'].clearance_mm)
        limits = defaultdict(lambda: minimum)
        limits.update({n:max(minimum,classes[c].clearance_mm) for n,c in mapping.items()})
        return _can_fit(LineString(points),layer,net,width,set(),outline,obstacles,limits)
    if not check(BOARD_COPPER_CLEARANCE_MM) or not check(.20):
        raise ValueError('blocked path')
    session = fixture(net,layer,width,points)
    locked, held, remaining, count = prepare_protected_seed(design,session,{net})
    if held != session or count != 1:
        raise ValueError('partition mismatch')
    amended, = _parse_sexpr(locked)
    wire = _section(amended,'wiring')[-1]
    path = _section(wire,'path')
    if (_section(wire,'type') != ['type','fix'] or _section(wire,'net')[1] != net
            or path[1] != layer or Decimal(path[2])*10 != grid(width)
            or [Decimal(v)*10 for v in path[3:]] != [grid(v) for x,y in points for v in (x,-y)]):
        raise ValueError('fixed geometry mismatch')
    with TemporaryDirectory() as tmp:
        ses = Path(tmp)/'synthetic.ses'
        ses.write_text(held)
        segments = parse_ses(ses)['segments']
        expected = [dict(net=net,layer=layer,width_mm=width,x1=x,y1=y,x2=u,y2=v)
                    for (x,y),(u,v) in zip(points,points[1:])]
        if segments != expected:
            raise ValueError('SES mismatch')
    try:
        prepare_protected_seed(locked,session,{net})
    except ValueError as exc:
        if 'overlap existing' not in str(exc):
            raise
    else:
        raise ValueError('duplicate protection not rejected')
    return dict(net=net, width=width, net_class=group[1], clearance=rule.clearance_mm,
                keepouts=len(keepouts), segments=len(segments), fixed_wire=wire, duplicate_rejected=True,
                source=sha256(design.encode()).hexdigest(), locked=sha256(locked.encode()).hexdigest())


if __name__ == '__main__':
    data = json.loads(Path(__file__).with_name('screen.json').read_text())
    print(json.dumps({case:[evaluate(Path(sys.argv[1])/case,info,row) for row in info['candidates']
                         if row['0.16']['count'] and not row['0.16']['one_bend']]
                      for case,info in data.items()},indent=2))
