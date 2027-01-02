# STM32F103C8T6 Firmware Deep Review (`projects/stm32_auto_watering`)

- **Reviewer**: `fw-reviewer` (independent read-only audit)
- **Date**: 2027-01-02
- **Target**: `projects/stm32_auto_watering/firmware/*`, `sim/run_sil_experiments.py`, cross-checked against `artifacts/hardware/netlist.json` and `firmware/build/stm32_auto_watering.elf`
- **References**: ST **RM0008 Rev 21** (STM32F103xx Reference Manual), ST **DS5319** (STM32F103x8/xB Datasheet), ST **PM0056** (Cortex-M3 Programming Manual), Solomon Systech **SSD1306 Rev 1.1**
- **Overall Verdict**: **CONDITIONAL PASS — fix 4 HIGH defects before bringing up physical hardware** (0 CRITICAL, 4 HIGH, 9 MEDIUM, 5 LOW; **18 total**)

| Severity | Count | Defect IDs |
| --- | :---: | --- |
| **CRITICAL** | 0 | — |
| **HIGH** | 4 | `FW-001`, `FW-002`, `FW-003`, `FW-004` |
| **MEDIUM** | 9 | `FW-005`–`FW-013` |
| **LOW** | 5 | `FW-014`–`FW-018` |

---

## 1. Verified Clean Items (RM0008 Rev 21 / DS5319 / ELF)

| Subsystem | Verification & Exact Math | Status |
| --- | --- | --- |
| **Flash / RAM Layout** | `stm32f103c8.ld`: `FLASH` = `63K` (`0x08000000`–`0x0800FBFF`, **14,488 B / 22.46%** used); `FLASH_CFG` = `1K` Page 63 (`0x0800FC00`–`0x0800FFFF`); `RAM` = `20K` (`0x20000000`–`0x20004FFF`, `.data` 12 B + `.bss` 1,036 B = **1,048 B**, `_estack = 0x20005000`). Worst-case static call stack: `main` (280 B) + `oled_render_ui` (68 B) + `oled_draw_char` (36 B) + `SysTick` (32 B) < 500 B << `1,024 B` `_Min_Stack_Size`. | PASS |
| **libc / FPU / `-nostartfiles`** | `arm-none-eabi-readelf -h` confirms `Flags: 0x5000200` (soft-float ABI, zero FPU instructions). `stm32_auto_watering.map` confirms `libc_nano.a` pulls ONLY `memset`, `memcpy`, and `memcmp` (no `malloc`, `printf`, `_sbrk`, or `__aeabi_d*`). | PASS |
| **Vector Table Count** | `.isr_vector` = `236 B` = `59` words (16 core + 43 medium-density IRQs `WWDG`..`USBWakeUp`), matching RM0008 Table 63. (`Default_Handler` Thumb-bit defect tracked in `FW-002`.) | PARTIAL |
| **RCC / Flash WS (72 MHz path)** | `FLASH->ACR = (1UL<<4)\|0x02UL` (`PRFTBE=1`, `LATENCY=010`, 2 WS for 48–72 MHz). `RCC->CFGR` sets `HPRE=/1` (72 MHz), `PPRE1=/2` (36 MHz max), `PPRE2=/1` (72 MHz), `ADCPRE=/6` (12 MHz ≤ 14 MHz), `PLLSRC=HSE`, `PLLMUL=0111` (×9 = 72 MHz). `SysTick->LOAD = 71999`, `CTRL = 0x07` (1 kHz). (Fallback bugs tracked in `FW-009`.) | PARTIAL |
| **Pinout vs `netlist.json`** | All 16 signal pins match 1-to-1: `PC13`(2) `LED_RUN`, `PA0`(10) `SOIL_ADC`, `PA1`(11) `PUMP_CTRL`, `PB0`(18) `BUZZER_CTRL`, `PB1`(19) `LED_DRY`, `PB10`(21) `LED_AUTO`, `PB12..15`(25..28) `KEY_SET/UP/DOWN/MANUAL`, `PA9/10`(30/31) `UART_TX/RX`, `PA13/14`(34/37) `SWDIO/SWCLK` (kept enabled via default `SWJ_CFG=000`), `PB6/7`(42/43) `OLED_SCL/SDA`. | PASS |
| **GPIO Safe Boot & `PC13`** | `GPIOA->BRR` (`PA1=0`), `GPIOB->BRR` (`PB0=0`), `GPIOB->BSRR` (`PB1=1, PB10=1, PB12..15=1`), `GPIOC->BSRR` (`PC13=1`) execute **before** `CRL`/`CRH` output enable. `PC13` is `0x2U` (2 MHz GP-PP) sinking `(3.3 - 2.0)/1k ≈ 1.3 mA` ≤ **3 mA** DS5319 backup-domain limit. | PASS |
| **ADC1 Core Config** | Base `0x40012400`, register offsets exact (RM0008 Ch 11.12). `SMPR2 = 0x7` (239.5 cycles → `t_conv = (239.5+12.5)/12 MHz = 21.0 µs`; max `R_AIN ≈ 256 kΩ` ≫ `R_ADC = 1 kΩ`). `t_STAB` nop loop ≈ 55 µs ≫ 1 µs min. `SQR1=0`, `SQR3=0`, `EXTSEL=111`, `EXTTRIG=1`. (Timeout wrap tracked in `FW-001`.) | PARTIAL |
| **USART1 Baud Rate** | `BRR = (72e6 + 57600)/115200 = 625 = 0x0271` (`USARTDIV = 39.0625`, **0.00%** error). At 8 MHz HSI: `BRR = 69 = 0x0045` (`115942 bps`, **+0.64%** error). | PASS |
| **IWDG Window** | `PR=4` (`/64`), `RLR=1250`. Across DS5319 LSI range (30–60 kHz): `T = 64 × 1251 / f_LSI` = **1.334 s** (60 kHz) / **2.002 s** (40 kHz) / **2.669 s** (30 kHz). | PASS |
| **Flash Keys & Struct** | `KEYR = 0x45670123`, `0xCDEF89AB` exact (RM0008 Ch 3.7). `watering_config_t` = **28 B** (14 halfwords), `offsetof(crc16) = 24 B`, compile-time even-size assert present, `config_validate()`/`config_sanitize()` free of `uint8_t` underflow (`high_th ≥ 10`). | PASS |
| **Tick Wrap & Math Safety** | `main.c` uses unsigned 32-bit `(now - t_*) >= PERIOD_*` (49.7-day wrap safe). `soil_sensor_map_adc()` enforces `span ≥ 100` (no div-by-zero; max `num×1000 + span/2 = 4,096,047` ≪ `INT32_MAX`). `oled_render_ui()` fits 128×64 (`MENU_CAL_DRY` = 20 chars = 120 px; row `i=4` ends at `y=54 < 56`) with bounds-checked `append_str`/`append_u32`. `sil_step_result_t` ABI size is 40 B on both C and Python `ctypes`. | PASS |

