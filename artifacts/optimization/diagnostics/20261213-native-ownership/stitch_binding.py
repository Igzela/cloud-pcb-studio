"""Bind KiCad 9 control artwork to the board using a second isolated export."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from stitch_anchor import require

NAMES = ('filled-F_Cu.gtl','filled-In1_Cu.g1','filled-In2_Cu.g2','filled-B_Cu.gbl',
         'filled-PTH.drl','filled-NPTH.drl')
STAMP = rb'\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[+-]\d\d:?\d\d|Z)?'
HEADERS = (
    rb'(%TF\.CreationDate,)' + STAMP + rb'(\*%)',
    rb'(G04 Created by KiCad \(PCBNEW [^*\r\n]+\) date )' + STAMP + rb'(\*)',
    rb'(; DRILL file \{KiCad [^}\r\n]+\} date )' + STAMP + rb'()',
    rb'(; #@! TF\.CreationDate,)' + STAMP + rb'()',
)


def normalized(raw):
    lines=raw.split(b'\n')
    for i, line in enumerate(lines[:12]):
        for header in HEADERS:
            match=re.fullmatch(header,line)
            if match:
                lines[i]=match[1]+b'<time>'+match[2]
                break
    return hashlib.sha256(b'\n'.join(lines)).hexdigest()


def manifest(folder):
    require({p.name for p in folder.iterdir()}==set(NAMES)|{'filled-job.gbrjob'},'unexpected export set')
    return {name:normalized((folder/name).read_bytes()) for name in NAMES}


def verify(control):
    saved=manifest(control/'cam')
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        for ext in ('kicad_pcb','kicad_pro'):
            shutil.copyfile(control/f'filled.{ext}',root/f'filled.{ext}')
        out=root/'cam'
        out.mkdir()
        for args in [('gerbers','-l','F.Cu,In1.Cu,In2.Cu,B.Cu'),('drill','--excellon-separate-th')]:
            subprocess.run(['kicad-cli','pcb','export',*args,'-o',str(out)+'/',str(root/'filled.kicad_pcb')],
                           timeout=60,check=True,stdout=subprocess.DEVNULL)
        fresh=manifest(out)
        for name in NAMES:
            require(saved[name]==fresh[name],f'export mismatch: {name}')
    return saved
