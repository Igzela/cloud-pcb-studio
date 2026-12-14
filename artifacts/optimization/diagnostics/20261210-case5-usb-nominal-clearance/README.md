# Case 5 USB 标称宽度样板的局部净距复测

从九个 USB 盘均为 0.70 mm 的负例出发，去掉 USB1-2 上的三段 U 形补偿，换成同层直段。这条直段全部位于原盘自己的连续铜面内。只改动 /U2D_N 的这一处补偿几何。

- USB1-8 到邻网的最小局部距离由 0.060000 提升至 0.139818 mm，超过冻结路由规则的 0.125 mm。新的最近铜面是 GND。
- 保存板独立 LVS 保持零开短路，最小线宽检查通过，四层保存参考铜无面积改变。原生 KiCad 四层最小铜边距仍为 0.500 mm，PTH、NPTH 钻孔指令一致。
- 原生顶层铜移除 0.16135618 mm²。其余三层、顶层阻焊和钢网无图形变化。
- 该对的名义中心线偏斜由 2.941910 增至 3.841910 mm。两份板在使用已证实的同盘直线时均为 3.777673 mm。两种几何口径都超过既有 0.20 mm 阈值，这块板继续用于诊断。

[原厂加宽负例](../20261210-case5-usb-supplier-width/README.md) · [端子铜内实际通路](../20261210-terminal-pad-bypass/README.md) · [局部净距和保存板复核](review.json) · [原生 CAM 结果](native-verification.json) · [改动后保存板及 CAM](native-candidate.tar.gz)

把原厂加宽负例的 supplier-signal-width.kicad_pcb 放入输出目录，从原姿态归档提取有效规格和原报告到输出目录下的 source/。项目根目录加载环境后执行以下命令。

~~~bash
source scripts/env.sh
PYTHONPATH="$PWD" python <本目录>/replay.py <输出目录>
~~~
