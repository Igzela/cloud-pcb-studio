# BOM 采购清单、打样下单与实物联调指南（Rev 2.1 精修定稿版）

> **项目**：基于 STM32 的盆栽自动浇水系统设计（长春理工大学本科毕业设计，指导教师：刘颖 副教授）  
> **硬件版本**：`Rev 2.1`（`85.0 × 60.0 mm` 四层 `JLC04161H-7628` ENIG，**44 纯贴片 + 1 混装 `J_USB` + 31 手焊直插 = 76 个电气器件**，4 个 M3 安装孔；45° 倒角布线 `acute=0`、76/76 顶层丝印、底层 9/9 无孔净空说明）  
> **关联文件**：`artifacts/hardware/bom_smt_jlcpcb.csv`（45 行贴片/混装）、`bom_tht_hand_solder.csv`（31 行手焊插件）、`cpl_jlcpcb.csv`（44 行纯贴片坐标）、`tht_assembly_audit.json`、`v2_1_gate_audit.json`  
> **汇率口径**：`1 USD = 7.20 CNY`

---

## 一、预算总览与合规核查

| 科目 | 估算金额 (¥) | 论证书上限 (¥) | 裕度 (¥) | 结论 |
| :--- | :---: | :---: | :---: | :---: |
| 板载元器件（1 套 / 76 颗） | **29.23** ($4.06) | — | — | 含 44 SMD + 1 混装 + 31 THT |
| 外接模块与耗材（10 项） | **115.00** | — | — | 传感器/水泵/OLED/调试器 |
| 材料费合计（1 板 / 2 板含备件） | **144.23 / 173.46** | 500.00 | **326.54** | 合规 |
| 4 层 PCB 打样（5 片 ENIG 含运费） | **108.00** | 200.00 | **92.00** | 合规（≤100×100 mm 特惠档） |
| 购书资料费 + 论文打印费（预留） | 200.00 + 100.00 | 300.00 | 0.00 | 合规 |
| **项目预计总支出（按 2 板备件）** | **581.46** | **1000.00** | **418.54** | **大幅低于上限** |

---

## 二、板载完整 BOM 清单（38 行 / 76 个电气器件）

