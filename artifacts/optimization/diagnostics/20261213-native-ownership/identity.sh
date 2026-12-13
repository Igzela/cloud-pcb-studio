# Hold each native assignment of zone IDs fixed across the width and priority comparisons.
set -eu
d=$1
z=$2
mkdir "$z/identity"
for source in test2 strict/test2; do
  for mode in tied power; do
    for width in 0.2 0.21; do
      name=${source//\//-}-$mode-$width
      dest="$z/identity/$name"
      sed '/(name "GND_In2_Cu")/,/(min_thickness /s/(min_thickness 0\.2[1]*)/(min_thickness '"$width"')/' "$z/$source/loaded.kicad_pcb" > "$dest.kicad_pcb"
      if [ "$mode" = power ]; then
        sed -i '/(name "POWER_island")/a\        (priority 1)' "$dest.kicad_pcb"
      fi
      source scripts/env.sh
      /usr/bin/python3 "$d/native.py" "$dest.kicad_pcb" "$dest"
      kicad-cli pcb export gerbers -l In2.Cu -o "$dest/" "$dest/refilled.kicad_pcb"
    done
  done
done
