#include "oled_ssd1306.h"
#include <string.h>

#ifndef HOST_TEST
#include "stm32f103_hw.h"
#endif

/* ============================================================================
 * Compact 5x7 ASCII font (rendered in 6x8 character cell, 0x20..0x7E)
 * Each entry holds 5 vertical column bytes (LSB = top pixel).
 * ============================================================================ */
static const uint8_t FONT5X7[95][5] = {
    {0x00, 0x00, 0x00, 0x00, 0x00}, /* 0x20 ' ' */
    {0x00, 0x00, 0x5F, 0x00, 0x00}, /* 0x21 '!' */
    {0x00, 0x07, 0x00, 0x07, 0x00}, /* 0x22 '"' */
    {0x14, 0x7F, 0x14, 0x7F, 0x14}, /* 0x23 '#' */
    {0x24, 0x2A, 0x7F, 0x2A, 0x12}, /* 0x24 '$' */
    {0x23, 0x13, 0x08, 0x64, 0x62}, /* 0x25 '%' */
    {0x36, 0x49, 0x55, 0x22, 0x50}, /* 0x26 '&' */
    {0x00, 0x05, 0x03, 0x00, 0x00}, /* 0x27 ''' */
    {0x00, 0x1C, 0x22, 0x41, 0x00}, /* 0x28 '(' */
    {0x00, 0x41, 0x22, 0x1C, 0x00}, /* 0x29 ')' */
    {0x08, 0x2A, 0x1C, 0x2A, 0x08}, /* 0x2A '*' */
    {0x08, 0x08, 0x3E, 0x08, 0x08}, /* 0x2B '+' */
    {0x00, 0x50, 0x30, 0x00, 0x00}, /* 0x2C ',' */
    {0x08, 0x08, 0x08, 0x08, 0x08}, /* 0x2D '-' */
    {0x00, 0x60, 0x60, 0x00, 0x00}, /* 0x2E '.' */
    {0x20, 0x10, 0x08, 0x04, 0x02}, /* 0x2F '/' */
    {0x3E, 0x51, 0x49, 0x45, 0x3E}, /* 0x30 '0' */
    {0x00, 0x42, 0x7F, 0x40, 0x00}, /* 0x31 '1' */
    {0x42, 0x61, 0x51, 0x49, 0x46}, /* 0x32 '2' */
    {0x21, 0x41, 0x45, 0x4B, 0x31}, /* 0x33 '3' */
    {0x18, 0x14, 0x12, 0x7F, 0x10}, /* 0x34 '4' */
    {0x27, 0x45, 0x45, 0x45, 0x39}, /* 0x35 '5' */
    {0x3C, 0x4A, 0x49, 0x49, 0x30}, /* 0x36 '6' */
    {0x01, 0x71, 0x09, 0x05, 0x03}, /* 0x37 '7' */
    {0x36, 0x49, 0x49, 0x49, 0x36}, /* 0x38 '8' */
    {0x06, 0x49, 0x49, 0x29, 0x1E}, /* 0x39 '9' */
    {0x00, 0x36, 0x36, 0x00, 0x00}, /* 0x3A ':' */
    {0x00, 0x56, 0x36, 0x00, 0x00}, /* 0x3B ';' */
    {0x00, 0x08, 0x14, 0x22, 0x41}, /* 0x3C '<' */
    {0x14, 0x14, 0x14, 0x14, 0x14}, /* 0x3D '=' */
    {0x41, 0x22, 0x14, 0x08, 0x00}, /* 0x3E '>' */
    {0x02, 0x01, 0x51, 0x09, 0x06}, /* 0x3F '?' */
    {0x32, 0x49, 0x79, 0x41, 0x3E}, /* 0x40 '@' */
    {0x7E, 0x11, 0x11, 0x11, 0x7E}, /* 0x41 'A' */
    {0x7F, 0x49, 0x49, 0x49, 0x36}, /* 0x42 'B' */
    {0x3E, 0x41, 0x41, 0x41, 0x22}, /* 0x43 'C' */
    {0x7F, 0x41, 0x41, 0x22, 0x1C}, /* 0x44 'D' */
    {0x7F, 0x49, 0x49, 0x49, 0x41}, /* 0x45 'E' */
    {0x7F, 0x09, 0x09, 0x01, 0x01}, /* 0x46 'F' */
    {0x3E, 0x41, 0x41, 0x51, 0x32}, /* 0x47 'G' */
    {0x7F, 0x08, 0x08, 0x08, 0x7F}, /* 0x48 'H' */
    {0x00, 0x41, 0x7F, 0x41, 0x00}, /* 0x49 'I' */
    {0x20, 0x40, 0x41, 0x3F, 0x01}, /* 0x4A 'J' */
    {0x7F, 0x08, 0x14, 0x22, 0x41}, /* 0x4B 'K' */
    {0x7F, 0x40, 0x40, 0x40, 0x40}, /* 0x4C 'L' */
    {0x7F, 0x02, 0x04, 0x02, 0x7F}, /* 0x4D 'M' */
    {0x7F, 0x04, 0x08, 0x10, 0x7F}, /* 0x4E 'N' */
    {0x3E, 0x41, 0x41, 0x41, 0x3E}, /* 0x4F 'O' */
    {0x7F, 0x09, 0x09, 0x09, 0x06}, /* 0x50 'P' */
    {0x3E, 0x41, 0x51, 0x21, 0x5E}, /* 0x51 'Q' */
    {0x7F, 0x09, 0x19, 0x29, 0x46}, /* 0x52 'R' */
    {0x46, 0x49, 0x49, 0x49, 0x31}, /* 0x53 'S' */
    {0x01, 0x01, 0x7F, 0x01, 0x01}, /* 0x54 'T' */
    {0x3F, 0x40, 0x40, 0x40, 0x3F}, /* 0x55 'U' */
    {0x1F, 0x20, 0x40, 0x20, 0x1F}, /* 0x56 'V' */
    {0x7F, 0x20, 0x18, 0x20, 0x7F}, /* 0x57 'W' */
    {0x63, 0x14, 0x08, 0x14, 0x63}, /* 0x58 'X' */
    {0x03, 0x04, 0x78, 0x04, 0x03}, /* 0x59 'Y' */
    {0x61, 0x51, 0x49, 0x45, 0x43}, /* 0x5A 'Z' */
    {0x00, 0x00, 0x7F, 0x41, 0x41}, /* 0x5B '[' */
    {0x02, 0x04, 0x08, 0x10, 0x20}, /* 0x5C '\' */
    {0x41, 0x41, 0x7F, 0x00, 0x00}, /* 0x5D ']' */
    {0x04, 0x02, 0x01, 0x02, 0x04}, /* 0x5E '^' */
    {0x40, 0x40, 0x40, 0x40, 0x40}, /* 0x5F '_' */
    {0x00, 0x01, 0x02, 0x04, 0x00}, /* 0x60 '`' */
    {0x20, 0x54, 0x54, 0x54, 0x78}, /* 0x61 'a' */
    {0x7F, 0x48, 0x44, 0x44, 0x38}, /* 0x62 'b' */
    {0x38, 0x44, 0x44, 0x44, 0x20}, /* 0x63 'c' */
    {0x38, 0x44, 0x44, 0x48, 0x7F}, /* 0x64 'd' */
    {0x38, 0x54, 0x54, 0x54, 0x18}, /* 0x65 'e' */
    {0x08, 0x7E, 0x09, 0x01, 0x02}, /* 0x66 'f' */
    {0x08, 0x14, 0x54, 0x54, 0x3C}, /* 0x67 'g' */
    {0x7F, 0x08, 0x04, 0x04, 0x78}, /* 0x68 'h' */
    {0x00, 0x44, 0x7D, 0x40, 0x00}, /* 0x69 'i' */
    {0x20, 0x40, 0x44, 0x3D, 0x00}, /* 0x6A 'j' */
    {0x00, 0x7F, 0x10, 0x28, 0x44}, /* 0x6B 'k' */
    {0x00, 0x41, 0x7F, 0x40, 0x00}, /* 0x6C 'l' */
    {0x7C, 0x04, 0x18, 0x04, 0x78}, /* 0x6D 'm' */
    {0x7C, 0x08, 0x04, 0x04, 0x78}, /* 0x6E 'n' */
    {0x38, 0x44, 0x44, 0x44, 0x38}, /* 0x6F 'o' */
    {0x7C, 0x14, 0x14, 0x14, 0x08}, /* 0x70 'p' */
    {0x08, 0x14, 0x14, 0x18, 0x7C}, /* 0x71 'q' */
    {0x7C, 0x08, 0x04, 0x04, 0x08}, /* 0x72 'r' */
    {0x48, 0x54, 0x54, 0x54, 0x20}, /* 0x73 's' */
    {0x04, 0x3F, 0x44, 0x40, 0x20}, /* 0x74 't' */
    {0x3C, 0x40, 0x40, 0x20, 0x7C}, /* 0x75 'u' */
    {0x1C, 0x20, 0x40, 0x20, 0x1C}, /* 0x76 'v' */
    {0x3C, 0x40, 0x30, 0x40, 0x3C}, /* 0x77 'w' */
    {0x44, 0x28, 0x10, 0x28, 0x44}, /* 0x78 'x' */
    {0x0C, 0x50, 0x50, 0x50, 0x3C}, /* 0x79 'y' */
    {0x44, 0x64, 0x54, 0x4C, 0x44}, /* 0x7A 'z' */
    {0x00, 0x08, 0x36, 0x41, 0x00}, /* 0x7B '{' */
    {0x00, 0x00, 0x7F, 0x00, 0x00}, /* 0x7C '|' */
    {0x00, 0x41, 0x36, 0x08, 0x00}, /* 0x7D '}' */
    {0x08, 0x08, 0x2A, 0x1C, 0x08}  /* 0x7E '~' */
};

