#!/usr/bin/env bash
set -euo pipefail
d=$(realpath "$1")
printf '%s  %s\n' 3060bcabf6bd3cc770f3611bec2ef7c973ab5b766fd7e812927ffe056ae47861 "$d/original/board.kicad_pcb" | sha256sum -c --status
mkdir -p "$d/edited"
sed '/^        (xy 7\.3836 54\.4086)$/d' "$d/original/board.kicad_pcb" > "$d/edited/board.kicad_pcb"
for arm in original edited; do
  sed "s/(fill yes (mode solid)/(fill yes/g" "$d/$arm/board.kicad_pcb" > "$d/$arm/native.kicad_pcb"
  kicad-cli pcb export gerbers -l F.Cu -o "$d/$arm/" "$d/$arm/native.kicad_pcb"
  source scripts/env.sh
  rc=0
  python -m scripts.compare_reference_pours "$d/$arm/board.kicad_pcb" "$d/$arm/board.kicad_pcb" --net GND --layer F.Cu > "$d/$arm.json" || rc=$?
  if [[ "$arm" = original ]]; then test "$rc" = 2; else test "$rc" = 0; fi
done
for arm in original edited; do
  sed -e '/^%TF.CreationDate,/d' -e '/^G04 Created by KiCad .* date /d' "$d/$arm/native-F_Cu.gtl" > "$d/$arm/normalized.gtl"
done
cmp "$d/original/normalized.gtl" "$d/edited/normalized.gtl"
