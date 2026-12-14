# Case 5 USB1 连接器供应商与装配核查

**设计系列确认，实际采购料号与装配适用性仍为 UNKNOWN。** OLIMEX Rev.E 原理图将 USB1 标为 `USB1065`，使用 `OLIMEX_Connectors-FP:USB3_A_MALE`。KiCad 原生 BOM 导出取到同样的字段，器件未填写数据表，公开修订目录中未发现独立的采购 BOM。GCT 的带塑料定位柱标准订货号是 `USB1065-30-A`，原厂还列出无塑料定位柱的特规询价号 `SP-120803-001`。GCT 的停产通知以 `USB1065-30-A` 为对象，落款 2017-11-08，发布时没有官方替代。需要采购单、原包装标签或实物确认本板实际使用的版本。[OLIMEX Rev.E](https://github.com/OLIMEX/USB-GIGABIT/blob/e30a671f84527391f9f351bd8a0563ab36cceb6f/HARDWARE/USB-GIGABIT-Rev.E/USB-GIGABIT_Rev_E.kicad_sch#L7381-L7395) · [GCT 产品页](https://gct.co/connector/usb1065) · [GCT 图纸 Rev.E](https://www.farnell.com/datasheets/1793012.pdf#page=1) · [GCT 停产通知](https://gct.co/files/obsolete/gct%20usb1065%20x%20eoln%2020160927.pdf)

| 尺寸，mm | GCT 推荐板图 | Case 5 原板 | 固定姿态铜盘样板 |
| --- | ---: | ---: | ---: |
| 两个壳脚长圆铜盘，短轴 × 长轴 | 1.60 × 4.00 | 1.60 × 4.00 | 1.60 × 3.56 |
| 两个壳脚长槽，短轴 × 长轴 | 1.00 × 2.50 | 1.00 × 2.50 | 1.00 × 2.50 |
| 壳脚槽间距 | 11.70 | 11.70 | 11.70 |
| 槽与定位孔中心线至板边 | 2.65 | 2.30 | 2.30 |
| 两定位孔直径／间距 | Ø1.00／4.50 | Ø1.00／4.50 | Ø1.00／4.50 |
| 9 个信号盘宽 × 长／中心距 | 0.70 × 1.80／1.00 | 0.50 × 1.80／1.00 | 0.50 × 1.80／1.00 |
| 信号盘中心线至槽中心线 | 2.50 | 2.50 | 2.50 |
| 壳脚铜盘至标称板边，按尺寸计算 | 0.65 | 0.30 | 0.52 |
| 全层实际 Gerber 最小铜边距 | — | 0.30 | 0.50 |

KiCad 9.0.2 重读两份哈希固定的已开放 Case5 保存板。USB1 姿态均为 `(51.85, 9.50, −90°)`，最近的板边在 `x = 51.50`。壳脚槽中心均为 `(49.20, 3.65)` 和 `(49.20, 15.35)`。NPTH 文件的两颗 Ø1.00 定位孔落在 `(49.20, 7.25)` 和 `(49.20, 11.75)`，两份板的镀孔和非镀孔文件均逐字节一致。厂家的 4.00 mm 原始铜盘与当前板边会给出 0.30 mm。铜盘缩短 0.44 mm 后每处孤立铜盘损失 0.704 mm²，目标槽的最小铜环仍为 0.30 mm。表中 0.52 mm 仅对应目标铜盘到标称板边，全层的最小值由独立 Gerber 审计给出。两处几何变化之外，原设计的 9 个信号盘就比 GCT 推荐值窄 0.20 mm。[原生读板结果](read-exposed.json) · [独立制板复核](../20261205-case5-usb-land/native-plot-replay.json)

GCT 图纸给出的金属壳名义包络为长 18.80、宽 12.00、高 4.50 mm。图上 14.80 mm 是壳体前部台阶至端部的标注，插入主机接口的有效行程仍需配合件和装配基准。OLIMEX 链出的盒体目录含两片 STL 和说明 PDF，说明页未给量产壳体公差、装配基准或验收间隙。0.35 mm 基准差可沿板边或连接器姿态两个方向做对照。调整板边需要验证基板与壳体台阶的干涉，移动连接器需要验证插入深度及壳体开口。3.56 mm 铜盘保留当前几何基准，需要供应商或装配工艺确认外壳焊脚的焊接、保持力和制造容差，信号盘也需单独复核。[GCT 图纸](https://www.farnell.com/datasheets/1793012.pdf#page=1) · [OLIMEX 盒体设计文件](https://github.com/OLIMEX/USB-GIGABIT/tree/e30a671f84527391f9f351bd8a0563ab36cceb6f/HARDWARE/BOXED-3D-design)

Würth `692112030100` 是另一个可筛选的带定位柱选项。其原厂图仍推荐 1.60 × 4.00 mm 壳脚铜盘、1.00 × 2.50 mm 长槽、2.65 mm 板边基准与 0.70 × 1.80 mm 信号盘。它要求 Ø1.10 mm 定位孔，信号盘中心线到槽线为 2.45 mm，分别与现有板相差 0.10 mm 和 0.05 mm。板厚推荐值 1.60 mm 与保存板设置一致。该型号需要独立的封装、公差和插接审计。GCT 与 Würth 的尺寸提出的是各自零件的标称几何，板厂须另外确认镀槽、孔环、边缘成形和尺寸公差。[Würth 原厂图 002.000，页 1](https://www.we-online.com/components/products/datasheet/692112030100.pdf#page=1)

从项目根目录复跑保存板尺寸：

```bash
source scripts/env.sh
nice -n19 /usr/bin/python3 artifacts/optimization/diagnostics/20261205-case5-usb-mechanical/read-exposed.py
```

来源、哈希和状态见 [evidence.json](evidence.json)。