| 序号 | 位号 | 数量 | 标称值 | 封装 | 立创编号 | 库类型 | 单价 (¥) | 小计 (¥) | 用途说明 |
| :---: | :--- | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| 1 | U1 | 1 | STM32F103C8T6 | LQFP-48 | C8734 | Preferred | 10.987 | 10.987 | MCU (72MHz, 64KB Flash, 20KB SRAM) |
| 2 | U2 | 1 | BCT2014EJR33-TR | SOT-89-3 | C2887831 | Extended | 0.831 | 0.831 | 3.3V CMOS LDO (300mA, 15V, Low-Drop) |
| 3 | D_CLAMP | 1 | BAT54S | SOT-23 | C7420333 | Preferred | 0.099 | 0.099 | Dual Series Schottky Clamp (30V) |
| 4 | FB1 | 1 | BLM18PG121SN1D | 0603 | C14709 | Basic | 0.106 | 0.106 | Ferrite Bead (120R@100MHz, 2A) |
| 5 | R_SNUB | 1 | 10R | 0805 | C17415 | Basic | 0.029 | 0.029 | Snubber Damping Resistor (1%, 125mW) |
| 6 | R_GATE | 1 | 100R | 0603 | C22775 | Basic | 0.019 | 0.019 | MOSFET Gate Drive Resistor (1%) |
| 7 | R_LED_PWR, R_LED_AUTO | 2 | 220R | 0603 | C22962 | Basic | 0.025 | 0.050 | Green LED Resistor (1%) |
| 8 | R_LED_RUN | 1 | 330R | 0603 | C23138 | Basic | 0.016 | 0.016 | PC13 Heartbeat LED Resistor (1%) |
| 9 | R_ADC, R_LED_DRY, R_LED_PUMP, R_BZ_G | 4 | 1k | 0603 | C21190 | Basic | 0.014 | 0.058 | Resistor 1k (1%) |
| 10 | R_SCL, R_SDA | 2 | 4.7k | 0603 | C23162 | Basic | 0.020 | 0.040 | I2C Pull-Up Resistor (1%) |
| 11 | R_CC1, R_CC2 | 2 | 5.1k | 0603 | C23186 | Basic | 0.011 | 0.022 | USB-C CC Rd Pull-Down (1%) |
| 12 | R_RST, R_GPD, R_BZ_PD, R_BOOT0, R_BOOT1, R_KEY_SET, R_KEY_UP, R_KEY_DOWN, R_KEY_MANUAL | 9 | 10k | 0603 | C25804 | Basic | 0.037 | 0.337 | Resistor 10k (1%) |
| 13 | R_SOIL_PU | 1 | 1M | 0603 | C22935 | Basic | 0.014 | 0.014 | Soil Probe Open-Detect Pull-Up (1%) |
| 14 | C_HSE1, C_HSE2 | 2 | 33pF | 0603 | C1663 | Basic | 0.063 | 0.127 | Crystal Load Capacitor (50V C0G) |
| 15 | C_SNUB | 1 | 10nF | 0603 | C57112 | Basic | 0.073 | 0.073 | RC Snubber Capacitor (50V X7R) |
| 16 | C_BULK_HF, C_IN_HF, C_OUT_HF, C_VDDA_HF, C_RST, C_ADC, C_VDD1, C_VDD2, C_VDD3, C_KEY_SET, C_KEY_UP, C_KEY_DOWN, C_KEY_MANUAL | 13 | 100nF | 0603 | C14663 | Basic | 0.102 | 1.320 | Ceramic Cap 100nF (50V X7R) |
| 17 | C_VDDA | 1 | 1uF | 0603 | C15849 | Basic | 0.109 | 0.109 | Ceramic Cap 1uF (50V X5R) |
| 18 | J_USB | 1 | TYPE-C-31-M-12 | USB_C_Receptacle_HRO_TYPE-C-31-M-12 | C165948 | Extended | 0.702 | 0.702 | USB-C 5V Receptacle (16P, MIXED) |
| 19 | Q1 | 1 | IRLZ44N | TO-220-3_Vertical_P2.54mm | EXT/MKT | Market/THT | 2.520 | 2.520 | N-MOSFET Logic-Level TO-220 (55V/47A) |
| 20 | Q2 | 1 | S8050 | TO-92-3_Inline_Wide_P2.54mm | EXT/MKT | Market/THT | 0.180 | 0.180 | NPN BJT TO-92 Buzzer Switch (25V/500mA) |
| 21 | D_FLY, D_OR_USB, D_OR_AUX | 3 | 1N5822 | D_DO-27_P10.16mm_Horizontal | EXT/MKT | Market/THT | 0.576 | 1.728 | Schottky Diode DO-27 Axial (40V/3A) |
| 22 | D_BZ | 1 | 1N5819 | D_DO-41_P10.16mm_Horizontal | EXT/MKT | Market/THT | 0.216 | 0.216 | Schottky Diode DO-41 Axial (40V/1A) |
| 23 | D_TVS | 1 | P6KE6.8A | D_DO-15_P10.16mm_Horizontal | EXT/MKT | Market/THT | 0.576 | 0.576 | Unidirectional TVS DO-15 Axial (600W) |
| 24 | F1, F2 | 2 | RXEF150 | PPTC_Radial_P5.08mm_RXEF150 | EXT/MKT | Market/THT | 0.864 | 1.728 | Radial PPTC Resettable Fuse (1.5A Hold) |
| 25 | C_BULK1, C_BULK2 | 2 | 47uF/16V | CP_Radial_D5.0mm_P2.50mm | EXT/MKT | Market/THT | 0.288 | 0.576 | Electrolytic Cap 47uF/16V (5x11mm) |
| 26 | C_IN, C_OUT | 2 | 22uF/16V | CP_Radial_D5.0mm_P2.50mm | EXT/MKT | Market/THT | 0.216 | 0.432 | Electrolytic Cap 22uF/16V (5x11mm) |
| 27 | Y1 | 1 | 8MHz | Crystal_HC49-U_Vertical_P4.88mm | EXT/MKT | Market/THT | 0.720 | 0.720 | 8 MHz HC-49S THT Crystal (20pF) |
| 28 | SW_RST, SW_SET, SW_UP, SW_DOWN, SW_MANUAL | 5 | SW_PUSH_6x6x5 | SW_PUSH_6mm_THT_P6.50x4.50mm | EXT/MKT | Market/THT | 0.216 | 1.080 | THT Tactile Switch 6x6x5mm 4-Pin |
| 29 | LED_PWR, LED_RUN, LED_AUTO | 3 | LED_GREEN_5mm | LED_D5.0mm_P2.54mm | EXT/MKT | Market/THT | 0.144 | 0.432 | 5mm Radial Green LED (InGaN) |
| 30 | LED_DRY | 1 | LED_RED_5mm | LED_D5.0mm_P2.54mm | EXT/MKT | Market/THT | 0.144 | 0.144 | 5mm Radial Red LED |
| 31 | LED_PUMP | 1 | LED_YELLOW_5mm | LED_D5.0mm_P2.54mm | EXT/MKT | Market/THT | 0.144 | 0.144 | 5mm Radial Yellow LED |
| 32 | BZ1 | 1 | TMB12A05 | Buzzer_12x9.5mm_P7.60mm | EXT/MKT | Market/THT | 1.584 | 1.584 | 5V Active Buzzer (THT 12x9.5mm) |
| 33 | J_PWR_5V | 1 | KF301-2P | TerminalBlock_KF301-2P_P5.08mm | EXT/MKT | Market/THT | 0.576 | 0.576 | 5V Aux Input Screw Terminal (KF301-2P) |
| 34 | J_PUMP | 1 | KF301-2P | TerminalBlock_KF301-2P_P5.08mm | EXT/MKT | Market/THT | 0.576 | 0.576 | 5V Pump Output Screw Terminal (KF301-2P) |
| 35 | J_SOIL | 1 | HDR_1x03_SOIL | PinHeader_1x03_P2.54mm | EXT/MKT | Market/THT | 0.216 | 0.216 | Soil Sensor Header (3P 2.54mm) |
| 36 | J_UART | 1 | HDR_1x03_UART | PinHeader_1x03_P2.54mm | EXT/MKT | Market/THT | 0.216 | 0.216 | UART Telemetry Header (3P 2.54mm) |
| 37 | J_OLED | 1 | SOCKET_1x04_OLED | PinSocket_1x04_P2.54mm | EXT/MKT | Market/THT | 0.360 | 0.360 | OLED I2C Female Socket (4P 2.54mm) |
| 38 | J_SWD | 1 | HDR_1x04_SWD | PinHeader_1x04_P2.54mm | EXT/MKT | Market/THT | 0.288 | 0.288 | SWD Debug Header (4P 2.54mm) |

