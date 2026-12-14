set -eu
z=$1
for name in test11/input test11/refilled separate-priority1/refilled separate-priority2/refilled holes-priority1/refilled holes-priority2/refilled; do
  out="$z/planes/${name%/*}-${name#*/}"
  mkdir "$out"
  kicad-cli pcb export gerbers -l In1.Cu,In2.Cu -o "$out/" "$z/$name.kicad_pcb"
  kicad-cli pcb export drill --excellon-separate-th -o "$out/" "$z/$name.kicad_pcb"
done
