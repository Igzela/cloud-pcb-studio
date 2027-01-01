# 05 BOM 采购与实物调试指南

> **适用项目**：基于 STM32 的盆栽自动浇水系统设计（长春理工大学电信学院，2026-11-04 论证书）  
> **板卡规格**：70.0 mm × 50.0 mm 四层 PCB（`JLC04161H-7628`，板厚 1.6 mm，ENIG 沉金或 HASL-LF）  
> **汇率基准**：`1 USD = 7.20 CNY`；板载 23 行核验自 `data/jlcpcb-basic-preferred.csv`，其余 2 行 Extended 与 7 行 Market/THT 为估算参考价。所有实物测试记录栏保持空白待实验室实测填写。

---

## 一、预算总览与论证书上限对比

| 科目 | 论证书上限（元） | 预计支出（元） | 结余（元） | 状态 | 说明 |
| :--- | :---: | :---: | :---: | :---: | :--- |
| 材料费（元器件 + 外接模块） | 500.00 | **142.38**（1板）/ **169.76**（2板备件） | 330.24 | 合规 | 板载1套 ¥27.38 + 外设 ¥115.00 |
| 外协加工测试费（PCB 打样） | 200.00 | **108.00**（5片 ENIG 含运费） | 92.00 | 合规 | 选无铅喷锡约 ¥78.00 |
| 资料费（购书） | 200.00 | 200.00 | 0.00 | 合规 | 按论证书预算预留 |
| 打印复印费（文档打印） | 100.00 | 100.00 | 0.00 | 合规 | 按论证书预算预留 |
| 调研差旅费 / 其他 | 0.00 | 0.00 | 0.00 | 合规 | 校内实验室完成 |
| **合计** | **1000.00** | **577.76** | **422.24** | **合规** | **仅占总预算 57.8%** |

注：如需直接向嘉立创（JLCPCB）下单 5 片全贴片 PCBA 参考总额约为 **$36.21（¥260.70）**；本科实验室通常推荐“打样 5 片裸板 + 购买 2 套散件自焊/SMT 基础库混贴”，可将材料与打样总成本严格控制在 **¥277.76** 左右。

---

## 二、板载 BOM 完整采购清单（32 行 / 71 个电气器件 / 199 个 SMD 焊点）

