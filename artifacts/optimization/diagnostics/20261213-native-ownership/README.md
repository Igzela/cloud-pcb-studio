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

## 误报复核与窄铜带

临时盘重置后从冻结板重做现代格式副本。使用主线 a48fc02 的验证器。KiCad 9.0.2 新副本摘要因另存时间和编号而变化，五板输入摘要、各层投影损失与原 adjusted 误报及命中数值一致。[净距来源](spacing_rules.py)只读取临时工程的单一 Default 观测值，检查各阶段净距一致，拒绝自定义规则、赋值覆盖和不完整项目。设计契约仍为未知。3 个正例和 26 个负例通过。

[五板逐层统计](contact_results/)与[重建边界对照](outline_results/)均只以输入铜图预测，重填结果只用于计分。指标为各差分线投影下的面积之和，单位 mm²。总损失 2.648063。Case 4 无网名的两处闪绘视为非地铜障碍，不作为接地证据。面积布尔运算只取多边形，零面积共边和点不计，保留所有有面积的部分。

| 筛查方式 | 命中 | 误报 | 漏检 |
|---|---:|---:|---:|
| 上轮净距修正 | 2.593979 | 0.107251 | 0.054084 |
| 排除已有线盘，或开运算后合回线盘重查孔接触 | 2.593979 | 0.107251 | 0.054084 |
| 先合入同网线盘再开运算 | 2.593956 | 0.107251 | 0.054107 |
| 根据区边界、固定障碍、避空和其他电源铜重建 | 2.588858 | 0.078078 | 0.059205 |
| 仅在原填充附近恢复边界 | 2.588858 | 0.078078 | 0.059205 |

Case 2 底层误报由 0.006902 降到近零，但漏检增加 0.000346。两种重建都未解决 Case 10 的误报。不替换原策略，不挑选逐板最优值。

[平行边筛查](width.json)和[截线复核](sections.json)区分铜消失与保留但偏窄。仅检查平行共段至少达到声明最小宽度、投影内有面积的直边，排除空隙和无关铜带。未命中不代表全板线宽合格。Case 10 的 /D+ 下有一段 11.47 mm 的平行边，垂直截宽 0.198172 mm，略低于分区声明的 0.20 mm。保存板、钻后铜图和有接触分量三者一致。Case 5 输入的 0.055649 mm 细条在有接触分量中无对应截线。结果是名义几何观察，不推断工厂能力。

[只提高 In2 地铜最小宽度](strict.json)到 0.21 mm 后，Case 10 不再检出这段窄铜，但有接触投影损失 0.078733 mm²，Case 5 另损失 0.010887 mm²。原生 DRC 分类与未连接项计数未变。Case 2 地铜面积大幅波动，不能归因于线宽，下面单独控制。

## 区优先级与标识符

[初步分组](identity.json)在两份原生另存件上固定各自编号，分别对比 0.20、0.21 mm 及默认和显式优先级。随后冻结同一个 loaded 文件，仅交换 In2 三个区的 UUID，枚举六种排列。每一组另测电源区优先级为 1 的副本。逐个核对另存前后的编号、优先级、线孔归属和实际导出铜面。测量面积按各网络填充区，差异按各区所属网络的全铜图并集。比较参照为每组首个排列，保留所有结果。

- [Case 2](ids.json) 等优先级六次出现四组几何，5 V 区约 9.120 至 143.298 mm²，3.3 V 区约 3.609 至 36.639 mm²。对照组的 GND 对称差最大 201.183 mm²。电源区优先级改为 1 后六次各网对称差全为零。
- [Case 1](two.json) 等优先级两次的 5 V 区面积分别约 347.120、24.227 mm²。电源区优先级为 1 后两次各网对称差为零。
- [比较器回放](priority_replay.json)在七块公开输入中提示 Case 1 和 Case 2 的 In2 竞争区，Case 11 多外轮廓保留 UNKNOWN。提示只表明重填存在竞争风险，不将轮廓重叠视为实测短路。未自行决定生产板应让哪个网络优先。无显式编号的输入首次原生另存会生成新 ID，复跑时按清单核对全部排列的结果集合，不能要求单次各网面积或摘要固定。

复跑使用上文 prepare.sh 和 export_cross.sh 生成的同一批副本，输出目录必须全新。以下从含 PR #62 的仓库根目录执行。将 d、z、base 设为绝对路径。

```bash
export PYTHONPATH="$PWD"
for check in spacing_rules contact_controls; do
  source scripts/env.sh
  python "$d/$check.py"
done
for run in contact_variants outline_screen; do
  source scripts/env.sh
  python "$d/$run.py" "$z" "$base" "$z/$run"
done
source scripts/env.sh
python "$d/width_witness.py" "$z" "$base" > "$z/width.json"
source scripts/env.sh
python "$d/check_sections.py" "$z" "$z/width.json"
bash "$d/strict_width.sh" "$d" "$z"
source scripts/env.sh
for i in 2 5 10; do
  timeout 40 kicad-cli pcb drc --format json --all-track-errors -o "$z/test$i/check.json" "$z/test$i/refilled.kicad_pcb"
done
source scripts/env.sh
python "$d/strict_width.py" "$z" "$base"
bash "$d/identity.sh" "$d" "$z"
source scripts/env.sh
python "$d/identity.py" "$z"
bash "$d/permute.sh" "$d" "$z"
bash "$d/permute.sh" "$d" "$z" test1 two-zones
for run in permutations two-zones; do
  source scripts/env.sh
  python "$d/evaluate_ids.py" "$z" "$run"
done
source scripts/env.sh
python "$d/priority_replay.py" "$z" "$base"
```

### 编号变化与差分投影

[Case 1 四次](coverage1.json)和[Case 2 十二次](coverage2.json)均使用各自原始副本的固定 PTH、NPTH 钻孔图。对比重填后的 In2 Gerber 与输入 Gerber，只统计钻后接触至少一个名义镀孔边界的地铜。核对逐板线孔归属、排列清单、保存板及 Gerber 摘要。反例将 Case 1 的 tied-0 Gerber 摘要改成 bad，脚本在比较前拒绝。运行时保留 Python 断言。

| 案例 | 接触孔数 | 全部重填的接触地铜面积范围 mm² | B.Cu 差分线投影 | 相对输入损失 / 增加 mm² |
|---|---:|---:|---|---|
| 1 | 58 | 1552.523–1879.288 | CAN_L | 0 / 0.010816 |
| 2 | 98 | 2845.829–3047.012 | /usb_mcu+ | 0 / 0.017121 |
| 2 | 98 | 同上 | /usb_mcu- | 0.001028 / 0.029458 |

每条线下方的接触地铜与同板首个排列的对称差在所有重填中均为零。USB 负线局部损失不能用编号变化解释。此试验没有验证 F.Cu、阻抗、跨层回流或实物孔壁。先按上一节生成副本和排列，再执行以下命令。

```bash
source scripts/env.sh
python "$d/evaluate_ids.py" "$z" two-zones > "$z/two.json"
python "$d/evaluate_ids.py" "$z" permutations > "$z/ids.json"
python "$d/priority_contacts.py" "$z/test1" "$z/two-zones" "$base/case1/effective_spec.json" "$z/two.json"
python "$d/priority_contacts.py" "$z/test2" "$z/permutations" "$base/case2/effective_spec.json" "$z/ids.json"
```

对全部排列投影一致的两板，按固定顺序取 power-0 做局部定位。[Case 1](location1.json) 无损失。[Case 2](location2.json) 的 USB 负线损失集中于板坐标 (33.646–33.688, 35.470–35.512) 和 (44.256–44.282, 25.002–25.022) mm，分别约 0.000796 和 0.000232 mm²。另有 7.17e-15 mm² 的疑似浮点碎片，保留原始包围盒。逐网总面积与上表未舍入记录复核，误差小于 1e-10 mm²。尚需区分弧线离散和实际边界变化。

将上一节两次 priority_contacts.py 的标准输出分别保存到 $z/coverage1.json 和 $z/coverage2.json，再执行以下命令。

```bash
source scripts/env.sh
python "$d/local_loss.py" "$z/test1" "$base/case1/effective_spec.json" "$z/two-zones/power-0/refilled-In2_Cu.g2" "$z/coverage1.json" "$z/two.json"
python "$d/local_loss.py" "$z/test2" "$base/case2/effective_spec.json" "$z/permutations/power-0/refilled-In2_Cu.g2" "$z/coverage2.json" "$z/ids.json"
```

### 局部覆铜缺失复核

从 [Case 1](witness1.json) 和 [Case 2](witness2.json) 上一节的同一组 power-0 副本提取候选点。用原始直线覆铜区域、线段距离减半径、钻孔距离及矩形保守包围盒重新判定。两个 USB 负线候选点满足线内、原地铜内、重填全部覆铜及固定图元外、孔外五项条件，最小余量分别约 10.15 和 3.37 µm。只证明名义导出图局部缺铜，不验证整片电气连通或制造偏差。交换求差与掩膜相交顺序，再把走线掩膜每象限分段由 32 提到 128，两处面积一致。第三处无正余量，换序后消失，保留 UNKNOWN。

[过孔交界预测](via_corners.py)按各自孔盘半径加区净距构造异网通孔避让区，以最小宽度一半为半径做闭运算，仅测新增避让与原有接触地铜、原覆铜及底层差分投影的交集。这里只比较 test 系列原生重填，未改输入，也未涵盖焊盘、走线、网类优先级或孤岛。128 分段结果如下，面积单位 mm²。

| 案例 | 实测损失 | 预测命中 | 漏报 |
|---|---:|---:|---:|
| [1](corner1.json) | 0 | 0 | 0 |
| [2](corner2.json) | 0.001028 | 0.000700 | 0.000328 |
| [4](corner4.json) | 无底层投影 | 不适用 | 不适用 |
| [5](corner5.json) | 0.597672 | 0.003436 | 0.594236 |
| [10](corner10.json) | 1.638122 | 0 | 1.638122 |

Case 2 两档命中约 67% 和 68%，不足以确定唯一成因。Case 5、10 漏报过大，拒绝用作独立门禁。两组对照合计 3 个正例和 15 个排除项。使用前述副本、排列及 coverage 文件，在含 #62 的主线根目录执行，保留断言。

```bash
source scripts/env.sh
export PYTHONPATH="$PWD"
python "$d/witness_controls.py"
python "$d/corner_controls.py"
python "$d/loss_witness.py" "$z/test1" "$base/case1/effective_spec.json" "$z/two-zones/power-0/refilled-In2_Cu.g2" "$z/coverage1.json" "$z/two.json"
python "$d/loss_witness.py" "$z/test2" "$base/case2/effective_spec.json" "$z/permutations/power-0/refilled-In2_Cu.g2" "$z/coverage2.json" "$z/ids.json"
for n in 1 2 4 5 10; do
  python "$d/via_corners.py" "$z/test$n" "$base/case$n/effective_spec.json"
done
```

