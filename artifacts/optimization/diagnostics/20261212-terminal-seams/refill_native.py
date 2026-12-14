"""Run with KiCad's system Python on scratch copies only."""
import sys
from pathlib import Path
import pcbnew

for folder in map(Path, sys.argv[1:]):
    board = pcbnew.LoadBoard(str(folder/'input.kicad_pcb'))
    board.BuildConnectivity()
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    assert pcbnew.SaveBoard(str(folder/'board.kicad_pcb'), board)
