set -eu
d=$1
out=$2
for board in "$out"/*.kicad_pcb; do
  arm=${board%.kicad_pcb}
  mkdir "$arm"
  source scripts/env.sh
  /usr/bin/python3 "$d/isolation_fill.py" "$board" "$arm/base-remove"
  source scripts/env.sh
  kicad-cli pcb drc --all-track-errors --format json -o "$arm/drc.json" "$arm/base-remove/filled.kicad_pcb"
done
