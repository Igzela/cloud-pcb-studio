# Case 5 制板导出前的 FastRoute 差异

两次实际求解的初级 FastRoute 日志显示，两臂在同样的 110 秒墙钟预算内做了不同数量的布线迭代。开发臂到达截止点时只完成了共同前缀，其最后一条 pass 日志出现在截止告警之后。结果已在首次 CAM 导出前出现分歧。

| 初级布线阶段 | 控制臂 / 试验臂的记录 pass 数 | 一致的工作统计前缀 | 完成该前缀的墙钟时刻 | 最终未布通连接 |
| --- | --- | --- | --- | --- |
| 耦合差分 | 25 / 13 | 12 pass | 80.778 / 108.279 s | 12 / 14 |
| 独立调长 | 17 / 11 | 10 pass | 79.672 / 105.583 s | 13 / 14 |

逐 pass 比较分数、未布通和违规数以及本轮的完成、失败和拆线数量。耦合阶段的预布线都记录固定 74 个图元，耗时 11.14 / 22.41 秒。独立阶段都记录三次 fanout，耗时 1.40 / 3.51 秒。控制臂在耦合第 18、独立第 13 pass 首次记录各自的最终最佳结果。试验臂的对应运行在这些 pass 之前截止。四个 FastRoute 进程都自行到达内部时间上限，写出最佳阶段产物并以 0 退出，外部记录的 `timed_out` 全为 false。另行运行的两个 Freerouting 进程均被外部 60 秒限截断，未取得退出码。[逐阶段日志提取和文件摘要](comparison.json)

两组对应命令在归一化运行目录后相同。冻结 Python、两个路由器、Chromium 包装和规范输入的摘要相同。两份有效输入、差分列表和调长文件，以及从同一前置板用不同标志生成的 `board_freerouting.dsn` 均逐字节一致。首次 FastRoute 的 `board.dsn` 在最终接受密集候选后被覆盖；现在两组的 `board.dsn` 都与各自的 `dense_escape_candidate/micro_escape/board.dsn` 字节一致，不能直接核对首次 FastRoute 的 DSN。初级流程采用 `safe_pin_references=dense_escape_repair`，次级流程则采用 `safe_pin_references=freerouting_jvm`。两版 `run_blind.py` 的差异仅涉及制板导出函数和对应的层常量导入。[控制源码](https://github.com/Igzela/cloud-pcb-studio/blob/0a05ff96b652adcfae841bf46866ed184bd8a090/cloud_pcb/general_solver/run_blind.py#L3004-L3141) · [试验源码](https://github.com/Igzela/cloud-pcb-studio/commit/df2d824dc8b64f7afe0760448aa1fe3d54bcbede)

日志支持的直接解释是同一墙钟预算截断了两臂的共同布线统计序列，试验臂来不及走到控制臂的较优状态。两次运行日期不同，缺少同负荷采样及首次 DSN 原字节，无法判定墙钟耗时差异的具体原因，也无法凭工作统计认定前缀的实际铜坐标一致。归因铜盘效果仍使用同一保存板的旧、新导出和 KiCad 原生导出。下一轮比较应保存首份 DSN 及其摘要，并同时记录工作计数和运行时限。

在项目根目录复查已解包产物。参数根目录中保留 `control/`、`plated-lands/` 和两组工具摘要与退出记录。

~~~bash
source scripts/env.sh
python artifacts/optimization/diagnostics/20261210-pre-export-variance/extract.py <两组产物展开根目录>
~~~
