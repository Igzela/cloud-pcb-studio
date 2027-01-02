# 05 BOM 采购与实物调试指南（Rev 1.1）

> **适用项目**：基于 STM32 的盆栽自动浇水系统设计（长春理工大学电信学院，2026-11-04 论证书）  
> **板卡规格**：70.0 mm × 50.0 mm 四层 PCB（`JLC04161H-7628`，板厚 1.6 mm，**ENIG 沉金工艺锁定**）  
> **汇率基准**：`1 USD = 7.20 CNY`；板载 **37 行 / 76 个电气器件 / 212 个 SMD 焊点**，其中 **27 行** 核验自 `data/jlcpcb-basic-preferred.csv`（24 Basic + 3 Preferred），`U2`（`BCT2014EJR33-TR`，`C2887831`）核验自 `data/jlcsearch-regulators.json`（库存 875），其余 2 行 Extended 与 7 行 Market/THT 为估算参考价。所有实物测试记录栏保持空白待实验室实测填写。

---

## 一、预算总览与论证书上限对比

| 科目 | 论证书上限（元） | 预计支出（元） | 结余（元） | 状态 | 说明 |
| :--- | :---: | :---: | :---: | :---: | :--- |
| 材料费（元器件 + 外接模块） | 500.00 | **142.73**（1板）/ **170.46**（2板备件） | 329.54 | 合规 | 板载1套 ¥27.73 + 外设 ¥115.00 |
| 外协加工测试费（PCB 打样） | 200.00 | **108.00**（5片 ENIG 含运费） | 92.00 | 合规 | 锁定 ENIG 确保 LQFP-48/USB-C 焊盘平整度 |
| 资料费（购书） | 200.00 | 200.00 | 0.00 | 合规 | 按论证书预算预留 |
| 打印复印费（文档打印） | 100.00 | 100.00 | 0.00 | 合规 | 按论证书预算预留 |
| 调研差旅费 / 其他 | 0.00 | 0.00 | 0.00 | 合规 | 校内实验室完成 |
| **合计** | **1000.00** | **578.46** | **421.54** | **合规** | **仅占总预算 57.8%** |

注：如需直接向嘉立创（JLCPCB）下单 5 片全贴片 PCBA 参考总额约为 **$39.56（¥284.84）**；本科实验室通常推荐“打样 5 片裸板（ENIG ¥108）+ 购买 2 套散件自焊/SMT 基础库混贴”，可将材料与打样总成本控制在 **¥278.46** 左右。

---

## 二、板载 BOM 完整采购清单（37 行 / 76 个电气器件 / 212 个 SMD 焊点）

