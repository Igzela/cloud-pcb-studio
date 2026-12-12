# 双面端子、跨层孔与真实间隙

复核 [#57](https://github.com/Igzela/cloud-pcb-studio/pull/57) 的 7661e9a 和 [#58](https://github.com/Igzela/cloud-pcb-studio/pull/58) 的 9582eb9。实验复用上轮小板的尺寸，底层增加两个独立 SMD 端子，去掉中央填充和中孔。端子之间必须经两个镀孔与顶层铜连接。不改已有生产板或布线路径。

## 原生 DRC 与制板数据

[六组测量](results.json)均使用 KiCad 9.0.2。每板运行两次 DRC，分类计数一致，violations 均为空。未连接项单独统计。独立导出顶、底 Gerber 和分组 Excellon。Gerbonara 重建铜面并集，只在孔环样本被相应铜面覆盖时关联上下层。两端用设计给定的焊盘位置检查，测量使用实际导出铜面、钻径与孔位。每板另删去右侧镀孔，六次均检出缺孔且导出几何不再有端到端路径。

| 顶层表示 | 原生未连接项 | 保存板开路 | CAM 路径 | 对整块基准顶层铜面差 mm² |
|---|---:|---:|---|---:|
| 整块 | 0 | 0 | 有 | 0 |
| 两块共边 | 1 | 0 | 有 | 0 |
| 两块重叠 0.02 mm | 1 | 0 | 有 | 0 |
| 共边加 0.2 mm 宽连接线 | 0 | 0 | 有 | 0 |
| 1 mm 缝隙 | 1 | 1 | 无 | 8 |
| 0.005 mm 缝隙 | 1 | 1 | 无 | 0.04 |

底层对称差均为零。重叠仍有原生未连接项。显式连接线沿两孔中心，完全在已有顶层铜面内。其效果仅在该双面样例验证。不能用连线跨越实际空隙、改变差分路径或豁免原生错误。下一步在带孔洞的多层铜面上先证明连线包含于同网铜面，并独立检查全层 Gerber、钻孔、DRC 和受保护路径。

[兼容前的结果](before-drill-support.json)中，项目的严格读取器拒绝了 FMAT,2 和头部之后的 G90，strict_xnc 为 UNKNOWN。此时 drills 仅是直接读取 Gerbonara 对象的探索性计数。更新后六组严格核对均通过。[另加非镀机械孔](npth_control.json)后，真实分组通过，交换文件为 UNKNOWN，替换成有效但零孔的非镀孔文件为 FAIL。只验证显式十进制公制圆孔，不推广至所有 Excellon 变体。

## 公开基线复核

[七板结果](saved_replay.json)显示两种 LVS 对开短路结论一致。两者都只检出 Case 5 的 Net-(U3-DVDD10_UPS) 开路，未检出短路或过孔压盘。七份钻孔对照均通过。这里只复核已保存板，没有重跑布线或更换基线。

## 复跑

从包含上述两个改动的仓库根目录执行。d 指向本归档绝对路径，scratch 为不存在的工作目录，run 为 20261122T134458373666Z-exact-geometry-and-micro-escape 目录。时间戳会导致新导出的字节摘要变化。

```bash
export PYTHONPATH="$PWD:${PYTHONPATH:-}"
source scripts/env.sh
python "$d/terminals.py" "$scratch"
source scripts/env.sh
python "$d/npth_control.py" "$scratch"
source scripts/env.sh
python "$d/saved_replay.py" "$run"
```

## 四层内层避空对照

[四层样板](inner.py)将端子通路移至 In1。分成四块共边填充，中间保留 2 × 2 mm 避空。每组重读板、运行两次 KiCad DRC、分别导出四层铜图和两份钻孔文件，独立重建镀孔与端子路径。检查对象是导出的名义几何，未检测加工成品。

| 方案 | KiCad 未连接项 | 孤铜警告 | In1 对称差 mm² |
|---|---:|---:|---:|
| 原始分区 | 1 | 2 | 0 |
| 水平直穿 | 0 | 2 | 0.4 |
| 中心线恰在避空边界 | 0 | 1 | 0.2 |
| 手工指定绕行控制 | 0 | 1 | 0 |
| 自动搜索 | 0 | 1 | 0 |

[原始测量](inner.json)中另外三层铜面均未变，各组钻孔都与板一致。原生未连接项归零不足以证明未侵入避空。自动组从重读板提取两个端点及同网铜面，按线宽一半加 0.002 mm 余量收缩填充，使用 0.2 mm 八向网格，检查每条边和最终整条走线。真实断开和仅余 0.15 mm 狭颈时均无法通过 0.2 mm 线宽，未下调线宽。保留孤铜警告，不作为制板通过结论。

```bash
source scripts/env.sh
PYTHONPATH="$PWD:${PYTHONPATH:-}" python "$d/inner.py" "$new_scratch"
```