static uint8_t g_fb[OLED_FB_SIZE];
static uint8_t g_online = 0U;

static void append_str(char *dst, uint8_t *pos, uint8_t cap, const char *s)
{
    while (*s != '\0' && *pos + 1U < cap) {
        dst[(*pos)++] = *s++;
    }
    dst[*pos] = '\0';
}

static void append_u32(char *dst, uint8_t *pos, uint8_t cap, uint32_t v, uint8_t min_digits)
{
    char tmp[12];
    uint8_t n = 0U;
    uint8_t i;

    do {
        tmp[n++] = (char)('0' + (v % 10U));
        v /= 10U;
    } while (v != 0U && n < sizeof(tmp));

    while (n < min_digits && n < sizeof(tmp)) {
        tmp[n++] = '0';
    }
    for (i = 0U; i < n && *pos + 1U < cap; ++i) {
        dst[(*pos)++] = tmp[n - 1U - i];
    }
    dst[*pos] = '\0';
}

static int oled_write_cmd(uint8_t cmd)
{
#ifdef HOST_TEST
    (void)cmd;
    return 0;
#else
    uint8_t pkt[2];
    pkt[0] = 0x00U; /* Co=0, D/C#=0 (command) */
    pkt[1] = cmd;
    return hw_i2c_write(OLED_I2C_ADDR_7BIT, pkt, 2U);
#endif
}

