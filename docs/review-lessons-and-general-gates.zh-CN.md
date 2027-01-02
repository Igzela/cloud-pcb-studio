# 深度硬件评审经验沉淀与通用预审门禁（UP-001 ~ UP-007）

本文档记录从独立高级硬件/PCB/原理图深度评审中提炼出的 **7 项 100% 与具体项目无关（board-agnostic）** 的上游通用能力与验证门禁。所有模块均只依赖元件角色（role）、引脚电气类型（electrical_type）、几何关系、器件属性（attrs）和网络拓扑连接，**不包含任何具体项目的位号、网络名或人工坐标**。

> [!IMPORTANT]
> 仅靠几何 Gerber DRC/LVS、PNG 分辨率检查和“零文字时的 0 mm² 丝印重叠检查”，无法拦住占位 `.kicad_sch`、双电源倒灌、LED 极性反接、经典 LDO 配纯 MLCC 振荡、未填充内电层掉反焊盘和严重欠孔等问题。下列 7 个模块旨在将这类缺陷前移到自动化流水线中直接阻断。

---

## 模块总览

| ID | 模块路径 | 对应测试 | 核心通用能力 |
| --- | --- | --- | --- |
| **UP-001** | `cloud_pcb/layout_route/kicad_sch_export.py` | `tests/test_kicad_sch_export.py` | 生成含真实多引脚 `lib_symbols`、连线桩、`no_connect` 与网络标签的 KiCad 8（`20231120`）`.kicad_sch` |
| **UP-002** | `cloud_pcb/layout_route/silkscreen_text.py` | `tests/test_silkscreen_text.py` | 内置纯 Python 矢量笔画字体，输出 KiCad `FpLine`/`GrLine` 与 `gerbonara` RS-274X 丝印图元，并基于 Shapely 实现零阻焊开窗重叠避让放置 |
| **UP-003** | `cloud_pcb/verify_gate/schematic_audit.py` | `tests/test_schematic_audit.py` | 解析 `.kicad_sch` S 表达式拒绝无引脚占位盒、悬空标签与网表不一致；解析 SVG（同时支持 `<text>` 与 matplotlib/schemdraw 路径化 `<g id="text_*">` 及 `<use>` 引用）检测文字重叠、边框穿插与 viewBox 裁切 |
| **UP-004** | `cloud_pcb/verify_gate/silkscreen_audit.py` | `tests/test_silkscreen_text.py` | 解析 `F_SilkS.gbr` / `B_SilkS.gbr` 分离闭合四边外框与非矩形笔画文字，拒绝“只有框没有字”的空洞 0 mm² 通过，并校验元件区域笔画簇、极性标识、线宽与阻焊重叠面积 |
| **UP-005** | `cloud_pcb/verify_gate/circuit_erc.py` | `tests/test_circuit_erc.py` | 基于角色/属性的抽象网表 ERC：双电源倒灌、非防呆电源反接、感性负载续流二极管、MOSFET 栅极下拉/上拉、IC 电源去耦、开漏总线/I2C 上拉与上升时间、LDO 压差与输出电容 ESR 稳定性、晶振负载电容、LED 电流区间、TVS 截止电压裕量、裸缓冲电容与 BOM/封装引脚一致性 |
| **UP-006** | `cloud_pcb/verify_gate/pdn_plane_audit.py` | `tests/test_pdn_plane_audit.py` | 检查 `.kicad_pcb` 内电层 `filled_polygon` 是否已填充与反焊盘挖空完整性、平面缝合过孔数量与 SMD 焊盘到最近平面连接点的欧氏/曼哈顿距离、高电流走线线宽（IPC-2221）、内层 THT 热焊盘、安装孔禁布半径与模拟/电源平行耦合间距 |
| **UP-007** | `cloud_pcb/verify_gate/cpl_orientation_audit.py` | `tests/test_cpl_orientation_audit.py` | 交叉校验极性器件（`led` / `diode` / `polarized_cap` / `ic`）Pad-1 语义、JLCPCB CPL 坐标与贴片旋转偏置、丝印阴极/1 脚标识，并导出核对叠加 SVG |

---

## 各模块接口与使用方式

### 1. UP-001：`cloud_pcb/layout_route/kicad_sch_export.py`

- **背景教训**：以往回退方案用无引脚矩形框与纯文本充当 `.kicad_sch`，导致无法运行 Eeschema ERC 或网表回传。
- **关键 API**：
  - `SchPin(number, name="", electrical_type="passive", side=None, length_mm=2.54, graphic_style="line", net=None, no_connect=False)`
  - `SchComponent(refdes, value, pins, footprint="", lib_id=None, block="General", lcsc="", description="", ...)`
  - `SchNet(name, nodes, is_power=False, label_kind=None)`
  - `export_kicad_schematic(components, nets=None, out_path=..., *, title=..., rev=..., project_name=..., paper=None, label_kind="global", stub_length_mm=5.08, grid_mm=2.54) -> SchExportResult`
