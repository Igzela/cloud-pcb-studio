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

static void run_step_n(watering_fsm_t *fsm,
                       uint16_t moisture_x10,
                       uint16_t filt_adc,
                       uint8_t sensor_fault,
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
    for (i = 0U; i < count; ++i) {
        in.key_event = (i == 0U) ? key_event : FSM_EVT_NONE;
        watering_fsm_step(fsm, &in, dt_ms, out);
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

    /* 8-sample median + 4-sample MA rejects burst spikes */
    soil_sensor_reset(&s);
    for (i = 0U; i < 8U; ++i) {
        fault = soil_sensor_update(&s, 2225U, 3100U, 1350U);
    }
    CHECK(fault == SOIL_FAULT_NONE, "nominal sensor has no fault");
    CHECK(s.filtered_adc == 2225U, "steady baseline exact");
    CHECK(s.moisture_pct == 50U, "steady baseline is 50%");

    /* Inject single huge spike (4095) and single low spike (0) */
    fault = soil_sensor_update(&s, 4095U, 3100U, 1350U);
    CHECK(fault == SOIL_FAULT_NONE, "single high spike does not trip fault");
    CHECK(s.filtered_adc == 2225U, "median rejects single high outlier completely");
    fault = soil_sensor_update(&s, 0U, 3100U, 1350U);
    CHECK(fault == SOIL_FAULT_NONE, "single low spike does not trip fault");
    CHECK(s.filtered_adc == 2225U, "median rejects single low outlier completely");

    /* Debounced open-circuit fault (>= 4045 for 5 samples = 500 ms) */
    for (i = 0U; i < 4U; ++i) {
        fault = soil_sensor_update(&s, 4090U, 3100U, 1350U);
    }
    CHECK(fault == SOIL_FAULT_NONE, "4 high samples still debouncing");
    fault = soil_sensor_update(&s, 4090U, 3100U, 1350U);
    CHECK(fault == SOIL_FAULT_OPEN_VDD, "5 high samples trigger OPEN_VDD fault");

    /* Auto-recovery when valid reading returns */
    fault = soil_sensor_update(&s, 2225U, 3100U, 1350U);
    CHECK(fault == SOIL_FAULT_NONE, "valid sample clears OPEN_VDD fault");

    /* Debounced short-to-GND fault (<= 50 for 5 samples) */
    for (i = 0U; i < 5U; ++i) {
        fault = soil_sensor_update(&s, 10U, 3100U, 1350U);
    }
    CHECK(fault == SOIL_FAULT_SHORT_GND, "5 low samples trigger SHORT_GND fault");

    /* Invalid calibration detected during update */
    fault = soil_sensor_update(&s, 2000U, 2000U, 2010U);
    CHECK(fault == SOIL_FAULT_CAL_INVALID, "invalid calibration detected");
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

    /* Complete 5 s pulse (already ran 1.0 s inside pulse -> 4.0 s = 40 steps left) */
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

    /* Moisture drops to 45% (still >= low_th 30%) -> stays IDLE (hysteresis deadband) */
    run_step_n(&fsm, 450U, 2312U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 20U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U, "stays IDLE inside 30%-70% deadband");

    /* Reach high_th while in SOAK state (simulating capillary infiltration rising during soak) */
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
        /* Wait through pulse (50 steps) + soak (150 steps) */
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

    /* KEY_DOWN clears timeout fault */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_DOWN_SHORT, 100U, 1U, &out);
    CHECK(out.state == STATE_IDLE && (out.fault_flags & FAULT_AUTO_TIMEOUT) == 0U,
          "KEY_DOWN clears FAULT_TIMEOUT to IDLE");

    /* Sensor disconnect during AUTO_WATERING aborts pump immediately */
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.state == STATE_AUTO_WATERING && out.pump_on == 1U, "re-entered AUTO_WATERING");
    run_step_n(&fsm, 0U, 4090U, SOIL_FAULT_OPEN_VDD, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U, "OPEN sensor aborts auto pump immediately");
    CHECK((out.fault_flags & FAULT_SENSOR_OPEN) != 0U, "FAULT_SENSOR_OPEN flag set");
    CHECK(out.last_stop_reason == STOP_SENSOR_FAULT, "stop reason is SENSOR_FAULT");
}