int oled_init(void)
{
    static const uint8_t init_seq[] = {
        0xAEU,       /* Display OFF */
        0xD5U, 0x80U,/* Display clock divide */
        0xA8U, 0x3FU,/* Multiplex ratio = 64 (0x3F) */
        0xD3U, 0x00U,/* Display offset = 0 */
        0x40U,       /* Start line = 0 */
        0x8DU, 0x14U,/* Charge pump enable */
        0x20U, 0x00U,/* Memory addressing mode: horizontal */
        0xA1U,       /* Segment remap */
        0xC8U,       /* COM scan descending */
        0xDAU, 0x12U,/* COM pins hardware config */
        0x81U, 0xCFU,/* Contrast */
        0xD9U, 0xF1U,/* Pre-charge period */
        0xDBU, 0x40U,/* VCOMH deselect level */
        0xA4U,       /* Resume RAM display */
        0xA6U,       /* Normal display (non-inverted) */
        0x2EU,       /* Deactivate scroll */
        0xAFU        /* Display ON */
    };
    uint8_t i;

    oled_clear();
    g_online = 1U;
    for (i = 0U; i < (uint8_t)sizeof(init_seq); ++i) {
        if (oled_write_cmd(init_seq[i]) != 0) {
            g_online = 0U;
            return -1;
        }
    }
    return oled_flush();
}

