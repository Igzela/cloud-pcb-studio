# Native KiCad integration verification

The local worktree `/dev/shm/pcb-main-native-integration` integrates precisely PR #15 at `71085127227c49163095a53cc1191c995ccde565` and PR #17 at `ba8dbfac810eae9d056e3d43eabef879f729c882`. Both reviewed heads are ancestors of `04156c9f89ae1bb4e704e700ef57e6c0b29b60ea`, based on `c98f408cfae963036e82af9e45bf6b64f9e735f0`. No remote writes were made by this worktree.

`pytest.txt` records 65 passing tests from `test_general_v3`, `test_reference_pours`, and `test_optimization_workflow`. Native KiCad and `pcbnew` reported 9.0.2. `native-replay.json` records all seven exposed boards from the archived `20261202T171538050000Z-primary-micro-budget-full` run. An independent parser and native `pcbnew` agreed at 1 nm on 32 net/layer groups. Actual `kicad-cli` plotted 28 nonempty copper Gerbers and emitted no legacy fill warning. Restoring the old `(mode solid)` token on the same Case11 board gave exit 3 and no plot. The archived manifest pins the sources and board bytes. The serialization functions have identical geometry ASTs under the archived and integrated sources. The excluded post-serialization expressions summarize statistics.

These checks qualify the saved-format and coordinate-precision integration. A fresh full solve remains necessary for a new route baseline or solver acceptance claim.

To rerun the replay from the integration worktree with the archived files on the current workspace:

```bash
source scripts/env.sh
receipt=/workspace/cloud-pcb-studio/.run/native-main-integration
scratch=$(mktemp -d /dev/shm/pcb-native-replay.XXXXXXXX)
nice -n19 /workspace/cloud-pcb-studio/.venv/bin/python "$receipt/replay-native.py" \
  /workspace/cloud-pcb-studio "$scratch" "$receipt"
```