| 序号 | 位号 | 数量 | 标称值 / 型号 | 封装 | 立创编号 | 库类型 | 单价 (¥) | 小计 (¥) | 功能说明 |
| :---: | :--- | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| 1 | `U1` | 1 | `STM32F103C8T6` | `LQFP-48` | `C8734` | Preferred | 10.987 | 10.987 | MCU (72MHz, 64KB Flash, 20KB SRAM) |
| 2 | `U2` | 1 | `BCT2014EJR33-TR` | `SOT-89-3` | `C2887831` | Extended | 0.831 | 0.831 | 3.3V CMOS LDO (300mA, 15V, Low-Drop, MLCC-stable) |
| 3 | `Q1, Q2` | 2 | `AO3400A` | `SOT-23` | `C20917` | Basic | 0.644 | 1.289 | N-MOSFET Low-Side Switch (30V/5.7A) |
| 4 | `D_FLY, D_OR_USB, D_OR_AUX` | 3 | `SS34` | `SMA` | `C8678` | Basic | 0.253 | 0.758 | Schottky Diode (40V/3A, Flyback + Dual-5V OR-ing) |
| 5 | `D_BZ` | 1 | `SS14` | `SMA` | `C2480` | Basic | 0.138 | 0.138 | Buzzer Freewheeling Schottky (40V/1A) |
| 6 | `D_CLAMP` | 1 | `BAT54S` | `SOT-23` | `C7420333` | Preferred | 0.099 | 0.099 | Dual Series Schottky Clamp (30V) |
| 7 | `D_TVS` | 1 | `SMBJ6.0A` | `SMB` | `C19077560` | Preferred | 0.415 | 0.415 | 6.0V TVS Surge Suppressor (600W, VC=10.3V) |
| 8 | `FB1` | 1 | `BLM18PG121SN1D` | `0603` | `C14709` | Basic | 0.106 | 0.106 | Ferrite Bead (120R@100MHz, 2A) |
| 9 | `Y1` | 1 | `8MHz` | `SMD5032-2P` | `C115962` | Basic | 1.778 | 1.778 | 8 MHz HSE Crystal (CL=20pF, ±10ppm) |
| 10 | `R_SNUB` | 1 | `10R` | `0805` | `C17415` | Basic | 0.029 | 0.029 | RC Snubber Damping Resistor (1%, 125mW) |
| 11 | `R_GATE, R_BZ_G` | 2 | `100R` | `0603` | `C22775` | Basic | 0.019 | 0.037 | Gate Drive Resistor (1%) |
| 12 | `R_LED_PWR, R_LED_AUTO` | 2 | `220R` | `0603` | `C22962` | Basic | 0.025 | 0.050 | Green LED Resistor (KT-0805G, 1%) |
| 13 | `R_LED_RUN` | 1 | `330R` | `0603` | `C23138` | Basic | 0.016 | 0.016 | PC13 Heartbeat LED Resistor (1%, ≤2.12mA) |
| 14 | `R_ADC, R_LED_DRY, R_LED_PUMP` | 3 | `1k` | `0603` | `C21190` | Basic | 0.014 | 0.043 | Resistor 1k (1%) |
| 15 | `R_SCL, R_SDA` | 2 | `4.7k` | `0603` | `C23162` | Basic | 0.020 | 0.040 | I2C1 Pull-Up Resistor (1%, 100kHz default) |
| 16 | `R_CC1, R_CC2` | 2 | `5.1k` | `0603` | `C23186` | Basic | 0.011 | 0.022 | USB-C CC Rd Pull-Down (1%) |
| 17 | `R_RST, R_GPD, R_BZ_PD, R_BOOT0, R_BOOT1, R_KEY_SET, R_KEY_UP, R_KEY_DOWN, R_KEY_MANUAL` | 9 | `10k` | `0603` | `C25804` | Basic | 0.037 | 0.337 | Resistor 10k (1%) |
| 18 | `R_SOIL_PU` | 1 | `1M` | `0603` | `C22935` | Basic | 0.014 | 0.014 | Soil Probe Open-Detect Weak Pull-Up (1%) |
| 19 | `C_HSE1, C_HSE2` | 2 | `33pF` | `0603` | `C1663` | Basic | 0.063 | 0.127 | Crystal Load Cap (50V C0G, CL_eff=20.5pF) |
| 20 | `C_SNUB` | 1 | `10nF` | `0603` | `C57112` | Basic | 0.073 | 0.073 | RC Snubber Capacitor (50V X7R) |
| 21 | `C_BULK_HF, C_IN_HF, C_OUT_HF, C_VDDA_HF, C_RST, C_ADC, C_VDD1, C_VDD2, C_VDD3, C_KEY_SET, C_KEY_UP, C_KEY_DOWN, C_KEY_MANUAL` | 13 | `100nF` | `0603` | `C14663` | Basic | 0.102 | 1.320 | Ceramic Cap 100nF (50V X7R) |
| 22 | `C_VDDA` | 1 | `1uF` | `0603` | `C15849` | Basic | 0.109 | 0.109 | Ceramic Cap 1uF (50V X5R) |
| 23 | `C_IN, C_OUT` | 2 | `10uF` | `0805` | `C15850` | Basic | 0.498 | 0.996 | Ceramic Cap 10uF (25V X5R) |
| 24 | `C_BULK1, C_BULK2` | 2 | `22uF` | `1206` | `C12891` | Basic | 0.845 | 1.691 | Ceramic Cap 22uF (25V X5R) |
| 25 | `LED_DRY` | 1 | `LED_RED` | `0603` | `C2286` | Basic | 0.055 | 0.055 | Red Status LED (Dry Warning, Pad1=K) |
| 26 | `LED_PWR, LED_RUN, LED_AUTO` | 3 | `LED_GREEN` | `0805` | `C2297` | Basic | 0.118 | 0.354 | Green Status LED (PWR/RUN/AUTO, Pad1=K) |
| 27 | `LED_PUMP` | 1 | `LED_YELLOW` | `0805` | `C2296` | Basic | 0.106 | 0.106 | Yellow Status LED (Pump Active, Pad1=K) |
| 28 | `SW_RST, SW_SET, SW_UP, SW_DOWN, SW_MANUAL` | 5 | `TS-1187A-B-A-B` | `SW-SMD-4P` | `C318884` | Basic | 0.149 | 0.745 | SMD Tactile Switch (5.1×5.1mm) |
| 29 | `J_USB` | 1 | `TYPE-C-31-M-12` | `USB_C_Receptacle_HRO_TYPE-C-31-M-12` | `C165948` | Extended | 0.702 | 0.702 | USB-C 5V Receptacle (16P, 20V/5A, 18-pad) |
| 30 | `F1, F2` | 2 | `PTC_1.5A_1206` | `1206` | `EXT/MKT` | Extended | 0.576 | 1.152 | PTC Resettable Fuse (1.5A / 6V+, USB+AUX) |
| 31 | `BZ1` | 1 | `BUZZER_5V_ACT` | `Buzzer_12x9.5mm_P7.6mm` | `EXT/MKT` | Market/THT | 1.584 | 1.584 | 5V Active Buzzer (THT 12×9.5mm) |
| 32 | `J_PWR_5V` | 1 | `XH2.54-2P` | `JST_XH_B2B-XH-A_1x02_P2.50mm` | `EXT/MKT` | Market/THT | 0.288 | 0.288 | 5V Aux Input (Keyed JST-XH 2P, 2.50mm) |
| 33 | `J_PUMP` | 1 | `XH2.54-2P` | `JST_XH_B2B-XH-A_1x02_P2.50mm` | `EXT/MKT` | Market/THT | 0.432 | 0.432 | 5V Pump Output (Keyed JST-XH 2P, 2.50mm) |
| 34 | `J_SOIL` | 1 | `HDR_1x03_SOIL` | `PinHeader_1x03_P2.54mm` | `EXT/MKT` | Market/THT | 0.216 | 0.216 | Soil Sensor Header (3P 2.54mm) |
| 35 | `J_UART` | 1 | `HDR_1x03_UART` | `PinHeader_1x03_P2.54mm` | `EXT/MKT` | Market/THT | 0.216 | 0.216 | UART Telemetry Header (3P 2.54mm) |
| 36 | `J_OLED` | 1 | `HDR_1x04_OLED` | `PinHeader_1x04_P2.54mm` | `EXT/MKT` | Market/THT | 0.288 | 0.288 | OLED I2C Header (4P 2.54mm) |
| 37 | `J_SWD` | 1 | `HDR_1x04_SWD` | `PinHeader_1x04_P2.54mm` | `EXT/MKT` | Market/THT | 0.288 | 0.288 | SWD Debug Header (4P 2.54mm) |

