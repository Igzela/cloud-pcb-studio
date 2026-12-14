# Cloud PCB Studio 研发交接

活动基线为 `20261122T134458373666Z-exact-geometry-and-micro-escape`。冻结时按钻孔前口径为 6/7，主线扣孔复测为 5/7 无开路。研发证据按主题归档，较早的综合验证源码和未完成轮次保留在 `work/pcb-verification-integrity`。[活动基线清单](../artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape/manifest.json) · [项目路线图](https://github.com/Igzela/cloud-pcb-studio/blob/work/pcb-local-output-preroute/docs/project-roadmap.zh-CN.md)

## 2026 年 12 月 14 日 · 三孔与 GPIO 回接

[三孔筛查](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#三孔联合筛查与背面回接) 纳入 GPIO 背面保留端和表层引线，在移动半径 0.42、0.84、1.68 mm 下，先前四个 UNKNOWN 区域均被电源或表层条件排除。两档近似结果一致。仅针对当前重接拓扑，未证明全板无解。停止细分同批孔位，下一轮优先比较替代电源孔和多网联合改线。仍有一处开路和九对差分失败，未改生成器或冻结基线。

## 2026 年 12 月 14 日 · 双孔联合移动

[双孔区域与逐对象拆分](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#双孔连续区域与相邻网拆分) 在两种分辨率下均排除当前电源分叉方案和 12 种单对象释放。整组 LED0 的粗筛 UNKNOWN 经细分排除，整组 GPIO 仍有四个未知子区。下一步需保留 GPIO 两端并验证新过孔、表层引线、背面回接及两条既有信号路径。未生成新板，未晋级。

## 2026 年 12 月 14 日 · 延伸电源分支

[孔位边界、断端轨迹与负例](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#移动电源接点到下一分叉) 已保存。延伸到下一分叉后，U3-26 孔沿负 Y 的避障余量增至 0.276 mm，但该方向所测点均阻断 U3-27。八方向各组合计 70 点，16 和 64 段近似下分别有 26 和 25 点可让两条引线各自到达，均未恢复 U3-28。未改板。下一轮联合移动两个孔，保持电源重接及其他支路约束，优先核实负 Y 方向的信号通道。

## 2026 年 12 月 14 日 · Case 5 电源出口阻挡

[三对象组合和孔区移动复查](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#相邻引线孔和电源的联合阻挡) 表明，在现有七支替换方案中，为 U3-27 预留通道后，U3-26 正面引线或过孔各自足以阻挡 U3-28。两种分辨率、两种中间层下放宽到原候选孔区和焊盘边缘接触仍未恢复电源出口。新对照、既有电源和网格对照均通过。未改生成器，未新增布通板。下一步检查哪些保留铜限制了候选孔区，扩大重布范围时必须同时记录新增待接端点。

## 2026 年 12 月 14 日 · Case 5 绕孔路径方向与逐层参考铜

[五组搜索与验收证据](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#联合绕孔后的-45-路径与逐层地铜投影) 已保留。三档拐点偏移均剩 5 段，八和十六等分取点均把新增非 45° 段从 9 降到 0。后两组 In2 地铜损失分别降至 10.728 和 10.341 mm²，但 LAN1-14 在 B.Cu 的未覆盖面积都有增加，八等分还出现 15 µm 短段。投影仅作诊断。

五组均剩同一处开路、零短路、九对差分失败，原生间距问题未清。未晋级或改动生成器。延伸等宽共线邻段后，仅八等分存在短于线宽的新增直段。下一步沿用 open_feed_release 的 U3-28 电源阻挡反例，联合检查 U3-27 与 U3-28，避免把开路转移到邻网。等分搜索仍需约束逐层参考铜退步。

## 2026 年 12 月 14 日 · Case 5 联合绕孔

[研究脚本、逐项证据和复跑入口](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md) 已保存。Case 5 公开冻结板复制到临时目录，逐步进行多孔绕行、单孔绕行、折线搜索和邻线调整。扣孔后开路网络数 6 → 5 → 4 → 2 → 1，短路保持 0，非金属孔与直线冲突 8 → 0，最小间距 0.505 mm。未重新运行全局路由，未改默认求解器。Case 11 增强同一支路的多接点保护后，四档及引入段实验重放结果一致。

剩余开路仍为 U3-27 与 C22-1。九对差分仍失败，In2 和 F.Cu 地铜分别损失 11.677 和 1.894 mm²。临时原生检查 clearance 499 → 500，按组最小间距未检出变差，尚不能排除同组新冲突。逐对象复测新增铜最小异网间距约 0.225 mm，未检出低于 0.20 mm 的新增异网铜冲突，反向恢复旧线检出 13 项。下一步复核非 45° 线和参考铜连续性，再用公开合成对照验证联合搜索。不要把局部候选当成新基线。
## 2026 年 12 月 14 日 · 扣孔连通与参考铜

[主线 #68](https://github.com/Igzela/cloud-pcb-studio/pull/68) 合入 8742076，主线 CI 通过。本地 609 项通过，用时 213.85 秒。公开板扣孔后五块无开路，Case 5 六个开路网络，Case 11 两个。未改变冻结记录或密封案例。

[接点保护与参考铜复测](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md) 已保留四档避让与引入段对照。Case 11 引入段平移半线宽，消除变更区域的全宽投影缺口，扣孔后零开短路，顶层地铜损失 5.757 mm²。两对差分未知，未达到交付条件。下一步检查同网接点变化及重放证据绑定，优先拆解 Case 5 的多孔同时穿线。
## 2026 年 12 月 14 日 · 非金属孔穿线

[主线 #67](https://github.com/Igzela/cloud-pcb-studio/pull/67) 已合入 3f49270。本地专项 23 项、全量 593 项通过（101.62 秒）。独立检查发现 Case 5 有 8 对、Case 11 有 2 对孔线相交。公开基线 6/7 仅沿用原布通口径，不能据此推定钻孔后仍导通。Case 3、10 无非金属孔，专项为 UNKNOWN。

[研究对照与恢复命令](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md) 保留全局避让的退步和局部绕线结果。Case 11 全局避让增加 12 个开路网络。局部偏移引入后，两处穿孔消失，最小间距 0.505 mm，严格臂铺铜后仍零开短路，顶层地铜减少 5.73 mm²，两对差分仍 UNKNOWN。Case 5 短时两臂均未布完。均未晋级。

下一步优先保护走线中段分支、焊盘和过孔接点，量化穿孔导致的实际铜断裂，再评估局部绕孔对回流和差分的影响。先做独立反例和盲输入变体，再跑完整公开回归。临时工程净距不得代替板厂规则。
## 2026 年 12 月 14 日 · 孔铜间距交叉检查

[背面障碍、孔铜距离与临界值](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md) 已完成。24 个合成组合中拦截 11 个，仅看铜会漏 4 个。六份重铺板独立复现全部原生过孔与异网直线间距错误，并各多检出同一处 0.2498 mm 间距。保留 0.25 mm 临时工程门槛。下一步核实盲输入和板厂规则是否显式提供孔铜要求，缺失时保留未知。优先检查真实通孔焊盘、非金属孔与异网走线，区分临时工程默认值和交付规则。短路比较器 #66 经 CI 通过已合入主线 827122b。公开基线仍为 6/7。

## 2026 年 12 月 14 日 · 双路联合选孔对照

[合成对照与原生复测](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md) 已完成。16 组中 4 组在两种贪心顺序下都失败，联合搜索能找到同时满足铜间距的孔位。KiCad 9.0.2 对 19 组孔位组合的异网铜判断与几何计算一致，其他违规仍保留。没有更改求解器或公开板成绩。下一步加入背面障碍与孔到异网孔的限制，检验顶层可行解有多少会在换层后失效，再决定是否做盲输入实验变体。

## 2026 年 12 月 14 日 · 电源接入与故障迁移

[重铺铜、独立复测和复跑入口](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md) 覆盖两种分辨率和两种中间层。固定孔位后，释放附近分支仍未找到同时满足电源和信号的出口。四份未完成板均把开路转至 +3V3，顶层地铜损失超过 8.5 mm²。对照重跑原生 DRC 相差一项。重读六份板的独立比较正确拦截四次退步，对照无误报。未晋级，未启动新一轮全板布线。

[主线比较器改进 #66](https://github.com/Igzela/cloud-pcb-studio/pull/66) 另用保存后重读的交叉走线复现四个短路误选，按铜层和无序网络对检查后均被拦截。本地全量 570 项通过。同层同网络对内的接触位置仍无法区分。

下一步在相邻孔位确定之前联合搜索电源和信号出口。先用公开合成几何验证双路可达性，再按盲测流程评估。保留全部失败和地铜差异，不把本次诊断的坐标、网络名或候选顺序带入生成器。

## 2026 年 12 月 14 日 · 双向逃线与顶层冲突

[逐孔区与实线路径诊断](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#双向逃线与必经截面)排除前三组局部方案。两组存在双向过孔阻断，最后一组在 16 份搜索中均只接回八段中的七段。U3-27 必经截面与 0.30 mm 电源回接冲突。保持接入点时分别移除附近单条走线未解决。下一轮优先从盲输入尝试改变多端电源接入点或提前预留逃线通道，禁止套用冻结坐标。没有完整候选可重铺，基线仍为 6/7。

## 2026 年 12 月 13 日 · 相邻孔阻断与电源支路

[电源断点和四图元筛查](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#电源断点与过孔阻挡)排除上轮三种组合，U3-26 过孔会隔断 U3-27。扩大至每档 1001 组四图元组合并保留 In2 电源 T 接点后，0.15 mm 档无剩余，0.125 mm 档三组仍未知。下一轮在这些子区寻找能同时接回各支路的实线路径。尚无可送验的候选，未改主线和冻结板，完整布通 6/7。

## 2026 年 12 月 13 日 · 相邻电源网与缺线争用孔位

[跨层筛查与三孔复核](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#跨层逃线与相邻过孔共存)固定九对差分。Case 5 只移动 VDD5 会争用唯一可用区。再放开 +3V3 局部三段，0.125 mm 间距下有三种组合留下共存孔位和回接区域，0.15 mm 档均未通过同样筛查。下一轮先检查被移除的 +3V3 能否复连及新线互斥，再原生重铺、核对差分、参考铜及独立 LVS。没有改板，活动基线仍为 6/7。

## 2026 年 12 月 13 日 · 缺线与参考铜分开复核

[两组移植与外部引线](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#外部引线与开路移植)均未改变 6/7。Case 5 原岛默认线宽无法接到外部孔位。单独移入缺线后重铺仍有 4 组短路，连同首轮碰撞五网整体替换后有 42 组。已标出六段冲突线和两个孔。下一轮从盲输入和当前板推导局部拆线边界，保护差分对，优先测试换层与局部绕行。历史成功板只用于诊断，不能提供求解器坐标。

## 2026 年 12 月 13 日 · 原孤岛的移位下界

[距离复核和换向实验](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#固定孤岛的移位下界)排除 Case 5 原岛的小幅移位和盘边直接搭接。仅动 In2 两段 LX，155 µm 内仍被覆盖，交换两段顺序也无解。未改板，未改善 6/7。下一步优先寻找接地引线可到达的外部孔位并重铺复核，单独跟踪原 LVS 开路。不能把移位下界当成可行解。

## 2026 年 12 月 13 日 · 接地过孔候选复核

[板边与钻孔约束复跑](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#板边与钻孔约束复跑)两次一致。Case 10 保留原候选，恢复 1.632764 mm² 投影，无新增 DRC，仍有 392 个错误且偏斜未知。Case 5 原孤岛被异网铜覆盖，默认尺寸下移去单个图元仍无可用面积。下一步优先评估相邻走线和过孔联合移位或改接地路径，独立比较回流投影、差分、DRC 和 LVS。孤岛实验未修复原开路。研究草稿 #23 保留，未改冻结基线。

## 2026 年 12 月 13 日 · 过孔和元件通孔的隐藏路径

[主线 #64](https://github.com/Igzela/cloud-pcb-studio/pull/64) 合入 f61d85b，检查过孔跨度内未建模的接触，含端层已锚定时的额外偏心搭接。[主线 #65](https://github.com/Igzela/cloud-pcb-studio/pull/65) 合入 655cff8，检查元件通孔另一层的同网走线。旧版会因等效铜图的分段方式不同给出 PASS 或 UNKNOWN，新版对这些歧义保持 UNKNOWN。两次合并只更改独立验收和测试。#64 本地 543 项通过，PR CI 542 项通过、1 项跳过。#65 本地定向 37 项、全量 555 项通过（206.58 秒），PR CI 554 项通过、1 项跳过。[首次](https://github.com/Igzela/cloud-pcb-studio/actions/runs/49135076484)和[第二次](https://github.com/Igzela/cloud-pcb-studio/actions/runs/49135870907)合并后主线 CI 均通过。

[证据与复跑](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#过孔跨度与差分旁路)含 12 份过孔、8 份元件孔、4 份圆角 Gerber 实验。外接矩形初版误报 648 个分离样例，改为按实际半径计算后在 15360 个旋转样例中与解析判定一致。分别对两次改动回放七块公开板及 Case 10 两份过孔副本，差分报告均未变。真实多端点偏斜仍需显式端点和参考层。未更改冻结基线，Case 5 仍有开路，完整布通 6/7。

下一轮优先验证同层端子焊盘和分支间的铜宽搭接、无网类覆盖时的孔盘约束，再评估接地过孔对板边及避让区的影响。对通孔移除未用层、非标准孔盘、未声明圆角比例及倒角仍应保守报告。工作盘约余 29 MB，整轮前复核容量。

## 2026 年 12 月 13 日 · 差分端子完整性与多端点证据

[主线 #63](https://github.com/Igzela/cloud-pcb-studio/pull/63) 合入 687afda。规格漏报同网支路焊盘、板上焊盘网名与编号冲突两种虚假 PASS 均已复现并改为 UNKNOWN。3 至 16 端网络列出所有端对长度或无法测量的原因，不推定两侧端子对应关系。14 项定向、532 项本地全量通过（155.64 秒），PR CI 531 项通过、1 项跳过。[合并后主线 CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/49128051091) 通过。

[公开回放和研究对照](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#多端点差分测量)覆盖全部七板，16 对差分状态均未变，50 个分支端对中可量 29 个。Case 10 两个过孔对照和原板的差分输出相同，偏斜仍 UNKNOWN。桥边实验对 10240 个小图端对与独立枚举一致，额外 4 个边界对照通过。三板 4 处双层焊盘均找到外层铜图和镀孔证据，20 个 CAM 反例被拒绝。研究代码不参与偏斜放行。

下一轮优先验证显式端点与参考层声明，覆盖通孔跨层、环路旁支及端子焊盘内捷径。继续核对候选接地过孔的板边和制板规则。Case 5 原开路未解决，冻结轮次 6/7。工作盘仅余约 29 MB，运行全板优化前复核容量。

## 2026 年 12 月 13 日 · 接地过孔恢复孤岛

[实验与复跑](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#从孤岛到接地过孔)已在同一批现代副本上完成两次。三板候选决策一致，8 个对照符合预期。Case 10 单个过孔恢复 /D+ 下方原损失 1.632764 mm²，原损失还剩 0.005358 mm²。两面差分投影无新增损失。独立 LVS 无开短路，620 条原 DRC 记录不变，偏斜仍 UNKNOWN。[复测清单](../artifacts/optimization/diagnostics/20261213-native-ownership/stitch_confirm.json)绑定两次结果，几何、板级检查及违规比较结论一致。Case 2 无孤岛交集，Case 5 默认孔盘放不下。主线 9a342f8 未变，6/7，Case 5 开路仍在。

下一轮优先检查多端点差分支路的声明与测量边界，禁止自动挑两端判定偏斜。将过孔筛选扩展到已有公开四层回归板之前，先验证孔盘规则来源、板边和完整固定铜障碍。工作盘仅余约 30 MB，整轮前需确认容量。研究脚本只供临时副本试验。

## 2026 年 12 月 13 日 · 远端窄颈与绕行退步

[原生对照、退步与复跑](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#孤岛远端窄颈和局部绕行)覆盖 18 次原生重填、两板局部绕行及 25 项合成对照。保留孤岛没有恢复具名地铜。Case 10 最大损失 1.632764 mm² 与匿名孤岛完全重合。两板瓶颈估宽分别约 0.1061 和 0.1670 mm，均低于 0.20 mm。Case 10 局部移线未改善投影。Case 5 恢复最大缺铜区但损伤另一差分线参考铜，净距读数恶化，拒绝晋升。主线 9a342f8、冻结基线 6/7 及原开路未变。

下一轮先在模拟移线后重新搜索到接地孔的全部瓶颈，检查整段邻域净距及非目标投影，另比较安全接地过孔候选。禁止只看 DRC 总数。现有工作盘仅余约 30 MB，临时盘可供局部实验，整轮启动前需复查容量。

## 2026 年 12 月 13 日 · USB 投影缺铜复核

[定位证据与复跑](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md#局部覆铜缺失复核)确认 Case 2 两处 USB 负线下方的名义铜图变化。交换布尔运算顺序并加密走线掩膜后，两处仍在，第三处不稳定，保留 UNKNOWN。18 个合成对照符合预期。五板底层回放中 Case 4 无适用投影。过孔交界模型在 Case 2 命中约 68% 损失面积，在 Case 5 和 10 漏报严重，不晋升。主线 9a342f8 和冻结基线未改。

阶段复核显示 Case 5、10 的损失均已出现在钻前地铜图。下一轮优先从 Case 10 最大连片（1.632764 mm²）内点 (29.983, 17.098) mm 核对异网固定图元净距和原生孤岛切除。继续交叉核对 F.Cu。Case 5 开路仍在，完整布通仍为 6/7。

## 2026 年 12 月 13 日 · 重填优先级与接触地铜

- [#62](https://github.com/Igzela/cloud-pcb-studio/pull/62) 已合入主线 9a342f8。参考铜比较器独立提示同层、等优先级、异网轮廓竞争。七板回放提示 Case 1、2 的 In2，Case 11 多外轮廓仍为 UNKNOWN。诊断不改变生成规则，也不直接判定短路。
- PR CI 524 通过、1 跳过，[合并后主线 CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/49088725059) 成功。本地首次因临时工作树缺 ngspice 路径失败 3 项，补齐后这 3 项复测通过，全量重跑 525 通过（200.77 秒）。
- [证据和复跑](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md)覆盖 KiCad 9.0.2 现代副本。仅交换分区 UUID，Case 1 两次、Case 2 六次分别出现 2、4 种电源布局。显式提高电源优先级后各自全部排列逐网铜图一致。16 次重填的 B.Cu 差分投影在各板内一致，Case 2 的 USB 负线相对输入仍损失 0.001028 mm² 接触地铜。暂不晋升。
- 五板轮廓重建将误报面积从 0.107251 降至 0.078078 mm²，但漏报从 0.054084 增至 0.059205 mm²。Case 10 将最小宽度从 0.20 提至 0.21 mm 会丢失 0.078733 mm² 参考覆盖。均不采用。
- 下一步先复核 USB 负线两处损失的弧线离散误差，交叉核对 F.Cu 与跨层接触，再用显式优先级变体复核多分区板独立 LVS、DRC 和差分。Case 5 原开路未解决，冻结轮次仍为 6/7。工作盘只余约 30 MB，继续用临时盘，启动整轮前需扩容或腾出空间。

## 2026 年 12 月 13 日 · 参考铜孔洞识别、差分投影与净距

[PR #61](https://github.com/Igzela/cloud-pcb-studio/pull/61) 合入 a48fc02，[主线 CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/49067204544) 通过。本地全量 521 项通过，82.39 秒，PR CI 520 项通过、跳过 1 项。仅在比较器识别可严格复原的 KiCad 往返切口，未改求解器默认行为。七块重填副本的 28 层地铜区与独立 Gerber 测量对称差均为零。与输入副本比较时仍有 Case 11 顶层 UNKNOWN。

[复跑与证据](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md)。修正实验分区器错层、跨层合并及子区 ID 冲突，四次导出重测与上轮几何一致。Case 11 分区方案仍损失有孔接触的参考铜投影，顶层 0.020828、底层 0.137979 mm²。另五板实测合计损失 2.648063 mm²，铜宽、孔接触和净距合用时命中 2.593979 mm²、误报 0.107251 mm²。临时工程 Default 净距不可代替设计契约。Case 5 仅提高分区声明值未改变重填地铜，开路仍在。

下一轮先定位 Case 10 底层和 Case 2 的误报，核对非区域同网铜和孔接触，补充真实项目规则来源及未知分支。对照多分区的地铜变化时优先保护差分下方有接触的铜。尚未满足晋升要求，不要把此诊断作为布通或信号完整性结论。临时输出继续用内存盘。

## 2026 年 12 月 13 日 · 重填后电源与接地焊盘冲突

[七板实验和可独立复查的错误制板文件](../artifacts/optimization/diagnostics/20261213-native-ownership/README.md)。现代格式副本的 7055 个走线和过孔对象在读入、连接重建、重填阶段均未改网。Case 5 重填后只消除了两项地铜未连接，电源开路仍在。原件直接原生读入未验证通过。

Case 11 重填后两枚接地通孔焊盘落在电源铜内，钻后名义冲突仍各有 2.822 mm²。将不相连的外轮廓拆为独立区并提高电源优先级，四次复测均消除该冲突，电源覆铜约 281.064 mm²。地铜面积减少约 87.529 mm²，另有 441 项 DRC 错误。保留研究方案，未改生产默认值。下一轮优先检查参考面丢失与差分投影，再用合成多岛、孔洞及相切案例验证写入规则。原始副本四板 DRC 超时，记为 NOT_TESTED。主工作区磁盘不足 40 MB，回归临时目录使用内存盘。

## 2026 年 12 月 12 日 · 钻孔跨度、孔径和用途

[PR #60](https://github.com/Igzela/cloud-pcb-studio/pull/60) 在生产文件验收中核对 KiCad 公制 FMAT,2 钻孔组的声明层数与保存板铜层表。5 块四层样板的 15 份错误跨度全部从 PASS 改为 UNKNOWN，5 份正常输出仍通过。空非镀孔组也必须声明正确跨度。本地 518 项通过，85.64 秒。PR CI 517 项通过、1 项跳过，合入 a1e6270 后[主线 CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/49040626806) 通过。七板复核结果与上轮逐字节相同。未改变求解器或原生 XNC 规则。

[X2 实验](../artifacts/optimization/diagnostics/20261212-terminal-seams/README.md)复现了 1 nm 孔径、位置变化和光圈缩放漏判。改为按实际刀具、落点、用途与六位网格交叉核对。4 份原始输入匹配，88 份变异按预期分为 28 FAIL、56 UNKNOWN、4 MATCH。另有 11 块双层或四层小板原件匹配，删孔 11 FAIL，改跨度 22 UNKNOWN。仍不替代交付文件，不覆盖 KiCad 默认 Excellon 重导出的精度失败。

已完成 18 组原生重填样板。旧路径与相邻网络交叉时，KiCad 在 LoadBoard 返回前就可能将走线归入别的网络，无端子样板甚至 DRC 无错误。带固定焊盘时旧自动路径有 20 个对象改网，端子开路。按新铜面重算后归属不变，四层铜图无可测差异。下一轮优先在 Case 5 临时副本上做读入前后网络归属核对，再检查重填本身能否恢复连通，避免增加冗余走线。未通过原生检查前不得晋升。工作区磁盘余量约 34 MB，临时输出留在内存盘。

## 2026 年 12 月 12 日 · 连通性、双面与四层制板复核

主线 [#57](https://github.com/Igzela/cloud-pcb-studio/pull/57) 纠正未填充轮廓、5 µm 缝隙和两个盲孔跨度的虚假连通，补了内层圆弧、无效钻径和过孔压盘边界。[#58](https://github.com/Igzela/cloud-pcb-studio/pull/58) 支持 KiCad 9 公制绝对坐标圆孔，保留原始摘要与镀层核对。两个 PR 的 CI 均通过，合并树 84d91a2 本地 508 项通过，合并后的主线 CI 通过。#57 单独的合并后构建被后续提交取消。

[证据、脚本与复跑条件](../artifacts/optimization/diagnostics/20261212-terminal-seams/README.md)。七板保存文件由两种 LVS 复测，只出现 Case 5 原开路，未报短路或压盘。六个端子样板逐个删除一处镀孔，全部检出。四层避空样板的直穿和贴边方案都使原生未连接项归零，却额外增加 0.4 和 0.2 mm² 内层铜。全线宽绕行保持四层导出铜面不变。

Case 5 现代填充单孔副本在三层分别实验，原生未连接项从 4 恢复到 3，未解决原电源开路。优化等长路径后各层分别由 22、8、8 段减至 3、2、2 段，四层铜图对称差小于 1e-12 mm²。该副本仍有大量 DRC 错误，未晋升。旧填充原板的 DRC 超时结论不变。

[#59](https://github.com/Igzela/cloud-pcb-studio/pull/59) 已合入 2bf5515。支持 G85 与单段 G01 直槽，原有五位小数检查不变。该合并树与本地全测树一致，515 项通过，耗时 87.86 秒。PR CI 通过 514 项、跳过 1 项。[合并后主线 CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/49035442894) 通过。七板复核与增加直槽支持前逐字节相同，冻结钻孔均通过。KiCad 9 重新导出的 Case 5 副本，两种槽格式得到相同的 FAIL，95 个镀孔对象及 2 个非镀孔对象不符，最大单坐标偏移 0.0005 mm。

同一批 4 个输入的求解器 Excellon、KiCad 六位小数 Gerber X2 钻孔均与保存板匹配，KiCad 默认公制 Excellon 两种直槽输出都保留 FAIL。移动 0.001 mm 槽端点的负对照均被识别。两个实验共享几何核对逻辑。原始字节负对照包含 28 个不受支持或格式冲突的 UNKNOWN 及 4 个槽端点偏移的 FAIL。下一轮优先复核 X2 从孔径声明到实际闪绘的映射、错误孔径、重复孔和未知命令，保持独立诊断，不覆盖实际交付件的失败。绕行仅在临时副本试验，后续须验证重填、保护网和差分投影。主工作区剩余不足 40 MB，测试临时目录使用内存盘。

## 2026 年 12 月 12 日 · 过孔接地与原生退步

[#56 合并后 CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/49004127758) 通过。[七孔试验](../artifacts/optimization/diagnostics/20261212-reference-contact/README.md)在六块可完整筛查板的 141 个区域找到 7 个候选。Case 2、5、10 的副本分别减少 1、3、3 个无接触区，保存铜面能追踪到同网焊盘。Case 5 最大受影响区仍无合格点，15 个仅受孔距阻挡的点都同时靠近至少三个差分网络的已有过孔。

拒绝晋升。KiCad 9.0.2 检查旧填充语义超时。改用显式现代填充语义仅作诊断，Case 5 三孔合用的未连接项从 3 升到 4。第一个孔单独加入也出现退步，后两孔合用仍为 3。同一原板重复 DRC 的错误记录也发生变化。小板八组原生对照各重复两次。三块共边时加孔使未连接项从 1 变成 2，整块保存时均为 0。六份无缝顶层 Gerber 的铜面并集完全相同，真实留缝时测出 8 mm² 缺铜。下一轮优先在带孔环和端子的板上比较填充序列化方案，同时核对跨层原生连通、Gerber 和钻孔。保留冻结与密封输入，不移动已有信号孔来规避孔距。

## 2026 年 12 月 12 日 · 参考铜接触与差分投影

主线 [#56](https://github.com/Igzela/cloud-pcb-studio/pull/56) 已合入 d91333a。参考铜比较现定位整块增删，独立检查每个保存分区与同网铜件的接触。475 项本地测试通过，耗时 107.95 秒。PR CI 通过 474 项、跳过 1 项。主线合并树与本地全测树一致。未改布线器、冻结基线或密封集。

[七板自比较和重分区对照](../artifacts/optimization/diagnostics/20261212-reference-contact/README.md)在 27 个可测层记录 154 个内层无接触区，原 Case 11 顶层自交保留 UNKNOWN。Case 5 实验副本复现 0.878615 mm² 孤铜。仅拆分保存多边形也能使 KiCad 顶层孤铜警告从 18 增至 75，分区数和无接触筛查均不变。警告保留，不能按条数推断孤铜数量。

32 条差分线中 18 条有可测外层投影。Case 5 三条线共约 4.552 mm 落在无接触区。下一轮优先沿最大受影响区寻找符合间距的地网贯通孔或已有地铜桥接方案，检验真实连通、禁布区、其他供电岛和差分几何。悬空铜件间的接触仍需多层连通复核。不可仅因投影改善而晋升。

## 2026 年 12 月 12 日 · 开路分组、覆铜间距与局部修复

主线 [#54](https://github.com/Igzela/cloud-pcb-studio/pull/54) 已合入 1eb1927，461 项本地测试通过，PR 和合并后 CI 通过。Case 4 的 /ESP_EN 总分量数不变但 U1-3 被拆出，三板退步数修正为 2、10、6。

[六份保存板诊断](../artifacts/optimization/diagnostics/20261212-corridor-routing/README.md)发现内部间距检查遗漏了覆铜区自身的规则。KiCad 9.0.2 检出三份副本分别新增 1、1、18 条违规。[#55](https://github.com/Igzela/cloud-pcb-studio/pull/55) 已合入主线 0ae489a，按区提高间距下限。旧检查有四个反例，修复后 42 项直连测试通过。PR 的 CI 通过 470 项、跳过 1 项，含 KiCad 原生 DRC 的本地两模块合计 47 项全部通过。修正裁剪后的三份副本均无新增 KiCad 违规，已有违规仍在。当前生产路径在生成覆铜前调用此检查，不计为布通率改善。

仅在诊断副本试验。Case 4 两臂各减少一个未连接项，仍有端子未接通。Case 5 原始臂开路网从 14 减至 13，但外层地铜从 6 块分裂到 10 块。按地铜面积加权仍分裂，且产生 0.878615 mm² 的孤铜，距最近同层地网对象至少 0.657689 mm。两种方案均拒绝。下一轮优先将地铜分裂设为局部路径的约束，复核另一层及过孔的真实连通性，避免用面积代替拓扑。未晋升，未开启密封集。

## 2026 年 12 月 12 日 · 预留走线回写和逐网退步

主线 `d05b74e` 已合入 [PR #52](https://github.com/Igzela/cloud-pcb-studio/pull/52) 和 [PR #53](https://github.com/Igzela/cloud-pcb-studio/pull/53)。保护走线检查现在定位局部覆盖次数变化；优化晋升拒绝新开路和已有开路网分裂加重。两项分别新增四个能复现旧问题的失败对照。七板保护网自比较全部保留，七个额外反向线段均检出。合并树与 456 项本地全套通过的树一致，耗时 107.86 秒。两个 PR 的 CI 均通过。

[三板六次原生单轮对照](../artifacts/optimization/diagnostics/20261212-corridor-routing/README.md)已完成。固定线均保留且未重复，但对照组也连通了这三条网。Case 1、4、5 各出现 2、9、6 个逐网退步。Case 5 总开路网从 14 降至 12，却新增四个开路网，另两网分裂加重；一组差分从 PASS 变 UNKNOWN，七条可比差分线中三条参考铜未覆盖长度增长。排除统一预留，不晋升。已从压缩包复测逐网变化、差分路径与参考铜投影，全部一致。

下一轮优先从真实未连通记录中找出可保留其余布线的局部修复，先验证现有单层、无换层的确定性候选。以本轮实际失败作为保护对照，检查同一网络分量数不变时原本互通的焊盘是否被拆开。保留参考铜及差分独立检查。密封集仍未启用。

## 2026 年 12 月 12 日 · 序列化电气复核与预留通道

主线 `eee7e01` 合入 [PR #51](https://github.com/Igzela/cloud-pcb-studio/pull/51)，[合并后 CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/48991427753) 通过。完整优化验收从保存板重算开路、短路及过孔压焊盘，七个公开原件与归档一致。Case 5 的虚假零开路声明已拦截。[反例与复跑](../artifacts/optimization/diagnostics/20261212-serialized-lvs/README.md)

[预留通道试验](../artifacts/optimization/diagnostics/20261212-blind-corridors/README.md)在 Case 1、4、5 的未布线板各找到一条 0.16 mm 双折线，实际网类及禁布区复核通过。原生导入各减少一条未连接。两组 SES 完全相同，固定走线必须同时保留在合并底板中。Case 4 原有两条间距问题仍在。后续原生验证见上。未改变活动基线。

## 2026 年 12 月 12 日 · 开路定位与端子核对

[PR #49](https://github.com/Igzela/cloud-pcb-studio/pull/49) 与 [PR #50](https://github.com/Igzela/cloud-pcb-studio/pull/50) 已合入主线 `46004cc`。独立 LVS 在 lvs_open_locations 下按层给出最近端子铜岛、间隙与直线探针相交的异网。优化验收按输入网表与序列化焊盘出现次数核对端子。七块公开板共 1903 个端子匹配，删除单个端子网络标记后七个副本均被拒绝，避免 Case 5 的开路消失被当作修复。两项改动本地分别 438 项和 440 项通过，后者耗时 110.99 秒，[PR CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/48936414391) 439 项通过、1 项跳过。[合并后 CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/48936767053) 通过。复核七板没有证据错误，仍无一板通过全部工程硬门。

[脚本、逐板报告和反例](../artifacts/optimization/diagnostics/20261212-open-terminal-audit/README.md)显示 Case 5 同层铜边相距约 2.954 mm，五种临时连接均引入五处异网短路。忽略覆铜后逐档测试 40 个单网及 780 个双网移除组合。0.20 mm 间距下均未打通。既有闭合实验中相同端点使用三段顶层线，41 个网络图元集合不同。下一轮从盲输入研究拥挤双端网的预留通道，并与跨层方案对比参考铜、回流和差分代价。不得将 0.10 mm 下的同区结果作为放宽间距依据。活动基线保持不变。

## 2026 年 12 月 12 日 · 参考铜分裂与分片
[主线 CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/48931862269) 已通过。[Case 5 原生 DRC 复核](../artifacts/optimization/diagnostics/20261212-seam-export-guard/README.md)在延长时限后完成。读写对照、35 处合并及同输入复测均有 19 条孤铜警告，无改善。间距报告达到 KiCad 9.0.2 错误预算，未改板复测也有 14 条独有差异。排除本批晋升。后续开路定位见上。

主线 `87234e7` 已合入 [PR #48](https://github.com/Igzela/cloud-pcb-studio/pull/48)。独立过孔压焊盘检查改用空间索引，Case 5 单次板级检查由 3.636 秒降至 0.584 秒。七对报告明细与冻结记录一致，本地 435 项通过，PR CI 434 项通过、1 项跳过。

[分组复验](../artifacts/optimization/diagnostics/20261212-seam-export-guard/README.md)排除了简单读写引起的偏差。整层撤回保留 323 处合并，固定顺序二分复验保留 453/463 处。28 层原生铜图指令均与原件一致，仅忽略两处时间戳。101 次整板导出成本较高，未接入默认生成器。独立复核 14 份板文件，开路、短路及过孔压焊盘逐项无变化。首次 120 秒对照超时，延长时限的复核结论见上。

[主线回归](https://github.com/Igzela/cloud-pcb-studio/actions/runs/48925629667)通过。Case 5 局部板合并 41 处分片，孤铜警告由 98 降至 64，四层原生铜图对称差为零。扩至七块活动基线后，463 处合并均保持保存面并集，但 28 组原生导出有 7 组绘制指令改变。后续读写对照见上。实验仍未晋升。[七板对照与原生差异](../artifacts/optimization/diagnostics/20261212-reference-seam-batch/README.md)

主线 `578f08a` 新增逐层保存面分裂与合并定位，合并树与 432 项本地测试通过的树一致。测试覆盖总面积与区域数同时持平、区域内部已分裂的情况。七板自比较 27 层可测，未误报分裂或合并。第 28 层保留 UNKNOWN。[PR #47](https://github.com/Igzela/cloud-pcb-studio/pull/47) · [七板结果](../artifacts/optimization/diagnostics/20261212-reference-fill-regression/README.md)

Case 5 将 In1 无直接接地孔的分片与共边 7.0502 mm 的相邻片合并，四层逐网原生铜图对称差均为零，额外孤铜警告消失。原板与实验板各有 1045 条原生 DRC 记录，1037 条逐项相同。保持现有基线。[原生证据](../artifacts/optimization/diagnostics/20261212-case5-in1-seam/README.md)

旧七板 1,914 个填充轮廓中发现一处相邻线段原路折返，位于 Case 11 顶层。冻结输入仍返回 UNKNOWN。只在实验副本删除折返点，KiCad 9.0.2 导出的顶层 Gerber 除生成时间外逐字节一致。[诊断与导出](../artifacts/optimization/diagnostics/20261212-case11-backtrack/README.md)

## 2026 年 12 月 11 日 · 主线整合与可复现布线对照

主线合入 [制板包独立复查 #45](https://github.com/Igzela/cloud-pcb-studio/pull/45)，提交 `c2d1a66`。430 项本地测试与合并后的 GitHub CI 通过。重建七套旧版制造包后，四层合计匹配 5,584 项，含补齐的 1,532 处内层铜盘。同步改写回执并把内层铜图声明为阻焊的实板反例已从误通过转为拒绝。[七包复查与测试](../artifacts/optimization/diagnostics/20261211-cam-receipt-compatibility/README.md)

Case 5 严格样板采用 0.30 mm 孔和 0.50 mm 铜盘，目标差分盘内修正偏斜从 3.777673 降至 0.064236 mm。重灌对照与样板各有 929 条 DRC 记录，926 条逐项一致。重启后重新筛查恢复相同双孔，重新生成的证据以本次记录为准。[严格样板和对照](../artifacts/optimization/diagnostics/20261211-case5-strict-native/README.md)

局部退让同时保留其它差分网的逐段参考投影，消除两处新顶层孤铜。独立保存板零开短路，四层 GND 均可测量。In1 多一条原生孤铜警告，新增四段均在换层排除区内，区外覆盖为 NOT_TESTED。下一轮需测量实际换层回流条件并验证地铜片的电气连接。未晋升。[局部退让与空样本反例](../artifacts/optimization/diagnostics/20261211-case5-local-ground/README.md)

差分验收会将端子铜内存在旁路的名义通过结果退回 UNKNOWN，仍保留中心线测量。离线补盘在七组冻结制造包中补齐 1,532 处内层铜盘，各板只有两张内层铜图变化，独立铜图和钻孔检查均通过。两项均已合入主线，精确合并树完成 419 项本地测试，合并后 GitHub CI 通过。[差分旁路 #42](https://github.com/Igzela/cloud-pcb-studio/pull/42) · [离线补盘 #43](https://github.com/Igzela/cloud-pcb-studio/pull/43) · [组合测试证据](../artifacts/optimization/diagnostics/20261211-combined-main-regression/README.md)

首次 FastRoute DSN 已纳入主线归档。用旧 Case 5 微逃逸 DSN 做固定三轮、串行对照，两次各约 11 秒且 SES 字节完全一致。两份报告均有 16 条路由器连接未完成。本对照验证该输入的运行可复现性。下一步用首轮 DSN 对照固定工作量下的布线质量，保留外部超时与原生验收。[首份路由输入 #41](https://github.com/Igzela/cloud-pcb-studio/pull/41) · [固定工作量对照](../artifacts/optimization/diagnostics/20261211-fastroute-work-budget/README.md)

FastRoute 进程元数据已记录工具自身的限时与 pass 数，保留原外部超时字段及日志。四份历史实板首轮日志中进程均以 0 退出，工具内部却都触及 110 秒。精确 PR 提交通过 CI 后已合入主线 `7829ffb`。[路由日志 #44](https://github.com/Igzela/cloud-pcb-studio/pull/44)

Case 5 差分盘外走廊筛查确认，保留原铜时 P 的两处同层引出在全板不连通，连接器区域没有 N 新贯通过孔的可用中心。开放 GND 重灌后，N 同线双孔跨度上限 0.569213 mm 仍低于试验阈值 0.601 mm。允许顶层局部引出时，共用底层空域的跨度上界增至 6.936276 mm，值得筛选两处实际落孔，再检查重灌后的参考面与独立电气结果。[详细筛查及重放](../artifacts/optimization/diagnostics/20261211-case5-compensation-corridor/README.md)

首轮 Case 5 DSN 的两组计数预算对照否决了直接提高上限的方案。8 与 18 的锁定阶段前 8 轮工作统计一致；18 在释放差分图元后的第一轮触及 160 秒整体时限，未完成连接由 12 增至 18，独立保存板开路网络由 12 增至 15。下一轮按阶段分配工作量，并保留整体时限与保存板独立检查。[冻结首轮输入、日志与保存板审计](../artifacts/optimization/diagnostics/20261211-case5-primary-count/README.md) · [阶段日志 #46](https://github.com/Igzela/cloud-pcb-studio/pull/46)

Case 5 双孔实板把目标差分移出端子铜区。保存板零开路、零短路、零过孔压盘，校正后的偏斜为 0.064237 mm，低于 0.20 mm 门槛。首版 0.20 mm 钻孔、0.42 mm 孔盘和 0.184 mm 最小净距低于原生 DRC 对应要求。相同设置的无改动重灌对照已使 In2 地铜少 30.219881 mm²，并扩大其它差分的参考缺口。继续用更大的孔盘和局部重灌验证。
[首块实板、原生制板包和复跑](../artifacts/optimization/diagnostics/20261211-case5-usb-n-layer-detour/README.md)

FastRoute 已把差分图元释放前后的轮数分开记录并合入主线 `4deb71d`。另外单独验证了可推动差分图元的上游开关。在相同首轮输入上，试验臂触发整体限时且未进入释放阶段，保存板开路由 12 增至 22，保持原策略。[阶段记录 #46](https://github.com/Igzela/cloud-pcb-studio/pull/46) · [可推动锁定对照](../artifacts/optimization/diagnostics/20261211-case5-fastroute-shove-hold/README.md)

## 2026 年 12 月 10 日 · 检查点恢复与 Case 5

偏心焊盘短路漏报已用 KiCad 原生 DRC 重现并合入主线 `f96a270`，修复将盲求解、CAM、DSN 和 LVS 未支持的偏心铜盘明确退回，偏心差分端子返回 UNKNOWN。另一处原生非镀通槽复测的四层 DSN 净空均为 0.500258 mm，140 项定向测试通过。检查点恢复已合入主线 `c8c798c`，90 项聚焦测试通过，实板还证明添加一行不改变钻孔的注释也会被来源哈希拒绝。[偏心焊盘 #39](https://github.com/Igzela/cloud-pcb-studio/pull/39) · [检查点恢复 #38](https://github.com/Igzela/cloud-pcb-studio/pull/38)

主线导出对照已重新审查保存板和浏览器证据，确认两处开路、零短路。对同一保存板，两个内层的旧铜盘匹配各为 40/140，试验导出与 KiCad 原生导出均为 140/140。保留求解器实际结束输出，原父进程退出码未捕获。试验导出一侧已正常结束，独立复查同为两处开路、零短路。两组求解在 CAM 导出前已出现路由差异。逐 pass 日志将早期差异定位到内部 110 秒时限截断。两组一致的迭代前缀共有耦合 12 pass、独立 10 pass。首次 FastRoute DSN 已被获胜候选覆盖，下一步保存首份输入供归因。另在实板上确认旧投影 LVS 的 101 个 GND 孤岛是误报，独立保存板检查保留两处真实开路。[对照及三组铜图](../artifacts/optimization/diagnostics/20261205-main-land-route-comparison/README.md)

Case 5 正极双绕线把偏斜从 3.469499 降至 3.138095 mm，超过 0.20 mm 上限。保存板维持零开短路、四层 0.500 mm 边距和原钻孔，邻层参考铜投影指标不变。固定两过孔且最多采用三处已筛查绕线时，偏斜下界仍为 1.241041 mm。后续优先研究换层点或一对线共同调整的走廊。[双绕线与下界证据](../artifacts/optimization/diagnostics/20261210-case5-joint-differential/README.md) 对四个现有过孔各筛查半径 0.50 mm 的位置，保留原填铜时整个圆域的净距上界仅 0.173248 mm，低于 0.18 mm 门槛。即便四处同时达到理论最优且近端锚点固定，偏斜也至少为 0.560316 mm。[移孔完整筛查](../artifacts/optimization/diagnostics/20261210-case5-via-shift-screen/README.md)
USB 原厂信号盘加宽实测保留四层板边距离和零开短路；USB1-8 到相邻顶层差分补偿线的净距从 0.160 降到 0.060 mm，样板因局部净距退步保留作负例。[原厂宽度实板与铜图](../artifacts/optimization/diagnostics/20261210-case5-usb-supplier-width/README.md)
相同保存板的差分走线中心线还存在端子铜盘内的几何旁路。原先约 0.10 mm 的两组中心线偏斜，在已被原生 Gerber 验证的盘内直线口径下分别变为 2.526980 和 0.292732 mm。下一轮把补偿移出端子铜区，并同步验证相邻参考铜。[端子铜内几何旁路](../artifacts/optimization/diagnostics/20261210-terminal-pad-bypass/README.md)

在原厂宽度对照板上移除被 USB1-2 铜盘旁路的补偿线后，USB1-8 局部净距回到 0.139818 mm，四层边距、参考铜、钻孔和零开短路结果一致。原名义偏斜增加 0.90 mm，盘内直线口径的偏斜不变，两种均超限。后续需要在端子铜区之外联合安排补偿和连续回流走廊。[局部净距改板](../artifacts/optimization/diagnostics/20261210-case5-usb-nominal-clearance/README.md)

## 2026 年 12 月 5 日 · 主线验证与 Case 5

GitHub CI、受保护走线、参考铜报告、工程输入证据和中断状态已进入 `main`。差分端到端路径与最小线宽通过 PR #33 联合整合，合并提交 `c98f408` 的 GitHub 回归成功。[主线回归记录](https://github.com/Igzela/cloud-pcb-studio/actions/runs/47050654560) · [线宽与差分整合](https://github.com/Igzela/cloud-pcb-studio/pull/33) KiCad 原生覆铜序列化已通过七板、32 个网层组合的几何对照并合入主线，提交为 `0a05ff9`。[覆铜格式整合 #35](https://github.com/Igzela/cloud-pcb-studio/pull/35) [合并后主线 CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/47470445497) 钻孔独立验收和归档哈希绑定也已合入主线，提交为 `9630019`，覆盖 14 块归档板和误移槽孔的负向试验。[钻孔验收 #36](https://github.com/Igzela/cloud-pcb-studio/pull/36)

研发分支已整合逐层参考铜晋升守门、保存板端子身份核对和新增 LVS 开路网络检测。Case 5 的纯旋转样板与活动基线同为一处开路，但原供电开路已闭合，新增开路在 `/M2_P`。新规则用这份实板证据检出退步。现有预算候选的全量退步和活动基线保持原始记录。[参考铜 #31](https://github.com/Igzela/cloud-pcb-studio/pull/31) · [端子身份 #32](https://github.com/Igzela/cloud-pcb-studio/pull/32) · [开路网络 #34](https://github.com/Igzela/cloud-pcb-studio/pull/34)

三姿态对照均已完成独立保存板核验。原姿态零开短路且顶层地铜仍少 33.859396 mm²。纯旋转留有一个新增开路和两层内铜退步。第三组按冻结源码、摆位和工具链从持久目录重跑，新增开路在 `/M2_N`，顶层与 In1 地铜分别少 36.674307 和 0.720243 mm²。独立 Gerber 复核把共通的 0.300 mm 边距定位到固定 USB 接口的两枚镀通焊盘。保留原槽孔的缩短铜盘样板已经复核。项目导出和 KiCad 9.0.2 原生导出均确认四层边距从 0.300 mm 提至 0.500 mm，两个目标孔环各层为 0.300 mm，整板独立 LVS 零开短路。原差分和参考铜结果未变。52 个装配包络和供应商铜盘规格仍待核验。后续以零开路原姿态为起点，对照差分与顶层参考铜，并复核固定接口料号。[整板对照与板边定位](../artifacts/optimization/diagnostics/20261203-case5-placement-routing/README.md) · [固定 USB 焊盘双导出对照](../artifacts/optimization/diagnostics/20261205-case5-usb-land/README.md)

独立铜盘验收已通过 GitHub CI 并经 PR #37 合入主线，合并提交为 `15eb147`。七板旧制造包缺 1,532 处内层铜盘。试验导出和原生 KiCad 的逐层计数一致。旧排序会读取制板审计，因此单独进行主线和试验导出的 Case 5 同输入求解。另一项实板试验证实旧投影 LVS 会把补齐的信号铜盘误报为 GND 孤岛，实验分支已按独立保存板几何核正。[独立验收 #37](https://github.com/Igzela/cloud-pcb-studio/pull/37) · [求解对照状态与复跑方式](../artifacts/optimization/diagnostics/20261205-main-land-route-comparison/README.md)

偏心焊盘的合成异网对照中，KiCad 原生 DRC 检出短路，旧项目 LVS 未检出。七板冻结输入没有非零偏移。已确认保存板的孔锚点和铜盘偏移应分开，工作流正在加入明确拒绝和迁移说明。[坐标审查、原生重放及七板字段统计](../artifacts/optimization/diagnostics/20261205-pad-offset-semantics/README.md)

USB 原厂图显示槽到板边的名义距离为 2.65 mm，当前板为 2.30 mm。保留原铜盘并延长右板边 0.35 mm 后，四层 Gerber 最小间距为 0.500 mm，目标铜距为 0.650 mm，钻孔程序和全部铜几何一致。另一方案只缩短偏心铜盘，铜边距达到 0.500 mm，保留原槽。标准件 USB1065-30-A 已停产，实际订货料号和装配仍待核验。[供应商证据](../artifacts/optimization/diagnostics/20261205-case5-usb-mechanical/README.md) · [两个原生导出样板](../artifacts/optimization/diagnostics/20261205-case5-usb-alternatives/README.md)

差分两组实测偏斜为 2.941910 和 3.469499 mm，上限均为 0.20 mm。三块保存板中，小绕线保持开短路和参考铜指标但仍超限。另两块达到长度门槛，分别与 /V12 和 GND 相交，已拒绝。继续在保留连续参考面的条件下联合布置差分对和局部障碍。[差分路径、坐标和三块诊断板](../artifacts/optimization/diagnostics/20261205-case5-usb-differential/README.md) B.Cu 上 `/U2_P` 的大绕线还将相邻 In2 铜面未覆盖中心线从 3.939296 增至 5.143296 mm。小绕线保留该指标，可供后续同口径比较。[路径投影与缺口坐标](../artifacts/optimization/diagnostics/20261205-case5-reference-projection/README.md)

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

近期优先验证三条路径。
局部样板已核实 35 处四层 GND 过孔与原生圆孔相符，两处新信号孔最近的接地孔中心距分别为 2.121 和 1.783 mm。仍需定位 In1 分片告警和参考铜窄颈。[原生证据](../artifacts/optimization/diagnostics/20261211-case5-local-ground/return-vias.json)

1. 验证按共边和直接接地孔选择可合并分片的通用方案，拒绝改变铜图、填平孔洞或跨越真实间隙的候选。同步评估换层附近的回流通道。
2. 保留七包兼容性检查，继续验证跨导出器钻孔坐标精度差异。
3. 用首轮 DSN 比较固定和释放阶段的工作量。只在缩小真实开路或退步且保存板独立通过时评估修改布线预算。

此前轮次的接续入口如下。

1. `primary-route-budget` 的七板回归已完成。Case 4 两次实测均为 3226.585 mm，消除上轮 8.232 mm 的增加。七板铜盘均通过，Case 5 的五项退步和一组缺失的差分路径证据阻止晋升。后续先定位微逃逸多起点对共享时限的依赖。[路由预算对照](../artifacts/optimization/diagnostics/20261202-case4-route-budget/comparison.json) · [预算变体与全量结果 PR #25](https://github.com/Igzela/cloud-pcb-studio/pull/25)
2. 继续 Case 5 的独立开路和回流问题，使用下文的已布通候选和逐层覆铜对照。
3. 如需完成中断的覆铜对照，从 `work/pcb-verification-integrity` 在兼容工具链上使用下方命令。源清单 SHA-256 为 `31220f0045e40c26d5642f575f90af08649f81745faa92be381b7b7a3c68251b`，已有五个检查点的 280 个文件可复用，续跑会重新执行浏览器和板级检查。
4. 复核旧版 Board 1 两个连接器的确切料号和装配包络。生产覆铜只在真实孤岛仍可检出、保存铜面和孔洞独立复查通过后再采用单轮廓编码。所有新泛化结论仍需单独的密封批次实验。
5. 核对铜图解析复用的全量收益。首个 `cProfile` 样本中，Case 1 的 36.67 秒有 34.97 秒用在严格 PyGerber 解析。新实现只在同次求解内复用内容完全相同且已严格校验的铜图，独立检查和优化轮次仍重新读取。39 项聚焦测试通过。真实 Case 1 制造包的第二次复查从 22.21 CPU 秒降到 1.10 秒，报告逐字段一致。该数据覆盖一个制造包。[严格解析复用 PR #26](https://github.com/Igzela/cloud-pcb-studio/pull/26)
6. 求解器正常退出并核验源码、输入和工具链后立即登记原始产物哈希，可以在浏览器或审计中断后复用已完成的求解，随后重新复核。75 项工作流测试通过。[等待审计检查点 PR #27](https://github.com/Igzela/cloud-pcb-studio/pull/27)

Case 5 的后续修复可从已布通且保留差分几何的候选出发，保持网络换层关系，尝试小范围移动必要过孔并补接同层线段。用反焊盘并集面积筛选候选，再从保存板复测最小线宽、间距、连通、各层参考铜面积及连通性。已保存板的 In1 地铜仍差 1.067780 mm²。复用现有插件焊盘的实验在 In1 回收 0.429748 mm²，同时在底层损失 4.120945 mm²。逐层面积已能独立测量，参考铜连通性还需单独验收。[已布通候选对照](../artifacts/optimization/diagnostics/20261128-case5-led-bottom-bypass/corrected-vs-active.json) · [插件焊盘换层对照](../artifacts/optimization/diagnostics/20261128-case5-led-bottom-bypass/reference-pour-comparison.json)

局部移孔筛选保留了 39 个网络的既有铜。18 枚可编辑过孔中，只有一枚满足保守的双分支移动条件。对同一块源板做单网 LVS，确认移除该孔会断开连接。在 0.60 mm 范围内找到 173 个预计可增加 In1 地铜的点，全部与受保护铜发生净距冲突。下一项可检验的假设是允许重接同网多分支，同时保持受保护铜和电气连通关系。[移孔筛选与重放命令](../artifacts/optimization/diagnostics/20261202-case5-via-antipad/README.md)

保留并重接同网多分支后，六枚过孔的最佳方案分别通过单网 LVS。五个相容移孔的组合板保存重读后，整板开短路均为零，39 个受保护网络与差分测量保留，最小线宽 0.100 mm，四层最小异网铜距 0.1266273 mm。实测 In1 回收 0.311646 mm²，距活动基线仍差 0.756134 mm²，顶层和 In2 地铜有所减少。[保存板、覆铜与独立审计](../artifacts/optimization/diagnostics/20261202-case5-multibranch-vias/README.md)

使用逐层精确复现源板的匹配重覆铜流程，实测六个单移孔、三个双移孔和一个五移孔组合。10 个实测子集均未达到 In1 增益且其余三层面积不退步的条件，37 个兼容子集尚未实测。[样本、源板对照和重放包](../artifacts/optimization/diagnostics/20261202-case5-pour-subsets/README.md)

四层地铜几何对照将 Case 5 的主要损失定位在 In2。闭合样板的 In2 地铜净少 17.361658 mm²，实际移除的 31.301797 mm² 中，31.301365 mm² 与新增走线或过孔的退让区重合，其中 18.750466 mm² 仅与 `+3V3` 走线的退让区重合。两次从冻结归档执行得到相同的几何测量，错误输入哈希被拒绝。下一轮保留闭合目标和受保护走线，优先比较相邻分支和过孔对四层参考铜的净占用。[测量、对照和重放脚本](../artifacts/optimization/diagnostics/20261202-case5-clearance-attribution/README.md)

### 12 月 3 日并行对照

| 改动 | 已验证结果 | 剩余工作 |
| --- | --- | --- |
| 预布线调整电容姿态 | 保留现有受保护走线和地铜时，788 个同面姿态均未找到可用走廊。开放未分配的信号铜后，原姿态复现旧预布线走廊。仅旋转可将供电链路从 4.149 降至 3.851 mm、地支路从 0.850 降至 0.650 mm。旋转加 0.25 mm 位移可将供电链路降至 3.642 mm。 | 用相同冻结输入对照三种姿态的整板保存结果。优先检查独立 LVS、差分、逐层参考铜和制造文件。[摆位重放](../artifacts/optimization/diagnostics/20261203-case5-placement-screen/README.md) |
| 保留原器件和换层点，改 In2 供电分支 | 保存板的 In2 地铜较闭合样板增 0.993715 mm²，其他三层面积一致。独立 LVS 零开短路，受保护铜和九组差分测量一致，铜盘匹配 556 项，钻孔通过。 | 相较活动基线仍少 16.367943 mm² In2 地铜，另外三层也有原闭合样板的缺口。继续比较更低占用的布线走廊。[保存板与逐层实测](../artifacts/optimization/diagnostics/20261203-case5-plane-options/README.md) |
| 保持现有异网铜，仅重新接地铜岛 | F.Cu 理论面积上界已低于活动基线。B.Cu 最大浮岛可覆盖面积缺口，但现有过孔间距和铜距下找不到可用的新增缝合孔。 | 另行验证有真实连接且符合铜距的同层地桥。该路线无法独立修复 F.Cu。[铜岛上界与约束](../artifacts/optimization/diagnostics/20261203-case5-plane-options/README.md) |

```bash
source scripts/env.sh
python -m scripts.optimize_pcb run --cases all --variant dense-escape-repair \
  --case-timeout 900 --label native-zones-closeout-resume \
  --resume-from artifacts/optimization/runs/20261130T012722811412Z-native-zones-resumed \
  --hypothesis 'Complete the interrupted native zone regression with validated checkpoints and unchanged source, inputs, and tools.'
```
