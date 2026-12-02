#!/usr/bin/env bash
set -euo pipefail
source scripts/env.sh
mode=${1:?Specify pre-optimization or bounded-items}
affinity=${2:?Specify default or one-cpu}
source_case=artifacts/optimization/runs/20261202T171538050000Z-primary-micro-budget-full/case3/dense_escape_candidate
output=${3:?Specify a new output directory}
mkdir "$output"
cp "$source_case/board.dsn" "$output/board.dsn"
actual_input=$(sha256sum "$output/board.dsn")
actual_router=$(sha256sum bin/fastroute)
expected_input=$(jq -er '.comparisons[0].dsn_sha256' artifacts/optimization/diagnostics/20261202-case3-dense-route-variance/comparison.json)
expected_router=$(jq -er '.solver_executables_sha256.fastroute' "${source_case%/case3/*}/manifest.json")
[[ ${actual_input%% *} == "$expected_input" && ${actual_router%% *} == "$expected_router" ]]
printf '%s\n' "$actual_input" "$actual_router" > "$output/inputs.sha256"
command=(bin/fastroute -de "$output/board.dsn" -do "$output/board_fastroute.ses"
  "--report=$output/fastroute_report.json" --max-time=145
  --time-limit-mode=count --no-time-limits --multi-start=2
  --router.autorouter.max_threads=2 --router.neck_width_um=125 --router.min_trace_width_um=125
  --layer-heights=0.035,0.245,1.328,1.591 --router.copper_to_edge_clearance_um=500)
case "$mode" in
  pre-optimization) command+=(--router.optimizer.enabled=false) ;;
  bounded-items) command+=(--router.optimizer.max_passes=1 --router.optimizer.max_items=96) ;;
  *) exit 2 ;;
esac
case "$affinity" in
  default) runner=(timeout 160s) ;;
  one-cpu) runner=(timeout 160s taskset -c 0) ;;
  *) exit 2 ;;
esac
printf '%q ' "${runner[@]}" "${command[@]}" > "$output/command.txt"
printf '\n' >> "$output/command.txt"
set +e
"${runner[@]}" "${command[@]}" > "$output/router.log" 2>&1
status=$?
set -e
printf '%s\n' "$status" > "$output/exit_code.txt"
exit "$status"
