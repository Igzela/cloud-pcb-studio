# 离线补盘包的回执复查

[复查入口和实现 #45](https://github.com/Igzela/cloud-pcb-studio/pull/45)

公开 Case 1 使用 #43 生成的旧补盘包。原包在修订后复查通过，两张内层铜图各补 64 处。对照将内层文件的 `.FileFunction` 元数据声明为顶层阻焊，并同步重算回执中的该文件摘要。旧复查返回 PASS，修订后返回 REJECTED。修订将 `#@!` 识别为保留的 Gerber 属性记法，普通注释照常处理。[Case 1 实测结果](case1-gerber-file-function.json) · [Gerber 规范第 4.1 与 5.1 节](https://www.ucamco.com/files/downloads/file_en/554/gerber-layer-format-specification-revision-2026-05_en.pdf)

## 最终主线

主线提交 `c2d1a66f79cf280bba6ce9f76067ba794d31f528` 的树为 `01749e72ea00b5b84e346e9d3397d1c54bc2b2ca`，与本地回归的合并树一致。430 项测试通过，耗时 298.20 秒。保留全部警告。[本地测试日志](pytest-final-merge.txt) · [合并后 GitHub CI](https://github.com/Igzela/cloud-pcb-studio/actions/runs/48897952337)

重放使用两个独立工作树，分别检出旧补盘工具 `0b607bc75c91ecaf24c372f5f27ae313e8ef3df9` 和上述最终主线。原始轮次目录取 `artifacts/optimization/runs/20261122T134458373666Z-exact-geometry-and-micro-escape`，结果目录提前创建。两套工具使用同一原始清单，脚本在放行前核对清单摘要。复查仅覆盖归档、铜盘与钻孔对应关系。

```bash
bash replay.sh "$old_checkout" "$main_checkout" "$original_run" "$results" case1 case2 case3 case4 case5 case10 case11
```

七个公开制造包均由旧版生成，通过合入后的独立复查。四层合计匹配 5,584 项，其中两内层补齐 1,532 处。七份摘要和属性修复前的健康包逐字节一致。记录含逐文件 SHA-256、铜盘匹配数、PTH 与 NPTH 证据及板边距。

[Case 1](case1.json) · [Case 2](case2.json) · [Case 3](case3.json) · [Case 4](case4.json) · [Case 5](case5.json) · [Case 10](case10.json) · [Case 11](case11.json)
