# KiCad 偏心焊盘的孔与铜盘坐标审查

非零偏移焊盘当前不能进入开发板的端到端制板或布线验收。PR #36 的独立钻孔核对已正确采用 KiCad 钻孔锚点。求解、铺铜、Gerber、LVS 和浏览器仍各自使用旧投影。七个已公开回归板冻结输入共 1974 个 pad，其中 0 个带非零偏移，既有七板成绩无法覆盖这个分歧。[公开输入统计](exposed-offset-counts.json)

## 原生对照

已开放 Case 5 的两处 USB1 槽中心保持在板坐标 `(49.20, 3.65)` 和 `(49.20, 15.35)`。保存的 `pad (at ...)` 是钻孔锚点。KiCad 9.0.2 把 `(drill ... (offset 0 0.10))` 按绝对焊盘朝向旋转后加到铜盘中心，得到 `x = 49.10`。两个原生槽的刀心端点仍为 `x = 48.45 / 49.95`，实际 Gerber 铜盘同步移到 `x = 49.10`。错误对照还改了 `pad (at ...)`，将孔移动到 `x = 49.10`，刀心端点变成 `48.35 / 49.85`。原生 Excellon 的 Y 用 `-Y`，项目 Excellon 的 Y 用 `H−Y`，两者必须分别配准后核对。[Case 5 原生 CAM 回执](../20261205-case5-usb-alternatives/native-alternatives.json)

合成夹具给正反两面各放一个 37° 相对角的偏心槽。PR #36 锚点和原生 `pcbnew` 一致。以正面槽为例，原生孔坐标为 `(4.715590, 5.439216)`，铜盘中心为 `(4.714744, 5.147670)`。旧摆位、Gerber 和浏览器把两组坐标对调，DSN 保持位于孔锚点的铜。PR #36 审计检出两个缺失的槽及两个错位的多余槽。另一个轴对齐夹具只移动 GND 铜盘 0.25 mm，导致与邻近 OTHER 信号盘相焊。原生 DRC 实报 `shorting_items`。两条代码 LVS 均返回零短路，开发分支的 plated-land 审计还通过了错误的自制铜图。轴对齐夹具通过自制内层 GND 闪绘覆盖了四层核对。旋转夹具的 PR #36 旧 exporter 针对非地 PTH 焊盘未发射独立内层闪绘，开发分支的四层铜盘核对据此失败；这不提供任何偏移铜正确性的证明。[合成复查结果](replay.json)

## 代码路径差异

| 路径 | 当前几何与影响 |
| --- | --- |
| 原生输入摘取 | `scripts/seal_holdout.py` 的混合组件直接保留源 pad-at 和 `drill.offset`，记入 `drill_offset_mm`。全 NPTH 组件走另一条路径，只取孔锚点，拒绝长槽。混合组件会归一化背面层名，源码没有同处还原背面镜像的步骤。边缘接口估算使用未旋转铜盘包围盒。 |
| 规格、摆位与出板 | `semantics.local_pad_polygon` 把输入坐标当铜中心，`two_side_packing._local_hole` 把输入同一坐标再加偏移当孔中心。现有 `test_rotated_offset_hole_guard_conflicts_in_both_orders` 明确依赖此旧语义。发射器 `run_blind._build_blind_kicad_board` 原样写入两者，背面反转局部 X、偏移 X 与相对角度，KiCad 将同一数据解释为孔锚点与铜偏移。固定接口铜边距预检也仍取输入锚点为铜中心。 |
| PR #36 钻孔 | `geometry.drill_centerline` 在保存板上以 pad-at 为孔锚点。`geometry.drill_geometry` 在同一提交下刻意保留旧偏孔投影，仍供布局、覆铜和铜净空路径调用。 |
| Gerber、阻焊、钻孔 | `run_blind._export_blind_gerbers` 的 `_pad_artwork`（普通闪绘和非正交区域两条分支）以锚点为铜、阻焊中心，`_drill_object` 却把偏移加至钻孔。上一版独立铜盘核对器也以锚点重建铜形，因而可与错误自制 CAM 互相印证。PR #37 修正了独立铜盘核对器。PR #36 的钻孔核验可以阻止错误的自制钻孔通过，但无法单独证明铜图。 |
| LVS、覆铜及电气测量 | `gerber_drc._check_kicad_drc_and_lvs` 独立手算 pad-at 铜形，`audit_general_board` 则调用同样遗漏偏移的 `_pad_world_polygon_kicad`。覆铜、直接修复和端点测量分别复用旧铜形或旧孔形。异网看错铜包络可产生漏报，镀通层连接还必须用实际孔与重叠铜区域证明。 |
| FastRoute 与 Freerouting DSN | 两条路径经过 `dsn_ses_bridge.board_to_dsn`，pin 和对称 padstack 的中心目前均为 pad-at。精确多边形已补偿形状与角度，尚未加铜平移。NPTH keepout `_npth_keepout_lines` 加上了旧孔偏移。DSN 的坐标系是微米，Y 反号，SES 回读线路使用其绝对坐标。 |
| 预览 | `assembly_scene` 调用旧 `drill_geometry` 和旧铜形，浏览器直接绘制收到的孔与铜多边形。页面能加载或旋转无法证明与 KiCad 一致。 |
| 外部匿名输入 | `gemini_reference.PAD_FIELDS` 列了未由该规格生产的 `drill_offset_x_mm`、`drill_offset_y_mm`，会遗漏当前 `drill_offset_mm` 和完整的槽高、槽型。此次没有执行外部实验。 |

