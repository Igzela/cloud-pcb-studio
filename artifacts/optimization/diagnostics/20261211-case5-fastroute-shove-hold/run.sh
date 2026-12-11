#!/usr/bin/env bash
set -euo pipefail
source scripts/env.sh
study=$(realpath "$1")
control=$(realpath "$2")
router=$(realpath "$3")
test "$(git rev-parse HEAD)" = 0b607bc75c91ecaf24c372f5f27ae313e8ef3df9
test -z "$(git status --porcelain -- cloud_pcb scripts tests)"
test -z "${FASTROUTE_PAIR_HOLD+x}"
test "$(sha256sum "$router" | cut -d ' ' -f1)" = a4efebd6bfbb6614c9bac0535441dd65983d1a8e2cb3e00ebcf3ce90f2757d9f
(cd "$control" && sha256sum --status -c INPUTS.sha256)
out="$study/pass-8"
mkdir "$out"
cmd=("$router" -de "$control/prepared/board_fastroute_initial.dsn"
  -do "$out/board.ses" "--report=$out/report.json" "--pairs=$control/prepared/diff_pairs.txt"
  --router.neck_width_um=160 --router.min_trace_width_um=125 --layer-heights=0.035,0.245,1.328,1.591
  --router.copper_to_edge_clearance_um=500 --no-neckdown-classes=DIFF_PAIR_004,DIFF_PAIR_007
  -mp 8 --multi-start=1 --router.autorouter.max_threads=1 --router.optimizer.enabled=false
  --no-time-limits --time-limit-mode=count --max-time=160)
{
  printf 'FASTROUTE_PAIR_HOLD=shove'
  printf ' %q' "${cmd[@]}"
  printf '\n'
} > "$out/command.txt"
rc=0
FASTROUTE_PAIR_HOLD=shove timeout --kill-after=10s 180s nice -n 10 "${cmd[@]}" > "$out/router.log" 2>&1 || rc=$?
printf '%s\n' "$rc" > "$out/exit.txt"
(cd "$control" && sha256sum --status -c INPUTS.sha256)
test -z "$(git status --porcelain -- cloud_pcb scripts tests)"
