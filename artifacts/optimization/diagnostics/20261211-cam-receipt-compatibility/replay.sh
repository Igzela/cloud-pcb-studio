#!/usr/bin/env bash
set -euo pipefail
old=$(realpath "$1")
current=$(realpath "$2")
run=$(realpath "$3")
results=$(realpath "$4")
manifest="$run/manifest.json"
printf '%s  %s\n' 7309e96543ef15e2d5c2fa1afe3e53f37665e7d9bbe80f76fa3940542f46c418 "$manifest" | sha256sum --status -c
test "$(git -C "$old" rev-parse HEAD)" = 0b607bc75c91ecaf24c372f5f27ae313e8ef3df9
test "$(git -C "$current" rev-parse HEAD)" = c2d1a66f79cf280bba6ce9f76067ba794d31f528
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
for id in "${@:5}"; do
  cd "$old"
  source scripts/env.sh
  python -m scripts.complete_fabrication_lands "$run/$id" "$manifest" "$scratch/$id" > "$scratch/receipt.json"
  cd "$current"
  source scripts/env.sh
  python -m scripts.verify_completed_fabrication_lands "$scratch/$id" "$run/$id" "$manifest" > "$scratch/result.json"
  jq -e 'select(.status=="PASS" and .drill_evidence.status=="PASS")
    | {case_id, status, source_manifest_sha256, receipt_sha256, output_sha256, added_plated_lands,
       copper_layers: (.plated_lands_after | map_values(del(.findings))), drill_evidence, inner_edge_after}' "$scratch/result.json" > "$results/$id.json"
  echo "$id verified"
done
