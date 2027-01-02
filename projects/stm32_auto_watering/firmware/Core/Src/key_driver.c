#include "key_driver.h"

void key_driver_init(key_driver_t *drv)
{
    uint8_t i;
    if (drv == 0) {
        return;
    }
    for (i = 0U; i < KEY_COUNT; ++i) {
        drv->keys[i].raw_prev = 0U;
        drv->keys[i].stable = 0U;
        drv->keys[i].debounce_samples = 0U;
        drv->keys[i].debounce_ms = 0U;
        drv->keys[i].hold_ms = 0U;
        drv->keys[i].long_fired = 0U;
    }
}

void key_driver_update(key_driver_t *drv,
                       uint8_t raw_pressed_mask,
                       uint16_t dt_ms,
                       uint8_t out_events[KEY_COUNT])
{
    uint8_t i;
    if (drv == 0 || out_events == 0) {
        return;
    }

    for (i = 0U; i < KEY_COUNT; ++i) {
        uint8_t raw = (uint8_t)((raw_pressed_mask >> i) & 1U);
        key_state_t *k = &drv->keys[i];
        out_events[i] = KEY_EVT_NONE;

        if (raw == k->raw_prev) {
            if (k->debounce_ms < 60000U) {
                uint32_t next_db = (uint32_t)k->debounce_ms + (uint32_t)dt_ms;
                k->debounce_ms = (next_db > 60000U) ? 60000U : (uint16_t)next_db;
            }
            if (k->debounce_samples < 255U) {
                k->debounce_samples++;
            }
        } else {
            k->raw_prev = raw;
            k->debounce_ms = (dt_ms > 60000U) ? 60000U : dt_ms;
            k->debounce_samples = 1U;
        }

        if (k->debounce_ms >= KEY_DEBOUNCE_MS &&
            k->debounce_samples >= KEY_DEBOUNCE_MIN_SAMPLES) {
            if (k->stable != raw) {
                k->stable = raw;
                if (raw == 1U) {
                    /* Press edge */
                    k->hold_ms = k->debounce_ms;
                    k->long_fired = 0U;
                } else {
                    /* Release edge */
                    if (!k->long_fired) {
                        out_events[i] = KEY_EVT_SHORT;
                    }
                    k->hold_ms = 0U;
                    k->long_fired = 0U;
                }
            } else if (k->stable == 1U) {
                k->hold_ms += dt_ms;
                if (!k->long_fired && k->hold_ms >= KEY_LONG_PRESS_MS) {
                    k->long_fired = 1U;
                    out_events[i] = KEY_EVT_LONG;
                }
            }
        }
    }
}

void key_fifo_init(key_fifo_t *fifo)
{
    uint8_t i;
    if (fifo == 0) {
        return;
    }
    for (i = 0U; i < KEY_FIFO_SIZE; ++i) {
        fifo->buf[i] = 0U;
    }
    fifo->head = 0U;
    fifo->tail = 0U;
    fifo->count = 0U;
}

uint8_t key_fifo_push(key_fifo_t *fifo, uint8_t evt)
{
    if (fifo == 0 || evt == 0U || fifo->count >= KEY_FIFO_SIZE) {
        return 0U;
    }
    fifo->buf[fifo->tail] = evt;
    fifo->tail = (uint8_t)((fifo->tail + 1U) % KEY_FIFO_SIZE);
    fifo->count++;
    return 1U;
}

uint8_t key_fifo_pop(key_fifo_t *fifo)
{
    uint8_t evt;
    if (fifo == 0 || fifo->count == 0U) {
        return 0U;
    }
    evt = fifo->buf[fifo->head];
    fifo->head = (uint8_t)((fifo->head + 1U) % KEY_FIFO_SIZE);
    fifo->count--;
    return evt;
}
