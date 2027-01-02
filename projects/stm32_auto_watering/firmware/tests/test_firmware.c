#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>

#include "soil_sensor.h"
#include "flash_storage.h"
#include "key_driver.h"
#include "watering_fsm.h"
#include "oled_ssd1306.h"

static int g_total = 0;
static int g_passed = 0;
static int g_failed = 0;
static const char *g_current_suite = "init";

#define CHECK(cond, msg) do { \
    g_total++; \
    if (cond) { \
        g_passed++; \
    } else { \
        g_failed++; \
        fprintf(stderr, "FAIL [%s] line %d: %s\n", g_current_suite, __LINE__, msg); \
    } \
} while (0)

static void run_step_ready(watering_fsm_t *fsm,
                           uint16_t moisture_x10,
                           uint16_t filt_adc,
                           uint8_t sensor_fault,
                           uint8_t sensor_ready,
                           uint8_t key_event,
                           uint32_t dt_ms,
                           uint32_t count,
                           fsm_outputs_t *out)
{
    fsm_inputs_t in;
    uint32_t i;
    in.moisture_x10 = moisture_x10;
    in.filtered_adc = filt_adc;
    in.sensor_fault = sensor_fault;
    in.sensor_ready = sensor_ready;
    for (i = 0U; i < count; ++i) {
        in.key_event = (i == 0U) ? key_event : FSM_EVT_NONE;
        watering_fsm_step(fsm, &in, dt_ms, out);
    }
}

static void run_step_n(watering_fsm_t *fsm,
                       uint16_t moisture_x10,
                       uint16_t filt_adc,
                       uint8_t sensor_fault,
                       uint8_t key_event,
                       uint32_t dt_ms,
                       uint32_t count,
                       fsm_outputs_t *out)
{
    run_step_ready(fsm, moisture_x10, filt_adc, sensor_fault, 1U, key_event, dt_ms, count, out);
}

/* --- Custom Flash backend for FW-005 failure/wear-leveling/torn-write tests --- */
static uint8_t g_be_mem[FLASH_CFG_PAGE_SIZE];
static uint32_t g_be_erases = 0UL;
static uint32_t g_be_writes = 0UL;
static int g_be_fail_erase = 0;
static int g_be_fail_write = 0;
static uint16_t g_be_tear_bytes = 0U;

static void be_reset(void)
{
    memset(g_be_mem, 0xFF, sizeof(g_be_mem));
    g_be_erases = 0UL;
    g_be_writes = 0UL;
    g_be_fail_erase = 0;
    g_be_fail_write = 0;
    g_be_tear_bytes = 0U;
}

static int be_read(uint32_t addr, void *dst, uint16_t len)
{
    if (addr < FLASH_CFG_PAGE_ADDR || (addr - FLASH_CFG_PAGE_ADDR) + len > FLASH_CFG_PAGE_SIZE) {
        return -1;
    }
    memcpy(dst, &g_be_mem[addr - FLASH_CFG_PAGE_ADDR], len);
    return 0;
}

static int be_erase(uint32_t page_addr)
{
    if (page_addr != FLASH_CFG_PAGE_ADDR || g_be_fail_erase) {
        return -1;
    }
    memset(g_be_mem, 0xFF, sizeof(g_be_mem));
    g_be_erases++;
    return 0;
}

static int be_write(uint32_t addr, const void *src, uint16_t len)
{
    uint32_t off;
    uint16_t i;
    const uint8_t *s = (const uint8_t *)src;
    if (addr < FLASH_CFG_PAGE_ADDR || (len & 1U) != 0U) {
        return -1;
    }
    off = addr - FLASH_CFG_PAGE_ADDR;
    if (off + len > FLASH_CFG_PAGE_SIZE) {
        return -1;
    }
    if (g_be_fail_write) {
        /* Simulate power-loss tear after g_be_tear_bytes */
        for (i = 0U; i < g_be_tear_bytes && i < len; ++i) {
            g_be_mem[off + i] &= s[i];
        }
        return -1;
    }
    for (i = 0U; i < len; ++i) {
        g_be_mem[off + i] &= s[i];
    }
    g_be_writes++;
    return 0;
}

static const flash_backend_t g_test_be = { be_read, be_erase, be_write };

/* --- OLED I2C packet spy for FW-008 --- */
static uint8_t g_spy_init_pkt[64];
static uint16_t g_spy_init_len = 0U;
static uint8_t g_spy_page_cmds[OLED_PAGES][4];
static uint8_t g_spy_page_cmd_cnt = 0U;
static uint8_t g_spy_data_pkts = 0U;

static void oled_spy_cb(uint8_t addr7, const uint8_t *data, uint16_t len)
{
    if (addr7 != OLED_I2C_ADDR_7BIT || len == 0U) {
        return;
    }
    if (data[0] == 0x00U && len > 10U && len <= sizeof(g_spy_init_pkt)) {
        memcpy(g_spy_init_pkt, data, len);
        g_spy_init_len = len;
    } else if (data[0] == 0x00U && len == 4U && g_spy_page_cmd_cnt < OLED_PAGES) {
        memcpy(g_spy_page_cmds[g_spy_page_cmd_cnt], data, 4U);
        g_spy_page_cmd_cnt++;
    } else if (data[0] == 0x40U && len == 129U) {
        g_spy_data_pkts++;
    }
}