## 最小相容处理

1. 先在开发板入口识别非零偏移并以明确诊断阻断制板/布线验收。保持已发布普通焊盘行为。对保存的真实 KiCad 板，钻孔核对可继续按原生孔锚点工作，端到端包的铜区、LVS 证据保持未验收。
2. 以 KiCad pad-at 为保存模型的孔锚点，几何层统一暴露钻孔锚点、孔中心线、铜盘中心和铜多边形。令 `R(a)` 为 KiCad Y 向下旋转，`A` 为绝对焊盘角，`F` 为封装角。保存板的孔为 `D = fp + R(F)·pad_at`，铜盘中心为 `C = D + R(A)·offset`。保存板背面坐标已经镜像，读取时无需再镜像。
3. 对确认来自 KiCad 的旧提取输入，将已有 pad-at 和偏移原样解释为原生语义。若旧手写输入明确约定 `p` 是铜中心且 `o` 从铜指向孔，转成 `pad_at = p + R(a)·o`、`offset = -o`，其中 `a` 是相对封装的 pad 角。若域坐标为正面局部定义，写背面时一次性镜像 X、偏移 X 和相对角。无来源的同名非零字段不能自动判别，应要求显式的输入语义或迁移来源。禁止根据项目名或 pad 编号推断。
4. 将 Gerber 和两种 LVS 消费端迁移到真实铜和真实孔。验证盘环时比较实际孔形到实际铜边界，并要求实际孔全覆盖。独立 land 检查须用保存板坐标解释且验证能识别来自旧 exporter 的错位铜。DSN 中分开钻孔锚点/布线落点与偏移铜 padstack，计入唯一 padstack 身份；对无法表达偏心保守形状或落点不在铜中的情况保持不支持。浏览器模型直接消费相同的孔与铜投影。
5. 使用合成旋转槽、圆孔、正反面、纯 NPTH、零偏移和近邻异网负例对照真实 KiCad Excellon/Gerber/DRC。验收应再覆盖独立核对能抓出铜错孔正、铜正孔错和同步错位的自制 CAM。加入 DSN/SES 实际回读及四层 Gerber 对照以后，再按变更范围执行已公开完整回归。

本审查未修改受跟踪文件，也未访问密封参考。保存板、钻核对、LVS 与 DSN 重放使用 PR #36 在 `010d50e` 的版本。铜图核对器来自开发分支 `aa9da6e`，两者源码按 Git 提交固定。`replay.py` 接收根仓库路径和 Case5 原生对照目录。在 PR #36 工作树下加载环境后运行：

```bash
source scripts/env.sh
repo=/workspace/cloud-pcb-studio
diag="$repo/.run/pad-offset-semantics"
expose=$(cat "$repo/.run/case5-usb-land-replay/asymmetric-scratch.txt")
PYTHONPATH="$PWD" nice -n19 "$repo/.venv/bin/python" "$diag/replay.py" "$repo" "$expose"
```