**板载 1 套物料合计**：**$3.85（¥27.73）**；5 套器件小计：**¥138.67**。  
**库分类统计**：Basic **24** 行 + Preferred **3** 行（均在 `data/jlcpcb-basic-preferred.csv` 核实，共 27 行）+ Extended **3** 行（含 `U2` `C2887831` 与 `J_USB` `C165948`）+ Market/THT **7** 行。

---

## 三、外接模块、耗材与调试工具采购清单（10 项）

| 序号 | 名称 | 规格要求 | 数量 | 估算单价 (¥) | 小计 (¥) |
| :---: | :--- | :--- | :---: | :---: | :---: |
| 1 | 0.96" OLED12864 Display Module (SSD1306, I2C, 4-pin) | 128×64, 3.3V, addr 0x3C, GND/VCC/SCL/SDA | 1 | 12.00 | 12.00 |
| 2 | Capacitive Soil Moisture Sensor v1.2 | 3.3V-5V analog out, corrosion-resistant | 1 | 10.00 | 10.00 |
| 3 | 5 V Micro Submersible Water Pump | DC 3-5V, ~0.4-0.5A nom, 1.0A stall | 1 | 10.00 | 10.00 |
| 4 | Food-grade Silicone Tubing (ID 5mm/OD 7mm) | 1.0 m length for pump outlet | 1 | 5.00 | 5.00 |
| 5 | 5 V / 2 A USB-C Power Adapter + Cable | USB-A to USB-C, 1 m, 5V/2A rated | 1 | 18.00 | 18.00 |
| 6 | DuPont Jumper Wire Kit & XH2.54 Pigtails | 40-pin M-F/F-F + 2P/3P/4P XH leads (2.50mm 兼容) | 1 | 10.00 | 10.00 |
| 7 | ST-Link V2 SWD Programmer (USB Stick) | 3.3V/SWDIO/SWCLK/GND programming tool | 1 | 16.00 | 16.00 |
| 8 | USB-TTL Serial Adapter (CH340G) | For 115200 bps CSV telemetry logging | 1 | 8.00 | 8.00 |
| 9 | Test Flower Pot, Potting Soil & Water Cup | Small desktop pot for dry/wet calibration & tests | 1 | 20.00 | 20.00 |
| 10 | Heat-Shrink Tubing & Zip Ties Pack | Waterproofing sensor/pump splices | 1 | 6.00 | 6.00 |

