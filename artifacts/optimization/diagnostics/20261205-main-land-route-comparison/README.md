# 内层铜盘导出对布线选择的 Case 5 实测

原生覆铜主线 `0a05ff96b652adcfae841bf46866ed184bd8a090` 和内层铜盘试验导出 `df2d824dc8b64f7afe0760448aa1fe3d54bcbede` 对同一公开 Case 5 输入运行 `--dense-escape-repair`。沿用本轮冻结工具，按顺序运行，对单板分别设置 900 秒上限。此轮用于判断旧、新导出参与候选比较后的影响。真实求解的排名、超时、最终板和独立复核是该结论的依据。

按 `input-digests.txt` 核对两个 worktree 的路由器及 `benchmark_case/blind_spec_case5.json`。把 Case 5 复制为输出根目录的 `case5.json`。每份 worktree 先准备项目的依赖和 `bin` 工具，运行 `bash run-leg.sh <worktree> <control 或 plated-lands> <精确提交> <绝对输出根目录>`。脚本复查源码、工具链及输入前后哈希，保存独立审计和实际浏览器检查。工作树与工具链须能运行项目既有入口。

主线对照已恢复复审。原父进程退出码不可回收，求解器最终标准输出的项目名及审计与落盘报告完全一致。恢复在副本完成，原输出不改动。重新读取保存板确认两处 LVS 开路，分别是 `/M3_N` 与 `/LED0`，零短路。Chromium 的板层、阻焊交互和 52 个器件均验证通过。两棵冻结工作树经重建和哈希复核，试验导出一侧完成了第一次求解。[对照代码](https://github.com/Igzela/cloud-pcb-studio/tree/0a05ff96b652adcfae841bf46866ed184bd8a090) · [试验导出](https://github.com/Igzela/cloud-pcb-studio/tree/work/pcb-main-land-export-experiment)

另一份同板导出对照已经确认旧投影 LVS 把内层信号铜盘算作 GND，产生 99 个虚假孤岛。试验修正从保存板只读取属于 GND 的覆铜，保留实际供电网的开路报告。[诊断修正](https://github.com/Igzela/cloud-pcb-studio/tree/work/pcb-main-land-projected-lvs)

[保存板及浏览器复核](control-recovered-review.json) · [控制板归档](control-recovered-boards-and-audit.tar.gz) · [逐文件哈希](control-recovered-artifacts.sha256)

在同一块保存控制板上，旧项目导出两张内层铜图各匹配 40/140 个铜盘。试验导出和 KiCad 9.0.2 原生导出均为 140/140。两种项目输出只有内层铜图变化。真实内层铜边距由旧图的 0.500 mm 变为 0.300 mm，补齐了缺失的真实边界铜盘。[同板三次导出](same-board/control-cross-export.json) · [原生复核](same-board/control-native-land-review.json) · [实际铜图与逐项校验](same-board/control-export-cross-checks.tar.gz)

## 两组求解完成

两块保存板的浏览器和独立 LVS 均已复验。两组均为 `/M3_N`、`/LED0` 两个开路、零短路，最终走线或过孔有五个网发生变化。初始 FastRoute 在第一次 CAM 导出前已出现差异，coupled/individual 阶段未完成连接数分别为 12/13 和 14/14。最终工具输入 DSN 一致，这两次求解无法单独给出导出器对路由选择的影响。

在各自保存板上重复旧、新导出，均确认修复后内层各匹配 140/140 个铜盘。旧图各只匹配 40/140。试验导出报告中的 `GND (101 islands)` 来自旧投影 LVS 把信号铜盘并入地网。用保存板实际地网填铜复算后，只移除了这条假报，两个真实开路都保留。活动基线资格继续按完整七板回归和独立审计判断。

[两块保存板差异](final-comparison/pilot-comparison.json) · [试验板归档和复核](final-comparison/plated-lands-boards-and-audit.tar.gz) · [新旧投影 LVS 复算](final-comparison/fixed-legacy-lvs-recheck.json) · [所有新增文件的哈希](final-comparison/SHA256SUMS)

逐 pass 日志复核确认初始两臂共有耦合 12 pass、独立 10 pass 的相同工作统计，试验臂在后续更好解出现前耗尽内部 110 秒上限。最终路径下的 `board.dsn` 已被获胜候选覆盖。首次 DSN 的缺口需要单独补证。[预算截断和首份输入证据](../20261210-pre-export-variance/README.md)
