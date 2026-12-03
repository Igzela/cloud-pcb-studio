#!/usr/bin/env bash
set -euo pipefail
source scripts/env.sh
proof=${1:?Specify a scratch directory}
variant=primary-and-micro-route-budget
shared=(--cases case1 --variant "$variant" --case-timeout 900)
python -u -m scripts.optimize_pcb run "${shared[@]}" \
  --label live-checkpoint-case1-donor \
  --hypothesis 'Interrupt the real Case 1 optimization after successful solver exit is certified and before complete review.' \
  > "$proof/donor-console.txt" 2>&1 &
donor_pid=$!
printf 'donor PID %s\n' "$donor_pid"
donor_dir=
checkpoint=
while kill -0 "$donor_pid" 2>/dev/null; do
  if [[ -z $donor_dir ]]; then
    donor_dir=$(jq -Rr 'fromjson? | select(.event == "round_start") | .directory' "$proof/donor-console.txt")
  fi
  if [[ -n $donor_dir && -s $donor_dir/manifest.json ]] &&
      jq -e 'any(.cases[]; .id=="case1" and .status=="solver_complete_review_pending" and .solver_returncode==0)' \
          "$donor_dir/manifest.json" >/dev/null; then
    cp "$donor_dir/manifest.json" "$proof/pending-manifest.json"
    printf '%s\n' "$donor_dir" > "$proof/donor-directory.txt"
    if kill -TERM "$donor_pid"; then
      checkpoint=$donor_dir
    fi
    break
  fi
  sleep 0.35
done
rc=0
wait "$donor_pid" || rc=$?
printf '%s\n' "$rc" > "$proof/donor-exit.txt"
test "$rc" = 143
test -n "$checkpoint"
cmp "$checkpoint/manifest.json" "$proof/pending-manifest.json"
jq -r '.cases[]|select(.id=="case1")|.artifacts|to_entries[]|"\(.value)  \(.key)"' \
  "$proof/pending-manifest.json" > "$proof/pending-sha256.txt"
sha256sum --status -c "$proof/pending-sha256.txt"
while pgrep -f "^node scripts/inspect_assembly\\.mjs $checkpoint/case1$" >/dev/null; do sleep 1; done
printf 'certified donor interrupted after solver exit: %s\n' "$checkpoint"
python -u -m scripts.optimize_pcb run "${shared[@]}" \
  --label live-checkpoint-case1-resume --resume-from "$checkpoint" \
  --hypothesis 'Recover the same certified Case 1 raw artifacts and perform a fresh browser and board review.' \
  > "$proof/resume-console.txt" 2>&1
printf 'resume command finished\n'
