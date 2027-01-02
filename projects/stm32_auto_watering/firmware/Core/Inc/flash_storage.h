#ifndef FLASH_STORAGE_H
#define FLASH_STORAGE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define FLASH_CFG_MAGIC           0x57415452UL  /* "WATR" */
#define FLASH_CFG_VERSION         1U
#define FLASH_CFG_PAGE_ADDR       0x0800FC00UL  /* STM32F103C8 Page 63 (1 KB) */
#define FLASH_CFG_PAGE_SIZE       1024U
#define FLASH_CFG_SLOT_SIZE       36U           /* seq(4) + ~seq(4) + cfg(28) */
#define FLASH_CFG_SLOT_COUNT      (FLASH_CFG_PAGE_SIZE / FLASH_CFG_SLOT_SIZE) /* 28 */

/* Parameter limits */
#define CFG_LOW_TH_MIN            5U
#define CFG_LOW_TH_MAX            90U
#define CFG_HIGH_TH_MIN           10U
#define CFG_HIGH_TH_MAX           95U
#define CFG_HYST_MIN_GAP          5U            /* Enforce low_th <= high_th - 5 */

#define CFG_PULSE_SEC_MIN         1U
#define CFG_PULSE_SEC_MAX         30U
#define CFG_SOAK_SEC_MIN          3U
#define CFG_SOAK_SEC_MAX          120U
#define CFG_AUTO_MAX_SEC_MIN      5U
#define CFG_AUTO_MAX_SEC_MAX      300U
#define CFG_MANUAL_MAX_SEC_MIN    1U
#define CFG_MANUAL_MAX_SEC_MAX    60U

/* Defaults (pulse_sec=5, soak_sec=15 justified by SIL infiltration sweep) */
#define CFG_DEFAULT_LOW_TH        30U
#define CFG_DEFAULT_HIGH_TH       70U
#define CFG_DEFAULT_PULSE_SEC     5U
#define CFG_DEFAULT_SOAK_SEC      15U
#define CFG_DEFAULT_AUTO_MAX_SEC  30U
#define CFG_DEFAULT_MANUAL_SEC    15U
#define CFG_DEFAULT_ADC_DRY       3100U
#define CFG_DEFAULT_ADC_WET       1350U
#define CFG_DEFAULT_DRY_ALARM     1U
#define CFG_DEFAULT_AUTO_MODE     1U

typedef struct {
    uint32_t magic;
    uint16_t version;
    uint8_t  low_th;              /* % relative moisture ref value */
    uint8_t  high_th;             /* % relative moisture ref value */
    uint16_t pulse_sec;           /* Auto watering pulse duration (s) */
    uint16_t soak_sec;            /* Auto soak/infiltration wait (s) */
    uint16_t auto_max_total_sec;  /* Single-episode cumulative pump cap (s) */
    uint16_t manual_max_sec;      /* Manual watering mandatory cap (s) */
    uint16_t adc_dry;             /* 12-bit ADC dry endpoint */
    uint16_t adc_wet;             /* 12-bit ADC wet endpoint */
    uint8_t  dry_alarm_enabled;   /* 0=OFF, 1=ON */
    uint8_t  auto_mode_enabled;   /* 0=MANUAL ONLY, 1=AUTO */
    uint16_t reserved;            /* Keep 4-byte alignment */
    uint16_t crc16;               /* CRC16-CCITT over preceding bytes */
    uint16_t pad;                 /* Align struct to 28 bytes (14 halfwords) */
} watering_config_t;

typedef struct {
    int (*read)(uint32_t addr, void *dst, uint16_t len);
    int (*erase_page)(uint32_t page_addr);
    int (*write_halfwords)(uint32_t addr, const void *src, uint16_t len);
} flash_backend_t;

uint16_t flash_crc16_ccitt(const uint8_t *data, uint16_t len);
void config_set_defaults(watering_config_t *cfg);
uint8_t config_validate(const watering_config_t *cfg);
void config_sanitize(watering_config_t *cfg);
void config_update_crc(watering_config_t *cfg);

/* Returns 1 if valid config loaded from Flash, 0 if defaults were applied. */
uint8_t flash_storage_load(watering_config_t *cfg);
/* Returns 1 on success, 0 on write/verify failure. */
uint8_t flash_storage_save(watering_config_t *cfg);

/* Optional backend injection for unit tests / SIL */
void flash_storage_set_backend(const flash_backend_t *backend);

#if defined(HOST_TEST) || defined(SIM_LIB)
void flash_storage_mock_reset_erased(void);
void flash_storage_mock_corrupt_byte(uint16_t offset, uint8_t xor_mask);
const uint8_t *flash_storage_mock_data(void);
#endif

#ifdef __cplusplus
}
#endif

#endif /* FLASH_STORAGE_H */
