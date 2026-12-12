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