static void test_manual_watering_and_dry_alarm(void)
{
    watering_config_t cfg;
    watering_fsm_t fsm;
    fsm_outputs_t out;

    g_current_suite = "manual_and_dry_alarm";

    config_set_defaults(&cfg); /* manual_max_sec=15 */
    watering_fsm_init(&fsm, &cfg);

    /* Manual start at 50% moisture (normal range) */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_MANUAL_SHORT, 100U, 1U, &out);
    CHECK(out.state == STATE_MANUAL_WATERING && out.pump_on == 1U, "KEY_MANUAL starts manual watering");

    /* Manual stop early via second KEY_MANUAL press */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 20U, &out);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_MANUAL_SHORT, 100U, 1U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U, "second KEY_MANUAL stops manual watering");
    CHECK(out.last_stop_reason == STOP_MANUAL_USER, "stop reason is MANUAL_USER");

    /* Manual mandatory timeout cutoff at 15 s */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_MANUAL_SHORT, 100U, 1U, &out);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 148U, &out);
    CHECK(out.state == STATE_MANUAL_WATERING && out.pump_on == 1U, "still manual just before 15 s");
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 2U, &out);
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U, "manual watering cuts off at 15 s cap");
    CHECK(out.last_stop_reason == STOP_MANUAL_TIMEOUT, "stop reason is MANUAL_TIMEOUT");

    /* Dry alert ON when dry & dry_alarm_enabled=1 */
    fsm.alert_blink_ms = 0U;
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_NONE, 100U, 1U, &out);
    CHECK(out.dry_alert_active == 1U && out.led_dry_on == 1U && out.buzzer_on == 1U,
          "dry alert activates buzzer and red LED when moisture < low_th and alarm enabled");

    /* Toggle dry alert OFF anytime via KEY_UP in Normal mode */
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.cfg.dry_alarm_enabled == 0U, "KEY_UP toggles dry_alarm_enabled OFF");
    CHECK(out.dry_alert_active == 0U && out.buzzer_on == 0U && out.led_dry_on == 0U,
          "buzzer and red LED silenced when dry alert muted");
    CHECK(out.save_requested == 1U, "alarm toggle flags config save");
    watering_fsm_ack_save(&fsm);

    /* Toggle dry alert back ON */
    fsm.alert_blink_ms = 0U;
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.cfg.dry_alarm_enabled == 1U && out.dry_alert_active == 1U && out.buzzer_on == 1U,
          "KEY_UP toggles dry alert back ON");

    /* Toggle auto mode OFF via KEY_DOWN stops active auto watering */
    run_step_n(&fsm, 200U, 2750U, SOIL_FAULT_NONE, FSM_EVT_DOWN_SHORT, 100U, 1U, &out);
    CHECK(fsm.cfg.auto_mode_enabled == 0U && out.led_auto_on == 0U, "KEY_DOWN disables auto mode");
    CHECK(out.state == STATE_IDLE && out.pump_on == 0U, "disabling auto stops pump immediately");
}

static void test_menu_fsm_and_constraints(void)
{
    watering_config_t cfg;
    watering_fsm_t fsm;
    fsm_outputs_t out;

    g_current_suite = "menu_fsm_and_constraints";

    config_set_defaults(&cfg);
    watering_fsm_init(&fsm, &cfg);

    /* Cycle through all menu pages with KEY_SET */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_LOW_TH, "SET enters MENU_LOW_TH");

    /* Raise low_th using LONG (+5) and clamp against high_th - 5 */
    fsm.edit_cfg.low_th = 64U;
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_UP_LONG, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.low_th == 65U, "low_th clamped to high_th - 5 (65%)");

    /* Next page: HIGH_TH, try lowering below low_th + 5 */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_HIGH_TH, "SET advances to MENU_HIGH_TH");
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_DOWN_LONG, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.high_th == 70U, "high_th clamped to low_th + 5 (70%)");

    /* Advance through Pulse, Soak, AutoMax, ManualMax, CalDry, CalWet, SaveExit */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_PULSE_SEC, "page MENU_PULSE_SEC");
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.pulse_sec == 6U, "pulse_sec incremented to 6");

    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_SOAK_SEC, "page MENU_SOAK_SEC");
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_AUTO_MAX_SEC, "page MENU_AUTO_MAX_SEC");
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_MANUAL_MAX_SEC, "page MENU_MANUAL_MAX_SEC");

    /* CalDry capture rejects span < 100 and accepts valid reading */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_CAL_DRY, "page MENU_CAL_DRY");
    run_step_n(&fsm, 500U, 1380U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.cal_feedback_err == 1U && fsm.edit_cfg.adc_dry == 3100U,
          "CalDry rejects ADC too close to adc_wet");
    run_step_n(&fsm, 0U, 3250U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.cal_feedback_err == 0U && fsm.edit_cfg.adc_dry == 3250U,
          "CalDry captures valid live filtered ADC");

    /* CalWet capture */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_CAL_WET, "page MENU_CAL_WET");
    run_step_n(&fsm, 1000U, 1400U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    CHECK(fsm.edit_cfg.adc_wet == 1400U, "CalWet captures live filtered ADC");

    /* Save&Exit with KEY_DOWN discards edits */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_SAVE_EXIT, "page MENU_SAVE_EXIT");
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_DOWN_SHORT, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_NORMAL && fsm.cfg.pulse_sec == 5U,
          "CANCEL in SAVE&EXIT discards staged edits");

    /* Edit again & confirm save with KEY_UP */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_SHORT, 100U, 1U, &out);
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out); /* low_th=31 */
    run_step_n(&fsm, 500U, 2225U, SOIL_FAULT_NONE, FSM_EVT_SET_LONG, 100U, 1U, &out);
    CHECK(out.menu_page == MENU_NORMAL && fsm.cfg.low_th == 31U && out.save_requested == 1U,
          "SET long press commits edits and requests Flash save");
}

