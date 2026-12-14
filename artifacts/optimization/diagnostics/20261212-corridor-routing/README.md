# 预留短双端网的原生单轮对照

接续[仅导入诊断](../20261212-blind-corridors/README.md)，使用同一批有候选的公开板，按已归档 DSN 摘要重建原件与固定线输入。只改变是否预留该线。FastRoute 0.1.14，基于活动基线逐板读取差分对及禁止缩颈的类别。每臂一个起点、一个自动布线线程、一轮自动布线、关闭优化器、count 模式，保留程序的阶段时间限制和外部 150 秒超时。所有类别参与。每臂只执行一次，六次退出码均为零。

按主线 eee7e01 的构板规则恢复禁布区、供电岛与四层覆铜。固定臂合并前先在原底板放回预留线。另存重读后独立检查端子、短路、开路、过孔压盘、差分与参考铜。保护线核对采用 [PR #52](https://github.com/Igzela/cloud-pcb-studio/pull/52) 的局部覆盖次数检查。固定臂的 SES 均未重复输出目标网，保存板目标线全部保留。六份端子清单匹配，独立短路和过孔压盘均为零。两臂目标网在三个案例中都已连接，不能声称是预留解决了活动基线开路。

| 公开板 | 原生未连接 | 独立开路网 | 新开路网 | 恢复网 | 间距违规 | In2 参考铜变化 mm² |
|---|---|---|---|---|---|---|
| 1 | 5 → 5 | 5 → 5 | 2 | 2 | 0 → 0 | −66.724465 |
| 4 | 10 → 15 | 9 → 14 | 9 | 4 | 2 → 2 | +7.216129 |
| 5 | 18 → 17 | 14 → 12 | 4 | 6 | 0 → 0 | −51.241779 |

拒绝统一启用。Case 5 的 /U3SRX 两线均新增开路，差分从 PASS 变 UNKNOWN。/U2 从 FAIL 变 PASS，/U3TX 从 UNKNOWN 变 PASS。参考铜数字是保存面并集面积的净变化，不能替代局部回流测量。该对照采用短预算，未运行生产优化和完整七板轮次，不更新活动基线。

[逐网变化](delta.json) · [逐网退步复核](regressions.json) · [保护线反例](overlap.json) · [原生报告、SES、参数、日志和保存板测量](native.tar.gz) · [归档清单](checksums.json)

[PR #53](https://github.com/Igzela/cloud-pcb-studio/pull/53) 的复核只使用本次真实开路分量记录，在三个案例分别识别 2、9、6 个退步。Case 5 除四个新开路外，另有两个已断开的网络分裂加重。任何一项都足以阻止晋升。此检查不评估同一网分量数相同但端子分组改变的情形。

## 复核

从合入上述两项改进的仓库根目录执行。w 指向本归档绝对目录。可直接用归档复核，不必重新布线。

```bash
export PYTHONPATH="$PWD:${PYTHONPATH:-}"
saved=$(mktemp -d)
tar xzf "$w/native.tar.gz" -C "$saved"
source scripts/env.sh
python "$w/check_archive.py" "$saved" > "$saved/checksums.json"
cmp "$w/checksums.json" "$saved/checksums.json"
source scripts/env.sh
python "$w/delta.py" "$saved"
source scripts/env.sh
python "$w/replay_guard.py" "$saved"
```

需要从头执行时，run 为冻结活动基线目录，out 必须是不存在的新目录。原生 CLI 文件摘要见 tool.sha256。重跑时间和部分原生执行细节可能变化，不据此筛选结果。

```bash
bash "$w/route.sh" "$run" "$out" "$PWD/bin/fastroute"
source scripts/env.sh
python "$w/analyze.py" "$run" "$out"
source scripts/env.sh
python "$w/overlap.py" "$run"/case{1,2,3,4,5,10,11}
```

## 参考铜沿线投影

[逐线结果](projection.json)仅针对有唯一可测端到端路径、未发现端子捷径的外层差分走线。将 F.Cu / B.Cu 中心线投影至内缩 0.10 mm 的 In1.Cu / In2.Cu 保存地铜，并计入换层附近的走线。这里只量未覆盖长度，不能用作阻抗、回流质量或制造合格判据。Case 1 没有两臂均可测的线。Case 4 两条 USB 线在两臂的未覆盖长度均为零。Case 5 共七条线能成对测量，四条缩短、三条增长。其中 /M3_P 从 6.043 增至 6.899 mm，/U2D_N 从 2.311 增至 2.708 mm，/U2_N 从 7.343 增至 7.460 mm。其余不可比，保留 UNKNOWN。

从原生结果恢复保存板再测，无需重跑 FastRoute。先按上文解包并校验压缩包，以下步骤在独立临时目录进行，分析脚本会重写临时副本中的 audit.json。

```bash
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$w/analyze.py" "$run" "$saved"
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$w/projection.py" "$run" "$saved"
```

## 焊盘分组与单层可达性

在主线 1eb1927 上运行上述 replay_guard.py 得到[分组复核](regressions-with-groups.json)。Case 1、4、5 分别发现 2、10、6 个退步。新增的 Case 4 /ESP_EN 前后均为两组，原来与 SW2-2 相连的 U1-3 变成孤点。保留旧报告供对照。

[短路径筛查](local-saved.json)覆盖六份已保存板的 59 个开路网次。排除 13 个保护网次，10 个有长度不超过 6 mm 的同层焊盘对供采样，均未找到满足间距的直线或有限折线。其余 36 个未测试。该步骤只筛选几何，不验证端子负载能力。

[可达性](reach.json)进一步按线宽、层、钻孔和焊盘唯一性过滤，取消长度限制。分别取原生报告中可定位的最短端点对及不同连通组间最近的焊盘对，每种方法定位 44 个网次。各有 39 对分区、5 对端点受阻。仅在内存中忽略地网填充后，两种方法各有 22 对处于同一区域、17 对分区、5 对受阻。余下两个空记录未知。圆弧缓冲近似和过孔端点按坐标匹配只用于筛查。同一区域不保证存在符合转角与间距要求的实际走线。

在上文 analyze.py 恢复的临时目录运行。reachability.py 逐板输出 reach.json，归档按 case/arm 汇总。
```bash
source scripts/env.sh
python "$w/local_screen.py" "$run" "$saved" 2>"$saved/local-saved.json"
source scripts/env.sh
python "$w/reachability.py" "$run" "$saved"
```

## 局部退让与 KiCad 反证

使用主线 1eb1927 和 [PR #55](https://github.com/Igzela/cloud-pcb-studio/pull/55) 的间距修复（46e069c）。每份保存板只选一个端点对，按忽略地铜后同区的最近焊盘弦长、网名排序。保持原有线和孔，先试直线与简单折线，未命中时在端点包围框外扩 5 mm 内试 0.1 mm 八向 A*。搜索失败仅表示当前采样未找到路径。最终对完整障碍集再检查。仅临时修改目标层保存的地铜填充多边形，未改变区轮廓，重新填充可能改变结果。未做完整制板验收。

[反例](control.json)按网类与 0.20 mm 下限再加 0.005 mm 裁剪地铜。旧检查接受了全部三条线。KiCad 9.0.2 独立发现地铜区要求 0.220 mm，实际约 0.205 mm。[逐项 DRC 差异](drc.json)按错误描述、对象描述及位置保留重数，忽略不稳定的 UUID。独立文件无项目规则文件，仅比较同设置前后差异。未连项的提示端点可能随重新加载变化，须结合焊盘分组复核。

[按区域间距裁剪](probes.json)后，三条线均通过修复后的间距筛查，控制组全部被拒绝。三板端子检查通过、保护线保留、差分证据不变、无新增 LVS 短路或已连焊盘拆分。各板已有的 KiCad 错误全部保留。

| 板与输入 | KiCad 原错误数 | 对照新增 | 修正新增 | 未连项变化 | 局部地铜减少 mm² |
|---|---:|---:|---:|---:|---:|
| 4 原始 | 476 | 1 | 0 | 11 → 10 | 0.228792 |
| 4 固定 | 452 | 1 | 0 | 18 → 17 | 0.228792 |
| 5 原始 | 720 | 18 | 0 | 20 → 19 | 6.848979 |

Case 4 两臂的 2.54 mm 直线都只将目标网从三组降至两组，仍缺 D3，地铜区域数未变。Case 5 原始臂的 16.261 mm 路径使独立开路网从 14 降到 13，但地铜从 6 块分裂成 10 块，拒绝。Case 1 两臂和 Case 5 固定臂未找到路径。上述六份来自短预算诊断，对活动基线布通率没有结论。

[地铜加权对照](weighted.json)在网格点按是否进入地铜外扩半线宽加 0、0.15、0.30 mm 的三个区域逐项增加步长代价。保持同样的端点、搜索窗口、网格和裁剪规则。Case 5 原始臂地铜损失降到 6.798089 mm²，仍分成 10 块。[KiCad 复核](drc-weighted.json)未新增违规，仍拒绝。另五个输入结果不变。下一步直接约束局部地铜连通性，避免将损失面积当作分裂的替代指标。

在带有 PR #55 修复的主线工作树中使用上文的临时目录与已生成的 reach.json。诊断脚本保留在研究分支，w 指向该分支归档的绝对路径。下列操作只写临时目录，不执行原生重布线。

```bash
export PYTHONPATH="$PWD:${PYTHONPATH:-}"
source scripts/env.sh
python "$w/local_probe.py" "$run" "$saved" --control > "$saved/control.json"
source scripts/env.sh
python "$w/local_probe.py" "$run" "$saved" > "$saved/probes.json"
source scripts/env.sh
python "$w/local_probe.py" "$run" "$saved" --weighted > "$saved/weighted.json"
source scripts/env.sh
python "$w/drc_delta.py" "$saved" "$saved/probes.json" > "$saved/drc.json"
source scripts/env.sh
python "$w/drc_delta.py" "$saved" "$saved/weighted.json" weighted > "$saved/drc-weighted.json"
```

## 分裂后的过孔与孤铜

[分区复核](stitches.json)先在保存板测量各区域与相邻内层最大地铜区的共同贯通孔。只有两层都完全覆盖采样铜环才记录坐标。另移除内存副本的填充，单独测量到同层地网焊盘、过孔和走线的距离，计入几何余量。接近到 0.001 mm 内仅表示可能接触。两种方案都将同一块地铜切成五块，按面积降序分别找到 4、14、2、0、0 个直接贯通孔。缺少直接贯通孔的区域仍可能通过走线或焊盘互连。

加权方案最小块 0.878615 mm² 距其他同层地铜填充 0.499550 mm，距最近地网对象至少 0.657689 mm，在保存板中孤立。未加权方案的两块小区各有三个可能接触对象，尚未证明其接地。不能把端子 LVS 未退步视为所有地铜都接地。该测量仅限此次只减铜的局部实验，未验证成品。

```bash
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$w/stitch_probe.py" "$saved"
```
