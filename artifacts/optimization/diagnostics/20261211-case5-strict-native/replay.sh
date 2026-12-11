#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 4 ]]; then
  printf 'Usage from the repository root: %s original.kicad_pcb effective_spec.json blind_run_report.json output-directory\n' "$0" >&2
  exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
original=$1
spec=$2
report=$3
out=$4
mkdir -p "$out"
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
run_python() {
  (source scripts/env.sh && python "$@")
}
run_pcbnew() {
  (source scripts/env.sh && /usr/bin/python3 "$@")
}

run_python "$here/detour.py" "$original" "$spec" "$report" > "$out/search.json"
run_pcbnew -c 'import pcbnew,sys; b=pcbnew.LoadBoard(sys.argv[1]); b.BuildConnectivity(); assert pcbnew.ZONE_FILLER(b).Fill(b.Zones()); assert pcbnew.SaveBoard(sys.argv[2], b)' "$original" "$out/control-refilled.kicad_pcb"
run_pcbnew "$here/refill.py" "$original" "$out/search.json" "$out/candidate-refilled.kicad_pcb"

for kind in original control candidate; do
  pcb="$out/$kind-refilled.kicad_pcb"
  if [[ $kind == original ]]; then pcb=$original; fi
  mkdir -p "$out/$kind-gerber"
  kicad-cli pcb export gerbers -l F.Cu,In1.Cu,In2.Cu,B.Cu,F.Mask,F.Paste,Edge.Cuts -o "$out/$kind-gerber/" "$pcb"
  kicad-cli pcb export drill --excellon-separate-th --output "$out/$kind-gerber/" "$pcb"
  if [[ $kind != original ]]; then
    kicad-cli pcb drc --all-track-errors --format json --output "$out/native-$kind-drc.json" "$pcb"
  fi
done

run_python "$here/verify.py" "$original" "$out/control-refilled.kicad_pcb" "$out/candidate-refilled.kicad_pcb" \
  "$spec" "$report" "$out/search.json" "$out/control-gerber" "$out/candidate-gerber" > "$out/verify.json"
run_python "$here/cam_summary.py" "$out" > "$out/native-cam-summary.json"
run_python "$here/adjacent_planes.py" "$out" "$original" "$spec" > "$out/differential-plane-projections.json"
run_python "$here/../20261210-terminal-pad-bypass/measure.py" \
  "original,$original,$spec" "control,$out/control-refilled.kicad_pcb,$spec" \
  "candidate,$out/candidate-refilled.kicad_pcb,$spec" > "$out/pad-bypass-all.json"
run_python "$here/check_drc.py" "$out" > "$out/drc-comparison.json"
