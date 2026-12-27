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
  --variant dense-escape-repair \
  --hypothesis '说明改动依据、预期改善指标和适用条件'
```

当前回归产物（`20261122T134458373666Z-exact-geometry-and-micro-escape`）使用 `dense-escape-repair`（历史记录曾使用 `placement-recovery` / `direct-repair`）。命令省略 `--variant` 时使用原有的 `stable`；添加 `--no-promote` 时仅写入本轮记录并计算 `decision.eligible_for_baseline`（记录 `promoted: false` 与 `promotion_skipped_reason: "no_promote"`），不改写 `state.json` 或 `last_run.json`。首个电源语义实验可单独复现：

```bash
source scripts/env.sh
python -m scripts.optimize_pcb run \
  --label supply-semantics \
  --variant supply-semantics \
  --hypothesis '依据层级电压标签和有类型的供电脚补齐电源规则，不推定未知载流能力'
```

每块板统一应用同一变体。推导依据只来自盲规范的电压标签、引脚类型/功能和明确电气需求。显式需求优先；参考、开关和接地引脚不因 `power_in` 类型就被加粗；显式高速/差分约束也不会被隐式电源推导覆盖。源 JSON 不改写，实际消费的规范和逐项依据保存在每板 `effective_spec.json`、`electrical_derivations` 中。未知电流仍为未知。

中断后可在原 `run` 命令加 `--resume-from artifacts/optimization/runs/<轮次目录>`，并使用与原轮次一致的源码、套件、选板、变体、预算、工具链和基线。恢复新建轮次目录并重跑完整 pytest。只有清单标为 `complete` 且输入、文件集合和哈希均经复核的板可以复制。其余板在新目录重新求解。所有候选板重新进行浏览器检查、指标计算及与基线的比较，沿用全量晋升判定。新清单记录来源清单的哈希与逐板复用路径，原轮次证据保留。旧轮次的源码指纹或运行时记录无法匹配时，按正常命令启动新实验。

复用板的求解产物在复审后必须仍与来源清单逐文件一致，浏览器报告、截图、比较结果与测量结果可重建。PTH 和 NPTH 同时核对本次测量所读文件的 SHA-256。若换入物理孔位相同但字节变化的钻孔文件，独立孔位验收可通过，整轮仍因来源证据变化失效。[Case 1 实板复验](../artifacts/optimization/diagnostics/20261210-resume-main/README.md)

在综合验证分支的真实 Case 1 检查点上演练了复制和复验。39 个文件通过哈希检查，副本的 PCB 字节一致，离线 Chromium 重新生成图像和报告，重新测量的指标与原记录一致。原检查点未改变，旧版不匹配的清单被拒绝。演练不改变正在运行的轮次及活动基线。[实板检查点演练](../artifacts/optimization/diagnostics/20261129-resume-case1/checkpoint-replay.json)

执行环境重启后，综合验证分支使用原轮次清单恢复。新轮次完整重跑 pytest，383 项通过，耗时 116.74 秒。Case 1、2、3 分别复用 39、39、63 项哈希匹配的产物，浏览器复验后的产物哈希与原记录一致。KiCad 9.0.2 也读取了清单中的三份确切 PCB，并分别导出四个铜层。之后 Case 4 和 Case 5 从头完成，环境在 Case 10 求解期间中断。最新归档包含五个完整检查点和 Case 10 的未验收文件，Case 11 尚未开始。活动基线仍为原轮次。[环境重启续跑证据](../artifacts/optimization/diagnostics/20261130-resume-after-restart/receipt.json) · [最新回归与接续命令](https://github.com/Igzela/cloud-pcb-studio/blob/work/pcb-verification-integrity/docs/research-status.zh-CN.md)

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

`status` 的终端 JSON 和 `status/result.json` 用 `last_round` 显示最近结案记录，用 `unfinalized_attempts` 显示仍记为 `running` 的轮次和清单已登记的完成板、失败板。全局运行锁空闲时记为 `abandoned`，锁被持有时记为 `possibly_active`，因为该锁无法区分同一工作区里的多个未结轮次。锁文件缺失、探测失败或清单无法读取时记为 `unknown`。登记状态和现存的部分产物可供诊断，逐板产物哈希仍由完整性复核确认。

## 什么条件才更新基线

基线指针只指向完整保存的产物，不改源码默认值、不提交代码、不部署项目。指针记录在 `artifacts/optimization/state.json`，每次更新保留之前和之后的指针，原基线文件从不覆盖。

晋升同时要求：

1. 全部已注册回归案例覆盖；pytest 返回成功。
2. 每板都有完整、相互一致的审计证据和通过的离线浏览器检查。
3. 逐板未布通、独立开短路、真实间距、Via-in-Pad、最小走线宽度、全部 11 层 Gerber、孔环、双面丝印、板边铜距、RF 和机械证据均不退步。过去通过的门禁不得变失败。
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
    board_fastroute_initial.dsn  首轮 FastRoute 的原始输入
    fastroute_initial_input.json  首轮输入文件路径与 SHA-256
    routed.kicad_pcb
    gerbers/
    blind_run_report.json
    assembly.html        自包含交互预览
    assembly_*.png
    assembly_browser_report.json
    reference_pour_comparison.json  从基线和候选的保存板重测逐层参考铜
    metrics.json
  result.json            逐板指标、退步、改善、下一步任务
  review.md
  review.html
  manifest.json          输入/源码/逐板产物/证据哈希与最终状态
```

