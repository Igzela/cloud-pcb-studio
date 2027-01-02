#include "flash_storage.h"
#include "soil_sensor.h"
#include <stddef.h>
#include <string.h>

#if !defined(HOST_TEST) && !defined(SIM_LIB)
#include "stm32f103_hw.h"
#endif

static const flash_backend_t *g_custom_backend = 0;

#if defined(HOST_TEST) || defined(SIM_LIB)
static uint8_t g_mock_flash[FLASH_CFG_PAGE_SIZE];
static uint8_t g_mock_inited = 0U;

static void mock_ensure_init(void)
{
    if (!g_mock_inited) {
        memset(g_mock_flash, 0xFF, sizeof(g_mock_flash));
        g_mock_inited = 1U;
    }
}

void flash_storage_mock_reset_erased(void)
{
    memset(g_mock_flash, 0xFF, sizeof(g_mock_flash));
    g_mock_inited = 1U;
}

void flash_storage_mock_corrupt_byte(uint16_t offset, uint8_t xor_mask)
{
    mock_ensure_init();
    if (offset < FLASH_CFG_PAGE_SIZE) {
        g_mock_flash[offset] ^= xor_mask;
    }
}

const uint8_t *flash_storage_mock_data(void)
{
    mock_ensure_init();
    return g_mock_flash;
}

static int default_flash_read(uint32_t addr, void *dst, uint16_t len)
{
    uint32_t off;
    mock_ensure_init();
    if (addr < FLASH_CFG_PAGE_ADDR) {
        return -1;
    }
    off = addr - FLASH_CFG_PAGE_ADDR;
    if (off + len > FLASH_CFG_PAGE_SIZE) {
        return -1;
    }
    memcpy(dst, &g_mock_flash[off], len);
    return 0;
}

static int default_flash_erase_page(uint32_t page_addr)
{
    if (page_addr != FLASH_CFG_PAGE_ADDR) {
        return -1;
    }
    flash_storage_mock_reset_erased();
    return 0;
}

static int default_flash_write_halfwords(uint32_t addr, const void *src, uint16_t len)
{
    uint32_t off;
    uint16_t i;
    const uint8_t *s = (const uint8_t *)src;
    mock_ensure_init();
    if (addr < FLASH_CFG_PAGE_ADDR || (len & 1U) != 0U) {
        return -1;
    }
    off = addr - FLASH_CFG_PAGE_ADDR;
    if (off + len > FLASH_CFG_PAGE_SIZE) {
        return -1;
    }
    /* Emulate NOR flash AND semantics (can only clear bits 1 -> 0) */
    for (i = 0U; i < len; ++i) {
        g_mock_flash[off + i] &= s[i];
    }
    return 0;
}
#else
static int default_flash_read(uint32_t addr, void *dst, uint16_t len)
{
    return hw_flash_read(addr, dst, len);
}

static int default_flash_erase_page(uint32_t page_addr)
{
    return hw_flash_erase_page(page_addr);
}

static int default_flash_write_halfwords(uint32_t addr, const void *src, uint16_t len)
{
    return hw_flash_write_halfwords(addr, src, len);
}
#endif

static const flash_backend_t g_default_backend = {
    default_flash_read,
    default_flash_erase_page,
    default_flash_write_halfwords
};

/* Compile-time guard: struct must be halfword-aligned for STM32 Flash programming */
typedef char cfg_size_must_be_even[(sizeof(watering_config_t) % 2U == 0U) ? 1 : -1];

void flash_storage_set_backend(const flash_backend_t *backend)
{
    g_custom_backend = backend;
}

