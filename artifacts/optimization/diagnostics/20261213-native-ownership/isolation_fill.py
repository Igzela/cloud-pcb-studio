"""Diagnostic KiCad 9 refills only. Retained islands are never a routing candidate."""
from pathlib import Path
import shutil
import sys
import pcbnew as pcb

src, dest = map(Path, sys.argv[1:])
dest.mkdir()
shutil.copyfile(src, dest / 'input.kicad_pcb')
board = pcb.LoadBoard(str(dest / 'input.kicad_pcb'))
if not board:
    raise RuntimeError('load failed')
zone, = [z for z in board.Zones() if z.GetLayer() == pcb.In2_Cu and z.GetNetname().endswith('GND')]
assert list(zone.GetLayerSet().Seq()) == [pcb.In2_Cu]
assert zone.GetIslandRemovalMode() == pcb.ISLAND_REMOVAL_MODE_ALWAYS
setting, mode = dest.name.split('-')
if setting == 'width':
    zone.SetMinThickness(zone.GetMinThickness() + pcb.FromMM(.01))
elif setting == 'gap':
    zone.SetLocalClearance(zone.GetLocalClearance() + pcb.FromMM(.01))
elif setting != 'base':
    raise ValueError(setting)
if mode == 'retain':
    zone.SetIslandRemovalMode(pcb.ISLAND_REMOVAL_MODE_NEVER)
elif mode != 'remove':
    raise ValueError(mode)
board.BuildConnectivity()
filler = pcb.ZONE_FILLER(board)
if not filler.Fill(board.Zones()):
    raise RuntimeError('fill failed')
if not pcb.SaveBoard(str(dest / 'filled.kicad_pcb'), board):
    raise RuntimeError('save failed')
