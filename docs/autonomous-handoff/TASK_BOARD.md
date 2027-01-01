# Cloud PCB Studio — 内部自治研发看板

> 权威数据源：`.run/task_board.json`（gitignore 保护，不污染 Git PR）  
> 最后更新：`2027-01-01 23:58 Asia/Taipei` | `main`: `c4096a5` | 定时：`0 9,19 * * * Asia/Taipei`（**已暂停 `paused`**）  
> 策略：PR → CI 绿灯 + 独立 swarm 审查 `[approved]` → 自动 **squash merge**（禁直推 `main`、禁碰历史 11 个 Draft PR `#7/#8/#18–#28`、禁用 `gemini-4-hydrogen`）

## 工作流铁律（每轮必查）
1. **先读看板**：读取 `.run/task_board.json` + `.run/TASK_BOARD.md` + `.run/swarm_state.json`，确认熔断未触发（当前 `infra: 0/2`, `disk: 78G / 10G floor`, `schedule: paused`）。
2. **决策点触发 LLM Council（同模型盲评）**：仅在选题/重排优先级、实现与审查分歧、同一瓶颈连续被否 `≥2` 次、或门禁/晋升决策时触发 3 席独立盲评（独立提案 → 匿名 `Alpha/Beta/Gamma` 互评 → 主席综合），记录落盘 `.run/council_log/<decision-id>.md`。
3. **每次改码前必做外部调研**：针对当前卡片定向查阅官方文档/开源 EDA 项目（KiCad、Specctra DSN、FastRoute、FreeRouting、OrthoRoute、tscircuit 等），记录来源、借鉴点与适用性到 `.run/research_notes/<card-id>.md`，**未落调研笔记不动代码**。
4. **长跑防断管**：跑 `optimize_pcb run` 一律使用 **`IsDaemon: true` + stdout/stderr 重定向到 `.run/<round>.log`**（避免 10 分钟包装器 `BrokenPipeError`）。
5. **收尾必更新**：无论成功、失败、否决或超时，都更新 `.run/task_board.json`、`.run/TASK_BOARD.md`、`.run/swarm_ledger.jsonl` 与 `.run/swarm_state.json`。

---

## Kanban 总览

### In Progress（已暂停 WIP）
- **`P2-01`（P0 · `paused_wip_quota`）**：`auto/p2-01-npth-keepouts`（已上传 Draft WIP PR）— 已完成 `direct_repair.py`、`run_blind.py:1023`、`dsn_ses_bridge.py` 凸包 helper；待补 `fastroute` 探针、`board_to_dsn()` 参数化、`run_blind.py:2568/3068` 接线、`tests/test_npth_keepouts.py`、`pytest` 与 7 板回归。调研：`.run/research_notes/P2-01.md`；Council：`.run/council_log/P2-01-strategy.md`。

### Next Up（下一步）
| ID | 优先级 | 任务 | 目标文件 | 调研 | Council | 尝试/连否 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`P2-01`** | **P0** | 恢复完成全 4 铜层真实 NPTH 孔/槽禁布净距 | `dsn_ses_bridge.py`, `run_blind.py`, `direct_repair.py` | 已完成 | 已拍板 | `1 / 0` |

### Backlog（排队中）
| ID | 优先级 | 任务 | 预期收益 |
| :--- | :--- | :--- | :--- |
| `P2-02` | P1 | 确定性 Zone 优先级 + 单外环 `POWER_island` | 清 `case1/2` `In2.Cu` `TIED`、`case11` `In2.Cu` `UNKNOWN` |
| `P2-03` | P1 | 耗时剖析（`76.6m → <50m`）与 `case4` Freerouting `rc=-1` | 消除 `case4` `invalid[0]`，给 `case5/10` 留足余量 |
| `P2-04` | P1 | 去耦优先局部布局 | 降 5/7 板 `cap_distance_mm`（`6.88–14.28 mm`） |
| `P2-05` | P2 | 通用拥塞/逃逸与 `In1` 填充恢复 | `case5` `/M3_N`、`unrouted 2→0`、`fill_def 0.0622→0` |
| `P2-06` | P2 | 合成高密度/双面布局恢复夹具 | 覆盖 Case 6/7/9 同类耗尽问题（不碰封存 holdout） |
| `P2-07` | P3 | `serialized_electrical.py` 启用 `drilled=True` 声称 parity | Epoch v2 晋升后启用 `#68` 第二步 |

### Done（已完成）
- `P0-01` — `#69` (`74429e7`) Phase 0 加固（`--no-promote`、指纹、`setup_cloud_eda.sh`、文档）
- `P1-01` — `#70` (`b4e5c6d`) `#21` 实时内层电镀焊盘 + `#8` 裁切后 `In1.Cu` 面积（实证 7/7 `lands PASS`）
- `P1-02` — `#71` (`9e30d64`) `#32` 缺口并入 `terminal_inventory.py`
- `P1-03` — `#72` (`c4096a5`) 门禁接线、解析缓存、原子断点、`refill_priority`、`npth_tracks 0.25`、`UNKNOWN`/`cap` 堵漏
- `P1-04` — Epoch v2 诊断基线 `r2`（`20261231T092613591435Z`，`658 passed / 2 skipped`，`7/7 complete`，`7/7 lands PASS`，`skeptic #47` 核实）

### Blocked / Out of Scope（人类/输入阻塞，勿碰）
- `BLK-01`: `case5` `USB1` `0.30 mm < 0.50 mm` 板边铜距
- `BLK-02`: `case2` `ESP32-WROOM-32E` RF 禁布缺失
- `BLK-03`: 492 个未验证机械包络（`engineering_pass: null`）
- `BLK-04`: 11 个历史 Draft PR（`#7/#8/#18–#28`）与旧 Board 1 `#18/#20`
- `BLK-05`: 已否决旧变体（无实质新假设前勿重跑）

---

## 外部调研记录（`.run/research_notes/`）
- **`P2-01`** — `.run/research_notes/P2-01.md`（来源：`2AMLogic/kicad-tools#7483/#8675`、`vibeic/fastroute docs/IMPROVEMENTS.md`、KiCad DFM、Specctra DSN；含 `r2` 精确 Shapely 焊盘-NPTH 距离测量）

## LLM Council 决策记录（`.run/council_log/`）
- **`P2-01-strategy`** — `.run/council_log/P2-01-strategy.md`（同模型 3 席盲评：Gamma 3× 1st 全票胜出 + `council-c` 指出 16-gon `0.255 mm` 鼓包 `0.293 > 0.2614 mm` → 改 64-gon `0.250 mm` + 复用 `direct_repair.py:134` `zone_clearance_mm=0.25`）

