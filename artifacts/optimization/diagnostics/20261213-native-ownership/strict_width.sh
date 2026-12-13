set -eu
d=$1
z=$2
mkdir "$z/strict"
for n in 2 5 10; do
  src=$z/test$n/input.kicad_pcb
  dest=$z/strict/test$n
  sed '/(layer "In2.Cu") (name "GND_In2_Cu")/,/(min_thickness /s/(min_thickness 0.2)/(min_thickness 0.21)/' "$src" > "$dest.kicad_pcb"
  test "$(diff "$src" "$dest.kicad_pcb" |grep -c '^>')" -eq 1
  source scripts/env.sh
  /usr/bin/python3 "$d/native.py" "$dest.kicad_pcb" "$dest"
  mkdir "$dest/refilled"
  kicad-cli pcb export gerbers -l In2.Cu -o "$dest/refilled/" "$dest/refilled.kicad_pcb"
  kicad-cli pcb export drill --excellon-separate-th -o "$dest/refilled/" "$dest/refilled.kicad_pcb"
  timeout 40 kicad-cli pcb drc --format json --all-track-errors -o "$dest/check.json" "$dest/refilled.kicad_pcb"
done