static void test_sensor_filter_and_calibration(void)
{
    soil_sensor_t s;
    uint16_t pct_x10 = 0U;
    uint8_t ok, fault, i;

    g_current_suite = "sensor_filter_and_calibration";

    /* Two-point inverted (capacitive: dry=3100 > wet=1350) */
    ok = soil_sensor_map_adc(3100U, 3100U, 1350U, &pct_x10);
    CHECK(ok == 1U && pct_x10 == 0U, "inverted dry endpoint maps to 0.0%");

    ok = soil_sensor_map_adc(1350U, 3100U, 1350U, &pct_x10);
    CHECK(ok == 1U && pct_x10 == 1000U, "inverted wet endpoint maps to 100.0%");

    ok = soil_sensor_map_adc(2225U, 3100U, 1350U, &pct_x10);
    CHECK(ok == 1U && pct_x10 == 500U, "inverted midpoint maps to 50.0%");

    /* Clamping outside dry/wet */
    ok = soil_sensor_map_adc(3600U, 3100U, 1350U, &pct_x10);
    CHECK(ok == 1U && pct_x10 == 0U, "inverted drier-than-dry clamps to 0.0%");

    ok = soil_sensor_map_adc(900U, 3100U, 1350U, &pct_x10);
    CHECK(ok == 1U && pct_x10 == 1000U, "inverted wetter-than-wet clamps to 100.0%");

    /* Normal polarity (dry=1000 < wet=3000) */
    ok = soil_sensor_map_adc(1000U, 1000U, 3000U, &pct_x10);
    CHECK(ok == 1U && pct_x10 == 0U, "normal polarity dry maps to 0.0%");
    ok = soil_sensor_map_adc(3000U, 1000U, 3000U, &pct_x10);
    CHECK(ok == 1U && pct_x10 == 1000U, "normal polarity wet maps to 100.0%");
    ok = soil_sensor_map_adc(2000U, 1000U, 3000U, &pct_x10);
    CHECK(ok == 1U && pct_x10 == 500U, "normal polarity midpoint maps to 50.0%");

    /* Invalid calibration guard */
    ok = soil_sensor_map_adc(2000U, 2000U, 2000U, &pct_x10);
    CHECK(ok == 0U, "equal dry/wet rejected");
    ok = soil_sensor_map_adc(2000U, 2050U, 2000U, &pct_x10);
    CHECK(ok == 0U, "span < 100 rejected");

    /* 8-sample median + 4-MA priming and ready flag (FW-004) */
    soil_sensor_reset(&s);
    for (i = 0U; i < 7U; ++i) {
        fault = soil_sensor_update(&s, 2225U, 3100U, 1350U);
    }
    CHECK(soil_sensor_is_ready(&s) == 0U, "not ready before 8 healthy samples");
    fault = soil_sensor_update(&s, 2225U, 3100U, 1350U);
    CHECK(fault == SOIL_FAULT_NONE && soil_sensor_is_ready(&s) == 1U,
          "ready after 8 healthy samples");
    CHECK(s.filtered_adc == 2225U, "steady baseline exact");
    CHECK(s.moisture_pct == 50U, "steady baseline is 50%");

    /* Single high/low spikes excluded from filter */
    fault = soil_sensor_update(&s, 4095U, 3100U, 1350U);
    CHECK(fault == SOIL_FAULT_NONE && s.filtered_adc == 2225U, "single high spike rejected");
    fault = soil_sensor_update(&s, 0U, 3100U, 1350U);
    CHECK(fault == SOIL_FAULT_NONE && s.filtered_adc == 2225U, "single low spike rejected");

    /* FW-006: Debounced OPEN_VDD + chatter + symmetric recovery directly to wet */
    for (i = 0U; i < 4U; ++i) {
        fault = soil_sensor_update(&s, 4090U, 3100U, 1350U);
    }
    CHECK(fault == SOIL_FAULT_NONE, "4 high samples still debouncing");
    fault = soil_sensor_update(&s, 4090U, 3100U, 1350U);
    CHECK(fault == SOIL_FAULT_OPEN_VDD, "5 high samples trigger OPEN_VDD fault");
    for (i = 0U; i < 5U; ++i) {
        (void)soil_sensor_update(&s, 4090U, 3100U, 1350U);
    }
    /* Alternating boundary chatter 4040 / 4050 must stay faulted */
    for (i = 0U; i < 4U; ++i) {
        fault = soil_sensor_update(&s, 4040U, 3100U, 1350U);
        CHECK(fault == SOIL_FAULT_OPEN_VDD, "hysteresis chatter 4040 stays faulted");
        fault = soil_sensor_update(&s, 4050U, 3100U, 1350U);
        CHECK(fault == SOIL_FAULT_OPEN_VDD, "chatter 4050 stays faulted");
    }
    /* 1..4 wet samples (1500) must stay faulted */
    for (i = 0U; i < 4U; ++i) {
        fault = soil_sensor_update(&s, 1500U, 3100U, 1350U);
        CHECK(fault == SOIL_FAULT_OPEN_VDD, "1..4 valid samples stay faulted (symmetric debounce)");
    }
    /* 5th wet sample clears fault and immediately reports wet (NOT 0% poisoned!) */
    fault = soil_sensor_update(&s, 1500U, 3100U, 1350U);
    CHECK(fault == SOIL_FAULT_NONE, "5th valid wet sample clears OPEN_VDD");
    CHECK(s.filtered_adc == 1500U && s.moisture_pct > 85U,
          "recovery reports true wet moisture without 0% filter poison");

    /* Debounced short-to-GND fault (<= 50 for 5 samples) + symmetric recovery */
    for (i = 0U; i < 5U; ++i) {
        fault = soil_sensor_update(&s, 10U, 3100U, 1350U);
    }
    CHECK(fault == SOIL_FAULT_SHORT_GND, "5 low samples trigger SHORT_GND fault");
    fault = soil_sensor_update(&s, 80U, 3100U, 1350U);
    CHECK(fault == SOIL_FAULT_SHORT_GND, "hysteresis band 80 stays SHORT_GND");
    for (i = 0U; i < 4U; ++i) {
        fault = soil_sensor_update(&s, 2000U, 3100U, 1350U);
        CHECK(fault == SOIL_FAULT_SHORT_GND, "1..4 valid samples stay SHORT_GND");
    }
    fault = soil_sensor_update(&s, 2000U, 3100U, 1350U);
    CHECK(fault == SOIL_FAULT_NONE && s.filtered_adc == 2000U, "5th sample clears SHORT_GND cleanly");

    /* Invalid calibration detected during update */
    soil_sensor_reset(&s);
    fault = soil_sensor_update(&s, 2000U, 2000U, 2010U);
    CHECK(fault == SOIL_FAULT_CAL_INVALID, "invalid calibration detected");
}