**板载 1 套物料合计**：**$4.06（¥29.23）**；5 套器件小计：**¥146.16**。  
**库分类统计**：Basic **14** 行 + Preferred **2** 行（共 16 行经 CSV 核实）+ Extended **2** 行（`U2` `C2887831`、`J_USB` `C165948`）+ Market/THT **20** 行。  
**分流统计**：贴片 `SMD` **44** 颗（152 个 SMD 焊点，写入 `cpl_jlcpcb.csv`）+ 混装 `MIXED` **1** 颗（`J_USB`）+ 手焊直插 `THT` **31** 颗（`bom_tht_hand_solder.csv`）。

---

## 三、外接模块、耗材与调试工具采购清单（10 项）

| 序号 | 名称 | 规格要求 | 数量 | 估算单价 (¥) | 小计 (¥) |
| :---: | :--- | :--- | :---: | :---: | :---: |
| 1 | 0.96" OLED12864 Display Module (SSD1306, I2C, 4-pin) | 128x64, 3.3V, addr 0x3C, GND/VCC/SCL/SDA | 1 | 12.00 | 12.00 |
| 2 | Capacitive Soil Moisture Sensor v1.2 | 3.3V-5V analog out, corrosion-resistant | 1 | 10.00 | 10.00 |
| 3 | 5 V Micro Submersible Water Pump | DC 3-5V, ~0.4-0.5A nom, 1.0A stall | 1 | 10.00 | 10.00 |
| 4 | Food-grade Silicone Tubing (ID 5mm/OD 7mm) | 1.0 m length for pump outlet | 1 | 5.00 | 5.00 |
| 5 | 5 V / 2 A USB-C Power Adapter + Cable | USB-A to USB-C, 1 m, 5V/2A rated | 1 | 18.00 | 18.00 |
| 6 | DuPont Jumper Wire Kit & JST-XH 2.50mm Pigtails | 40-pin M-F/F-F + 2P XH-2.50 keyed leads | 1 | 10.00 | 10.00 |
| 7 | ST-Link V2 SWD Programmer (USB Stick) | 3.3V/SWDIO/SWCLK/GND programming tool | 1 | 16.00 | 16.00 |
| 8 | USB-TTL Serial Adapter (CH340G) | For 115200 bps CSV telemetry logging | 1 | 8.00 | 8.00 |
| 9 | Test Flower Pot, Potting Soil & Water Cup | Small desktop pot for dry/wet calibration & tests | 1 | 20.00 | 20.00 |
| 10 | Heat-Shrink Tubing & Zip Ties Pack | Waterproofing sensor/pump splices | 1 | 6.00 | 6.00 |