---

## 2. Detailed Defect Findings

### HIGH Defects (Fix Before Hardware Bring-Up)

#### `FW-001` [HIGH] — `timeout-- > 0UL` Post-Decrement Wraparound Inverts All Polling Timeouts
- **Location**: `firmware/Core/Src/stm32f103_hw.c`: `hw_adc_read_soil()` (L301–305), `hw_i2c_write()` (L325–372), `flash_wait_busy()` (L432–434)
- **Root Cause**: When a polled hardware flag never sets and `timeout` reaches `0UL`, `(timeout-- > 0UL)` evaluates `0 > 0` (false) **and still decrements `timeout` to `0xFFFFFFFFUL`**. Subsequent checks for `timeout == 0UL` are false and `timeout > 0UL` is true! Conversely, if the flag sets on the exact final iteration (`timeout == 1 → 0`), the function falsely reports timeout.
- **Confirmed in ELF Disassembly (`stm32_auto_watering.elf`)**:
  ```asm
  ; flash_wait_busy() inlined into hw_flash_erase_page()
  08000bea: 3b01      subs  r3, #1        ; 0 -> 0xFFFFFFFF (C=0, borrow)
  08000bec: d317      bcc.n 08000c1e      ; jumps to 08000c1e: movs r0, #0  (RETURNS SUCCESS!)

  ; hw_i2c_write() BTF wait
  08000a78: 3a01      subs  r2, #1        ; 0 -> 0xFFFFFFFF
  08000a7a: d319      bcc.n 08000ab0      ; jumps to 08000ab0: mov r0, r3 (r3==0, RETURNS SUCCESS!)
  ```
