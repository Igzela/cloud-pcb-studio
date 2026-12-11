#!/usr/bin/env bash
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
run=artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape
source_case="$run/case5"
manifest="$run/manifest.json"
manifest_sha=7309e96543ef15e2d5c2fa1afe3e53f37665e7d9bbe80f76fa3940542f46c418
printf '%s  %s\n' "$manifest_sha" "$manifest" | sha256sum --check --status

stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
source scripts/env.sh
python -m scripts.complete_fabrication_lands "$source_case" "$manifest" "$stage/completed" > "$stage/completed.json"
source scripts/env.sh
python -m scripts.verify_completed_fabrication_lands "$stage/completed" "$source_case" "$manifest" \
  > "$stage/verification.json"
jq -e '.status == "PASS" and .drill_evidence.status == "PASS"' "$stage/verification.json" > /dev/null

cp -R "$stage/completed" "$stage/changed"
sed -i '2i;post-archive review control' "$stage/changed/gerbers/PTH.drl"
height=$(jq -r '.board_outline_mm.height' "$source_case/effective_spec.json")
source scripts/env.sh
python -m scripts.verify_fabrication_drills "$stage/changed/routed.kicad_pcb" \
  "$stage/changed/gerbers/PTH.drl" "$stage/changed/gerbers/NPTH.drl" --y-flip-mm "$height" \
  > "$stage/changed-drills.json"

status=0
source scripts/env.sh
python -m scripts.verify_completed_fabrication_lands "$stage/changed" "$source_case" "$manifest" \
  > "$stage/changed-verification.json" || status=$?
test "$status" -eq 1
jq -e '.status == "REJECTED" and .error == "receipt mismatch: output_sha256 (gerbers/PTH.drl)"' \
  "$stage/changed-verification.json" > /dev/null

jq -n --argjson tampered_exit "$status" --slurpfile verified "$stage/verification.json" \
  --slurpfile tampered "$stage/changed-verification.json" --slurpfile tampered_drills "$stage/changed-drills.json" '
  {
    verified: ($verified[0] | {status, case_id, source_manifest_sha256, receipt_sha256, changed_artifacts,
      added_plated_lands, drill_evidence, inner_edge_before, inner_edge_after,
      copper_layers: (.plated_lands_after | with_entries(.value |= del(.findings)))}),
    tampered: ($tampered[0] + {exit_code: $tampered_exit, drill_geometry: $tampered_drills[0].status})
  }'
