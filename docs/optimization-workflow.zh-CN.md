# PCB 持续优化流程

日常迭代使用 `scripts.optimize_pcb`。历史 v3 板、Gerber、报告和密封实验记录保留原样；每轮新结果写入单独目录，不能覆盖历史结果来制造进步。

本流程自动完成验证、记录、诊断和基线判定。算法修改由开发者或接手的智能体提出并实现，每轮必须填写具体改进假设。它不会循环重跑相同源码来挑选偶然较好的分数，也不会根据参考板自动生成工程专属补丁。

## 每轮怎么做

```mermaid
flowchart TD
    A[诊断当前基线与输入冲突] --> B[选择一项通用改进并实现]
    B --> C[保存源码与输入 SHA256 快照]
    C --> D[完整 pytest]
    D -->|失败| E[保存失败证据；保留基线]
    D -->|通过| F[同一设置逐板运行全部回归]
    F --> G[LVS / DRC / Gerber / RF / 机械 / 3D 浏览器检查]
    G --> H[逐板与基线比较]
    H -->|完整、无退步且有改善| I[更新可回退的产物基线指针]
    H -->|有退步或证据不全| E
    I --> J[生成下一轮任务]
    E --> J
    J --> A
```

先看诊断：

```bash
source scripts/env.sh
python -m scripts.optimize_pcb status
```

输出 `artifacts/optimization/status/result.json`、`review.md`、离线 `review.html`。任务带稳定证据 ID、优先级和类型：算法问题、输入冲突、验证问题或缺少机械/电气数据。机械接口与板边规则冲突会明确列出实际距离，不会静默移动接口或豁免铜。

实现一个改动后，运行完整轮次：

```bash
source scripts/env.sh
python -m scripts.optimize_pcb run \
  --label my-generic-change \
  --variant placement-recovery \
  --hypothesis '说明改动依据、预期改善指标和适用条件'
```

当前回归产物使用 `placement-recovery`。命令省略 `--variant` 时使用原有的 `stable`。首个电源语义实验可单独复现：

```bash
source scripts/env.sh
python -m scripts.optimize_pcb run \
  --label supply-semantics \
  --variant supply-semantics \
  --hypothesis '依据层级电压标签和有类型的供电脚补齐电源规则，不推定未知载流能力'
```

每块板统一应用同一变体。推导依据只来自盲规范的电压标签、引脚类型/功能和明确电气需求。显式需求优先；参考、开关和接地引脚不因 `power_in` 类型就被加粗；显式高速/差分约束也不会被隐式电源推导覆盖。源 JSON 不改写，实际消费的规范和逐项依据保存在每板 `effective_spec.json`、`electrical_derivations` 中。未知电流仍为未知。

第二个实验变体进一步区分局部供电域和板级分发骨干：

```bash
source scripts/env.sh
python -m scripts.optimize_pcb run \
  --label scoped-supply \
  --variant scoped-supply \
  --hypothesis '单一有类型 IC 供电端、回流电容与 R/L/C 端点共同证明局部供电域；保留骨干和明确电气需求'
```

只对新推导的供电网络细分范围：网表端点与焊盘必须一致，只有一个有供电脚证据的 IC，必须有接回流网络的电容，其他端点只能是可辨识的 R/L/C。有外部接口、第二个 IC、未知器件、缺少回流或端点不一致时仍按分发骨干处理。自定义封装可使用明确的工程单位值佐证 R/L/C 身份，裸数字不作为充分证据。

未知电流的局部域采用独立的默认 0.25 mm 布线意图；骨干默认至少 0.50 mm，明确电流与最小线宽要求始终优先。制造最小线宽、间距、孔环、VIP 和全部门禁不变。该意图不是载流认证：局部域可能包括滤波电感和反馈电阻，拓扑范围也不等于布局已紧凑。范围证据保存在派生规范，逐网目标宽度和电流验证状态见 `power_routing_intent`。稳定默认和第一个实验变体仍保留，不能按案例切换变体。

查看历史：

```bash
source scripts/env.sh
python -m scripts.optimize_pcb history
```

