# Cloud PCB Studio 研发交接

## 2026 年 12 月 2 日 · 首轮路由预算对照

统一变体 `primary-route-budget` 的 Case 4 单板对照已完成。428 项测试通过，首次 FastRoute 约 88 秒生成与活动基线逐字节相同的 SES。板级线长实测为 3226.585 mm，复现活动基线，解决上轮增加的 8.232 mm。四层各匹配 424 个镀通铜盘，独立 LVS 零开路，原机械包络证据缺口仍在。全部 51 个逐板文件和轮次证据通过清单哈希核对。[单板报告](../artifacts/optimization/runs/20261202T054901157273Z-primary-route-budget-case4/review.md)

全量七板回归已结案。续跑复用前六板的 376 个文件并逐板复审，重新求解 Case 11，428 项测试用时 94.75 秒。七板铜盘均通过，共匹配 5,596 项，440 个逐板文件及轮次证据通过哈希复核。Case 4 的线长再次为 3226.585 mm，四层参考铜面积逐层一致。全部五项退步均出现在 Case 5，包括未布通和独立 LVS 开路各从 1 增至 2、两组差分长度差增大、地铜填充不足量增加。另有一组原可测差分路径变为 `UNKNOWN`。候选未晋升。[最终报告](../artifacts/optimization/runs/20261202T120947127072Z-primary-route-budget-resumed/review.md) · [预算变体 PR #25](https://github.com/Igzela/cloud-pcb-studio/pull/25)

Case 5 的微逃逸输入和参数在三个归档中相同。首轮用时由集成轮次的 67.00 秒增至 77.73 秒，后续两次从约 48.4 秒降至约 38.5 秒，均受同一个 120 秒总时限截断。原开路闭合，新增 `/M3_N` 和 `/LED0` 两处开路，前者使一组已知差分路径变为 `UNKNOWN`。[输入哈希、开路分组和分阶段计时](../artifacts/optimization/diagnostics/20261202-primary-route-budget/case5-wall-clock-comparison.json)

固定微逃逸输入的六次试跑复现了这组差异。默认 CPU 亲和性下，两档时限得到相同的一处未布通 SES。固定在 CPU 0 后，120 秒墙钟模式复现两处未布通的 SES，145 秒墙钟和计数模式均复现一处未布通的 SES。阶段总时限在计数模式中仍开启。整板候选使用 145 秒微逃逸预算时继续保留 160 秒子进程和 900 秒整板上限，独立复查差分、覆铜和制造门禁。[六次原始路由对照](../artifacts/optimization/diagnostics/20261202-case5-micro-timing-matrix/README.md)

统一候选变体 `primary-and-micro-route-budget` 的正式 Case 5 整板试跑已完成，434 项测试通过。实际微逃逸命令使用 145 秒，全流程用时 743.131 秒。独立 LVS 保留活动基线的一处开路，铜盘通过并匹配 548 项，四层参考铜面积与基线一致。九组差分仍超限且都有可复核的端到端路径。板级比较没有退步或证据缺口，89 个逐板文件和轮次证据通过哈希核验。[中断实物对照](../artifacts/optimization/diagnostics/20261202-interrupted-micro-budget-audit/README.md) · [单板报告](../artifacts/optimization/runs/20261202T165827398455Z-primary-micro-budget-case5-restart/review.md)

同一配置的七板回归已完成。434 项测试通过，用时 91.92 秒。七板铜盘均通过，共匹配 5,580 项。440 个逐板文件、冻结源码、输入和轮次报告通过哈希核验，独立复核还核对了各板和四张铜图是否与实际读到的文件一致。Case 4 复现 3226.585 mm 线长，Case 5 复现单板试跑的微逃逸 SES、差分测量和全部已比较数值。两板的四层参考铜面积均与活动基线一致。六板独立 LVS 零开路，Case 5 保留已知的一处开路，九组差分路径可测且仍超限。[七板报告](../artifacts/optimization/runs/20261202T171538050000Z-primary-micro-budget-full/review.md) · [独立哈希复核](../artifacts/optimization/diagnostics/20261202-micro-budget-completed-round/integrity-receipt.json)

正式比较记录七项铜盘改善和两项线长退步。Case 3 从 1123.486 增至 1131.289 mm，Case 10 从 1618.220 增至 1618.302 mm。候选未晋升，活动基线仍为 `20261122T134458373666Z-exact-geometry-and-micro-escape`。Case 10 的 In2 地铜净少 1.459022 mm²。Case 11 的历史基线顶层多边形自交，层级证据保持 `UNKNOWN`，其余三层面积与基线一致。[清单和最终判定](../artifacts/optimization/runs/20261202T171538050000Z-primary-micro-budget-full/manifest.json)

Case 3 的四份归档使用同一输入、同一参数和 110 秒引擎时限的密集区独立候选，产生三个不同的 SES，原生路由器和保存板上的线长一致。四轮所选模式与优化起始分相同，均因总时限在第一遍优化时提前停止。当前微逃逸预算未用于该调用。FastRoute v0.1.14 的计数模式只改变板内布线计时，仍允许墙钟时限中断优化。固定候选数之后，补充的贪心优化也有墙钟预算。后续先用限时原始布线与跳过优化的对照定位变化，再验证固定候选数能否稳定输出。[四份固定输入对照](../artifacts/optimization/diagnostics/20261202-case3-dense-route-variance/comparison.json) · [优化阶段日志](../artifacts/optimization/diagnostics/20261202-case3-dense-route-variance/optimizer-stage.json) · [FastRoute v0.1.14 固定源码](https://github.com/parisxmas/fastroute/blob/19c3b75322da6a0dc2f87a616fc0afe34a98f07e/crates/fr-engine/src/pipeline/optimizer.rs)

Case 10 的四份归档使用相同的密集区 DSN、调长输入和求解参数。四轮第一遍优化结束时均为 622.87，均在第二遍触及优化阶段时限，当前轮次最终优化分为 626.52，前三轮为 622.87。当前原始 SES 已不同，保存板线长则略有增加。原生优化分仍需与保存板指标分别比较。[Case 10 固定输入与阶段日志](../artifacts/optimization/diagnostics/20261202-case10-dense-route-variance/comparison.json)

Case 3 固定输入的四次新对照均完成。关闭优化时，默认和单核约束下的 SES 相同，原始线长 1122.4520 mm。单遍、96 个候选时，两种 CPU 亲和性也生成同一 SES，原始线长 1111.1508 mm。回写板实测 1111.152 mm，比活动基线短 12.334 mm，独立 LVS 零开短路，线宽、铜盘和钻孔检查通过。In1 地铜净少 0.683815 mm²，仍保留为实验样板。存档 SES 对照复现当前保存板，删线对照检出预期的开路。[固定候选数与保存板复查](../artifacts/optimization/diagnostics/20261202-case3-count-budget/README.md)

Case 10 在默认和单核约束下也生成同一份 96 候选 SES。相较 110 秒对照，原始线长由 1610.2607 降至 1588.6675 mm，过孔由 115 增至 121。两个原始候选均还有三处未布通，Case 10 的整板直接修补和精确焊盘回放仍待执行。[Case 10 固定候选数对照](../artifacts/optimization/diagnostics/20261202-case10-count-budget/README.md)

并行修复了独立复查抛出异常后无法复用已核验求解产物的流程缺口。保留失败报告、完整归档和复查前的原始摘要，恢复前核验三者并重新审计。82 项工作流测试通过，另一次独立运行通过 11 项聚焦测试。Case 5 闭合样板的逐层铜图归因也已归档，In2 净损失 17.361658 mm²。[恢复草稿 PR #27](https://github.com/Igzela/cloud-pcb-studio/pull/27) · [Case 5 铜图归因](https://github.com/Igzela/cloud-pcb-studio/blob/e6ff956/artifacts/optimization/diagnostics/20261202-case5-clearance-attribution/README.md)

当前 Case 3 保存板的顶层参考地铜净少 14.346093 mm²，In1 地填充不足量与基线相同。独立报告改动将各铜层的新增、移除、净变化及 `UNKNOWN` 直接带入轮次 JSON、Markdown 和 HTML。65 项测试通过，另核对了三个历史整板归档的九份输入，覆盖净变化为零、跨层不一致和旧版 Case 11 顶层自交。[报告草稿 PR #29](https://github.com/Igzela/cloud-pcb-studio/pull/29) · [当前 Case 3 保存板覆铜](../artifacts/optimization/runs/20261202T171538050000Z-primary-micro-budget-full/case3/reference_pour_comparison.json)

求解退出后的原始产物也可单独登记检查点。恢复时从已核验的哈希清单复制原始产物，随后重新执行独立审计。75 项工作流测试覆盖审计中断、超时、文件变化及连续中断。此改动仍在独立草稿。[求解检查点 PR #27](https://github.com/Igzela/cloud-pcb-studio/pull/27)

2026 年 11 月 30 日。活动基线继续使用 `20261122T134458373666Z-exact-geometry-and-micro-escape`。七块公开回归板中六块完整布通，Case 5 尚有一处独立 LVS 开路。全部成果按主题保留在草稿 PR，综合验证源码和未完成轮次保留在 `work/pcb-verification-integrity`。[活动基线清单](../artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape/manifest.json) · [项目路线图](https://github.com/Igzela/cloud-pcb-studio/blob/work/pcb-local-output-preroute/docs/project-roadmap.zh-CN.md)

## 2026 年 12 月 1 日 · 制板铜盘门禁

12 月 2 日完成了 Case 1–5、10 和 11 的全量回归。两次中断后按原工具链、源码和输入复用前四板的 192 个文件并独立复审，重新求解后续三板。420 项测试全部通过，用时 105.58 秒。七板铜盘门禁全部通过，共匹配 5,632 项。归档中的 440 个逐板文件及完整轮次证据均核验哈希，另用 PR #24 的绑定逻辑核验了七组板文件与铜图哈希。[最终清单](../artifacts/optimization/runs/20261202T015124954249Z-integrated-cam-lands-completion/manifest.json) · [哈希复核](../artifacts/optimization/diagnostics/20261202-completed-cam-round/integrity-receipt.json)

正式比较发现八项改善，包括七板铜盘门禁和 Case 3 线长从 1123.486 降至 1115.612 mm。一项退步阻止晋升，Case 4 的线长从 3226.585 增至 3234.817 mm。六板独立 LVS 零开路，Case 5 保留已知的一处开路。整板硬门禁和工程验收状态详见轮次报告。[最终判定](../artifacts/optimization/runs/20261202T015124954249Z-integrated-cam-lands-completion/review.md)

候选检查点现在可将独立审计读到的板和四张铜图绑定到归档清单。80 项聚焦测试通过。真实 Case 1 制造包原样通过，审计后替换或移除内层铜图均被拒绝。改动在单独草稿提交，已完成的七板轮次使用原冻结源码，绑定逻辑用于独立的事后复核。[清单哈希绑定 PR #24](https://github.com/Igzela/cloud-pcb-studio/pull/24)

`9875bf2` 将独立铜盘检查接入求解和优化。候选报告必须与重新读取的 KiCad 板和铜图一致，且每块候选板实际通过铜盘检查。历史制造包按原始文件重测。`6f55b48` 校正旧测试按地网名筛选铜盘的预期，继续验证地平面隔离，并检查两个回流域的镀通铜盘都出现在声明的内层。修正后 96 项聚焦测试通过。[综合草稿 PR #23](https://github.com/Igzela/cloud-pcb-studio/pull/23) · [首次全量测试中止记录](../artifacts/optimization/diagnostics/20261201-integrated-cam-lands/initial-round.json)

冻结基线的 Case 3 在两张内层铜图各只匹配 76/183 个铜盘。使用同一块板重新导出后，四层均匹配 183/183 个。把修正版通过报告与旧铜图配对时，晋升复查判定失败。移走铜图后返回 `UNKNOWN`。[真实文件对照与 SHA-256](../artifacts/optimization/diagnostics/20261201-integrated-cam-lands/case3-workflow-replay.json)

优化入口完成七块活动基线板的制造包对照。原始包全部因缺盘失败，共缺 1,532 个，全部位于内层。修复版通过全部 5,584 项逐层匹配，逐板匹配结果和板文件、四张铜图的哈希已保存。这轮使用冻结板重新导出的铜图，完整求解回归单独进行。[七板复测记录](../artifacts/optimization/diagnostics/20261201-integrated-cam-lands/seven-board-workflow-replay.json)

Case 1 直接运行求解器后写出的四个铜层各匹配 122/122 个铜盘。优化入口重新读取这些文件后得到同样结果，审计证据一致。该次运行仍有一项机械包络门禁失败。[原始板、铜图和报告](../artifacts/optimization/diagnostics/20261201-integrated-cam-lands/direct-case1-cam.tar.gz) · [独立复查](../artifacts/optimization/diagnostics/20261201-integrated-cam-lands/direct-case1-recheck.json)

修正后全量回归的 420 项 pytest 全部通过，用时 108.71 秒。轮次开始重新求解七块板，目录为 `artifacts/optimization/runs/20261201T142710770436Z-integrated-cam-lands-regression`。沿用既有变体，单板上限 900 秒。中断后可在同一源码和工具链上为下列命令加 `--resume-from` 和该目录，核验后复用清单已完成的板。[全量测试日志](../artifacts/optimization/runs/20261201T142710770436Z-integrated-cam-lands-regression/pytest.log)

全量轮次中，Case 1 和 2 都通过铜盘门禁，四层分别各匹配 122 和 170 个。两板的已比较数值指标与活动基线一致。Case 1 仍缺机械包络证据，Case 2 仍有机械包络及 RF 门禁失败。

```bash
source scripts/env.sh
python -m scripts.optimize_pcb run --cases all --variant dense-escape-repair \
  --case-timeout 900 --label integrated-cam-lands-regression \
  --hypothesis 'Measure saved plated lands from independent solver and optimization re-reads. Recover missing inner-layer lands while preserving all routing metrics and existing hard gates.'
```

## 完成并验证的工作

| 工作 | 验证结果 | GitHub |
| --- | --- | --- |
| 镀通铜盘导出 | 七个冻结制造包共有 1,532 处内层铜盘遗漏。修复版与 KiCad 9.0.2 各通过 5,584 项逐层铜盘匹配。每板只改变两张内层 Gerber，其余 77 个文件逐字节一致。38 项聚焦测试通过。 | [导出修复 #21](https://github.com/Igzela/cloud-pcb-studio/pull/21) |
| 独立 Gerber 验收 | 保存的 PCB 与实际铜图分别读取。Case 3 修复包四层各匹配 184 个铜盘，删除一个实际铜盘时精确报告一项失败。22 项测试通过。独立入口为 `python -m scripts.verify_fabrication_lands`。 | [独立检查器 #22](https://github.com/Igzela/cloud-pcb-studio/pull/22) |
| KiCad 覆铜兼容 | 修正保存格式并保护舍入后的孔洞和连通性。七块旧版冻结板的格式对照中，32 个网与层组合在 1 nm 网格上等价。续跑后前五块板的 23 个网与层组合也与独立读取一致，各自成功导出四张原生铜图。 | [覆铜精度 #15](https://github.com/Igzela/cloud-pcb-studio/pull/15) · [原生格式 #17](https://github.com/Igzela/cloud-pcb-studio/pull/17) |
| 运行恢复与证据 | 支持未完成状态显示及哈希验证后续跑。实际重启后复用 Case 1–3 共 141 个文件，重新跑完 383 项 pytest，另从头求解 Case 4 和 5。 | [中断状态 #16](https://github.com/Igzela/cloud-pcb-studio/pull/16) · [续跑 #19](https://github.com/Igzela/cloud-pcb-studio/pull/19) |
| 旧版 Board 1 | 修复两个内层的反焊盘，按板的设计间距复查后铜间距违规及未连接均为 0。`J_RF` 和 `J_ACT` 的已保存庭院交叠 0.0726 mm²，实际装配间隙仍缺确切料号和图纸。22 条孤铜告警由共边分片触发，诊断副本用 KiCad 原生桥接轮廓保存后消除，真实间隙对照仍能触发告警。 | [实际内层覆铜 #18](https://github.com/Igzela/cloud-pcb-studio/pull/18) · [反焊盘与 DRC 证据 #20](https://github.com/Igzela/cloud-pcb-studio/pull/20) |
| 路由、制造与回归 | 补齐制造孔证据、GitHub 回归、受保护布线、差分端到端比较、最小线宽和分层参考铜报告。Case 5 已实现单板闭合对照，仍有参考铜与差分指标需要逐板保留。Case 2 的实验板已实现四层天线投影零铜且全部布通，线长仍较活动基线增加。 | [局部预布线 #7](https://github.com/Igzela/cloud-pcb-studio/pull/7) · [制造 #8](https://github.com/Igzela/cloud-pcb-studio/pull/8) · [CI #9](https://github.com/Igzela/cloud-pcb-studio/pull/9) · [保护 #10](https://github.com/Igzela/cloud-pcb-studio/pull/10) · [差分 #11](https://github.com/Igzela/cloud-pcb-studio/pull/11) · [线宽 #12](https://github.com/Igzela/cloud-pcb-studio/pull/12) · [参考铜 #13](https://github.com/Igzela/cloud-pcb-studio/pull/13) · [工程输入 #14](https://github.com/Igzela/cloud-pcb-studio/pull/14) |

## 已保存的四次回归尝试

| 轮次 | 已完成板 | 中断位置 |
| --- | --- | --- |
| [覆铜舍入首次](../artifacts/optimization/runs/20261128T043543481535Z-zone-fill-precision/manifest.json) | Case 1–2 | Case 3 |
| [覆铜舍入重试](../artifacts/optimization/runs/20261128T162012517700Z-zone-fill-precision-restart/manifest.json) | Case 1–3 | Case 4 |
| [原生格式首次](../artifacts/optimization/runs/20261129T022547620582Z-native-serialized-zones/manifest.json) | Case 1–3 | Case 4 |
| [环境重启后的续跑](../artifacts/optimization/runs/20261130T012722811412Z-native-zones-resumed/manifest.json) | Case 1–5 | Case 10 保留 87 个未验收文件。Case 11 尚未开始。 |

最后一轮的 383 项 pytest 用时 116.74 秒。Case 1–5 的原始板、Gerber、钻孔、求解器日志、浏览器检查、原生覆铜测量及逐板指标均已保存。Case 4 线长从 3226.585 增至 3237.298 mm。同一布线输入在本轮触及 FastRoute 的 110 秒上限，变化已出现在原始路由会话。Case 5 未完成连接和独立开路各从 1 增至 2，两组差分的长度差退步，且 Freerouting 对照未完成。候选保留作诊断，活动基线未变。[状态、退步及逐板证据哈希](../artifacts/optimization/diagnostics/20261130-closeout/checkpoint-status.json) · [Case 4 分阶段日志对照](../artifacts/optimization/diagnostics/20261130-closeout/case4-route-budget/comparison.json)

原清单中的 `running` 是写盘时的状态。对应进程随环境重启终止。保留原始清单字节以便核验和续跑，当前观察状态单独记录为 `interrupted`。Case 10 的文件用于定位中断位置，续跑时重新求解 Case 10 和 11。[最新快速定位日志](../artifacts/optimization/diagnostics/20261130-closeout/round-console/native-zones-resumed.txt)

## 接续顺序

1. Case 3 的固定候选数已实测保存板线长改善，In1 仍需调整。Case 10 在两种 CPU 亲和性下也复现同一原始 SES，但仍需直接修补和精确焊盘回放。优先验证保留连通性、逐层参考铜及差分证据的通用候选选择。[Case 3 对照](../artifacts/optimization/diagnostics/20261202-case3-count-budget/README.md) · [Case 10 对照](../artifacts/optimization/diagnostics/20261202-case10-count-budget/README.md)
2. 从 Case 5 冻结的闭合样板出发，锁定闭合目标和受保护走线，优先比较相邻支路及过孔对 In2 与其他三层的净占用。复测独立 LVS、网类线宽、铜距、参考铜有效连通和铜图。[四层地铜归因](https://github.com/Igzela/cloud-pcb-studio/blob/e6ff956/artifacts/optimization/diagnostics/20261202-case5-clearance-attribution/README.md)
3. 用真实 Case 1 执行求解结束后的中断演练。确认恢复过程复用已核验求解文件、重新执行浏览器与板级检查，并保留旧归档。[恢复草稿 PR #27](https://github.com/Igzela/cloud-pcb-studio/pull/27)
4. 继续评估独立铜图复查耗时和旧版 Board 1 的两处连接器包络。生产覆铜仍需分别验证铜面、孔洞及真实孤岛。新的泛化结论仍需单独的密封实验。[铜图解析复用 PR #26](https://github.com/Igzela/cloud-pcb-studio/pull/26)

Case 5 的后续修复可从已布通且保留差分几何的候选出发，保持网络换层关系，尝试小范围移动必要过孔并补接同层线段。用反焊盘并集面积筛选候选，再从保存板复测最小线宽、间距、连通、各层参考铜面积及连通性。已保存板的 In1 地铜仍差 1.067780 mm²。复用现有插件焊盘的实验在 In1 回收 0.429748 mm²，同时在底层损失 4.120945 mm²。逐层面积已能独立测量，参考铜连通性还需单独验收。[已布通候选对照](../artifacts/optimization/diagnostics/20261128-case5-led-bottom-bypass/corrected-vs-active.json) · [插件焊盘换层对照](../artifacts/optimization/diagnostics/20261128-case5-led-bottom-bypass/reference-pour-comparison.json)

更早的覆铜对照可在 `work/pcb-verification-integrity` 和原工具链上复用五板的 280 个已核验文件。原清单 SHA-256 为 `31220f0045e40c26d5642f575f90af08649f81745faa92be381b7b7a3c68251b`。

```bash
source scripts/env.sh
python -m scripts.optimize_pcb run --cases all --variant dense-escape-repair \
  --case-timeout 900 --label native-zones-closeout-resume \
  --resume-from artifacts/optimization/runs/20261130T012722811412Z-native-zones-resumed \
  --hypothesis 'Complete the interrupted native zone regression with validated checkpoints and unchanged source, inputs, and tools.'
```
