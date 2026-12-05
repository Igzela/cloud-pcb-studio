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

2026 年 11 月 22 日晋升的七板回归产物使用 `dense-escape-repair`。命令省略 `--variant` 时使用 `stable`。优先级见[项目路线图](project-roadmap.zh-CN.md)。首个电源语义实验可单独复现：

```bash
source scripts/env.sh
python -m scripts.optimize_pcb run \
  --label supply-semantics \
  --variant supply-semantics \
  --hypothesis '依据层级电压标签和有类型的供电脚补齐电源规则，不推定未知载流能力'
```

每块板统一应用同一变体。推导依据只来自盲规范的电压标签、引脚类型/功能和明确电气需求。显式需求优先；参考、开关和接地引脚不因 `power_in` 类型就被加粗；显式高速/差分约束也不会被隐式电源推导覆盖。源 JSON 不改写，实际消费的规范和逐项依据保存在每板 `effective_spec.json`、`electrical_derivations` 中。未知电流仍为未知。

中断后可在原 `run` 命令加 `--resume-from artifacts/optimization/runs/<轮次目录>`，并使用与原轮次一致的源码、套件、选板、变体、预算、工具链和基线。求解器退出码为零、源码和输入复核通过后，流程将原始文件清单与 SHA-256 原子写入轮次清单，此时该板标为 `solver_complete_review_pending`。完成浏览器检查和独立审计后，流程再次比对原始文件哈希并更新同一条记录。

恢复时新建轮次目录并重跑完整 pytest。对于已有 `complete` 或 `solver_complete_review_pending` 检查点的板，流程校验来源、输入及产物后复制原始求解文件。复查抛出异常时，原轮次保留 `failed` 状态、失败报告、完整归档和复查前的原始文件哈希。此类板须同时核验两份清单和求解退出码，才能复用原始文件。没有已写入清单的检查点时，即使目录中已有求解报告，也要重新求解。所有候选板都在新目录生成浏览器报告、独立指标和基线比较，再执行全量晋升判定。新清单记录来源清单的哈希与逐板复用路径。原始产物或来源证据有变动时，恢复检查报错。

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
2. 每板都有完整、相互一致的审计证据和通过的离线浏览器检查。每块候选板的制板铜图都须通过镀通铜盘验收。
3. 逐板未布通、独立开短路、真实间距、Via-in-Pad、最小走线宽度、所需 Gerber 层、孔环、双面丝印、板边铜距、RF 和机械证据均不退步。过去通过的门禁不得变失败。当前基线的 11 个 Gerber 层均通过解析，并附有 PTH 和 NPTH 两份 Excellon 钻孔文件。
4. 电容距离代理值、地填充不足量及保存板的逐层参考铜面积均须保留。线长仅在前后两板均完整布通且 LVS 无开短路时比较。
5. 至少有一项实际改善。指标相同不能凭“又跑了一轮”晋升。

不存在总平均分抵消单板失败的通道。当前策略是较严格的逐板 Pareto 判定：如果一个改动需要质量取舍，它会被保留为未晋升候选，并列出取舍，不能擅自放宽已有门禁。

`eligible_for_baseline` 表示迭代基线资格。`hard_gates_passed` 只表示已有硬门禁。工程验收保留为 **未认证**：本流程不能凭网级长度代理值证明端到端 SI，不能凭默认宽度证明未知电流的 PI/温升，也不能替代独立人工参考线长比较和厂家外壳尺寸。即使一轮比上一轮好，也不意味着已经达到 8–8.5 成目标。

板级报告的 `terminal_nets` 逐项核对盲规范和保存板的器件编号、焊盘编号与网络，保留同号实体焊盘的重复次数。遗漏、增加或更换网络会分别列出缺项和额外项。保存板网表矛盾或无法读取时记录为 `UNKNOWN`。这两类证据都阻止晋升，铜几何开短路仍由独立 LVS 检查。

晋升比较还从两版独立 LVS 的原始记录提取 `lvs_open_nets`。即使开路总数持平或下降，基线中没有开路的网络在候选中出现开路也会阻止晋升。缺少网络名称、名称重复或名单与开路数矛盾均视为证据问题。

## 过程完整性

- 注册表 `benchmark_case/optimization_suite.json` 固定数据集、输入哈希 和历史基线哈希。Case 1–5、10–11 共七块板用于回归。Case 10–11 完成整组冻结和人工参考对比后加入，沿用解封前产物作为基线。Case 6–9、12–13 保持密封。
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
    reference_pour_comparison.json  从基线和候选的保存板重测逐层参考铜
    metrics.json
  result.json            逐板指标、退步、改善、下一步任务
  review.md
  review.html
  manifest.json          输入/源码/逐板产物/证据哈希与最终状态
