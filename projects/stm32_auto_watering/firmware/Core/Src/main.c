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
#define PERIOD_OLED_MS      200UL   /* 5 Hz display frame render (<= 1 s req.) */
#define PERIOD_OLED_PAGE_MS  25UL   /* 1 dirty page / 25 ms (~12 ms max @ 100 kHz) */
#define PERIOD_OLED_RETRY_MS 2000UL /* Back off missing-OLED recovery to 2 s (FW-003) */
#define PERIOD_HEARTBEAT_MS 500UL   /* 1 Hz LED blink */
#define PERIOD_UART_MS     1000UL   /* 1 Hz CSV telemetry */

static void enqueue_key_events(key_fifo_t *fifo, const uint8_t ev[KEY_COUNT])
{
    if (ev[KEY_ID_SET] == KEY_EVT_SHORT)    (void)key_fifo_push(fifo, FSM_EVT_SET_SHORT);
    if (ev[KEY_ID_SET] == KEY_EVT_LONG)     (void)key_fifo_push(fifo, FSM_EVT_SET_LONG);
    if (ev[KEY_ID_MANUAL] == KEY_EVT_SHORT) (void)key_fifo_push(fifo, FSM_EVT_MANUAL_SHORT);
    if (ev[KEY_ID_MANUAL] == KEY_EVT_LONG)  (void)key_fifo_push(fifo, FSM_EVT_MANUAL_LONG);
    if (ev[KEY_ID_UP] == KEY_EVT_SHORT)     (void)key_fifo_push(fifo, FSM_EVT_UP_SHORT);
    if (ev[KEY_ID_UP] == KEY_EVT_LONG)      (void)key_fifo_push(fifo, FSM_EVT_UP_LONG);
    if (ev[KEY_ID_DOWN] == KEY_EVT_SHORT)   (void)key_fifo_push(fifo, FSM_EVT_DOWN_SHORT);
    if (ev[KEY_ID_DOWN] == KEY_EVT_LONG)    (void)key_fifo_push(fifo, FSM_EVT_DOWN_LONG);
}

static void emit_telemetry_csv(uint32_t t_ms,
                               const soil_sensor_t *sensor,
                               const watering_fsm_t *fsm,
                               const fsm_outputs_t *out)
{
    hw_uart_write_u32(t_ms);                           hw_uart_putc(',');
    hw_uart_write_u32(sensor->last_raw_adc);           hw_uart_putc(',');
    hw_uart_write_u32(sensor->filtered_adc);           hw_uart_putc(',');
    hw_uart_write_u32(out->moisture_x10);              hw_uart_putc(',');
    hw_uart_puts(watering_state_name(out->state));     hw_uart_putc(',');
    hw_uart_write_u32(out->menu_page);                 hw_uart_putc(',');
    hw_uart_write_u32(out->pump_on);                   hw_uart_putc(',');
    hw_uart_write_u32(out->buzzer_on);                 hw_uart_putc(',');
    hw_uart_write_u32(out->led_dry_on);                hw_uart_putc(',');
    hw_uart_write_u32(fsm->cfg.auto_mode_enabled);     hw_uart_putc(',');
    hw_uart_write_u32(fsm->cfg.dry_alarm_enabled);     hw_uart_putc(',');
    hw_uart_write_u32(fsm->cfg.low_th);                hw_uart_putc(',');
    hw_uart_write_u32(fsm->cfg.high_th);               hw_uart_putc(',');
    hw_uart_write_u32(out->fault_flags);               hw_uart_putc(',');
    hw_uart_write_u32(out->phase_elapsed_ms / 1000UL); hw_uart_putc(',');
    hw_uart_write_u32(out->auto_total_on_ms / 1000UL);
    hw_uart_puts("\r\n");
}