只筛选某些回归板时可用 `--cases case3,case4`，但这种轮次不能晋升基线。`--case-timeout` 是每板求解进程的外层超时，默认 900 秒，不改变引擎内部的规则或逐案例路由预算。失败输入/失败板也必须保留，不通过换板绕过。

初次 FastRoute 启动前保留 DSN 字节和 SHA-256。`router_processes.json` 的初次 FastRoute 记录及首个独立调长记录通过 `input_dsn` 引用这份证据。`board.dsn` 继续代表最终选中的路由输入，密集候选胜出时可与首次输入不同。求解中断时，可从运行目录单独核对已落盘的首次输入和摘要。

## 复核导出板的参考铜

用同一坐标系中的两块 KiCad 板比较指定网络已保存的覆铜，例如检查 In1 填充改善时顶层参考铜的变化。

```bash
source scripts/env.sh
python -m scripts.compare_reference_pours baseline.kicad_pcb candidate.kicad_pcb --net GND --layer In1.Cu --layer F.Cu
```

省略 `--layer` 时核对两块板中该网络声明的铜层。工具逐层合并同网覆铜，给出实际面积、增减总量和最大三个变化区域的坐标。缺失、未填充或无效的多边形会产生 `UNKNOWN`，退出码为 `2`。该比较仅覆盖文件中保存的填充多边形。回流连通、阻抗和制造验收仍以各自的工况及证据核对。

`fill_topology` 中的 `new_regions` 和 `disappeared_regions` 分别列出与另一版没有正面积重叠的整块填充。`contact_screen` 另行检查前后两版的每块填充，包括分裂子区。`isolated_regions` 列出在本层距其他同网填充、焊盘、走线和过孔都超过 0.001 mm 几何余量的区域。检查采用四层板几何，无法解析铜件时接触检查单独返回 `UNKNOWN`。空列表无法证明接地，邻近铜件也可能悬空。面积测量成功和命令退出码为零均不代表电气验收通过。

完整轮次和选板轮次都会随候选保存同样的对照，选择活动基线板的参考地网。轮次结果记录状态、文件路径及归档哈希，便于审阅未被 In1 单值反映的其他层变化。晋升继续使用现有门禁与质量指标。

重放两轮七板产物，六板各层均可测量。Case 11 的顶层地铜在两轮均有一个自相交多边形，顶层标为 `UNKNOWN`，其余三层保持测量。由冻结板的实际走线重建覆铜后，导出前多边形有效。统一采用六位小数后，几何差异面积为 0.000136 mm²，所测顶层多边形均合法。[七板重放](../artifacts/optimization/diagnostics/20261128-reference-pour-replay/comparison.json) · [导出精度对照](../artifacts/optimization/diagnostics/20261128-reference-pour-replay/case11-precision-replay.json)

## 后续优化顺序