- **Impact**:
  - `flash_wait_busy()` returns `0` on Flash timeout (proceeds to program an unerased page).
  - `hw_i2c_write()` skips `hw_i2c_recover()` on `BUSY`/`SB` timeout, ignores `ADDR`/`TXE` timeouts, and returns `0` on `BTF` timeout.
  - `hw_adc_read_soil()` returns stale `ADC1->DR` instead of the intended `4095U` fault sentinel — masking a stuck ADC and allowing auto-watering to continue on frozen data.
- **Recommended Patch**:
  ```c
  while (((FLASH->SR & (1UL << 0)) != 0UL)) {
      if (timeout == 0UL) {
          return -1;
      }
      timeout--;
  }
  return 0;
  ```
  Apply the same pattern to `hw_adc_read_soil()` (return `4095U` on timeout) and all five loops in `hw_i2c_write()`.
- **Test to Add**: Mock-register host tests where each polled flag stays stuck (must return `-1` / `4095U`) and where it transitions on the final iteration (must return `0` / valid `DR`).

---

#### `FW-002` [HIGH] — All 43 External IRQ Vectors Have Thumb Bit `LSB = 0` (`0x08003350`)
- **Location**: `firmware/Core/Src/startup_stm32f103c8.s:59-62`, `.isr_vector` entries L87–129 (`WWDG`..`USBWakeUp`)
- **ELF Evidence**:
  ```text
  $ arm-none-eabi-readelf -s stm32_auto_watering.elf | grep Handler
  181: 08003351  2 FUNC   WEAK   DEFAULT  2 HardFault_Handler
  183: 08000671 16 FUNC   GLOBAL DEFAULT  2 SysTick_Handler
  224: 08003350  2 NOTYPE GLOBAL DEFAULT  2 Default_Handler   <-- EVEN!
  ```
  Binary dump of `.isr_vector`: 43 of 43 external IRQ vectors (`0x08000040`–`0x080000EB`) store `0x08003350` (bit 0 = `0`). Core exceptions only got `0x08003351` because lines 131–148 used `.thumb_set`.
- **Impact**: On Cortex-M3, invoking an exception vector with `LSB = 0` raises an `INVSTATE` UsageFault, escalating to HardFault (spinning until IWDG reset) instead of trapping cleanly in `Default_Handler`.
- **Recommended Patch**:
  ```asm
      .section .text.Default_Handler,"ax",%progbits
      .type Default_Handler, %function
      .thumb_func
  Default_Handler:
  Infinite_Loop:
      b     Infinite_Loop
      .size Default_Handler, .-Default_Handler
  ```
- **Test to Add**: Post-build CI check decoding `.isr_vector` and asserting `(vec & 1) == 1` for every non-zero entry at index `>= 1`.

---

#### `FW-003` [HIGH] — Missing 9-SCL-Pulse + STOP I2C1 Bus Recovery
- **Location**: `firmware/Core/Src/stm32f103_hw.c:309-312` (`hw_i2c_recover()`), `hw_init()` (L205)
- **Finding**: `hw_i2c_recover()` only calls `i2c1_init()`, which toggles `APB1RSTR` and `I2C1->CR1.SWRST`. That resets only the STM32 peripheral — **not** an SSD1306 slave holding `SDA` low after an interrupted transaction (e.g., reset, brownout, or EMI glitch). `I2C1->SR2.BUSY` remains stuck at `1` permanently. Combined with `FW-001`, every 200 ms OLED retry spins through multiple 20,000-iteration loops (`> 500 ms` at 72 MHz; `> 4 s` at 8 MHz HSI, exceeding the **1.334 s** worst-case IWDG window and causing reset loops).
- **Recommended Patch**: Before `i2c1_init()` (and on boot if `SDA` reads `0`): disable `PE`, configure `PB6`/`PB7` as GP open-drain 2 MHz (`0x6U`), drive `SDA` high, clock up to 9 `SCL` pulses (5 µs low/high) exiting early once `PB7` reads `1`, generate a manual `STOP` (`SDA` low → `SCL` high → `SDA` high), restore `PB6`/`PB7` to `AF_OD` (`0xFU`), then call `i2c1_init()`. Also back off OLED reconnect attempts to every 1–2 s instead of every 200 ms.
- **Test to Add**: Mock-GPIO recovery test (SDA stuck for 3 pulses, SDA stuck >9 pulses); bench test shorting SDA to GND across MCU reset.

---

