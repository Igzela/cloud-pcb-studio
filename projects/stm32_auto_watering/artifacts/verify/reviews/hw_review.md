# Independent Senior Hardware, PCB & Schematic Review — `stm32_auto_watering`

- **Review date**: 2027-01-02
- **Target**: `projects/stm32_auto_watering/` (70.0 × 50.0 mm, 4-layer `JLC04161H-7628`)
- **Verdict**: **HOLD FOR REVISION** (do **not** fabricate or submit PCBA yet)
- **Defect counts**: **5 CRITICAL | 11 HIGH | 8 MEDIUM | 4 LOW** (28 total)
- **Machine-readable companion**: [hw_review.json](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/verify/reviews/hw_review.json)

> [!CAUTION]
> Although the existing automated gate ([course_design_gate_report.json](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/verify/course_design_gate_report.json)) reports `125/125 passed (0 CRITICAL/HIGH/MEDIUM)`, independent inspection found **5 fabrication-blocking / hardware-damage defects**: a fake placeholder `.kicad_sch`, a fabricated incompatible USB-C footprint, un-isolated dual 5 V backfeed, reversed LED polarity across all 5 LEDs, and `AMS1117-3.3` MLCC ESR/dropout risk.

---

## 1. Visual Inspection Summary (All 8 Images Reviewed via `view_file`)

| Image | Size | Status | Key Visual Findings |
| --- | --- | --- | --- |
| [schematic.png](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/schematic.png) | 4096×2496 | DEFECTS | Outer title collides with `[3]` top border & `3V3`/`3V3_A` stubs; `F1 1.5A PTC` completely overlaps `R_CC1 5.1k`; `D_TVS` crowds diode/wire; `R_BOOT0 10 kΩ` collides with pin `44`; `R_GATE`/`R_BZ_G` cross gate wires/FET bodies; `SWCLK` overlaps `J_SWD`/`ST-Link`; `1u+100n` touches `[1]` right border; 17+ parts replaced by grey footnote text; `PA1`/`PB0` omit net names. |
| [pcb_top.png](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/pcb_top.png) | 1600×1168 | DEFECTS | Zero refdes, pin labels, polarity bars, or board title on silkscreen (only outlines + 4 dots); `J_USB` recessed fake 6-SMD footprint; sparse stitching vias; `5V_RAIL`/`BZ_NEG` routed inside `BZ1` body outline. |
| [pcb_bottom.png](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/pcb_bottom.png) | 1600×1168 | DEFECTS | `B_SilkS.gbr` empty (no back-side pinout labels); `SOIL_ADC` runs parallel to `3V3` at `0.1516 mm` clearance; only 37 total vias (2 GND, 3 `3V3`). |
| [pcb_inner1_gnd.png](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/pcb_inner1_gnd.png) | 1600×1168 | DEFECTS | Gerber pour valid (`%LPD*%` → 50 `%LPC*%` antipads → `%LPD*%` 11 flashes), but solid THT connects (no thermal reliefs) and only 2 GND vias; `.kicad_pcb` zone has `filledPolys=0`. |
| [pcb_inner2_pwr.png](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/pcb_inner2_pwr.png) | 1600×1168 | DEFECTS | Gerber pour valid (`%LPD*%` → 55 `%LPC*%` antipads → `%LPD*%` 6 flashes), but solid THT connects and only 3 `3V3` vias; `.kicad_pcb` zone has `filledPolys=0`. |
| [spice_power.png](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/spice_power.png) | 1656×1116 | CAVEAT | Clean plot (`5V_RAIL` sags 185 mV to 4.815 V @ 0.50 A; `3V3` rests at 3.291 V, pk-pk 7.12 mV), but behavioral `B_REF` LDO misses dropout and MLCC ESR oscillation. |
| [spice_adc_mc.png](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/spice_adc_mc.png) | 1944×828 | PASS w/ NOTE | Theory 1591.55 Hz, MC mean 1594.07 Hz (std 51.17 Hz, range 1477.95–1675.95 Hz). Visual gap at ~1610–1635 Hz is a small-sample (`n=30`, `bins=9`) artifact; nominal curve plotted analytically. |
| [spice_pump_flyback.png](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/spice_pump_flyback.png) | 1692×1152 | CAVEAT | Clean turn-off comparison (102.89 V unclamped vs 5.30 V clamped w/ `SS34`), but zoom window (10.40–12.20 ms) hides `t=0.50 ms` turn-on inrush spike from bare `C_SNUB = 100 nF`. |

