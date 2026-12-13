# 原生读入、重填与电源分区

基于主线 a1e6270、KiCad 9.0.2 和冻结轮次 20261122T134458373666Z-exact-geometry-and-micro-escape 的七块公开板。只操作临时副本。[反例文件](counterexample/)是错误输出的一部分，禁止投产。

## 归属与回归

原板旧式 (mode solid) 输入无法由本环境直接另存。首版脚本未检查 LoadBoard 的空返回，SaveBoard 崩溃，现已显式检查。Case 5 去掉该字段后，默认语义与显式旧语义均有转换警告。现代副本另加 (filled_areas_thickness no)。均不能替代冻结原件的验收。

[逐阶段归属](ownership.json)按无向端点、线宽、层、圆弧中点或孔径、跨度、位置及网名比较多重集。7 份现代副本共 7055 个对象，读入后、重建连接后、重填后分别另存对照，均匹配。仅检查线孔，不推断覆铜或焊盘归属。上轮固定端子样板的两份原路径分别检出 20、5 项改网，无绕行和重算路径均匹配。四组等数量互换均 FAIL，额外对象导致几何无法一一对应时为 UNKNOWN。

[板级复核](replay.json)与[两次原生 DRC](summary.json)分开记录。Case 1、2、10、11 重填前的原生检查在 40 秒限制内没有报告。Case 5 重填后两项 GND 未连接消失，仍有 U3-27 到 C22-1 的原开路、835 项错误及 9 对差分偏斜失败。重填前两次为 836、835 项错误。差分状态未变，浮点对齐界限有末位变化。KiCad 重填轮廓存在自接触，保留原参考铜比较器的 UNKNOWN。

## Case 11 反例

原生重填后独立 LVS 报 In2 短路。Gerber 逐指令追踪分区网名，线性轮廓按奇偶规则恢复内部。仅比较两组覆铜仍相隔 0.251 mm。加上实际闪绘和走线后测得约 9.801714 mm² 重叠，与独立 LVS 一致。该数值采用多边形近似且为钻前面积。[钻孔复核](rings.json)证实两枚直径 2.5 mm 的接地焊盘均被电源区覆盖，各有同心 1.63 mm 镀孔，名义钻后仍各有 2.822014 mm² 冲突。该测量只涉及两处局部名义孔环。

| 写入方式 | 重填后电源覆铜 mm² | 该处重叠 |
|---|---:|---|
| 原副本或仅提高电源优先级 | 183.761 | 有 |
| 仅提高地铜优先级 | 25.594 | 无 |
| 分区但不恢复孔洞，默认优先级 | 11.795 | 无 |
| 分区并恢复孔洞，默认优先级 | 281.064 | 无 |
| 分区且提高电源优先级，两种孔洞处理各跑两次 | 281.064 | 无 |

[初筛](final.json)与[复测](priority.json)使用相同输入，重填前电源覆铜均约 285.303 mm²。实验分区器只接受不相交且能唯一归属的轮廓，拒绝把不确定碎片分给最近区。显式优先级四次复测都没有独立开短路，线孔归属一致，但地铜由 2175.318 减至 2087.789 mm²，仍有 [441 项 DRC 错误](detail.json)。不晋升。下一步验证跨层地铜连续性和差分参考投影，并用独立合成板覆盖多分区、孔洞和相切边界。

## 复跑

在主线仓库根目录指定 d 为本目录绝对路径，base 为冻结轮次，z 为不存在的临时路径。controls.py 的参数为上轮 refill-d2 目录。不同导出时间可能改变文件摘要。

```bash
export PYTHONPATH="$PWD"
source scripts/env.sh
python "$d/annulus.py" "$d/counterexample"
source scripts/env.sh
python "$d/controls.py" "$previous/refill-d2"
bash "$d/prepare.sh" "$d" "$z" "$base"
source scripts/env.sh
python "$d/ownership.py" "$z"/{test5,bare,yes,test1,test2,test3,test4,test10,test11}
source scripts/env.sh
python "$d/replay.py" "$z" "$base"
source scripts/env.sh
bash "$d/drc.sh" "$z"
source scripts/env.sh
python "$d/summary.py" "$z"
bash "$d/island.sh" "$d" "$z"
bash "$d/priority.sh" "$d" "$z"
source scripts/env.sh
python "$d/island.py" "$z"
source scripts/env.sh
python "$d/island.py" "$z" separate-priority{1,2} holes-priority{1,2}
source scripts/env.sh
python "$d/detail.py" "$z"
kicad-cli pcb export drill --excellon-separate-th -o "$z/test11/refilled/" "$z/test11/refilled.kicad_pcb"
source scripts/env.sh
python "$d/annulus.py" "$z/test11/refilled"
```