#### `FW-004` [HIGH] — Pump Activates During Startup / Unplugged Floating Sensor Window
- **Location**: `firmware/Core/Src/main.c:79-88, 112-127`, `soil_sensor.c:129-174`, `artifacts/hardware/netlist.json` (`J_SOIL`/`SOIL_RAW`/`SOIL_ADC`)
- **Finding**:
  1. `main.c:79` seeds only 1 ADC sample at boot. Because `SOIL_FAULT_DEBOUNCE_CNT = 5` (500 ms), a disconnected (`4095`) or shorted (`0`) probe produces `moisture_x10 = 0` with `sensor.fault = SOIL_FAULT_NONE` for the first **400 ms**. At `t = 100 ms`, `watering_fsm_step()` starts the pump (`PA1 = 1`) for ~400 ms on every boot until sample #5 trips `FAULT_SENSOR_OPEN`/`SHORT`.
  2. Per `netlist.json`, `SOIL_RAW` / `SOIL_ADC` has **no external pull-up or pull-down resistor** (`J_SOIL.2 → R_ADC(1k) → SOIL_ADC`, `C_ADC=100nF`, `BAT54S` clamp only). An unplugged connector can float anywhere in `3100..4044` LSB, mapping to `0%` moisture with **no fault** and running auto-watering up to `auto_max_total_sec` (30 s).
- **Recommended Patch**:
  - **Firmware**: Inhibit auto-watering entry in `STATE_IDLE` until the filter is primed (`sensor.med_count >= SOIL_MEDIAN_WINDOW`, i.e., 800 ms) and `sensor.fault == SOIL_FAULT_NONE`.
  - **Hardware rev**: Add a `1 MΩ` pull-up from `SOIL_RAW` to `3V3` so an unplugged sensor deterministically rails to `4095` (`FAULT_SENSOR_OPEN`).
- **Test to Add**: Unit/SIL test booting with `raw_adc = 4095` and `raw_adc = 0` from tick 0: assert `pump_on == 0` continuously.

---

### MEDIUM Defects

#### `FW-005` [MEDIUM] — Flash Page 63 Error Flags Ignored, Single-Slot Erase Wear & Tear Window, Discarded Save RC
- **Location**: `stm32f103_hw.c:460-473, 490-512`, `flash_storage.c:289-308`, `main.c:134-137`
- **Finding**:
  - `hw_flash_erase_page()` and `hw_flash_write_halfwords()` clear `PGERR` (bit 2), `WRPRTERR` (bit 4), and `EOP` (bit 5) before starting, but never inspect `PGERR`/`WRPRTERR` after `BSY` clears nor clear `EOP`.
  - `flash_storage_save()` erases the entire 1 KB Page 63 (`0x0800FC00`) and writes only 28 B at offset `0` on every `KEY_UP` or `KEY_DOWN` press — leaving 996 B unused, exposing a 20–40 ms power-loss tear window that silently reverts user calibration to defaults, and burning STM32F103's 10,000-cycle `N_END` endurance (DS5319 Table 31) 36× faster than needed.
  - `main.c:135` ignores `(void)flash_storage_save(&fsm.cfg);` with no UART warning or OLED indicator on failure.
  - `flash_wait_busy()` `100,000` loops ≈ 8.3 ms at 72 MHz (relies solely on single-bank Flash fetch stall during `t_ERASE` = 20–40 ms), and `cpsid i` drops ~20–40 ms of SysTick interrupts per save.
- **Recommended Patch**: Check `FLASH->SR & ((1UL<<2)|(1UL<<4))` and clear `EOP` after each op; implement append-only 36-slot wear leveling with a monotonic `seq` counter inside Page 63; surface save failures via UART/OLED; raise timeout to `1,000,000` loops (~80 ms) as defense-in-depth.
- **Test to Add**: Inject erase/write failure (`-1`), simulate mid-record torn write, and mock `PGERR`/`WRPRTERR`.

#### `FW-006` [MEDIUM] — Asymmetric Fault Recovery & Filter Contamination by Fault Samples
- **Location**: `firmware/Core/Src/soil_sensor.c:136-174`
- **Finding**: Asserting `OPEN_VDD`/`SHORT_GND` takes 5 consecutive samples (500 ms), but clearing takes **1 valid sample** (L167–174), allowing chatter on loose wiring. Furthermore, fault-rail samples (`0` or `4095`) are inserted into `med_buf`/`ma_buf` (L136–152), leaving `filtered_adc` poisoned near `4095` (`0%` moisture) for 400–800 ms after recovery — triggering a spurious pump-ON pulse even in wet soil.
- **Recommended Patch**: Require 5 consecutive healthy samples inside hysteresis margins (`raw > 95 && raw < 3995`) to clear a fault; skip inserting faulted raw samples into `med_buf`/`ma_buf` (or re-seed on recovery).
- **Test to Add**: Test alternating `4040`/`4050` chatter and recovery directly into wet ADC (`1500`) without transient `0%` pump pulse.

