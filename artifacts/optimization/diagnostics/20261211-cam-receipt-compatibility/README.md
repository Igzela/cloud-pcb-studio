# 离线补盘包的回执复查

[复查入口和实现 #45](https://github.com/Igzela/cloud-pcb-studio/pull/45)

公开 Case 1 使用 #43 生成的旧补盘包。原包在修订后复查通过，两张内层铜图各补 64 处。对照将内层文件的 `.FileFunction` 元数据声明为顶层阻焊，并同步重算回执中的该文件摘要。旧复查返回 PASS，修订后返回 REJECTED。修订将 `#@!` 识别为保留的 Gerber 属性记法，普通注释照常处理。[Case 1 实测结果](case1-gerber-file-function.json) · [Gerber 规范第 4.1 与 5.1 节](https://www.ucamco.com/files/downloads/file_en/554/gerber-layer-format-specification-revision-2026-05_en.pdf)