static void test_boot_safety_open_and_short(void)
{
    soil_sensor_t s;
    watering_config_t cfg;
    watering_fsm_t fsm;
    fsm_inputs_t in;
    fsm_outputs_t out;
    int t;
    uint8_t any_pump_on = 0U;

    g_current_suite = "FW-004_boot_safety";
    config_set_defaults(&cfg);

    /* Boot with open sensor (4095) from tick 0 -> pump NEVER glitches ON */
    soil_sensor_reset(&s);
    watering_fsm_init(&fsm, &cfg);
    for (t = 0; t < 20; ++t) {
        uint8_t sf = soil_sensor_update(&s, 4095U, cfg.adc_dry, cfg.adc_wet);
        in.moisture_x10 = s.moisture_x10;
        in.filtered_adc = s.filtered_adc;
        in.sensor_fault = sf;
        in.sensor_ready = soil_sensor_is_ready(&s);
        in.key_event = FSM_EVT_NONE;
        watering_fsm_step(&fsm, &in, 100U, &out);
        if (out.pump_on) any_pump_on = 1U;
    }
    CHECK(any_pump_on == 0U && (out.fault_flags & FAULT_SENSOR_OPEN) != 0U,
          "boot with open sensor 4095 never turns pump ON and latches OPEN_VDD");

    /* Boot with shorted sensor (0) from tick 0 -> pump NEVER glitches ON */
    any_pump_on = 0U;
    soil_sensor_reset(&s);
    watering_fsm_init(&fsm, &cfg);
    for (t = 0; t < 20; ++t) {
        uint8_t sf = soil_sensor_update(&s, 0U, cfg.adc_dry, cfg.adc_wet);
        in.moisture_x10 = s.moisture_x10;
        in.filtered_adc = s.filtered_adc;
        in.sensor_fault = sf;
        in.sensor_ready = soil_sensor_is_ready(&s);
        in.key_event = FSM_EVT_NONE;
        watering_fsm_step(&fsm, &in, 100U, &out);
        if (out.pump_on) any_pump_on = 1U;
    }
    CHECK(any_pump_on == 0U && (out.fault_flags & FAULT_SENSOR_SHORT) != 0U,
          "boot with shorted sensor 0 never turns pump ON and latches SHORT_GND");
}

static void test_hysteresis_and_pulse_soak(void)
{
    watering_config_t cfg;
    watering_fsm_t fsm;
    fsm_outputs_t out;

    g_current_suite = "hysteresis_and_pulse_soak";

    config_set_defaults(&cfg);
    watering_fsm_init(&fsm, &cfg);

    /* At exact low_th (30.0%), must NOT start watering */
    run_step_n(&fsm, 300U, 2575U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 5U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U, "no watering at exact low_th 30%");
    CHECK(out.dry_alert_active == 0U, "no dry alert at exact low_th 30%");

    /* Below low_th (29.0%), must enter AUTO_WATERING pulse 1 */
    run_step_n(&fsm, 290U, 2592U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.state == STATE_AUTO_WATERING && out.pump_on == 1U, "enters AUTO_WATERING below 30%");
    CHECK(out.episode_pulse_count == 1U, "pulse count starts at 1");

    /* Inside hysteresis band (50%), must KEEP watering during pulse */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 10U, &out);
    CHECK(out.state == STATE_AUTO_WATERING && out.pump_on == 1U, "stays watering at 50% (< high_th)");

    /* Complete 5 s pulse -> SOAK */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 40U, &out);
    CHECK(out.state == STATE_AUTO_SOAKING && out.pump_on == 0U, "transitions to SOAK after 5 s pulse");

    /* Stay soaking for 14.9 s (149 steps) */
    run_step_n(&fsm, 550U, 2138U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 149U, &out);
    CHECK(out.state == STATE_AUTO_SOAKING && out.pump_on == 0U, "remains soaking before 15 s elapses");

    /* Next step reaches 15.0 s soak -> starts pulse 2 */
    run_step_n(&fsm, 550U, 2138U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.state == STATE_AUTO_WATERING && out.pump_on == 1U, "starts pulse 2 after 15 s soak");
    CHECK(out.episode_pulse_count == 2U, "pulse count incremented to 2");

    /* Moisture reaches high_th (70.0%) -> stops immediately to IDLE */
    run_step_n(&fsm, 700U, 1875U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U, "stops immediately at high_th 70%");
    CHECK(out.last_stop_reason == STOP_AUTO_COMPLETE, "stop reason is AUTO_COMPLETE");

    /* Moisture drops to 45% -> stays IDLE (hysteresis deadband) */
    run_step_n(&fsm, 450U, 2312U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 20U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U, "stays IDLE inside 30%-70% deadband");

    /* Reach high_th while in SOAK state */
    run_step_n(&fsm, 250U, 2662U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    run_step_n(&fsm, 600U, 2050U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 50U, &out);
    CHECK(out.state == STATE_AUTO_SOAKING, "entered soak at 60%");
    run_step_n(&fsm, 720U, 1840U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.state == STATE_IDLE && out.last_stop_reason == STOP_AUTO_COMPLETE,
          "exits SOAK immediately when capillary moisture reaches high_th");
}

