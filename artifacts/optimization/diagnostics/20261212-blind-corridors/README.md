# 双折线通道的预布线诊断

仅读取公开基线的 board_unrouted.kicad_pcb 和 effective_spec.json，保留既有线孔。枚举同面、两端、中心距不超过 6 mm、无既有线孔的非声明差分网。比较先横或先纵、经过一段 45 度斜线的单调路径，按 0.025 mm 枚举斜线轴向长度并包含最大值。使用 0.16 和 0.10 mm 两种试验线宽，异网铜距 0.20 mm。仅试放 0.16 mm 下没有单拐候选且存在双拐候选的网，按最短、间距最大、坐标顺序固定选择。

[筛查](screen.json)识别 Case 1、4、5 各一条。[另存重读](verified.json)三条均闭合，七板均未新增开路、短路或过孔压焊盘，原有待布网络仍然存在。[带孔距和网格裕量复查](clearance.json)三条直连均不符合条件，选定双折线均满足试验条件。0.20 mm 时依次有 24、43、67 条候选，0.22 mm 时为 22、41、0。此处未加入外部禁布区，固定试验值不能代替实际网络规则。未进行全板重布、制板或基线晋升。

从主线 eee7e01 执行，d 为本归档绝对路径，run 为活动基线目录。后两个脚本读取已归档的 screen.json 并核对输入。

```bash
export PYTHONPATH="$PWD:${PYTHONPATH:-}"
source scripts/env.sh
python "$d/screen.py" "$run"/case{1,2,3,4,5,10,11}
source scripts/env.sh
python "$d/verify.py" "$run"
source scripts/env.sh
python "$d/clearance.py" "$run"
```
