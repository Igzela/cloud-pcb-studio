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

## 分区约束与差分线下方参考铜

[原始合成测试](zone_before.json)复现错层片被接受、多层并集虚构两个孔和两个重复子区 ID。[修正后](zone_after.json)只处理显式单铜层，检查所有片层，以父区身份和规范化轮廓派生子区 ID。三外轮廓、八片、两孔均可往返，两种模式各拒绝 13 类异常。两个错层例也被拒绝。无父 ID、同名但异地的区可区分。全同的重复源区仍须由调用者识别。[四次重新导出](zone_recheck.json)的结果与 priority.json 除 PCB 和导出摘要外逐项一致。

[投影](planes.json)以输入板差分线段按实际半宽缓冲，顶层对应 In1，底层对应 In2。按层与网分别计算覆盖，先扣除导出钻孔，再筛查该地铜分量是否与至少一个镀孔周界相交。只支持这批四层、直线、圆钻输入。孔中心落于铜内且铜边距离大于半径才计。接触不能证明实际回流、阻抗或制造可靠性。

四次明确电源优先级的重填结果相同。初始 In2 有约 84.965 mm² 地铜未测到直接孔接触。底层差分线投影损失 3.278206 mm²，其中 3.140227 mm² 来自这些区域。只统计有接触的参考铜，底层损失 0.137979、增加 0.006891 mm²，顶层损失 0.020828、增加 0.000160 mm²。不可将新增面积抵消异地损失。[位置](locations.json)为板坐标，最大损失在 PHY_TD- 下方，面积 0.091794 mm²。

[窄颈对照](necks.json)从输入区读取最小宽度 0.2 mm。在原始地铜面内缩半宽后再外扩，对照方案在外扩前仅保留仍含镀孔中心的分量。四个合成例覆盖 0.19 和 0.21 mm 宽、单侧和两侧有孔。Case 11 两对差分逐网逐层合计损失 0.158806 mm²，纯宽度筛查命中 0.051282 mm²，增加孔接触筛查后命中 0.142454 mm²，仍遗漏 0.016353 mm²，误报 0.000082 mm²。此为一块公开板的事后定位，不作为晋升指标。

## 原生填充轮廓读取

[PR #61](https://github.com/Igzela/cloud-pcb-studio/pull/61) 仅在参考铜比较时识别精确往返的水平切口。必须能恢复单个有效外环和反向孔环，拒绝交叉、悬边和不精确返回。默认求解器读取行为不变。[12 份内层交叉复核](check-planes.json)及[七板全层复核](regions.json)以独立 Gerber 奇偶域为准，仅比较地铜填充区，不含线和孔盘。七块重填板均可读取四层，28 层对称差为零。与输入副本比较时 Case 11 顶层仍 UNKNOWN，其他 27 层可测。Case 10 用 PGND。验证的是保存轮廓与其导出的几何一致性。

复跑沿用上文变量及主线 41edb8a 对应代码。首次分区对照保留于 f9acc49。修正后需在新目录重复拆分与 priority.sh。以下导出需尚无同名子目录。

```bash
source scripts/env.sh
python "$d/zone_controls.py"
source scripts/env.sh
bash "$d/export_planes.sh" "$z"
for script in planes locate necks; do
  source scripts/env.sh
  python "$d/$script.py" "$z" "$base/case11/effective_spec.json"
done
source scripts/env.sh
python "$d/compare_planes.py" "$z"
source scripts/env.sh
bash "$d/verify_regions.sh" "$z"
source scripts/env.sh
python "$d/verify_regions.py" "$z"
```

## 其他五块公开板上的同规则筛查

Case 1、2、4、5、10 含声明差分对。Case 3 没有声明差分对，未参与。用已有现代格式副本与重填件，不调整走线。直槽按工具中心线缓冲扣除，筛查接触时用真实槽周界，预测时用槽中点。所有结果以各网、各层投影面积逐项相加，不能解释为布通率、通用准确率或实测阻抗。

| 参考铜消失的预测条件 | 命中面积 mm² | 误报面积 mm² |
|---|---:|---:|
| 仅按区最小铜宽内缩、外扩 | 0.097792 | 0.087020 |
| 增加内缩后镀孔接触 | 1.796882 | 0.087020 |
| 另按临时项目默认净距和区净距的较大值排除异网铜 | 2.593979 | 0.107251 |

[初次两组](cross_before.json)与[增加第三组后](cross.json)的前两组数值完全一致。五板实测消失总面积 2.648063 mm²。第三组仍漏 0.054084 mm²，Case 10 底层贡献 0.078077 mm² 误报。Case 2 底层仅损失 0.001028 mm²，误报约为其 6.7 倍。尚不能作为硬门禁。本实验仅支持单一 Default 类，按预先导出的内层非区域图元预测额外避让。临时 KiCad 工程配置不能充当用户的设计要求。

Case 5 的两层地铜分区净距为 0.16 mm，原生另存产生的工程 Default 为 0.20 mm。增加净距条件后在该板的命中面积由 0.156299 增至 0.953396 mm²，误报从 0.001653 增至 0.021885 mm²。[显式净距对照](explicit.json)只把两层分区净距提高到 0.20 mm 并再次通过原生重填，四层地铜与之前的原生重填件对称差均为零，897 项归属未变。该观察支持在检查中记录并核对实际生效规则，不证明修改分区值可以恢复覆盖。未降低任何净距，也未改变冻结输入。

```bash
source scripts/env.sh
bash "$d/export_cross.sh" "$z"
source scripts/env.sh
python "$d/cross.py" "$z" "$base"
source scripts/env.sh
python "$d/explicit.py" "$z/test5" prepare
source scripts/env.sh
/usr/bin/python3 "$d/native.py" "$z/test5/explicit.kicad_pcb" "$z/test5/explicit"
source scripts/env.sh
python "$d/explicit.py" "$z/test5" check
```