**外接模块与耗材小计**：**¥115.00**。

---

## 四、打样下单与焊接检查 Checklist

### 4.1 嘉立创 / PCB 下单核对
- [ ] 上传 `artifacts/hardware/stm32_watering_gerbers.zip`（11 个 `.gbr` + `PTH.drl` / `NPTH.drl`）
- [ ] 层数 **4 层**，尺寸 **85.0 × 60.0 mm**，板厚 **1.6 mm**，叠层 **`JLC04161H-7628`**，工艺锁定 **ENIG（沉金，¥108 / 5 片含运费）**
- [ ] 经济型 SMT 导入 `bom_smt_jlcpcb.csv` 与 **`cpl_jlcpcb.csv`（44 行纯 SMD）**；其余 **31 颗直插插件**与 `J_USB` 金属壳脚到手手焊
- [ ] 核对 4 个 M3 安装孔为 NPTH（3.2 mm，坐标 `(4.5,4.5)`、`(80.5,4.5)`、`(4.5,55.5)`、`(80.5,55.5)`）

### 4.2 焊接与冷态检查（通电前必做，核对极性与管脚）
- [ ] **SMD 核心贴片**：`U1`（`STM32F103C8T6`）、`U2`（`BCT2014EJR33-TR`）、`D_CLAMP`（`BAT54S`）、`FB1` 及 40 颗 0603/0805 阻容（确认 `R_BZ_G` 为 `1 kΩ`）
- [ ] **`J_USB`（`TYPE-C-31-M-12` `C165948`）**：12 脚贴片对齐，4 个椭圆形金属壳脚焊牢
- [ ] **功率管与三极管引脚方向（切勿装反）**：
  - `Q1`（`IRLZ44N`，TO-220-3 直插）：**`1=G (PUMP_GATE)`、`2=D (PUMP_NEG)`、`3=S (GND)`**
  - `Q2`（`S8050` NPN，TO-92-3 直插）：**`1=E (GND)`、`2=B (BZ_GATE)`、`3=C (BZ_NEG)`**