- **设计要点**：
  - 按封装与引脚签名自动生成独立 `(lib_symbols ...)`，每个引脚均包含编号、名称、电气类型、方向与长度（严格区分 KiCad `lib_symbols` 的 Y 向上与图纸 Y 向下坐标变换）。
  - 自动按 `block` 分区排布并依据标签文字长度预留栅格间距，自动选择 `A4`~`A0` 图纸。
  - 每个已连接引脚引出正交 `(wire ...)` 桩并挂载匹配的 `(global_label ...)` 或 `(label ...)`；未连接引脚放置 `(no_connect ...)`。
  - 生成确定性 `uuid5` UUID、`(sheet_instances ...)` 与 `(symbol_instances ...)`。

### 2. UP-002：`cloud_pcb/layout_route/silkscreen_text.py`

- **背景教训**：Gerber 导出若丢弃 `FpText`，板面将只剩白框与圆点，接口反接风险极高。
- **关键 API**：
  - `render_text_segments(text, x, y, *, height_mm=1.0, stroke_width_mm=0.15, rotation_deg=0.0, layer="F.SilkS", mirror_x=False, y_down=True) -> list[StrokeSegment]`
  - `build_polarity_bar_segments(...)` / `build_pin1_dot_segments(...)` / `build_plus_marker_segments(...)`
  - `segments_to_kicad_fp_lines(...)` / `segments_to_kicad_gr_lines(...)`（及对应 `*_sexprs`）
  - `segments_to_gerber_objects(...)` / `write_silkscreen_gerber(segments, out_path, *, base_gerber=None, flip_y_height_mm=None)`
  - `place_label_avoiding_keepouts(text, anchor_bbox, *, mask_keepout=None, board_bounds=None, occupied_boxes=None, ...) -> PlacedText | None`
  - `place_component_silkscreen(components, *, mask_keepout_front=None, mask_keepout_back=None, board_bounds=None, ...) -> SilkscreenPlan`
- **设计要点**：
  - 内置 `4×6` 归一化矢量笔画字库，覆盖大写 `A-Z`、小写 `a-z`、数字 `0-9` 及 `+ - . _ / : ( )` 等常用符号。
  - 背面丝印（`B.SilkS`）支持 `mirror_x=True` 镜像绘制。
  - 通过 Shapely 缓冲多边形严格检验候选偏移、旋转角与回退字高（≥`0.80 mm`），确保与阻焊开窗重叠面积为 **`0.0 mm²`**。

### 3. UP-003：`cloud_pcb/verify_gate/schematic_audit.py`

- **背景教训**：
  1. `.kicad_sch` 必须验证真实引脚与电气连接，不能只看文件存在或文本计数。
  2. matplotlib/schemdraw 导出的 SVG 将文字转换为 `<g id="text_*">` + `<use>` 路径引用（`<text>` 数为 0），传统 XML `<text>` 碰撞检测会漏检所有文字重叠。
- **关键 API**：
  - `audit_kicad_schematic(sch_path, netlist=None, *, bom_refdes=None, cpl_refdes=None, min_pins_for_component=2) -> dict`
  - `audit_svg_overlaps(svg_path, *, viewbox_margin_px=0.0, text_overlap_tol_px=0.5, border_overlap_tol_px=0.5, expected_refdes=None) -> dict`
- **检查项**：
  - 拒绝 0 引脚 `lib_symbols` 与占位元件、悬空标签（未连接到任何引脚）、未标 `no_connect` 的悬空引脚、重复位号，并比对原理图与 PCB 网表的位号、引脚数与网络成员等价性。
  - 解析 SVG 变换矩阵栈（`matrix`/`translate`/`scale`/`rotate`/`skew`）与 `<defs>` 路径引用，检测文字互叠、文字穿越边框（`<rect>` 与闭合正交 `<path>`）及超出 `viewBox` 裁切。

### 4. UP-004：`cloud_pcb/verify_gate/silkscreen_audit.py`

- **背景教训**：空丝印或只有器件框线的丝印与阻焊开窗重叠面积天然为 `0.0 mm²`，造成“空洞通过”。
- **关键 API**：
  - `audit_gerber_silkscreen(gerber_dir, expected_refs=None, mask_file=None, *, back_silk_file=None, back_mask_file=None, polarized_regions=None, connector_regions=None, min_stroke_width_mm=0.12, max_mask_overlap_mm2=0.0) -> dict`
- **检查项**：
  - 用图连通分量算法分离闭合 4 顶点 4 边轴对齐矩形（外框/占位框）与非矩形文字/笔画图元。
  - 支持按元件名单校验整体笔画密度，或按元件坐标区域映射校验邻近文字簇、极性标识与连接器标签。
  - 按 Gerber `LPD`/`LPC` 极性构造 Shapely 并/差集，强制检查最小线宽与 `0.0 mm²` 阻焊开窗重叠。

### 5. UP-005：`cloud_pcb/verify_gate/circuit_erc.py`

