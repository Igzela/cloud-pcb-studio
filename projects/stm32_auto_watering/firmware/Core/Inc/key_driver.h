#ifndef KEY_DRIVER_H
#define KEY_DRIVER_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define KEY_COUNT                 4U
#define KEY_DEBOUNCE_MS           20U
#define KEY_DEBOUNCE_MIN_SAMPLES  2U
#define KEY_LONG_PRESS_MS         1000U
#define KEY_FIFO_SIZE             8U

/* Bitmask positions matching hardware raw input mask */
#define KEY_BIT_SET             (1U << 0)
#define KEY_BIT_UP              (1U << 1)
#define KEY_BIT_DOWN            (1U << 2)
#define KEY_BIT_MANUAL          (1U << 3)

typedef enum {
    KEY_ID_SET    = 0,
    KEY_ID_UP     = 1,
    KEY_ID_DOWN   = 2,
    KEY_ID_MANUAL = 3
} key_id_t;

typedef enum {
    KEY_EVT_NONE  = 0,
    KEY_EVT_SHORT = 1,
    KEY_EVT_LONG  = 2
} key_evt_type_t;

typedef struct {
    uint8_t  raw_prev;
    uint8_t  stable;
    uint8_t  debounce_samples;
    uint16_t debounce_ms;
    uint32_t hold_ms;
    uint8_t  long_fired;
} key_state_t;

typedef struct {
    key_state_t keys[KEY_COUNT];
} key_driver_t;

typedef struct {
    uint8_t buf[KEY_FIFO_SIZE];
    uint8_t head;
    uint8_t tail;
    uint8_t count;
} key_fifo_t;

void key_driver_init(key_driver_t *drv);

/* Update debouncer with bitmask (bit=1 means physically pressed) and elapsed dt_ms.
 * Requires >= KEY_DEBOUNCE_MIN_SAMPLES consecutive matching samples in addition
 * to KEY_DEBOUNCE_MS so a single stall >= 20 ms cannot bypass debounce (FW-012).
 * Writes events (key_evt_type_t) for each of the 4 keys into out_events[4].
 */
void key_driver_update(key_driver_t *drv,
                       uint8_t raw_pressed_mask,
                       uint16_t dt_ms,
                       uint8_t out_events[KEY_COUNT]);

void key_fifo_init(key_fifo_t *fifo);
uint8_t key_fifo_push(key_fifo_t *fifo, uint8_t evt);
uint8_t key_fifo_pop(key_fifo_t *fifo);

#ifdef __cplusplus
}
#endif

#endif /* KEY_DRIVER_H */