static void test_auto_timeout_and_sensor_fault_safety(void)
{
    watering_config_t cfg;
    watering_fsm_t fsm;
    fsm_outputs_t out;
    int i;

    g_current_suite = "auto_timeout_and_sensor_fault";

    config_set_defaults(&cfg); /* pulse=5, soak=15, auto_max=30 */
    watering_fsm_init(&fsm, &cfg);

    /* Sensor stuck dry at 20% for 6 pulses x 5s = 30s cumulative pump-on */
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    for (i = 0; i < 6; ++i) {
        run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 50U, &out);
        if (out.state == STATE_FAULT_TIMEOUT) {
            break;
        }
        run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 150U, &out);
    }
    CHECK(out.state == STATE_FAULT_TIMEOUT, "cumulative 30s triggers STATE_FAULT_TIMEOUT");
    CHECK((out.fault_flags & FAULT_AUTO_TIMEOUT) != 0U, "FAULT_AUTO_TIMEOUT bit set");
    CHECK(out.pump_on == 0U, "pump strictly OFF in FAULT_TIMEOUT");
    CHECK(out.last_stop_reason == STOP_AUTO_TIMEOUT, "stop reason is AUTO_TIMEOUT");

    /* Remains latched even if moisture still dry */
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 20U, &out);
    CHECK(out.state == STATE_FAULT_TIMEOUT && out.pump_on == 0U, "FAULT_TIMEOUT stays latched");

    /* FW-013: KEY_DOWN clears timeout fault while still dry -> pump stays OFF on clearing tick & during 2s hold */
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_DOWN_SHORT, 100U, 1U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U && (out.fault_flags & FAULT_AUTO_TIMEOUT) == 0U,
          "KEY_DOWN clears FAULT_TIMEOUT without instant pump restart on clearing tick");
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 19U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U,
          "pump stays OFF during 2 s settle hold after timeout clear");
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.state == STATE_AUTO_WATERING && out.pump_on == 1U,
          "re-enters AUTO_WATERING after 2 s settle hold expires");

    /* OPEN abort during AUTO_WATERING */
    run_step_n(&fsm, 0U, 4090U, SOIL_FAULT_OPEN_VDD, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U && (out.fault_flags & FAULT_SENSOR_OPEN) != 0U &&
          out.last_stop_reason == STOP_SENSOR_FAULT, "OPEN sensor aborts auto pump immediately");

    /* SHORT_GND abort during AUTO_WATERING */
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.state == STATE_AUTO_WATERING, "entered AUTO_WATERING for SHORT test");
    run_step_n(&fsm, 0U, 10U, SOIL_FAULT_SHORT_GND, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U && (out.fault_flags & FAULT_SENSOR_SHORT) != 0U &&
          out.last_stop_reason == STOP_SENSOR_FAULT, "SHORT_GND aborts auto pump immediately");

    /* CAL_INVALID abort during AUTO_SOAKING */
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 51U, &out);
    CHECK(out.state == STATE_AUTO_SOAKING, "entered AUTO_SOAKING for CAL_INVALID test");
    run_step_n(&fsm, 0U, 2000U, SOIL_FAULT_CAL_INVALID, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U && (out.fault_flags & FAULT_CAL_INVALID) != 0U &&
          out.last_stop_reason == STOP_SENSOR_FAULT, "CAL_INVALID aborts AUTO_SOAKING immediately");
}