#### `FW-007` [MEDIUM] — `"UP:MUTE"` Persistently Disables Critical Fault & Timeout Alarms in Flash
- **Location**: `watering_fsm.c:39-44, 420-430`, `oled_ssd1306.c:503`
- **Finding**: Pressing `KEY_UP` during `ALERT:DRY  UP:MUTE ` writes `cfg.dry_alarm_enabled = 0` permanently to Flash rather than muting the current episode. Line 422 also gates `STATE_FAULT_TIMEOUT`, `FAULT_SENSOR_OPEN`, `FAULT_SENSOR_SHORT`, and `FAULT_CAL_INVALID` buzzers on `dry_alarm_enabled != 0U`, so muting a dry alert permanently silences safety-critical fault alarms across reboots.
- **Recommended Patch**: Use a RAM-only `dry_alert_muted` flag (auto-cleared when moisture rises above `low_th + 3%`) for `"UP:MUTE"`, and never let dry-alert mute silence hardware-sensor or dry-pump timeout alarms.
- **Test to Add**: Verify mute clears automatically on recovery and fault buzzers still sound when `dry_alarm_enabled == 0`.

#### `FW-008` [MEDIUM] — SSD1306 Addressing-Mode Mismatch & Out-of-Spec `VCOMH = 0x40`
- **Location**: `firmware/Core/Src/oled_ssd1306.c:163, 169, 202-208`
- **Finding**: `init_seq` sets Horizontal Addressing Mode (`0x20 0x00`), yet `oled_flush()` sends Page Addressing commands (`0xB0+page`, `0x00`, `0x10`) which per SSD1306 Rev 1.1 §10.1.3 are valid **only** in Page Addressing Mode (`0x20 0x02`). Any dropped byte permanently shifts subsequent frames. Separately, `0xDB 0x40` sets an undocumented `VCOMH` value (datasheet defines only `0x00`, `0x20`, `0x30`).
- **Recommended Patch**: Switch `0x20, 0x00` → `0x20, 0x02` (or keep Horizontal mode and issue `0x21 0x00 0x7F` + `0x22 0x00 0x07` per frame), and change `0xDB, 0x40` → `0xDB, 0x30`.
- **Test to Add**: Host I2C-packet spy verifying SSD1306 init sequence matches `oled_flush()` addressing mode and valid `VCOMH`.

#### `FW-009` [MEDIUM] — Clock Fallback Overclocks I2C1 to `444.4 kHz` & Leaves Stale `RCC->CFGR`
- **Location**: `firmware/Core/Src/stm32f103_hw.c:52-71, 163`
- **Finding**:
  - At 8 MHz HSI fallback, `8_000_000 / (3 × 400_000) = 6.67` truncates to `CCR = 6` → **`SCL = 444.4 kHz`** (11% above 400 kHz Fm limit!).
  - If `HSERDY` succeeds but `PLLRDY` times out (L52–66), `PPRE1=/2` (`4 MHz` actual APB1, vs `g_apb1_hz = 8 MHz`), `ADCPRE=/6`, `FLASH->ACR=2 WS`, `HSEON=1`, and `PLLON=1` remain latched.
  - Lines 59–64 set `g_sysclk_hz = 72 MHz` unconditionally even if `SWS == 0x8UL` times out.
- **Recommended Patch**: Use ceiling division: `ccr_val = (g_apb1_hz + 1199999UL) / 1200000UL;` (`30` @ 36 MHz = 400.0 kHz; `7` @ 8 MHz = 381.0 kHz). Check `SWS == 0x8UL` after wait; on PLL/SWS fallback reset `RCC->CFGR` prescalers/SW to HSI, restore `FLASH->ACR = (1UL<<4)`, and disable `PLLON`/`HSEON`.
- **Test to Add**: Mock-register tests for 72 MHz HSE, HSE-fail HSI, and PLL-fail HSI paths.