历史命令输出每轮路径、假设、状态和比较结果。最新轮次的固定入口是 `artifacts/optimization/last_run.json`，其中有目录和 manifest 哈希；该目录下的 `review.html` 可直接离线打开，并按案例筛选下一步任务。查看当前基线用 `status`，查看最近一次被拒绝的候选则用 `last_run.json`；两者有意保留为不同记录。

## 什么条件才更新基线

基线指针只指向完整保存的产物，不改源码默认值、不提交代码、不部署项目。指针记录在 `artifacts/optimization/state.json`，每次更新保留之前和之后的指针，原基线文件从不覆盖。

晋升同时要求：

1. 全部已注册回归案例覆盖；pytest 返回成功。
2. 每板都有完整、相互一致的审计证据和通过的离线浏览器检查。
3. 逐板未布通、独立开短路、真实间距、Via-in-Pad、全部 11 层 Gerber、孔环、双面丝印、板边铜距、RF 和机械证据均不退步。过去通过的门禁不得变失败。
4. 电容距离代理值、地填充不足量等已比较质量指标也不退步。线长仅在前后两板均完整布通且 LVS 无开短路时比较。
5. 至少有一项实际改善。指标相同不能凭“又跑了一轮”晋升。

不存在总平均分抵消单板失败的通道。当前策略是较严格的逐板 Pareto 判定：如果一个改动需要质量取舍，它会被保留为未晋升候选，并列出取舍，不能擅自放宽已有门禁。

`eligible_for_baseline` 表示迭代基线资格。`hard_gates_passed` 只表示已有硬门禁。工程验收保留为 **未认证**：本流程不能凭网级长度代理值证明端到端 SI，不能凭默认宽度证明未知电流的 PI/温升，也不能替代独立人工参考线长比较和厂家外壳尺寸。即使一轮比上一轮好，也不意味着已经达到 8–8.5 成目标。

## 过程完整性

- 注册表 `benchmark_case/optimization_suite.json` 固定数据集、输入哈希 和历史基线哈希。Case 1–5、10–11 共七块板用于回归。Case 10–11 完成整组冻结和人工参考对比后加入，沿用解封前产物作为基线。Case 6–9 保持密封。
- `sealed_holdout` 必须带密封元数据。已解封案例不能被改标签冒充 holdout；未解封案例不能进入日常优化的训练/回归运行。流程只读取密封状态元数据，不打开参考 PCB，也不自动解封。新泛化实验仍须走独立密封、代码冻结、完整产物冻结和解封比较流程。
- 每轮保存源码、测试、工具、依赖锁文件和注册表的哈希与 `source.tar.gz`；输入复制到该轮 `inputs/`，与原规范哈希一致。
- 每个阶段前后检查源码及输入。途中改代码或输入会使轮次失效，禁止晋升；候选进程失败、超时或 3D 出错均记录为失败。
- 测试失败就不启动全量路由。子进程有超时及进程组清理。外层执行锁防止两个优化轮次同时修改基线状态。
- 同一源码、同一输入、同一变体和预算的完整轮次不能再次执行。改变 label 或假设文字不构成新实验；这减少重复消耗与择优报喜。
- 全部 Python/pytest/求解器子进程先通过 `source scripts/env.sh`；没有跳过 DRC 或放松门禁的快捷模式。

## 每轮目录

```text
artifacts/optimization/runs/<UTC时间>-<label>/
  source.tar.gz          源码及依赖/配置快照
  inputs/                消费的原始盲规范副本
  pytest.log             完整 pytest -v 输出
  case*/
    solver.log           实际求解进程输出
    effective_spec.json  派生后的消费规范（原文件不变）
    routed.kicad_pcb
    gerbers/
    blind_run_report.json
    assembly.html        自包含交互预览
    assembly_*.png
    assembly_browser_report.json
    metrics.json
  result.json            逐板指标、退步、改善、下一步任务
  review.md
  review.html
  manifest.json          输入/源码/逐板产物/证据哈希与最终状态
```

只筛选某些回归板时可用 `--cases case3,case4`，但这种轮次不能晋升基线。`--case-timeout` 是每板求解进程的外层超时，默认 900 秒，不改变引擎内部的规则或逐案例路由预算。失败输入/失败板也必须保留，不通过换板绕过。

## 后续优化顺序

