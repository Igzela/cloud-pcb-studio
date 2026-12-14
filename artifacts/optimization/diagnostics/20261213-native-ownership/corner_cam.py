"""Probe oval and roundrect corners using KiCad's own Gerber aperture primitives."""
import json
from pathlib import Path
import subprocess
import sys

from gerbonara.graphic_objects import Flash, Line
from kiutils.board import Board
from cloud_pcb.verify_gate import differential_paths
from terminal_cam import coupon
from island import digest, GerberFile
from stitch_anchor import require


def create(folder,shape,offset):
    folder.mkdir()
    text=coupon(0,False)
    first='(pad "1" thru_hole circle (at 0 0) (size 0.6 0.6)'
    repl=f'(pad "1" thru_hole {shape} (at 0 0) (size 1.2 0.6)'
    if shape=='roundrect':
        repl+=' (roundrect_rratio 0.25)'
    text=text.replace(first,repl,1)
    before='(segment (start 9 10) (end 15 10)'
    require(before in text,'unexpected coupon')
    y=round(10+offset,5)
    text=text.replace(before,f'(segment (start 10.65 {y}) (end 11 {y})')
    path=folder/'corner.kicad_pcb'
    path.write_text(text)
    subprocess.run(['kicad-cli','pcb','export','gerbers','-l','B.Cu','-o',str(folder)+'/',str(path)],
                   check=True,stdout=sys.stderr,timeout=30)
    return path


if __name__=='__main__':
    root=Path(sys.argv[1])
    root.mkdir()
    for shape, offsets in [('oval',(.19,.30)),('roundrect',(.29,.34))]:
        for offset in offsets:
            create(root/f'{shape}-{offset}',shape,offset)