- **背景教训**：几何 DRC/LVS 无法发现拓扑安全缺陷与器件选型边界失效。
- **关键 API**：
  - 单项检查：`check_dual_supply_backfeed`、`check_inductive_flyback`、`check_gate_pulldown`、`check_ic_decoupling`、`check_open_drain_pullups`、`check_ldo_esr_and_dropout`、`check_crystal_load_caps`、`check_led_drive_current`、`check_tvs_standoff`、`check_bare_snubber_cap`、`check_bom_footprint_consistency`
  - 汇总入口：`run_circuit_erc(design, *, ground_nets=None, footprint_pad_counts=None, vendor_catalog=None) -> dict`
- **无项目耦合策略**：全部依赖 `role`/`category`、`electrical_type` 与 `attrs`（如 `min_esr_ohm`、`dropout_v`、`vin_min_v`、`vout_v`、`cout_esr_ohm`、`cap_type`、`cl_pf`、`vf_min_v`/`vf_max_v`、`vrwm_v`、`keyed`、`pad_count`、`resistance_ohm`），不写死任何位号或网络名。

### 6. UP-006：`cloud_pcb/verify_gate/pdn_plane_audit.py`

- **背景教训**：Gerber 内电层看似正常，但 `.kicad_pcb` 保存后可能丢失 `filled_polygon`（或丢弃内孔反焊盘造成整层短路）；同时稀疏过孔会让去耦电容和大电流源极远离参考平面。
- **关键 API**：
  - `ipc2221_min_width_mm(current_a, *, copper_oz=1.0, delta_t_c=10.0, internal=False) -> float`
  - `audit_pdn_and_planes(pcb_path, *, max_pad_via_dist_mm=5.0, warn_pad_via_dist_mm=2.5, net_currents_a=None, mounting_hole_min_keepout_radius_mm=3.0, analog_nets=None, power_or_clock_nets=None, min_analog_power_clearance_mm=0.40) -> dict`
- **检查项**：直接读取原始 S 表达式验证内层 `filled_polygon` 非空且异网过孔/PTH 中心不落入实铜区；自动从内层 zone 推导平面网络并计算每个同网 SMD 焊盘到最近缝合过孔/PTH 的欧氏与曼哈顿距离；校验额定电流线宽、内层 THT 热焊盘、安装孔禁布半径与模拟-电源/时钟同层平行间距。

### 7. UP-007：`cloud_pcb/verify_gate/cpl_orientation_audit.py`

- **背景教训**：不同厂商盘带 0° 基准与 KiCad 封装 0° 常差 90°/180°/270°，而反向定义 Pad-1 极性（例如把 LED Pad-1 接到阳极且 CPL 保持 0°）会导致整批贴片全部贴反。
- **关键 API**：
  - `DEFAULT_POLARITY_CONVENTIONS`（`led`/`diode` 阴极优先，`polarized_cap` 阳极优先，`ic` 1 脚标识）
  - `apply_cpl_rotation_offsets(cpl_rows, component_meta, rotation_offsets) -> list[dict]`
  - `audit_cpl_orientation(cpl_rows, footprints, *, component_meta=None, rotation_offsets=None, require_silk_markers=True, silk_segments=None) -> dict`
  - `render_orientation_overlay_svg(footprints, cpl_rows, out_path, *, findings=None) -> Path`
- **检查项**：阻断未补偿的反向 Pad-1 极性、贴片旋转角偏置不匹配、CPL 中心坐标偏差以及缺失阴极/Pin-1 丝印标识；对缺少偏置表项的极性/多引脚器件显式标记 `MEDIUM / CPL_OFFSET_UNVERIFIED` 而非静默通过。

---

## 后续新 PCB 项目接入建议

1. **原理图生成阶段**：使用 `kicad_sch_export.export_kicad_schematic()` 由权威网表直接导出真实 `.kicad_sch`，并在保存后立刻调用 `audit_kicad_schematic()` 与 `audit_svg_overlaps()`。
2. **电路设计评审阶段**：在导出网表与属性 JSON 后运行 `run_circuit_erc()`，确保 `CRITICAL` 与 `HIGH` 清零再进入布局布线。
3. **丝印与制造输出阶段**：用 `silkscreen_text.place_component_silkscreen()` 与 `write_silkscreen_gerber()` 输出清晰可读且零阻焊重叠的丝印层，再经 `audit_gerber_silkscreen()`、`audit_pdn_and_planes()` 与 `audit_cpl_orientation()` 复核，并人工查看 `render_orientation_overlay_svg()` 及板厂贴片预览后方可下单。
4. **守住通用性原则**：未来任何项目新增规则，一律通过 `role` / `attrs` / 几何语义 / 厂商参数表扩展，严禁在 `cloud_pcb/` 中硬编码项目位号、网络名或坐标。
5. **槽孔渲染兼容性**：`cloud_pcb/verify_gate/visual_inspect.py` 已兼容 Excellon 路由椭圆槽孔（`gerbonara.graphic_objects.Line`，与常规圆孔 `Flash` 并存），避免连接器屏蔽脚槽孔导致合成 PNG 渲染崩溃（回归测试见 `tests/test_visual_inspect_slots.py`）。
