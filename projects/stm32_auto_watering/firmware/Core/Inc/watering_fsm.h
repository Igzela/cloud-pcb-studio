#ifndef WATERING_FSM_H
#define WATERING_FSM_H

#include <stdint.h>
#include "flash_storage.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Control states */
typedef enum {
    STATE_IDLE            = 0,
    STATE_AUTO_WATERING   = 1,
    STATE_AUTO_SOAKING    = 2,
    STATE_MANUAL_WATERING = 3,
    STATE_FAULT_TIMEOUT   = 4
} watering_state_t;

/* Fault flag bitmask */
#define FAULT_NONE            0x00U
#define FAULT_SENSOR_OPEN     0x01U
#define FAULT_SENSOR_SHORT    0x02U
#define FAULT_AUTO_TIMEOUT    0x04U
#define FAULT_CAL_INVALID     0x08U

/* Last stop reason (diagnostic / UI / SIL traceability) */
typedef enum {
    STOP_NONE              = 0,
    STOP_AUTO_COMPLETE     = 1,
    STOP_AUTO_TIMEOUT      = 2,
    STOP_MANUAL_USER       = 3,
    STOP_MANUAL_TIMEOUT    = 4,
    STOP_SENSOR_FAULT      = 5,
    STOP_MODE_DISABLED     = 6,
    STOP_MENU_ENTERED      = 7
} stop_reason_t;

/* Interactive OLED settings menu pages */
typedef enum {
    MENU_NORMAL         = 0,
    MENU_LOW_TH         = 1,
    MENU_HIGH_TH        = 2,
    MENU_PULSE_SEC      = 3,
    MENU_SOAK_SEC       = 4,
    MENU_AUTO_MAX_SEC   = 5,
    MENU_MANUAL_MAX_SEC = 6,
    MENU_CAL_DRY        = 7,
    MENU_CAL_WET        = 8,
    MENU_SAVE_EXIT      = 9,
    MENU_PAGE_COUNT     = 10
} menu_page_t;

/* FSM key events */
typedef enum {
    FSM_EVT_NONE         = 0,
    FSM_EVT_SET_SHORT    = 1,
    FSM_EVT_SET_LONG     = 2,
    FSM_EVT_UP_SHORT     = 3,
    FSM_EVT_UP_LONG      = 4,
    FSM_EVT_DOWN_SHORT   = 5,
    FSM_EVT_DOWN_LONG    = 6,
    FSM_EVT_MANUAL_SHORT = 7,
    FSM_EVT_MANUAL_LONG  = 8
} fsm_key_event_t;

/* Safety timing & alert hysteresis constants */
#define FSM_MENU_TIMEOUT_MS      60000UL  /* Auto-cancel idle menu without saving (FW-013) */
#define FSM_FAULT_CLEAR_HOLD_MS  2000UL   /* Pause before auto-start after timeout clear (FW-013) */
#define FSM_DRY_MUTE_CLEAR_HYST  30U      /* 3.0% above low_th clears RAM dry mute (FW-007) */

typedef struct {
    uint16_t moisture_x10;   /* 0..1000 relative moisture reference value */
    uint16_t filtered_adc;   /* Current filtered ADC (for two-point cal) */
    uint8_t  sensor_fault;   /* soil_fault_t from soil_sensor.h */
    uint8_t  sensor_ready;   /* 1 once sensor filter is primed & fault-free (FW-004) */
    uint8_t  key_event;      /* fsm_key_event_t */
} fsm_inputs_t;

typedef struct {
    uint8_t  state;               /* watering_state_t */
    uint8_t  menu_page;           /* menu_page_t */
    uint8_t  fault_flags;         /* FAULT_* bitmask */
    uint8_t  last_stop_reason;    /* stop_reason_t */

    uint8_t  pump_on;             /* 1 -> PA1 high (Q1 ON) */
    uint8_t  buzzer_on;           /* 1 -> PB0 high (Q2 ON) */
    uint8_t  led_dry_on;          /* 1 -> PB1 low (red LED ON) */
    uint8_t  led_auto_on;         /* 1 -> PB10 low (auto LED ON) */
    uint8_t  dry_alert_active;    /* 1 when moisture < low_th && enabled && !muted */
    uint8_t  dry_alert_muted;     /* 1 when RAM-only UP:MUTE active for this episode */
    uint8_t  save_requested;      /* 1 when caller should persist ctx->cfg to Flash */
    uint8_t  save_error;          /* 1 if last Flash save failed (FW-005) */

    uint16_t moisture_x10;
    uint8_t  moisture_pct;
    uint32_t phase_elapsed_ms;
    uint32_t phase_limit_ms;
    uint32_t auto_total_on_ms;
    uint16_t episode_pulse_count;
} fsm_outputs_t;

typedef struct {
    watering_config_t cfg;
    watering_config_t edit_cfg;   /* Staging copy during menu editing */

    uint8_t  state;
    uint8_t  menu_page;
    uint8_t  fault_flags;
    uint8_t  last_stop_reason;
    uint8_t  save_requested;
    uint8_t  save_error;
    uint8_t  dry_alert_muted;     /* RAM-only mute for current dry episode (FW-007) */

    uint32_t phase_elapsed_ms;
    uint32_t auto_total_on_ms;
    uint32_t alert_blink_ms;
    uint32_t menu_idle_ms;        /* Menu inactivity timer (FW-013) */
    uint32_t fault_clear_hold_ms; /* Post-clear settle hold (FW-013) */
    uint16_t episode_pulse_count;
    uint8_t  cal_feedback_err;    /* 1 if last capture rejected (span < 100 or fault) */
} watering_fsm_t;

void watering_fsm_init(watering_fsm_t *ctx, const watering_config_t *initial_cfg);

/* Advance FSM by dt_ms milliseconds and produce actuator outputs. */
void watering_fsm_step(watering_fsm_t *ctx,
                       const fsm_inputs_t *in,
                       uint32_t dt_ms,
                       fsm_outputs_t *out);

/* Clear pending save_requested flag after caller writes Flash. */
void watering_fsm_ack_save(watering_fsm_t *ctx);

/* Report Flash persistence status to UI banner (FW-005). */
void watering_fsm_set_save_error(watering_fsm_t *ctx, uint8_t err);

/* Helper: return human-readable short state name for OLED/UART/logs. */
const char *watering_state_name(uint8_t state);
const char *watering_stop_reason_name(uint8_t reason);

#ifdef __cplusplus
}
#endif

#endif /* WATERING_FSM_H */