int oled_flush(void)
{
#ifdef HOST_TEST
    g_online = 1U;
    return 0;
#else
    uint8_t page;
    uint8_t chunk[17]; /* 1 control byte (0x40) + 16 data bytes */
    uint8_t offset;

    if (!g_online) {
        return -1;
    }

    for (page = 0U; page < OLED_PAGES; ++page) {
        if (oled_write_cmd((uint8_t)(0xB0U + page)) != 0 ||
            oled_write_cmd(0x00U) != 0 ||
            oled_write_cmd(0x10U) != 0) {
            g_online = 0U;
            return -1;
        }
        for (offset = 0U; offset < OLED_WIDTH; offset = (uint8_t)(offset + 16U)) {
            chunk[0] = 0x40U; /* Co=0, D/C#=1 (data) */
            memcpy(&chunk[1], &g_fb[(uint16_t)page * OLED_WIDTH + offset], 16U);
            if (hw_i2c_write(OLED_I2C_ADDR_7BIT, chunk, 17U) != 0) {
                g_online = 0U;
                return -1;
            }
        }
    }
    return 0;
#endif
}

uint8_t oled_is_online(void)
{
    return g_online;
}

void oled_clear(void)
{
    memset(g_fb, 0x00, sizeof(g_fb));
}

void oled_set_pixel(uint8_t x, uint8_t y, uint8_t on)
{
    uint16_t idx;
    uint8_t mask;
    if (x >= OLED_WIDTH || y >= OLED_HEIGHT) {
        return;
    }
    idx = (uint16_t)(y >> 3) * OLED_WIDTH + x;
    mask = (uint8_t)(1U << (y & 7U));
    if (on) {
        g_fb[idx] |= mask;
    } else {
        g_fb[idx] &= (uint8_t)(~mask);
    }
}

void oled_draw_hline(uint8_t x, uint8_t y, uint8_t w, uint8_t on)
{
    uint8_t i;
    for (i = 0U; i < w; ++i) {
        oled_set_pixel((uint8_t)(x + i), y, on);
    }
}

void oled_draw_vline(uint8_t x, uint8_t y, uint8_t h, uint8_t on)
{
    uint8_t i;
    for (i = 0U; i < h; ++i) {
        oled_set_pixel(x, (uint8_t)(y + i), on);
    }
}

void oled_draw_rect(uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t on)
{
    if (w == 0U || h == 0U) {
        return;
    }
    oled_draw_hline(x, y, w, on);
    oled_draw_hline(x, (uint8_t)(y + h - 1U), w, on);
    oled_draw_vline(x, y, h, on);
    oled_draw_vline((uint8_t)(x + w - 1U), y, h, on);
}

void oled_fill_rect(uint8_t x, uint8_t y, uint8_t w, uint8_t h, uint8_t on)
{
    uint8_t row, col;
    for (row = 0U; row < h; ++row) {
        for (col = 0U; col < w; ++col) {
            oled_set_pixel((uint8_t)(x + col), (uint8_t)(y + row), on);
        }
    }
}