**外接模块与耗材小计**：**¥115.00**（国内电商/实验室采购保守估算）。

---

## 四、打样下单与焊接检查 Checklist

### 4.1 嘉立创 / PCB 下单核对
- [ ] 上传 `artifacts/hardware/stm32_watering_gerbers.zip`（含 11 个 `.gbr` 与 `PTH.drl`/`NPTH.drl` 共 13 文件；`PTH.drl` 含 `J_USB` 的 4 个椭圆形开槽焊盘）
- [ ] 层数选择 **4 层**，尺寸 **70.0 × 50.0 mm**，板厚 **1.6 mm**，层压结构 **`JLC04161H-7628`**
- [ ] 外层铜厚 1 oz、内层铜厚 0.5 oz，表面处理锁定 **ENIG（沉金，¥108 / 5 片含运费）**
- [ ] 阻焊颜色推荐绿色/哑光黑，白字丝印（Rev 1.1 含完整位号、极性条、Pin-1 圆点与接口标注，`0.0 mm²` 阻焊重叠）；核对 4 个 M3 安装孔为 NPTH（3.2 mm）
- [ ] 若选 SMT 贴片，导入 `bom_jlcpcb.csv`（或 `bom_jlcpcb_verified_overlay.csv`）与 `cpl_jlcpcb.csv`（76 行，已按 `cpl_orientation_audit` 校准旋转偏置），并在下单预览重点核对 `U1` 1 脚、`U2` SOT-89-3、`D_FLY`/`D_OR_USB`/`D_OR_AUX`/`D_BZ`/`D_TVS` 阴极条、`D_CLAMP`（BAT54S 180°）及 5 颗 LED（**Pad 1 = 阴极**）方向