- [ ] **直插二极管与 TVS（Pad 1 方焊盘 = 阴极白杠）**：`D_OR_USB` / `D_OR_AUX` / `D_FLY`（`1N5822`）、`D_BZ`（`1N5819`）、`D_TVS`（`P6KE6.8A`）
- [ ] **直插铝电解电容（Pad 1 方焊盘 = 正极 `+`）**：`C_BULK1` / `C_BULK2`（`47 μF/16 V`）、`C_IN` / `C_OUT`（`22 μF/16 V`）
- [ ] **5 mm 直插 LED（Pad 1 方焊盘 = 阴极短脚）**：`LED_PWR` / `LED_RUN` / `LED_AUTO`（绿）、`LED_DRY`（红）、`LED_PUMP`（黄）
- [ ] **其余直插器件**：`F1` / `F2`（`RXEF150`）、`Y1`（HC-49S 8 MHz）、5 颗 6×6×5 mm 轻触按键、`BZ1`（`TMB12A05`）、`J_PWR_5V` / `J_PUMP`（`KF301-2P`）、`J_OLED`（1×4P 排母，`1=GND, 2=3V3, 3=SCL, 4=SDA`）、`J_SOIL` / `J_UART` / `J_SWD` 排针
- [ ] 万用表冷测：`5V_RAIL-GND`、`3V3-GND`、`3V3_A-GND`、`USB_VBUS-GND`、`AUX_5V-GND` 均无短路

---

## 五、SWD 烧录、干湿标定与实物联调 Checklist

### 5.1 首次限流上电与供电轨核验
- [ ] 使用可调稳压电源设定 **5.0 V / 200 mA** 限流，正负极接入 `J_PWR_5V`（或通过 `J_USB` 接入 5 V/2 A 适配器），观察总静态电流应稳定在 **25～45 mA**（空载、无水泵、无蜂鸣器）。
- [ ] 确认绿色电源指示灯 `LED_PWR` 常亮；使用万用表测量测试点或排针电压：`5V_RAIL` 约 **4.75～4.78 V**（双 `1N5822` 低压降肖特基合路后），`3V3` 与模拟电源 `3V3_A` 约 **3.30 V ± 1%**，无异常发热或啸叫。
- [ ] 若出现电流顶满限流值，立即断电复核 `D_OR_USB` / `D_OR_AUX` / `D_TVS` 极性白杠方向（Pad 1 方焊盘为阴极）、四颗铝电解电容正极方向（Pad 1 方焊盘为 `+`）及 `U2` 焊接是否存在桥接。

### 5.2 固件烧录与基础外设自检
- [ ] 将 ST-Link V2 按 `J_SWD` 背面丝印（`1=3V3, 2=DIO, 3=CLK, 4=GND`）接入，烧录 `firmware/build/stm32_auto_watering.hex` 并校验读回；烧录完成后断开外部电源重新上电复位。
- [ ] 确认运行指示灯 `LED_RUN` 以 **1 Hz** 节奏平稳闪烁，说明 8 MHz 外部晶振或 HSI 回退时钟与主循环调度正常工作。
- [ ] 插入 0.96 英寸 SSD1306 OLED12864（核对 `J_OLED`：`1=GND, 2=3V3, 3=SCL, 4=SDA`，切勿反插以免烧毁屏幕驱动），确认正常显示实时湿度百分比、目标阈值、当前状态机模式及累计浇水次数。
- [ ] 通过 USB-TTL 模块连接 `J_UART`（`1=TX, 2=RX, 3=GND`），串口助手设为 **115200 bps、8N1、无流控**，确认每秒稳定输出 16 列 CSV 遥测帧，便于后期台架曲线绘制与论文第 5.4 节数据归档。

### 5.3 传感器干湿标定与参数掉电保存
- [ ] 将电容式土壤湿度传感器探头擦干置于空气中（注意金属走线与焊点勿进水），待 OLED 实时 ADC 读数稳定 10 秒后，通过按键进入校准菜单执行 `CalDry` 干点采样。
- [ ] 将探头按标线垂直插入充分浸透水的测试盆土中（切勿浸没顶部电子元件与连接器），待读数稳定后执行 `CalWet` 湿点采样；确认屏幕湿度显示平滑覆盖 **0%～100%**。
- [ ] 保存标定参数至片内 Flash 第 63 页（28×36 B 磨损均衡槽位），断电 10 秒后重新上电，确认阈值、脉冲时长、浸泡时长及干湿校准值均完整恢复。

