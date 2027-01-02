#ifndef SOIL_SENSOR_H
#define SOIL_SENSOR_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ============================================================================
 * Soil Moisture Sensor Filtering & Two-Point Relative Calibration
 *
 * NOTE: The calibrated percentage (0% - 100%, represented internally as
 * moisture_x10 in 0..1000) is a RELATIVE MOISTURE REFERENCE VALUE
 * ("湿度参考值"), mapped linearly between user-calibrated dry (adc_dry) and
 * wet (adc_wet) sensor endpoints. It is NOT an absolute gravimetric or
 * volumetric water content measurement.
 *
 * Filter cascade:
 *   Stage 1: 8-sample median filter (rejects EMI/switching spike outliers)
 *   Stage 2: 4-sample moving average (smooths residual quantization jitter)
 *   Total effective group delay at 100 ms sample period: ~0.5 s (< 1 s req.)
 * HW NOTE (FW-004): Next PCB rev should add a weak 1 MOhm pull-up from
 *   SOIL_RAW to 3V3 so an unplugged probe deterministically rails to 4095
 *   (SOIL_FAULT_OPEN_VDD) rather than floating in 3100..4044 LSB.
 * ============================================================================ */

#define SOIL_MEDIAN_WINDOW        8U
#define SOIL_MA_WINDOW            4U

#define SOIL_ADC_MAX              4095U
#define SOIL_ADC_FAULT_LOW        50U     /* Short-to-GND threshold (< 0.04 V) */
#define SOIL_ADC_FAULT_HIGH       4045U   /* Open / short-to-3V3 (> 3.26 V) */
#define SOIL_ADC_RECOVER_LOW      95U     /* Symmetric recovery hysteresis (> 95) */
#define SOIL_ADC_RECOVER_HIGH     3995U   /* Symmetric recovery hysteresis (< 3995) */
#define SOIL_FAULT_DEBOUNCE_CNT   5U      /* 5 x 100 ms = 500 ms assert/clear debounce */
#define SOIL_MIN_CAL_SPAN         100U    /* Minimum |adc_dry - adc_wet| */

/* Default calibration for capacitive soil moisture sensor v1.2 (inverted) */
#define SOIL_DEFAULT_ADC_DRY      3100U
#define SOIL_DEFAULT_ADC_WET      1350U

typedef enum {
    SOIL_FAULT_NONE        = 0,
    SOIL_FAULT_SHORT_GND   = 1,
    SOIL_FAULT_OPEN_VDD    = 2,
    SOIL_FAULT_CAL_INVALID = 3
} soil_fault_t;

typedef struct {
    uint16_t med_buf[SOIL_MEDIAN_WINDOW];
    uint8_t  med_idx;
    uint8_t  med_count;

    uint16_t ma_buf[SOIL_MA_WINDOW];
    uint8_t  ma_idx;
    uint8_t  ma_count;

    uint16_t recover_buf[SOIL_FAULT_DEBOUNCE_CNT];

    uint16_t last_raw_adc;
    uint16_t median_adc;
    uint16_t filtered_adc;
    uint16_t moisture_x10;   /* 0..1000 -> 0.0%..100.0% relative ref value */
    uint8_t  moisture_pct;   /* 0..100 rounded integer relative ref value */

    uint8_t  fault_streak;
    uint8_t  clear_streak;
    uint8_t  pending_fault;
    uint8_t  fault;          /* soil_fault_t */
} soil_sensor_t;

void soil_sensor_reset(soil_sensor_t *ctx);

/* Returns 1 once median window is primed (8 healthy samples) with no fault
 * or pending fault streak, gating auto-watering at boot/recovery (FW-004). */
uint8_t soil_sensor_is_ready(const soil_sensor_t *ctx);

/* Map a single ADC value to 0..1000 (0.0%..100.0%) supporting both inverted
 * (capacitive: adc_dry > adc_wet) and normal (adc_dry < adc_wet) polarity.
 * Returns 1 on valid calibration, 0 if |adc_dry - adc_wet| < SOIL_MIN_CAL_SPAN.
 */
uint8_t soil_sensor_map_adc(uint16_t adc_val,
                            uint16_t adc_dry,
                            uint16_t adc_wet,
                            uint16_t *out_moisture_x10);

/* Push one raw 12-bit ADC sample (0..4095) into filter & update fault state.
 * Returns the active soil_fault_t code.
 */
uint8_t soil_sensor_update(soil_sensor_t *ctx,
                           uint16_t raw_adc,
                           uint16_t adc_dry,
                           uint16_t adc_wet);

/* Utility: validate two-point calibration endpoints. */
uint8_t soil_sensor_cal_valid(uint16_t adc_dry, uint16_t adc_wet);

#ifdef __cplusplus
}
#endif

#endif /* SOIL_SENSOR_H */
