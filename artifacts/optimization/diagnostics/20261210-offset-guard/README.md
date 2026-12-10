# 偏心焊盘短路与安装槽的原生对照

合成板的镀通铜盘偏移 0.25 mm 后碰到邻近异网铜。KiCad 原生 DRC 检出了 `GND/OTHER` 短路，旧版项目 LVS 漏报。新增测试要求盲求解、项目 CAM、保存板 DSN 和两条 LVS 路径返回可定位的错误。偏心差分端子无法按现有模型测量，返回 `UNKNOWN`。省略偏移或显式填零仍可通过常规验证。[原生反例与坐标调查](https://github.com/Igzela/cloud-pcb-studio/tree/work/pcb-integrated-cam-gate/artifacts/optimization/diagnostics/20261205-pad-offset-semantics)

另用 KiCad 9.0.2 原生 Excellon 核对带偏移字段的 30° 非镀通长槽。原生输出的 1.20 mm 刀具，两端刀心距 1.80 mm。新版 DSN 对实际槽的四层净空均为 0.500258 mm。140 项定向测试通过。[原生槽实测](native-npth-replay.json) · [本地测试输出](guard-pytest.txt)

从项目根目录用已准备的工具链重放：

~~~bash
source scripts/env.sh
PYTHONPATH="$PWD" python artifacts/optimization/diagnostics/20261210-offset-guard/native-npth-replay.py <新的输出目录>
~~~

`compare-legacy-boards.py` 从活动基线清单读取七块公开保存板及输入，核对哈希后复算两条独立 LVS 路径。在修复前和修复后的工作树分别运行并比较输出。

七块活动基线保存板、有效规格和原始报告均与冻结清单一致。没有非零偏移，修复前后两条独立 LVS 的完整报告逐板哈希相同。Case 5 保留一处既有开路，其余六板零开短路。[七板复算](seven-exposed-lvs-replay.json)