void oled_draw_char(uint8_t x, uint8_t y, char c, uint8_t invert)
{
    uint8_t idx;
    uint8_t col, row;
    if (c < 0x20 || c > 0x7E) {
        c = '?';
    }
    idx = (uint8_t)(c - 0x20);
    for (col = 0U; col < 5U; ++col) {
        uint8_t bits = FONT5X7[idx][col];
        for (row = 0U; row < 7U; ++row) {
            uint8_t px = (uint8_t)((bits >> row) & 1U);
            oled_set_pixel((uint8_t)(x + col), (uint8_t)(y + row),
                           invert ? (uint8_t)(!px) : px);
        }
        oled_set_pixel((uint8_t)(x + col), (uint8_t)(y + 7U), invert ? 1U : 0U);
    }
    for (row = 0U; row < 8U; ++row) {
        oled_set_pixel((uint8_t)(x + 5U), (uint8_t)(y + row), invert ? 1U : 0U);
    }
}

void oled_draw_str(uint8_t x, uint8_t y, const char *s, uint8_t invert)
{
    uint8_t cur_x = x;
    if (s == 0) {
        return;
    }
    while (*s != '\0' && (uint16_t)cur_x + 6U <= OLED_WIDTH) {
        oled_draw_char(cur_x, y, *s++, invert);
        cur_x = (uint8_t)(cur_x + 6U);
    }
}

void oled_draw_progress_bar(uint8_t x, uint8_t y, uint8_t w, uint8_t h,
                            uint8_t pct, uint8_t low_th, uint8_t high_th)
{
    uint8_t inner_w;
    uint8_t fill_w;
    uint8_t lx, hx;

    if (w < 4U || h < 4U) {
        return;
    }
    if (pct > 100U) {
        pct = 100U;
    }
    inner_w = (uint8_t)(w - 2U);
    fill_w = (uint8_t)(((uint16_t)inner_w * pct + 50U) / 100U);

    oled_draw_rect(x, y, w, h, 1U);
    if (fill_w > 0U) {
        oled_fill_rect((uint8_t)(x + 1U), (uint8_t)(y + 1U), fill_w, (uint8_t)(h - 2U), 1U);
    }

    /* Draw threshold tick markers above/below bar */
    lx = (uint8_t)(x + 1U + ((uint16_t)inner_w * low_th) / 100U);
    hx = (uint8_t)(x + 1U + ((uint16_t)inner_w * high_th) / 100U);
    if (y >= 1U) {
        oled_set_pixel(lx, (uint8_t)(y - 1U), 1U);
        oled_set_pixel(hx, (uint8_t)(y - 1U), 1U);
    }
    oled_set_pixel(lx, (uint8_t)(y + h), 1U);
    oled_set_pixel(hx, (uint8_t)(y + h), 1U);
}

