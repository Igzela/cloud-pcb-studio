#include "soil_sensor.h"

static uint16_t abs_diff_u16(uint16_t a, uint16_t b)
{
    return (a >= b) ? (uint16_t)(a - b) : (uint16_t)(b - a);
}

static uint16_t compute_median(const uint16_t *buf, uint8_t count)
{
    uint16_t tmp[SOIL_MEDIAN_WINDOW];
    uint8_t i, j;

    if (count == 0U) {
        return 0U;
    }

    for (i = 0U; i < count; ++i) {
        tmp[i] = buf[i];
    }

    /* Insertion sort (fast and tiny for N <= 8) */
    for (i = 1U; i < count; ++i) {
        uint16_t key = tmp[i];
        j = i;
        while (j > 0U && tmp[j - 1U] > key) {
            tmp[j] = tmp[j - 1U];
            --j;
        }
        tmp[j] = key;
    }

    if ((count & 1U) != 0U) {
        return tmp[count / 2U];
    }
    return (uint16_t)(((uint32_t)tmp[count / 2U - 1U] +
                       (uint32_t)tmp[count / 2U] + 1U) / 2U);
}

static void push_filter_sample(soil_sensor_t *ctx, uint16_t sample)
{
    uint32_t sum = 0U;
    uint8_t i;

    /* Stage 1: 8-sample median filter */
    ctx->med_buf[ctx->med_idx] = sample;
    ctx->med_idx = (uint8_t)((ctx->med_idx + 1U) % SOIL_MEDIAN_WINDOW);
    if (ctx->med_count < SOIL_MEDIAN_WINDOW) {
        ctx->med_count++;
    }
    ctx->median_adc = compute_median(ctx->med_buf, ctx->med_count);

    /* Stage 2: 4-sample moving average of median output */
    ctx->ma_buf[ctx->ma_idx] = ctx->median_adc;
    ctx->ma_idx = (uint8_t)((ctx->ma_idx + 1U) % SOIL_MA_WINDOW);
    if (ctx->ma_count < SOIL_MA_WINDOW) {
        ctx->ma_count++;
    }
    for (i = 0U; i < ctx->ma_count; ++i) {
        sum += ctx->ma_buf[i];
    }
    ctx->filtered_adc = (uint16_t)((sum + (ctx->ma_count / 2U)) / ctx->ma_count);
}

static void reset_filter_buffers(soil_sensor_t *ctx)
{
    uint8_t i;
    for (i = 0U; i < SOIL_MEDIAN_WINDOW; ++i) {
        ctx->med_buf[i] = 0U;
    }
    for (i = 0U; i < SOIL_MA_WINDOW; ++i) {
        ctx->ma_buf[i] = 0U;
    }
    ctx->med_idx = 0U;
    ctx->med_count = 0U;
    ctx->ma_idx = 0U;
    ctx->ma_count = 0U;
}

void soil_sensor_reset(soil_sensor_t *ctx)
{
    uint8_t i;
    if (ctx == 0) {
        return;
    }
    reset_filter_buffers(ctx);
    for (i = 0U; i < SOIL_FAULT_DEBOUNCE_CNT; ++i) {
        ctx->recover_buf[i] = 0U;
    }
    ctx->last_raw_adc = 0U;
    ctx->median_adc = 0U;
    ctx->filtered_adc = 0U;
    ctx->moisture_x10 = 0U;
    ctx->moisture_pct = 0U;
    ctx->fault_streak = 0U;
    ctx->clear_streak = 0U;
    ctx->pending_fault = SOIL_FAULT_NONE;
    ctx->fault = SOIL_FAULT_NONE;
}

uint8_t soil_sensor_is_ready(const soil_sensor_t *ctx)
{
    if (ctx == 0) {
        return 0U;
    }
    return (ctx->med_count >= SOIL_MEDIAN_WINDOW &&
            ctx->fault == SOIL_FAULT_NONE &&
            ctx->pending_fault == SOIL_FAULT_NONE)
               ? 1U
               : 0U;
}

uint8_t soil_sensor_cal_valid(uint16_t adc_dry, uint16_t adc_wet)
{
    if (adc_dry > SOIL_ADC_MAX || adc_wet > SOIL_ADC_MAX) {
        return 0U;
    }
    return (abs_diff_u16(adc_dry, adc_wet) >= SOIL_MIN_CAL_SPAN) ? 1U : 0U;
}

uint8_t soil_sensor_map_adc(uint16_t adc_val,
                            uint16_t adc_dry,
                            uint16_t adc_wet,
                            uint16_t *out_moisture_x10)
{
    int32_t span;
    int32_t num;
    uint32_t val_x10;

    if (out_moisture_x10 == 0 || !soil_sensor_cal_valid(adc_dry, adc_wet)) {
        return 0U;
    }

    if (adc_dry > adc_wet) {
        /* Inverted polarity (typical capacitive soil sensor: dry > wet) */
        span = (int32_t)adc_dry - (int32_t)adc_wet;
        num = (int32_t)adc_dry - (int32_t)adc_val;
    } else {
        /* Normal polarity (wet > dry) */
        span = (int32_t)adc_wet - (int32_t)adc_dry;
        num = (int32_t)adc_val - (int32_t)adc_dry;
    }

    if (num <= 0) {
        val_x10 = 0U;
    } else if (num >= span) {
        val_x10 = 1000U;
    } else {
        val_x10 = (uint32_t)(((int32_t)num * 1000L + (span / 2)) / span);
        if (val_x10 > 1000U) {
            val_x10 = 1000U;
        }
    }

    *out_moisture_x10 = (uint16_t)val_x10;
    return 1U;
}

