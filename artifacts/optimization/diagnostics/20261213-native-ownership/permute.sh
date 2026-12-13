set -eu
d=$1
z=$2
source scripts/env.sh
python "$d/permute.py" "$z"
for input in "$z"/permutations/*.kicad_pcb; do
  out=${input%.kicad_pcb}
  source scripts/env.sh
  /usr/bin/python3 "$d/native.py" "$input" "$out"
  kicad-cli pcb export gerbers -l In2.Cu -o "$out/" "$out/refilled.kicad_pcb"
done
