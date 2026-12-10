# 恢复流程的 Case 1 实板交叉核验

验证使用主线原生 KiCad 钻孔验收和恢复检查。历史检查点来自 11 月 29 日的原生覆铜归档，清单与此前重启收据的哈希一致。当前源码会拒绝把旧检查点当成新轮次的续跑来源。此实验按旧清单复核 141 个公开产物，再将 Case 1 的 39 个产物复制到临时目录，在当前源码上独立生成 Chromium 报告并复算钻孔。没有重新布线或更新活动基线。[历史归档](https://github.com/Igzela/cloud-pcb-studio/tree/work/pcb-verification-integrity/artifacts/optimization/runs/20261129T022547620582Z-native-serialized-zones) · [之前的恢复收据](../20261130-resume-after-restart/receipt.json)

在复制件的 PTH 文件中加入一行注释。第一次沿用修改前的测量哈希，验收拒绝归档。重新测量后，原有孔位、孔径与数量仍匹配，来源哈希对比拒绝该替换。[实测结果](replay.json)

将历史归档签出的项目路径作为最后一个参数。从当前项目根目录运行。

```bash
source scripts/env.sh
PYTHONPATH="$PWD" python artifacts/optimization/diagnostics/20261210-resume-main/replay_check.py /path/to/archive-checkout
```
