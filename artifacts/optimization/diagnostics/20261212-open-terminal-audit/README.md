# 从开路定位到防止端子丢失

使用公开活动基线的七份 routed.kicad_pcb 与 effective_spec.json。源码分别见 [PR #49](https://github.com/Igzela/cloud-pcb-studio/pull/49) 和 [PR #50](https://github.com/Igzela/cloud-pcb-studio/pull/50)。未启动优化轮次，未修改冻结板或生成策略。

## 端子与开路

[逐板明细](results.json)记录源板和输入摘要、原始检查及变异副本。逐板核对上一轮冻结的开路、短路、过孔压焊盘记录，原件全部一致。输入声明的 1903 个接网焊盘逐项匹配。使用多重集保留同一位号、引脚号和网络的重复次数。每板取首个开路网，否则取首个声明网，从其首个端子移除网络标记并另存重读。七个副本的几何开路列表全部为空，Case 5 从一个开路变为零。新端子检查全部检出所缺的一个端子，拒绝晋升。它在优化复核时根据输入网表和板文件独立计算。单独执行仅看板几何的 LVS 仍无法证明没有丢失端子。端子身份一致也无法证明尺寸、放置和连接正确。

Case 5 顶层 C22-1 和 U3-27 的最近铜边距离 2.953596 mm。零宽探针碰到 +3V3、/U2_P、/V12、GND 和 Net-(U3-VDD5)。[五条临时探路](planar.json)从焊盘中心出发，分别使用直连、两种正交顺序和两种斜线顺序，宽度 0.10 mm。保留已保存覆铜，另存重读后五个副本均为零开路、五个异网短路。全部拒绝。

## 顶层空间筛查

[分组结果](free-space.json)采用矩形板框、实际焊盘、线段和过孔的名义几何，将障碍向外扩张半线宽与假设间距之和，再比较两个焊盘中心是否位于同一个自由区域。零间距只作为对照。移除覆铜后，逐网虚拟移除该网全部顶层走线与触及顶层的过孔，始终保留焊盘。这是乐观的空间筛查，忽略板边内缩和被移走网络的恢复成本，圆形用多边形近似。SAME_REGION 不保证可布线，SEPARATED 也不能排除其他层、其他出发点或改变布局后的方案。

仅保留异网焊盘时三个间距都在同一区域。使用全部保存铜时三个间距都隔开。忽略覆铜时只有零间距对照连通。0.10 和 0.20 mm 两档分别穷举 40 个单网和 780 个双网组合。40 个单网均不能打通。0.10 mm 仅同时移除 +3V3 和 /V12 时同区，0.20 mm 无一个双网组合可连通。此结果不构成放宽间距的依据。下一轮转向包含两条被移走网络恢复代价的跨层通道筛查，保留差分与回流验证。

## 复跑

在含两项改进的主线仓库根目录执行。将 d 指向本归档的绝对路径。电气回放还需同级 20261212-seam-export-guard 下的冻结报告。以下命令只将结果送到标准输出。

```bash
run=$PWD/artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape
export PYTHONPATH="$PWD:${PYTHONPATH:-}"
source scripts/env.sh
python "$d/replay.py" "$run"
source scripts/env.sh
python "$d/check_space.py"
source scripts/env.sh
python "$d/planar.py" "$run/case5/routed.kicad_pcb"
source scripts/env.sh
python "$d/free_space.py" "$run/case5/routed.kicad_pcb"
```

## 复核与间距敏感性

[完整优化复核](metrics.json)使用主线 46004cc、归档输入和板文件，启用钻孔核查。七板均无证据读取或一致性错误，端子核对均通过，综合硬门全部未通过。七板都有机械包络问题，Case 2 另有射频门未通过，Case 5 另有板边铜距、未布通和独立开路门未通过。无证据错误不代表工程合格。

[敏感性复核](sensitivity.json)从上一步自动提取全部 0.10 mm 下同区的双网组合，仍忽略覆铜。仅移除过孔时，所有 8 档间距均隔开。仅移除两网顶层走线与同时移除两网走线及过孔的结果一致，100、105、110 µm 同区，120、125、150、175、200 µm 隔开。这只是离散采样，不声称精确临界间距。下一步保留严格间距，优先评估跨层逃线并约束参考铜损失，不继续依赖这一狭窄平面通道。

```bash
source scripts/env.sh
python "$d/metrics.py" "$run"
source scripts/env.sh
python "$d/sensitivity.py" "$run/case5/routed.kicad_pcb"
```

## 与既有闭合实验比较

[既有生成样板的逐网对照](closed.json)取自前次局部退让归档中的 local.kicad_pcb。两端焊盘中心完全相同，闭合样板上本网络只用了三段 0.16 mm 顶层线，无过孔。按网比较线段的两端、层、宽度及过孔的位置、层、盘径和孔径，忽略标识与线段方向，有 41 个网的图元多重集不同。这包含可能的分段变化，不能据此认定全部需要重布。没有将样板坐标用于任何候选生成。

后续应同时验证两条路线。第一条从盲输入独立识别逃线空间紧张的短双端网，提前预留顶层通道，再测其他网络的退步。第二条在保留当前大部分布线时评估跨层代价。闭合实验说明早期分配通道值得验证，尚不能断定布线顺序是唯一原因。

```bash
source scripts/env.sh
python "$d/compare_closed.py" "$run/case5/routed.kicad_pcb"
```
