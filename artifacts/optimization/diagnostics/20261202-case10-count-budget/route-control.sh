#!/usr/bin/env bash
set -euo pipefail
source scripts/env.sh
affinity=${1:?Specify default or one-cpu}
out=${2:?Specify a new output directory}
run=artifacts/optimization/runs/20261202T171538050000Z-primary-micro-budget-full
source_case="$run/case10/dense_escape_candidate"
comparison=artifacts/optimization/diagnostics/20261202-case10-dense-route-variance/comparison.json
mkdir "$out"
cp "$source_case/board.dsn" "$source_case/pair_tuning.txt" "$out/"
expected_dsn=$(jq -er '.samples[0].dsn_sha256' "$comparison")
expected_tuning=$(jq -er '.samples[0].tuning_sha256' "$comparison")
expected_router=$(jq -er '.solver_executables_sha256.fastroute' "$run/manifest.json")
printf '%s  %s\n' "$expected_dsn" "$out/board.dsn" "$expected_tuning" "$out/pair_tuning.txt" \
  "$expected_router" bin/fastroute > "$out/inputs.sha256"
sha256sum --status -c "$out/inputs.sha256"
command=(bin/fastroute -de "$out/board.dsn" -do "$out/board_fastroute.ses"
  "--report=$out/fastroute_report.json" "--tune=$out/pair_tuning.txt" --max-time=145
  --time-limit-mode=count --no-time-limits --multi-start=2
  --router.autorouter.max_threads=2 --router.neck_width_um=125 --router.min_trace_width_um=125
  --layer-heights=0.035,0.245,1.328,1.591 --router.copper_to_edge_clearance_um=500
  --router.optimizer.max_passes=1 --router.optimizer.max_items=96)
case "$affinity" in
  default) runner=(timeout 160s) ;;
  one-cpu) runner=(timeout 160s taskset -c 0) ;;
  *) exit 2 ;;
esac
printf '%q ' "${runner[@]}" "${command[@]}" > "$out/command.txt"
printf '\n' >> "$out/command.txt"
status=0
"${runner[@]}" "${command[@]}" > "$out/router.log" 2>&1 || status=$?
printf '%s\n' "$status" > "$out/exit_code.txt"
exit "$status"
