# 冻结制造包离线补盘

无需重新运行布线。离线命令只修补原清单能核验的四层求解器制造包。独立读取保存板和 Gerber，复制同一孔在外层的已核验图元，输出前逐一对账原有内层图元。保存板、钻孔、阻焊、钢网、丝印与外层铜保留原文件。复跑要求原案例目录、原清单和新的目的目录。

公开 Case 5 的同一保存板对比中，旧图的内层各匹配 40/140。离线补盘、试验导出与 KiCad 9.0.2 原生图各匹配 140/140。离线与试验导出的四层铜面几何对称差均为 0 mm²。两张内层图的实际铜边距从 0.500 mm 降到 0.300 mm，回执保留该缺口。独立钻孔为 PTH 140/140 和 NPTH 4/4。[三种导出的核验](case5-same-board.json) · [原保存板与三套 Gerber](https://github.com/Igzela/cloud-pcb-studio/tree/work/pcb-integrated-cam-gate/artifacts/optimization/diagnostics/20261205-main-land-route-comparison)

用活动基线 Case 1 的实际保存板替换 Case 5，或将 Case 5 的 In2 文件冒充 In1，均退出 1 且没有输出包。合成对照覆盖外层身份、重复铜盘、被极性清除的铜盘、错列钻孔及目标目录重复使用。并行发布检查保留已存在的空目标目录，并在目录重命名失败时清理本次空预留。[错板](wrong-board.json) · [错层](wrong-layer.json) · [聚焦测试](pytest.txt)

下方命令复查活动基线七块已公开保存板的归档，同一清单哈希写在脚本内。报告的 PASS 仅表示已声明铜盘和钻孔与保存板一致，实际铜距、开短路和装配仍按各自工程规则验收。

```bash
source scripts/env.sh
PYTHONPATH="$PWD" python artifacts/optimization/diagnostics/20261210-offline-cam-completion/replay-frozen.py <活动基线轮次目录> <新的输出根目录>
```

七个活动基线制造包均完成独立铜盘、钻孔对账，共补齐 1,532 个内层位置。每板只改变两张内层 Gerber，其余 11 份制板文件加保存板及有效规格逐字节不变。逐板保留内层边距、钻孔数量和新旧文件哈希。[七板实际结果](seven-exposed.json)
