"""Use disposable copies of real CAM groups to test stale and altered inputs."""
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from stitch_binding import manifest, normalized, verify, NAMES
from stitch_anchor import require

control, repeat=map(Path,sys.argv[1:])
original=manifest(control/'cam')
require(original==manifest(repeat/'cam'),'timestamp-only re-export changed')
with TemporaryDirectory() as tmp:
    copy=Path(tmp)/'copy'
    shutil.copytree(control,copy)
    for name in NAMES:
        file=copy/'cam'/name
        raw=file.read_bytes()
        file.write_bytes(raw+b'X100Y100D03*\n')
        require(manifest(copy/'cam')[name]!=original[name],'altered data not detected')
        file.write_bytes(raw)
    for name in ('filled-F_Cu.gtl','filled-PTH.drl'):
        file=copy/'cam'/name
        raw=file.read_bytes()
        lines=raw.splitlines(keepends=True)
        idx=next(i for i,s in enumerate(lines) if s.startswith(b'X'))
        del lines[idx]
        file.write_bytes(b''.join(lines))
        try:
            verify(copy)
        except ValueError as exc:
            require(str(exc)=='export mismatch: '+name,str(exc))
        else:
            raise AssertionError('removed manufacturing instruction accepted')
        file.write_bytes(raw)
    base=b'%TF.CreationDate,2026-12-12T10:20:30+00:00*%'
    require(normalized(base)!=normalized(base+b'X100Y200D03*'),'extra command ignored')
    (copy/'cam/extra.gbl').touch()
    try:
        manifest(copy/'cam')
    except ValueError:
        pass
    else:
        raise AssertionError('extra file accepted')
print('1 repeated CAM group, 10 rejection controls')
