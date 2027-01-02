# BOM 采购清单、打样下单与实物联调指南（Rev 2.0 混装高插件版）

> **项目**：基于 STM32 的盆栽自动浇水系统设计（长春理工大学本科毕业设计，指导教师：刘颖 副教授）  
> **硬件版本**：`Rev 2.0`（`85.0 × 60.0 mm` 四层 `JLC04161H-7628` ENIG，**44 纯贴片 + 1 混装 `J_USB` + 31 手焊直插 = 76 个电气器件**，4 个 M3 安装孔）  
> **关联文件**：`artifacts/hardware/bom_smt_jlcpcb.csv`（45 行贴片/混装）、`bom_tht_hand_solder.csv`（31 行手焊插件）、`cpl_jlcpcb.csv`（44 行纯贴片坐标）、`tht_assembly_audit.json`  
> **汇率口径**：`1 USD = 7.20 CNY`（价格来源：`data/jlcpcb-basic-preferred.csv` + `data/jlcsearch-regulators.json` + 市场保守估算）

---

## 一、预算总览与合规核查

| 科目 | 估算金额 (¥) | 论证书上限 (¥) | 裕度 (¥) | 结论 |
| :--- | :---: | :---: | :---: | :---: |
| 板载元器件（1 套 / 76 颗） | **29.42** ($4.09) | — | — | 含 44 SMD + 1 混装 + 31 THT |
| 外接模块与耗材（10 项） | **115.00** | — | — | 传感器/水泵/OLED/调试器 |
| 材料费合计（1 板 / 2 板含备件） | **144.42 / 173.84** | 500.00 | **326.16** | 合规 |
| 4 层 PCB 打样（5 片 ENIG 含运费） | **108.00** | 200.00 | **92.00** | 合规（≤100×100 mm 特惠档） |
| 购书资料费 + 论文打印费（预留） | 200.00 + 100.00 | 300.00 | 0.00 | 合规 |
| **项目预计总支出（按 2 板备件）** | **581.84** | **1000.00** | **418.16** | **大幅低于上限** |

---

## 二、板载完整 BOM 清单（38 行 / 76 个电气器件）

| 序号 | 位号 | 数量 | 标称值 | 封装 | 立创编号 | 库类型 | 单价 (¥) | 小计 (¥) | 用途说明 |
| :---: | :--- | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| 1 | U1 | 1 | STM32F103C8T6 | LQFP-48 | C8734 | Preferred | 10.987 | 10.987 | MCU (72MHz, 64KB Flash, 20KB SRAM) |
| 2 | U2 | 1 | BCT2014EJR33-TR | SOT-89-3 | C2887831 | Extended | 0.831 | 0.831 | 3.3V CMOS LDO (300mA, 15V, Low-Drop) |
| 3 | D_CLAMP | 1 | BAT54S | SOT-23 | C7420333 | Preferred | 0.099 | 0.099 | Dual Series Schottky Clamp (30V) |
| 4 | FB1 | 1 | BLM18PG121SN1D | 0603 | C14709 | Basic | 0.106 | 0.106 | Ferrite Bead (120R@100MHz, 2A) |
| 5 | R_SNUB | 1 | 10R | 0805 | C17415 | Basic | 0.029 | 0.029 | Snubber Damping Resistor (1%, 125mW) |
| 6 | R_GATE, R_BZ_G | 2 | 100R | 0603 | C22775 | Basic | 0.019 | 0.037 | Gate Drive Resistor (1%) |
| 7 | R_LED_PWR, R_LED_AUTO | 2 | 220R | 0603 | C22962 | Basic | 0.025 | 0.050 | Green LED Resistor (1%) |
| 8 | R_LED_RUN | 1 | 330R | 0603 | C23138 | Basic | 0.016 | 0.016 | PC13 Heartbeat LED Resistor (1%) |
| 9 | R_ADC, R_LED_DRY, R_LED_PUMP | 3 | 1k | 0603 | C21190 | Basic | 0.014 | 0.043 | Resistor 1k (1%) |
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
| 20 | Q2 | 1 | 2N7000 | TO-92-3_Inline_Wide_P2.54mm | EXT/MKT | Market/THT | 0.360 | 0.360 | N-MOSFET TO-92 Buzzer Switch (60V/200mA) |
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

