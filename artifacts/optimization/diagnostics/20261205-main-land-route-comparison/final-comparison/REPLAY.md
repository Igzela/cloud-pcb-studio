# Case 5 内层铜盘试验复核

本轮是公开单板诊断。对照源码为 `0a05ff96b652adcfae841bf46866ed184bd8a090`，试验源码为 `df2d824dc8b64f7afe0760448aa1fe3d54bcbede`。两臂均使用同一公开 Case 5 输入、`--dense-escape-repair` 与 900 秒外层超时。恢复时根据冻结记录核验了 Python、FastRoute、Freerouting、Chromium 包装器及输入字节。控制源码文件指纹与启动时一致，试验源码指纹仅在实验导出器及独立铜盘验证相关五处发生变化。

控制臂待审产物来自前次已执行完成的求解器。原父进程退出码记录为 `NOT_CAPTURED`。CLI 最终 JSON 与保存报告的项目及审计字段一致。前次浏览器检查缺少临时工作树里的浏览器缓存，本次在拷贝上使用持久 Chromium 缓存重跑，浏览器和保存板复核通过。原始产物保持原样。独立测得 52 个组件位置与报告一致，两处开路在 `/M3_N` 和 `/LED0`，未测到短路。详见 [保存板复核](../same-board/control-saved-lvs.json)。

对这块固定保存板，旧导出和试验导出仅改变两张内层铜图。各内层从 40/140 提升到 140/140，外层保持 140/140。KiCad 9.0.2 原生复测同样各层 140/140。原内层图遗漏板边铜盘，补全后的两层内层铜边距实测从 0.500 mm 变为 0.300 mm。此项实测反映漏盘修复之后的实际板边，不改变该固定保存板的走线。Gerber、原生导出和测量分别见 [归档](../same-board/control-export-cross-checks.tar.gz)、[新旧导出](../same-board/control-cross-export.json) 与 [原生复查](../same-board/control-native-land-review.json)。

端到端结果中的路由差异需要与 CAM 分开理解。两臂有效输入和 Freerouting 输入 DSN 字节相同。FastRoute 初始 coupled 和 individual 阶段在首次制板导出之前已经产生不同结果，未布通数量分别从 12、13 变为 14、14。两组单次求解的最终差异不能用于估计出口实现对路由选择的单独因果效应。[导出前阶段对比](pre-export-router-comparison.json)
