# 保存面比较器七板回归

对 20261122 活动基线的七块公开板逐板与自身比较。控制版本为 `0b607bc`，候选为 [PR #47](https://github.com/Igzela/cloud-pcb-studio/pull/47) 的 `a29bd8d`。控制版本和主线 `c2d1a66` 的比较器与轮次入口源码相同。

- 共 27 个可测量层，未产生虚假分裂或合并。去除新增的 `fill_topology` 后，两版完整输出一致。
- Case 11 的 F.Cu 保留 UNKNOWN。该冻结板 GND_F_Cu 的第 20 号填充多边形（从 0 编号）在 (7.3837, 54.4087) mm 附近自交。下一轮需要独立比较生成前多边形、保存坐标和原生铜图。
- [实板分裂反例](../20261212-case5-in1-seam/README.md)验证真实的铜面断开和零宽共边分片。全量 [pytest](split-suite.txt) 432 项通过。

复查时在上述两个版本的独立仓库根目录执行以下命令，传入含活动基线的仓库根目录。

```bash
source scripts/env.sh
PYTHONPATH=. python "$archive/check_controls.py" "$baseline_checkout"
```