static void test_key_driver_debounce_and_long_press(void)
{
    key_driver_t kd;
    uint8_t ev[KEY_COUNT];
    int i;

    g_current_suite = "key_driver";
    key_driver_init(&kd);

    /* 10 ms bounce must be rejected */
    key_driver_update(&kd, KEY_BIT_UP, 10U, ev);
    CHECK(ev[KEY_ID_UP] == KEY_EVT_NONE, "no event on initial 10 ms press");
    key_driver_update(&kd, 0U, 10U, ev);
    CHECK(ev[KEY_ID_UP] == KEY_EVT_NONE, "10 ms glitch ignored cleanly");

    /* Valid short press: hold 60 ms, release 30 ms */
    for (i = 0; i < 6; ++i) {
        key_driver_update(&kd, KEY_BIT_UP, 10U, ev);
    }
    CHECK(ev[KEY_ID_UP] == KEY_EVT_NONE, "no short event before release");
    key_driver_update(&kd, 0U, 10U, ev);
    CHECK(ev[KEY_ID_UP] == KEY_EVT_NONE, "release debouncing at 10 ms");
    key_driver_update(&kd, 0U, 10U, ev);
    CHECK(ev[KEY_ID_UP] == KEY_EVT_SHORT, "short press fires after 20 ms release debounce");

    /* Long press: hold 1050 ms -> fires LONG once, NO SHORT on release */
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
}

static void test_flash_storage_and_oled_ui(void)
{
    watering_config_t cfg, loaded;
    watering_fsm_t fsm;
    fsm_outputs_t out;
    uint8_t loaded_ok;
    const uint8_t *fb;
    uint8_t fb_on[OLED_FB_SIZE];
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

    /* Single-bit corruption detected by CRC16-CCITT */
    flash_storage_mock_corrupt_byte(10U, 0x04U);
    loaded_ok = flash_storage_load(&loaded);
    CHECK(loaded_ok == 0U && loaded.low_th == 30U, "CRC16 detects corruption and restores defaults");

    /* Invalid hysteresis gap sanitized on save */
    config_set_defaults(&cfg);
    cfg.low_th = 72U;
    cfg.high_th = 70U;
    config_sanitize(&cfg);
    CHECK(cfg.low_th <= (uint8_t)(cfg.high_th - CFG_HYST_MIN_GAP),
          "sanitize enforces low_th <= high_th - 5%");

    /* OLED UI renders non-empty pixels and reacts to ALM:ON -> ALM:OFF toggle */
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

    run_step_n(&fsm, 250U, 2662U, SOIL_FAULT_NONE, FSM_EVT_UP_SHORT, 100U, 1U, &out);
    oled_render_ui(&fsm, &out, 2662U, 2662U);
    fb = oled_get_framebuffer();
    for (i = 0; i < OLED_FB_SIZE; ++i) {
        if (fb[i] != fb_on[i]) diff_bytes++;
    }
    CHECK(diff_bytes > 10, "OLED framebuffer visibly updates when ALM toggles ON->OFF");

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
    test_hysteresis_and_pulse_soak();
    test_auto_timeout_and_sensor_fault_safety();
    test_manual_watering_and_dry_alarm();
    test_menu_fsm_and_constraints();
    test_key_driver_debounce_and_long_press();
    test_flash_storage_and_oled_ui();

    write_report_json();
    printf("Host unit tests: %d/%d passed (%d failed)\n", g_passed, g_total, g_failed);
    return (g_failed == 0) ? 0 : 1;
}
