set -eu
for i in 1 2 3 4 5 10 11; do
  board="$1/test$i"
  mkdir "$board/regions"
  kicad-cli pcb export gerbers -l F.Cu,In1.Cu,In2.Cu,B.Cu -o "$board/regions/" "$board/refilled.kicad_pcb"
done
