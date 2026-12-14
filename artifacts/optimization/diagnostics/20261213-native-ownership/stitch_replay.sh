# Run from the main checkout with new scratch outputs only.
set -eu
d=$1
z=$2
base=$3
out=$4
export PYTHONPATH="$PWD"
mkdir "$out"
for n in 10 5 2; do
  t="$out/test$n"
  mkdir -p "$t/control"
  cp "$z/isolate/test$n/base-remove/filled.kicad_pcb" "$z/isolate/test$n/base-remove/filled.kicad_pro" "$t/control/"
  bash "$d/stitch_export.sh" "$t/control"
  source scripts/env.sh
  python "$d/stitch_plan.py" "$z/test$n" "$t/control" "$z/isolate/test$n/base-retain" "$base/case$n/effective_spec.json" "$d/corner$n.json" "$d/isolation$n.json" "$t/trial.kicad_pcb" > "$t/plan.json"
  status=$(jq -er .status "$t/plan.json")
  if [ "$status" = NO_OVERLAP ]; then continue; fi
  source scripts/env.sh
  python "$d/stitch_space.py" "$t" "$z/isolate/test$n/base-retain" "$d/interval$n.json" > "$out/space$n.json"
  if [ "$status" = NO_SITE ]; then continue; fi
  test "$status" = TRIAL
  source scripts/env.sh
  /usr/bin/python3 "$d/isolation_fill.py" "$t/trial.kicad_pcb" "$t/base-remove"
  bash "$d/stitch_export.sh" "$t/base-remove"
  source scripts/env.sh
  python "$d/stitch_controls.py" "$t"
  source scripts/env.sh
  python "$d/stitch_score.py" "$z/test$n" "$t" "$base/case$n/effective_spec.json" "$d/corner$n.json" > "$t/score.json"
  source scripts/env.sh
  python "$d/stitch_audit.py" "$t" "$base/case$n/effective_spec.json" "$d/corner$n.json" > "$out/audit$n.json"
done
