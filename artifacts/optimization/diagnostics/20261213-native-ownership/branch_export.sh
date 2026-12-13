set -eu
base=$1
out=$2
mkdir "$out"
source scripts/env.sh
for n in 1 10 11; do
  dir="$out/case$n"
  mkdir "$dir"
  sed 's/(fill yes (mode solid)/(filled_areas_thickness no) (fill yes/g' "$base/case$n/routed.kicad_pcb" > "$dir/board.kicad_pcb"
  kicad-cli pcb export gerbers -l F.Cu,B.Cu -o "$dir/" "$dir/board.kicad_pcb"
  kicad-cli pcb export drill --excellon-separate-th -o "$dir/" "$dir/board.kicad_pcb"
done
