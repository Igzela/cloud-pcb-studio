# Case 5 差分换层过孔的局部移动筛查

从双绕线保存板复核四个换层点。各过孔单独移动，原钻径、焊盘直径和孔数不变。移动半径 0.50 mm，网格步长 0.025 mm。正反面各以直线或轴向和 45° 折线接回最近的固定走线顶点。实测保存的四层铜、过孔与焊盘、禁布区、板边和相邻参考铜用作几何约束。每个过孔检查 1,256 个网格点。[源板证据](../20261210-case5-joint-differential/README.md) · [坐标与障碍明细](report.json)

| 差分网及原过孔坐标 | 所测最大铜净距 | 整个 0.50 mm 圆域的净距上界 | 最佳点的最近障碍 |
| --- | ---: | ---: | --- |
| `/U2_P` (37.0287, 8.8026) | 0.134812 mm | 0.170167 mm | In1 GND |
| `/U2_P` (28.3764, 13.0469) | 0.134812 mm | 0.170167 mm | In1 GND |
| `/U2_N` (39.9390, 11.3643) | 0.132245 mm | 0.167600 mm | In2 `Net-(LAN1-Pad14)` |
| `/U2_N` (27.1500, 12.7876) | 0.137893 mm | 0.173248 mm | In1 GND |

点到固定铜的距离随过孔中心移动至多等量变化，任意圆域内点与一个网格点相差至多网格对角线 0.035356 mm。四个上界均低于 0.18 mm 局部验收门槛，保留原填铜时，此范围内没有可行新孔位。假设四个过孔的最乐观长度改善都能同时实现，固定邻接锚点和上述重接形状的偏斜下界仍为 0.560316 mm，高于 0.20 mm。[连续界和长度界](bounds.json)

暂忽略固定覆铜后，仅 `/U2_P` 的 (28.3764, 13.0469) 过孔找到 247 个可双面重接的候选位置。效果最好的位置为 (27.9514, 12.7969)，预测偏斜 2.281788 mm。该候选与原 GND 实际相交，若为其留出 0.18 mm 净距，需至少移除 In1、In2 各 0.370677 mm² 和 B.Cu 0.384093 mm² 保存地铜。它作为失败对照保留坐标，尚无需要写板复验的合格候选。后续若扩大到跨段锚点或重新布置参考铜，应同时重测实际覆铜连通性和差分路径。

## 重放

沿用 [双绕线重放](../20261210-case5-joint-differential/README.md) 的冻结原姿态、保存板、回执和差分脚本目录。从项目根目录在 `verifier-revision.txt` 所指源码下运行。先用 `source-board-hash.txt` 验证双绕线板字节。

~~~bash
source scripts/env.sh
PYTHONPATH="$PWD" python "$bundle/screen-via-shift.py" "$original" "$board" "$receipt" "$diff" > "$scratch/report.json"
source scripts/env.sh
PYTHONPATH="$PWD" python "$bundle/summarize-bounds.py" "$scratch/report.json" "$board" > "$scratch/bounds.json"
cmp "$scratch/report.json" "$bundle/report.json"
cmp "$scratch/bounds.json" "$bundle/bounds.json"
~~~