### 4.2 焊接与冷态检查（通电前必做）
- [ ] 确认 `U1`（`STM32F103C8T6` LQFP-48）无桥连、无虚焊、无偏移
- [ ] 确认 `U2`（`BCT2014EJR33-TR` SOT-89-3）、`Q1`/`Q2`（`AO3400A`）、`D_CLAMP`（`BAT54S`）焊接方向正确
- [ ] 确认 `D_FLY`/`D_OR_USB`/`D_OR_AUX`（`SS34`）、`D_BZ`（`SS14`）、`D_TVS`（`SMBJ6.0A`）极性丝印条与本体白杠一致
- [ ] 确认 5 颗 LED 极性（**Pad 1 = 阴极，对应丝印阴极条**）无反焊；确认 `R_LED_PWR`/`R_LED_AUTO` 为 `220 Ω`、`R_LED_RUN` 为 `330 Ω`
- [ ] 确认 `J_USB`（`TYPE-C-31-M-12` `C165948`）金属外壳 4 个槽孔焊脚与板边对齐（插口悬出板边 0.45 mm），12 个贴片引脚无连锡
- [ ] 确认 7 个插件接口（`J_PWR_5V` 与 `J_PUMP` 为防呆 `JST-XH 2P`、`J_SOIL`、`J_UART`、`J_OLED`、`J_SWD`、`BZ1`）焊点饱满无虚焊；特别核对 `J_OLED` 线序：`1=GND, 2=3V3, 3=SCL, 4=SDA`
- [ ] 万用表二极管/蜂鸣档冷测：`5V_RAIL-GND`、`3V3-GND`、`3V3_A-GND`、`USB_VBUS-GND`、`AUX_5V-GND` 均无短路
- [ ] 使用洗板水/无水乙醇清理助焊剂残留并彻底晾干

---

## 五、SWD 烧录、干湿标定与实物联调 Checklist

### 5.1 首次上电与固件烧录
- [ ] 断开水泵、蜂鸣器与传感器，先用可调直流电源（5.0 V / 限流 200 mA）接 `J_PWR_5V`（JST-XH 防呆插座，注意正负丝印）上电，确认 `LED_PWR` 绿灯点亮，实测 `5V_RAIL` ≈ **4.70～4.75 V**（经 `D_OR_AUX` SS34 正向压降后）、`3V3`/`3V3_A` ≈ **3.30 V**
- [ ] 若同时插入 USB-C 与辅助 5 V，验证两路之间无倒灌（未接入电源端电压接近 0 V）；验证辅助 5 V 意外反接不会损伤主板（电流 ≈ 0 mA）
- [ ] ST-Link V2 连接 `J_SWD`：`1=3V3, 2=SWDIO, 3=SWCLK, 4=GND`（切勿同时用 ST-Link 与外部电源给 3.3 V 冲突供电）
- [ ] 烧录 `firmware/build/stm32_auto_watering.hex`（或 `.bin` 至 `0x08000000`），校验通过后复位
- [ ] 观察板载 `LED_RUN`（`PC13`）绿灯以 **1 Hz** 稳定闪烁（500 ms 翻转）
- [ ] 接入 OLED12864 模块，确认在默认 **100 kHz I2C1** 页寻址模式下正常点亮且显示 `REF:` 主界面（无雪花/无反装/无黑屏）
- [ ] CH340G USB-TTL 接 `J_UART`（板 TX → 模块 RX，共地 GND；`PA10` 为 RX 上拉空闲，当前固件为 TX-only 遥测），打开串口助手（`115200, 8N1`），确认每秒输出 1 行 16 列 CSV 数据

### 5.2 电容式传感器干湿双点标定
- [ ] 将电容探头套设热缩管或外壳保护顶部电子区，严禁将 TLC555 电路板浸入水或埋入湿土
- [ ] 接入 `J_SOIL`（`1=3V3, 2=SOIL_RAW, 3=GND`），长按 `SET` 1 s 进入设置菜单（注意：**无操作 60 s 自动放弃退出不保存**）
- [ ] 切至 `MENU_CAL_DRY`（`CalDry`）：将探头擦干置于干燥空气/风干土中，待 `filt_adc` 稳定后短按 `UP` 捕获干点码值（故障区 ≤ 50 / ≥ 4045 将被固件自动拒收）
- [ ] 切至 `MENU_CAL_WET`（`CalWet`）：将探头垂直插入标定线以内的饱和湿土（或充分湿润海绵至刻度线），待稳定后短按 `UP` 捕获湿点码值（需满足 `|dry - wet| >= 100`）
- [ ] 切至 `SAVE&EXIT`，短按 `UP` 追加写入片内 Flash 第 63 页磨损均衡槽位（28×36 B，`seq/~seq` + CRC16）；断电 10 s 后重上电，验证标定值与上下限不丢失

