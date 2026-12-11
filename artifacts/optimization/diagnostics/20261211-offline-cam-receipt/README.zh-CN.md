# Case 5 补盘包归档复查

使用活动七板基线中的公开 Case 5。脚本先确认原轮次清单的 SHA-256，再读取原归档，生成临时补盘包并独立复查。两层各补 98 个铜盘，四层实测各匹配 137/137。复查匹配 137 个镀通孔和 4 个非镀通孔，两内层的铜至板边距离均为 0.30 mm，未测得越出板框的铜。

对照仅在临时包的镀通钻孔文件头部插入 Excellon 注释。独立钻孔几何复查仍通过，归档复查以退出码 `1` 拒绝该包，并报告 `gerbers/PTH.drl` 与回执摘要不符。定向测试另覆盖伪造原清单引用、钻孔摘要和内层额外图元摘要，以及回执字段重复或伪造的测量值。将内层走线的圆形光圈换成最小尺寸相同的矩形光圈并更新摘要，近似间距计算相同，实际图元核对仍会拒绝。

从仓库根目录重放，脚本会丢弃临时包并在标准输出打印结果。

```bash
bash artifacts/optimization/diagnostics/20261211-offline-cam-receipt/replay.sh
```

[机器可读结果](result.json)

## Case 1 层用途属性对照

使用 #43 生成的公开 Case 1 补盘包。在临时副本的 `gerbers/In1_Cu.gbr` 头部插入 `G04 #@! TF.FileFunction,Soldermask,Top*`，并将该文件的新 SHA-256 写入回执的 `output_sha256`。修复前的 `618e6ac` 返回 `PASS`。修复后的复查拒绝这份副本，原包仍可通过。普通 Gerber 注释仍受支持。`#@!` 是标准属性的注释写法，`.FileFunction` 指明制板层用途。[Ucamco Gerber 规范 4.1、5.1 与 5.6.2 节](https://www.ucamco.com/files/downloads/file_en/554/gerber-layer-format-specification-revision-2026-05_en.pdf)
