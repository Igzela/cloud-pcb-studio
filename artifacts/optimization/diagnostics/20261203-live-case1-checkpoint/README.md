# Case 1 真实求解中断与恢复

第一次试跑随云环境重启中断，尚无测试或求解检查点。恢复环境后以同一实验键重新启动。测试通过后实际求解 Case 1，等优化器原子写入 `solver_complete_review_pending`，确认求解器正常退出且 31 个文件可核验，再向本次优化进程发送 SIGTERM。优化进程退出码为 143。源板与中断清单原样保留。

续跑在新目录重新通过 462 项测试，复制并复核全部 31 个原始文件，独立生成 8 个浏览器和板级复查文件。独立 LVS 零开短路，制板铜盘匹配 488 项，板和四张铜图的 SHA-256 与最终清单绑定。Case 1 的恢复和复查阶段为 34.003 秒。单板演练未晋升基线。

[核验回执](receipt.json) · [中断清单](pending-manifest.json) · [续跑清单](../../runs/20261203T011243424706Z-live-checkpoint-case1-resume/manifest.json)

从本归档提交的完整工作树核验：

```bash
source scripts/env.sh
d=artifacts/optimization/diagnostics/20261203-live-case1-checkpoint
PYTHONPATH="$PWD" python "$d/verify-live.py" "$d" --pointer "$d/last-run.json"
```
