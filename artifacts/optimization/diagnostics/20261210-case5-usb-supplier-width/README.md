# Case 5 USB 原厂信号焊盘宽度对照

以右板边已恢复 2.65 mm 标称槽基准的样板为对照，只将 USB1 九个信号焊盘由 0.50 × 1.80 mm 改为 GCT 图纸的 0.70 × 1.80 mm。解析 KiCad 文件后逆转九处宽度即与对照一致，槽孔、走线及已保存填铜原样。新样板的 LVS 为零开短路，差分路径长度不变，KiCad 9.0.2 四层铜图距板边仍至少 0.500 mm。[原厂图和装配边距](../20261205-case5-usb-mechanical/README.md)

加宽后，USB1-8 与 `/U2D_N` 的顶层走线净距由 0.160 降到 0.060 mm，低于该冻结板的 0.125 mm 路由规则。最近物是现有 0.28 mm 宽补偿绕线，横段位于 (y = 10.95) mm，(x = 45.9142) 到 (46.3192) mm。源线网的位置或缩短补偿后必须再次比较差分长度和相邻参考铜。这块样板保留为间距负例。[净距、线段和最近点](clearance-witness.json)

原生导出中只改变顶层信号铜、阻焊及钢网。新增顶层实体铜面积为 2.295790 mm²，阻焊和钢网图形各增加 3.240000 mm²。内两层及底层铜无几何变化。实际采购料号和装配、焊接仍待验证。[保存板和原生铜图](supplier-boards-and-cam.tar.gz) · [独立复算](review.json)

从[原姿态板包](../20261203-case5-placement-routing/README.md)提取有效规格和原报告，再从[板边对照包](../20261205-case5-usb-alternatives/README.md)提取 `outline-extension.kicad_pcb`。将两份源数据放到输出目录的 `source/`，按 [输入哈希](source-files.sha256) 校验。再从项目根目录执行。

~~~bash
source scripts/env.sh
PYTHONPATH="$PWD" python <此目录>/replay.py <输出目录> <输出目录>/source
~~~
