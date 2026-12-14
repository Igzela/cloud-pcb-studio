set -eu
for n in 1 2 4 5 10; do
  for stage in input refilled; do
    path="$1/test$n/$stage"
    mkdir "$path"
    kicad-cli pcb export gerbers -l In1.Cu,In2.Cu -o "$path/" "$path.kicad_pcb"
    kicad-cli pcb export drill --excellon-separate-th -o "$path/" "$path.kicad_pcb"
  done
done