static void test_manual_watering_and_dry_alarm(void)
{
    watering_config_t cfg;
    watering_fsm_t fsm;
    fsm_outputs_t out;

    g_current_suite = "manual_and_dry_alarm";

    config_set_defaults(&cfg); /* manual_max_sec=15 */
    watering_fsm_init(&fsm, &cfg);

    /* Manual start at 50% moisture */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_MANUAL_SHORT, 100U, 1U, &out);
    CHECK(out.state == STATE_MANUAL_WATERING && out.pump_on == 1U, "KEY_MANUAL starts manual watering");

    /* Manual stop early */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 20U, &out);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_MANUAL_SHORT, 100U, 1U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U && out.last_stop_reason == STOP_MANUAL_USER,
          "second KEY_MANUAL stops manual watering");

    /* Manual mandatory timeout cutoff at 15 s */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_MANUAL_SHORT, 100U, 1U, &out);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 148U, &out);
    CHECK(out.state == STATE_MANUAL_WATERING && out.pump_on == 1U, "still manual just before 15 s");
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 2U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U && out.last_stop_reason == STOP_MANUAL_TIMEOUT,
          "manual watering cuts off at 15 s cap");

    /* FW-007: Dry alert ON -> UP_SHORT uses RAM-only mute (no Flash write, cfg stays 1) */
    fsm.alert_blink_ms = 0U;
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.dry_alert_active == 1U && out.led_dry_on == 1U && out.buzzer_on == 1U,
          "dry alert activates buzzer and red LED when moisture < low_th");

    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.cfg.dry_alarm_enabled == 1U && out.dry_alert_muted == 1U && out.save_requested == 0U,
          "UP_SHORT while dry uses RAM-only mute without changing Flash cfg");
    CHECK(out.dry_alert_active == 0U && out.buzzer_on == 0U && out.led_dry_on == 0U,
          "buzzer and red LED silenced during RAM dry mute");

    /* Recover above low_th + 3% (33.0%) -> mute auto-clears and re-arms next dry episode */
    run_step_n(&fsm, 340U, 2500U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.dry_alert_muted == 0U, "RAM dry mute auto-clears above low_th + 3%");
    fsm.alert_blink_ms = 0U;
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.dry_alert_active == 1U && out.buzzer_on == 1U, "dry alert re-arms on new dry episode");

    /* UP_LONG persistently disables dry_alarm_enabled in Flash, yet fault buzzers STILL sound! */
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_UP_LONG, 100U, 1U, &out);
    CHECK(fsm.cfg.dry_alarm_enabled == 0U && out.save_requested == 1U && out.buzzer_on == 0U,
          "UP_LONG persistently disables dry_alarm_enabled");
    watering_fsm_ack_save(&fsm);

    fsm.alert_blink_ms = 0U;
    run_step_n(&fsm, 0U, 4090U, SOIL_FAULT_OPEN_VDD, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.buzzer_on == 1U, "OPEN fault STILL sounds buzzer when dry_alarm_enabled==0");
    fsm.alert_blink_ms = 0U;
    run_step_n(&fsm, 0U, 10U, SOIL_FAULT_SHORT_GND, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.buzzer_on == 1U, "SHORT fault STILL sounds buzzer when dry_alarm_enabled==0");
    fsm.alert_blink_ms = 0U;
    fsm.state = STATE_FAULT_TIMEOUT;
    fsm.fault_flags = FAULT_AUTO_TIMEOUT;
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.buzzer_on == 1U, "AUTO_TIMEOUT STILL sounds buzzer when dry_alarm_enabled==0");

    /* Disable auto mode via KEY_DOWN */
    fsm.state = STATE_AUTO_WATERING;
    fsm.fault_flags = FAULT_NONE;
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_DOWN_SHORT, 100U, 1U, &out);
    CHECK(fsm.cfg.auto_mode_enabled == 0U && out.led_auto_on == 0U && out.state == STATE_IDLE &&
          out.pump_on == 0U, "KEY_DOWN disables auto mode and stops pump");
}

static void test_menu_fsm_and_constraints(void)
{
    watering_config_t cfg;
    watering_fsm_t fsm;
    fsm_outputs_t out;

    g_current_suite = "menu_fsm_and_constraints";

    config_set_defaults(&cfg);
    watering_fsm_init(&fsm, &cfg);

    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_LOW_TH, "SET enters MENU_LOW_TH");

    /* Raise low_th clamped to high_th - 5 */
    fsm.edit_cfg.low_th = 64U;
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_UP_LONG, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.low_th == 65U, "low_th clamped to high_th - 5 (65%)");

    /* HIGH_TH clamp */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_DOWN_LONG, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.high_th == 70U, "high_th clamped to low_th + 5 (70%)");

    /* Pulse bounds */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.pulse_sec == 6U, "pulse_sec incremented to 6");

    /* SOAK bounds (FW-017) */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    fsm.edit_cfg.soak_sec = CFG_SOAK_SEC_MAX - 1U;
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_UP_LONG, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.soak_sec == CFG_SOAK_SEC_MAX, "soak_sec clamped at max");
    fsm.edit_cfg.soak_sec = CFG_SOAK_SEC_MIN + 2U;
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_DOWN_LONG, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.soak_sec == CFG_SOAK_SEC_MIN, "soak_sec clamped at min");

    /* AUTO_MAX bounds */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    fsm.edit_cfg.auto_max_total_sec = CFG_AUTO_MAX_SEC_MAX;
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.auto_max_total_sec == CFG_AUTO_MAX_SEC_MAX, "auto_max clamped at max");
    fsm.edit_cfg.auto_max_total_sec = CFG_AUTO_MAX_SEC_MIN;
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_DOWN_SHORT, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.auto_max_total_sec == CFG_AUTO_MAX_SEC_MIN, "auto_max clamped at min");

    /* MANUAL_MAX bounds */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    fsm.edit_cfg.manual_max_sec = CFG_MANUAL_MAX_SEC_MAX;
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.manual_max_sec == CFG_MANUAL_MAX_SEC_MAX, "manual_max clamped at max");
    fsm.edit_cfg.manual_max_sec = CFG_MANUAL_MAX_SEC_MIN;
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_DOWN_SHORT, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.manual_max_sec == CFG_MANUAL_MAX_SEC_MIN, "manual_max clamped at min");

    /* CalDry rejects fault-band ADC=4090 even before 5-sample debounce (FW-018) */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    run_step_n(&fsm, 0U, 4090U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.cal_feedback_err == 1U && fsm.edit_cfg.adc_dry == 3100U,
          "CalDry rejects fault-band ADC=4090 prior to debounce");
    run_step_n(&fsm, 500U, 1380U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.cal_feedback_err == 1U, "CalDry rejects span < 100");
    run_step_n(&fsm, 0U, 3250U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.cal_feedback_err == 0U && fsm.edit_cfg.adc_dry == 3250U,
          "CalDry captures valid live filtered ADC");

    /* CalWet capture rejects low fault band 10 */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    run_step_n(&fsm, 0U, 10U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.cal_feedback_err == 1U && fsm.edit_cfg.adc_wet == 1350U,
          "CalWet rejects fault-band ADC=10");
    run_step_n(&fsm, 1000U, 1400U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.adc_wet == 1400U, "CalWet captures live filtered ADC");

    /* SAVE&EXIT cancel discards edits */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_DOWN_SHORT, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_NORMAL && fsm.cfg.pulse_sec == 5U,
          "CANCEL in SAVE&EXIT discards staged edits");

    /* FW-013: 60 s menu inactivity auto-cancels without saving */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out); /* edit low_th=31 */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_NONE, 1000U, 59U, &out);
    CHECK(out.menu_page == MENU_LOW_TH, "menu remains open at 59 s idle");
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_NONE, 1000U, 1U, &out);
    CHECK(out.menu_page == MENU_NORMAL && fsm.cfg.low_th == 30U && out.save_requested == 0U,
          "menu auto-cancels at 60 s without saving");

    /* Long press SET saves and exits */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_LONG, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_NORMAL && fsm.cfg.low_th == 31U && out.save_requested == 1U,
          "SET long press commits edits and requests Flash save");
}

