#include "watering_fsm.h"
#include "soil_sensor.h"

static void stop_to_idle(watering_fsm_t *ctx, uint8_t reason)
{
    ctx->state = STATE_IDLE;
    ctx->phase_elapsed_ms = 0U;
    ctx->auto_total_on_ms = 0U;
    ctx->episode_pulse_count = 0U;
    ctx->last_stop_reason = reason;
}

static uint8_t handle_menu_event(watering_fsm_t *ctx,
                                 const fsm_inputs_t *in,
                                 uint8_t any_sensor_fault)
{
    uint8_t evt = in->key_event;
    watering_config_t *ec = &ctx->edit_cfg;
    uint16_t low_x10 = (uint16_t)((uint16_t)ctx->cfg.low_th * 10U);
    uint8_t cal_adc_bad = (in->filtered_adc <= SOIL_ADC_FAULT_LOW ||
                           in->filtered_adc >= SOIL_ADC_FAULT_HIGH)
                              ? 1U
                              : 0U;

    if (evt == FSM_EVT_NONE) {
        return 0U;
    }

    if (ctx->menu_page == MENU_NORMAL) {
        switch (evt) {
        case FSM_EVT_SET_SHORT:
        case FSM_EVT_SET_LONG:
            /* Enter interactive settings menu; stop pump safely */
            ctx->edit_cfg = ctx->cfg;
            ctx->cal_feedback_err = 0U;
            ctx->menu_idle_ms = 0U;
            if (ctx->state == STATE_AUTO_WATERING ||
                ctx->state == STATE_AUTO_SOAKING ||
                ctx->state == STATE_MANUAL_WATERING) {
                stop_to_idle(ctx, STOP_MENU_ENTERED);
            }
            ctx->menu_page = MENU_LOW_TH;
            break;

        case FSM_EVT_UP_SHORT:
            /* During an active dry alert, UP_SHORT toggles a RAM-only mute for
             * this episode (auto-clears at low_th + 3%) without altering Flash
             * or silencing hardware/timeout fault buzzers (FW-007).
             * Otherwise it toggles persistent cfg.dry_alarm_enabled. */
            if (!any_sensor_fault &&
                in->moisture_x10 < low_x10 &&
                ctx->cfg.dry_alarm_enabled != 0U) {
                ctx->dry_alert_muted = (ctx->dry_alert_muted != 0U) ? 0U : 1U;
            } else {
                ctx->cfg.dry_alarm_enabled = (ctx->cfg.dry_alarm_enabled != 0U) ? 0U : 1U;
                ctx->dry_alert_muted = 0U;
                config_update_crc(&ctx->cfg);
                ctx->save_requested = 1U;
            }
            break;

        case FSM_EVT_UP_LONG:
            /* Long-press UP always toggles persistent dry_alarm_enabled */
            ctx->cfg.dry_alarm_enabled = (ctx->cfg.dry_alarm_enabled != 0U) ? 0U : 1U;
            ctx->dry_alert_muted = 0U;
            config_update_crc(&ctx->cfg);
            ctx->save_requested = 1U;
            break;

        case FSM_EVT_DOWN_SHORT:
            /* If timeout fault is latched, clear it with a 2 s settle hold so
             * the pump does not immediately restart on the same tick (FW-013). */
            if (ctx->state == STATE_FAULT_TIMEOUT) {
                ctx->fault_flags &= (uint8_t)(~FAULT_AUTO_TIMEOUT);
                stop_to_idle(ctx, STOP_NONE);
                ctx->fault_clear_hold_ms = FSM_FAULT_CLEAR_HOLD_MS;
                return 1U;
            } else {
                ctx->cfg.auto_mode_enabled = (ctx->cfg.auto_mode_enabled != 0U) ? 0U : 1U;
                if (!ctx->cfg.auto_mode_enabled &&
                    (ctx->state == STATE_AUTO_WATERING || ctx->state == STATE_AUTO_SOAKING)) {
                    stop_to_idle(ctx, STOP_MODE_DISABLED);
                }
                config_update_crc(&ctx->cfg);
                ctx->save_requested = 1U;
            }
            break;

        case FSM_EVT_MANUAL_SHORT:
        case FSM_EVT_MANUAL_LONG:
            /* Timed manual override: intentionally allowed even during sensor
             * fault or boot warm-up for emergency hand-watering; strictly
             * bounded by cfg.manual_max_sec (default 15 s, max 60 s) (FW-018). */
            if (ctx->state == STATE_MANUAL_WATERING) {
                stop_to_idle(ctx, STOP_MANUAL_USER);
            } else {
                ctx->state = STATE_MANUAL_WATERING;
                ctx->phase_elapsed_ms = 0U;
                ctx->auto_total_on_ms = 0U;
                ctx->episode_pulse_count = 0U;
                ctx->fault_flags &= (uint8_t)(~FAULT_AUTO_TIMEOUT);
                ctx->fault_clear_hold_ms = 0U;
                ctx->last_stop_reason = STOP_NONE;
            }
            break;

        default:
            break;
        }
        return 0U;
    }

    /* Inside settings menu: any key resets inactivity auto-cancel timer (FW-013) */
    ctx->menu_idle_ms = 0U;

    if (evt == FSM_EVT_SET_SHORT) {
        if (ctx->menu_page == MENU_SAVE_EXIT) {
            config_sanitize(ec);
            ctx->cfg = *ec;
            ctx->save_requested = 1U;
            ctx->cal_feedback_err = 0U;
            ctx->menu_page = MENU_NORMAL;
        } else {
            ctx->cal_feedback_err = 0U;
            ctx->menu_page = (uint8_t)(ctx->menu_page + 1U);
        }
        return 0U;
    }

    if (evt == FSM_EVT_SET_LONG) {
        /* Long press SET saves and exits from any menu page */
        config_sanitize(ec);
        ctx->cfg = *ec;
        ctx->save_requested = 1U;
        ctx->cal_feedback_err = 0U;
        ctx->menu_page = MENU_NORMAL;
        return 0U;
    }

    switch (ctx->menu_page) {
    case MENU_LOW_TH:
        if (evt == FSM_EVT_UP_SHORT || evt == FSM_EVT_UP_LONG) {
            uint8_t max_low = (uint8_t)(ec->high_th - CFG_HYST_MIN_GAP);
            uint8_t step = (evt == FSM_EVT_UP_LONG) ? 5U : 1U;
            uint16_t next = (uint16_t)ec->low_th + step;
            ec->low_th = (next > max_low) ? max_low : (uint8_t)next;
        } else if (evt == FSM_EVT_DOWN_SHORT || evt == FSM_EVT_DOWN_LONG) {
            uint8_t step = (evt == FSM_EVT_DOWN_LONG) ? 5U : 1U;
            ec->low_th = (ec->low_th > (uint8_t)(CFG_LOW_TH_MIN + step))
                             ? (uint8_t)(ec->low_th - step)
                             : CFG_LOW_TH_MIN;
        }
        break;

    case MENU_HIGH_TH:
        if (evt == FSM_EVT_UP_SHORT || evt == FSM_EVT_UP_LONG) {
            uint8_t step = (evt == FSM_EVT_UP_LONG) ? 5U : 1U;
            uint16_t next = (uint16_t)ec->high_th + step;
            ec->high_th = (next > CFG_HIGH_TH_MAX) ? CFG_HIGH_TH_MAX : (uint8_t)next;
        } else if (evt == FSM_EVT_DOWN_SHORT || evt == FSM_EVT_DOWN_LONG) {
            uint8_t min_high = (uint8_t)(ec->low_th + CFG_HYST_MIN_GAP);
            uint8_t step = (evt == FSM_EVT_DOWN_LONG) ? 5U : 1U;
            ec->high_th = (ec->high_th > (uint8_t)(min_high + step))
                              ? (uint8_t)(ec->high_th - step)
                              : min_high;
        }
        break;

    case MENU_PULSE_SEC:
        if (evt == FSM_EVT_UP_SHORT || evt == FSM_EVT_UP_LONG) {
            if (ec->pulse_sec < CFG_PULSE_SEC_MAX) {
                ec->pulse_sec++;
            }
        } else if (evt == FSM_EVT_DOWN_SHORT || evt == FSM_EVT_DOWN_LONG) {
            if (ec->pulse_sec > CFG_PULSE_SEC_MIN) {
                ec->pulse_sec--;
            }
        }
        break;

    case MENU_SOAK_SEC:
        if (evt == FSM_EVT_UP_SHORT || evt == FSM_EVT_UP_LONG) {
            uint16_t next = (uint16_t)(ec->soak_sec + ((evt == FSM_EVT_UP_LONG) ? 5U : 1U));
            ec->soak_sec = (next > CFG_SOAK_SEC_MAX) ? CFG_SOAK_SEC_MAX : next;
        } else if (evt == FSM_EVT_DOWN_SHORT || evt == FSM_EVT_DOWN_LONG) {
            uint16_t step = (evt == FSM_EVT_DOWN_LONG) ? 5U : 1U;
            ec->soak_sec = (ec->soak_sec > (uint16_t)(CFG_SOAK_SEC_MIN + step))
                               ? (uint16_t)(ec->soak_sec - step)
                               : CFG_SOAK_SEC_MIN;
        }
        break;

    case MENU_AUTO_MAX_SEC:
        if (evt == FSM_EVT_UP_SHORT || evt == FSM_EVT_UP_LONG) {
            uint16_t next = (uint16_t)(ec->auto_max_total_sec + 5U);
            ec->auto_max_total_sec = (next > CFG_AUTO_MAX_SEC_MAX) ? CFG_AUTO_MAX_SEC_MAX : next;
        } else if (evt == FSM_EVT_DOWN_SHORT || evt == FSM_EVT_DOWN_LONG) {
            ec->auto_max_total_sec = (ec->auto_max_total_sec > (uint16_t)(CFG_AUTO_MAX_SEC_MIN + 5U))
                                         ? (uint16_t)(ec->auto_max_total_sec - 5U)
                                         : CFG_AUTO_MAX_SEC_MIN;
        }
        break;

    case MENU_MANUAL_MAX_SEC:
        if (evt == FSM_EVT_UP_SHORT || evt == FSM_EVT_UP_LONG) {
            if (ec->manual_max_sec < CFG_MANUAL_MAX_SEC_MAX) {
                ec->manual_max_sec++;
            }
        } else if (evt == FSM_EVT_DOWN_SHORT || evt == FSM_EVT_DOWN_LONG) {
            if (ec->manual_max_sec > CFG_MANUAL_MAX_SEC_MIN) {
                ec->manual_max_sec--;
            }
        }
        break;

    case MENU_CAL_DRY:
        if (evt == FSM_EVT_UP_SHORT || evt == FSM_EVT_UP_LONG) {
            /* Capture current live filtered ADC as dry reference (reject fault bands, FW-018) */
            if (!any_sensor_fault && !cal_adc_bad &&
                soil_sensor_cal_valid(in->filtered_adc, ec->adc_wet)) {
                ec->adc_dry = in->filtered_adc;
                ctx->cal_feedback_err = 0U;
            } else {
                ctx->cal_feedback_err = 1U;
            }
        } else if (evt == FSM_EVT_DOWN_SHORT || evt == FSM_EVT_DOWN_LONG) {
            if (soil_sensor_cal_valid(CFG_DEFAULT_ADC_DRY, ec->adc_wet)) {
                ec->adc_dry = CFG_DEFAULT_ADC_DRY;
                ctx->cal_feedback_err = 0U;
            }
        }
        break;

    case MENU_CAL_WET:
        if (evt == FSM_EVT_UP_SHORT || evt == FSM_EVT_UP_LONG) {
            /* Capture current live filtered ADC as wet reference (reject fault bands, FW-018) */
            if (!any_sensor_fault && !cal_adc_bad &&
                soil_sensor_cal_valid(ec->adc_dry, in->filtered_adc)) {
                ec->adc_wet = in->filtered_adc;
                ctx->cal_feedback_err = 0U;
            } else {
                ctx->cal_feedback_err = 1U;
            }
        } else if (evt == FSM_EVT_DOWN_SHORT || evt == FSM_EVT_DOWN_LONG) {
            if (soil_sensor_cal_valid(ec->adc_dry, CFG_DEFAULT_ADC_WET)) {
                ec->adc_wet = CFG_DEFAULT_ADC_WET;
                ctx->cal_feedback_err = 0U;
            }
        }
        break;

    case MENU_SAVE_EXIT:
        if (evt == FSM_EVT_UP_SHORT || evt == FSM_EVT_UP_LONG) {
            /* Confirm save & exit */
            config_sanitize(ec);
            ctx->cfg = *ec;
            ctx->save_requested = 1U;
            ctx->cal_feedback_err = 0U;
            ctx->menu_page = MENU_NORMAL;
        } else if (evt == FSM_EVT_DOWN_SHORT || evt == FSM_EVT_DOWN_LONG) {
            /* Cancel edits & exit */
            ctx->edit_cfg = ctx->cfg;
            ctx->cal_feedback_err = 0U;
            ctx->menu_page = MENU_NORMAL;
        }
        break;

    default:
        ctx->menu_page = MENU_NORMAL;
        break;
    }
    return 0U;
}

