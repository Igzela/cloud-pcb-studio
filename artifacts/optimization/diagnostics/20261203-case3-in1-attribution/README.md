# Case 3 有界路由的 In1 地铜损失

从活动基线和已回写的 96 候选样板重读保存地铜。按实际走线和过孔几何构造新增间距区域，比较从基线消失的铜覆盖面积。In1 参考铜实际移除 5.249809 mm²，新增 4.565993 mm²，净少 0.683815 mm²。移除项中 5.249590 mm² 与新间距区域重合，剩余 0.000218 mm²。主要区域与三条霍尔信号的过孔退让区重合。报告将重合总量和各组独占的面积分开记录。同一保存板与自身比较得到零增减。

这个结果支持同时比较走线长度和新过孔对保存参考铜的占用。下一组可在相同计数配置下改变路由器的过孔代价，并检查它是否把层内铜损失换到了其他位置。当前测量描述保存形状的几何交集，回流连通性以独立验证为准。

[测量和输入哈希](in1-attribution.json) · [同板对照](in1-attribution-control.json)

在含冻结产物的完整工作树中运行：

```bash
source scripts/env.sh
d=artifacts/optimization/diagnostics/20261203-case3-in1-attribution
prior=artifacts/optimization/diagnostics/20261202-case3-count-budget
base=artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape/case3/routed.kicad_pcb
scratch=$(mktemp -d)
git show e6ff956:artifacts/optimization/diagnostics/20261202-case5-clearance-attribution/attribute.py > "$scratch/attribute.py"
tar -xzOf "$prior/saved-boards.tar.gz" ./bounded-96/routed.kicad_pcb > "$scratch/candidate.kicad_pcb"
PYTHONPATH="$PWD" python "$d/attribute-in1.py" "$base" "$scratch/candidate.kicad_pcb" "$scratch/attribute.py"
```