先解决真实短路、间距与开路，再推进去耦和拥塞协同布局、完整多通道模板、差分端到端路径测量与耦合验证，随后补齐电流/热约束和有依据的厂家外壳尺寸。固定接口与制造门槛的冲突应作为输入工程变更处理，不能伪装成算法已修复。

通用求解器保存地铜和电源岛时采用 KiCad 默认的多边形填充模式，并显式标记保存的多边形已是铜面。KiCad 9 会拒绝旧文件中的 `(mode solid)`。只删除该字段会触发旧格式的转换，把轮廓向外扩大半个最小铜宽。本修复同时保留保存铜面的实际边界。[KiCad 9.0.2 解析器](https://github.com/KiCad/kicad-source-mirror/blob/9.0.2/pcbnew/pcb_io/kicad_sexpr/pcb_io_kicad_sexpr_parser.cpp#L7240-L7266)

七板冻结文件的副本仅更改这两个格式字段后，KiCad 9.0.2 均可加载。按 KiCad 的 1 nm 坐标单位复核，32 个网与铜层组合的铜面差异面积为零。独立覆铜拓扑复核仍单独记录。历史 Board 1 文件还有内层覆铜记录与反焊盘问题，需另行验证。[原生解析对照](../artifacts/optimization/diagnostics/20261128-native-kicad-zone-format/cli-status.json) · [七板铜面复核](../artifacts/optimization/diagnostics/20261128-native-kicad-zone-format/seven-board-native-fill-audit.json)

Case 1 和完成覆铜精度修复的 Case 11 都通过了 KiCad 9.0.2 原生加载、另存与重读。按 1 nm 精度对照，网络绑定、焊盘与钻孔、走线及各层保存铜面一致，独立 LVS 开短路和非热焊盘内过孔均保持为零。KiCad 清除了 Case 1 四个无网络安装孔的编号，并规范化了坐标文本。[1 nm 往返对照](../artifacts/optimization/diagnostics/20261128-native-kicad-zone-format/roundtrip-precision.json) · [独立审计](../artifacts/optimization/diagnostics/20261128-native-kicad-zone-format/roundtrip-host.json)

每轮任务来自真实报告；按任务类别选通用改动，补独立测试，完整运行上述流程，再依据证据决定是否保留。这就是持续优化的工作单元。

### 制造文件的镀通铜盘

内部 Gerber 按 KiCad 板的铜层声明输出镀通焊盘。`*.Cu` 覆盖实际叠层，`F&B.Cu` 只覆盖外层，具体层名按声明输出。普通贯穿过孔在其贯穿的各铜层输出铜盘，包括非 GND 网络和无网过孔。当前 Excellon 包支持全深度镀通孔与非镀通孔。遇到盲孔、埋孔、依赖连接情况删除铜盘的配置或不支持的镀通焊盘形状时，导出报错并指明对象。

原生 KiCad 9.0.2 对照在 Case 1、2、3 的旧 Gerber 中分别发现每个内层少 64、72、108 个铜盘。样例测试对照源板铜层、Gerber 图形及 Excellon 钻孔，并用真实 KiCad 绘图复核。Case 1、2 冻结板重导后，80 个镀通焊盘及 212 个贯穿过孔的铜盘位置、光圈形状与原生 Gerber 逐层匹配，两份钻孔文件在各板上均维持原 SHA256。完整七板回归及放行仍需单独验证。[旧版缺盘的独立测量](../artifacts/optimization/diagnostics/20261130-gerber-through-lands/old-and-native-land-probe.json) · [重导对照](../artifacts/optimization/diagnostics/20261130-gerber-through-lands/real-replay.json)

用相同的保存板、板框和覆铜作三组旧版与修复版重导，每板仅两个内层 Gerber 改变，其余 11 个文件逐字节一致。按实际 Excellon 孔位和 Gerber 铜面在两个内层测量 0.100 mm 最小环宽，Case 1、2、3 的不足项分别从 128、143、210 降到 0。三板新增铜盘均无异网铜正面积重叠。独立四层 LVS 保持零开路及零短路。旧导出器附带的平面投影诊断把整个 In1 铜图归入地网，新增异网铜盘后会误报地网岛屿，正式轮次使用分层独立 LVS 结果。[同输入对照](../artifacts/optimization/diagnostics/20261130-gerber-through-lands/paired-replay.json) · [内层环宽实测](../artifacts/optimization/diagnostics/20261130-gerber-through-lands/inner-annular-replay.json) · [独立净空测量](../artifacts/optimization/diagnostics/20261130-gerber-through-lands/audit-replay.json)

活动基线七块冻结板共发现 1,532 处内层铜盘遗漏，包含 484 个分层镀通焊盘和 1,048 个分层过孔铜盘。对现有板重新导出后，修复版及 KiCad 9.0.2 各自通过 5,584 项逐层铜盘形状检查，缺失、多余和歧义匹配均为零。KiCad 使用仅修正覆铜格式字段的副本。每板对照均仅改变两个内层 Gerber，77 个其他文件逐字节一致。该实验复用既有走线，修复版完整求解、装配和七板比较仍待执行。[活动基线七板重导](../artifacts/optimization/diagnostics/20261130-gerber-through-lands/active-baseline-replay.json) · [复跑材料](../artifacts/optimization/diagnostics/20261130-gerber-through-lands/seven-board-land-replay.tar.gz)

状态 `complete` 和进程退出码 0 表示本轮完整执行，不表示候选达标或应晋升。自动化消费者必须读取 `decision.eligible_for_baseline`、`decision.regressions`、`decision.invalid` 和 `last_run.json` 的 `promoted`；不能仅凭退出码或绿色测试把 PCB 判为合格。

## 镀通铜盘与 Gerber 独立核对

```bash
source scripts/env.sh
python -m scripts.verify_fabrication_lands routed.kicad_pcb gerbers/ --y-flip-mm 45 > lands.json
```

使用该次求解的 `effective_spec.json` 中 `board_outline_mm.height` 作为 `--y-flip-mm`。命令读取保存的 KiCad 板和求解器生成的各铜层 Gerber，按板文件声明解析 `*.Cu`、`F&B.Cu` 和明确铜层。完整贯通的过孔使用本板铜层集合。检测逐层正极性焊盘图元、位置、外形以及后续清除操作。每项异常带焊盘或过孔标识、Gerber 坐标和对象序号，同一证据文件附输入 SHA-256。相接的宽走线和大块覆铜不会替代镀通铜盘。

输出状态及退出码为 `PASS` 0、`FAIL` 1、`UNKNOWN` 2。可核实异常与无法读取的证据同时出现时保留两类记录。支持当前求解器的正像、绝对坐标毫米制 4:5 Gerber、标准圆形、矩形和长圆闪光，以及以直线轮廓保存的旋转或圆角焊盘。图元边界误差上限 0.00001 mm，覆盖 Gerber 舍入至 10 nm 网格时的坐标对角偏差。动态或条件层焊盘、盲埋过孔、Gerber 宏和坐标变换记录为 `UNKNOWN`。本入口测量 PCB 与 Gerber 的铜盘一致性。钻孔、孔环、铜间距和完整制造验收继续使用对应审计。

七块活动基线板的原始 Gerber 实测共有 1,532 处内层缺盘，外层无缺盘。在同一份 Case 3 保存板上，旧包的两个内层各缺 108 个铜盘，修复包四层各匹配 184 个。只删除修复包中一个实际铜盘，检查器只报告对应层的单项缺失。22 项针对性测试通过。独立命令已可使用，自动七板晋升暂未接入这项门禁。[原始七板诊断](../artifacts/optimization/diagnostics/20261130-independent-cam-lands/cli-baseline-summary.json) · [Case 3 修复包报告](../artifacts/optimization/diagnostics/20261130-independent-cam-lands/corrected-case3.json) · [单个铜盘删除对照](../artifacts/optimization/diagnostics/20261130-independent-cam-lands/case3-negative-report.json)

## 过孔保护几何实验与路由器日志

`octagonal-fanout` 变体把预布 GND 过孔的方形 DSN 保护区替换为保守外切八边形。它保留原保护圆、原层覆盖和全部实际铜几何，仅释放方形四角；不是缩减制造间距。实现、连续几何验证及实测结果见 [实验记录](optimization-octagonal-fanout.zh-CN.md)。本变体尚未获晋升资格，默认稳定行为仍使用旧方案。

```bash
source scripts/env.sh
python -m scripts.optimize_pcb run \
  --label octagonal-fanout \
  --variant octagonal-fanout \
  --hypothesis '保留原保护半径与层覆盖，以外切八边形释放方角，验证细间距逃线改善且逐板不退步'
```

每板目录新增 `fastroute_primary.log`、适用时的 `fastroute_individual.log`、`freerouting.log`，以及 `router_processes.json`。日志保留原 stdout/stderr；超时也保留已输出内容，退出码记为 null，并明确标注超时。路由器本身的线程异常、进程超时与板级 DRC/LVS 失败应分别判断。不能把崩溃引擎的未完成输出当作一次有效路由结果；同时也不能以次要比较引擎崩溃否认主引擎已有的板级审计证据。

## 双面布局恢复候选

`two-sided-recovery` 在常规摆放和既有四种整板恢复均耗尽后，才尝试分别检查两个板面的外壳、焊盘和钻槽。允许自动换面的器件必须是未指定侧面、没有钻孔、只有两个独立顶层 SMD 焊盘的器件，并排除 RF 及已声明差分网端点。显式侧面与固定接口保持原约束。铜与板边维持 0.50 mm，外壳边界、通孔双面冲突与机械禁布区分别检查。实际侧面写入 `placement_side_decisions.json`，源规范保持原样。

候选用统一变体运行全量七板回归。密封批次只有在此前产物确实因布局耗尽而不完整时才可用该变体整批重测，并须出示上一轮冻结哈希。重测继续单独记录，板和参考身份仍按整批冻结流程处理。[盲测流程](holdout-cohorts.zh-CN.md)

首次候选将常规布局中的自动换面全部推迟到了恢复阶段。七板轮次用时 2351.059 秒，230 项 pytest 均通过，耗时 80.46 秒。Case 1–4 和 11 的比较指标与基线一致。Case 5 进入双面恢复后，未完成连接由 9 增至 29，独立 LVS 开路由 9 增至 25，电容距离代理由 6.884 增至 8.307 mm。Case 10 耗尽了全部布局尝试。该候选未晋升，密封批次重测未启动。轮次的源码归档和七个案例的 259 个产物文件已复核哈希。[失败轮次清单](../artifacts/optimization/runs/20261120T043644201468Z-typed-two-sided-placement/manifest.json) · [比较结果](../artifacts/optimization/runs/20261120T043644201468Z-typed-two-sided-placement/result.json)

兼容候选先复核常规布局成功时的侧面、包络、钻孔、铜距和机械禁布。合格布局原样保留，未满足约束才进入整板重排。固定接口与边界的已知冲突单列，继续由最终门禁判断。普通成功、布局耗尽和几何验证拒绝的原因写入 `placement_legacy_validation.json`。七个已冻结基线的几何复算通过，其中 Case 5、10 的 4、16 个合法自动背面器件均可保留。

机械审计及 WebGL 共用实际板厚、架高和器件高度的 Z 区间。人工对照从 KiCad 实际板面与姿态恢复包络，求解器底面包络按局部 X 镜像。旧版盲输入若无法确定外部底面不对称包络的镜像方向，仍记为未核实。失败轮次可独立校验日志和产物哈希，基线资格仍要求完整轮次。

兼容轮按用户指示停止。已记录完整的 pytest 日志，247 项通过，耗时 81.65 秒。Case 1–5 的板级证据和 Chromium 结果已完成，其中 Case 5 回到未完成连接 9、独立开路 9、间距 0，固定接口铜距仍为 0.30 mm。Case 10 的求解在路由阶段停止，Case 11 与两个密封批次均未启动。原清单保留停止时的状态。独立收据记录了停止时间、已完成的五块板和所有已产生文件的哈希。当前基线仍由先前完整的七板轮次提供。[停止收据](../artifacts/optimization/runs/20261120T093429914289Z-legacy-first-two-sided.stopped.json) · [完整 pytest 日志](../artifacts/optimization/runs/20261120T093429914289Z-legacy-first-two-sided/pytest.log)