void watering_fsm_init(watering_fsm_t *ctx, const watering_config_t *initial_cfg)
{
    if (ctx == 0) {
        return;
    }
    if (initial_cfg != 0) {
        ctx->cfg = *initial_cfg;
        config_sanitize(&ctx->cfg);
    } else {
        config_set_defaults(&ctx->cfg);
    }
    ctx->edit_cfg = ctx->cfg;
    ctx->state = STATE_IDLE;
    ctx->menu_page = MENU_NORMAL;
    ctx->fault_flags = FAULT_NONE;
    ctx->last_stop_reason = STOP_NONE;
    ctx->save_requested = 0U;
    ctx->save_error = 0U;
    ctx->dry_alert_muted = 0U;
    ctx->phase_elapsed_ms = 0U;
    ctx->auto_total_on_ms = 0U;
    ctx->alert_blink_ms = 0U;
    ctx->menu_idle_ms = 0U;
    ctx->fault_clear_hold_ms = 0U;
    ctx->episode_pulse_count = 0U;
    ctx->cal_feedback_err = 0U;
}

void watering_fsm_ack_save(watering_fsm_t *ctx)
{
    if (ctx != 0) {
        ctx->save_requested = 0U;
    }
}

void watering_fsm_set_save_error(watering_fsm_t *ctx, uint8_t err)
{
    if (ctx != 0) {
        ctx->save_error = (err != 0U) ? 1U : 0U;
    }
}