### 大面积漏报的阶段定位

按输入接触铜与重填接触铜之差，逐级区分重填 Gerber 已缺地铜、钻孔扣除、钻后仍有铜但未接触名义孔壁。三类面积和与上表逐板复核，差值小于 1e-9 mm²。[Case 5](split5.json) 和 [Case 10](split10.json) 损失均已出现在钻前名义地铜图，后两类为零。Case 10 最大连片为 1.632764 mm²，内点约 (29.983, 17.098) mm。仅凭此分解不能确定切除原因。使用同一批导出文件，若重新导出，先将上一步 via_corners.py 的标准输出分别写入临时目录的 corner5.json 和 corner10.json，并将下面的清单路径改为对应临时文件。

```bash
for n in 5 10; do
  python "$d/loss_split.py" "$z/test$n" "$base/case$n/effective_spec.json" "$d/corner$n.json"
done
```

### 孤岛、远端窄颈和局部绕行

用每板同一份 loaded 副本固定 UUID，仅修改 In2 地区。KiCad 9.0.2 原生重填 3 板 × 原值、最小宽度加 0.01 mm、净距加 0.01 mm × 清除或保留孤岛。原比较器拒绝未标网的区域。实验读取器单列明确标为 NonConductor 的匿名区域，永不计为接地。9 对内的具名地铜钻后对称差均为零。原值清除组对上次重填的全层差异最大约 4.55e-8 mm²，未假设逐位一致。

| 案例 | 原值下 B.Cu 投影接触铜损失 mm² | 与保留匿名区重合 mm² | 加宽后的损失 | 加大净距后的损失 |
|---|---:|---:|---:|---:|
| [2](isolation2.json) | 0.001028 | 0 | 0.001287 | 0.017668 |
| [5](isolation5.json) | 0.597672 | 0.066326 | 0.606766 | 0.597672 |
| [10](isolation10.json) | 1.638122 | 1.632764 | 1.716459 | 1.873811 |

对最大损失区内点，从输入 Gerber 地区轮廓向内收缩，二分搜索其所在分量与所有镀孔中心脱离时的两倍半径。直槽取中点，未建模完整孔壁或跨层路径。首次仅接受圆孔的版本拒绝了两板。每象限 16、64 段的估计有微小偏差，不能把二分步长当作测量精度。最近相邻分量的中点用于定位候选瓶颈，不能推断唯一通路。

- [Case 10](interval10.json) 约 0.1061 mm，[邻近物](obstacles10.json)为过孔和异网走线，板坐标约 (22.178, 23.561) mm。
- [Case 5](interval5.json) 约 0.1670 mm，[邻近物](obstacles5.json)位置约 (29.240, 13.595) mm。两板的区最小宽度均为 0.20 mm。

在临时副本中将相邻水平线改成五段 45° 绕行，目标间距按两侧净距、区最小宽度加 0.03 mm 余量估算。固定两端，复核线孔多重集及原生 DRC。此实验没有在绕行前检查完整邻域，禁止投产。

- [Case 10](dog10.json) 线长增加 0.1010 mm，投影无增益，全层接触铜损失约 0.1401 mm²。620 项违规记录不变，无未连接项。
- [Case 5](dog5.json) 线长增加 0.0679 mm，恢复原最大损失 0.066326 mm²，总新增覆盖 0.072123 mm²，但 /U3TX_N 损失 0.000057 mm²。仍有 971 项违规和 1 项未连接。逐条对比有 23 条替换，去除物件身份和位置仅比较严重程度、类型和描述，仍有 13 条净距读数替换。替换集合最小值由 0.1299 降至 0.1267 mm。两板均拒绝晋升。未执行新一轮独立全板 LVS 或阻抗检查。

### 复跑孤岛实验

用上文 prepare 和 export_cross 的副本。下列命令依赖同一批文件的摘要。新生成时将脚本和对应证据复制到全新实验目录 d，每轮更新其中的 corner、split、isolation、interval、obstacles JSON，避免混用不同导出。保留 Python 断言，根目录含 #62。

```bash
set -eu
export PYTHONPATH="$PWD"
for check in isolation_controls interval_controls detour_controls; do
  source scripts/env.sh
  python "$d/$check.py"
done
bash "$d/isolation_fill.sh" "$d" "$z" "$z/isolate"
for n in 10 5 2; do
  source scripts/env.sh
  python "$d/isolation_score.py" "$z/test$n" "$z/isolate/test$n" "$base/case$n/effective_spec.json" "$d/corner$n.json" > "$d/isolation$n.json"
done
for n in 10 5; do
  source scripts/env.sh
  python "$d/neck_interval.py" "$z/test$n" "$d/corner$n.json" "$d/split$n.json" > "$d/interval$n.json"
  source scripts/env.sh
  python "$d/neck_obstacles.py" "$z/test$n" "$d/corner$n.json" "$d/split$n.json" "$d/interval$n.json" > "$d/obstacles$n.json"
done
bash "$d/neck_trial.sh" "$d" "$z" "$z/detour"
for n in 10 5; do
  source scripts/env.sh
  python "$d/neck_evaluate.py" "$z/test$n" "$z/isolate/test$n/base-remove" "$z/detour/test$n" "$base/case$n/effective_spec.json" "$d/corner$n.json"
done
```

### 从孤岛到接地过孔

局部实验沿用上节同一批 KiCad 9.0.2 loaded 副本和清除、保留孤岛对照。按与底层差分原有损失的交集面积选最大匿名区，仅允许一个候选。以默认网类的 0.60 mm 孔盘、0.30 mm 钻径，要求整个孔盘落在岛内及 In1 接触地铜内。四层固定图元、钻孔与异网区均作为障碍，闪绘采用保守包围盒。0.05 mm 网格按最大最小余量选点，固定坐标顺序解平局。网格筛选本身未检查板边、机械及全部规则。第一次尝试直接取 Excellon 直槽包围盒遇到单位异常，改用已验证毫米单位的轴线端点和半径。

- [Case 2](stitch_plan2.json) 无重叠，不改板。[Case 5](stitch_space5.json) 孤岛最大内切半径约 0.255 mm，小于 0.30 mm 孔盘半径。两档连续内缩均为空，增加网格密度无法解决这个尺寸限制。未缩小孔盘。
- [Case 10](stitch_plan10.json) 有 840 个初筛网格点。[连续偏移复核](stitch_space10.json)剩约 2.218 mm² 候选面积。仅测试排序第一的位置。四层 Gerber 新增相同的接地孔盘，Excellon 仅增加一个镀孔。钻后 In1 所在铜区还接触 56 个既有接地孔，In2 上穿过孔盘外延的地铜面积为 42.133102 mm²。
- [逐网结果](stitch_score10.json)显示 /D+ 的底层走线投影下接触铜从 6.076179 增至 7.709352 mm²。其中恢复原损失 1.632764 mm²，仍缺 0.005358 mm²。顶、底层所有已测差分投影均未新增损失。In1 全层少了约 0.070657 mm²，符合新增钻孔扣除。未将接触面积折算为信号完整性。
- [独立板级检查](stitch_audit10.json)中，两份重填板均匹配 274 个端子，无独立 LVS 开短路或孔入盘报告。KiCad 的 620 项既有违规逐条未变，其中有 392 项错误。差分路径因端子数量条件不满足仍为 UNKNOWN。未验证实物、阻抗、全板合规或密封样本，不晋升。

复跑前先按上节生成同一批 isolate、corner 和 interval 证据。d 指向实验脚本目录，z 指向临时数据目录，base 指向冻结轮次。两个输出目录都必须不存在。相同输入复测用于检查确定性，任何差异均需保留。控制覆盖可落点、空间不足、锚定层缺失、障碍物、未新增孔、反向比较、错误坐标和错误网名。

```bash
export PYTHONPATH="$PWD"
bash "$d/stitch_replay.sh" "$d" "$z" "$base" "$z/stitch"
bash "$d/stitch_replay.sh" "$d" "$z" "$base" "$z/stitch-confirm"
source scripts/env.sh
python "$d/stitch_compare.py" "$z/stitch" "$z/stitch-confirm"
```

### 多端点差分测量