先解决真实短路、间距与开路，再推进去耦和拥塞协同布局、完整多通道模板、差分端到端路径测量与耦合验证，随后补齐电流/热约束和有依据的厂家外壳尺寸。固定接口与制造门槛的冲突应作为输入工程变更处理，不能伪装成算法已修复。

保存地铜时，每层的共享切线使用相同精度。四位小数能保持有效铜环、孔洞及独立铜岛时沿用四位，否则重试 KiCad 支持的六位小数。两种精度都无法保持拓扑时，轮次记录求解失败。该步骤处理 KiCad 文件中的覆铜坐标，保留原始铜模型、布线和制造规则。[KiCad 坐标规范](https://dev-docs.kicad.org/en/file-formats/sexpr-intro/index.html#_board_coordinates)

七板冻结走线重建后，独立解析均获得四层地铜证据，Case 11 顶层与未舍入铜的异或面积约 0.000136 mm²。初次原生导出记录了旧填充格式的加载失败。随后对照验证了下述格式修复。[七板重建](../artifacts/optimization/diagnostics/20261128-case11-zone-serialization/seven-board-topology-serialization-replay.json) · [初次原生导出对照](../artifacts/optimization/diagnostics/20261128-case11-zone-serialization/native-gerber-export.txt)

通用求解器保存地铜和电源岛时采用 KiCad 默认的多边形填充模式，并显式标记保存的多边形已是铜面。KiCad 9 会拒绝旧文件中的 `(mode solid)`。只删除该字段会触发旧格式的转换，把轮廓向外扩大半个最小铜宽。本修复同时保留保存铜面的实际边界。[KiCad 9.0.2 解析器](https://github.com/KiCad/kicad-source-mirror/blob/9.0.2/pcbnew/pcb_io/kicad_sexpr/pcb_io_kicad_sexpr_parser.cpp#L7240-L7266)

七板冻结文件的副本仅更改这两个格式字段后，KiCad 9.0.2 均可加载。按 KiCad 的 1 nm 坐标单位复核，32 个网与铜层组合的铜面差异面积为零。独立覆铜拓扑复核仍单独记录。历史 Board 1 文件还有内层覆铜记录与反焊盘问题，需另行验证。[原生解析对照](../artifacts/optimization/diagnostics/20261128-native-kicad-zone-format/cli-status.json) · [七板铜面复核](../artifacts/optimization/diagnostics/20261128-native-kicad-zone-format/seven-board-native-fill-audit.json)

Case 1 和完成覆铜精度修复的 Case 11 都通过了 KiCad 9.0.2 原生加载、另存与重读。按 1 nm 精度对照，网络绑定、焊盘与钻孔、走线及各层保存铜面一致，独立 LVS 开短路和非热焊盘内过孔均保持为零。KiCad 清除了 Case 1 四个无网络安装孔的编号，并规范化了坐标文本。[1 nm 往返对照](../artifacts/optimization/diagnostics/20261128-native-kicad-zone-format/roundtrip-precision.json) · [独立审计](../artifacts/optimization/diagnostics/20261128-native-kicad-zone-format/roundtrip-host.json)

综合回归在环境重启后复用 Case 1–3，随后从头完成 Case 4 和 5。383 项 pytest 通过。五板的原生绘图各导出四个铜层，KiCad 与 KiUtils 独立读回的 23 个网与铜层组合在 1 nm 网格上完全一致。逐板比较发现 Case 3 线长从 1123.486 降至 1115.612 mm，Case 4 从 3226.585 增至 3237.298 mm，Case 5 独立开路从 1 增至 2。轮次中断于 Case 10，Case 11 尚未开始，活动基线继续使用原轮次。综合回归使用铜盘修复之前的内部 Gerber 导出器。[前四个检查点的比较](../artifacts/optimization/diagnostics/20261130-native-zone-resumed-checkpoints/checkpoint-comparison.json) · [Case 5 原生铜面数据](../artifacts/optimization/diagnostics/20261130-native-zone-resumed-checkpoints/geometry/case5.json) · [综合回归归档](https://github.com/Igzela/cloud-pcb-studio/tree/work/pcb-verification-integrity)

每轮任务来自真实报告；按任务类别选通用改动，补独立测试，完整运行上述流程，再依据证据决定是否保留。这就是持续优化的工作单元。

状态 `complete` 和进程退出码 0 表示本轮完整执行，不表示候选达标或应晋升。自动化消费者必须读取 `decision.eligible_for_baseline`、`decision.regressions`、`decision.invalid` 和 `last_run.json` 的 `promoted`；不能仅凭退出码或绿色测试把 PCB 判为合格。

## 差分端到端几何长度

从 KiCad 板和盲规范独立复核已声明差分对。工具按网表定位端点，以各铜层的走线中心线和叠层中的过孔段建立几何路径。报告每路长度、端点对齐引入的误差上界，以及与 `max_skew_mm` 比较的范围。额外支线不计入端到端长度。

```bash
source scripts/env.sh
python -m scripts.verify_differential_paths routed.kicad_pcb --spec blind_spec.json
```

退出码 `0` 表示所有已声明长度差条件通过，`1` 表示至少一个差分对超限，`2` 表示证据不足或无法读取。端点歧义、缺失叠层、多个中心线路径、覆铜承担的连接或未支持的走线类型均保留 `UNKNOWN`。结果覆盖几何长度。实际时延、阻抗和串扰另行验证。

同层矩形 SMD 端子可让走线补偿被自身连续铜盘旁路。复查保留原中心线长度，同时记录盘内直线和原始接触点。当已证实的替代几何路径使原先通过的偏斜超过限值时，差分状态为 `UNKNOWN`。这种歧义需要解决后才可晋升，即使旧板重算也有相同问题。几何旁路测量用于筛查，传播路径仍需独立验证。

候选比较阶段从活动基线和候选的原始 KiCad 板重新测量。已测到的差分路径缺失会阻止晋升，超过长度差要求的部分若在测量误差范围以外明确增大，也计为退步。基线为 `UNKNOWN` 的差分对保留测量缺口，复查任务列出可定位的原始原因。

## 最小走线宽度

独立遍历 KiCad 板中的线段和圆弧，读取实际序列化宽度。单板检查可指定适用的门槛。

```bash
source scripts/env.sh
python -m scripts.verify_trace_widths routed.kicad_pcb --min-width-mm 0.100
```

报告包含实测最小线宽和每处违规的网络、铜层、坐标与宽度。退出码 `0` 表示线宽通过，`1` 表示测得违规，`2` 表示证据不足或无法读取。直接求解将 0.100 mm 最低线宽门禁及实测证据写入 `blind_run_report.json`。七板比较从基线和候选的板文件重测该下限，并核对任何已声明的线宽门禁。更严格的网类要求及供电载流与温升需另行验证。

## 过孔保护几何实验与路由器日志

对支持原生 0.1 µm 表示的 FastRoute DSN/SES，可以先构造固定铜热启动输入。工具从盲规范读取已声明的高速、时钟和差分网络，将其走线与通孔过孔转入 DSN 固定段。输出保留原始受保护 SES 铜及供路由器重新导入的其余铜。用新的输出目录执行：

```bash
source scripts/env.sh
python -m scripts.prepare_protected_seed board.dsn board.ses --spec blind_spec.json --outdir protected-replay
```

载入结果的独立复查包括布通、物理间距、过孔以及受保护铜几何。固定铜通常省略于 FastRoute 的 SES 回写，应从 `system-fixed-source.ses` 恢复再检查候选板。

`octagonal-fanout` 变体把预布 GND 过孔的方形 DSN 保护区替换为保守外切八边形。它保留原保护圆、原层覆盖和全部实际铜几何，仅释放方形四角；不是缩减制造间距。实现、连续几何验证及实测结果见 [实验记录](optimization-octagonal-fanout.zh-CN.md)。本变体尚未获晋升资格，默认稳定行为仍使用旧方案。

```bash
source scripts/env.sh
python -m scripts.optimize_pcb run \
  --label octagonal-fanout \
  --variant octagonal-fanout \
  --hypothesis '保留原保护半径与层覆盖，以外切八边形释放方角，验证细间距逃线改善且逐板不退步'
```

每板目录新增 `fastroute_primary.log`、适用时的 `fastroute_individual.log`、`freerouting.log`，以及 `router_processes.json`。日志保留原 stdout/stderr；超时也保留已输出内容，退出码记为 null，并明确标注超时。路由器本身的线程异常、进程超时与板级 DRC/LVS 失败应分别判断。不能把崩溃引擎的未完成输出当作一次有效路由结果；同时也不能以次要比较引擎崩溃否认主引擎已有的板级审计证据。
FastRoute 自行达到内部时限后可能保存最佳阶段并返回 0。可识别的进程日志另外记录 fastroute_progress，包括已报告的工作迭代数、内部限时告警及告警以前的报告数，分别保留外层 timed_out 和退出码。未知格式不推断迭代或截止状态。

## 双面布局恢复候选

`two-sided-recovery` 在常规摆放和既有四种整板恢复均耗尽后，才尝试分别检查两个板面的外壳、焊盘和钻槽。允许自动换面的器件必须是未指定侧面、没有钻孔、只有两个独立顶层 SMD 焊盘的器件，并排除 RF 及已声明差分网端点。显式侧面与固定接口保持原约束。铜与板边维持 0.50 mm，外壳边界、通孔双面冲突与机械禁布区分别检查。实际侧面写入 `placement_side_decisions.json`，源规范保持原样。

候选用统一变体运行全量七板回归。密封批次只有在此前产物确实因布局耗尽而不完整时才可用该变体整批重测，并须出示上一轮冻结哈希。重测继续单独记录，板和参考身份仍按整批冻结流程处理。[盲测流程](holdout-cohorts.zh-CN.md)

首次候选将常规布局中的自动换面全部推迟到了恢复阶段。七板轮次用时 2351.059 秒，230 项 pytest 均通过，耗时 80.46 秒。Case 1–4 和 11 的比较指标与基线一致。Case 5 进入双面恢复后，未完成连接由 9 增至 29，独立 LVS 开路由 9 增至 25，电容距离代理由 6.884 增至 8.307 mm。Case 10 耗尽了全部布局尝试。该候选未晋升，密封批次重测未启动。轮次的源码归档和七个案例的 259 个产物文件已复核哈希。[失败轮次清单](../artifacts/optimization/runs/20261120T043644201468Z-typed-two-sided-placement/manifest.json) · [比较结果](../artifacts/optimization/runs/20261120T043644201468Z-typed-two-sided-placement/result.json)

兼容候选先复核常规布局成功时的侧面、包络、钻孔、铜距和机械禁布。合格布局原样保留，未满足约束才进入整板重排。固定接口与边界的已知冲突单列，继续由最终门禁判断。普通成功、布局耗尽和几何验证拒绝的原因写入 `placement_legacy_validation.json`。七个已冻结基线的几何复算通过，其中 Case 5、10 的 4、16 个合法自动背面器件均可保留。

机械审计及 WebGL 共用实际板厚、架高和器件高度的 Z 区间。人工对照从 KiCad 实际板面与姿态恢复包络，求解器底面包络按局部 X 镜像。旧版盲输入若无法确定外部底面不对称包络的镜像方向，仍记为未核实。失败轮次可独立校验日志和产物哈希，基线资格仍要求完整轮次。

兼容轮按用户指示停止。已记录完整的 pytest 日志，247 项通过，耗时 81.65 秒。Case 1–5 的板级证据和 Chromium 结果已完成，其中 Case 5 回到未完成连接 9、独立开路 9、间距 0，固定接口铜距仍为 0.30 mm。Case 10 的求解在路由阶段停止，Case 11 与两个密封批次均未启动。原清单保留停止时的状态。独立收据记录了停止时间、已完成的五块板和所有已产生文件的哈希。当前基线仍由先前完整的七板轮次提供。[停止收据](../artifacts/optimization/runs/20261120T093429914289Z-legacy-first-two-sided.stopped.json) · [完整 pytest 日志](../artifacts/optimization/runs/20261120T093429914289Z-legacy-first-two-sided/pytest.log)

## 独立核对制造钻孔

`fabrication_drills_match` 逐项核对 KiCad 板与原生 Excellon 输出中的 PTH、NPTH、过孔和直槽，比较刀具直径、坐标和出现次数。报告保留缺孔、额外孔、镀层分组冲突和未支持的孔型。`--y-flip-mm` 采用原生导出坐标变换 `(x, H - y)` 中的板高 `H`。比较精度为导出的五位毫米小数。可从原始板文件及两份钻孔文件独立复算：

```bash
source scripts/env.sh
python -m scripts.verify_fabrication_drills routed.kicad_pcb PTH.drl NPTH.drl --y-flip-mm 19
```

KiCad 9 的独立镀孔与非镀孔文件也可使用此入口。已验证的子集为 FMAT,2、公制绝对坐标、显式小数、圆孔或单段直槽，以及明确的文件镀层声明。使用 KiCad 绝对原点且未镜像 Y 时，指定 `--y-flip-mm 0`。工具先检查头部、刀具选择和钻孔条数，在内存中把 G90 移到头部结束符前，并将 G85 直槽转换为起止点相同的单段 G01 切削指令。解析后逐项核对圆孔和直槽的类型与顺序。摘要仍按原始字节计算。该子集遇到增量坐标、隐式小数、多段铣削、圆弧槽或声明矛盾时返回 UNKNOWN。

退出码 `0` 表示钻孔匹配，`1` 表示发现差异，`2` 表示无法完成读取或测量。零孔层仍需完整的 XNC 头、单位和程序结束标记。活动基线和局部输出预布线候选的 14 组冻结板文件均匹配。从活动基线的 Case 5 的 NPTH 副本删除一个孔后，工具定位到缺失的 3.30 mm 安装孔，坐标为 `(6.34150, 15.21500)` mm，并返回 `1`。

优化器从实际归档板、两份原生钻孔文件和本轮输入的板高计算 `fabrication_drills`。候选需要独立核对结果为 `PASS` 才有资格晋升。此核对发生在路由结束后。证据记录纳入测量的原始文件哈希，优化器据此与最终清单逐项比对，并在晋升前复核归档完整性。

## 独立核对镀通铜盘

```bash
source scripts/env.sh
python -m scripts.verify_fabrication_lands routed.kicad_pcb gerbers/ --y-flip-mm 45 > lands.json
```

`--y-flip-mm` 取本轮 `effective_spec.json` 中的 `board_outline_mm.height`。命令从保存的 KiCad 板读取镀通焊盘和贯通过孔，检查原生求解器 Gerber 的铜层、图元形状、坐标及正负极性，并记录输入文件的 SHA-256。相接走线或大块覆铜无法替代预期的铜盘图元。退出码 `0`、`1`、`2` 分别对应 `PASS`、`FAIL`、`UNKNOWN`。条件铜层、非贯通孔和无法解析的图元会产生可定位的证据问题。

独立核对可诊断已封存的旧制造包。其结果供 CAM 检查使用，后续生产导出或晋升门禁的调整需另外验收。

## 偏心焊盘验收范围

从 KiCad 保存板读取时，焊盘位置锚定孔，`(drill ... (offset ...))` 移动铜盘。旧盲输入及求解器的几何路径曾把同一个偏移用于孔。原生 KiCad 对照证实，该差异可让实际短路通过旧 LVS。

盲求解、项目 CAM 写出和通用 LVS 对非零偏移报告具体器件和焊盘，并拒绝继续。直接导出保存板的 DSN 拒绝偏心导电焊盘，非镀通安装孔的禁布区按实际孔锚点生成。独立差分测量遇到偏心端子时返回 `UNKNOWN`。省略偏移或明确填零的输入沿用原流程。独立钻孔和铜盘命令可以分别核对保存板的孔和铜盘。恢复端到端支持时需统一盲输入的坐标含义，迁移 DSN、LVS、CAM 和预览，再用 KiCad 原生导出与 DRC 核对正反面和旋转长槽。

## 从归档补齐缺失的内层铜盘

对已完成的四层项目求解器制造包，提供原轮次清单、保存板和该板的原 Gerber、Excellon 文件。目标目录必须不存在。该命令与布线及候选选择无关。

```bash
source scripts/env.sh
python -m scripts.complete_fabrication_lands <轮次目录>/<案例编号> <轮次目录>/manifest.json <新目录>
```

命令先按清单逐字节核对板、有效规格和全部制板文件，验证钻孔及板框，再对内层明确缺失的铜盘逐一复制同一焊盘或过孔在已验证外层的图元。原有图元几何及正负极性按原顺序对账。外层异常、已被后续极性清除的铜盘、歧义图元及无法核验的源文件都会中止。输入清单提供归档来源和文件摘要，应使用所选原轮次的可信清单。

新目录包含保存板副本、制板文件和 `receipt.json`。有补盘时只改变需要补盘的内层 Gerber，钻孔、外层铜、阻焊、钢网和丝印沿用原字节。回执列出源清单和输入输出文件的 SHA-256、四层铜盘与钻孔结果，以及内层实际铜边距。回执的 `PASS` 表示铜盘与钻孔证据一致。布线、净距、覆铜连接、机械包络和装配仍按各自的工程要求验收。

归档后可提供同一份可信原轮次清单，重新核对完成包。复查从原案例目录和完成包读取实际文件，校验回执的输入输出摘要，再测量四层铜盘、两份钻孔、板框和内层铜边距。内层图元的顺序、坐标、光圈和极性必须保留，只能追加由原外层验证的缺失铜盘。即使有人同时更新回执中的文件摘要，额外图元或更换的光圈也会被拒绝。复查不改写任何输入文件。

```bash
source scripts/env.sh
python -m scripts.verify_completed_fabrication_lands <已完成包> <原案例目录> <原轮次>/manifest.json
```

退出码 `0` 表示重新测量与回执一致，报告包含回执 SHA-256。退出码 `1` 表示 `REJECTED`，报告指出发生差异的字段、文件或几何层。移动原案例目录时保留原编号作为目录名，例如 `case5`。将复查报告和其他说明文件保存在补盘包之外。[Case 5 复查与事后替换对照](../artifacts/optimization/diagnostics/20261211-offline-cam-receipt/README.zh-CN.md)

### 保存覆铜分裂诊断

`python -m scripts.compare_reference_pours before.kicad_pcb after.kicad_pcb --net GND` 和逐板优化报告在可测量层提供 `fill_topology`。先合并共边分片。一个原区域与多个新区域内部有面积交集时，`splits` 给出原区域边界、对应新区域数量、最小新区域面积和位置。`merged_regions` 统计与多个原区域有面积交集的新区域数。仅边界接触不计为保留下来的铜。仅比较指定网络在该层保存的覆铜，跨层电气连接和实际回流路径需另行验证。

### 非金属孔与直线走线的独立间距检查

```bash
source scripts/env.sh
python -m scripts.verify_npth_tracks routed.kicad_pcb --min-clearance-mm 0.25
```

示例中的 0.25 mm 是显式筛查值。实际使用时按项目要求指定，不能据此推定板厂能力。命令对保存板中的圆形、长槽非金属孔和所有铜层直线段计算有符号间距。孔轴到有限线段的最短距离扣除孔半径和半线宽，负值表示相交。JSON 保留输入摘要、最小间距以及每处违规的孔轴、层和走线端点。

退出码 0 表示该项通过，1 表示存在实测违规，2 表示证据不足。没有可测量对象、缺少尺寸或含走线圆弧时不能通过。存在实测违规时仍报告失败并保留覆盖限制。该命令不检查金属化孔、过孔、覆铜或焊盘铜，不改变优化基线或制板验收状态。

### 保存板上的非金属孔与电气连通性

独立复查先核对路由器的钻孔前开路清单，再从每层已保存的铜形状中扣除非金属圆孔和槽孔，重新检查各网络的端子连通分组。优化指标使用 `serialized_electrical.lvs_opens` 的扣孔后结果，`nominal_lvs_opens` 保留扣孔前的测量。即使 `mismatches` 为空，也要检查最终状态。原短路和射频禁布区证据仍按扣孔前铜形状保留。

这里只扣除名义孔形，没有附加板厂净距。分别用内接、外接多边形计算连通分组，结果不一致、非金属孔切到端子或过孔、孔径缺失时，保存板复查返回 UNKNOWN。路由器内部搜索仍沿用原有测量。旧报告的布通数不能直接当作扣孔后的通过数。余铜是否满足净距、载流及加工要求需另外验证。
