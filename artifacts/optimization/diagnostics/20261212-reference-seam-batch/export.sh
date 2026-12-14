#!/usr/bin/env bash
set -euo pipefail
run=$(realpath "$1")
out=$(realpath "$2")
here=$(dirname "$(realpath "$0")")
for id in case1 case2 case3 case4 case5 case10 case11; do
  mkdir -p "$out/$id/original" "$out/$id/merged"
  source scripts/env.sh
  python "$here/merge.py" "$run/$id/routed.kicad_pcb" "$out/$id/merged.kicad_pcb" > "$out/$id/stats.json"
  for arm in original merged; do
    pcb="$run/$id/routed.kicad_pcb"
    if [[ "$arm" == merged ]]; then pcb="$out/$id/merged.kicad_pcb"; fi
    sed 's/(fill yes (mode solid)/(fill yes/g' "$pcb" > "$out/$id/$arm/native.kicad_pcb"
    kicad-cli pcb export gerbers -l F.Cu,In1.Cu,In2.Cu,B.Cu -o "$out/$id/$arm/" "$out/$id/$arm/native.kicad_pcb"
  done
done
