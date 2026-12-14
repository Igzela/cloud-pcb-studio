"""Native clearance cross-check for synthetic circular launches and through vias."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import pcbnew as pcb


def point(x, y):
    return pcb.VECTOR2I_MM(10 + x, 10 + y)


def trial(path, pair, obstacle=None):
    board = pcb.BOARD()
    for i, (y, width, end) in enumerate(zip((-.45, .45), (.30, .16), pair, strict=True)):
        net = pcb.NETINFO_ITEM(board, 'rail' if not i else 'data')
        board.Add(net)
        fp = pcb.FOOTPRINT(board)
        fp.SetReference(f'J{i+1}')
        fp.SetPosition(point(0, y))
        board.Add(fp)
        pad = pcb.PAD(fp)
        pad.SetNumber('1')
        pad.SetAttribute(pcb.PAD_ATTRIB_SMD)
        pad.SetShape(pcb.PAD_SHAPE_CIRCLE)
        pad.SetSize(pcb.VECTOR2I_MM(.4, .4))
        layers = pcb.LSET()
        layers.AddLayer(pcb.F_Cu)
        pad.SetLayerSet(layers)
        pad.SetPosition(point(0, y))
        fp.Add(pad)
        track = pcb.PCB_TRACK(board)
        track.SetStart(point(0, y))
        track.SetEnd(point(*end))
        track.SetWidth(pcb.FromMM(width))
        board.Add(track)
        via = pcb.PCB_VIA(board)
        via.SetPosition(point(*end))
        via.SetWidth(pcb.F_Cu, pcb.FromMM(.42))
        via.SetDrill(pcb.FromMM(.2))
        board.Add(via)
        for item in (pad, track, via):
            item.SetNet(net)
    if obstacle:
        kind, x = obstacle
        net = pcb.NETINFO_ITEM(board, "other")
        board.Add(net)
        if kind == "rear":
            item = pcb.PCB_TRACK(board)
            item.SetLayer(pcb.B_Cu)
            item.SetStart(point(x, -1))
            item.SetEnd(point(x, 1))
            item.SetWidth(pcb.FromMM(.16))
        elif kind == "hole":
            item = pcb.PCB_VIA(board)
            item.SetPosition(point(x, .45))
            item.SetWidth(pcb.F_Cu, pcb.FromMM(.42))
            item.SetDrill(pcb.FromMM(.2))
        else:
            raise ValueError(kind)
        board.Add(item)
        item.SetNet(net)
    pcb.SaveBoard(str(path), board)
    project = dict(meta=dict(version=1, filename=path.with_suffix(".kicad_pro").name), net_settings=dict(meta=dict(version=3), classes=[dict(name='Default', clearance=.125)]),
                   board=dict(design_settings=dict(meta=dict(version=2), rules=dict(min_clearance=.125))))
    path.with_suffix('.kicad_pro').write_text(json.dumps(project))
    out = path.with_suffix('.json')
    subprocess.run(['bash', '-c', 'source scripts/env.sh && kicad-cli pcb drc --all-track-errors --format json -o "$1" "$2"',
                    'drc', str(out), str(path)], check=True, stdout=subprocess.DEVNULL)
    drc = json.loads(out.read_text())
    for row in drc['violations']:
        if row['type'] == 'clearance' and '0.1250 mm;' not in row['description']:
            raise ValueError(row['description'])
    return dict(sites=pair, issues=Counter(v['type'] for v in drc['violations']),
                unconnected=len(drc['unconnected_items']))


if __name__ == "__main__":
    root = Path(sys.argv[1])
    root.mkdir()
    results = []
    for x in (None, .9, 1.2):
        sites = [(.7, 0)] + ([(x, -.45), (x, .45)] if x else [])
        for a in sites:
            for b in sites:
                results.append(trial(root / f'{len(results)}.kicad_pcb', (a, b)))
    print(json.dumps(results, indent=2))