#### `FW-010` [MEDIUM] — 400 kHz I2C Rise-Time Margin with `4.7 kΩ` Pull-Ups
- **Location**: `stm32f103_hw.c:167-169`, `artifacts/hardware/netlist.json` (`R_SCL`, `R_SDA` = `4.7 kΩ`)
- **Finding**: `t_r(30–70%) = 0.8473 × R_p × C_bus`. With single `4.7 kΩ` pull-ups: 99.6 ns @ 25 pF, 199.1 ns @ 50 pF, **398.2 ns @ 100 pF** (exceeds 300 ns Fm limit whenever `C_bus > 75.3 pF`). Offboard OLED wires + header + PCB often reach 50–100 pF unless the OLED module adds parallel onboard pull-ups.
- **Recommended Patch**: Scope-check `t_r(30–70%) ≤ 300 ns` with the actual OLED attached; if borderline, change `R_SCL`/`R_SDA` to `2.2 kΩ` or add a 100 kHz Standard-Mode option (`CCR = 180`, `TRISE = 37` @ 36 MHz).
- **Test to Add**: Scope rise-time capture and 100× pump-switching EMI I2C stress test.

#### `FW-011` [MEDIUM] — I2C1 `BTF` Wait Ignores `AF`, Missing `BERR`/`ARLO`/`OVR`, RMW `SR1` Clear
- **Location**: `firmware/Core/Src/stm32f103_hw.c:345-372`
- **Finding**: Line 369 waits on `BTF` without polling `AF` (full timeout spin on final-byte NACK). `BERR` (bit 8), `ARLO` (bit 9), and `OVR` (bit 11) are never checked or cleared on pump EMI glitches. Lines 348/360 use RMW `I2C1->SR1 &= ~(1UL<<10)` rather than direct write-0 mask `I2C1->SR1 = ~(1UL<<10)` (`rc_w0` per RM0008).
- **Recommended Patch**: Check `AF | BERR | ARLO | OVR` across `ADDR`/`TXE`/`BTF` waits, clear flags with direct write-0 mask, send `STOP`, and invoke `hw_i2c_recover()` on `BERR`/`ARLO`.
- **Test to Add**: Mock-register I2C tests for final-byte NACK and mid-transfer `BERR`/`ARLO`.

#### `FW-012` [MEDIUM] — Fixed `dt_ms` Under Blocking OLED Flush, Debounce Bypass Risk & Dropped Key Slot
- **Location**: `main.c:100-109, 118-127, 141-149`, `key_driver.c:38-41`
- **Finding**: Full `oled_flush()` sends `1,224 B` across 88 START/STOP transactions (~28.2 ms wire time ≈ **33–38 ms** blocking) every 200 ms. Passing constant `PERIOD_KEY_MS = 10` makes debounce and 1.0 s long-press run **15–20% slower** in real time. Simply passing actual `dt_ms` without hardening `key_driver.c:40` (`k->debounce_ms = dt_ms;`) would bypass debounce on any single `≥ 20 ms` stall! Also single-slot `pending_key_evt` silently overwrites a second event inside a 100 ms FSM window.
- **Recommended Patch**: Flush 1 OLED page per loop tick (~4 ms max jitter), pass actual elapsed `dt_ms`, require `≥ 2` consecutive matching samples in `key_driver_update()` regardless of `dt_ms`, and replace `pending_key_evt` with a 4-entry FIFO.
- **Test to Add**: Single `35 ms` glitch test in `key_driver_update()` (must not fire press/short); dual-key rapid queue test.

#### `FW-013` [MEDIUM] — No Settings-Menu Timeout & Instant Pump Restart on `FAULT_AUTO_TIMEOUT` Clear
- **Location**: `firmware/Core/Src/watering_fsm.c:24-37, 46-51, 83-239, 331-346`
- **Finding**: (1) Abandoning the settings menu leaves auto-watering disabled indefinitely (no inactivity cancel timeout). (2) In `STATE_FAULT_TIMEOUT`, pressing `KEY_DOWN` clears the fault to `STATE_IDLE` in `handle_menu_event()` and then `switch (ctx->state)` (L331) executes on the **same tick**, immediately turning the pump ON while the tank may still be empty.
- **Recommended Patch**: Add a 60 s menu inactivity auto-cancel back to `MENU_NORMAL`; skip the `STATE_IDLE → STATE_AUTO_WATERING` transition on the same tick that clears `STATE_FAULT_TIMEOUT`.
- **Test to Add**: Menu 60 s auto-cancel test; fault-clear test asserting `pump_on == 0` on clearing tick.

