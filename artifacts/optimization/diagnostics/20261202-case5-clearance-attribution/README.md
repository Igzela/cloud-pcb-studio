# Case 5 闭合样板的逐层地铜损失

对活动基线、线宽修正后的闭合样板、五个移孔的组合板和插件孔换层板分别读取保存的铜层。走线按端点、层与线宽比较，过孔按位置、尺寸及换层范围比较。使用保存样板对应的覆铜退让量构造实际新增和移除走线的间距区域，再计算它与独立重读的铜层差集的交集。记录同时覆盖全部区域和每类互相重叠的区域，避免重复累计地铜面积。DSN 中的 0.125 mm 布线净距单独核对。

| 层 | 闭合样板相较活动基线的净变化 mm² | 实际移除 mm² | 与新增走线或过孔间距区重合 mm² | 间距区之外 mm² |
| --- | ---: | ---: | ---: | ---: |
| F.Cu | −1.255978 | 12.509882 | 11.197036 | 1.312846 |
| In1.Cu | −1.067780 | 4.277547 | 4.277412 | 0.000135 |
| In2.Cu | −17.361658 | 31.301797 | 31.301365 | 0.000432 |
| B.Cu | −2.678235 | 18.463463 | 14.084412 | 4.379051 |

In2 移除地铜中，20.832652 mm² 与新增 `+3V3` 走线的间距区域重合，`/LED0` 对应 6.211402 mm²。In1 移除地铜中 2.791728 mm² 与新增 `+3V3` 过孔的间距区域重合。同一片地铜可进入多个分组，另记录每一组独有的面积和边界。五个移孔的组合回收 0.311646 mm² In1 地铜，同时少了 0.386155 mm² In2 地铜。插件孔挪至底层的 `/LED0` 分支回收 6.304194 mm² In2 地铜，但少了 4.120945 mm² 底层地铜，其中底层 12.427661 mm² 的移除与新走线间距区域重合。上下层另有大块残差，后续需独立检查地铜是否仍接地及孤岛是否改变。

匹配重覆铜的阴影板复现原闭合样板的四层保存铜，没有测到新增或移除区域。保留真实地铜变化但取消走线差异时，全部移除地铜都落在间距区之外。两个自行构造的多边形对照验证了等分面积和重叠去重。历史活动板开路归档和闭合样板的独立审计均参与哈希核验。本轮复测几何交集，新的连通性、差分、回流和制板结论仍需从新候选的保存文件独立得到。

实验支持优先在冻结已闭合目标和受保护铜的前提下，搜索邻接 `+3V3` 的低 In2 占用走线路径和过孔位置。按四层净空并集筛选候选，再对最优合法候选复测。是否存在同时保住活动基线四层地铜面积并闭合的路径仍未验证。

在包含冻结输入的工作树根目录重放。归档结果使用 `bf3ddd22f3dd39424dad6272d00c5fcfcd33b2a8` 的核验源码。将 `diagnostic` 设为本目录绝对路径。下列命令从 `5f84e46d3b34840a164f12a9a2888b728c6987a4` 提取两份输入到新临时目录。

```bash
source scripts/env.sh
diagnostic=/path/to/20261202-case5-clearance-attribution
scratch=$(mktemp -d)
archives=artifacts/optimization/diagnostics
archive_commit=5f84e46d3b34840a164f12a9a2888b728c6987a4
git show "$archive_commit:$archives/20261202-case5-multibranch-vias/replay-and-saved-boards.tar.gz" |
  tar -xzOf - case5-combined-via.77c8wF/combined-case5.kicad_pcb > "$scratch/combined.kicad_pcb"
git show "$archive_commit:$archives/20261202-case5-pour-subsets/replay-and-zone-shells.tar.gz" |
  tar -xzOf - ./zones-source.kicad_pcb > "$scratch/noop.kicad_pcb"
PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  nice -n 19 python "$diagnostic/attribute.py" --combined "$scratch/combined.kicad_pcb" \
  --noop-shell "$scratch/noop.kicad_pcb" --output "$scratch/result.json"
```
