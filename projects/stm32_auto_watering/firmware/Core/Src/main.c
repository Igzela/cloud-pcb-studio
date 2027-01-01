#include "stm32f103_hw.h"
#include "soil_sensor.h"
#include "flash_storage.h"
#include "key_driver.h"
#include "watering_fsm.h"
#include "oled_ssd1306.h"

/* Cooperative task periods (ms) */
#define PERIOD_KEY_MS        10UL
#define PERIOD_ADC_MS       100UL   /* 10 Hz sampling (<= 1 s requirement) */
#define PERIOD_FSM_MS       100UL   /* 10 Hz control update */
#define PERIOD_OLED_MS      200UL   /* 5 Hz display refresh (<= 1 s requirement) */
#define PERIOD_HEARTBEAT_MS 500UL   /* 1 Hz LED blink */
#define PERIOD_UART_MS     1000UL   /* 1 Hz CSV telemetry */

static fsm_key_event_t translate_key_events(const uint8_t ev[KEY_COUNT])
{
    if (ev[KEY_ID_SET] == KEY_EVT_SHORT)    return FSM_EVT_SET_SHORT;
    if (ev[KEY_ID_SET] == KEY_EVT_LONG)     return FSM_EVT_SET_LONG;
    if (ev[KEY_ID_MANUAL] == KEY_EVT_SHORT) return FSM_EVT_MANUAL_SHORT;
    if (ev[KEY_ID_MANUAL] == KEY_EVT_LONG)  return FSM_EVT_MANUAL_LONG;
    if (ev[KEY_ID_UP] == KEY_EVT_SHORT)     return FSM_EVT_UP_SHORT;
    if (ev[KEY_ID_UP] == KEY_EVT_LONG)      return FSM_EVT_UP_LONG;
    if (ev[KEY_ID_DOWN] == KEY_EVT_SHORT)   return FSM_EVT_DOWN_SHORT;
    if (ev[KEY_ID_DOWN] == KEY_EVT_LONG)    return FSM_EVT_DOWN_LONG;
    return FSM_EVT_NONE;
}

static void emit_telemetry_csv(uint32_t t_ms,
                               const soil_sensor_t *sensor,
                               const watering_fsm_t *fsm,
                               const fsm_outputs_t *out)
{
    hw_uart_write_u32(t_ms);                         hw_uart_putc(',');
    hw_uart_write_u32(sensor->last_raw_adc);         hw_uart_putc(',');
    hw_uart_write_u32(sensor->filtered_adc);         hw_uart_putc(',');
    hw_uart_write_u32(out->moisture_x10);            hw_uart_putc(',');
    hw_uart_puts(watering_state_name(out->state));   hw_uart_putc(',');
    hw_uart_write_u32(out->menu_page);               hw_uart_putc(',');
    hw_uart_write_u32(out->pump_on);                 hw_uart_putc(',');
    hw_uart_write_u32(out->buzzer_on);               hw_uart_putc(',');
    hw_uart_write_u32(out->led_dry_on);              hw_uart_putc(',');
    hw_uart_write_u32(fsm->cfg.auto_mode_enabled);   hw_uart_putc(',');
    hw_uart_write_u32(fsm->cfg.dry_alarm_enabled);   hw_uart_putc(',');
    hw_uart_write_u32(fsm->cfg.low_th);              hw_uart_putc(',');
    hw_uart_write_u32(fsm->cfg.high_th);             hw_uart_putc(',');
    hw_uart_write_u32(out->fault_flags);             hw_uart_putc(',');
    hw_uart_write_u32(out->phase_elapsed_ms / 1000UL); hw_uart_putc(',');
    hw_uart_write_u32(out->auto_total_on_ms / 1000UL);
    hw_uart_puts("\r\n");
}