| 序号 | 位号 | 数量 | 标称值 / 型号 | 封装 | 立创编号 | 库类型 | 单价 (¥) | 小计 (¥) | 功能说明 |
| :---: | :--- | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| 1 | `U1` | 1 | `STM32F103C8T6` | `LQFP-48` | `C8734` | Preferred | 10.987 | 10.987 | MCU (72MHz, 64KB Flash, 20KB SRAM) |
| 2 | `U2` | 1 | `AMS1117-3.3` | `SOT-223` | `C6186` | Basic | 1.508 | 1.508 | 3.3V LDO Regulator (1A) |
| 3 | `Q1, Q2` | 2 | `AO3400A` | `SOT-23` | `C20917` | Basic | 0.644 | 1.289 | N-MOSFET Low-Side Switch (30V/5.7A) |
| 4 | `D_FLY` | 1 | `SS34` | `SMA` | `C8678` | Basic | 0.253 | 0.253 | Flyback Schottky Diode (40V/3A) |
| 5 | `D_BZ` | 1 | `SS14` | `SMA` | `C2480` | Basic | 0.138 | 0.138 | Buzzer Freewheeling Schottky (40V/1A) |
| 6 | `D_CLAMP` | 1 | `BAT54S` | `SOT-23` | `C7420333` | Preferred | 0.099 | 0.099 | Dual Series Schottky Clamp (30V) |
| 7 | `D_TVS` | 1 | `SMBJ5.0A` | `SMB` | `C19077558` | Preferred | 0.341 | 0.341 | 5V TVS Surge Suppressor (600W) |
| 8 | `FB1` | 1 | `BLM18PG121SN1D` | `0603` | `C14709` | Basic | 0.106 | 0.106 | Ferrite Bead (120R@100MHz, 2A) |
| 9 | `Y1` | 1 | `8MHz` | `SMD5032-2P` | `C115962` | Basic | 1.778 | 1.778 | 8 MHz HSE Crystal (20pF, +-10ppm) |
| 10 | `R_GATE, R_BZ_G` | 2 | `100R` | `0603` | `C22775` | Basic | 0.019 | 0.037 | Gate Drive Resistor (1%) |
| 11 | `R_ADC, R_LED_PWR, R_LED_RUN, R_LED_DRY, R_LED_AUTO, R_LED_PUMP` | 6 | `1k` | `0603` | `C21190` | Basic | 0.014 | 0.086 | Resistor 1k (1%) |
| 12 | `R_SCL, R_SDA` | 2 | `4.7k` | `0603` | `C23162` | Basic | 0.020 | 0.040 | I2C Pull-Up Resistor (1%) |
| 13 | `R_CC1, R_CC2` | 2 | `5.1k` | `0603` | `C23186` | Basic | 0.011 | 0.022 | USB-C CC Rd Pull-Down (1%) |
| 14 | `R_RST, R_GPD, R_BZ_PD, R_BOOT0, R_BOOT1, R_KEY_SET, R_KEY_UP, R_KEY_DOWN, R_KEY_MANUAL` | 9 | `10k` | `0603` | `C25804` | Basic | 0.037 | 0.337 | Resistor 10k (1%) |
| 15 | `C_HSE1, C_HSE2` | 2 | `20pF` | `0603` | `C1648` | Basic | 0.066 | 0.132 | Crystal Load Capacitor (50V C0G) |
| 16 | `C_BULK_HF, C_IN_HF, C_OUT_HF, C_VDDA_HF, C_RST, C_ADC, C_SNUB, C_VDD1, C_VDD2, C_VDD3, C_KEY_SET, C_KEY_UP, C_KEY_DOWN, C_KEY_MANUAL` | 14 | `100nF` | `0603` | `C14663` | Basic | 0.102 | 1.421 | Ceramic Cap 100nF (50V X7R) |
| 17 | `C_VDDA` | 1 | `1uF` | `0603` | `C15849` | Basic | 0.109 | 0.109 | Ceramic Cap 1uF (50V X5R) |
| 18 | `C_IN, C_OUT` | 2 | `10uF` | `0805` | `C15850` | Basic | 0.498 | 0.996 | Ceramic Cap 10uF (25V X5R) |
| 19 | `C_BULK1, C_BULK2` | 2 | `22uF` | `1206` | `C12891` | Basic | 0.845 | 1.691 | Ceramic Cap 22uF (25V X5R) |
| 20 | `LED_DRY` | 1 | `LED_RED` | `0603` | `C2286` | Basic | 0.055 | 0.055 | Red Status LED (Dry Warning) |
| 21 | `LED_PWR, LED_RUN, LED_AUTO` | 3 | `LED_GREEN` | `0805` | `C2297` | Basic | 0.118 | 0.354 | Green Status LED (PWR/RUN/AUTO) |
| 22 | `LED_PUMP` | 1 | `LED_YELLOW` | `0805` | `C2296` | Basic | 0.106 | 0.106 | Yellow Status LED (Pump Active) |
| 23 | `SW_RST, SW_SET, SW_UP, SW_DOWN, SW_MANUAL` | 5 | `TS-1187A-B-A-B` | `SW-SMD-4P` | `C318884` | Basic | 0.149 | 0.745 | SMD Tactile Switch (5.1x5.1mm) |
| 24 | `J_USB` | 1 | `TYPE-C-31-M-12` | `USB-C-SMD` | `EXT/MKT` | Extended | 0.864 | 0.864 | USB-C 5V Receptacle (16P/Power) |
| 25 | `F1` | 1 | `PTC_1.5A_1206` | `1206` | `EXT/MKT` | Extended | 0.576 | 0.576 | PTC Resettable Fuse (1.5A / 6V+) |
| 26 | `BZ1` | 1 | `BUZZER_5V_ACT` | `BZ-THT-7.6` | `EXT/MKT` | Market/THT | 1.584 | 1.584 | 5V Active Buzzer (THT 12x9.5mm) |
| 27 | `J_PWR_5V` | 1 | `HDR_1x02_2.54` | `PinHeader_1x02` | `EXT/MKT` | Market/THT | 0.288 | 0.288 | 5V Aux Input Header (2P 2.54mm) |
| 28 | `J_PUMP` | 1 | `HDR_1x02_PUMP` | `PinHeader_1x02` | `EXT/MKT` | Market/THT | 0.432 | 0.432 | 5V Pump Terminal (2P 2.54mm) |
| 29 | `J_SOIL` | 1 | `HDR_1x03_SOIL` | `PinHeader_1x03` | `EXT/MKT` | Market/THT | 0.216 | 0.216 | Soil Sensor Header (3P 2.54mm) |
| 30 | `J_UART` | 1 | `HDR_1x03_UART` | `PinHeader_1x03` | `EXT/MKT` | Market/THT | 0.216 | 0.216 | UART Telemetry Header (3P 2.54mm) |
| 31 | `J_OLED` | 1 | `HDR_1x04_OLED` | `PinHeader_1x04` | `EXT/MKT` | Market/THT | 0.288 | 0.288 | OLED I2C Header (4P 2.54mm) |
| 32 | `J_SWD` | 1 | `HDR_1x04_SWD` | `PinHeader_1x04` | `EXT/MKT` | Market/THT | 0.288 | 0.288 | SWD Debug Header (4P 2.54mm) |