uint8_t soil_sensor_update(soil_sensor_t *ctx,
                           uint16_t raw_adc,
                           uint16_t adc_dry,
                           uint16_t adc_wet)
{
    uint8_t raw_fault = SOIL_FAULT_NONE;
    uint8_t in_healthy_band;
    uint8_t hw_fault_latched;
    uint16_t clamped_adc;
    uint8_t i;

    if (ctx == 0) {
        return SOIL_FAULT_CAL_INVALID;
    }

    ctx->last_raw_adc = raw_adc;
    clamped_adc = (raw_adc > SOIL_ADC_MAX) ? SOIL_ADC_MAX : raw_adc;

    /* Detect open-circuit / short-circuit on raw reading */
    if (raw_adc <= SOIL_ADC_FAULT_LOW) {
        raw_fault = SOIL_FAULT_SHORT_GND;
    } else if (raw_adc >= SOIL_ADC_FAULT_HIGH) {
        raw_fault = SOIL_FAULT_OPEN_VDD;
    }
    in_healthy_band = (raw_adc > SOIL_ADC_RECOVER_LOW &&
                       raw_adc < SOIL_ADC_RECOVER_HIGH)
                          ? 1U
                          : 0U;
    hw_fault_latched = (ctx->fault == SOIL_FAULT_SHORT_GND ||
                        ctx->fault == SOIL_FAULT_OPEN_VDD)
                           ? 1U
                           : 0U;

    /* Symmetric fault debounce & filter-poisoning prevention (FW-006) */
    if (raw_fault != SOIL_FAULT_NONE) {
        ctx->clear_streak = 0U;
        if (ctx->pending_fault == raw_fault) {
            if (ctx->fault_streak < 255U) {
                ctx->fault_streak++;
            }
        } else {
            ctx->pending_fault = raw_fault;
            ctx->fault_streak = 1U;
        }
        if (ctx->fault_streak >= SOIL_FAULT_DEBOUNCE_CNT) {
            ctx->fault = raw_fault;
        }
        /* Do NOT push fault-rail samples into med_buf/ma_buf.
         * If unprimed at boot, mirror clamped reading for diagnostics/cal guard. */
        if (ctx->med_count == 0U) {
            ctx->median_adc = clamped_adc;
            ctx->filtered_adc = clamped_adc;
        }
    } else if (hw_fault_latched) {
        ctx->pending_fault = SOIL_FAULT_NONE;
        ctx->fault_streak = 0U;
        if (in_healthy_band) {
            if (ctx->clear_streak < SOIL_FAULT_DEBOUNCE_CNT) {
                ctx->recover_buf[ctx->clear_streak] = clamped_adc;
                ctx->clear_streak++;
            }
            if (ctx->clear_streak >= SOIL_FAULT_DEBOUNCE_CNT) {
                /* Re-seed filter buffers with the 5 clean recovery samples so
                 * stale pre-fault readings cannot cause a spurious 0% pulse. */
                ctx->fault = SOIL_FAULT_NONE;
                ctx->clear_streak = 0U;
                reset_filter_buffers(ctx);
                for (i = 0U; i < SOIL_FAULT_DEBOUNCE_CNT; ++i) {
                    push_filter_sample(ctx, ctx->recover_buf[i]);
                }
            }
        } else {
            /* Chatter inside hysteresis deadband (51..95 or 3995..4044) */
            ctx->clear_streak = 0U;
        }
    } else {
        ctx->pending_fault = SOIL_FAULT_NONE;
        ctx->fault_streak = 0U;
        ctx->clear_streak = 0U;
        push_filter_sample(ctx, clamped_adc);
    }

    /* Two-point relative calibration mapping */
    if (!soil_sensor_map_adc(ctx->filtered_adc, adc_dry, adc_wet, &ctx->moisture_x10)) {
        ctx->moisture_x10 = 0U;
        ctx->moisture_pct = 0U;
        if (ctx->fault == SOIL_FAULT_NONE) {
            ctx->fault = SOIL_FAULT_CAL_INVALID;
        }
    } else {
        ctx->moisture_pct = (uint8_t)((ctx->moisture_x10 + 5U) / 10U);
        if (ctx->moisture_pct > 100U) {
            ctx->moisture_pct = 100U;
        }
        if (ctx->fault == SOIL_FAULT_CAL_INVALID) {
            ctx->fault = SOIL_FAULT_NONE;
        }
    }

    return ctx->fault;
}
