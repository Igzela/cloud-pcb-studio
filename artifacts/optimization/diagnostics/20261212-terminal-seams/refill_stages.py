"""Isolate KiCad import from refill on the guarded scratch coupons."""
import json
import sys
from pathlib import Path
from collections import Counter
import pcbnew

results = {}
for root in map(Path,sys.argv[1:]):
    rows = {}
    for folder in sorted(root.glob('*-guard')):
        board = pcbnew.LoadBoard(str(folder/'input.kicad_pcb'))
        def nets():
            return Counter(t.GetNetname() for t in board.GetTracks())
        rows[folder.name] = row = {'loaded':nets()}
        board.BuildConnectivity()
        row['connected'] = nets()
        filler = pcbnew.ZONE_FILLER(board)
        filler.Fill(board.Zones())
        row['refilled'] = nets()
    results[root.name] = rows
print(json.dumps(results,indent=2))