uint16_t flash_crc16_ccitt(const uint8_t *data, uint16_t len)
{
    uint16_t crc = 0xFFFFU;
    uint16_t i;
    uint8_t b;

    for (i = 0U; i < len; ++i) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (b = 0U; b < 8U; ++b) {
            if ((crc & 0x8000U) != 0U) {
                crc = (uint16_t)((crc << 1) ^ 0x1021U);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

void config_set_defaults(watering_config_t *cfg)
{
    if (cfg == 0) {
        return;
    }
    memset(cfg, 0, sizeof(*cfg));
    cfg->magic = FLASH_CFG_MAGIC;
    cfg->version = FLASH_CFG_VERSION;
    cfg->low_th = CFG_DEFAULT_LOW_TH;
    cfg->high_th = CFG_DEFAULT_HIGH_TH;
    cfg->pulse_sec = CFG_DEFAULT_PULSE_SEC;
    cfg->soak_sec = CFG_DEFAULT_SOAK_SEC;
    cfg->auto_max_total_sec = CFG_DEFAULT_AUTO_MAX_SEC;
    cfg->manual_max_sec = CFG_DEFAULT_MANUAL_SEC;
    cfg->adc_dry = CFG_DEFAULT_ADC_DRY;
    cfg->adc_wet = CFG_DEFAULT_ADC_WET;
    cfg->dry_alarm_enabled = CFG_DEFAULT_DRY_ALARM;
    cfg->auto_mode_enabled = CFG_DEFAULT_AUTO_MODE;
    cfg->reserved = 0U;
    cfg->pad = 0U;
    config_update_crc(cfg);
}

void config_update_crc(watering_config_t *cfg)
{
    uint16_t crc_len = (uint16_t)offsetof(watering_config_t, crc16);
    if (cfg == 0) {
        return;
    }
    cfg->magic = FLASH_CFG_MAGIC;
    cfg->version = FLASH_CFG_VERSION;
    cfg->reserved = 0U;
    cfg->pad = 0U;
    cfg->crc16 = flash_crc16_ccitt((const uint8_t *)cfg, crc_len);
}

uint8_t config_validate(const watering_config_t *cfg)
{
    uint16_t crc_len = (uint16_t)offsetof(watering_config_t, crc16);
    uint16_t calc_crc;

    if (cfg == 0) {
        return 0U;
    }
    if (cfg->magic != FLASH_CFG_MAGIC || cfg->version != FLASH_CFG_VERSION) {
        return 0U;
    }
    calc_crc = flash_crc16_ccitt((const uint8_t *)cfg, crc_len);
    if (calc_crc != cfg->crc16) {
        return 0U;
    }
    if (cfg->low_th < CFG_LOW_TH_MIN || cfg->low_th > CFG_LOW_TH_MAX) {
        return 0U;
    }
    if (cfg->high_th < CFG_HIGH_TH_MIN || cfg->high_th > CFG_HIGH_TH_MAX) {
        return 0U;
    }
    if (cfg->low_th > (uint8_t)(cfg->high_th - CFG_HYST_MIN_GAP)) {
        return 0U;
    }
    if (cfg->pulse_sec < CFG_PULSE_SEC_MIN || cfg->pulse_sec > CFG_PULSE_SEC_MAX) {
        return 0U;
    }
    if (cfg->soak_sec < CFG_SOAK_SEC_MIN || cfg->soak_sec > CFG_SOAK_SEC_MAX) {
        return 0U;
    }
    if (cfg->auto_max_total_sec < CFG_AUTO_MAX_SEC_MIN ||
        cfg->auto_max_total_sec > CFG_AUTO_MAX_SEC_MAX) {
        return 0U;
    }
    if (cfg->manual_max_sec < CFG_MANUAL_MAX_SEC_MIN ||
        cfg->manual_max_sec > CFG_MANUAL_MAX_SEC_MAX) {
        return 0U;
    }
    if (!soil_sensor_cal_valid(cfg->adc_dry, cfg->adc_wet)) {
        return 0U;
    }
    if (cfg->dry_alarm_enabled > 1U || cfg->auto_mode_enabled > 1U) {
        return 0U;
    }
    return 1U;
}

void config_sanitize(watering_config_t *cfg)
{
    if (cfg == 0) {
        return;
    }
    if (cfg->low_th < CFG_LOW_TH_MIN) {
        cfg->low_th = CFG_LOW_TH_MIN;
    } else if (cfg->low_th > CFG_LOW_TH_MAX) {
        cfg->low_th = CFG_LOW_TH_MAX;
    }
    if (cfg->high_th < CFG_HIGH_TH_MIN) {
        cfg->high_th = CFG_HIGH_TH_MIN;
    } else if (cfg->high_th > CFG_HIGH_TH_MAX) {
        cfg->high_th = CFG_HIGH_TH_MAX;
    }
    if (cfg->low_th > (uint8_t)(cfg->high_th - CFG_HYST_MIN_GAP)) {
        if (cfg->high_th >= (uint8_t)(CFG_LOW_TH_MIN + CFG_HYST_MIN_GAP)) {
            cfg->low_th = (uint8_t)(cfg->high_th - CFG_HYST_MIN_GAP);
        } else {
            cfg->low_th = CFG_DEFAULT_LOW_TH;
            cfg->high_th = CFG_DEFAULT_HIGH_TH;
        }
    }
    if (cfg->pulse_sec < CFG_PULSE_SEC_MIN) {
        cfg->pulse_sec = CFG_PULSE_SEC_MIN;
    } else if (cfg->pulse_sec > CFG_PULSE_SEC_MAX) {
        cfg->pulse_sec = CFG_PULSE_SEC_MAX;
    }
    if (cfg->soak_sec < CFG_SOAK_SEC_MIN) {
        cfg->soak_sec = CFG_SOAK_SEC_MIN;
    } else if (cfg->soak_sec > CFG_SOAK_SEC_MAX) {
        cfg->soak_sec = CFG_SOAK_SEC_MAX;
    }
    if (cfg->auto_max_total_sec < CFG_AUTO_MAX_SEC_MIN) {
        cfg->auto_max_total_sec = CFG_AUTO_MAX_SEC_MIN;
    } else if (cfg->auto_max_total_sec > CFG_AUTO_MAX_SEC_MAX) {
        cfg->auto_max_total_sec = CFG_AUTO_MAX_SEC_MAX;
    }
    if (cfg->manual_max_sec < CFG_MANUAL_MAX_SEC_MIN) {
        cfg->manual_max_sec = CFG_MANUAL_MAX_SEC_MIN;
    } else if (cfg->manual_max_sec > CFG_MANUAL_MAX_SEC_MAX) {
        cfg->manual_max_sec = CFG_MANUAL_MAX_SEC_MAX;
    }
    if (!soil_sensor_cal_valid(cfg->adc_dry, cfg->adc_wet)) {
        cfg->adc_dry = CFG_DEFAULT_ADC_DRY;
        cfg->adc_wet = CFG_DEFAULT_ADC_WET;
    }
    cfg->dry_alarm_enabled = (cfg->dry_alarm_enabled != 0U) ? 1U : 0U;
    cfg->auto_mode_enabled = (cfg->auto_mode_enabled != 0U) ? 1U : 0U;
    config_update_crc(cfg);
}

typedef struct {
    uint32_t          seq;
    uint32_t          seq_inv;
    watering_config_t cfg;
} flash_slot_t;

typedef char flash_slot_size_check[(sizeof(flash_slot_t) == FLASH_CFG_SLOT_SIZE) ? 1 : -1];
typedef char flash_slot_even_check[(sizeof(flash_slot_t) % 2U == 0U) ? 1 : -1];

static uint8_t slot_is_erased(const uint8_t *raw, uint16_t len)
{
    uint16_t i;
    for (i = 0U; i < len; ++i) {
        if (raw[i] != 0xFFU) {
            return 0U;
        }
    }
    return 1U;
}

static uint8_t slot_is_valid(const flash_slot_t *slot)
{
    if (slot->seq == 0UL || slot->seq == 0xFFFFFFFFUL) {
        return 0U;
    }
    if (slot->seq_inv != ~slot->seq) {
        return 0U;
    }
    return config_validate(&slot->cfg);
}

static void scan_slots(const flash_backend_t *be,
                       uint8_t *out_has_valid,
                       uint32_t *out_best_seq,
                       watering_config_t *out_best_cfg,
                       int16_t *out_last_occupied)
{
    flash_slot_t slot;
    uint16_t i;
    uint8_t has_valid = 0U;
    uint32_t best_seq = 0UL;
    int16_t last_occupied = -1;

    for (i = 0U; i < FLASH_CFG_SLOT_COUNT; ++i) {
        uint32_t addr = FLASH_CFG_PAGE_ADDR + (uint32_t)i * FLASH_CFG_SLOT_SIZE;
        if (be->read(addr, &slot, (uint16_t)sizeof(slot)) != 0) {
            last_occupied = (int16_t)i;
            continue;
        }
        if (slot_is_erased((const uint8_t *)&slot, (uint16_t)sizeof(slot))) {
            continue;
        }
        last_occupied = (int16_t)i;
        if (slot_is_valid(&slot)) {
            if (!has_valid || (int32_t)(slot.seq - best_seq) > 0) {
                has_valid = 1U;
                best_seq = slot.seq;
                if (out_best_cfg != 0) {
                    *out_best_cfg = slot.cfg;
                }
            }
        }
    }

    if (out_has_valid != 0) {
        *out_has_valid = has_valid;
    }
    if (out_best_seq != 0) {
        *out_best_seq = best_seq;
    }
    if (out_last_occupied != 0) {
        *out_last_occupied = last_occupied;
    }
}

uint8_t flash_storage_load(watering_config_t *cfg)
{
    const flash_backend_t *be = (g_custom_backend != 0) ? g_custom_backend : &g_default_backend;
    watering_config_t best;
    uint8_t has_valid = 0U;

    if (cfg == 0) {
        return 0U;
    }
    memset(&best, 0, sizeof(best));
    scan_slots(be, &has_valid, 0, &best, 0);
    if (has_valid) {
        *cfg = best;
        return 1U;
    }
    config_set_defaults(cfg);
    return 0U;
}

uint8_t flash_storage_save(watering_config_t *cfg)
{
    const flash_backend_t *be = (g_custom_backend != 0) ? g_custom_backend : &g_default_backend;
    watering_config_t best;
    flash_slot_t slot;
    flash_slot_t verify;
    uint8_t has_valid = 0U;
    uint32_t best_seq = 0UL;
    uint32_t next_seq;
    int16_t last_occupied = -1;
    uint16_t next_idx;
    uint32_t target_addr;

    if (cfg == 0) {
        return 0U;
    }
    config_sanitize(cfg);

    memset(&best, 0, sizeof(best));
    scan_slots(be, &has_valid, &best_seq, &best, &last_occupied);

    /* Skip redundant Flash writes when persisted config is identical (FW-005). */
    if (has_valid && memcmp(&best, cfg, sizeof(*cfg)) == 0) {
        return 1U;
    }

    next_seq = has_valid ? (best_seq + 1UL) : 1UL;
    while (next_seq == 0UL || next_seq == 0xFFFFFFFFUL) {
        next_seq++;
    }

    next_idx = (uint16_t)(last_occupied + 1);
    if (next_idx >= FLASH_CFG_SLOT_COUNT) {
        if (be->erase_page(FLASH_CFG_PAGE_ADDR) != 0) {
            return 0U;
        }
        next_idx = 0U;
    }

    slot.seq = next_seq;
    slot.seq_inv = ~next_seq;
    slot.cfg = *cfg;

    target_addr = FLASH_CFG_PAGE_ADDR + (uint32_t)next_idx * FLASH_CFG_SLOT_SIZE;
    if (be->write_halfwords(target_addr, &slot, (uint16_t)sizeof(slot)) != 0) {
        return 0U;
    }
    if (be->read(target_addr, &verify, (uint16_t)sizeof(verify)) != 0) {
        return 0U;
    }
    return (memcmp(&slot, &verify, sizeof(slot)) == 0) ? 1U : 0U;
}
