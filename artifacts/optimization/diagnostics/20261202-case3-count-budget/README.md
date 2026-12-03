# Case 3 固定候选数对照

从完整七板轮次的密集区归档读取同一份 DSN，对照关闭优化和仅运行一遍、最多 96 个候选。两种配置均使用板内计数和两个路由线程，分别在默认 CPU 亲和性与 CPU 0 亲和性执行。FastRoute 与输入的 SHA-256 从冻结证据核验。引擎上限 145 秒，调用进程上限 160 秒。四次实际退出码均为零，均未触及时限。

| 配置 | 默认与单核的 SES | 原始线长 mm | 未布通 | 原生间距违规 |
| --- | --- | ---: | ---: | ---: |
| 关闭优化 | 逐字节相同 | 1122.4520 | 0 | 0 |
| 一遍、96 个候选 | 逐字节相同 | 1111.1508 | 0 | 0 |

两次有界优化均完成了 96 个候选。用同一块未布线板回写保存板并重新导出制造文件。存档 SES 的正向对照复现 1131.289 mm 线长与四层覆盖几何。96 候选板线长 1111.152 mm，比活动基线短 12.334 mm。独立重读得到零开短路及零焊盘内非热过孔。最低线宽、铜盘与钻孔检查全部通过，原有装配尺寸缺项仍在。删去一个双端网络的走线后，独立 LVS 检出了该网络的开路。

96 候选板相对活动基线的参考地铜净变化为 F.Cu +5.803706 mm²、In1.Cu −0.683815 mm²、In2.Cu +0.045216 mm²、B.Cu +0.520435 mm²。关闭优化的保存板在 B.Cu、In1.Cu、In2.Cu 均有面积退步。96 候选板仍是固定输入实验样板，留待分层覆铜改善与完整七板验证。[保存板独立测量](saved-board-comparison.json) · [板和制造文件归档](saved-boards.tar.gz)

从仓库根目录执行。第三个参数须为父目录已存在的新输出路径。

```bash
d=artifacts/optimization/diagnostics/20261202-case3-count-budget
bash "$d/route-control.sh" bounded-items default .run/case3-bounded-default
bash "$d/route-control.sh" bounded-items one-cpu .run/case3-bounded-one-cpu
```

从包内已经保存的原始 SES 重放保存板复查：

```bash
source scripts/env.sh
run=artifacts/optimization/runs/20261202T171538050000Z-primary-micro-budget-full
baseline=artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape/case3
PYTHONPATH="$PWD" python "$d/replay-board.py" "$run" "$baseline" "$d" .run/case3-saved-replay-new
```