**板载 1 套物料合计**：**$4.09（¥29.42）**；5 套器件小计：**¥147.08**。  
**库分类统计**：Basic **14** 行 + Preferred **2** 行（共 16 行经 CSV 核实）+ Extended **2** 行（`U2` `C2887831`、`J_USB` `C165948`）+ Market/THT **20** 行。  
**分流统计**：贴片 `SMD` **44** 颗（152 个 SMD 焊点，写入 `cpl_jlcpcb.csv`）+ 混装 `MIXED` **1** 颗（`J_USB` 含 4 椭圆形金属壳脚）+ 手焊直插 `THT` **31** 颗（`bom_tht_hand_solder.csv`）。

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

**外接模块与耗材小计**：**¥115.00**（国内电商/实验室采购保守估算）。

---

## 四、打样下单与焊接检查 Checklist

### 4.1 嘉立创 / PCB 下单核对
- [ ] 上传 `artifacts/hardware/stm32_watering_gerbers.zip`（11 个 `.gbr` + `PTH.drl` / `NPTH.drl` 共 13 文件；`PTH.drl` 含 `J_USB` 的 4 个椭圆形槽孔）
- [ ] 层数 **4 层**，尺寸 **85.0 × 60.0 mm**，板厚 **1.6 mm**，叠层 **`JLC04161H-7628`**
- [ ] 外层 1 oz、内层 0.5 oz，表面处理锁定 **ENIG（沉金，¥108 / 5 片含运费）**
- [ ] 若选经济型 SMT，导入 `bom_smt_jlcpcb.csv`（或 `bom_jlcpcb.csv`）与 **`cpl_jlcpcb.csv`（44 行纯 SMD，不含 THT 与 `J_USB` 混装件）**；核对 `U1` 1 脚、`U2` SOT-89-3 与 `D_CLAMP`（BAT54S）方向；其余 **31 颗直插插件**与 `J_USB` 壳脚到手手焊
- [ ] 核对 4 个 M3 安装孔为 NPTH（3.2 mm，坐标 `(4.5,4.5)`、`(80.5,4.5)`、`(4.5,55.5)`、`(80.5,55.5)`）

### 4.2 焊接与冷态检查（通电前必做，重点核对直插极性与管脚）
- [ ] **SMD 核心贴片**：确认 `U1`（`STM32F103C8T6` LQFP-48）、`U2`（`BCT2014EJR33-TR` SOT-89-3）、`D_CLAMP`（`BAT54S` SOT-23）、`FB1` 及 40 颗 0603/0805 阻容无桥连、无虚焊
- [ ] **`J_USB`（`TYPE-C-31-M-12` `C165948`）**：12 个 SMD 引脚对齐，4 个金属壳槽孔焊牢
- [ ] **MOSFET 引脚方向（严禁按 SOT-23 经验误插）**：
  - `Q1`（`IRLZ44N`，TO-220-3 直插）：**`1=G (PUMP_GATE)`、`2=D (PUMP_NEG)`、`3=S (GND)`**
  - `Q2`（`2N7000`，TO-92-3 直插）：**`1=S (GND)`、`2=G (BZ_GATE)`、`3=D (BZ_NEG)`**
- [ ] **直插二极管与 TVS（Pad 1 方焊盘 = 阴极白杠）**：`D_OR_USB` / `D_OR_AUX` / `D_FLY`（DO-27 `1N5822`）、`D_BZ`（DO-41 `1N5819`）、`D_TVS`（DO-15 `P6KE6.8A`）
- [ ] **直插铝电解电容（Pad 1 方焊盘 = 正极 `+` 长脚）**：`C_BULK1` / `C_BULK2`（`47 μF/16 V`）、`C_IN` / `C_OUT`（`22 μF/16 V`）
- [ ] **5 mm 直插 LED（Pad 1 方焊盘 = 阴极短脚，对应丝印阴极条）**：`LED_PWR` / `LED_RUN` / `LED_AUTO`（绿）、`LED_DRY`（红）、`LED_PUMP`（黄）
- [ ] **其余直插器件**：`F1` / `F2`（`RXEF150` 径向 PTC）、`Y1`（HC-49S 8 MHz 晶振）、5 颗 6×6×5 mm 轻触按键、`BZ1`（`TMB12A05` 5 V 有源蜂鸣器，1 脚 `+`）、`J_PWR_5V` / `J_PUMP`（`KF301-2P` 5.08 mm 螺钉端子）、`J_OLED`（1×4P 排母，`1=GND, 2=3V3, 3=SCL, 4=SDA`）、`J_SOIL` / `J_UART` / `J_SWD` 排针
- [ ] 万用表冷测：`5V_RAIL-GND`、`3V3-GND`、`3V3_A-GND`、`USB_VBUS-GND`、`AUX_5V-GND` 均无短路