**板载 1 套物料合计**：**$3.80（¥27.38）**；5 套器件小计：**¥136.92**。  
**库分类统计**：Basic **20** 行 + Preferred **3** 行（均已在 `data/jlcpcb-basic-preferred.csv` 核实，共 23 行）+ Extended **2** 行 + Market/THT **7** 行。

---

## 三、外接模块、耗材与调试工具采购清单（10 项）

| 序号 | 名称 | 规格要求 | 数量 | 估算单价 (¥) | 小计 (¥) |
| :---: | :--- | :--- | :---: | :---: | :---: |
| 1 | 0.96" OLED12864 Display Module (SSD1306, I2C, 4-pin) | 128x64, 3.3V, addr 0x3C, GND/VCC/SCL/SDA | 1 | 12.00 | 12.00 |
| 2 | Capacitive Soil Moisture Sensor v1.2 | 3.3V-5V analog out, corrosion-resistant | 1 | 10.00 | 10.00 |
| 3 | 5 V Micro Submersible Water Pump | DC 3-5V, ~0.4-0.5A nom, 1.0A stall | 1 | 10.00 | 10.00 |
| 4 | Food-grade Silicone Tubing (ID 5mm/OD 7mm) | 1.0 m length for pump outlet | 1 | 5.00 | 5.00 |
| 5 | 5 V / 2 A USB-C Power Adapter + Cable | USB-A to USB-C, 1 m, 5V/2A rated | 1 | 18.00 | 18.00 |
| 6 | DuPont Jumper Wire Kit & XH2.54 Pigtails | 40-pin M-F/F-F + 2P/3P/4P XH2.54 leads | 1 | 10.00 | 10.00 |
| 7 | ST-Link V2 SWD Programmer (USB Stick) | 3.3V/SWDIO/SWCLK/GND programming tool | 1 | 16.00 | 16.00 |
| 8 | USB-TTL Serial Adapter (CH340G) | For 115200 bps CSV telemetry logging | 1 | 8.00 | 8.00 |
| 9 | Test Flower Pot, Potting Soil & Water Cup | Small desktop pot for dry/wet calibration & tests | 1 | 20.00 | 20.00 |
| 10 | Heat-Shrink Tubing & Zip Ties Pack | Waterproofing sensor/pump splices | 1 | 6.00 | 6.00 |

