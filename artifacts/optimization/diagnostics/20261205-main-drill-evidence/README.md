# 制板钻孔与归档证据

优化入口独立读取最终保存的 PCB 和两份 Excellon 钻孔文件。候选晋升要求 PTH、NPTH 实测通过，且最终清单的哈希与读取时使用的字节一致。求解过程沿用主线的候选选择和制造文件写出逻辑。

以主线 `0a05ff9` 为旧测量对照，复查两个冻结轮次的七块公开板，共 14 块。逐板检查原有优化指标一致，764 个钻孔避让几何的 WKB 逐字节一致。14 块的板与钻孔文件均与原始归档清单一致。[逐板证据](archived-comparison.json) · [84 项定向测试](focused-test-output.txt)

以活动轮次的 Case 5 为对照，CLI 从原始文件测得 PTH 137/137、NPTH 4/4，退出码为 0。从独立副本删除 LAN1 的一个 3.30 mm 安装孔后，NPTH 为 3/4，退出码为 1。缺失整份 NPTH 文件时返回 UNKNOWN，退出码为 2。[原样结果](case5-positive.json) · [缺孔结果](case5-negative.json) · [缺文件结果](case5-unknown.json)

重放脚本接收含两轮冻结产物及 `0a05ff9` 历史的项目路径。两份冻结清单的完整哈希写在脚本中。第二轮产物来自 `work/pcb-micro-route-budget`。

~~~bash
source scripts/env.sh
PYTHONPATH="$PWD" python artifacts/optimization/diagnostics/20261205-main-drill-evidence/replay.py <冻结归档项目路径>
~~~