**SVG programmatic overlap check** ([schematic.svg](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/schematic.svg)): matplotlib exported all text as glyph `<path>` elements (`<text>=0`, `<path>=304`, `<g>=627`), so naive XML `<text>` checks report zero overlaps. Reconstructing `<g id="text_*">` glyph bounding boxes found **3 confirmed text-text overlaps** (`F1`/`R_CC1`, `R_BOOT0`/`44`, and `text_170`/`text_173` near `J_UART`/`GND`) plus numerous stroke/border crossings matching the visual findings above.

---

## 2. CRITICAL Defects (5)

1. **HW-001 — Placeholder `.kicad_sch` with zero pins/wires** ([stm32_watering.kicad_sch](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/stm32_watering.kicad_sch), [generate_board.py#L1169-L1240](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/hardware/generate_board.py#L1169-L1240)):
   - Audit counts: `(pin = 0`, `(wire = 0`, `(junction = 0`, `(label = 0`, `(power = 0`, `(symbol (lib_id = 71` (all `Device:Component_Generic` rectangles), `(text = 71`, `(global_label = 24` floating disconnected at `y = 215–235 mm`.
   - **Fix**: Emit real multi-pin KiCad 8 symbols with typed pins, orthogonal wires, junctions, power symbols, NC flags, and net-matched labels, verified with `kicad-cli sch erc`.

2. **HW-002 — Fabricated `J_USB` `TYPE-C-31-M-12` footprint + wrong LCSC ref** ([generate_board.py#L466-L481](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/hardware/generate_board.py#L466-L481), [bom.json#L560-L579](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/bom.json#L560-L579)):
   - Uses 6 invented SMD pads (`A1/A4/A5/B5/B4/B1`, pitches `1.60/1.15/0.90 mm`) + 4 round `0.9 mm` drill shell holes (10 pads total), recessed `2.0 mm` inside `x=0` (plug collides with board edge!).
   - Real HRO `TYPE-C-31-M-12` is LCSC **`C165948`** (16P symbol / 18-pad mixed-mount footprint, 20 V / 5 A, `7.35 mm` body depth, slotted shield legs + alignment pegs). `bom.json` L567 mis-references **`C2765186`**, which is actually SHOU HAN `TYPE-C 16PIN 2MD(073)` (5 V / 3 A, different part/land pattern).
   - **Fix**: Lock one part (`C165948` preferred), import its exact 18-pad edge-overhang datasheet footprint, and correct BOM metadata.

3. **HW-003 — Dual 5 V input backfeed & missing reverse-polarity protection** ([netlist.json#L588-L593](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/netlist.json#L588-L593), [generate_board.py#L469-L492](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/hardware/generate_board.py#L469-L492)):
   - `J_USB.A4/B4` and `J_PWR_5V.1` tie directly onto `VBUS_IN` with no Schottky OR-ing diodes, ideal-diode load switch, or jumper. Plugging in both USB-C and an external 5 V supply backfeeds the PC USB port; reversing `J_PWR_5V` applies `-5 V` across `U2`/`D_TVS`.
   - **Fix**: Add dual Schottky OR-ing diodes (e.g., `SS34`/`B5819W` — requires pairing with true LDO per HW-005!), an ideal-diode power mux (`<50 mV` drop), or a 3-pin manual jumper (`JP_PWR`).

4. **HW-004 — Reversed LED polarity across all 5 LEDs** ([generate_board.py#L525-L526](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/hardware/generate_board.py#L525-L526), [cpl_jlcpcb.csv](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/cpl_jlcpcb.csv)):
   - `LED_PWR`, `LED_RUN`, `LED_AUTO`, `LED_DRY`, `LED_PUMP` wire Pad 1 (`-X`) = **Anode** and Pad 2 (`+X`) = **Cathode**, opposite to standard KiCad/JLCPCB diode convention (Pad 1 = Cathode), with `Rotation = 0.0` in `cpl_jlcpcb.csv` and zero cathode silkscreen marks. SMT assembly will mount all 5 LEDs backwards.
   - **Fix**: Swap to Pad 1 = Cathode (`-X`), Pad 2 = Anode (`+X`) (or add `+180°` CPL offset verified in JLCPCB preview) and add cathode silkscreen bars.

5. **HW-005 — `AMS1117-3.3` MLCC ESR instability & dropout margin failure** ([spec_and_dfm.py#L137-L153](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/hardware/spec_and_dfm.py#L137-L153), [generate_board.py#L503-L520](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/hardware/generate_board.py#L503-L520)):
   - Classic `AMS1117-3.3` requires output-cap ESR `~0.3–22 Ω` (22 µF tantalum recommended); `C_OUT = 10 µF` X5R MLCC (`CL21A106KAYNNNE`) + `100 nF` (~10–30 mΩ ESR) risks oscillation.
   - Worst-case dropout `1.1–1.3 V` requires `Vin ≥ 4.60 V`. At `1.0 A` pump stall + `0.15 A` logic (`R_cable=0.25 Ω`, `R_PTC=0.12 Ω`), `5V_RAIL` sags to `~4.57 V` — **already borderline**. Adding dual Schottky OR-ing diodes (`0.35–0.45 V`) pulls `5V_RAIL` to `4.0–4.5 V`, guaranteeing brownout.
   - **Fix**: Replace `U2` with a ceramic-stable, low-dropout 3.3 V LDO (e.g., `AP2112K-3.3`, 600 mA, ~250 mV typ dropout, MLCC-stable), **or** keep `AMS1117-3.3` with a 22 µF tantalum / 1 Ω ESR resistor + P-FET ideal diode or manual jumper (no Schottky OR-ing).

---

## 3. HIGH Defects (11)

- **HW-006 — Zero readable silkscreen text** ([generate_board.py#L822-L833](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/hardware/generate_board.py#L822-L833)): `export_gerbers()` drops all 75 `FpText` items; `F_SilkS.gbr` has only 120 clipped outline segments + 4 dots (zero refdes/pinout/polarity/title), and `B_SilkS.gbr` is empty (`objs=0`).
- **HW-007 — Severe 4-layer plane under-stitching**: Only **2 GND vias** `(31.61,33.6), (30.75,39.7)` (11 total ties w/ PTH) and **3 `3V3` vias** `(24.78,18.76), (29.87,16.93), (18.27,12.43)` (6 ties). `GND` uses 192 surface segments (`328.80 mm`) at **`0.15–0.20 mm` width**! Distance to nearest plane tie: `Q1.2` (1.0 A pump!) **`21.03 mm`**, `C_VDD1.1` **`17.16 mm`**, `C_VDD2.2` **`16.39 mm`**, `C_OUT.2` **`13.96 mm`**, `C_VDD3.2` **`12.95 mm`**, `C_BULK1.2` **`12.74 mm`**, `C_IN.2` **`11.88 mm`**, `U2.1` **`9.03 mm`**, `D_TVS.2` **`8.95 mm`**. Add stitching vias right beside every cap, IC supply/GND pin, `D_TVS.2`, and `Q1.2`/`Q2.2`.
- **HW-008 — Missing symbols on `schematic.png`**: 17+ real parts (`J_PWR_5V`, `C_IN`, `C_IN_HF`, `C_BULK_HF`, `C_OUT_HF`, `C_VDDA_HF`, `R_LED_PWR`, `LED_PWR`, `Y1`, `C_HSE1/2`, `R_RST`, `C_RST`, `SW_RST`, `C_VDD1/2/3`, `R_BOOT1`, `R_SCL/SDA`, `R_LED_PUMP`, `LED_PUMP`, `J_PUMP`, `BZ1`) omitted as plain footnote text; 4 switches and 3 LEDs collapsed into generic un-refdes'd symbols.
- **HW-009 — Schematic overlaps**: Title vs `[3]` box top / `3V3` stubs; `F1` completely overlaps `R_CC1`; `D_TVS` crowds diode/wire; `R_BOOT0` collides with pin `44`; `R_GATE` & `R_BZ_G` cross gate wires/FET bodies; `SWCLK` overlaps `J_SWD`/`ST-Link`; `1u+100n` touches `[1]` border.
- **HW-010 — HSE crystal `C_L` mismatch**: `Y1` (`X50328MSB2GI`, `C115962`) specifies `C_L = 20 pF` in CSV. `C_HSE1 = C_HSE2 = 20 pF` gives `C_L,eff = 10 + C_stray(3–5 pF) ≈ 13–15 pF` (25–35% low). Change to `30–33 pF` C0G 0603.
- **HW-011 — Bare `C_SNUB = 100 nF` without series resistor** ([generate_board.py#L682-L683](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/hardware/generate_board.py#L682-L683)): Discharges directly from 5 V into `Q1` drain at every turn-on (`~100 ns` rise). Remove or replace with RC snubber (`1–10 nF` + `10–22 Ω`).
- **HW-012 — Unverified `cpl_jlcpcb.csv` rotations**: 70/71 rows at `Rotation = 0.0` (`Y1 = 90.0`) with zero JLCPCB feeder Pin-1 offset mapping for `LQFP-48`, `SOT-223`, `SOT-23`, `SMA`, `SMB`, `LED_*`, `SW-*`.
- **HW-013 — Dim green LEDs on 3.3 V** ([bom.json#L490-L512](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/artifacts/hardware/bom.json#L490-L512)): `KT-0805G` (`C2297`) has `Vf = 2.6–3.1 V` @ 5 mA; with `1 kΩ` on 3.3 V, current is only `0.1–0.7 mA`. Reduce `R_LED_PWR`/`R_LED_AUTO` to `220–330 Ω` and `R_LED_RUN` (`PC13`, 3 mA max sink verified in [stm32f103_hw.c#L105](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/firmware/Core/Src/stm32f103_hw.c#L105)) to `330–390 Ω`.
- **HW-014 — Unfilled inner zones & dropped antipad holes in `.kicad_pcb`** ([generate_board.py#L756-L777](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/hardware/generate_board.py#L756-L777)): `filledPolys=0` after `kiutils` save, and L776 drops `gp.interiors` cutouts (would short non-plane vias/PTH if serialized). Refill via `kicad-cli` / `pcbnew` ZoneFiller.
- **HW-015 — `SMBJ5.0A` standoff margin & `F1` placement**: `V_RWM = 5.0 V` leaves zero margin above 5.25 V USB tolerance (`V_BR = 6.4–7.0 V`, `V_C = 9.2 V`); prefer `SMBJ5.5A`/`SMBJ6.0A`. `F1` sits after `J_USB` + `J_PWR_5V` merge (no per-input fault isolation).
- **HW-016 — SPICE blind spots**: Behavioral LDO macro-model hides dropout & ESR oscillation; pump sim hides `t=0.50 ms` `C_SNUB` turn-on inrush; omits `4.75 V` min USB + `1.0 A` stall corner and `BZ1` load.

---

## 4. MEDIUM (8) & LOW (4) Summary

| ID | Sev | Area | Summary & Exact Detail |
| --- | --- | --- | --- |
| HW-017 | MED | SI | `SOIL_ADC` runs parallel to `3V3` on `B.Cu` at `0.1516 mm` clearance (worst-case pair) — increase to ≥`0.50 mm` or GND-guard. |
| HW-018 | MED | DFM | `In1.Cu`/`In2.Cu` solid pad connects (`connectPads yes`, no thermal reliefs) impede hand-soldering THT pads (`J_USB S1–S4`, headers). |
| HW-019 | MED | ADC | `BAT54S` `Vf = 0.40 V @ 10 mA` (~0.30–0.33 V @ 1.4 mA clamp, saved by STM32 `I_INJ = ±5 mA`); `Ir = 2 µA @ 30 V` (higher hot). Note `ADC1->SMPR2 = 239.5` cycles @ 12 MHz (`19.96 µs`) is well configured. |
| HW-020 | MED | I2C | `4.7 kΩ` pull-ups @ 400 kHz (`t_r ≤ 300 ns`) allow `C_bus ≤ 75 pF`; fine on short leads / pulled-up OLED modules, tight on long cables without module pull-ups. |
| HW-021 | MED | Mech | `J_PUMP`/`J_PWR_5V` use unkeyed `PinHeader_1x02_P2.54mm` vs keyed `XH2.54` (2.50 mm pitch!)/`KF2510` in BOM notes; `J_OLED` needs silkscreen against swapped `VCC/GND` variants. |
| HW-022 | MED | Mech | `H1`–`H4` M3 holes (`3.2 mm` drill) have `4.4 mm` courtyards vs `5.5–6.0 mm` M3 screw head OD (actual pads are `5.66–9.62 mm` away today, safe for now). |
| HW-023 | MED | Route | `fastroute` left `3` 90° bends; `OSC_IN`/`OSC_OUT` (`7.54`/`7.52 mm`) neck down to `0.15 mm` w/o GND guard ring; `5V_RAIL`/`BZ_NEG` pass beneath `BZ1` outline. |
| HW-024 | MED | Gate | `course_design_gate_report.json` passed `125/125` because checks lacked `.kicad_sch` connectivity, silkscreen text, SVG overlap, ERC, PDN stitching, and CPL rotation audits. |
| HW-025 | LOW | SPICE | `spice_adc_mc.png` `n=30` bin gap ~1610–1635 Hz; nominal Bode plotted analytically; `3V3` baseline `3.291 V` from `70 mA × 0.12 Ω`. |
| HW-026 | LOW | BOM | Confirm `Y1` `C115962` pad PDF; `D_TVS` `C19077558` blank CSV description; populate verified Extended LCSC codes (e.g., `C165948`) on upload CSV. |
| HW-027 | LOW | DFM | Flat `1.35×` IPC-2152 factor (still ample: `0.80 mm` carries `2.03 A` IPC-2221 ΔT=10°C vs `1.18 A` worst-case). Confirmed `D_BZ` `SS14` `C2480` is `SMA(DO-214AC)` (not SOD-123), matching footprint! |
| HW-028 | LOW | Docs | Net label drift (`BUZZ_CTRL`/`KEY_MAN` vs `BUZZER_CTRL`/`KEY_MANUAL`); pick one surface finish (`ENIG` ¥108 vs `HASL-LF` ¥78). |

---

## 5. Component & Footprint Audit Highlights

- **Verified OK (pinout/dimensions)**: `U1` (`STM32F103C8T6`, `C8734`, LQFP-48 0.5 mm pitch, Pin 1 top-left), `U2` (`AMS1117-3.3`, `C6186`, SOT-223 pin 1=GND, 2=VOUT, 3=VIN, tab 4=VOUT), `Q1`/`Q2` (`AO3400A`, `C20917`, SOT-23 1=G, 2=S, 3=D), `D_CLAMP` (`BAT54S`, `C7420333`, SOT-23 1=A1, 2=K2, 3=common), `SW_*` (`TS-1187A-B-A-B`, `C318884`, `P3.70`/`LS6.5`, pairs `1-2`/`3-4`), `0603`/`0805`/`1206` IPC-7351 pads, `D_FLY`/`D_BZ`/`D_TVS` pad pitch (`SMA`/`SMB`).
- **Failed / mismatched**: `J_USB` (`TYPE-C-31-M-12`, fabricated 10-pad recessed footprint vs real 18-pad `C165948`; mis-ref `C2765186`), all 5 `LED_*` (pad 1 = Anode reversed vs KiCad/JLCPCB convention).
- **Verified count parity**: `BOM = 71 refdes`, `CPL = 71 rows`, `PCB = 75 footprints` (`71 + H1–H4`). All `23/23` CSV-sourced LCSC codes exist in `data/jlcpcb-basic-preferred.csv` (9 `EXT/MKT` lines honestly blank in `bom_jlcpcb.csv`).
- **Firmware pinout match**: [stm32f103_hw.h](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/firmware/Core/Inc/stm32f103_hw.h) and [stm32f103_hw.c](file:///home/antigravity/Igzela/cloud-pcb-studio/projects/stm32_auto_watering/firmware/Core/Src/stm32f103_hw.c) match `STM32_PINOUT` 1-to-1 on every GPIO, polarity (`LED_*` active-low, `PUMP`/`BUZZER` active-high, `KEY_*` active-low), `ADC1_IN0`, `I2C1` (400 kHz), and `USART1` (115200 bps).

---

## 6. Generalizable Upstream Lessons for `cloud_pcb` (Board-Agnostic)

| ID | Target Module | Reusable Capability (Zero Hardcoded Refdes/Nets/Coords) |
| --- | --- | --- |
| **UP-001** | `cloud_pcb/layout_route/kicad_sch_export.py` | Real multi-pin KiCad 8 `.kicad_sch` generator driven by authoritative netlist + symbol definitions (typed pins, wires, junctions, power flags, NC flags, grid snapping, `kicad-cli sch erc` = 0 errors). |
| **UP-002** | `cloud_pcb/layout_route/silkscreen_text.py` | Pure-Python vector stroke-font silkscreen engine outputting RS-274X glyphs for refdes, per-pin connector labels, diode/LED cathode bars, pin-1 dots, `+` marks, and title blocks on `F_SilkS`/`B_SilkS`, with Shapely mask-opening keepout avoidance (`h ≥ 0.8 mm`, `w ≥ 0.15 mm`). |
| **UP-003** | `cloud_pcb/verify_gate/schematic_audit.py` | Audits `.kicad_sch` for real pins/wires/connectivity, cross-checks BOM↔SCH↔PCB↔CPL refdes & pin-count parity, and checks SVG bounding-box overlaps **including path-converted matplotlib `<g id="text_*">` glyph groups** and wire crossings. |
| **UP-004** | `cloud_pcb/verify_gate/silkscreen_audit.py` | Rejects vacuous `0 mm²` silk-to-mask passes; enforces text/glyph density proportional to component count, polarity markers on polarized parts, connector pin labels, min stroke width, and non-empty silk when labels are placed. |
| **UP-005** | `cloud_pcb/verify_gate/circuit_erc.py` | Topology/attribute-driven ERC on abstract netlist + metadata: dual-supply backfeed, reverse-polarity on unkeyed power inputs, inductive-load flyback diodes, FET gate pull-down/series-R, IC pin decoupling, I2C pull-up rise time, crystal `C_L` formula, LDO dropout & MLCC ESR stability advisory, LED current vs `Vf`/MCU pin limit, TVS `V_RWM` margin, bare snubber-cap warning, and BOM/footprint/CSV pin-count checks. |
| **UP-006** | `cloud_pcb/verify_gate/pdn_plane_audit.py` | Measures distance from every decoupling cap / power IC / TVS / switch GND pad to nearest same-net plane tie (`warn > 2.5 mm`, `fail > 5.0 mm`), flags thin high-current GND/power traces, validates `.kicad_pcb` `filled_polygon` + interior-hole integrity, checks THT thermal reliefs, checks fastener-head keepout radius, and checks analog-to-power parallel coupling clearance. |
| **UP-007** | `cloud_pcb/verify_gate/cpl_orientation_audit.py` | Checks pad-1 polarity convention (e.g., cathode-first vs anode-first LEDs), applies vendor tape-and-reel rotation offsets keyed by package/LCSC, and renders a Pin-1/cathode verification overlay SVG prior to SMT ordering. |
