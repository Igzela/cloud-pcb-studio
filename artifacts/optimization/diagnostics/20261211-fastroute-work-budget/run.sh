#!/usr/bin/env bash
set -euo pipefail
source scripts/env.sh
dir=$1
sha256sum --status -c "$dir/inputs.sha256"
for arm in first second; do
    mkdir "$dir/$arm"
    rc=0
    timeout --kill-after=10s 100s nice -n 10 fastroute \
        -de "$dir/micro-selected.dsn" -do "$dir/$arm/board.ses" "--report=$dir/$arm/report.json" \
        -mp 3 --multi-start=1 --router.autorouter.max_threads=1 --router.optimizer.enabled=false \
        --no-time-limits --time-limit-mode=count --max-time=90 > "$dir/$arm/router.log" 2>&1 || rc=$?
    printf '%s\n' "$rc" > "$dir/$arm/exit.txt"
done