static void test_key_driver_debounce_and_fifo(void)
{
    key_driver_t kd;
    key_fifo_t fifo;
    uint8_t ev[KEY_COUNT];
    int i;

    g_current_suite = "key_driver_and_fifo";
    key_driver_init(&kd);

    /* FW-012: Single 35 ms glitch followed by 0 must NOT bypass debounce */
    key_driver_update(&kd, KEY_BIT_UP, 35U, ev);
    CHECK(ev[KEY_ID_UP] == KEY_EVT_NONE && kd.keys[KEY_ID_UP].stable == 0U,
          "single 35 ms glitch does not register press");
    key_driver_update(&kd, 0U, 10U, ev);
    CHECK(ev[KEY_ID_UP] == KEY_EVT_NONE && kd.keys[KEY_ID_UP].stable == 0U,
          "35 ms glitch clears cleanly with no short event");

    /* 10 ms bounce rejected */
    key_driver_update(&kd, KEY_BIT_UP, 10U, ev);
    key_driver_update(&kd, 0U, 10U, ev);
    CHECK(ev[KEY_ID_UP] == KEY_EVT_NONE, "10 ms bounce ignored");

    /* Valid short press: hold 60 ms, release 20 ms */
    for (i = 0; i < 6; ++i) {
        key_driver_update(&kd, KEY_BIT_UP, 10U, ev);
    }
    CHECK(ev[KEY_ID_UP] == KEY_EVT_NONE, "no short event before release");
    key_driver_update(&kd, 0U, 10U, ev);
    CHECK(ev[KEY_ID_UP] == KEY_EVT_NONE, "release debouncing at 10 ms");
    key_driver_update(&kd, 0U, 10U, ev);
    CHECK(ev[KEY_ID_UP] == KEY_EVT_SHORT, "short press fires after 20 ms release debounce");

    /* Long press: single LONG, no SHORT on release */
    {
        uint8_t long_cnt = 0U, short_cnt = 0U;
        for (i = 0; i < 110; ++i) {
            key_driver_update(&kd, KEY_BIT_SET, 10U, ev);
            if (ev[KEY_ID_SET] == KEY_EVT_LONG) long_cnt++;
            if (ev[KEY_ID_SET] == KEY_EVT_SHORT) short_cnt++;
        }
        CHECK(long_cnt == 1U && short_cnt == 0U, "long press fires exactly once while held");
        for (i = 0; i < 5; ++i) {
            key_driver_update(&kd, 0U, 10U, ev);
            if (ev[KEY_ID_SET] == KEY_EVT_SHORT) short_cnt++;
        }
        CHECK(short_cnt == 0U, "no duplicate short press after long press release");
    }

    /* FW-012: Key event FIFO preserves multiple rapid events */
    key_fifo_init(&fifo);
    CHECK(key_fifo_push(&fifo, FSM_EVT_UP_SHORT) == 1U, "FIFO push 1");
    CHECK(key_fifo_push(&fifo, FSM_EVT_DOWN_SHORT) == 1U, "FIFO push 2");
    CHECK(key_fifo_pop(&fifo) == FSM_EVT_UP_SHORT, "FIFO pops first event in order");
    CHECK(key_fifo_pop(&fifo) == FSM_EVT_DOWN_SHORT, "FIFO pops second event in order");
    CHECK(key_fifo_pop(&fifo) == FSM_EVT_NONE, "empty FIFO returns NONE");
}

