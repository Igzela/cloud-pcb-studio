#ifndef OLED_SSD1306_H
#define OLED_SSD1306_H

#include <stdint.h>
#include "watering_fsm.h"

#ifdef __cplusplus
extern "C" {
#endif

/* ============================================================================
 * 0.96" OLED12864 (SSD1306 128x64 I2C 4-pin module) driver & UI renderer
 * Default 7-bit I2C address: 0x3C (8-bit write address 0x78)
 * Bus: STM32 I2C1 on PB6 (SCL) / PB7 (SDA) at 100 kHz Standard Mode default
 *      (opt-in 400 kHz Fm via -DI2C_FAST_MODE_400KHZ when C_bus <= 75 pF).
 * ============================================================================ */

#define OLED_I2C_ADDR_7BIT    0x3CU
#define OLED_WIDTH            128U
#define OLED_HEIGHT           64U
#define OLED_PAGES            8U
#define OLED_FB_SIZE          (OLED_WIDTH * OLED_PAGES) /* 1024 bytes */

/* Initialization & display flush */
int oled_init(void);
int oled_flush(void);
void oled_flush_start(void);
int oled_flush_step(void);
uint8_t oled_flush_busy(void);
uint8_t oled_is_online(void);

#ifdef HOST_TEST
typedef void (*oled_i2c_spy_cb_t)(uint8_t addr7, const uint8_t *data, uint16_t len);
void oled_set_i2c_spy(oled_i2c_spy_cb_t cb);
#endif

/* Framebuffer drawing primitives */
void oled_clear(void);
void oled_set_pixel(uint8_t x, uint8_t y, uint8_t on);
void oled_draw_hline(uint8_t x, uint8_t y, uint8_t w, uint8_t on);
void oled_draw_vline(uint8_t x, uint8_t y, uint8_t h, uint8_t on);
void oled_draw_rect(uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t on);
void oled_fill_rect(uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t on);
void oled_draw_char(uint8_t x, uint8_t y, char c, uint8_t invert);
void oled_draw_str(uint8_t x, uint8_t y, const char *s, uint8_t invert);
void oled_draw_progress_bar(uint8_t x, uint8_t y, uint8_t w, uint8_t h,
                            uint8_t pct, uint8_t low_th, uint8_t high_th);

/* High-level UI renderer for Normal and Settings Menu screens */
void oled_render_ui(const watering_fsm_t *fsm,
                    const fsm_outputs_t *out,
                    uint16_t raw_adc,
                    uint16_t filt_adc);

/* Read-only access to framebuffer (useful for host verification) */
const uint8_t *oled_get_framebuffer(void);

#ifdef __cplusplus
}
#endif

#endif /* OLED_SSD1306_H */
