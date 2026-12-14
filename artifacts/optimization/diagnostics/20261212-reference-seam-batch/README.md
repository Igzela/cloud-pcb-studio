# 通用覆铜分片合并试验

在同一网、同一层、同一覆铜区内，筛选内部没有同网贯通孔中心的分片。寻找共边且内部有同网贯通孔中心的邻片。按共边长度优先，仅保留能得到单个有效无孔多边形的合并。点接触、真实间隙和有孔并集不符合此条件。同一邻片接受多次合并时逐次重验。输出副本保存重读后逐区比较精确平面并集。

七块公开基线依次发现 55、80、51、147、37、50、43 个候选。Case 11 的无效顶层保存区跳过。随后对 Case 5 局部退让板及手工合并一处分片的样板筛查，分别有 41、40 个候选。[筛查明细](seams.json)

只在局部退让板上批量执行。41 个合并全部通过几何检查，四层 KiCad 原生铜图逐网对称差均为 0 mm²。KiCad 9.0.2 孤铜告警从 98 降到 64，总 DRC 数从 1046 降到 1012，未连接项为 0。保存板零开路、零短路、零过孔压盘。该方法调整保存轮廓，无法修复物理上的孤铜。通用求解器采用前需要验证七板、无效输入、真实断开的反例与坐标精度。[铜图比较](delta.json) · [独立检查](independent.json) · [DRC](drc.json) · [板与铜图](native.tar.gz)

在项目根目录使用[局部退让归档](../20261211-case5-local-ground/native.tar.gz)的 local.kicad_pcb 作为输入。对照原生铜图目录为该归档中的 candidate-gerber。脚本参数分别为源板和全新的目标路径。

```bash
source scripts/env.sh
python "$archive/merge.py" "$source_board" "$out/local.kicad_pcb"
kicad-cli pcb drc --all-track-errors --format json --output "$out/drc.json" "$out/local.kicad_pcb"
kicad-cli pcb export gerbers -l F.Cu,In1.Cu,In2.Cu,B.Cu -o "$out/cam/" "$out/local.kicad_pcb"
source scripts/env.sh
PYTHONPATH=".:$unpacked" python "$archive/../20261212-case5-in1-seam/compare_artwork.py" "$unpacked/candidate-gerber" "$out/cam"
```

## 七板复查与拒绝原因

另从 20261122 活动基线独立执行，顺序为 Case 1、2、3、4、5、10、11。五个合成对照验证了共边、1 nm 间隙、点接触、异网孔和相交。463 处合并均在保存重读后维持原分区的平面并集。Case 11 的无效顶层分区仍跳过。七板的原生 DRC 首次尝试在 Case 1 控制组中断，本次完整复查范围为四层铜图导出。

两组旧格式输入各去掉已不支持的实心填充模式字段，KiCad 9.0.2 提示按最佳努力转换。直接解析原生区轮廓时，28 组均遇到无效区域，严格区域比较保留 UNKNOWN。另行在绝对 4:6 毫米坐标下检查原始指令，剔除生成日期后 21 组一致，7 组仍有差异。涉及 Case 2 顶层、Case 4 内层二、Case 5 与 10 顶底层、Case 11 内层二。共 9 个删点和 2 个坐标替换，最大单次删点对应三角形面积为 826909.5 nm²。这是相邻顶点的局部数值，尚未建立最后曝光铜面的等价证明。保留实验实现，禁止据此替换默认序列化。

[保存板统计](seven-stats.json) · [原生指令与摘要](commands.json) · [七组差异图](changed-layers.tar.gz) · [严格区域比较](unsupported-regions.json)

从主线根目录重放。运行目录为原始基线轮次，结果目录使用全新空目录。

```bash
source scripts/env.sh
python "$archive/check_seams.py"
bash "$archive/export.sh" "$run" "$out"
source scripts/env.sh
python "$archive/compare_commands.py" "$out"
source scripts/env.sh
python "$archive/compare_layers.py" "$out" case1 case2 case3 case4 case5 case10 case11
```
