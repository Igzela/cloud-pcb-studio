# 覆铜接触筛查和重分区对照

使用 [PR #56](https://github.com/Igzela/cloud-pcb-studio/pull/56) 的 d6f04ed。仅复核导出板，不生成新的主线布线结果。KiCad 9.0.2 在同一目录用独立板文件执行警告级 DRC，不加载项目规则。所有坐标和距离单位为 mm。

## 七块公开板

[自比较](self-contact.json)逐层验证两边接触筛查一致，没有整区增删、分裂或合并。28 层中 27 层可测。Case 11 顶层保存多边形 20 在 (7.3837, 54.4087) 自交，保持 UNKNOWN。首次全可测断言因此失败，重放脚本保留未知原因，只对可测层核对自身一致性。

| Case | In1 无接触区 | In2 无接触区 |
|---|---:|---:|
| 1 | 0 | 7 |
| 2 | 0 | 10 |
| 3 | 0 | 17 |
| 4 | 24 | 40 |
| 5 | 0 | 20 |
| 10 | 0 | 23 |
| 11 | 0 | 13 |

可测外层均无命中。154 个内层区域在已有保存板上就缺少直接同网接触，不能算本次新增。筛查在合并共边填充后测量与其他同层填充及同网焊盘、过孔、走线的距离，包含形状误差和 0.001 mm 余量。邻近不证明电气连通。该结果不能替代制造铜图和实际回流验证。

## Case 5 原始臂

接续[短预算保存板](../20261212-corridor-routing/README.md)。[对照脚本](partition.py)按各顶层填充外包框的 x 中点切分，重读后核对并集。新增、移除面积均在报告六位小数下为零。[逐层警告与测量](partition.json)如下。

| 输入 | F.Cu 地铜多边形 | 并集分区 | KiCad isolated_copper | 无接触区 |
|---|---:|---:|---:|---:|
| 保存板 | 44 | 6 | 18 | 0 |
| 仅切分 | 122 | 6 | 75 | 0 |
| [普通搜索](probe-check.json) | 50 | 10 | 22 | 0 |
| [加权搜索](split-check.json) | 50 | 10 | 22 | 1 |

加权路径新增的 0.878615181 mm² 孤铜来自旧区域分裂，与整块新增区分开计量。原生警告数会受填充多边形划分影响。保留原生警告，不能用警告总数推断独立孤铜块数。两种路径仍拒绝。

## 重放

在 d6f04ed 源码树根目录运行。w 为本目录绝对路径，run 为冻结的 20261122T134458373666Z-exact-geometry-and-micro-escape 目录。saved 指向按前文恢复的临时工作目录，须先生成普通、加权两份副本。切分脚本只写临时目录。

```bash
export PYTHONPATH="$PWD:${PYTHONPATH:-}"
source scripts/env.sh
python "$w/self-contact.py" "$run"
source scripts/env.sh
python "$w/partition.py" "$saved/case5/source"
source scripts/env.sh
python -m scripts.compare_reference_pours "$saved/case5/source/result.kicad_pcb" "$saved/case5/source/weighted.kicad_pcb" --net GND --layer F.Cu
```

## 差分线下方的无接触铜

[逐线位置和长度](coverage.json)沿用[前次投影](../20261212-corridor-routing/projection.py)，仅测端到端证据明确、没有端子捷径的外层中心线。顶层对应 In1，底层对应 In2，填充向内收缩 0.1 mm。对 32 条线中的 18 条获得有效长度，14 条保持 UNKNOWN。按边界和面积唯一匹配无接触区，既直接量交集，也从填充并集中剔除后重测未覆盖长度。两种计算对每条可测线相差不足 0.000001 mm。

| Case 5 网络 | 原未覆盖 mm | 增量 mm | 排除无接触铜后未覆盖 mm |
|---|---:|---:|---:|
| /U2_P | 3.208549 | 0.968723 | 4.177272 |
| /U2_N | 10.690416 | 0.535724 | 11.226141 |
| /U3TX_N | 10.970799 | 3.047708 | 14.018507 |

其余 15 条可测线增量为零。保留的铜可能经由悬空走线或未接地过孔形成局部连接，不能把剩余投影长度作为可靠回流长度。该对照只测保存几何，不改变布线和晋升规则。

```bash
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$w/coverage.py" "$run"
```