---

## 五、SWD 烧录、干湿标定与实物联调 Checklist

### 5.1 首次上电与固件烧录
- [ ] 断开水泵、蜂鸣器与传感器，先用可调直流电源（5.0 V / 限流 200 mA）接 `J_PWR_5V`（`KF301-2P` 螺钉端子，`1=AUX_5V, 2=GND`）上电，确认 `LED_PWR` 绿灯点亮，实测 `5V_RAIL` ≈ **4.75～4.78 V**（经 `1N5822` 压降后）、`3V3`/`3V3_A` ≈ **3.30 V**
- [ ] 同时接入 USB-C 与辅助 5 V，验证两路之间无倒灌；验证辅助 5 V 反接保护有效
- [ ] ST-Link V2 连接 `J_SWD`：`1=3V3, 2=SWDIO, 3=SWCLK, 4=GND`，烧录 `firmware/build/stm32_auto_watering.hex`
- [ ] 观察 `LED_RUN`（`PC13`）绿灯以 **1 Hz** 闪烁，插入 OLED12864 模块确认 100 kHz I2C1 正常点亮
- [ ] CH340G 接 `J_UART`（`115200, 8N1`），确认每秒输出 1 行 16 列 CSV 遥测数据

### 5.2 电容式传感器干湿双点标定
- [ ] 严禁将传感器顶部 TLC555 电路板浸入水或埋入湿土
- [ ] 接入 `J_SOIL`（`1=3V3, 2=SOIL_RAW, 3=GND`），长按 `SET` 1 s 进入菜单，先后完成 `CalDry` / `CalWet` 捕获（跨度需 ≥ 100）并 `SAVE&EXIT` 写入 Flash 第 63 页磨损均衡槽位（28×36 B）
- [ ] 断电 10 s 重启，验证标定值与上下限不丢失

### 5.3 带水运行与安全保护验收
- [ ] 连接水泵至 `J_PUMP`（`KF301-2P` 螺钉端子，拧紧导线防松脱），短按 `MANUAL` 验证手动启停与 **15 s** 限时强停
- [ ] 用示波器短接地弹簧抓取 `Q1` 漏极关断波形，核实 `1N5822` 续流钳位（仿真 **5.27 V**）及 `10 Ω + 10 nF` RC 阻尼无明显涌流尖峰
- [ ] 放入干土验证开机 **8 样本预热** 与 **`pulse=5 s / soak=15 s`** 自动间歇补水
- [ ] 验证偏干告警两级控制（短按 `UP` 临时静音 / 长按 `UP` 持久开关）、拔出 `J_SOIL` 触发开路保护（0.5 s 内强停）及 30 s 累计超时锁定
- [ ] 按 `04_毕业设计论文.md` 第 5.4 节空白表如实填写实测数据（严禁编造或修改历史仿真基准）

---

## 六、常见故障速查表

| 现象 | 可能原因 | 排查方法 |
| :--- | :--- | :--- |
| 上电 `LED_PWR` 不亮 | `F1`/`F2` PTC 跳闸 / `1N5822` 反焊 / 短路 | 测 `USB_VBUS`/`AUX_5V`/`5V_RAIL`/`3V3` 对地阻值与二极管压降 |
| `LED_RUN` 不闪 | `Y1` 未起振 / `BOOT0` 悬空 / LED 短长脚反插 | 检查 HC-49S 旁 `33 pF` 电容、`BOOT0=GND`、`LED_RUN` 1 脚阴极 |
| OLED 黑屏 | `J_OLED` 线序反接 / 模块地址非 `0x3C` | 核对 `1=GND, 2=3V3, 3=SCL, 4=SDA`（注意部分模块 VCC/GND 对调） |
| 湿度恒显示 `---%` | `ERR:SENSOR OPEN/VDD`（`1 MΩ` 上拉触发）/ `SHORT` | 检查 `J_SOIL` 电压与串口 `filt_adc`，重新双点标定 |
| 水泵不转但黄灯亮 | 螺钉端子松动 / 水泵卡滞 / 供电流不足 | 紧固 `J_PUMP`、确认 USB 适配器 ≥ 5 V/2 A |
| 水泵停转后 MCU 复位 | `D_FLY` `1N5822` 虚焊或方向反接 | 立即断电检查 `D_FLY`、`R_SNUB/C_SNUB` 及 `47 μF` 电解电容极性 |
