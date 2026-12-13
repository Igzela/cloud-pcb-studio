set -eu
d=$1
z=$2
for arm in separate holes; do
  sed '/(name "POWER_island")/a\    (priority 1)' "$z/$arm.kicad_pcb" >"$z/$arm-priority.kicad_pcb"
  for n in 1 2; do
    dir="$z/$arm-priority$n"
    source scripts/env.sh
    /usr/bin/python3 "$d/native.py" "$z/$arm-priority.kicad_pcb" "$dir"
    for stage in input refilled; do
      mkdir "$dir/$stage"
      kicad-cli pcb export gerbers -l In2.Cu -o "$dir/$stage/" "$dir/$stage.kicad_pcb"
    done
    timeout 40 kicad-cli pcb drc --all-track-errors --format json -o "$dir/drc.json" "$dir/refilled.kicad_pcb"
  done
done
