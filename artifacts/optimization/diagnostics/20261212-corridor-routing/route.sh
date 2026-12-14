#!/usr/bin/env bash
set -euo pipefail
run=$(realpath "$1")
out=$(realpath "$2")
bin=$(realpath "$3")
here=$(dirname "$(realpath "$0")")
mkdir "$out"
sha256sum "$bin" > "$out/tool.sha256"
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$here/../20261212-blind-corridors/import_only.py" "$run" "$out"
for id in case5 case1 case4; do
  options=()
  classes=$(sed -n "s/.*net class '\([^']*\)': no neck-down.*/\1/p" "$run/$id/fastroute_primary.log" |sort -u|paste -sd, -)
  if [[ -n "$classes" ]]; then options+=("--no-neckdown-classes=$classes"); fi
  for arm in source locked; do
    (
      source scripts/env.sh
      cd "$out/$id/$arm"
      cp "$run/$id/diff_pairs.txt" .
      sha256sum board.dsn diff_pairs.txt > inputs.sha256
      echo "${options[*]}" > options.txt
      rc=0
      timeout 150 "$bin" -de board.dsn -do result.ses --report=report.json -mp 1 --multi-start=1 \
        --router.autorouter.max_threads=1 --router.optimizer.enabled=false --time-limit-mode=count \
        --router.neck_width_um=160 --router.min_trace_width_um=125 \
        --layer-heights=0.035,0.245,1.328,1.591 --router.copper_to_edge_clearance_um=500 \
        --pairs=diff_pairs.txt "${options[@]}" >native.log 2>&1 || rc=$?
      echo "$rc" > exit.txt
      echo "$id $arm exit $rc"
      tail -3 native.log
    ) &
  done
  wait
done
