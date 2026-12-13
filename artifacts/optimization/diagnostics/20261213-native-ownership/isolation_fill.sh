set -eu
d=$1
z=$2
out=$3
mkdir "$out"
for n in 10 5 2; do
  mkdir "$out/test$n"
  for setting in base width gap; do
    for mode in remove retain; do
      dir="$out/test$n/$setting-$mode"
      source scripts/env.sh
      /usr/bin/python3 "$d/isolation_fill.py" "$z/test$n/loaded.kicad_pcb" "$dir"
      kicad-cli pcb export gerbers -l In2.Cu -o "$dir/" "$dir/filled.kicad_pcb"
      kicad-cli pcb export drill --excellon-separate-th -o "$dir/" "$dir/filled.kicad_pcb"
    done
  done
done
