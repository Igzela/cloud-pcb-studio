set -eu
d=$1
z=$2
for arm in POWER_island GND_In2_Cu; do
  sed "/(name \"$arm\")/a\    (priority 1)" "$z/test11/input.kicad_pcb" >"$z/$arm.kicad_pcb"
  source scripts/env.sh
  /usr/bin/python3 "$d/native.py" "$z/$arm.kicad_pcb" "$z/$arm"
done
source scripts/env.sh
python "$d/split.py" "$z"
for arm in separate holes; do
  source scripts/env.sh
  /usr/bin/python3 "$d/native.py" "$z/$arm.kicad_pcb" "$z/$arm"
done
for arm in POWER_island GND_In2_Cu test11 separate holes; do
  for stage in input refilled; do
    out="$z/$arm/$stage"
    mkdir "$out"
    kicad-cli pcb export gerbers -l In2.Cu -o "$out/" "$out.kicad_pcb"
  done
done