static void format_menu_line(char *line, uint8_t cap,
                             const watering_fsm_t *fsm,
                             uint8_t page,
                             uint16_t filt_adc)
{
    const watering_config_t *ec = &fsm->edit_cfg;
    uint8_t p = 0U;
    line[0] = '\0';

    append_str(line, &p, cap, (fsm->menu_page == page) ? "> " : "  ");
    switch (page) {
    case MENU_LOW_TH:
        append_str(line, &p, cap, "LowTh:   ");
        append_u32(line, &p, cap, ec->low_th, 2U);
        append_str(line, &p, cap, "%");
        break;
    case MENU_HIGH_TH:
        append_str(line, &p, cap, "HighTh:  ");
        append_u32(line, &p, cap, ec->high_th, 2U);
        append_str(line, &p, cap, "%");
        break;
    case MENU_PULSE_SEC:
        append_str(line, &p, cap, "Pulse:   ");
        append_u32(line, &p, cap, ec->pulse_sec, 2U);
        append_str(line, &p, cap, "s");
        break;
    case MENU_SOAK_SEC:
        append_str(line, &p, cap, "Soak:    ");
        append_u32(line, &p, cap, ec->soak_sec, 2U);
        append_str(line, &p, cap, "s");
        break;
    case MENU_AUTO_MAX_SEC:
        append_str(line, &p, cap, "AutoMax: ");
        append_u32(line, &p, cap, ec->auto_max_total_sec, 2U);
        append_str(line, &p, cap, "s");
        break;
    case MENU_MANUAL_MAX_SEC:
        append_str(line, &p, cap, "ManMax:  ");
        append_u32(line, &p, cap, ec->manual_max_sec, 2U);
        append_str(line, &p, cap, "s");
        break;
    case MENU_CAL_DRY:
        append_str(line, &p, cap, "CalDry:");
        append_u32(line, &p, cap, ec->adc_dry, 4U);
        append_str(line, &p, cap, " [");
        append_u32(line, &p, cap, filt_adc, 4U);
        append_str(line, &p, cap, "]");
        break;
    case MENU_CAL_WET:
        append_str(line, &p, cap, "CalWet:");
        append_u32(line, &p, cap, ec->adc_wet, 4U);
        append_str(line, &p, cap, " [");
        append_u32(line, &p, cap, filt_adc, 4U);
        append_str(line, &p, cap, "]");
        break;
    case MENU_SAVE_EXIT:
        append_str(line, &p, cap, "SAVE&EXIT (UP/DN)");
        break;
    default:
        break;
    }
}