static void test_flash_storage_and_oled_ui(void)
{
    watering_config_t cfg, loaded;
    watering_fsm_t fsm;
    fsm_outputs_t out;
    uint8_t loaded_ok;
    const uint8_t *fb;
    uint8_t fb_on[OLED_FB_SIZE], fb_fault[OLED_FB_SIZE];
    uint32_t i;
    int nonzero = 0, diff_bytes = 0;

    g_current_suite = "flash_and_oled";

    /* Blank erased flash falls back to defaults */
    flash_storage_mock_reset_erased();
    loaded_ok = flash_storage_load(&loaded);
    CHECK(loaded_ok == 0U && loaded.pulse_sec == 5U && loaded.soak_sec == 15U,
          "blank flash falls back to default pulse=5, soak=15");

    /* Save -> Load roundtrip */
    config_set_defaults(&cfg);
    cfg.low_th = 25U;
    cfg.high_th = 75U;
    cfg.dry_alarm_enabled = 0U;
    CHECK(flash_storage_save(&cfg) == 1U, "flash save & verify succeeds");
    loaded_ok = flash_storage_load(&loaded);
    CHECK(loaded_ok == 1U && loaded.low_th == 25U && loaded.high_th == 75U &&
          loaded.dry_alarm_enabled == 0U, "flash roundtrip preserves all config fields");

    /* Single-bit corruption detected by CRC16-CCITT (byte 10 inside slot 0 cfg.magic) */
    flash_storage_mock_corrupt_byte(10U, 0x04U);
    loaded_ok = flash_storage_load(&loaded);
    CHECK(loaded_ok == 0U && loaded.low_th == 30U, "CRC16 detects corruption and restores defaults");

    /* FW-005: Append-only wear leveling (28 slots, 0 erases for slots 0..27, 1 erase on #29),
     * unchanged skip, torn-write recovery, and failure injection */
    be_reset();
    flash_storage_set_backend(&g_test_be);
    config_set_defaults(&cfg);
    for (i = 0U; i < FLASH_CFG_SLOT_COUNT; ++i) {
        cfg.low_th = (uint8_t)(10U + i);
        CHECK(flash_storage_save(&cfg) == 1U, "wear-level save within Page 63 succeeds");
    }
    CHECK(g_be_erases == 0UL && g_be_writes == FLASH_CFG_SLOT_COUNT,
          "28 distinct saves perform 0 erases in append-only Page 63");

    /* Identical config skips write */
    CHECK(flash_storage_save(&cfg) == 1U && g_be_writes == FLASH_CFG_SLOT_COUNT,
          "identical config save is skipped (zero extra wear)");

    /* 29th save erases Page 63 once and writes slot 0 */
    cfg.low_th = 42U;
    CHECK(flash_storage_save(&cfg) == 1U && g_be_erases == 1UL,
          "29th save wraps and erases Page 63 once");
    CHECK(flash_storage_load(&loaded) == 1U && loaded.low_th == 42U,
          "reloaded wrapped record matches low_th=42");

    /* Torn write mid-record preserves previous valid slot (low_th=42) */
    cfg.low_th = 55U;
    g_be_fail_write = 1;
    g_be_tear_bytes = 12U;
    CHECK(flash_storage_save(&cfg) == 0U, "torn write returns failure");
    CHECK(flash_storage_load(&loaded) == 1U && loaded.low_th == 42U,
          "torn mid-record write recovers previous valid slot (low_th=42)");
    g_be_fail_write = 0;

    /* Erase failure returns 0 when page is full (slot 0 valid, slot 1 torn) */
    for (i = 2U; i < FLASH_CFG_SLOT_COUNT; ++i) {
        cfg.low_th = (uint8_t)(15U + i);
        (void)flash_storage_save(&cfg);
    }
    g_be_fail_erase = 1;
    cfg.low_th = 60U;
    CHECK(flash_storage_save(&cfg) == 0U, "backend erase failure returns 0");
    flash_storage_set_backend(0);

    /* Invalid hysteresis gap sanitized */
    config_set_defaults(&cfg);
    cfg.low_th = 72U;
    cfg.high_th = 70U;
    config_sanitize(&cfg);
    CHECK(cfg.low_th <= (uint8_t)(cfg.high_th - CFG_HYST_MIN_GAP),
          "sanitize enforces low_th <= high_th - 5%");

    /* FW-008: OLED I2C spy verifies Page Addressing Mode (0x20 0x02) & VCOMH (0xDB 0x30) */
    g_spy_init_len = 0U;
    g_spy_page_cmd_cnt = 0U;
    g_spy_data_pkts = 0U;
    oled_set_i2c_spy(oled_spy_cb);
    CHECK(oled_init() == 0, "oled_init succeeds with spy");
    {
        uint8_t found_mode = 0U, found_vcomh = 0U;
        for (i = 1U; i + 1U < g_spy_init_len; ++i) {
            if (g_spy_init_pkt[i] == 0x20U && g_spy_init_pkt[i + 1U] == 0x02U) found_mode = 1U;
            if (g_spy_init_pkt[i] == 0xDBU && g_spy_init_pkt[i + 1U] == 0x30U) found_vcomh = 1U;
        }
        CHECK(found_mode == 1U, "SSD1306 init sets Page Addressing Mode (0x20 0x02)");
        CHECK(found_vcomh == 1U, "SSD1306 init sets valid VCOMH (0xDB 0x30)");
        CHECK(g_spy_page_cmd_cnt == 8U && g_spy_data_pkts == 8U,
              "oled_flush emits 8 page-address cmd packets and 8 128B data packets");
        CHECK(g_spy_page_cmds[0][1] == 0xB0U && g_spy_page_cmds[7][1] == 0xB7U &&
              g_spy_page_cmds[0][2] == 0x00U && g_spy_page_cmds[0][3] == 0x10U,
              "page-address packets use 0xB0..0xB7 / 0x00 / 0x10");
    }
    oled_set_i2c_spy(0);

    /* OLED UI renders non-empty pixels, reacts to UP:MUTE, fault dashed bar, and save_error */
    config_set_defaults(&cfg);
    watering_fsm_init(&fsm, &cfg);
    run_step_n(&fsm, 250U, 2662U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    oled_render_ui(&fsm, &out, 2662U, 2662U);
    fb = oled_get_framebuffer();
    memcpy(fb_on, fb, OLED_FB_SIZE);
    for (i = 0; i < OLED_FB_SIZE; ++i) {
        if (fb[i] != 0U) nonzero++;
    }
    CHECK(nonzero > 100, "OLED normal screen renders rich non-empty bitmap");

    /* UP:MUTE updates framebuffer */
    run_step_n(&fsm, 250U, 2662U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    oled_render_ui(&fsm, &out, 2662U, 2662U);
    fb = oled_get_framebuffer();
    diff_bytes = 0;
    for (i = 0; i < OLED_FB_SIZE; ++i) {
        if (fb[i] != fb_on[i]) diff_bytes++;
    }
    CHECK(diff_bytes > 10, "OLED framebuffer visibly updates when UP:MUTE toggled");

    /* Fault banner & dashed bar differ from 0% normal bar (FW-018) */
    run_step_n(&fsm, 0U, 4090U, SOIL_FAULT_OPEN_VDD, FSM_EVT_NONE, 100U, 1U, &out);
    oled_render_ui(&fsm, &out, 4090U, 4090U);
    memcpy(fb_fault, oled_get_framebuffer(), OLED_FB_SIZE);
    run_step_n(&fsm, 0U, 3100U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    oled_render_ui(&fsm, &out, 3100U, 3100U);
    diff_bytes = 0;
    for (i = 128U; i < 384U; ++i) { /* Pages 1-2 cover progress bar y=11..19 */
        if (fb_fault[i] != oled_get_framebuffer()[i]) diff_bytes++;
    }
    CHECK(diff_bytes > 10, "OLED renders distinct dashed progress bar during sensor fault");

    /* Save error banner renders */
    watering_fsm_set_save_error(&fsm, 1U);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    oled_render_ui(&fsm, &out, 2225U, 2225U);
    memcpy(fb_fault, oled_get_framebuffer(), OLED_FB_SIZE);
    watering_fsm_set_save_error(&fsm, 0U);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    oled_render_ui(&fsm, &out, 2225U, 2225U);
    diff_bytes = 0;
    for (i = 7 * OLED_WIDTH; i < 8 * OLED_WIDTH; ++i) {
        if (fb_fault[i] != oled_get_framebuffer()[i]) diff_bytes++;
    }
    CHECK(diff_bytes > 10, "OLED bottom line renders ERR:FLASH SAVE FAIL banner");

    /* OLED menu screen renders */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    oled_render_ui(&fsm, &out, 2225U, 2225U);
    fb = oled_get_framebuffer();
    nonzero = 0;
    for (i = 0; i < OLED_FB_SIZE; ++i) {
        if (fb[i] != 0U) nonzero++;
    }
    CHECK(nonzero > 150, "OLED settings menu renders cleanly");
}

static void write_report_json(void)
{
    FILE *fp = fopen("build/unit_test_report.json", "w");
    if (fp == 0) {
        fprintf(stderr, "Warning: could not write build/unit_test_report.json\n");
        return;
    }
    fprintf(fp,
            "{\n"
            "  \"suite\": \"stm32_auto_watering_host_unit_tests\",\n"
            "  \"total_assertions\": %d,\n"
            "  \"passed\": %d,\n"
            "  \"failed\": %d,\n"
            "  \"pass_rate_pct\": %.2f,\n"
            "  \"status\": \"%s\",\n"
            "  \"modules_tested\": [\n"
            "    \"soil_sensor.c\",\n"
            "    \"watering_fsm.c\",\n"
            "    \"key_driver.c\",\n"
            "    \"flash_storage.c\",\n"
            "    \"oled_ssd1306.c\"\n"
            "  ]\n"
            "}\n",
            g_total,
            g_passed,
            g_failed,
            (g_total > 0) ? (100.0 * (double)g_passed / (double)g_total) : 0.0,
            (g_failed == 0) ? "PASS" : "FAIL");
    fclose(fp);
}

int main(void)
{
    test_sensor_filter_and_calibration();
    test_boot_safety_open_and_short();
    test_hysteresis_and_pulse_soak();
    test_auto_timeout_and_sensor_fault_safety();
    test_manual_watering_and_dry_alarm();
    test_menu_fsm_and_constraints();
    test_key_driver_debounce_and_fifo();
    test_flash_storage_and_oled_ui();

    write_report_json();
    printf("Host unit tests: %d/%d passed (%d failed)\n", g_passed, g_total, g_failed);
    return (g_failed == 0) ? 0 : 1;
}
