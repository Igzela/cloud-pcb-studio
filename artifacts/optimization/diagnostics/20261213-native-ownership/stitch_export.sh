set -eu
source scripts/env.sh
dir=$1
mkdir "$dir/cam"
kicad-cli pcb export gerbers -l F.Cu,In1.Cu,In2.Cu,B.Cu -o "$dir/cam/" "$dir/filled.kicad_pcb"
kicad-cli pcb export drill --excellon-separate-th -o "$dir/cam/" "$dir/filled.kicad_pcb"
timeout 60 kicad-cli pcb drc --all-track-errors --format json -o "$dir/drc.json" "$dir/filled.kicad_pcb"
