"""Run via system Python, in a new directory per board. Never save to the input."""
from pathlib import Path
import sys
import shutil
import pcbnew

src, folder = map(Path,sys.argv[1:])
folder.mkdir()
copy = folder/'input.kicad_pcb'
shutil.copyfile(src,copy)
board = pcbnew.LoadBoard(str(copy))
if not board:
    raise RuntimeError("KiCad returned no board")
def save(stage):
    if not pcbnew.SaveBoard(str(folder/(stage+'.kicad_pcb')),board):
        raise RuntimeError(stage)
    print(stage,len(board.GetTracks()),flush=True)
save('loaded')
board.BuildConnectivity()
save('connected')
filler = pcbnew.ZONE_FILLER(board)
filler.Fill(board.Zones())
save('refilled')
