#include "soil_sensor.h"
#include "watering_fsm.h"
#include "flash_storage.h"
#include "key_driver.h"
#include "oled_ssd1306.h"

/* ============================================================================
 * Flat C ABI bridge for Python ctypes SIL simulation (libwatering_core.so)
 * Directly wraps the real production firmware C modules (no re-implementation).
 * ============================================================================ */

typedef struct {
    watering_config_t cfg;
    soil_sensor_t     sensor;
    watering_fsm_t    fsm;
    fsm_outputs_t     last_out;
    uint32_t          sim_time_ms;
} sil_instance_t;

static sil_instance_t g_sil;

void sil_init(uint8_t low_th,
              uint8_t high_th,
              uint16_t pulse_sec,
              uint16_t soak_sec,
              uint16_t auto_max_total_sec,
              uint16_t manual_max_sec,
              uint16_t adc_dry,
              uint16_t adc_wet,
              uint8_t dry_alarm_enabled,
              uint8_t auto_mode_enabled)
{
    config_set_defaults(&g_sil.cfg);
    g_sil.cfg.low_th = low_th;
    g_sil.cfg.high_th = high_th;
    g_sil.cfg.pulse_sec = pulse_sec;
    g_sil.cfg.soak_sec = soak_sec;
    g_sil.cfg.auto_max_total_sec = auto_max_total_sec;
    g_sil.cfg.manual_max_sec = manual_max_sec;
    g_sil.cfg.adc_dry = adc_dry;
    g_sil.cfg.adc_wet = adc_wet;
    g_sil.cfg.dry_alarm_enabled = dry_alarm_enabled;
    g_sil.cfg.auto_mode_enabled = auto_mode_enabled;
    config_sanitize(&g_sil.cfg);

    soil_sensor_reset(&g_sil.sensor);
    watering_fsm_init(&g_sil.fsm, &g_sil.cfg);
    g_sil.sim_time_ms = 0U;
}

typedef struct {
    uint32_t t_ms;
    uint16_t raw_adc;
    uint16_t median_adc;
    uint16_t filtered_adc;
    uint16_t moisture_x10;
    uint8_t  moisture_pct;
    uint8_t  sensor_fault;
    uint8_t  state;
    uint8_t  menu_page;
    uint8_t  fault_flags;
    uint8_t  last_stop_reason;
    uint8_t  pump_on;
    uint8_t  buzzer_on;
    uint8_t  led_dry_on;
    uint8_t  led_auto_on;
    uint8_t  dry_alert_active;
    uint8_t  dry_alarm_enabled;
    uint8_t  auto_mode_enabled;
    uint8_t  dry_alert_muted;
    uint8_t  reserved[2];
    uint32_t phase_elapsed_ms;
    uint32_t auto_total_on_ms;
    uint16_t episode_pulse_count;
    uint16_t reserved2;
} sil_step_result_t;

_Static_assert(sizeof(sil_step_result_t) == 40U, "sil_step_result_t ABI size must be 40 bytes");

void sil_step(uint16_t raw_adc,
              uint8_t key_event,
              uint32_t dt_ms,
              sil_step_result_t *res)
{
    fsm_inputs_t in;
    uint8_t s_fault;

    s_fault = soil_sensor_update(&g_sil.sensor,
                                 raw_adc,
                                 g_sil.fsm.cfg.adc_dry,
                                 g_sil.fsm.cfg.adc_wet);

    in.moisture_x10 = g_sil.sensor.moisture_x10;
    in.filtered_adc = g_sil.sensor.filtered_adc;
    in.sensor_fault = s_fault;
    in.sensor_ready = soil_sensor_is_ready(&g_sil.sensor);
    in.key_event    = key_event;

    watering_fsm_step(&g_sil.fsm, &in, dt_ms, &g_sil.last_out);
    g_sil.sim_time_ms += dt_ms;

    if (res != 0) {
        res->t_ms                = g_sil.sim_time_ms;
        res->raw_adc             = g_sil.sensor.last_raw_adc;
        res->median_adc          = g_sil.sensor.median_adc;
        res->filtered_adc        = g_sil.sensor.filtered_adc;
        res->moisture_x10        = g_sil.sensor.moisture_x10;
        res->moisture_pct        = g_sil.sensor.moisture_pct;
        res->sensor_fault        = s_fault;
        res->state               = g_sil.last_out.state;
        res->menu_page           = g_sil.last_out.menu_page;
        res->fault_flags         = g_sil.last_out.fault_flags;
        res->last_stop_reason    = g_sil.last_out.last_stop_reason;
        res->pump_on             = g_sil.last_out.pump_on;
        res->buzzer_on           = g_sil.last_out.buzzer_on;
        res->led_dry_on          = g_sil.last_out.led_dry_on;
        res->led_auto_on         = g_sil.last_out.led_auto_on;
        res->dry_alert_active    = g_sil.last_out.dry_alert_active;
        res->dry_alarm_enabled   = g_sil.fsm.cfg.dry_alarm_enabled;
        res->auto_mode_enabled   = g_sil.fsm.cfg.auto_mode_enabled;
        res->dry_alert_muted     = g_sil.last_out.dry_alert_muted;
        res->reserved[0]         = 0U;
        res->reserved[1]         = 0U;
        res->phase_elapsed_ms    = g_sil.last_out.phase_elapsed_ms;
        res->auto_total_on_ms    = g_sil.last_out.auto_total_on_ms;
        res->episode_pulse_count = g_sil.last_out.episode_pulse_count;
        res->reserved2           = 0U;
    }
}

uint16_t sil_map_adc(uint16_t adc_val, uint16_t adc_dry, uint16_t adc_wet, uint8_t *ok)
{
    uint16_t out = 0U;
    uint8_t valid = soil_sensor_map_adc(adc_val, adc_dry, adc_wet, &out);
    if (ok != 0) {
        *ok = valid;
    }
    return out;
}

const uint8_t *sil_render_oled(void)
{
    oled_render_ui(&g_sil.fsm,
                   &g_sil.last_out,
                   g_sil.sensor.last_raw_adc,
                   g_sil.sensor.filtered_adc);
    return oled_get_framebuffer();
}
