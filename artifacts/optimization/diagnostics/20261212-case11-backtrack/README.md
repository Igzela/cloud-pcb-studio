# Case 11 顶层保存面折返

旧基线 GND_F_Cu 第 20 号填充多边形有三个连续顶点，单位为 0.0001 mm 网格。由 (73837,544087) 到 (73836,544086) 的向量为 (−1,−1)，下一段为 (1297,1297)。它沿原直线退回后再次经过出发点，重叠长度约 0.141421 µm。使用整数网格仍为无效轮廓。

只在实验副本删除中间顶点。顶层自比较从 UNKNOWN 变为 MEASURED。两份旧格式 PCB 直接在 KiCad 9.0.2 导出时存在兼容问题，原板直接导出失败。在两个导出副本中都省略过时的模式字段，原生工具提示旧填充策略按最佳努力转换。去掉两条生成时间信息后，原生顶层 Gerber 逐字节一致。实验没有改变原始冻结输入或回写历史验收。

从主线 `578f08a` 的仓库根目录重放，工作目录需独立于冻结轮次。

```bash
d=$(mktemp -d)
mkdir "$d/original"
cp "$baseline_checkout/artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape/case11/routed.kicad_pcb" "$d/original/board.kicad_pcb"
bash "$archive/replay.sh" "$d"
```

[两份原生铜图](native.tar.gz) · [原测量](original.json) · [实验副本](edited.json)

## 七板对照

按 KiUtils 读出的坐标十进制表示做共线和方向判定。部分旧轮廓带有亚纳米小数，直接使用高精度十进制运算，避免把坐标取整创造伪折返。共遍历 1,914 个填充轮廓，检测到一处连续反向重叠，位于 Case 11 的上述位置。此检查仅针对相邻非零边，不能排除其它自交。[逐板记录](reversals.json)

```bash
source scripts/env.sh
python "$archive/backtrack_screen.py" "$baseline_checkout/artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape" case1 case2 case3 case4 case5 case10 case11
```
