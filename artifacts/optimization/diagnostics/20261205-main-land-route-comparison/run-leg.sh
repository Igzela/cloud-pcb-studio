#!/usr/bin/env bash
set -euo pipefail
repo=$1
name=$2
expected_revision=$3
root=$4
cd "$repo"
source scripts/env.sh
out="$root/$name"
test "$(git rev-parse HEAD)" = "$expected_revision"
test -z "$(git status --porcelain -- cloud_pcb contracts scripts tests)"
mkdir "$out"
fingerprint() {
  python - <<'PY'
import json
from scripts.run_blind_v3 import code_fingerprint
print(json.dumps(code_fingerprint(),sort_keys=True))
PY
}
fingerprint > "$root/$name-source.json"
sha256sum "$(command -v python)" "$(command -v fastroute)" "$(command -v freerouting-cli)" bin/chromium "$root/case5.json" > "$root/$name-inputs.sha256"
started=$(date -u +%FT%TZ)
printf '%s %s\n' "$expected_revision" "$started" > "$root/$name-start.txt"
rc=0
timeout --kill-after=30s 900s python -m cloud_pcb.general_solver.run_blind --spec "$root/case5.json" --outdir "$out" --dense-escape-repair > "$out/solver.log" 2>&1 || rc=$?
printf '%s\n' "$rc" > "$root/$name-exit.txt"
test "$rc" = 0
python - "$out" > "$out/saved_board_review.json" <<'PY'
import json
from pathlib import Path
import sys
from cloud_pcb.general_solver.optimization import report_metrics
from scripts.optimize_pcb import inspect_browser

root = Path(sys.argv[1])
def load(name):
    return json.loads((root/name).read_text())
review = report_metrics(load('blind_run_report.json'), root/'routed.kicad_pcb', load('effective_spec.json'))
browser = inspect_browser(root)
print(json.dumps(dict(measurements=review,browser=browser),indent=2))
if not browser['passed'] or review['evidence_errors']:
    raise SystemExit(1)
PY
fingerprint > "$root/$name-source-after.json"
cmp "$root/$name-source.json" "$root/$name-source-after.json"
sha256sum --strict --status -c "$root/$name-inputs.sha256"
(cd "$out" && find . -type f -print0 | sort -z | xargs -0 sha256sum) > "$root/$name-artifacts.sha256"
tar -czf "$root/$name-boards-and-audit.tar.gz" -C "$out" .
sha256sum "$root/$name-boards-and-audit.tar.gz" > "$root/$name-archive.sha256"
