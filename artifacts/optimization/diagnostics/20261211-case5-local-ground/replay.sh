#!/usr/bin/env bash
set -euo pipefail
d=$(realpath "$1")
run_python() {
  source scripts/env.sh
  PYTHONPATH=. python "$@"
}
run_python "$d/cut.py" "$d" > "$d/audit.json"
mkdir -p "$d/candidate-gerber"
kicad-cli pcb export gerbers -l F.Cu,In1.Cu,In2.Cu,B.Cu,F.Mask,F.Paste,Edge.Cuts -o "$d/candidate-gerber/" "$d/local.kicad_pcb"
kicad-cli pcb export drill --excellon-separate-th --output "$d/candidate-gerber/" "$d/local.kicad_pcb"
kicad-cli pcb drc --all-track-errors --format json --output "$d/candidate-drc.json" "$d/local.kicad_pcb"
run_python "$d/ground.py" "$d" > "$d/ground.json"
run_python "$d/adjacent_planes.py" "$d" "$d/supplier-pad-clearance.kicad_pcb" "$d/effective_spec.json" > "$d/projections.json"
run_python "$d/verify.py" "$d/supplier-pad-clearance.kicad_pcb" "$d/supplier-pad-clearance.kicad_pcb" "$d/local.kicad_pcb" "$d/effective_spec.json" "$d/blind_run_report.json" "$d/search.json" "$d/original-gerber" "$d/candidate-gerber" > "$d/native.json"
run_python "$d/compare.py" "$d" > "$d/comparison.json"
run_python "$d/coverage.py" "$d" > "$d/coverage.json"
run_python "$d/return_vias.py" "$d" > "$d/return-vias.json"