void watering_fsm_step(watering_fsm_t *ctx,
                       const fsm_inputs_t *in,
                       uint32_t dt_ms,
                       fsm_outputs_t *out)
{
    uint16_t low_x10;
    uint16_t high_x10;
    uint32_t pulse_limit_ms;
    uint32_t soak_limit_ms;
    uint32_t auto_max_ms;
    uint32_t manual_max_ms;
    uint8_t sensor_hw_fault;
    uint8_t cal_fault;
    uint8_t any_sensor_fault;
    uint8_t skip_auto_start;
    uint8_t dry_alert = 0U;
    uint8_t pump_on = 0U;
    uint8_t buzzer_on = 0U;
    uint8_t led_dry_on = 0U;
    uint32_t phase_limit_ms = 0U;

    if (ctx == 0 || in == 0 || out == 0) {
        return;
    }

    /* Update live sensor / calibration fault flags */
    ctx->fault_flags &= (uint8_t)(FAULT_AUTO_TIMEOUT);
    sensor_hw_fault = (in->sensor_fault == SOIL_FAULT_OPEN_VDD ||
                       in->sensor_fault == SOIL_FAULT_SHORT_GND) ? 1U : 0U;
    cal_fault = (!soil_sensor_cal_valid(ctx->cfg.adc_dry, ctx->cfg.adc_wet) ||
                 in->sensor_fault == SOIL_FAULT_CAL_INVALID) ? 1U : 0U;
    if (in->sensor_fault == SOIL_FAULT_OPEN_VDD) {
        ctx->fault_flags |= FAULT_SENSOR_OPEN;
    }
    if (in->sensor_fault == SOIL_FAULT_SHORT_GND) {
        ctx->fault_flags |= FAULT_SENSOR_SHORT;
    }
    if (cal_fault) {
        ctx->fault_flags |= FAULT_CAL_INVALID;
    }
    any_sensor_fault = (sensor_hw_fault || cal_fault) ? 1U : 0U;

    /* Process key event before state transitions */
    skip_auto_start = handle_menu_event(ctx, in, any_sensor_fault);

    /* Menu inactivity auto-cancel discards unsaved edits (FW-013) */
    if (ctx->menu_page != MENU_NORMAL && in->key_event == FSM_EVT_NONE) {
        ctx->menu_idle_ms += dt_ms;
        if (ctx->menu_idle_ms >= FSM_MENU_TIMEOUT_MS) {
            ctx->edit_cfg = ctx->cfg;
            ctx->cal_feedback_err = 0U;
            ctx->menu_page = MENU_NORMAL;
            ctx->menu_idle_ms = 0U;
        }
    }

    /* Count down post-fault-clear settle hold (never on the clearing tick, FW-013) */
    if (!skip_auto_start && ctx->fault_clear_hold_ms > 0U) {
        if (dt_ms >= ctx->fault_clear_hold_ms) {
            ctx->fault_clear_hold_ms = 0U;
        } else {
            ctx->fault_clear_hold_ms -= dt_ms;
        }
    }

    low_x10 = (uint16_t)((uint16_t)ctx->cfg.low_th * 10U);
    high_x10 = (uint16_t)((uint16_t)ctx->cfg.high_th * 10U);
    pulse_limit_ms = (uint32_t)ctx->cfg.pulse_sec * 1000UL;
    soak_limit_ms = (uint32_t)ctx->cfg.soak_sec * 1000UL;
    auto_max_ms = (uint32_t)ctx->cfg.auto_max_total_sec * 1000UL;
    manual_max_ms = (uint32_t)ctx->cfg.manual_max_sec * 1000UL;

    /* Auto-clear RAM-only dry mute once soil recovers above low_th + 3% (FW-007) */
    if (ctx->cfg.dry_alarm_enabled == 0U ||
        (!any_sensor_fault && in->moisture_x10 >= (uint16_t)(low_x10 + FSM_DRY_MUTE_CLEAR_HYST))) {
        ctx->dry_alert_muted = 0U;
    }

    /* Sensor fault immediately aborts auto watering for safety */
    if (any_sensor_fault &&
        (ctx->state == STATE_AUTO_WATERING || ctx->state == STATE_AUTO_SOAKING)) {
        stop_to_idle(ctx, STOP_SENSOR_FAULT);
    }

    /* Main control FSM */
    switch (ctx->state) {
    case STATE_IDLE:
        if (ctx->menu_page == MENU_NORMAL &&
            ctx->cfg.auto_mode_enabled != 0U &&
            in->sensor_ready != 0U &&
            !skip_auto_start &&
            ctx->fault_clear_hold_ms == 0U &&
            !any_sensor_fault &&
            (ctx->fault_flags & FAULT_AUTO_TIMEOUT) == 0U &&
            in->moisture_x10 < low_x10) {
            ctx->state = STATE_AUTO_WATERING;
            ctx->phase_elapsed_ms = 0U;
            ctx->auto_total_on_ms = 0U;
            ctx->episode_pulse_count = 1U;
            ctx->last_stop_reason = STOP_NONE;
            pump_on = 1U;
            phase_limit_ms = pulse_limit_ms;
        }
        break;

    case STATE_AUTO_WATERING:
        ctx->phase_elapsed_ms += dt_ms;
        ctx->auto_total_on_ms += dt_ms;
        if (in->moisture_x10 >= high_x10) {
            stop_to_idle(ctx, STOP_AUTO_COMPLETE);
        } else if (ctx->auto_total_on_ms >= auto_max_ms) {
            ctx->state = STATE_FAULT_TIMEOUT;
            ctx->fault_flags |= FAULT_AUTO_TIMEOUT;
            ctx->phase_elapsed_ms = 0U;
            ctx->last_stop_reason = STOP_AUTO_TIMEOUT;
        } else if (ctx->phase_elapsed_ms >= pulse_limit_ms) {
            ctx->state = STATE_AUTO_SOAKING;
            ctx->phase_elapsed_ms = 0U;
            phase_limit_ms = soak_limit_ms;
        } else {
            pump_on = 1U;
            phase_limit_ms = pulse_limit_ms;
        }
        break;

    case STATE_AUTO_SOAKING:
        ctx->phase_elapsed_ms += dt_ms;
        phase_limit_ms = soak_limit_ms;
        if (in->moisture_x10 >= high_x10) {
            stop_to_idle(ctx, STOP_AUTO_COMPLETE);
            phase_limit_ms = 0U;
        } else if (ctx->phase_elapsed_ms >= soak_limit_ms) {
            if (ctx->auto_total_on_ms >= auto_max_ms) {
                ctx->state = STATE_FAULT_TIMEOUT;
                ctx->fault_flags |= FAULT_AUTO_TIMEOUT;
                ctx->phase_elapsed_ms = 0U;
                ctx->last_stop_reason = STOP_AUTO_TIMEOUT;
                phase_limit_ms = 0U;
            } else {
                ctx->state = STATE_AUTO_WATERING;
                ctx->phase_elapsed_ms = 0U;
                ctx->episode_pulse_count++;
                pump_on = 1U;
                phase_limit_ms = pulse_limit_ms;
            }
        }
        break;

    case STATE_MANUAL_WATERING:
        ctx->phase_elapsed_ms += dt_ms;
        if (ctx->phase_elapsed_ms >= manual_max_ms) {
            stop_to_idle(ctx, STOP_MANUAL_TIMEOUT);
        } else {
            pump_on = 1U;
            phase_limit_ms = manual_max_ms;
        }
        break;

    case STATE_FAULT_TIMEOUT:
        /* Pump strictly OFF until user clears fault via KEY_DOWN or runs manual */
        pump_on = 0U;
        phase_limit_ms = 0U;
        break;

    default:
        stop_to_idle(ctx, STOP_NONE);
        break;
    }

    /* Dry alert evaluation: moisture < low_th && enabled && !RAM-muted (FW-007) */
    if (!any_sensor_fault &&
        in->moisture_x10 < low_x10 &&
        ctx->cfg.dry_alarm_enabled != 0U &&
        ctx->dry_alert_muted == 0U) {
        dry_alert = 1U;
    }

    /* Drive red warning LED and active buzzer.
     * Safety-critical timeout/sensor/cal fault alarms ALWAYS sound regardless
     * of dry_alarm_enabled or dry_alert_muted (FW-007). */
    if (ctx->state == STATE_FAULT_TIMEOUT || sensor_hw_fault || cal_fault) {
        led_dry_on = (ctx->alert_blink_ms < 500U) ? 1U : 0U;
        buzzer_on = ((ctx->alert_blink_ms < 150U) ||
                     (ctx->alert_blink_ms >= 300U && ctx->alert_blink_ms < 450U))
                        ? 1U
                        : 0U;
    } else if (dry_alert) {
        led_dry_on = 1U;
        buzzer_on = (ctx->alert_blink_ms < 200U) ? 1U : 0U;
    } else {
        led_dry_on = 0U;
        buzzer_on = 0U;
    }

    ctx->alert_blink_ms = (ctx->alert_blink_ms + dt_ms) % 1000U;

    /* Populate outputs */
    out->state = ctx->state;
    out->menu_page = ctx->menu_page;
    out->fault_flags = ctx->fault_flags;
    out->last_stop_reason = ctx->last_stop_reason;
    out->pump_on = pump_on;
    out->buzzer_on = buzzer_on;
    out->led_dry_on = led_dry_on;
    out->led_auto_on = (ctx->cfg.auto_mode_enabled != 0U) ? 1U : 0U;
    out->dry_alert_active = dry_alert;
    out->dry_alert_muted = ctx->dry_alert_muted;
    out->save_requested = ctx->save_requested;
    out->save_error = ctx->save_error;
    out->moisture_x10 = in->moisture_x10;
    out->moisture_pct = (uint8_t)((in->moisture_x10 + 5U) / 10U);
    if (out->moisture_pct > 100U) {
        out->moisture_pct = 100U;
    }
    out->phase_elapsed_ms = ctx->phase_elapsed_ms;
    out->phase_limit_ms = phase_limit_ms;
    out->auto_total_on_ms = ctx->auto_total_on_ms;
    out->episode_pulse_count = ctx->episode_pulse_count;
}

const char *watering_state_name(uint8_t state)
{
    switch (state) {
    case STATE_IDLE:            return "IDLE";
    case STATE_AUTO_WATERING:   return "WATER";
    case STATE_AUTO_SOAKING:    return "SOAK";
    case STATE_MANUAL_WATERING: return "MANUAL";
    case STATE_FAULT_TIMEOUT:   return "FAULT";
    default:                    return "UNK";
    }
}

const char *watering_stop_reason_name(uint8_t reason)
{
    switch (reason) {
    case STOP_NONE:           return "NONE";
    case STOP_AUTO_COMPLETE:  return "AUTO_OK";
    case STOP_AUTO_TIMEOUT:   return "AUTO_TMO";
    case STOP_MANUAL_USER:    return "MAN_STOP";
    case STOP_MANUAL_TIMEOUT: return "MAN_TMO";
    case STOP_SENSOR_FAULT:   return "SENS_ERR";
    case STOP_MODE_DISABLED:  return "AUTO_OFF";
    case STOP_MENU_ENTERED:   return "MENU";
    default:                  return "UNK";
    }
}