**外接模块与耗材小计**：**¥115.00**（国内电商/实验室采购保守估算）。

---

## 四、打样下单与焊接检查 Checklist

### 4.1 嘉立创 / PCB 下单核对
- [ ] 上传 `artifacts/hardware/stm32_watering_gerbers.zip`（含 11 个 `.gbr` 与 `PTH.drl`/`NPTH.drl` 共 13 文件）
- [ ] 层数选择 **4 层**，尺寸 **70.0 × 50.0 mm**，板厚 **1.6 mm**，层压结构 **`JLC04161H-7628`**
- [ ] 外层铜厚 1 oz、内层铜厚 0.5 oz，表面处理可选 **ENIG（沉金）** 或 **HASL-LF（无铅喷锡，省约 30 元）**
- [ ] 阻焊颜色推荐绿色/哑光黑，白字丝印；核对 4 个 M3 安装孔为 NPTH（3.2 mm）
- [ ] 若选 SMT 贴片，导入 `bom_jlcpcb.csv` 与 `cpl_jlcpcb.csv`，并在下单预览核对 `U1` 第 1 脚、`D_FLY`/`D_BZ`/`D_TVS` 阴极条与 LED 方向

### 4.2 焊接与冷态检查（通电前必做）
- [ ] 确认 `U1`（`STM32F103C8T6` LQFP-48）无桥连、无虚焊、无偏移
- [ ] 确认 `U2`（`AMS1117-3.3`）、`Q1`/`Q2`（`AO3400A`）、`D_CLAMP`（`BAT54S`）焊接方向正确
- [ ] 确认 `D_FLY`（`SS34`）、`D_BZ`（`SS14`）、`D_TVS`（`SMBJ5.0A`）极性丝印条与本体白杠一致
- [ ] 确认 7 个插件接口（`J_PWR_5V`, `J_PUMP`, `J_SOIL`, `J_UART`, `J_OLED`, `J_SWD`, `BZ1`）焊点饱满无虚焊；特别核对 `J_OLED` 线序：`1=GND, 2=3V3, 3=SCL, 4=SDA`
- [ ] 万用表二极管/蜂鸣档冷测：`5V_RAIL-GND` 无短路、`3V3-GND` 无短路、`3V3_A-GND` 无短路、`USB CC1/CC2` 无异常对地短路
- [ ] 使用洗板水/无水乙醇清理助焊剂残留并彻底晾干

---

## 五、SWD 烧录、干湿标定与实物联调 Checklist

### 5.1 首次上电与固件烧录
- [ ] 断开水泵、蜂鸣器与传感器，先用可调直流电源（5.0 V / 限流 200 mA）接 `J_PWR_5V` 上电，确认 `LED_PWR` 绿灯点亮，实测 `5V_RAIL` ≈ 5.0 V、`3V3`/`3V3_A` ≈ 3.30 V
- [ ] ST-Link V2 连接 `J_SWD`：`1=3V3, 2=SWDIO, 3=SWCLK, 4=GND`（切勿同时用 ST-Link 与 USB-C 给 3.3 V 反向冲突供电）
- [ ] 烧录 `firmware/build/stm32_auto_watering.hex`（或 `.bin` 至 `0x08000000`），校验通过后复位
- [ ] 观察板载 `LED_RUN`（`PC13`）绿灯以 **1 Hz** 稳定闪烁（500 ms 翻转）
- [ ] 接入 OLED12864 模块，确认正常点亮且显示 `REF:` 主界面（无雪花/无反装/无黑屏）
- [ ] CH340G USB-TTL 接 `J_UART`（板 TX → 模块 RX，板 RX → 模块 TX，共地 GND），打开串口助手（`115200, 8N1`），确认每秒输出 1 行 16 列 CSV 数据