void oled_render_ui(const watering_fsm_t *fsm,
                    const fsm_outputs_t *out,
                    uint16_t raw_adc,
                    uint16_t filt_adc)
{
    char line[24];
    uint8_t p;

    if (fsm == 0 || out == 0) {
        return;
    }

    (void)raw_adc;
    oled_clear();

    if (out->menu_page == MENU_NORMAL) {
        /* Line 0: Moisture relative reference value + dry alarm badge */
        p = 0U;
        line[0] = '\0';
        append_str(line, &p, sizeof(line), "REF:");
        if (out->fault_flags & (FAULT_SENSOR_OPEN | FAULT_SENSOR_SHORT | FAULT_CAL_INVALID)) {
            append_str(line, &p, sizeof(line), "---%");
        } else {
            append_u32(line, &p, sizeof(line), out->moisture_pct, 2U);
            append_str(line, &p, sizeof(line), "% ");
        }
        oled_draw_str(0U, 0U, line, 0U);
        oled_draw_str(74U, 0U,
                      fsm->cfg.dry_alarm_enabled ? "ALM:ON " : "ALM:OFF",
                      out->dry_alert_active ? 1U : 0U);

        /* Progress bar (y=11..19) with low/high threshold tick markers */
        oled_draw_progress_bar(0U, 11U, 128U, 8U,
                               out->moisture_pct,
                               fsm->cfg.low_th,
                               fsm->cfg.high_th);

        /* Line 2: Thresholds and Auto/Manual mode */
        p = 0U;
        line[0] = '\0';
        append_str(line, &p, sizeof(line), "L:");
        append_u32(line, &p, sizeof(line), fsm->cfg.low_th, 2U);
        append_str(line, &p, sizeof(line), "% H:");
        append_u32(line, &p, sizeof(line), fsm->cfg.high_th, 2U);
        append_str(line, &p, sizeof(line), "% ");
        append_str(line, &p, sizeof(line), fsm->cfg.auto_mode_enabled ? "AUTO" : "MANU");
        oled_draw_str(0U, 23U, line, 0U);

        /* Line 3: State & phase/remaining timer */
        p = 0U;
        line[0] = '\0';
        append_str(line, &p, sizeof(line), "ST:");
        append_str(line, &p, sizeof(line), watering_state_name(out->state));
        if (out->phase_limit_ms > 0U) {
            uint32_t rem_s = (out->phase_limit_ms > out->phase_elapsed_ms)
                                 ? (out->phase_limit_ms - out->phase_elapsed_ms + 999U) / 1000U
                                 : 0U;
            append_str(line, &p, sizeof(line), " ");
            append_u32(line, &p, sizeof(line), rem_s, 2U);
            append_str(line, &p, sizeof(line), "s ");
            append_str(line, &p, sizeof(line), out->pump_on ? "P:ON" : "WAIT");
        } else if (out->last_stop_reason != STOP_NONE) {
            append_str(line, &p, sizeof(line), " ");
            append_str(line, &p, sizeof(line), watering_stop_reason_name(out->last_stop_reason));
        }
        oled_draw_str(0U, 34U, line, 0U);

        /* Line 4: Filtered ADC & pulse/soak timing */
        p = 0U;
        line[0] = '\0';
        append_str(line, &p, sizeof(line), "ADC:");
        append_u32(line, &p, sizeof(line), filt_adc, 4U);
        append_str(line, &p, sizeof(line), " P");
        append_u32(line, &p, sizeof(line), fsm->cfg.pulse_sec, 1U);
        append_str(line, &p, sizeof(line), "/S");
        append_u32(line, &p, sizeof(line), fsm->cfg.soak_sec, 1U);
        append_str(line, &p, sizeof(line), "s");
        oled_draw_str(0U, 45U, line, 0U);

        /* Line 5: Fault banner or relative moisture disclaimer */
        if (out->fault_flags & FAULT_SENSOR_OPEN) {
            oled_draw_str(0U, 56U, "ERR:SENSOR OPEN/VDD", 1U);
        } else if (out->fault_flags & FAULT_SENSOR_SHORT) {
            oled_draw_str(0U, 56U, "ERR:SENSOR SHORT   ", 1U);
        } else if (out->fault_flags & FAULT_CAL_INVALID) {
            oled_draw_str(0U, 56U, "ERR:CAL INVALID    ", 1U);
        } else if (out->fault_flags & FAULT_AUTO_TIMEOUT) {
            oled_draw_str(0U, 56U, "ERR:AUTO TMO DN:CLR", 1U);
        } else if (out->dry_alert_active) {
            oled_draw_str(0U, 56U, "ALERT:DRY  UP:MUTE ", 1U);
        } else {
            oled_draw_str(0U, 56U, "UP:ALM DN:AUT M:PMP", 0U);
        }
    } else {
        /* Interactive Settings Menu */
        uint8_t first_item;
        uint8_t i;

        oled_draw_str(0U, 0U, "== SETTINGS MENU ==", 1U);

        /* Window of 5 visible items scrolling with cursor */
        if (out->menu_page <= 3U) {
            first_item = MENU_LOW_TH;
        } else if (out->menu_page >= MENU_SAVE_EXIT - 2U) {
            first_item = MENU_AUTO_MAX_SEC;
        } else {
            first_item = (uint8_t)(out->menu_page - 2U);
        }

        for (i = 0U; i < 5U; ++i) {
            uint8_t page = (uint8_t)(first_item + i);
            if (page >= MENU_PAGE_COUNT) {
                break;
            }
            format_menu_line(line, sizeof(line), fsm, page, filt_adc);
            oled_draw_str(0U, (uint8_t)(11U + i * 9U), line,
                          (out->menu_page == page) ? 1U : 0U);
        }

        if (fsm->cal_feedback_err) {
            oled_draw_str(0U, 56U, "ERR:SPAN<100/FAULT ", 1U);
        } else if (out->menu_page == MENU_CAL_DRY || out->menu_page == MENU_CAL_WET) {
            oled_draw_str(0U, 56U, "UP:CAP DN:DEF SET:>", 0U);
        } else {
            oled_draw_str(0U, 56U, "SET:NEXT  UP/DN:ADJ", 0U);
        }
    }
}

const uint8_t *oled_get_framebuffer(void)
{
    return g_fb;
}