---

### LOW Defects

- **`FW-014` (`stm32f103_hw.c:184-192`)**: `hw_iwdg_init()` omits polling `IWDG->SR == 0` (`PVU`/`RVU`) before final `KR = 0xAAAA` (RM0008 Ch 19.3.2).
- **`FW-015` (`stm32f103_hw.c:115, 181, 375-381`)**: `PA10` (`USART1_RX`) is floating (`0x4U`) with `RE=1` enabled though RX is unused (noise latches `FE`/`NE`/`ORE`); use pull-up `0x8U` + `ODR=1` or disable `RE`. Also `hw_uart_putc()` writes `DR` even on `TXE` timeout.
- **`FW-016` (`stm32f103_hw.c:84, 126, 154, 175, 139-146, 273`)**: Add dummy reads of `RCC->APB2ENR`/`APB1ENR` after enabling peripheral clocks; propagate `RSTCAL`/`CAL` timeout fault; use `BSRR`/`BRR` instead of non-atomic `GPIOC->ODR ^=`; optionally enable `CSSON` (`RCC->CR` bit 19).
- **`FW-017` (`sim/run_sil_experiments.py:388, 659, 790-797`, `firmware/tests/test_firmware.c`)**: SIL is honestly disclaimed and runs real compiled C core, and 91/91 host assertions pass; however, Exp 2 & 3 clip raw ADC to `[60, 4035]` (skipping fault bands), omit `SHORT_GND`/`CAL_INVALID`/in-`SOAK` aborts and `tau_inf` soil-type sweeps, and bypass `key_driver.c`/`flash_storage.c`/I2C jitter. (In Exp 3, `min_moisture_pct = 30.36%` triggers watering via Gaussian noise dipping below `30.0%` without entry debounce.) `test_firmware.c` misses Flash failure injection, `SHORT_GND`/`CAL_INVALID`/in-`SOAK` aborts, fault chatter, boot-open-sensor, `dt_ms ≥ 20 ms` key debounce, fault buzzer when `dry_alarm_enabled == 0`, menu `SOAK`/`AUTO_MAX`/`MANUAL_MAX` bounds, OLED fault banners, and `-fsanitize=address,undefined`.
- **`FW-018` (`watering_fsm.c:62-75, 184-218`, `oled_ssd1306.c:446-449`, `key_driver.c:58-64`, `Makefile:60-61`, `sim_bridge.c:70-71`)**: Reject `MENU_CAL_DRY`/`WET` capture when `filtered_adc` is in fault bands (`≤ 50` or `≥ 4045`); document manual override during sensor fault; blank progress bar on sensor fault; optionally add held `UP`/`DOWN` auto-repeat in menu; pass `-g` when assembling `.s`; make `sil_step_result_t`'s 2-byte implicit padding explicit (`reserved[3]` + `_Static_assert`).

---

## 3. Recommended Fix Priority Before PCB Bring-Up

1. **Immediate (blocker-grade firmware hygiene)**: Fix `FW-001` (`timeout--` wraparound), `FW-002` (`Default_Handler` `.type %function`), `FW-003` (9-SCL-pulse I2C recovery + reconnect backoff), and `FW-004` (startup sensor-prime pump inhibit + `1 MΩ` hardware pull-up on rev B).
2. **Before long-run soak testing**: Fix `FW-005` (Flash error checks + append-only Page 63 wear leveling + save error surfacing), `FW-006` (symmetric fault recovery + exclude fault samples from filter), `FW-007` (separate RAM mute from fault alarms), `FW-008` (SSD1306 Page Addressing Mode `0x20 0x02` + `VCOMH 0x30`), `FW-009` (HSI `CCR=7` + PLL-fail cleanup), `FW-011` (`AF`/`BERR`/`ARLO`/`OVR` handling), `FW-012` (1-page cooperative flush + actual `dt_ms` + key FIFO), and `FW-013` (menu timeout + fault-clear pause).
3. **Bench bring-up checks**: Verify `FW-010` (`SCL`/`SDA` rise time `≤ 300 ns` on scope with OLED attached) and fold `FW-014`–`FW-018` into the verification script and host test suite (with `-fsanitize=address,undefined` and `.isr_vector` Thumb-bit check).