int main(void)
{
    watering_config_t cfg;
    soil_sensor_t sensor;
    key_driver_t keys;
    key_fifo_t key_fifo;
    watering_fsm_t fsm;
    fsm_inputs_t fsm_in;
    fsm_outputs_t fsm_out;
    uint8_t cfg_loaded;

    uint32_t t_key        = 0UL;
    uint32_t t_adc        = 0UL;
    uint32_t t_fsm        = 0UL;
    uint32_t t_oled       = 0UL;
    uint32_t t_oled_page  = 0UL;
    uint32_t t_oled_retry = 0UL;
    uint32_t t_hb         = 0UL;
    uint32_t t_uart       = 0UL;

    hw_init();

    cfg_loaded = flash_storage_load(&cfg);
    soil_sensor_reset(&sensor);
    key_driver_init(&keys);
    key_fifo_init(&key_fifo);
    watering_fsm_init(&fsm, &cfg);

    /* Sample once for initial display; auto-watering stays inhibited until
     * soil_sensor_is_ready() confirms 8 primed healthy samples (FW-004).
     * HW NOTE: Rev B PCB should add 1 MOhm pull-up from SOIL_RAW to 3V3 so
     * an unplugged sensor rails to 4095 (SOIL_FAULT_OPEN_VDD). */
    soil_sensor_update(&sensor, hw_adc_read_soil(), fsm.cfg.adc_dry, fsm.cfg.adc_wet);
    fsm_in.moisture_x10 = sensor.moisture_x10;
    fsm_in.filtered_adc = sensor.filtered_adc;
    fsm_in.sensor_fault = sensor.fault;
    fsm_in.sensor_ready = soil_sensor_is_ready(&sensor);
    fsm_in.key_event    = FSM_EVT_NONE;
    watering_fsm_step(&fsm, &fsm_in, 0UL, &fsm_out);

    (void)oled_init();
    oled_render_ui(&fsm, &fsm_out, sensor.last_raw_adc, sensor.filtered_adc);
    (void)oled_flush();

    hw_uart_puts("# STM32F103C8T6 Auto Watering System Boot\r\n");
    hw_uart_puts("# cfg_source=");
    hw_uart_puts(cfg_loaded ? "flash_p63\r\n" : "defaults\r\n");
    if (hw_adc_cal_failed()) {
        hw_uart_puts("# WARN: ADC calibration timeout\r\n");
    }
    hw_uart_puts("t_ms,raw_adc,filt_adc,moisture_x10,state,menu,pump,buzzer,led_dry,auto_en,alm_en,low_th,high_th,fault,phase_s,auto_tot_s\r\n");

    for (;;) {
        uint32_t now = hw_millis();
        hw_iwdg_feed();

        /* 10 ms key scan & debounce with actual elapsed dt_ms + FIFO (FW-012) */
        if ((now - t_key) >= PERIOD_KEY_MS) {
            uint32_t dt_key = now - t_key;
            uint8_t ev[KEY_COUNT];
            t_key = now;
            if (dt_key > 1000UL) {
                dt_key = 1000UL;
            }
            key_driver_update(&keys, hw_read_keys_raw(), (uint16_t)dt_key, ev);
            enqueue_key_events(&key_fifo, ev);
        }

        /* 100 ms ADC sample & 8-median + 4-MA filtering */
        if ((now - t_adc) >= PERIOD_ADC_MS) {
            uint16_t raw = hw_adc_read_soil();
            t_adc = now;
            soil_sensor_update(&sensor, raw, fsm.cfg.adc_dry, fsm.cfg.adc_wet);
        }

        /* 100 ms FSM step & actuator outputs with actual elapsed dt_ms (FW-012) */
        if ((now - t_fsm) >= PERIOD_FSM_MS) {
            uint32_t dt_fsm = now - t_fsm;
            t_fsm = now;
            fsm_in.moisture_x10 = sensor.moisture_x10;
            fsm_in.filtered_adc = sensor.filtered_adc;
            fsm_in.sensor_fault = sensor.fault;
            fsm_in.sensor_ready = soil_sensor_is_ready(&sensor);
            fsm_in.key_event    = key_fifo_pop(&key_fifo);

            watering_fsm_step(&fsm, &fsm_in, dt_fsm, &fsm_out);

            hw_set_pump(fsm_out.pump_on);
            hw_set_buzzer(fsm_out.buzzer_on);
            hw_set_led_dry(fsm_out.led_dry_on);
            hw_set_led_auto(fsm_out.led_auto_on);

            if (fsm_out.save_requested) {
                if (!flash_storage_save(&fsm.cfg)) {
                    watering_fsm_set_save_error(&fsm, 1U);
                    hw_uart_puts("# WARN: flash save failed\r\n");
                } else {
                    watering_fsm_set_save_error(&fsm, 0U);
                }
                watering_fsm_ack_save(&fsm);
            }
        }

        /* Cooperative OLED refresh (FW-003, FW-010, FW-012):
         *   - Frame render every 200 ms (5 Hz)
         *   - Flush 1 dirty page every 25 ms (~12 ms max I2C stall @ 100 kHz)
         *   - Reconnect missing OLED at most every 2000 ms */
        if (!oled_is_online()) {
            if ((now - t_oled_retry) >= PERIOD_OLED_RETRY_MS) {
                t_oled_retry = now;
                hw_i2c_recover();
                (void)oled_init();
                if (oled_is_online()) {
                    oled_render_ui(&fsm, &fsm_out, sensor.last_raw_adc, sensor.filtered_adc);
                    oled_flush_start();
                }
            }
        } else {
            if ((now - t_oled) >= PERIOD_OLED_MS && !oled_flush_busy()) {
                t_oled = now;
                oled_render_ui(&fsm, &fsm_out, sensor.last_raw_adc, sensor.filtered_adc);
                oled_flush_start();
            }
            if (oled_flush_busy() && (now - t_oled_page) >= PERIOD_OLED_PAGE_MS) {
                t_oled_page = now;
                if (oled_flush_step() != 0) {
                    t_oled_retry = now;
                }
            }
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