```

只筛选某些回归板时可用 `--cases case3,case4`，但这种轮次不能晋升基线。`--case-timeout` 是每板求解进程的外层超时，默认 900 秒，不改变引擎内部的规则或逐案例路由预算。失败输入/失败板也必须保留，不通过换板绕过。

`primary-route-budget` 在 `dense-escape-repair` 基础上，将所有板的首次 FastRoute 尝试设为总计 130 秒、每个优化阶段 85 秒。独立调长候选、密集逃线候选、检查回放、FreeRouting 对照和整板超时沿用原配置。固定 DSN 的 Case 4 对照使用这一预算后得到与活动基线逐字节一致的主路由 SES。该对照只覆盖主路由，整板的回写、修复、制造导出和七板比较仍需完整运行。轮次实验键包含变体和源码摘要，实际命令写入每板的 `router_processes.json`。

`primary-and-micro-route-budget` 在此基础上，为符合现有细间距微逃线条件的所有 FastRoute 尝试设定 145 秒引擎总预算。子进程超时为 160 秒，默认整板超时为 900 秒。固定 DSN 的 Case 5 单核对照中，120 秒重现了两处未布通的 SES，145 秒复现了活动基线的一处未布通 SES。CPU 亲和性不受限的 120 秒和 145 秒对照均复现一处未布通。最终效果以完整七板回归的独立连通性、差分、覆铜和制造证据为准。

## 复核导出板的参考铜

用同一坐标系中的两块 KiCad 板比较指定网络已保存的覆铜，例如检查 In1 填充改善时顶层参考铜的变化。

```bash
source scripts/env.sh
python -m scripts.compare_reference_pours baseline.kicad_pcb candidate.kicad_pcb --net GND --layer In1.Cu --layer F.Cu
```

省略 `--layer` 时核对两块板中该网络声明的铜层。工具逐层合并同网覆铜，给出实际面积、增减总量和最大三个变化区域的坐标。缺失、未填充或无效的多边形会产生 `UNKNOWN`，退出码为 `2`。该比较仅覆盖文件中保存的填充多边形。回流连通、阻抗和制造验收仍以各自的工况及证据核对。

优化轮次的 JSON、Markdown 和 HTML 分层展示保存板参考铜的净变化、新增和移除面积，支持从每块板跳转到完整测量文件。面积相抵时仍分别显示增减，证据缺失或多边形无效的层显示 `UNKNOWN`。主表中的求解器 In1 地填充百分比有独立列名。

完整轮次和选板轮次都会随候选保存同样的对照，选择活动基线板的参考地网。晋升比较使用同一份独立测量，以报告精度的六位小数比较各层净面积（mm²）。一层的面积增加无法抵消另一层损失，参考铜面积增量单独记录。已可测量的层失去证据、候选填充或板文件无效，均阻止晋升。历史基线原有的测量缺口保留为 `UNKNOWN`，两侧证据各自报告。旧轮次保留原始判定。

重放两轮七板产物，六板各层均可测量。Case 11 的顶层地铜在两轮均有一个自相交多边形，顶层标为 `UNKNOWN`，其余三层保持测量。由冻结板的实际走线重建覆铜后，导出前多边形有效。统一采用六位小数后，几何差异面积为 0.000136 mm²，所测顶层多边形均合法。[七板重放](../artifacts/optimization/diagnostics/20261128-reference-pour-replay/comparison.json) · [导出精度对照](../artifacts/optimization/diagnostics/20261128-reference-pour-replay/case11-precision-replay.json)

## 后续优化顺序

先解决真实短路、间距与开路，再推进去耦和拥塞协同布局、完整多通道模板、差分端到端路径测量与耦合验证，随后补齐电流/热约束和有依据的厂家外壳尺寸。固定接口与制造门槛的冲突应作为输入工程变更处理，不能伪装成算法已修复。

保存地铜时，每层的共享切线使用相同精度。四位小数能保持有效铜环、孔洞及独立铜岛时沿用四位，否则重试 KiCad 支持的六位小数。两种精度都无法保持拓扑时，轮次记录求解失败。该步骤处理 KiCad 文件中的覆铜坐标，保留原始铜模型、布线和制造规则。[KiCad 坐标规范](https://dev-docs.kicad.org/en/file-formats/sexpr-intro/index.html#_board_coordinates)

七板冻结走线重建后，独立解析均获得四层地铜证据，Case 11 顶层与未舍入铜的异或面积约 0.000136 mm²。原生兼容性修复前，KiCad 9.0.2 无法加载重建板及两个旧板对照。[七板重建](../artifacts/optimization/diagnostics/20261128-case11-zone-serialization/seven-board-topology-serialization-replay.json) · [原生导出对照](../artifacts/optimization/diagnostics/20261128-case11-zone-serialization/native-gerber-export.txt)

通用求解器保存地铜和电源岛时采用 KiCad 默认的多边形填充模式，并显式标记保存的多边形已是铜面。KiCad 9 会拒绝旧文件中的 `(mode solid)`。只删除该字段会触发旧格式的转换，把轮廓向外扩大半个最小铜宽。本修复同时保留保存铜面的实际边界。[KiCad 9.0.2 解析器](https://github.com/KiCad/kicad-source-mirror/blob/9.0.2/pcbnew/pcb_io/kicad_sexpr/pcb_io_kicad_sexpr_parser.cpp#L7240-L7266)

七板冻结文件的副本仅更改这两个格式字段后，KiCad 9.0.2 均可加载。按 KiCad 的 1 nm 坐标单位复核，32 个网与铜层组合的铜面差异面积为零。独立覆铜拓扑复核仍单独记录。历史 Board 1 文件还有内层覆铜记录与反焊盘问题，需另行验证。[原生解析对照](../artifacts/optimization/diagnostics/20261128-native-kicad-zone-format/cli-status.json) · [七板铜面复核](../artifacts/optimization/diagnostics/20261128-native-kicad-zone-format/seven-board-native-fill-audit.json)

每轮任务来自真实报告；按任务类别选通用改动，补独立测试，完整运行上述流程，再依据证据决定是否保留。这就是持续优化的工作单元。

状态 `complete` 和进程退出码 0 表示本轮完整执行，不表示候选达标或应晋升。自动化消费者必须读取 `decision.eligible_for_baseline`、`decision.regressions`、`decision.invalid` 和 `last_run.json` 的 `promoted`；不能仅凭退出码或绿色测试把 PCB 判为合格。

## 最小走线宽度

独立遍历 KiCad 板中的线段和圆弧，读取实际序列化宽度。单板检查可指定适用的门槛。

```bash
source scripts/env.sh
python -m scripts.verify_trace_widths routed.kicad_pcb --min-width-mm 0.100
```

报告包含实测最小线宽和每处违规的网络、铜层、坐标与宽度。退出码 `0` 表示线宽通过，`1` 表示测得违规，`2` 表示证据不足或无法读取。直接求解将 0.100 mm 最低线宽门禁及实测证据写入 `blind_run_report.json`。七板比较从基线和候选的板文件重测该下限，并核对任何已声明的线宽门禁。更严格的网类要求及供电载流与温升需另行验证。

## 制板铜图中的镀通铜盘

求解器从最终写盘的 `routed.kicad_pcb` 和 `gerbers/` 独立核对镀通孔及过孔的逐层铜盘。`blind_run_report.json` 记录 `plated_lands_match_gerbers` 门禁、各层匹配数、缺陷位置和输入 SHA-256。

优化轮次读取保存的板和铜图重新计算结果，再和候选报告核对。历史基线直接按原始文件重测，已证实的缺盘计为失败，补齐后计为改善。候选出现缺盘、文件缺失、证据不完整或报告与实物不符时，晋升判定会列出阻塞项。实际电镀与成品孔质量仍需制造检验。

每块候选的检查点须包含板文件和四张铜图。清单中的这五个文件及 SHA-256 必须与独立审计实际读取的文件完全一致。审计后改变或移除任一文件会使该检查点失败，无法用于续跑或晋升。晋升前还会复核完整清单及全部文件。

## 差分端到端几何长度

从 KiCad 板和盲规范独立复核已声明差分对。工具按网表定位端点，以各铜层的走线中心线和叠层中的过孔段建立几何路径。报告每路长度、端点对齐引入的误差上界，以及与 `max_skew_mm` 比较的范围。额外支线不计入端到端长度。

```bash
source scripts/env.sh
python -m scripts.verify_differential_paths routed.kicad_pcb --spec blind_spec.json
```

退出码 `0` 表示所有已声明长度差条件通过，`1` 表示至少一个差分对超限，`2` 表示证据不足或无法读取。端点歧义、缺失叠层、多个中心线路径、覆铜承担的连接或未支持的走线类型均保留 `UNKNOWN`。结果覆盖几何长度。实际时延、阻抗和串扰另行验证。

候选比较阶段从活动基线和候选的原始 KiCad 板重新测量。已测到的差分路径缺失会阻止晋升，超过长度差要求的部分若在测量误差范围以外明确增大，也计为退步。基线为 `UNKNOWN` 的差分对保留测量缺口，复查任务列出可定位的原始原因。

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

退出码 `0` 表示钻孔匹配，`1` 表示发现差异，`2` 表示无法完成读取或测量。零孔层仍需完整的 XNC 头、单位和程序结束标记。活动基线和局部输出预布线候选的 14 组冻结板文件均匹配。从 Case 5 候选的 NPTH 副本删除一个孔后，工具定位到缺失的 3.30 mm 安装孔，坐标为 `(6.34150, 15.21500)` mm，并返回 `1`。