[PR #63](https://github.com/Igzela/cloud-pcb-studio/pull/63) 的旧版对照取自 9a342f8。原检查器在规格漏写同网第三个焊盘，或者焊盘网名正确但编号指向别网时都给出了 PASS。新版先核对焊盘声明和网号，两项反例均为 UNKNOWN。三到十六个端点的网络按排序列出所有无序端对。超过十六个时只报告数量及诊断上限。没有推断发射端、接收端或差分两侧的对应关系。支路长度是中心线模型的局部量，不进入偏斜放行逻辑。

[公开板回放](branches.json)包含源码摘要、每板各输入摘要和所有发生变化的报告。七板共 16 对，1 PASS、9 FAIL、6 UNKNOWN，判定全部保持。五对增加诊断信息，50 个端对中 29 个可量。Case 10 原板和两份接地过孔对照的新版差分报告相同。/D− 六个端对均可量。/D+ 的 J2-B6 同时匹配两层，中心线图有两个分量，其中一个含三个独立环。中心线分量分离不能作为实际开路证据。

[研究对照](branch_topology.json)用无向图的桥边判别端对是否存在唯一简单路径。额外假设双层中心匹配的镀孔焊盘可跨层，只研究连通性，不为假设连接赋长度。Case 10 的 /D+ 在该假设下由两分量变成一分量。IC1-2 到 J2-A6 可见一条 46.894517 mm 的唯一中心线，另两对需要焊盘跨层，三对锚定层有歧义。原生铜宽、焊盘内捷径和电气延时仍需单独验证。保留 UNKNOWN，不把本研究的桥边推断接入放行。

[小图验证](branch_controls.json)穷举五顶点的全部 1024 张简单无向图，逐端对对比独立简单路径枚举。1500 对不连通、2640 对路径唯一、6100 对多路径。另测缺失锚点、双层歧义、同点和假设跨层四个边界条件。该验证只覆盖图算法。

在含 #63 的代码根目录运行，d 为本目录绝对路径，base、z 同上。需要上节三板实验中 Case 10 的对照和候选临时副本。

```bash
set -eu
export PYTHONPATH="$PWD"
git show 9a342f8:cloud_pcb/verify_gate/differential_paths.py > "$z/before_branches.py"
source scripts/env.sh
python -m pytest -q tests/test_differential_paths.py
source scripts/env.sh
python "$d/branch_replay.py" "$base" "$z/before_branches.py" "$z/stitch/test10" > "$z/branches.json"
source scripts/env.sh
python "$d/branch_topology.py" "$base" "$z/branches.json"
source scripts/env.sh
python "$d/branch_controls.py"
```

### 通孔端点的外层铜图对照

[四处名义连接](branch_cam.json)按上节假设自动提取，逐一对照 KiCad 9.0.2 外层 Gerber 与镀孔、非镀孔 Excellon。只检查公开板 1、10、11。使用冻结板的临时现代语法副本，不重填。两层都要求同网线段端点、明确引脚的实心焊盘闪绘、正孔环余量和独立的镀孔记录。J11-1、J13-3、J2-B6、J5-6 的名义孔环余量下界分别为 0.35、0.35、0.15、0.305 mm。直接支持四处焊盘跨层连接的建模假设，未核实孔壁制造、内层接入或端点的信号参考层。禁止据此自动放行偏斜。

20 个负对照均被拒绝，包括错误网名、引脚、重复层、用非镀孔组替代镀孔组、单侧铜图改网。只改临时副本。以下命令从主线根目录执行，使用新的输出目录。

```bash
export PYTHONPATH="$PWD"
bash "$d/branch_export.sh" "$base" "$z/branch-cam"
source scripts/env.sh
python "$d/branch_cam.py" "$base" "$z/branch-cam" "$d/branches.json" "$d/branch_topology.json"
source scripts/env.sh
python "$d/branch_cam_controls.py" "$z/branch-cam" "$d/branch_topology.json"
```

### 过孔跨度与差分旁路

原版 687afda 仅在过孔起止层切分走线中心线。即使同网内层直线穿过两个过孔，也可能漏掉更短路径。合成板的外层路径为 7 mm，内层中心线若经两段 0.20 mm 孔壁则为 4.4 mm。未切分时原检查器给出 PASS，在两个过孔中心切分则为 UNKNOWN。[PR #64](https://github.com/Igzela/cloud-pcb-studio/pull/64) 在忽略单端过孔之前检查同网铜的潜在搭接。只有叠层明确时才排除跨度外的已知层。端层已有中心线锚点时，仍要检查附近其他走线是否经局部端点连接。相切和未建模接触保留 UNKNOWN。此检查对非标准孔盘、去除未用焊盘、端点不一致的分段可能偏保守，不是全板连通证明。

[内层对照](span_cam.json)和[外层对照](span_end.json)使用 KiCad 9.0.2 导出 Gerber 和 Excellon，按钻后接触孔壁的铜分量复核。每个偏移各跑整线、分段两种形式。最初夹具将位号放在 F.Cu，外层导出出现无网文字铜，严格解析按预期拒绝。改到丝印层后重新导出全部组合，未忽略未知铜。

| 层 | 线距孔心 mm | 钻后接触孔壁的分量数 | 原始整线 / 分段 | 新版整线 / 分段 |
|---|---:|---:|---|---|
| In1 | 0 | 1 | PASS / UNKNOWN | UNKNOWN / UNKNOWN |
| In1 | 0.30 | 1 | PASS / PASS | UNKNOWN / UNKNOWN |
| In1 | 0.35 | 2 | PASS / PASS | UNKNOWN / UNKNOWN |
| In1 | 0.351 | 2 | PASS / PASS | PASS / PASS |
| F | 0.30 | 1 | PASS / PASS | UNKNOWN / UNKNOWN |
| F | 0.351 | 2 | PASS / PASS | PASS / PASS |

0.35 mm 恰好相切，没有证明存在正宽度连接。0.351 mm 的净间隙仅用于验证接触边界，不能推断可制造性。六组整线与分段铜图对称差均为零。[七板回放](span_replay.json)同时覆盖接地过孔前后两个临时副本。

```bash
set -eu
export PYTHONPATH="$PWD"
git show 687afda:cloud_pcb/verify_gate/differential_paths.py > "$z/before_span.py"
source scripts/env.sh
python -m pytest -q tests/test_differential_paths.py
for arm in end cam; do
  source scripts/env.sh
  python "$d/span_$arm.py" "$z/span-new-$arm" "$z/before_span.py"
done
source scripts/env.sh
python "$d/branch_replay.py" "$base" "$z/before_span.py" "$z/stitch/test10"
```

[旋转与细分扫描](span_sweep.json)在每 5° 一个方向的 72 个方向上覆盖三种孔盘半径、三种线宽、0.01 mm 搭接、相切及 0.001 mm 间隔。比较两类锚定条件和三种分段，共 7776 个潜在搭接、3888 个分离对照，另有 144 个局部细分正反向对照。输入均为合成几何，不计为公开板或密封板成绩。

```bash
source scripts/env.sh
PYTHONPATH="$PWD" python "$d/span_sweep.py"
```

### 元件通孔的第二层接触

[PR #65](https://github.com/Igzela/cloud-pcb-studio/pull/65) 延续过孔检查，单独处理元件引脚。旧版 f61d85b 在顶层有唯一锚点、另一层同网走线穿过通孔焊盘但没有中心顶点时仍可能放行。新版对同网其他层线段求到孔盘核心的距离，若可能相交则报告引脚、已知锚点及可能接入层，保留 UNKNOWN。圆形、椭圆形、矩形及有明确圆角比例的圆角矩形分别用点、线段、矩形核心与半径表示。未给比例时保留外接矩形上界，倒角没有被精确扣除。没有把穿过焊盘的其他线路计算成已知信号路径。

[八组通孔对照](terminal_cam.json)中顶层两网均为 10 mm。0 和 0.35 mm 偏移时，背面线段使两个孔盘接入同一钻后铜分量。新版在两种分段下均返回 UNKNOWN。0.40 mm 相切保留 UNKNOWN，0.401 mm 分离时仍可测量。每组分段前后背面铜图对称差为零。[七板回放](terminal_replay.json)含两份接地过孔临时副本，所有差分报告不变。

[初始包围盒](terminal_corners_before.json)在 15360 个旋转几何样例中多报 480 个椭圆及 168 个圆角矩形可能接触。[圆角修正后](terminal_corners_after.json)，与局部坐标的解析距离判定一致。测试仅涵盖给定尺寸和沿焊盘局部轴线延伸的线段。[四份实际 Gerber](corner_compare.json)另从 KiCad 9.0.2 孔径和宏图元重建背面局部铜图。每象限 32 和 128 段均确认两处搭接和两处分离。128 段时，分离间距约 0.0610 和 0.0259 mm。此处 PASS 仅为路径偏斜判定，不能用作铜间距验收。

从主线根目录运行，下列命令需要此前的临时副本和全新导出目录。初始包围盒对照使用 PR 中的 0dce3ed，最终对照使用 582b545。

```bash
set -eu
export PYTHONPATH="$PWD"
git show f61d85b:cloud_pcb/verify_gate/differential_paths.py > "$z/before_pth.py"
source scripts/env.sh
python "$d/terminal_cam.py" "$z/terminal-final" "$z/before_pth.py"
source scripts/env.sh
python "$d/terminal_corners.py"
source scripts/env.sh
python "$d/corner_cam.py" "$z/corner-exports"
source scripts/env.sh
python "$d/corner_compare.py" "$z/corner-exports"
source scripts/env.sh
python "$d/branch_replay.py" "$base" "$z/before_pth.py" "$z/stitch/test10"
```

## 板边与钻孔约束复跑

此前的接地过孔实验可用 7e32832 回看。本轮以主线 655cff8、KiCad 9.0.2 和同批隔离输入重跑。仅处理支持的闭合直线或矩形板框，遇到弧线、歧义、禁布区等拒绝推断。绑定临时工程、板文件、隔离记录，另起目录从板重新导出四层铜与 PTH、NPTH，限于识别的时间头作归一化。未覆盖整个交付包。板框 3 组测试、规则 4 正例及 42 拒绝、重复导出 1 组及 10 拒绝、位置 8 项和 CAM 4 项对照通过，含删除真实铜线或钻孔指令。

[两次对照](limited_compare.json)的计划、搜索面积、几何、DRC 与连通性结论一致。[Case 2](limited_plan2.json) 无重叠。[Case 10](limited_plan10.json) 盘边距板边 5.25 mm。孔与铜统一保守避让半径增至 0.55 mm，可选点 840 降至 680，位置仍为 (26.45, 19.85) mm。[复跑评分](limited_confirm_score10.json)恢复底层差分投影 1.632764 mm²，In1 孔占去约 0.070657 mm²，未新增 DRC，仍有 620 项含 392 个错误。[独立复核](limited_confirm_audit10.json)未见开短路，偏斜未知，禁止据此晋升。

[Case 5](limited_envelope5.json) 即使只要求中心落在岛内并取消锚定，仍无候选。忽略障碍时锚定区与岛相交约 0.830772 mm²。[Case 10 对照](limited_envelope10.json)默认可用 1.719831 mm²。0.50 mm 仅为固定孔径 0.30 mm 时临时规则下限的敏感性分析，未生成小过孔。

[分层排除](limited_blockers5.json)仅取异网圆形闪孔、圆光圈线段与钻孔。按对象分别计算间距，排除半径再缩 0.001 mm，内接圆每象限 16 和 64 段分别验证覆盖，按组数递增至四组，输出首个覆盖组合。默认直径 0.60 mm 时仅 In2 的 CKXTAL1 与 LX 已覆盖全岛。移除 In2 整组 LX 后剩余约 0.042446 mm²，但单独移除其中任一图元仍无面积。0.50 mm 时 In2 LX、底层 U3SRX_N、顶层 U3TX_P 共同覆盖。省略了其他障碍和完整盘约束，腾出的面积只是上界。空集、双圆覆盖、缺一圆和重复圆对照均符合预期。此分析只针对原孤岛，不能推断其他铺铜拓扑或解决 LVS 开路。

从主线根目录运行。沿用前文 z 和 base，d 为诊断脚本的工作副本，先在其中保留与 z 同批生成的 corner、interval、isolation JSON，尤其不要混用不同导出的原始哈希。两个输出目录必须不存在。

```bash
export PYTHONPATH="$PWD"
for run in limited-first limited-confirm; do
  bash "$d/stitch_replay.sh" "$d" "$z" "$base" "$z/$run" || exit 1
done
source scripts/env.sh
python "$d/stitch_compare.py" "$z/limited-first" "$z/limited-confirm"
python "$d/stitch_edge_controls.py"
python "$d/stitch_limit_controls.py" "$z/limited-first/test10/control/filled.kicad_pro"
python "$d/stitch_binding_controls.py" "$z/limited-first/test10/control" "$z/limited-confirm/test10/control"
for n in 5 10; do
  python "$d/stitch_envelope.py" "$z/limited-first/test$n" "$z/isolate/test$n/base-retain" "$d/interval$n.json"
done
python "$d/stitch_blockers.py" "$z/limited-first/test5" "$z/isolate/test5/base-retain" "$d/interval5.json"
```

## 固定孤岛的移位下界

沿用上节两组 CAM 和默认 0.60 mm 过孔。仅对原孤岛研究必要条件。保留异网圆盘、圆光圈线段和钻孔的内缩排除区。假设原轴线上每一点在移动后都能在距离 δ 内找到不更窄的对应轴线，则将活动对象排除半径减 δ 后，剩余区域仍禁止放置中心。按微米二分查找仍覆盖全岛的 δ。每象限 16、64 段分别筛查。另对 64 段给出的下界递归分割包围盒，要求每个与目标相交的小盒四角都严格落入同一线段或点的距离阈值内。由凸性可覆盖整盒。该复核独立于缓冲区并集算法，共用原始 CAM 解析。

- [Case 5](motion5.json) 全部 24 个对象同时允许移动 77 µm 时仍覆盖全岛。只动 In2 上两段 LX，固定过孔、其余走线与钻孔，155 µm 仍被覆盖。数值是必要位移下界，未证明再多移 1 µm 就有解。保持障碍不动时，把岛向外扩 0.301 mm 后仍通过 30 个盒子的距离检查，排除了用半径 0.30 mm 的盘从外侧直接搭接。没有排除新增接地引线或重铺后改变岛形。
- [固定端点交换两段顺序](elbow5.json)不增加长度。原轴线与交换后的 LX 分别用 28、41 个盒子复核，均无落点。仅删除两段会露出至多 0.042446 mm²，但会断线。顶层另一对线段交换也无落点。未写板或把几何排除实验计为 DRC、LVS 通过。
- [Case 10](motion10.json) 保留了未覆盖区。合成对照含 200 与 201 µm 边界、固定闪孔、空集、不等宽、共线以及交换后确实腾出空间的正例。两批导出的诊断结果逐字节相同。脚本使用上节已验证的计划，未另行验签。

在上节相同环境中运行，第二批将 limited-first 换成 limited-confirm。

```bash
source scripts/env.sh
python "$d/stitch_motion_controls.py"
for n in 5 10; do
  source scripts/env.sh
  python "$d/stitch_motion.py" "$z/limited-first/test$n" "$z/isolate/test$n/base-retain" "$d/interval$n.json"
done
source scripts/env.sh
python "$d/stitch_elbow.py" "$z/limited-first/test5" "$z/isolate/test5/base-retain" "$d/interval5.json"
```

## 外部引线与开路移植

[Case 5 引线](lead5.json)与[Case 10 对照](lead10.json)使用同一默认 0.20 mm 线宽、0.20 mm 间距与 0.60 mm 过孔。只看 In2 圆形异网铜盘、圆光圈线段对引线的限制，孔位另看四层异网圆盘、线段及钻孔。沿用缩小 0.001 mm 的排除区，忽略完整锚定、边距和部分障碍，按连续连通区域筛查。允许引线边缘接触原岛。两批 CAM 结果相同，每象限 16、64 段结论一致。

Case 5 默认宽度下可达中心线到孔位至少约 0.958 mm，盘加线半径仅 0.40 mm。到当前有孔接触的地铜约 0.349 mm，超过线半径 0.10 mm。0.18 和 0.16 mm 也断开。0.10 mm 与 Case 10 默认孔位仅为未排除，未接受窄线或生成实体。原岛及现有接触铜固定，不能推断改线重铺后的所有路径。触边、分离、完全阻断、开口和无障碍对照通过，原移位指标逐字节复现。

[缺线实验](open_transplant.json)单独核对冻结 Case 5 的 U3-27 与 C22-1。读取[历史原姿态归档](../20261203-case5-placement-routing/README.md)及冻结板，核对需求哈希、网号、52 件板面和姿态，角度按整圈折算。仅复制缺网三段 0.16 mm 顶层线。[第二组](open_closure.json)连同首次碰撞的五网整体替换，移除 357 个线孔对象、加入 339 个。保留原覆铜时两组分别出现 5 和 54 组逐层短路，其中第二组有 12 组发生在已替换集合内部，停止扩大替换。

旧式 mode solid 直接导入失败，按前文转换临时副本。[KiCad 9.0.2 原生重铺后](open_audit.json)四板线孔几何与网名多重集均未变。独立 LVS 以开路数和短路数计，冻结对照为 1 和 0，原姿态对照为 0 和 0，单网为 0 和 4，六网为 0 和 42。两种移植均拒绝。单网的地铜碰撞消失。[逐对象定位](open_witness.json)从线孔重算与移入走线的相交面积，按网取并集，四组与重铺后独立检查在五位小数一致。涉及六段线和两个过孔，包含 /U2_P。结果依赖现有 LVS 的几何与面积判定。未运行全套制板验收或晋升。跨集合扩展、空冲突、两侧内部冲突、颠倒来源及错阶段输入均按预期处理。

在主线 655cff8 等价源码根目录运行，沿用前文 d、z、base 和同批证据，diag 为研究分支的 diagnostics 目录，t 为新临时目录。首组命令可将 strict-stitch 换成另一批输出。原生保存会产生新的标识符，应比较实测结果。

```bash
set -e
export PYTHONPATH="$PWD"
source scripts/env.sh
python "$d/stitch_lead_controls.py"
for n in 5 10; do
  source scripts/env.sh
  python "$d/stitch_lead.py" "$z/strict-stitch/test$n" "$z/isolate/test$n/base-retain" "$d/interval$n.json" "$d/isolation$n.json"
done
a="$diag/20261203-case5-placement-routing/original-boards-and-audit.tar.gz"
test "$(sha256sum "$a" | cut -d' ' -f1)" = "$(cat "$a.sha256")"
mkdir "$t" "$t/pose"
tar -C "$t/pose" -xf "$a" ./routed.kicad_pcb ./effective_spec.json
f="$base/case5/routed.kicad_pcb"
g="$t/pose/routed.kicad_pcb"
source scripts/env.sh
python "$d/open_transplant.py" "$base/case5" "$t/pose" "$t/single.kicad_pcb" > "$t/single.json"
source scripts/env.sh
python "$d/open_closure.py" "$f" "$g" "$t/single.json" "$t/stages" > "$t/stages.json"
bash "$d/open_refill.sh" "$d" "$base/case5" "$t/pose" "$t/stages" "$t/native"
source scripts/env.sh
python "$d/open_audit.py" "$f" "$g" "$t/stages" "$t/single.json" "$t/stages.json" "$t/native" > "$t/audit.json"
source scripts/env.sh
python "$d/open_witness.py" "$t/stages/stage0.kicad_pcb" "$t/single.kicad_pcb" "$t/single.json" "$t/audit.json"
```

## 跨层逃线与相邻过孔共存

直接从保存板的单一开路、冻结 DSN 类和有效需求取输入。以两个焊盘中心的包围盒向外各扩 3 mm，固定全部焊盘和九对差分线孔。按 0.16 mm 线宽、0.42/0.20 mm 贯通孔、0.125 mm DSN 间距与另一个 0.15 mm 间距分别检查。顶层中心线可达分量须分别有四层共用孔位，且有同一个允许的中间层分量接触两端孔位。移除指计算时忽略相应障碍，未删改板文件。忽略铺铜、板边与禁布约束，只考虑从焊盘中心出发、两孔一次跨层的局部模型。曲线用多边形近似，未考虑线段对彼此的阻挡。间距分组不能替代完整规则验收。

- [16 段](open_layers16.json)和[64 段](open_layers64.json)为每象限离散精度。固定现有孔位时，每档 13 个单网、78 个双网组合均未打通。即使忽略全部非保护网走线，U3-27 仍无正面积孔位。另算允许本网络焊盘与孔盘相切的情形，结论相同。
- 若放开非保护网过孔，两档均仅 VDD5 一组单网、包含它的 12 组双网留下换层区域。[相邻过孔](open_packing64.json)按最近同网端子 U3-26 估计回接需求。单网情况下两块孔位区域重合。按 0.125 mm 间距，两孔最远 0.163910 mm，小于 0.545 mm。按 0.15 mm 间距，额外计 0.001 mm 后没有孔位。只有再移走 +3V3 时未被两孔间距上界排除。[低精度复核](open_packing16.json)结论一致。
- [局部筛查](open_local64.json)将第一组缩至 U3-26 所连三段顶层线、一孔、一段 In2 线。对 +3V3 距 U3-27 中心 2 mm 内的 14 个图元，分档检查 1、14、91、364 种零至三图元组合。0.125 mm 档只有三组未排除，均涉及同一条 In2 线和两条相邻顶层线。0.15 mm 档无解限于这次枚举。半径只决定纳入哪些图元，移除整段可能超出窗口。
- 回接初版把残留同网内层线当作障碍，错误封死了断端。改为允许同网回接，孔位仍避开残留走线。分别检查两端经 In2 或底层连通、原孔迁移后可接回内层断端。按面积从小到大选最大内切圆中心，扣除已选孔位的间距后再选下一点。三个中心的顺序为 U3-27、C22-1、U3-26。两层各三组均给出三个共存点，距可用区边界最少约 0.020 mm。[另一离散精度](open_local16.json)结果一致。该数值只描述孔位空间。未补回 +3V3、未同时布线或原生重铺。下一步先检查 +3V3 两处断口能否在相同孔位下复连，随后才值得写入临时板验证。

在主线等价源码根目录执行。base 为冻结轮次路径，d 为脚本目录，t 为新输出目录。两组对照覆盖连续区域、层间隔断、缺失孔位、孔距不足、DSN 歧义和回接端被隔离。未跑全量求解或晋升。

```bash
set -e
export PYTHONPATH="$PWD"
mkdir "$t"
source scripts/env.sh
python "$d/open_controls.py"
source scripts/env.sh
python "$d/open_return_controls.py"
for q in 16 64; do
  source scripts/env.sh
  python "$d/open_layers.py" "$base/case5" "$q" > "$t/layers$q.json"
  source scripts/env.sh
  python "$d/open_packing.py" "$base/case5" "$t/layers$q.json" > "$t/packing$q.json"
  source scripts/env.sh
  python "$d/open_local.py" "$base/case5" "$t/layers$q.json" "$t/packing$q.json" > "$t/local$q.json"
done
```

## 电源断点与过孔阻挡

基于 6300cb8 的三组候选。每组有 In2 与底层两个中间层选择。[电源检查](open_power64.json)逐段核对保存板图元，用链的两端作为必须接回的点，要求落在保留的同网铜上。原局部窗口没有覆盖 In2 远端，独立复查把中心线可达区扩展至整个板及板外，省略板边、覆铜和新线间阻挡。这个放宽只用于排除，连通一律记为 UNRESOLVED。按 0.125 mm 间距，移除的顶层线宽 0.10 mm 时电源两端未被排除，按 DSN 电源类 0.30 mm 时三组均受阻。其中两组被迁移的过孔阻挡，另一组放孔前就有端点被挡。In2 原段与电源类均为 0.30 mm。不能用全局最小线宽代替电源规则。

[端点预留](open_reserve64.json)在四个断点周围预留盘半径、间距、半线宽及 0.001 mm，再按原方法选孔。对两处电源断口、三个端子到孔位、中间层连接和内层回接分别扣除异网新孔。六个配置中四个不再被电源端点直接排除，但所有 U3-27 连接仍被相邻孔隔断。没有将各条独立连接当作可同时布通。

[连续区域复查](open_shadow64.json)不依赖某个选点或断点预留策略。在原窗口内按层取 U3-26 回接区域的包围盒。盒子四角各作半径 0.415 mm 的内接多边形，交集内每一点到盒内任一孔中心均不超过允许的中心线避让半径。只扣除此共同禁区，检查 U3-27 所在分量还能否触及自身的任一候选孔位。若仍可能到达，再检查 0.545 mm 孔距，按长轴二分至多五层，未排除就保留未知。六个配置在 4、4、1、1、1、1 个子区即全部隔断。结论只覆盖原窗口、原端点、保留差分与给定断线组合下的离散几何模型。没有证明其他拓扑无解。两种每象限精度结论一致，原三图元报告复跑逐字节一致。

## 四图元与保留支路

[四图元全枚举](open_four64.json)继续固定差分，保留同样的 VDD5 局部移除范围。每档枚举 14 选 4 的 1001 个组合。0.125 mm 与 0.15 mm 两档分别有 31、3 组通过初始区域及两孔上界筛选。检查内层接回与邻孔共同阻挡之后分别只剩 4、3 组未排除。上界未排除不代表有解。

[电源 T 接点复核](open_junction64.json)从留下的走线和孔识别移除链内部仍需回接的点。四种组合均涉及 In2 三个接点和顶层两个端点，不能只连最远两端。按电源类 0.30 mm 宽度同时核对端点和预留区。0.15 mm 档三组均被阻断。0.125 mm 档中 13/18/65/66 顶层端点受阻，另外三组 13/18/64/65、13/18/66/67、13/20/64/65 仍为未知。数字仅是冻结板该网图元序号，按输入哈希复核。两种精度结论一致，最后一组仍待细分的子区数为 15 和 16。这里未同时布线，未检查实际铜图。下一步对未排除子区做显式三孔定位与独立路径搜索，保留内层三支、两侧顶层断口和差分。若出现实线候选再原生重铺及独立验收，不修改求解器默认值。

复跑沿用上节 d、base 和 6300cb8 归档的 layers、packing、local 两种精度输入。t 为新目录。控制组覆盖原路径和回接、断口触边、预留后无位置、邻孔确定阻断与未判定、同层支路和跨层过孔。每档四图元枚举约 18、27 秒，接点复核约 19、26 秒。本轮未运行完整求解回归。

```bash
set -e
export PYTHONPATH="$PWD"
mkdir "$t"
for f in open_controls open_return_controls open_power_controls open_reserve_controls open_shadow_controls open_junction_controls; do
  source scripts/env.sh
  python "$d/$f.py"
done
for q in 16 64; do
  for f in open_power open_reserve open_shadow open_four open_junction; do
    source scripts/env.sh
    python "$d/$f.py" "$base/case5" "$d" "$q" > "$t/$f$q.json"
    cmp "$d/$f$q.json" "$t/$f$q.json"
  done
done
```

## 双向逃线与必经截面

基于 ed8fe6a 的三组未排除组合。只读取公开 Case 5 冻结板、有效需求、DSN 和本目录已绑定的中间记录。保持九对差分与原有规则。旧报告用矩形包围全部候选区域，未排除区域不一定连通。[逐分量检查](open_pair64.json)改为枚举两个相邻端子的孔位分量对，同时检查两个方向的顶层逃线。13/18/64/65 与 13/18/66/67 的组合均被挡住。13/20/64/65 进一步二分 U3-26 孔位至十层，剩余矩形仅用于搜索。

[中心线搜索](open_paths64.json)分别选择 In2 与底层，按先逃线和先电源两种顺序，在 DSN 0.125 mm 间距与附加 0.001 mm 余量下全部记录。由约束三角剖分找通道，连接共享边中点并用多边形覆盖测试缩短折线。按各自线宽扣除已布异网中心线、过孔和后续端点，包含内层电源 T 接点的两条支路。每次只接通八段中的七段。先接缺线则顶层电源无法回接，反序则 U3-27 无法出线。报告中的 null 表示未找到路径。折线未限制为 45°，不能作为制板数据。

[独立截面复查](open_barriers64.json)不用搜索所得路径。任意 U3-27 中心线都必须穿过起点与孔位区域之间的每条垂直截面。取其顶层可达分量与截面的交集，保留最小与最大纵坐标，中间即便有空洞也算作可用。以两端为圆心，按两线半宽之和加间距作圆，两圆交集一定与任一过线位置相距不超过该半径。只扣除此共同区域后若两个电源断点分离，便能排除这组同层连接。使用原孔位分量的整个包围盒计算共同过孔阻挡，忽略远端孔和其他新线。结果仅限给定端点、层、过孔分量与多边形近似，不表示整板无解。

在 x = 29.316021 mm 处，64 段模型的必经纵坐标范围为 9.816896–9.885310 mm，0.16 mm 缺线与 0.30 mm 电源线所需中心距为 0.355 mm。扩大检查到板外仍隔断。单独忽略原有孔位仍隔断。再用间距减少 0.001 mm 的反事实对照检查数值敏感性，结论未变，未调整求解或验收规则。忽略相邻新孔或原有走线时不能再据此排除，UNKNOWN 不表示已通。

逐段忽略截面附近五条可移动顶层线，仍检出阻断。分别忽略 +3V3 或 U3-GPIO 剩余顶层走线且保持原接入点，阻断仍在。移除仅供归因，不能当作修复。下一轮先从盲输入检查拥挤多端电源网的替代接入点或预留通道，避免持续扩大相同拓扑的局部拆线。保护全部差分对，若得到完整路径再写临时板，原生重铺并独立复核。

复跑沿用前文 d、base，读取仓库已保存的输入证据并在新目录 t 对照。两种精度、两种中间层、两种顺序和两档余量的 16 份路径均未完整接回，未跑整板求解回归或晋升。16 和 64 段路径搜索约 5 和 10 秒，扩大边界及归因约 11 和 18 秒。控制覆盖双向阻断、间距不足、直线、绕行、隔断、宽通道与无须穿越的反例。

```bash
set -e
export PYTHONPATH="$PWD"
mkdir "$t"
for f in open_pair_controls open_path_controls open_power_controls open_reserve_controls open_return_controls open_shadow_controls open_junction_controls; do
  source scripts/env.sh
  python "$d/$f.py"
done
for q in 16 64; do
  for f in open_pair open_paths open_barriers; do
    source scripts/env.sh
    python "$d/$f.py" "$base/case5" "$d" "$q" > "$t/$f$q.json"
    cmp "$d/$f$q.json" "$t/$f$q.json"
  done
done
```

### 12 月 14 日 · 同时保留电源接入与信号逃线

沿用 open_paths 的七支替换和两种中间层，尝试把 U3-28 接到任意保留的同网铜或新孔。按 DSN 间距 0.125 mm、电源线宽 0.30 mm 和信号线宽 0.16 mm，分别以每象限 16、64 段计算。64 段时，未放信号线的 reserved 对照可以接到同网铜，可达孔心面积 0.086919 mm²。加入信号路径必经截面的避让区后，可达线心到其余电源铜和候选孔心至少还有 0.867808 和 0.965442 mm，分别超过 0.15 和 0.36 mm 接触距离。允许同网孔贴焊盘的乐观筛查也无解。另对 1.68 mm 内的非差分异网分支做释放筛查，每种中间层 11 组均未恢复接入。结论只适用于本次固定孔位和局部搜索范围。

为检验只修原开路的代价，保留电源缺口，把 9 个走线或孔对象换成 19 个，按前述兼容方式处理旧填充语法。对四份未完成板和两份对照用 KiCad 9.0.2 重铺铜再做 DRC。每份均通过端子清点，独立 LVS 均为一处开路、零短路。原 U3-27 到 C22-1 的开路移至 U3-28 的 +3V3。重读哈希匹配的板文件并调用主线开路比较，四次均报告 +3V3 从 1 变 2 个连通分量，两次自比较均无退步。九对差分铜与测量结果不变，不能推断差分合格。

| 每象限分段 | 对照违规数 / 错误数 | In2.Cu | B.Cu |
| --- | --- | --- | --- |
| 16 | 971 / 835 | 985 / 848 | 984 / 847 |
| 64 | 972 / 836 | 985 / 848 | 984 / 847 |

同源对照相差一项，保留两次结果。候选顶层 GND 减少 8.58–8.60 mm²，In1.Cu 减少约 0.90 mm²，底层分别减少约 1.02 和 2.91 mm²。全部拒绝。临时工程 DRC 不代表板厂验收。

从含开路比较器的主线运行，d 指向本目录，base 指向冻结轮次，t 为新建临时目录。重铺可能生成不同标识，比较时使用本次清单和审计。

```bash
set -e
export PYTHONPATH="$PWD"
source scripts/env.sh
python "$d/open_feed_controls.py"
for q in 16 64; do
  python "$d/open_feed.py" "$base/case5" "$d" "$q" > "$t/feed$q.json"
  python "$d/open_feed_release.py" "$base/case5" "$d" "$q" > "$t/release$q.json"
  python "$d/open_feed_board.py" "$base/case5" "$d" "$q" "$t/partial$q" > "$t/edit$q.json"
  bash "$d/open_feed_refill.sh" "$d" "$t/partial$q"
  python "$d/open_feed_audit.py" "$base/case5" "$t/partial$q" "$t/edit$q.json" > "$t/feedAudit$q.json"
  python "$d/open_feed_compare.py" "$t/partial$q" "$t/edit$q.json" "$t/feedAudit$q.json"
done
```

### 12 月 14 日 · 双路联合选孔的合成对照

在两个直径 0.40 mm 的圆焊盘上比较两种顺序的最短直线贪心与离散孔位穷举。分别保留 0.30 和 0.16 mm 线宽、直径 0.42 mm 的孔盘和 0.125 mm 异网间距。每组还交换线宽并旋转 90°。判据仅为本层两条线、焊盘与孔盘的异网铜间距，另用多边形缓冲复核。

| 合成场景 | 两种贪心顺序 | 联合搜索可用组合数 |
| --- | --- | --- |
| 只有共享孔位 | 均失败 | 0 |
| 共享孔位与两侧近孔 | 均失败 | 1 |
| 共享孔位与两侧远孔 | 仅宽线优先成功 | 2 |
| 只有两侧近孔 | 均成功 | 1 |

最初预计远孔场景两个顺序都能成功。实测窄线先占用共享孔后，孔心与宽线相距 0.45 mm，小于所需的 0.485 mm。交换优先级仍不能解决近孔组。16 组合成对照中有 4 组只能通过联合选孔找到解。

在原始方向和线宽下，前三种场景分别导出 1、9、9 份 KiCad 测试板，含同孔、交叉和间距不足的反例。初版工程缺少版本信息，原生检查实际采用 0.20 mm，已排除该次数据。补齐后两次独立运行均有 19/19 组异网铜判断相符，其中 16 组冲突。这里只比对 clearance、tracks_crossing、shorting_items。临时板没有完整外形或另一层接线，默认孔径规则也不同。保留其他违规计数，不能作为完整 DRC、制造或布通证据。

```bash
source scripts/env.sh
python "$d/joint_escape_controls.py"
source scripts/env.sh
/usr/bin/python3 "$d/joint_native.py" "$t/new-native" > "$t/native.json"
source scripts/env.sh
python "$d/joint_check.py" "$t/native.json"
```

### 12 月 14 日 · 背面冲突和孔到走线间距

对前三种场景的三个局部可行组合逐一叠加五种背面线位置、三种异网孔位置。24 组中 11 组被异网铜、孔铜或孔孔间距拦截，另 13 组仅在这些局部条件下未触发违规。仅看铜会漏掉 4 组。独立几何判断与 KiCad 的组合拦截结果一致。重叠孔可能只报告孔孔违规，未要求具体违规类型一一对应。新增障碍支持后原始 19 组复测结果仍一致。

对 open_feed 的六份重铺板按文件哈希绑定输入，直接解析保存后的过孔、走线及网络编号，用孔心到有限线段的最短距离扣除钻孔半径和半线宽。两种分辨率下，按过孔和走线 UUID 配对，原生报告的对照 90、In2.Cu 100、B.Cu 99 对全部复现。严格按临时工程孔铜间距 0.25 mm 检查，分别检出 91、101、100 对。每份多出相同一对，底层线宽 0.28 mm，孔径 0.20 mm，实距 0.2498 mm。该对象在对照中已有，候选净增分别为 10、9 对。这里只统计通孔型过孔与异网直线，未覆盖焊盘、槽、弧线或覆铜。

额外八份独立测试板使用 0.16 mm 背面线，保存后核对坐标。KiCad 9.0.2 在本实验的 249499 nm 仍报 hole_clearance，在 249500、249501、249800 nm 不报。保留与字面规则的差异，不根据原生行为下调门槛。该临时工程参数不代表板厂要求。

```bash
source scripts/env.sh
/usr/bin/python3 "$d/joint_rear.py" "$t/rear" > "$t/rear.json"
source scripts/env.sh
python "$d/joint_rear_check.py" "$t/rear.json"
source scripts/env.sh
/usr/bin/python3 "$d/joint_boundary.py" "$t/boundary" > "$t/boundary.json"
for q in 16 64; do
  source scripts/env.sh
  python "$d/feed_drills.py" "$t/partial$q" "$t/feedAudit$q.json"
done
```

### 12 月 14 日 · 非金属孔穿线与局部绕孔

主线 3f49270 的独立检查从保存板量取孔轴至直线段的距离，扣除两个半径。盲输入未提供统一板厂孔铜规则。用临时 KiCad 工程的 0.25 mm 和现有铺铜及可选 DSN 保护的 0.50 mm 分别筛查。负值表示几何相交，不能仅凭路由完成数判定成品导通。

| 公开板 | NPTH 数 | 相交对 | 小于 0.25 mm | 小于 0.50 mm |
| --- | --- | --- | --- | --- |
| 1 | 4 | 0 | 0 | 0 |
| 2 | 5 | 0 | 4 | 6 |
| 4 | 6 | 0 | 0 | 7 |
| 5 | 4 | 8 | 8 | 9 |
| 11 | 2 | 2 | 2 | 2 |

3 和 10 没有 NPTH，记为 UNKNOWN。旧式铺铜语法不能直接读入，转换后保留全部铺铜的首板 DRC 耗时过长，主动中断。改为仅在临时副本移除 zone，先确认直线及非金属孔测量结果不变，再比对 KiCad 9.0.2 报告中的走线起点和孔位多重集。上表五板 0.25 mm 的结果全部吻合。另对前述六份 Case 5 重铺板按 UUID 比对，每份 8 对全部吻合。见 [公开板记录](npth/npth-result.json) 和 [原生定位](npth/native.json)。

#### 全局避让对照

固定使用两块有相交的公开板保存的 board.dsn（含预布线，不是重建历史首轮），每臂一次 FastRoute 0.1.14、单线程、单起点、45 秒。唯一输入干预为加入已有的四层 NPTH 禁布多边形。初版在声明层前插入导致解析器报错，保留失败记录，改到层和板界之后插入，仅跑缺失的实验臂。保留全部四份 SES 和测量报告。统一导入并使用求解器铺铜，不做额外修复。

- Case 11 从 0 变为 12 个未布通连接，独立铺铜后开路网络从 0 变为 12，短路均为 0。最小孔铜间距从 −1.4191 到 0.6878 mm，In2 地铜减少 50.07 mm²。拒绝。
- Case 5 两臂均为 82 个未布通连接、铺铜后 26 个开路网络。两份残缺板都未与非金属孔相交，不能推断原问题解决。不能将这个预算的筛查与完整冻结轮次直接比较。

#### 局部绕孔

仅在 Case 11 未铺铜的对照上试验。对非差分的轴向直线段，沿圆孔两侧枚举八边形切线，保留两端、层、宽度、网络。首版仅一处可行，另一处原线靠近异网焊盘。增加左右偏移一条线宽的引入段，使用既有障碍物检查。均不改默认生成器。

| 方案 | 最小 NPTH 间距 mm | 顶层 GND 变化 mm² | 铺铜后开路 / 短路 | 未铺铜原生 DRC 违规数 |
| --- | --- | --- | --- | --- |
| 对照 | −1.4191 | 0 | 0 / 0 | 664 |
| 0.15 mm 铜间距筛查 | 0.504999 | −5.649780 | 0 / 0 | 661 |
| 0.20 mm 铜间距筛查 | 0.504999 | −5.725278 | 0 / 0 | 660 |

三者端子清点通过，两对差分均 UNKNOWN。未铺铜临时工程均有 48 项未连接，严格臂仍有 317 项铜间距违规。原生 DRC 与求解器铺铜后的独立 LVS 检查对象不同。局部原型未处理分支接点、多个孔共同作用、非轴向线或真实回流连续性，不能晋级。恢复 SES 后严格臂的两处绕线、间距、铺铜差值及电气结果复现，导入时重新分配 UUID。

在主线加载下列研究脚本，base 为冻结轮次目录，d 为本目录，t 为新的临时目录。npth_trial.py 可在独立新目录重建两臂，默认复查直接使用保留的 SES，避免重跑挑选。npth_replay.py 的额外输入是前文重铺铜实验的临时目录及其匹配审计文件目录。

```bash
export PYTHONPATH="$PWD"
source scripts/env.sh
python "$d/npth_native.py" "$base" "$t/native"
source scripts/env.sh
python "$d/npth_restore.py" "$base" "$d/npth" "$t/raw"
for i in 5 11; do
  source scripts/env.sh
  python "$d/npth_evaluate.py" "$base/case$i" "$t/raw/$i"
  source scripts/env.sh
  python "$d/npth_pour.py" "$base/case$i" "$t/raw/$i"
done
source scripts/env.sh
python "$d/npth_detour.py" "$base/case11" "$t/raw/11/control/routed.kicad_pcb" "$t/raw/11/strict" .20
source scripts/env.sh
python "$d/npth_pour.py" "$base/case11" "$t/raw/11" strict
```

### 12 月 14 日 · 钻孔后的端子连通性

[逐网证据](npth/connectivity.json) 记录保存板摘要、原报告摘要、端子组、开路位置及两条检查路径的结果。使用主线改进 #68。对每层实际铜形状扣除非金属孔，比较内接和外接孔形的端子分组，不扩大为制造净距。两条检查路径共享孔形和几何库，分别按原始对象和分层铜并集构图，因此一致性只能证明这两个实现给出了相同的开路网络和分量数。

| 保存板 | 原开路网络数 | 扣孔后开路网络数 |
| --- | --- | --- |
| 公开 1、2、3、4、10 | 各 0 | 各 0 |
| 公开 5 | 1 | 6 |
| 公开 11 | 0 | 2 |
| 局部实验 11 对照 | 0 | 2 |
| 局部实验 11 严格绕孔 | 0 | 0 |

九份板端子清点通过，原报告均符合扣孔前测量。Case 5 原有 Net-(U3-DVDD10_UPS) 开路，新增 +3V3、Net-(C5-Pad1)、/LED0、Net-(LAN1-Pad12)、Net-(LAN1-Pad14)。Case 11 两个新增开路为 Net-(J5-Pad10)、Net-(J5-Pad11)。这些结果限于导电图形的名义连通性，未测实物。旧基线不重写。

复跑时沿用上节的 base、d 和 t，在恢复的 SES 上完成严格绕孔和铺铜后执行以下命令。新 UUID 会改变副本文件摘要，比较时应核对网络、端子和测量数据。

```bash
source scripts/env.sh
python "$d/npth_connectivity.py" "$base" "$t/raw/11" "$d"
```

### 12 月 14 日 · 接点保护与相邻参考铜

局部绕线现在检查同网支线、焊盘和过孔。原接触区域需要保留正面积交集，新增触点和仅相切的接触也会被拒绝。仅接受未铺铜输入，避免依赖随后会改变的铜皮。10 个合成对照覆盖丢失接点、新增接点、保留端点和其他层走线。

[固定参数扫描](npth/route-sweep.json) 保留 0.505、0.525、0.550、0.600 mm 全部四档。Case 11 四组修改均通过端子清点、扣孔连通和 0.50 mm 非金属孔筛查，差分均未知。顶层地铜损失依次为 5.725、5.945、6.217、6.749 mm²。两条变更走线的中心线投影在 In1.Cu 地铜外的长度合计从 9.818065 mm 降为 0，但考虑线宽后仍有 0.000827 mm² 投影缺口。扩大绕孔半径没有解决这个问题。

[引入段实验](npth/lead-check.json) 在原 0.505 mm 对照上，将两条平行线间的对角段平移半线宽。计入相邻原有走线后，这一段的投影缺口从 0.003556 mm² 降至 0，段长保持 14.588206 mm。重新铺铜后两条变更路径的全宽投影缺口均为零。顶层地铜损失增加至 5.757181 mm²，未铺铜临时工程仍有 660 项 DRC 违规及 48 项未连接。几何投影没有证明回流连续、阻抗或时序合格。未改变默认求解器。

以下命令接续前文恢复的 SES，使用新目录，不重跑路由。

```bash
source scripts/env.sh
python "$d/npth_contact_controls.py"
r="$t/raw/11"
source scripts/env.sh
python "$d/npth_sweep.py" "$base/case11" "$r" > "$t/sweep.json"
source scripts/env.sh
python "$d/npth_lead.py" "$base/case11" "$r/reserve-505" "$r/lead"
source scripts/env.sh
python "$d/npth_pour.py" "$base/case11" "$r" lead > "$t/lead-fill.json"
source scripts/env.sh
python "$d/npth_lead_check.py" "$base/case11" "$r" "$t/lead-fill.json"
```

### 12 月 14 日 · 同一支路的多个接点

原规则只从旧接点查找幸存区域。合成反例保留起点，但新路径与同一条支路产生另外两个交点，旧规则未拦截。现在将每个新旧接触区域按正面积重叠双向匹配，新增、丢失、分裂或合并均拒绝。15 组对照通过。引入段每次接受修改后刷新障碍。验证时对当前未铺铜板重新运行 KiCad DRC，避免沿用同名旧报告。重新导入保留的 SES 并复测四档和引入段，剔除重建 UUID 引起的文件摘要变化后，测量结果与此前记录一致。以下记录保留复测时的板摘要及原生 DRC 摘要。

### 12 月 14 日 · Case 5 多孔共线

从公开冻结板复制走线、焊盘、过孔和禁布区，移除铺铜后对照组与实验组使用相同的求解器重铺。原板和对照路线对象多重集必须相同，重铺后再次验证。只筛查圆孔中心位于同一水平或垂直线段的非差分网络。比较两侧各四档路径，按固定顺序取最短可行路径。

首版全长净距检查将原有两端同网金属化槽孔计作新障碍，8 条路径全部被拒。修正后，两个原直线端部保留，检查两个转折点之间新增的铜，整条路径仍做接点保护。7 条通过局部 0.20 mm 筛查。[双孔绕行](npth/tandem.json)修复 Net-(C5-Pad1)。再串接[单孔绕行](npth/tandem-local.json)修复 Net-(LAN1-Pad12)。所有组均在重铺后重读，按钻孔后端子分组核对两条独立检查路径。

| 实验 | 开路网络 | 短路 | 未铺铜原生孔线违规 | 未铺铜原生 clearance | F.Cu / In2.Cu 地铜变化 mm² |
| --- | --- | --- | --- | --- | --- |
| 对照 | 6 | 0 | 8 | 499 | 0 / 0 |
| 双孔绕行 | 5 | 0 | 6 | 500 | 0 / −2.262 |
| 再做单孔绕行 | 4 | 0 | 5 | 501 | −1.894 / −2.366 |

清单保留上述原生净距计数退步。同一份后续板另一次原生检查得到 499 项，具体条目也有波动，不能推断净距无退步。九对差分均 FAIL，最终仍有 +3V3、Net-(U3-DVDD10_UPS)、/LED0、Net-(LAN1-Pad14) 开路。未晋级，不能将局部实验计入冻结基线或泛化成绩。

```bash
export PYTHONPATH="$PWD"
source scripts/env.sh
python "$d/npth_tandem_controls.py"
r="$t/tandem"
source scripts/env.sh
python "$d/npth_tandem.py" "$base/case5" "$r" > "$t/edits.json"
source scripts/env.sh
python "$d/npth_detour.py" "$base/case5" "$r/tandem/routed.kicad_pcb" "$r/local" .20
for arm in tandem local; do
  source scripts/env.sh
  python "$d/npth_pour.py" "$base/case5" "$r" "$arm" > "$r/$arm-fill.json"
  source scripts/env.sh
  python "$d/npth_tandem_check.py" "$base/case5" "$r" "$arm" > "$t/$arm-check.json"
done
```

### 12 月 14 日 · 折线局部搜索与相邻网络联合绕行

[局部窗口](npth/window-check.json) 延续上一步 local 的保存板。对同网同层同宽、相邻的一至两条线段，按板边、线路、焊盘、钻孔和禁布区构造可达域。限定原路径包围盒外扩 5 mm，复用受约束三角剖分找通路，保留同网接点，跳过差分对。路径允许非 45° 走线。调整 +3V3 和 /LED0 后，扣孔开路网络从 4 降至 2，非金属孔与走线冲突从 5 对降至 2 对。

Net-(LAN1-Pad14) 的尾端位于不可达区域。沿唯一同网续线最多延至六段，保留或加宽原线宽，两个端点都可用时仍不连通。[障碍筛查](npth/barrier.json) 仅作诊断，逐一假设移除七个异网的铜，发现其中两种能恢复可达性。没有将移除网络的方案用于验收。

[联合绕行](npth/joint-trial.json) 在候选障碍上测试 34 种位移，5 种满足局部间距及同网接点，3 种同时能恢复被阻塞线路。按总增量长度取最短，将一条相邻直线向外偏移 0.32 mm。没有变动过孔或差分铜。三阶段均使用同一原始布线，未重跑求解器。

| 相对重铺对照 | 扣孔开路网络 | 短路 | 原生非金属孔与线冲突 | 原生 clearance | In2 地铜变化 mm² |
| --- | --- | --- | --- | --- | --- |
| 对照 | 6 | 0 | 8 | 499 | 0 |
| 局部窗口 | 2 | 0 | 2 | 499 | −9.502 |
| 联合绕行 | 1 | 0 | 0 | 500 | −11.677 |

[联合绕行复测](npth/joint-check.json) 的两个连通性实现均仅检出 Net-(U3-DVDD10_UPS) 的 U3-27 与 C22-1 开路。四孔和 797 条直线最小间距 0.505 mm，端子清点通过。九对差分测量与对照一致且均为 FAIL，F.Cu 地铜另减少 1.894 mm²。未铺铜时原生工程仍有 35 项未连接。原生净距计数增加一项，不能用总数证明或排除退步。

[补充比较](npth/delta.json) 对六个变更网络，在原始未铺铜几何上按层、网络和保留障碍比较最小间距，网络之间按对比较。低于筛查值且变差的组为零。逆向比较能检出 10 组变差，其中非金属孔 7 组。组内最小值可能掩盖新位置问题，未涵盖铺铜及板厂完整规则。局部实验不晋级。

```bash
# 接续上一节，r 为含 control、tandem、local 的临时目录
source scripts/env.sh
python "$d/npth_window_controls.py"
source scripts/env.sh
python "$d/npth_window.py" "$base/case5" "$r" .20 "$r/window"
source scripts/env.sh
python "$d/npth_window.py" "$base/case5" "$r" .20 "$r/extended" --extend
source scripts/env.sh
python "$d/npth_barrier.py" "$base/case5" "$r/extended"
source scripts/env.sh
python "$d/npth_joint.py" "$base/case5" "$r/extended" "$r/joint"
for arm in window joint; do
  source scripts/env.sh
  python "$d/npth_pour.py" "$base/case5" "$r" "$arm" > "$r/$arm-fill.json"
  source scripts/env.sh
  python "$d/npth_tandem_check.py" "$base/case5" "$r" "$arm" > "$t/$arm-check.json"
done
source scripts/env.sh
python "$d/npth_delta.py" "$base/case5" "$r" joint
```

### 12 月 14 日 · 新增铜逐对象核查

对联合绕行的六个变更网络，按网络和铜层分别合并修改前后线段的铜形状，取新增区域逐一检查异网直线、焊盘、过孔、钻孔、禁布区与板边。对照保留的同网过孔按层、孔心、孔径和唯一网名核对，避免把 /LED0 接入自身过孔误判成异网孔铜冲突。合成反例发现过孔铜盘和钻孔都用点表示，已分别按铜间距和孔间距核对。

[新增铜结果](npth/added-joint.json) 最小异网铜间距约 0.225053 mm，按本次铜 0.20、异网钻孔 0.25、非金属孔和板边 0.50 mm 筛查未检出新增违规。[反向恢复](npth/added-control.json) 检出 13 项。四个合成对照覆盖临界值、同一对网络已有更差间距时的另一处冲突、同网与异网过孔。局限包括圆形离散近似、仅覆盖此次直线修改和未铺铜对象，未验证全板规则或原生 DRC 报告完整性。保留原始计数差异。

```bash
source scripts/env.sh
python "$d/npth_copper_controls.py"
source scripts/env.sh
python "$d/npth_new_copper.py" "$base/case5" "$r/control/routed.kicad_pcb" "$r/joint/routed.kicad_pcb"
source scripts/env.sh
python "$d/npth_new_copper.py" "$base/case5" "$r/joint/routed.kicad_pcb" "$r/control/routed.kicad_pcb"
```

### 联合绕孔后的 45° 路径与逐层地铜投影

沿用上文同一份 control、joint 及其铺铜结果，分别从 joint 开始。仅重算新增的非水平、垂直或 45° 直线组，保护差分网络。以端点和旧拐点的四向直线交点建图，按整数纳米筛点，逐边验障，按长度加转弯代价搜索。内部转向最多 45°，未对两端外接走线作全局转角承诺。有限图无路不能推断物理无解。[五组完整证据](npth/grid/) 均保留。

| 取点方式 | 新增非标准方向段 | In2 地铜相对 control 面积变化 mm² | 未铺铜原生 clearance 计数 |
|---|---:|---:|---:|
| 原联合绕孔 joint | 9 | -11.677337 | 500 |
| 仅拐点 bend | 5 | -12.395789 | 499 |
| 半线宽偏移 offset45 | 5 | -12.233659 | 499 |
| 四分之一线宽偏移 quarter45 | 5 | -12.193126 | 499 |
| 每段八等分 split8 | 0 | -10.728382 | 499 |
| 每段十六等分 split16 | 0 | -10.341019 | 500 |

前三级未找到 LAN1-14 通路。split8 引入 0.015149 mm 短段，split16 在接头处有 0.092 mm 左右的共线段。五组从 joint 和 control 分别筛查新增铜均无新增越限，扣孔双算法均剩 U3-27 到 C22-1 开路，零短路，NPTH 最小 0.505 mm。九对差分失败，F.Cu 地铜仍减少 1.894346 mm²。原生报告计数多，无法凭总数判定具体违规消失。几何清单有预期变化，routes 保留 UNKNOWN，整板 FAIL。

stack 文件按同网同层分别测量删去和新增的整段投影，扣除非金属孔外包络，保留端帽。逐一对照相邻层 GND 填充，不跨层拼接。In2 到 B.Cu 介质厚 0.2104 mm，到 In1 为 1.065 mm。LAN1-14 新段在 B.Cu 缺失投影面积从 joint 的 0.219064 增到 split8 的 0.219818 和 split16 的 0.230401 mm²。两版 /LED0 仍有 3.7827 mm 中心线无 B.Cu 地填充覆盖。此指标未扣除重叠保留段，未证明接地连通、实际回流或信号完整性。

在独立临时目录按上文准备 joint 后复跑，目录需无同名新臂。

```bash
source scripts/env.sh
python "$d/npth_grid_controls.py"
source scripts/env.sh
python "$d/npth_octilinear.py" "$base/case5" "$r"
for arm in bend offset45 quarter45 split8 split16; do
  source scripts/env.sh
  python "$d/npth_pour.py" "$base/case5" "$r" "$arm" > "$r/$arm-fill.json"
  source scripts/env.sh
  python "$d/npth_tandem_check.py" "$base/case5" "$r" "$arm" > "$r/$arm-check.json"
  for prior in control joint; do
    source scripts/env.sh
    python "$d/npth_new_copper.py" "$base/case5" "$r/$prior/routed.kicad_pcb" "$r/$arm/routed.kicad_pcb"
  done
done
for arm in joint bend offset45 quarter45 split8 split16; do
  source scripts/env.sh
  python "$d/npth_stack_reference.py" "$r/control/poured-$arm.kicad_pcb" "$r/$arm/poured-$arm.kicad_pcb"
done
```

[短段复核](npth/grid/bends.json) 从 joint 到各臂逐条检查新增直线，延伸同层同网等宽共线邻段，仅沿端点相接的二度直线节点继续，分叉停止。包含保留邻段后，仅 split8 有一段短于线宽，15.149 µm 对 160 µm。五组在所查节点未检出至少 90° 转向。此启发式筛查不解析中途接触、焊盘、圆弧或跨层连接，不作为工艺放行标准。脚本同时运行等宽延伸、宽度改变、直角和 45° 对照。

```bash
source scripts/env.sh
python "$d/npth_bends.py" "$r" bend offset45 quarter45 split8 split16
```

### 相邻引线、孔和电源的联合阻挡

沿用 open_paths 的公开板七支替换问题，未改板。此前 open_feed_release 排除了正在重布的相邻网，本次在同一底图上逐项加入该网的三个新对象。每象限 16、64 段各跑两种中间层，完整对照与原 open_feed 的 reserved、simultaneous 可达区逐字段一致。首次比较遇到元组和 JSON 数组类型差异，现统一序列化后严格比较。

[分组数据](open_feed_ablation64.json) 中 none 仍保留相邻网原有的其他铜。只保留原有铜时，预留信号必经截面后的电源孔心可达面积为 0.281618 mm²，仅加入另一层引线后为 0.156772 mm²。含正面新引线或新过孔的六种组合均为零。未预留信号时八种组合均非零。单独加入引线或孔会留下悬空对象，作用仅为定位阻挡。额外放开成组网络的对照如触及计算窗口边界，面积无板内意义。

[移动孔位](open_feed_boxes64.json) 固定既有障碍和重建的电源目标铜，移去新增信号和相邻网引线，不要求信号远端接通。每个孔只扣除其矩形四角禁区的公共交集。按信号起点至最近孔区边缘之间的必经截面估算电源障碍，同时测试从焊盘外扩半线宽的矩形内任意接触点出发。两个中间层的重复候选框须相同。保留每象限 [16 段对照](open_feed_boxes16.json)。

在完整候选框和焊盘接触放宽组中，两种分辨率下电源可达中心区距其他电源铜至少 0.769 mm，距可选孔心区至少 0.817 mm，均超过本模型的接触距离 0.15 和 0.36 mm。未触及计算边界。截面为离散采样，改变起点会改变采样位置。结论仅涉及当前孔区、线宽、余铜和局部几何近似，未排除其他布线拓扑、调整目标铜或改动布局的方案。下一轮应扩大可移动对象集合，追踪新增待重接端点，避免转移开路。

```bash
for q in 16 64; do
  source scripts/env.sh
  python "$d/open_feed_ablation.py" "$base/case5" "$d" "$q" > "$t/ab$q.json"
  source scripts/env.sh
  python "$d/open_feed_boxes.py" "$base/case5" "$d" "$q" > "$t/edge$q.json"
  cmp "$t/ab$q.json" "$d/open_feed_ablation$q.json"
  cmp "$t/edge$q.json" "$d/open_feed_boxes$q.json"
done
source scripts/env.sh
python "$d/open_feed_box_controls.py"
```

### 移动电源接点到下一分叉

在 open_paths 底图中沿八个方向分别检查首个孔盘障碍，最多移动一个孔盘直径。[孔位边界](open_via_limits64.json) 记录去掉单个障碍后的直线增量，仅供定位。U3-26 孔向负 Y 受电源待重接端点约束，正 Y 和正 X 受保留的顶层电源线约束。沿电源断端继续移除两段等候重连的直线，遇到分叉停止。[接点轨迹](open_via_extension64.json) 保留两步。只延伸一段时，按 0.30 mm 重接线宽，端点禁区与现孔冲突约 0.036 mm。延伸两段后负 Y 移动范围从 0.051 增至 0.276 mm，正 X 从 0.028 增至 0.099 mm。移动范围只计孔盘避障，未计入引线。

[16 段](open_via_spokes16.json) 和 [64 段](open_via_spokes64.json) 各在两种中间层记录八方向 0.01 mm 步进结果。固定信号近端孔，每组 70 个移动点。分别有 26、25 点允许两条表层引线各自到达，差异为方向 (1,-1) 移动 0.02 mm。未要求两条线同时容纳。负 Y 方向所有离散点均切断信号出口。

对剩下的点，仅预留信号必经截面及两孔禁区，放开未接的内层电源段、相邻引线和信号远端走线。电源可达中心区距其他电源铜最小 1.025 mm，距可选孔心区至少 0.839 mm，均无法接回目标。电源检查加入前后逐点表层结果相同。此处使用焊盘中心出发、既定孔径和离散方向，两个中间层共享相同表层条件，不能视为独立板样本。未生成候选板。下一步需要联合移动两个孔，或改变电源接出方向并重验原有支路。

```bash
for q in 16 64; do
  for name in limits extension spokes; do
    source scripts/env.sh
    python "$d/open_via_$name.py" "$base/case5" "$d" "$q" > "$t/$name$q.json"
    cmp "$t/$name$q.json" "$d/open_via_$name$q.json"
  done
done
source scripts/env.sh
python "$d/open_via_controls.py"
```

### 双孔连续区域与相邻网拆分

沿用电源断端延伸到下一分叉的副本。两个信号孔各在原孔心的一个孔盘直径内搜索，用多边形可达区替代八方向采点。分别从两个焊盘中心出发，保留电源起终点，扣除对方孔区的公共禁区和孔间距，再用两条引线的必经截面与两个孔盘共同检查电源出口。未要求两条信号线能同时布通，未验证内层回接、钻孔净距或铺铜。矩形外包、有限截面和圆弧离散均有局限。UNKNOWN 仅表示本筛查无法排除。

[16 段](open_dual16.json) 和 [64 段](open_dual64.json) 每组各有一个孔区组合。电源线可达中心区到其他电源铜至少 1.012 mm，到可选孔心区至少 0.704 mm，超过 0.15 和 0.36 mm 的接触距离。扩大搜索后仍未恢复供电。两个中间层共用表层条件。

[分组释放](open_dual_release64.json) 每次只移除距电源起点四个孔盘直径内一个可移动网络的对象，并记录需接回的全部对象。GND、LED1、V12 均未恢复电源入口。LED0 七段或 GPIO 四段加一个孔使粗筛转为 UNKNOWN。完整对照不包含这些额外删除。

[逐对象细分](open_dual_refine64.json) 按最长边最多二分四层，分别移除上述 12 个对象之一，再比较整组。两档分辨率一致。所有单对象和整组 LED0 都被排除。整组 GPIO 仍有四个 UNKNOWN 子区，另两个子区分别被表层和电源条件排除。索引从零开始，对应同分辨率 release 的 reconnect 数组。未知区域不能视为可布通，尤其 GPIO 的焊盘和保留端还需接回。

合成对照含 0.60 mm 共享窄口反例和 0.70 mm 正例、对方过孔封路、孔距不足和可分离孔位。初始正例把第二个起点放在第一个孔上，正确被拒，移开起点后通过。两档粗筛与分组释放重放逐字节相同。既有电源、孔区、移动对照均通过。

```bash
for q in 16 64; do
  for name in open_dual open_dual_release open_dual_refine; do
    source scripts/env.sh
    python "$d/$name.py" "$base/case5" "$d" "$q" > "$t/$name$q.json"
    cmp "$t/$name$q.json" "$d/$name$q.json"
  done
done
source scripts/env.sh
python "$d/open_dual_controls.py"
```

### 三孔联合筛查与背面回接

沿用四个 UNKNOWN 双孔子区。按 release 文件中的层、线宽和端点恢复 GPIO 的重接义务，要求原分支恰有一孔、两层各一条相连的无分叉链。第三孔须落在从正面焊盘与背面保留端分别可达的公共区域。第一版背面自由区碰到临时计算边界，已拒绝该结果。复跑按有效规格的板框顶点向内缩半线宽限制背面走线，记录规格哈希。该近似仍未包含板边工艺裕量。表层检查每一条线与其余两个孔的公共禁区，并为三条线预留必经截面。

[16 段](open_triple16.json) 与 [64 段](open_triple64.json) 的每个中间层分别得到下表。计数为四个原子区与各 GPIO 候选孔区的组合，半径逐次扩大，不能加总为独立试验。

| GPIO 孔移动半径 mm | 表层或孔距阻断 | 电源出口阻断 | UNKNOWN |
|---|---:|---:|---:|
| 0.42 | 0 | 4 | 0 |
| 0.84 | 4 | 4 | 0 |
| 1.68 | 8 | 4 | 0 |

电源受阻组中，到可选电源孔心区至少 0.705 mm，接触上限为 0.36 mm。新区域与另两孔的空间需求冲突。只排除当前几何近似下的这组重接方式，未证明全板无解。下一轮应改变电源分支拓扑或联合移动更多异网，优先检查从焊盘直接接向替代电源孔的条件，保留全层孔距和电源重接约束。

三孔对照覆盖第三孔单独封路、反向排列、三条平行正例及分叉、断链、双孔异常。两档原双孔入口重放与保存结果逐字节一致，最小半径结果与独立单半径试验相同。未执行生成器全量轮次，未更改默认行为。

```bash
source scripts/env.sh
python "$d/open_triple_controls.py"
for q in 16 64; do
  source scripts/env.sh
  python "$d/open_triple.py" "$base/case5" "$d" "$q" > "$t/triple$q.json"
  cmp "$t/triple$q.json" "$d/open_triple$q.json"
done
```
