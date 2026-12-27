# 仓库接手入口

本仓库保留求解器、七板暴露回归基线、冻结产物、3D 预览与持续优化实验。当前基线提交为 `main` `8742076`（`#68`）；历史起点为 `aff93d3`。

## 先读与先查

1. 读取根目录 `AGENTS.md` 和 [优化流程](optimization-workflow.zh-CN.md)。
2. 读取 `artifacts/optimization/state.json`、`artifacts/optimization/last_run.json` 及其指向的 `result.json` 和 `manifest.json`。[最新密集逃逸修复报告](optimization-dense-escape-repair.zh-CN.md) · [Freerouting JVM 比较流程](optimization-freerouting-jvm.zh-CN.md)
3. 按下面的环境要求安装依赖，然后执行 `source scripts/env.sh && python -m scripts.optimize_pcb status`。

Case 1–5、10–11（共七板）均已暴露，只能用作回归。当前 `artifacts/optimization/state.json` 指向 `20261122T134458373666Z-exact-geometry-and-micro-escape`（`variant: dense-escape-repair`）。历史 `direct-repair` / `placement-recovery` 仅作历史对照。新泛化成绩须另做密封实验，封存 holdout 不得参与优化或代码指纹遍历。

## 环境与凭据

依赖目录 `.venv/`、`node_modules/`、`.mamba/` 和 `.run/` 不随 Git 分发，应在新环境重建。已实测的 Python 为 **3.12**（与 CI `.github/workflows/pcb-regression.yml` 对齐）；不要直接用系统默认 Python 3.14 推断项目依赖或测试失败：

```bash
sudo apt-get update && sudo apt-get install -y ngspice libcairo2
source scripts/env.sh
python3.12 -m venv .venv
source scripts/env.sh
python -m pip install -r requirements.txt
npm ci
npx playwright install chromium   # 若缺浏览器系统库，再运行 npx playwright install-deps chromium
python -m scripts.install_freerouting_jvm
```

Ubuntu 24.04 CI 与当前云端环境均通过 `apt` 安装 `ngspice-42` 与 `libcairo2`（旧记录曾使用 `ngspice 41`）。`bin/fastroute`、`bin/freerouting-cli` 随仓库保留，`bin/chromium` 优先读取 `PLAYWRIGHT_BROWSERS_PATH`（默认 `.run/cache/ms-playwright`）。缺少工具时先补齐依赖，不修改测试来跳过检查。

每次 Python、pytest 或路由器执行前均加载 `scripts/env.sh`。该脚本会把缓存放到项目下 `.run/`，同时保留外部显式设置的 `PLAYWRIGHT_BROWSERS_PATH`。完整回归命令：

```bash
source scripts/env.sh && python -m pytest -q
source scripts/env.sh && python -m scripts.optimize_pcb status
```

**外部模型参考已移出自动优化闭环**：`gemini-4-hydrogen` 参考流程（历史脚本 `scripts/run_gemini_reference.py` 与 [历史协议](gemini-reference.zh-CN.md)）在自动优化循环中保持禁用，不参与日常调优或基线晋升。

## 当前结果与已知故障

- `main` `8742076`（Phase 0 之前）完整测试实测：**`608 passed, 1 skipped`**（唯一跳过项为 `tests/test_unsupported_pad_offsets.py:80`，需要原生 KiCad DRC；当前环境无 `kicad-cli`）。
- 活跃基线：`20261122T134458373666Z-exact-geometry-and-micro-escape`（`dense-escape-repair`，记录时 **`300 passed`**，7 个暴露回归用例在归档时为 `case1–4/10/11` `0/0`、`case5` `unrouted=1` 且 `opens/shorts=1/0`，诊断任务 `17` 项）。
- **`#68` 裁切后开路口径不连续性**：在 `main` `8742076` 上执行 `optimize_pcb status` 重测同一归档基线后，诊断任务增至 `23` 项——`case5` 为 `unrouted=1`、`opens/shorts` 由 `1/0 → 6/0`（`nominal_lvs_opens` 仍为 `1`）；`case11` 为 `unrouted=0`、`opens/shorts` 由 `0/0 → 2/0`（`nominal_lvs_opens` 为空，新增 `independent_lvs_opens_zero` 告警）；其余 `case1/2/3/4/10` 保持 `0/0`。后续比较应以同一测量口径下的 Epoch 基线为准，不能混比历史分数。

Freerouting 原生程序存在 GraalVM `ObstacleArea` 序列化异常。需要第二引擎时，通过 `python -m scripts.install_freerouting_jvm` 安装校验固定的官方 JVM 发行版并指定对应 JVM 变体（如 `dense-escape-repair` / `freerouting-jvm`），见 [安装命令与逐板证据](optimization-freerouting-jvm.zh-CN.md)。

接手者可使用 Agent 集群分别研究工具链、拥塞/扇出、布局、ECAD/MCAD 和独立审查；由主 Agent 控制文件所有权和冻结屏障。完整优化轮次运行期间，全体 Agent 停止修改源码、测试、配置、输入和工具二进制。
