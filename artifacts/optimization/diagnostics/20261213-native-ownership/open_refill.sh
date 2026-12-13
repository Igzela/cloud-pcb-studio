set -eu
d=$1
base=$2
donor=$3
stages=$4
out=$5
mkdir "$out"
for name in base donor stage0 stage1; do
  case "$name" in
    base) src="$base/routed.kicad_pcb";;
    donor) src="$donor/routed.kicad_pcb";;
    *) src="$stages/$name.kicad_pcb";;
  esac
  mkdir "$out/$name"
  sed "s/(fill yes (mode solid)/(filled_areas_thickness no) (fill yes/g" "$src" > "$out/$name/modern.kicad_pcb"
  src="$out/$name/modern.kicad_pcb"
  source scripts/env.sh
  /usr/bin/python3 "$d/isolation_fill.py" "$src" "$out/$name/base-remove"
done