int main(void)
{
    watering_config_t cfg;
    soil_sensor_t sensor;
    key_driver_t keys;
    watering_fsm_t fsm;
    fsm_inputs_t fsm_in;
    fsm_outputs_t fsm_out;
    uint8_t pending_key_evt = FSM_EVT_NONE;
    uint8_t cfg_loaded;

    uint32_t t_key  = 0UL;
    uint32_t t_adc  = 0UL;
    uint32_t t_fsm  = 0UL;
    uint32_t t_oled = 0UL;
    uint32_t t_hb   = 0UL;
    uint32_t t_uart = 0UL;

    hw_init();

    cfg_loaded = flash_storage_load(&cfg);
    soil_sensor_reset(&sensor);
    key_driver_init(&keys);
    watering_fsm_init(&fsm, &cfg);

    /* Seed initial sensor sample & FSM output before first OLED draw */
    soil_sensor_update(&sensor, hw_adc_read_soil(), fsm.cfg.adc_dry, fsm.cfg.adc_wet);
    fsm_in.moisture_x10 = sensor.moisture_x10;
    fsm_in.filtered_adc = sensor.filtered_adc;
    fsm_in.sensor_fault = sensor.fault;
    fsm_in.key_event    = FSM_EVT_NONE;
    watering_fsm_step(&fsm, &fsm_in, 0UL, &fsm_out);

    (void)oled_init();
    oled_render_ui(&fsm, &fsm_out, sensor.last_raw_adc, sensor.filtered_adc);
    (void)oled_flush();

    hw_uart_puts("# STM32F103C8T6 Auto Watering System Boot\r\n");
    hw_uart_puts("# cfg_source=");
    hw_uart_puts(cfg_loaded ? "flash_p63\r\n" : "defaults\r\n");
    hw_uart_puts("t_ms,raw_adc,filt_adc,moisture_x10,state,menu,pump,buzzer,led_dry,auto_en,alm_en,low_th,high_th,fault,phase_s,auto_tot_s\r\n");

    for (;;) {
        uint32_t now = hw_millis();
        hw_iwdg_feed();

        /* 10 ms key scan & debounce */
        if ((now - t_key) >= PERIOD_KEY_MS) {
            uint8_t ev[KEY_COUNT];
            fsm_key_event_t mapped;
            t_key = now;
            key_driver_update(&keys, hw_read_keys_raw(), (uint16_t)PERIOD_KEY_MS, ev);
            mapped = translate_key_events(ev);
            if (mapped != FSM_EVT_NONE) {
                pending_key_evt = (uint8_t)mapped;
            }
        }

        /* 100 ms ADC sample & 8-median + 4-MA filtering */
        if ((now - t_adc) >= PERIOD_ADC_MS) {
            uint16_t raw = hw_adc_read_soil();
            t_adc = now;
            soil_sensor_update(&sensor, raw, fsm.cfg.adc_dry, fsm.cfg.adc_wet);
        }

        /* 100 ms FSM step & actuator outputs */
        if ((now - t_fsm) >= PERIOD_FSM_MS) {
            t_fsm = now;
            fsm_in.moisture_x10 = sensor.moisture_x10;
            fsm_in.filtered_adc = sensor.filtered_adc;
            fsm_in.sensor_fault = sensor.fault;
            fsm_in.key_event    = pending_key_evt;
            pending_key_evt     = FSM_EVT_NONE;

            watering_fsm_step(&fsm, &fsm_in, PERIOD_FSM_MS, &fsm_out);

            hw_set_pump(fsm_out.pump_on);
            hw_set_buzzer(fsm_out.buzzer_on);
            hw_set_led_dry(fsm_out.led_dry_on);
            hw_set_led_auto(fsm_out.led_auto_on);

            if (fsm_out.save_requested) {
                (void)flash_storage_save(&fsm.cfg);
                watering_fsm_ack_save(&fsm);
            }
        }

        /* 200 ms OLED refresh (5 Hz) with automatic reconnect attempt */
        if ((now - t_oled) >= PERIOD_OLED_MS) {
            t_oled = now;
            if (!oled_is_online()) {
                hw_i2c_recover();
                (void)oled_init();
            }
            oled_render_ui(&fsm, &fsm_out, sensor.last_raw_adc, sensor.filtered_adc);
            (void)oled_flush();
        }

        /* 500 ms heartbeat LED (PC13) */
        if ((now - t_hb) >= PERIOD_HEARTBEAT_MS) {
            t_hb = now;
            hw_toggle_led_run();
        }

        /* 1000 ms USART1 CSV telemetry */
        if ((now - t_uart) >= PERIOD_UART_MS) {
            t_uart = now;
            emit_telemetry_csv(now, &sensor, &fsm, &fsm_out);
        }
    }
}
