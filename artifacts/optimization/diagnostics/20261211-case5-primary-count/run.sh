#!/usr/bin/env bash
set -euo pipefail
source scripts/env.sh
round=$(realpath "$1")
router=$(realpath "$2")
test "$(git rev-parse HEAD)" = "$(cat "$round/source-commit.txt")"
test -z "$(git status --porcelain -- cloud_pcb scripts tests)"
test "$(sha256sum "$router" | cut -d ' ' -f1)" = a4efebd6bfbb6614c9bac0535441dd65983d1a8e2cb3e00ebcf3ce90f2757d9f
(cd "$round" && sha256sum --status -c INPUTS.sha256)
mapfile -t frozen < <(jq -er '.[]' "$round/prepared-command.json")
test "${frozen[0]}" = fastroute
physical=()
for option in "${frozen[@]:5}"; do
    case "$option" in
        --report=*|--max-time=*|--multi-start=*|--router.autorouter.max_threads=*|--pairs=*) ;;
        --router.neck_width_um=*|--router.min_trace_width_um=*|--layer-heights=*|--router.copper_to_edge_clearance_um=*|--no-neckdown-classes=*) physical+=("$option") ;;
        *) printf 'Unexpected option %s\n' "$option" >&2; exit 1 ;;
    esac
done
test "${#physical[@]}" = 5
for passes in 8 18; do
    arm="$round/pass-$passes"
    mkdir "$arm"
    command=("$router" -de "$round/prepared/board_fastroute_initial.dsn" -do "$arm/board.ses"
        "--report=$arm/report.json" "--pairs=$round/prepared/diff_pairs.txt" "${physical[@]}"
        -mp "$passes" --multi-start=1 --router.autorouter.max_threads=1 --router.optimizer.enabled=false
        --no-time-limits --time-limit-mode=count --max-time=160)
    printf '%q ' "${command[@]}" > "$arm/command.txt"
    printf '\n' >> "$arm/command.txt"
    rc=0
    timeout --kill-after=10s 180s nice -n 10 "${command[@]}" > "$arm/router.log" 2>&1 || rc=$?
    printf '%s\n' "$rc" > "$arm/exit.txt"
    (cd "$round" && sha256sum --status -c INPUTS.sha256)
done
test "$(git rev-parse HEAD)" = "$(cat "$round/source-commit.txt")"
test -z "$(git status --porcelain -- cloud_pcb scripts tests)"
