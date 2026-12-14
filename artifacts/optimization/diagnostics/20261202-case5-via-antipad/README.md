# Case 5 局部移孔可行性筛选

在已布通、线宽修正且保留差分铜的保存板上，固定受保护铜和网络换层关系。逐点测量必要过孔移动前后的 In1 反焊盘并集面积，并核对候选过孔的几何净距。实验消耗 1.586 CPU 秒。

18 枚可编辑过孔中，一枚满足本轮保守的双分支移动条件。单网铜 LVS 验证移除该过孔会断开既有连接。半径 0.60 mm、步长 0.05 mm 的 440 个采样点中，173 个有潜在地铜收益，全部与受保护铜冲突。本轮没有找到可行的单孔移动，结论限于给定拓扑和搜索范围。独立 DRC、参考铜连通和完整候选板验证留待有可行候选时执行。历史单孔移除记录的源板差异写入结果。

从完整仓库根目录复跑：

```bash
source scripts/env.sh
base=artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape/case5
diag=artifacts/optimization/diagnostics/20261127-case5-track-width-and-fill
probe=artifacts/optimization/diagnostics/20261202-case5-via-antipad
PYTHONPATH="$PWD" nice -n 12 python "$probe/screen.py" \
  --board "$diag/width-corrected/reconstructed-whole-case5.kicad_pcb" \
  --closed "$diag/width-corrected/independent-audit.json" --necessary "$diag/single-via-screen.json" \
  --dsn "$base/dense_escape_candidate/micro_escape/board.dsn" \
  --routing "$base/blind_run_report.json" --spec "$base/effective_spec.json" \
  --antipad-mm 0.160 --output .run/case5-via-antipad-replay.json
```