### 5.3 带水运行与安全保护验收
- [ ] 确认储水容器水位低于花盆滴灌出水口（或加装防虹吸孔），出水口距传感器至少 3～5 cm
- [ ] 连接水泵至 `J_PUMP`（JST-XH 2P），短按 `MANUAL` 测试手动启停（确认 `LED_PUMP` 黄灯同步亮灭），再测试不按停等待 **15 s** 自动强停
- [ ] 使用示波器探头（短接地弹簧）测量 `Q1` 漏极关断瞬态电压及开启电流，核实 `SS34` 续流钳位（仿真 ≈ 5.30 V）与 `10 Ω + 10 nF` RC 阻尼无明显尖峰振荡
- [ ] 放入干土验证自动间歇补水：观察开机 **8 样本预热** 后是否按 **`pulse=5 s / soak=15 s`** 循环运行直至达到上限 70% 自动停泵且无托盘溢水
- [ ] 验证偏干告警两级控制：低湿时**短按 `UP`** 触发当次临时静音（`ALM:MUT`，仅 RAM，湿度回升至 `low_th+3%` 自动恢复）；**长按 `UP`**（或正常湿度下短按 `UP`）切换持久开关 `ALM:ON/OFF`（写 Flash）；验证故障/超时蜂鸣器始终强制报警
- [ ] 故障演练：自动浇水期拔出 `J_SOIL`（得益于 `R_SOIL_PU 1 MΩ` 上拉，ADC 确定性拉升至故障高段）确认 **0.5 s** 内强停报错；在干跑超时测试累计 **30 s** 锁定后短按 `DOWN` 人工解除，确认有 **2 s 稳定保持期** 不立即误启
- [ ] 按 `04_毕业设计论文.md` 第 5.4 节空白表如实填写全部实测数据（勿修改历史仿真参考值）

---

## 六、常见故障速查表

| 现象 | 可能原因 | 排查方法 |
| :--- | :--- | :--- |
| 上电 `LED_PWR` 不亮 | `F1`/`F2` PTC 跳闸 / `D_OR_*` 反接 / 焊错短路 | 测 `USB_VBUS`/`AUX_5V`/`5V_RAIL`/`3V3` 对地阻值与二极管压降 |
| `LED_RUN` 不闪 | 晶振未起振 / `BOOT0` 悬空 / LED 极性反焊 | 检查 `Y1` 旁 `33 pF` 电容、`BOOT0=GND`、`LED_RUN` Pad 1 阴极方向 |
| OLED 黑屏 | `J_OLED` 线序反接 / 模块地址非 `0x3C` | 核对 `GND/3V3/SCL/SDA` 顺序（注意部分模块 VCC/GND 对调！）；查看串口总线恢复提示 |
| 湿度恒显示 `---%` | `ERR:SENSOR OPEN/VDD`（含 `1 MΩ` 上拉触发）/ `SHORT` / 标定跨度 `<100` | 检查 `J_SOIL` 电压与串口 `filt_adc`，重新双点标定（恢复需连续 5 次落入 `95..3995`） |
| 菜单保存提示 `ERR:FLASH SAVE FAIL` | Flash 页异常 / 供电电压过低 | 检查 `3V3` 是否稳定在 `3.30 V ± 2%`，重试保存并观察串口返回码 |
| 水泵不转但黄灯亮 | 水泵卡滞 / 接触不良 / 供电流不足 | 检查 USB 适配器是否 ≥ 5 V/2 A，测 `J_PUMP` 端压降与 `5V_RAIL` 跌落 |
| 水泵停转后 MCU 复位 | `D_FLY` 虚焊或方向反接 | 立即断电检查 `SS34`、`R_SNUB/C_SNUB` 与母线 `22 μF` 储能电容 |