### 5.2 电容式传感器干湿双点标定
- [ ] 将电容探头套设热缩管或外壳保护顶部电子区，严禁将 TLC555 电路板浸入水或埋入湿土
- [ ] 接入 `J_SOIL`（`1=3V3, 2=SOIL_RAW, 3=GND`），长按 `SET` 1 s 进入设置菜单
- [ ] 切至 `MENU_CAL_DRY`（`CalDry`）：将探头擦干置于干燥空气/风干土中，待 `filt_adc` 稳定后短按 `UP` 捕获干点码值（通常约 2800～3400）
- [ ] 切至 `MENU_CAL_WET`（`CalWet`）：将探头垂直插入标定线以内的饱和湿土（或充分湿润海绵至刻度线），待稳定后短按 `UP` 捕获湿点码值（需满足 `|dry - wet| >= 100`）
- [ ] 切至 `SAVE&EXIT`，短按 `UP` 写入片内 Flash 第 63 页（CRC16 校验）；断电 10 s 后重上电，验证标定值与上下限不丢失

### 5.3 带水运行与安全保护验收
- [ ] 确认储水容器水位低于花盆滴灌出水口（或加装防虹吸孔），出水口距传感器至少 3～5 cm
- [ ] 连接水泵至 `J_PUMP`，短按 `MANUAL` 测试手动启停（确认 `LED_PUMP` 黄灯同步亮灭），再测试不按停等待 **15 s** 自动强停
- [ ] 使用示波器探头（短接地弹簧）测量 `Q1` 漏极关断瞬态电压，核实 `SS34` 续流钳位波形是否与 `ngspice` 仿真（约 5.30 V）趋势一致
- [ ] 放入干土验证自动间歇补水：观察是否按 **`pulse=5 s / soak=15 s`** 循环运行直至达到上限 70% 自动停泵且无托盘溢水
- [ ] 验证偏干告警开关：在低湿状态短按 `UP` 切换 `ALM:OFF`，确认蜂鸣器与 `LED_DRY` 立即静默
- [ ] 故障演练：自动浇水期拔出 `J_SOIL` 确认 **0.5 s** 内强停报错；遮挡干跑测试累计 **30 s** 超时锁定及 `DOWN` 键人工解除
- [ ] 按 `04_毕业设计论文.md` 第 5.4 节空白表如实填写全部实测数据（勿修改历史仿真参考值）

---

## 六、常见故障速查表

| 现象 | 可能原因 | 排查方法 |
| :--- | :--- | :--- |
| 上电 `LED_PWR` 不亮 | PTC 跳闸 / Type-C 供电不稳 / 焊错短路 | 测 `5V_RAIL` 与 `3V3` 对地阻值，排查 `U2`/`D_TVS` |
| `LED_RUN` 不闪 | 晶振未起振 / `BOOT0` 悬空或拉高 / 烧录失败 | 检查 `Y1` 旁 `20 pF` 电容、`BOOT0=GND` 及 ST-Link 接线 |
| OLED 黑屏 | `J_OLED` 线序反接 / 模块地址非 `0x3C` | 核对 `GND/3V3/SCL/SDA` 顺序（注意部分模块 VCC/GND 对调！） |
| 湿度恒显示 `---%` | `ERR:SENSOR OPEN/VDD` 或 `SHORT` / 标定跨度 `<100` | 检查 `J_SOIL` 电压与串口 `filt_adc`，重新双点标定 |
| 水泵不转但黄灯亮 | 水泵卡滞 / 接触不良 / 供电流不足 | 检查 USB 适配器是否 ≥ 5 V/2 A，测 `J_PUMP` 端压降 |
| 水泵停转后 MCU 复位 | `D_FLY` 虚焊或方向反接 | 立即断电检查 `SS34` 与母线 `22 μF` 储能电容 |
