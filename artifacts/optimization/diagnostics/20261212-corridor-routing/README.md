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
