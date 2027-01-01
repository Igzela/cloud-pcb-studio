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
 * Bus: STM32 I2C1 on PB6 (SCL) / PB7 (SDA) at 400 kHz
 * ============================================================================ */

#define OLED_I2C_ADDR_7BIT    0x3CU
#define OLED_WIDTH            128U
#define OLED_HEIGHT           64U
#define OLED_PAGES            8U
#define OLED_FB_SIZE          (OLED_WIDTH * OLED_PAGES) /* 1024 bytes */

/* Initialization & display flush */
int oled_init(void);
int oled_flush(void);
uint8_t oled_is_online(void);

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
