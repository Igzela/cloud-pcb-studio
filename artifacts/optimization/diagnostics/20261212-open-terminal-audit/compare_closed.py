"""Identify changed routed nets in the earlier closed control. No route transplantation."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory

from free_space import Board, Segment, Via, _pad_world_polygon_kicad


def signatures(board):
    names = {n.number:n.name for n in board.nets}
    result = defaultdict(Counter)
    for item in board.traceItems:
        if isinstance(item, Segment):
            a, b = sorted([(item.start.X,item.start.Y), (item.end.X,item.end.Y)])
            key = ('segment', item.layer, item.width, a, b)
        elif isinstance(item, Via):
            key = ('via', tuple(item.layers), item.position.X, item.position.Y, item.size, item.drill)
        else:
            raise ValueError('Unexpected routed item')
        result[names[item.net]][key] += 1
    return result


def terminals(board, net):
    return sorted((fp.properties['Reference'], p.number,
                   list(_pad_world_polygon_kicad(fp,p).centroid.coords[0]))
                  for fp in board.footprints for p in fp.pads if p.net and p.net.name == net)


folder = Path(__file__).parent
probe = json.loads((folder/'planar.json').read_text())
source = Path(sys.argv[1])
if sha256(source.read_bytes()).hexdigest() != probe['source_sha256']:
    raise ValueError('Input mismatch')
original = Board.from_file(str(source))
with tarfile.open(folder.parent/'20261211-case5-local-ground/native.tar.gz') as archive:
    data = archive.extractfile('local.kicad_pcb').read()
with TemporaryDirectory() as tmp:
    path = Path(tmp)/'local.kicad_pcb'
    path.write_bytes(data)
    closed = Board.from_file(str(path))
before, after = map(signatures, (original, closed))
net = probe['net']
changes = {n: dict(removed=(before[n]-after[n]).total(), added=(after[n]-before[n]).total())
           for n in sorted(set(before)|set(after)) if before[n] != after[n]}
print(json.dumps(dict(closed_sha256=sha256(data).hexdigest(), net=net,
                      terminals=[terminals(b,net) for b in (original,closed)],
                      closed_items=list(after[net].elements()), changes=changes), indent=2))
