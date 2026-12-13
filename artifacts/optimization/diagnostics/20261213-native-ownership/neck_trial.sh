set -eu
d=$1
z=$2
out=$3
mkdir "$out"
for n in 10 5; do
  control="$z/isolate/test$n/base-remove"
  testdir="$out/test$n"
  source scripts/env.sh
  python "$d/neck_detour.py" "$z/test$n/loaded.kicad_pcb" "$d/isolation$n.json" "$d/obstacles$n.json" "$testdir.kicad_pcb" >"$testdir.json"
  mkdir "$testdir"
  source scripts/env.sh
  /usr/bin/python3 "$d/isolation_fill.py" "$testdir.kicad_pcb" "$testdir/base-remove"
  arm="$testdir/base-remove"
  kicad-cli pcb export gerbers -l In2.Cu -o "$arm/" "$arm/filled.kicad_pcb"
  kicad-cli pcb export drill --excellon-separate-th -o "$arm/" "$arm/filled.kicad_pcb"
  for mode in control arm; do
    timeout 50 kicad-cli pcb drc --format json --all-track-errors -o "$testdir/$mode.json" "${!mode}/filled.kicad_pcb"
  done
done
