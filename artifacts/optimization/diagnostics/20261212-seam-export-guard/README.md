# 参考铜共边合并的原生导出回退实验

[上一批试验](../20261212-reference-seam-batch/README.md)在七块公开板上保留了保存面的并集，但 7 层原生铜图绘制指令改变。本次沿用同一批冻结板和导出，先按原始 SHA-256 核对 56 份 Gerber，并比对原件经旧格式兼容处理后的板文件。KiUtils 单纯读写 7 块板再导出，28 层均复现原件指令。由此可排除单纯读写为本批差异的充分原因。9 个删点距接缝端点约 0.1 mm，与旧格式转换时外扩半个最小铜宽的解释相符，尚未确认 KiCad 内部成因。

| 公开板 | 全部候选 | 撤回差异层后 | 分组复验后 | 含最终复验的导出次数 |
|---|---:|---:|---:|---:|
| 1 | 55 | 55 | 55 | 2 |
| 2 | 80 | 41 | 77 | 25 |
| 3 | 51 | 51 | 51 | 2 |
| 4 | 147 | 120 | 145 | 19 |
| 5 | 37 | 11 | 35 | 20 |
| 10 | 50 | 15 | 48 | 22 |
| 11 | 43 | 30 | 42 | 11 |
| 合计 | 463 | 323 | 453 | 101 |

同一策略应用于全部板。按层名顺序处理差异层，层内沿用原筛查的区顺序和共边长度降序。将该层候选加回已保留集合，始终从原件重建并导出四层。任一层不一致就二分本次新增集合，先左后右，单项仍有差异则撤回。结果与处理顺序有关，未求最大集合。每一次选择、失败层和四层摘要均存于 [results](results) 下的 report.json，索引从零开始。未重新布线。

最终另存重读，逐区逐层验证被改动的平面并集相等，未动分片保持原样。28 层最终指令逐字节哈希均与原件一致。只规范化两处日期时间，保留工具版本。检查文件清单、单位、精度与结束标志。5 组测试覆盖日期变化、1 nm 移点、工具版本、坏头或截断、增减文件。

KiCad 9.0.2+dfsg-1 对旧填充策略提示尽力转换。统一移除旧式 fill yes 下的 mode solid，仅对临时副本操作。自接触环的独立 CAM 几何仍为 UNKNOWN，Case 11 区 1 顶层无效保存面跳过合并。指令等价不能证明原件无错误。未修改生成器、活动基线或密封集。

## 复跑

在仓库根目录使用 KiUtils 1.4.8、Shapely 2.2.0 及上述 KiCad。保留同级上一批脚本。control.py 用于有当时原始导出的情况，时间变化会改变原始哈希。新环境用 replay.py 核对冻结输入及规范化摘要，再逐步重建试验并核对完整记录。

```bash
d=$PWD/artifacts/optimization/diagnostics/20261212-seam-export-guard
run=$PWD/artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape
out=$(mktemp -d)
source scripts/env.sh
python "$d/replay.py" "$run" "$out"
source scripts/env.sh
python "$d/check_guard.py" "$out/case1/copy"
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$d/electrical.py" "$run" "$out"
```

## 独立复核

使用主线 578f08a 对 14 份板文件调用 audit_general_board，逐板对比 electrical.json 中三项原始结果。七对完全相同，Case 5 仍有 C22-1 与 U3-27 之间的一处开路，其余六板无开路。无短路或过孔压焊盘报告。这里只检查板上连通性和过孔，未传入机械与射频要求，不能引用综合通过字段。Case 5 读写对照板执行 KiCad drc --format json --severity-all 达 120 秒后超时（124），未生成报告，没有执行候选 DRC，孤铜告警收益未测。

## 索引优化回归

[PR #48](https://github.com/Igzela/cloud-pcb-studio/pull/48) 在主线 87234e7 为铜层 SMD 焊盘建立空间索引，精确交叠面积和热焊盘判断沿用原阈值。对比 578f08a 归档的 14 份结果，逐项匹配开路、短路、过孔压焊盘，包括 Case 5 的已知开路。Case 5 原件单次 audit_general_board 实测由 3.636 秒降至 0.584 秒，计时不含读取文件，未做多次性能统计。全套本地 435 项通过，耗时 268.63 秒（并行运行两项 KiCad DRC）。[PR CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/48931489746) 434 项通过、1 项跳过，耗时 89.21 秒。

electrical.py 每次重算并与本目录冻结记录对比。分组记录不全、板哈希改变或双方结果一致但偏离冻结值均中止。使用上文环境运行两组额外反例。

```bash
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$d/check_electrical.py"
```
