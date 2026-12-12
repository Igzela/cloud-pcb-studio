# Case 5 USB 差分走廊诊断

使用两个 USB1 固定铜盘缩短后的零开路样板。样板来自已验证的原姿态归档，输入 PCB、有效盲规范和原报告均按回执校验。以下为暴露案例的诊断，保留原样板。

| 差分对 | 实测正极端点和路径长度 | 实测负极端点和路径长度 | 偏斜与上限 |
| --- | --- | --- | --- |
| `/U2D_P` 与 `/U2D_N` | R2-2 → USB1-3，11.516304 mm | R3-2 → USB1-2，8.574394 mm | 2.941910 mm，超出 0.20 mm 上限约 2.741910 mm |
| `/U2_P` 与 `/U2_N` | R2-1 → U3-23，16.226457 mm | R3-1 → U3-22，19.695957 mm | 3.469499 mm，超出 0.20 mm 上限约 3.269499 mm |

[端到端坐标、层、原始线段和线宽](screen-final.json)以及[邻接障碍与捷径坐标](shortcuts.json)来自保存板。每轮检查 86,934 个局部补长形状，包含 45° 梯形绕线和倒角 U 形。保留原填铜时，`/U2D_N` 没找到满足 0.18 mm 局部净距、边距和保留原走线的样本。较短的 `/U2_P` 有 95 个可行的小绕线，最佳单弯加长 0.165719 mm。另检查 84 条原走线顶点之间的直接和 45° 捷径，均未通过同层走廊检查。忽略原填铜的补长对照只用于定位障碍。

| 实际保存并重新打开的板 | 偏斜 | 局部净距与 LVS |
| --- | --- | --- |
| `/U2D_P` 两段从 B.Cu 改到 F.Cu 并移除两个过孔 | 0.169690 mm，通过长度门槛 | 一处与 `/V12` 重叠 0.047449 mm²，一处与 GND 重叠 0.238534 mm²。最小净距 −0.220 mm，拒绝 |
| `/U2_P` 在 B.Cu 小梯形补长 0.165719 mm | 3.303780 mm，仍失败 | 对邻近 `/U3TX_N` 净距 0.184068 mm，新增开路、短路和非热焊盘内过孔均为零 |
| `/U2_P` 在 B.Cu 倒角 U 形补长 3.472792 mm | 0.003293 mm，通过长度门槛 | 与 GND 重叠 1.142455 mm²，拒绝。以 0.18 mm 净距划出该走廊至少侵占约 2.492153 mm² 当前参考铜 |

三块样板均通过最小走线宽度检查，原生 KiCad 四层 Gerber 的铜至板边最小距离均为 0.500 mm，保留的四层 GND 填铜增减面积均为零，未新增开路或非热焊盘内过孔。两块长度通过的样板新增实际短路。小梯形保留为正向走廊对照。原样板和两个未达标差分的状态维持。研究所用补长样本和捷径未穷举所有拓扑，也没有重铺参考铜或验证阻抗、信号完整性、制板与装配。

下一轮可在连续参考面约束下联合为差分线和障碍规划绕路。F.Cu 的 `/V12` 与 GND 必须同时避免；B.Cu 大绕线要先证明参考铜损失及回流路径的影响才可评估。

## 重放

沿用 USB1 铜盘样板的重放方式，准备原姿态证据目录及缩短两铜盘后的保存板。将 `$diagnostic` 指向本文档所在目录，`$source` 指向解出的原姿态目录，`$board` 指向 USB 铜盘缩短后的保存板，`$receipt` 指向其对应回执。以下从项目根目录运行。

~~~bash
scratch=$(mktemp -d)
source scripts/env.sh
PYTHONPATH="$PWD" python "$diagnostic/screen.py" "$source" "$board" "$scratch/screen-final.json"
source scripts/env.sh
PYTHONPATH="$PWD" python "$diagnostic/screen.py" "$source" "$board" "$scratch/screen-no-fill.json" --exclude-saved-fills
source scripts/env.sh
PYTHONPATH="$PWD" python "$diagnostic/shortcuts.py" "$source" "$board" "$scratch/screen-final.json" "$scratch/shortcuts.json"
source scripts/env.sh
PYTHONPATH="$PWD" python "$diagnostic/replay_shortcut.py" "$source" "$board" "$receipt" "$scratch/shortcuts.json" "$scratch/shortcut"
source scripts/env.sh
PYTHONPATH="$PWD" python "$diagnostic/replay_meander.py" "$source" "$board" "$receipt" "$scratch/screen-final.json" "$scratch/safe-lobe"
source scripts/env.sh
PYTHONPATH="$PWD" python "$diagnostic/replay_meander.py" "$source" "$board" "$receipt" "$scratch/screen-no-fill.json" "$scratch/fill-conflict-lobe"
~~~

[三块保存板](saved-board-controls.tar.gz) · [捷径拒绝](rejected-shortcut.json) · [小梯形对照](lobe-safe.json) · [参考铜冲突](lobe-fill-conflict.json)
