"""Cross-check provisional routes with the solver's hole and copper obstacle model."""
from collections import defaultdict
from pathlib import Path
import json
import sys

from cloud_pcb.general_solver.direct_repair import _board_obstacles, _can_fit
from screen import Board, LineString, polygonize, paths, sha256, unary_union


def check(source, data):
    if sha256(source.read_bytes()).hexdigest() != data['source']:
        raise ValueError('input drift')
    board = Board.from_file(str(source))
    edges = [item for item in board.graphicItems if item.layer == 'Edge.Cuts']
    outline, = polygonize(unary_union([LineString([(e.start.X,e.start.Y),(e.end.X,e.end.Y)]) for e in edges]))
    _, obstacles = _board_obstacles(board, [])
    rows = []
    for row in data['candidates']:
        choice = row['0.16']
        if choice['one_bend'] or not choice['count']:
            continue
        net, layer = row['net'], row['layer']
        def fits(line, gap):
            return _can_fit(line, layer, net, .16, set(), outline, obstacles, defaultdict(lambda:gap))
        selected = LineString(choice['points'])
        start, end = selected.coords[0], selected.coords[-1]
        options = list(paths(start, end))
        rows.append(dict(net=net, selected_fits=fits(selected,.20), direct_fits=fits(LineString([start,end]),.20),
                         at_020=sum(fits(p,.20) for p in options), at_022=sum(fits(p,.22) for p in options),
                         one_bend_at_020=sum(fits(p,.20) for p in options if len(p.coords) <= 3)))
    return rows


if __name__ == '__main__':
    results = json.loads(Path(__file__).with_name('screen.json').read_text())
    output = {}
    for case,data in results.items():
        try:
            output[case] = check(Path(sys.argv[1])/case/'board_unrouted.kicad_pcb', data)
        except ValueError as exc:
            output[case] = dict(status='UNKNOWN', reason=str(exc))
    print(json.dumps(output,indent=2))
