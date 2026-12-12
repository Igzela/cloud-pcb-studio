# 双面端子、跨层孔与真实间隙

复核 [#57](https://github.com/Igzela/cloud-pcb-studio/pull/57) 的 7661e9a 和 [#58](https://github.com/Igzela/cloud-pcb-studio/pull/58) 的 9582eb9。实验复用上轮小板的尺寸，底层增加两个独立 SMD 端子，去掉中央填充和中孔。端子之间必须经两个镀孔与顶层铜连接。不改已有生产板或布线路径。

## 原生 DRC 与制板数据

[六组测量](results.json)均使用 KiCad 9.0.2。每板运行两次 DRC，分类计数一致，violations 均为空。未连接项单独统计。独立导出顶、底 Gerber 和分组 Excellon。Gerbonara 重建铜面并集，只在孔环样本被相应铜面覆盖时关联上下层。两端用设计给定的焊盘位置检查，测量使用实际导出铜面、钻径与孔位。每板另删去右侧镀孔，六次均检出缺孔且导出几何不再有端到端路径。

| 顶层表示 | 原生未连接项 | 保存板开路 | CAM 路径 | 对整块基准顶层铜面差 mm² |
|---|---:|---:|---|---:|
| 整块 | 0 | 0 | 有 | 0 |
| 两块共边 | 1 | 0 | 有 | 0 |
| 两块重叠 0.02 mm | 1 | 0 | 有 | 0 |
| 共边加 0.2 mm 宽连接线 | 0 | 0 | 有 | 0 |
| 1 mm 缝隙 | 1 | 1 | 无 | 8 |
| 0.005 mm 缝隙 | 1 | 1 | 无 | 0.04 |

底层对称差均为零。重叠仍有原生未连接项。显式连接线沿两孔中心，完全在已有顶层铜面内。其效果仅在该双面样例验证。不能用连线跨越实际空隙、改变差分路径或豁免原生错误。下一步在带孔洞的多层铜面上先证明连线包含于同网铜面，并独立检查全层 Gerber、钻孔、DRC 和受保护路径。

[兼容前的结果](before-drill-support.json)中，项目的严格读取器拒绝了 FMAT,2 和头部之后的 G90，strict_xnc 为 UNKNOWN。此时 drills 仅是直接读取 Gerbonara 对象的探索性计数。更新后六组严格核对均通过。[另加非镀机械孔](npth_control.json)后，真实分组通过，交换文件为 UNKNOWN，替换成有效但零孔的非镀孔文件为 FAIL。只验证显式十进制公制圆孔，不推广至所有 Excellon 变体。

## 公开基线复核

[七板结果](saved_replay.json)显示两种 LVS 对开短路结论一致。两者都只检出 Case 5 的 Net-(U3-DVDD10_UPS) 开路，未检出短路或过孔压盘。七份钻孔对照均通过。这里只复核已保存板，没有重跑布线或更换基线。

## 复跑

从包含上述两个改动的仓库根目录执行。d 指向本归档绝对路径，scratch 为不存在的工作目录，run 为 20261122T134458373666Z-exact-geometry-and-micro-escape 目录。时间戳会导致新导出的字节摘要变化。

```bash
export PYTHONPATH="$PWD:${PYTHONPATH:-}"
source scripts/env.sh
python "$d/terminals.py" "$scratch"
source scripts/env.sh
python "$d/npth_control.py" "$scratch"
source scripts/env.sh
python "$d/saved_replay.py" "$run"
```

## 四层内层避空对照

[四层样板](inner.py)将端子通路移至 In1。分成四块共边填充，中间保留 2 × 2 mm 避空。每组重读板、运行两次 KiCad DRC、分别导出四层铜图和两份钻孔文件，独立重建镀孔与端子路径。检查对象是导出的名义几何，未检测加工成品。

| 方案 | KiCad 未连接项 | 孤铜警告 | In1 对称差 mm² |
|---|---:|---:|---:|
| 原始分区 | 1 | 2 | 0 |
| 水平直穿 | 0 | 2 | 0.4 |
| 中心线恰在避空边界 | 0 | 1 | 0.2 |
| 手工指定绕行控制 | 0 | 1 | 0 |
| 自动搜索 | 0 | 1 | 0 |

[原始测量](inner.json)中另外三层铜面均未变，各组钻孔都与板一致。原生未连接项归零不足以证明未侵入避空。自动组从重读板提取两个端点及同网铜面，按线宽一半加 0.002 mm 余量收缩填充，使用 0.2 mm 八向网格，检查每条边和最终整条走线。真实断开和仅余 0.15 mm 狭颈时均无法通过 0.2 mm 线宽，未下调线宽。保留孤铜警告，不作为制板通过结论。

```bash
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$d/inner.py" "$new_scratch"
```

## 回到 Case 5 单孔退步

输入使用[上一轮](../20261212-reference-contact/README.md)显式现代填充语义下的原板和第一个单孔副本。此处只研究该副本多出的地网未连接项，不改变活动基线。按新增孔所在分区，在各层寻找同网、同一并集分区但不在同一保存多边形中的最近原有过孔。端点吸附到 0.1 mm 网格且必须留在原孔盘内。按规格推导实际线宽 0.16 mm，限制中心线与保存填充边缘的距离，端点窗口外扩 6 mm。In2 没有符合条件的原有孔，记为 NO_ANCHOR。

[普通搜索](transfer.json)和[最短路径中减少折点](turns.json)分别对三层独立改写，每个副本仅添加该层的线段。在同一八方向网格上，第二种方法按最短距离顺序保留每个入射方向的最小转折次数，回溯得到路径。无多次路由择优。

| 层 | 普通线段数 | 优化后线段数 | 两次长度 mm |
|---|---:|---:|---:|
| F.Cu | 22 | 3 | 5.304163 |
| In1.Cu | 8 | 2 | 5.304163 |
| B.Cu | 8 | 2 | 5.304163 |

六个候选各执行两次原生检查，均从对照的 4 个未连接项降至 3 个，等于加孔之前的数量。未解决原有电源网开路。四层 Gerber 并集相对单孔副本的对称差均小于 1e-12 mm²。原生 DRC 仍报 835 或 836 个错误，未验证全套保护网、重填及制板条件，拒绝生产晋升。

普通组在 84d91a2 执行时严格钻孔检查为 UNKNOWN，原因是存在四个 G85 槽。直槽支持 ed82bea 后，对[普通组](drill_delta.json)和[折点优化组](turns_drill_delta.json)的原始文件重测，再独立导出 route 格式逐项对照。两种导出、各组及其对照的差异清单均相同。各有 138 个镀孔对象和 4 个非镀孔对象。按原五位小数规则，95 个镀孔对象和 2 个非镀孔对象不符，均为 FAIL。以同径同类的最近未匹配对象解释偏移，单坐标最大差为 0.0005 mm。该诊断不放宽原始比对。原冻结的求解器钻孔文件通过，此处失败发生在 KiCad 9 重新导出的副本。

复核时 spec 取冻结 Case 5 的 effective_spec.json，arm 取上次 ablation.py 生成的临时 case5 目录。a、b 为两个不存在的新目录。用当前直槽支持源码重跑普通组时，预期钻孔状态从 UNKNOWN 变为 FAIL。DRC 个别记录与导出文件哈希可能变化。

```bash
export PYTHONPATH="$PWD:${PYTHONPATH:-}"
source scripts/env.sh
python "$d/transfer.py" "$spec" "$arm/source.modern.kicad_pcb" "$arm/one_0.kicad_pcb" "$a"
source scripts/env.sh
python "$d/transfer.py" "$spec" "$arm/source.modern.kicad_pcb" "$arm/one_0.kicad_pcb" "$b" --fewest-turns
source scripts/env.sh
python "$d/drill_delta.py" "$a"
source scripts/env.sh
python "$d/drill_delta.py" "$b"
```

## 同一输入的三种钻孔输出

用最少折点组的 4 个输入（单孔对照、F.Cu、In1.Cu、B.Cu）继续对照。每份都是同一保存板交给不同导出器。原生项目以板高减 Y，KiCad 绝对原点取负 Y。未修改板文件、孔径或验收精度。

| 输出 | 镀孔对象 | 非镀孔对象 | 与输入逐项匹配 |
|---|---:|---:|---|
| 求解器原生 Excellon | 138 | 4 | 4/4 |
| KiCad 9.0.2 默认公制 Excellon，两种槽写法 | 138 | 4 | 0/4 |
| KiCad 六位小数 Gerber X2 钻孔 | 138 | 4 | 4/4 |

[求解器结果](solver_drills.json)对输入文件摘要做同一性检查，只保留钻孔文件。原生导出函数同时写出的无覆铜图稿没有用于测量，脚本只删除本次新建临时目录内的这些图稿。对每份镀孔副本移动一个直槽端点 0.001 mm 后另存重读，均检出缺失和意外钻孔。

[X2 结果](x2_probe.json)读取原生 Gerber 钻孔的层跨度、镀层声明、极性、孔径与坐标，将圆形闪绘和单直线槽映射到与 Excellon 相同的独立核对逻辑。另在内存中移动一个直槽端点 0.001 mm，四次都能定位差异。几何比较逻辑在两个实验中共享，不构成两套独立验证器。该脚本只处理本次本机生成的四层正极性样本，局部格式反例见下节，未知语法和量产工厂兼容性尚未完整验证。不能用其它格式的结果覆盖实际待交付文件的 FAIL。

```bash
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$d/solver_drills.py" "$spec" "$b" "$new_drill_dir"
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$d/x2_probe.py" "$b" "$new_x2_dir"
```

两个目标目录均须是尚不存在的临时路径。这里的 b 为前文等长最少折点组。

## X2 原始字节负对照

[变异结果](x2_controls.json)对上述 4 份 X2 镀孔文件分别单独改变层跨度、镀层属性、文件极性、图像极性、单位、终止符或重复文件角色，共 28 份均为 UNKNOWN。另将各文件首个槽端点 X 移动 1000 个最小单位即 0.001 mm，4 份都为 FAIL。对应 4 份原始输入全部 MATCH。新增这些局部检查后，再次生成原始数据，几何报告与前次完全相同。这是针对 KiCad 9 四层输出的诊断，不声称覆盖 Gerber X2 全语法或替代严格生产解析器。

```bash
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$d/x2_controls.py" "$b" "$new_x2_dir" "$new_mutation_dir"
```

## 六位钻孔网格与实际刀具

在原诊断 6cfc74b 上，首孔 X 增加 1 nm、D10 直径由 0.200000 改为 0.200001 mm、混合孔误标 Drill、首孔前插入光圈缩放 LS2 均仍得到 MATCH。前两项源于复用五位 XNC 网格，后两项分别是文件角色只比前缀和 Gerbonara 忽略未实现指令。实验限定 KiCad 9 明确指令子集。从原始指令按 D 码跟踪直径、用途和每个落点，与 Gerbonara 逐项互证。再按保存板的孔径、起止点、孔用途和镀层组成多重集，端点无序，整数单位为 nm。仍要求原有验收也通过。网格分辨率不代表制造精度。

上节命令现运行扩展后的[对照](x2_controls.json)。4 个原始输入各有 22 份变异，合计 28 FAIL、56 UNKNOWN、4 个仅反转直槽方向的 MATCH。新增的[差异记录](x2_probe.json)按镀层布尔值、用途、直径、两端坐标排列。原始指令子集外的操作、非通孔及其他文件格式均不能据此认定制板通过。

## 声明层跨度与板层表

用上文 inner.py 的五组四层合成样板导出件，分别只改 PTH、只改空 NPTH、同时改两者的 FileFunction 终层 4 为 2。生产文件验收在 [2bf5515](span-before.json) 放行全部 15 份，改为 [c458532](span-after.json) 后全部 UNKNOWN，原始 5 份仍 PASS。两次使用同一批文件，可核对摘要。脚本在两个源码版本分别运行。

另从 terminals.py 和 inner.py 输出重新导出六位 X2。[11 组结果](x2_stack.json)包括 6 块双层、5 块四层。各组正常空 NPTH 与非空 PTH 均匹配，22 份跨度冲突 UNKNOWN，11 份删孔 FAIL。空 NPTH 只有明确角色、无孔径和无操作时才接受，并须与板上预期数量一致。X2 仍限独立研究，不回填生产结果。

```bash
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$d/span_controls.py" "$inner" "$new_span_dir"
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$d/x2_stack.py" "$scratch" "$inner" "$new_stack_dir"
```

## 原生读入时的网络归属变化

在 inner.py 输出的独立副本中，增加一条横穿旧绕行路径的异网线。分别使用[无端子](ownership1.json)和[两端固定通孔焊盘](ownership2.json)两组，合计 18 份合成样板。每份由系统 pcbnew 9.0.2 读入、构建连接、重新填充并另存，运行两次原生 DRC，导出四层铜和两份钻孔。两次错误与警告分类计数相同，所有钻孔与重新保存的板一致。输入与另存件按走线层、宽度和无向端点，过孔位置、大小、钻径和层对，加上网名和重数独立核对。此脚本仅处理样板中的直线与过孔。

- 无端子时，旧自动路径和手工绕行均使 guard 线变为 GND，DRC 未报错，In1 铜图与有相同障碍的无绕行对照相差 1.33310293 mm²。即使导出铜面连通也必须拒绝。
- 固定焊盘后，同两条路径分别有 20 和 5 个 GND 对象改归 guard，各出现 1 项开路、2 个悬空过孔和 1 个孤铜警告。独立铜图也失去端到端路径。两组[逐阶段计数](stages1.json)显示归属改变在 LoadBoard 返回时就已发生，后续 BuildConnectivity 和 Fill 的计数相同。不能把原因归给重填函数。
- 按无绕行对照重新填充的 GND 铜面重算路径，绕行改走另一侧。两组均无归属变化，端子连通，四层对称差在 8 位小数下均为零。无端子组仍有悬空线警告，带焊盘组无警告。直穿避空对照没有改网，但仍增加 0.4 mm² 铜。检查须同时覆盖归属和铜面。
- 无绕行对照本已连通。实际应用应先重填并复测，再决定是否需要新增走线。未将此策略用于生产布线。

以下使用上文 inner.py 产物，两个全新输出目录分别命名为 refill-d1 和 refill-d2。系统 Python 提供 pcbnew，项目 Python 提供分析依赖。

```bash
for mode in prepare anchored; do
  z="$scratch_root/refill-d1"
  if [ "$mode" = anchored ]; then z="$scratch_root/refill-d2"; fi
  source scripts/env.sh
  PYTHONPATH="$PWD" python "$d/refill_test.py" "$mode" "$inner" "$z"
  source scripts/env.sh
  /usr/bin/python3 "$d/refill_native.py" "$z"/*
  source scripts/env.sh
  PYTHONPATH="$PWD" python "$d/refill_test.py" reroute "$inner" "$z"
  source scripts/env.sh
  /usr/bin/python3 "$d/refill_native.py" "$z/replanned-guard"
  source scripts/env.sh
  PYTHONPATH="$PWD" python "$d/refill_test.py" check "$inner" "$z" > "$z.json"
  source scripts/env.sh
  python "$d/refill_nets.py" "$z" "$z.json" > "$z-ownership.json"
done
source scripts/env.sh
/usr/bin/python3 "$d/refill_stages.py" "$scratch_root"/refill-d{1,2}
```
