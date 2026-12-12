#!/usr/bin/env bash
set -eu
here=$(dirname "$(realpath "$0")")
out=$(realpath "$2")
bin=$(realpath "$3")
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$here/import_only.py" "$1" "$out"
for folder in "$out"/case*/{source,locked}; do
  source scripts/env.sh
  (cd "$folder"
   timeout 30 "$bin" -de board.dsn -do result.ses --report=report.json -mp 1 --multi-start=1 \
    --router.autorouter.ignore_net_classes="$(cat classes)" --router.fanout.enabled=false \
    --router.optimizer.enabled=false > native.log 2>&1)
done