### 5.4 执行器驱动、保护与闭环验收
- [ ] 按住或短按 `MANUAL` 按键触发手动浇水，确认黄色 `LED_PUMP` 点亮、`Q1`（`IRLZ44N`）导通并驱动 5 V 微型水泵稳定出水，且严格在 **15 s** 超时阈值处自动关断，防止误操作溢水。
- [ ] 用示波器探头夹在 `J_PUMP` 两端（注意共地安全），观测关断瞬态 `1N5822` 续流二极管钳位峰值（仿真参考值 **5.27 V**，远低于 `IRLZ44N` 的 55 V 耐压）以及 `R_SNUB/C_SNUB` 缓冲网络对振铃的抑制效果。
- [ ] 切换至自动模式并保持土壤低于启动阈值，验证 `pulse=5 s / soak=15 s` 脉冲渗透循环、`MAX_PULSES` 连续补水保护、蜂鸣器 `BZ1`（由 `S8050` 饱和驱动）告警音及传感器拔出后开路故障强停机制。
- [ ] 实物台架测试完成后，将真实测量数据按日期、环境温度、盆土克重与实测电压/电流/耗时逐项填入 `04_毕业设计论文.md` 第 5.4 节空白记录表，严禁编造或用仿真值替代实测值。

---

## 六、常见故障排查速查表

| 故障现象 | 优先排查点 | 判别方法与处理措施 |
| :--- | :--- | :--- |
| 上电无显示且 `LED_PWR` 不亮 | `J_PWR_5V` / `J_USB`、`F1`/`F2`、`D_OR_*`、`U2` | 测量 `5V_RAIL` 与 `3V3`；若 `5V_RAIL` 为 0 V 检查自恢复保险丝是否触发及二极管是否反接；若 `5V_RAIL` 正常而 `3V3` 异常，检查 `U2` 焊点与后级短路 |
| OLED 黑屏但 `LED_RUN` 正常闪烁 | `J_OLED` 线序、I2C 地址、上拉电阻 | 核对 4 针线序是否为 `GND/VCC/SCL/SDA`；确认模块地址为 `0x3C`；检查 `R_SCL`/`R_SDA`（4.7 kΩ）焊接牢固且总线未被拉死 |
| 土壤湿度恒为 0% 或 100% | `J_SOIL`、`R_SOIL_PU`、`R_ADC`、`D_CLAMP` | 测量 `SOIL_RAW` 对地电压：拔出探头时 `1 MΩ` 上拉应使其接近 3.3 V 并触发开路保护；确认 `D_CLAMP`（`BAT54S`）未贴反且探头供电正常 |
| 水泵不转或 `Q1` 发热明显 | `Q1` 管脚方向、`R_GATE`、`D_FLY`、`J_PUMP` | 断电确认 `IRLZ44N` 符合 `1=G, 2=D, 3=S`；上电触发时测量栅极 `PUMP_GATE` 是否达到 3.3 V；检查 `1N5822` 续流二极管未反接短路 |
| 蜂鸣器无声或音量极小 | `Q2`（`S8050`）方向、`R_BZ_G`、`BZ1`、`D_BZ` | 核对 `S8050` 符合 `1=E(GND), 2=B(BZ_GATE), 3=C(BZ_NEG)`；确认 `R_BZ_G` 为 `1 kΩ` 而非误贴高阻值电阻；检查有源蜂鸣器正极接 `5V_RAIL` |
| ST-Link 无法识别芯片 | `J_SWD` 接触、`BOOT0`、`NRST`、供电 | 检查 `BOOT0` 下拉电阻 `R_BOOT0` 焊接；确认目标板 `3V3` 供电正常、`SWDIO`/`SWCLK` 未接反，必要时按住 `SW_RST` 点击烧录并立即松开 |
