# Scratch copies of exposed boards only.
set -eu
d=$1
z=$2
base=$3
mkdir "$z"
for i in 5 1 2 3 4 10 11; do
  src="$base/case$i/routed.kicad_pcb"
  source scripts/env.sh
  timeout 45 /usr/bin/python3 "$d/native.py" "$src" "$z/case$i" || echo "Native input unavailable: $i"
  sed 's/(fill yes (mode solid)/(filled_areas_thickness no) (fill yes/g' "$src" > "$z/test$i.kicad_pcb"
  source scripts/env.sh
  timeout 45 /usr/bin/python3 "$d/native.py" "$z/test$i.kicad_pcb" "$z/test$i"
done
sed 's/(fill yes (mode solid)/(fill yes/g' "$z/case5/input.kicad_pcb" > "$z/bare.kicad_pcb"
sed 's/(filled_areas_thickness no)/(filled_areas_thickness yes)/g' "$z/test5.kicad_pcb" > "$z/yes.kicad_pcb"
for arm in bare yes; do
  source scripts/env.sh
  timeout 45 /usr/bin/python3 "$d/native.py" "$z/$arm.kicad_pcb" "$z/$arm"
done
