#include <stdio.h>
#include <stdint.h>
#include <string.h>

#include "stm32f103_hw.h"

/* Declare mock hooks exposed by stm32f103_hw.c under -DHW_MOCK_REGS */
typedef void (*hw_mock_poll_cb_t)(volatile uint32_t *reg, uint32_t mask, uint32_t iter);
typedef void (*hw_mock_gpio_cb_t)(void);
hw_mock_poll_cb_t g_mock_poll_cb = 0;
hw_mock_gpio_cb_t g_mock_gpio_cb = 0;
uint32_t g_mock_i2c_recover_calls = 0UL;
uint32_t g_mock_i2c_scl_pulses = 0UL;
uint32_t g_mock_i2c_stop_seen = 0UL;

extern void NMI_Handler(void);

static int g_total = 0;
static int g_passed = 0;
static int g_failed = 0;
static const char *g_suite = "init";

#define CHECK(cond, msg) do { \
    g_total++; \
    if (cond) { \
        g_passed++; \
    } else { \
        g_failed++; \
        fprintf(stderr, "FAIL [%s] line %d: %s\n", g_suite, __LINE__, msg); \
    } \
} while (0)

static void reset_all(void)
{
    hw_mock_reset();
    g_mock_poll_cb = 0;
    g_mock_gpio_cb = 0;
    g_mock_i2c_recover_calls = 0UL;
    g_mock_i2c_scl_pulses = 0UL;
    g_mock_i2c_stop_seen = 0UL;
}

/* --- Poll hook helpers --- */
static uint32_t g_target_iter = 0UL;
static uint32_t g_set_mask = 0UL;
static volatile uint32_t *g_target_reg = 0;
static uint32_t g_poll_seen = 0UL;

static void cb_clear_at_iter(volatile uint32_t *reg, uint32_t mask, uint32_t iter)
{
    (void)mask;
    g_poll_seen = iter;
    if (reg == g_target_reg && iter == g_target_iter) {
        *reg &= ~g_set_mask;
    }
}

static void cb_set_at_iter(volatile uint32_t *reg, uint32_t mask, uint32_t iter)
{
    (void)mask;
    g_poll_seen = iter;
    if (reg == g_target_reg && iter == g_target_iter) {
        *reg |= g_set_mask;
    }
}

static uint32_t g_sda_release_pulse = 0UL;
static void cb_i2c_release_sda(void)
{
    if (g_sda_release_pulse > 0UL && g_mock_i2c_scl_pulses >= g_sda_release_pulse) {
        GPIOB->IDR |= (1UL << PIN_I2C_SDA_BIT);
    }
}

static void cb_clock_all_ok(volatile uint32_t *reg, uint32_t mask, uint32_t iter)
{
    (void)iter;
    if (reg == &RCC->CR && mask == (1UL << 17)) {
        RCC->CR |= (1UL << 17); /* HSERDY */
    } else if (reg == &RCC->CR && mask == (1UL << 25)) {
        RCC->CR |= (1UL << 25); /* PLLRDY */
    } else if (reg == &RCC->CFGR && mask == 0x8UL) {
        RCC->CFGR = (RCC->CFGR & ~0xCUL) | 0x8UL; /* SWS = PLL */
    }
}

static void cb_clock_pll_fail(volatile uint32_t *reg, uint32_t mask, uint32_t iter)
{
    (void)iter;
    if (reg == &RCC->CR && mask == (1UL << 17)) {
        RCC->CR |= (1UL << 17); /* HSERDY=1, PLLRDY stays 0 */
    }
}

static void cb_clock_sws_fail(volatile uint32_t *reg, uint32_t mask, uint32_t iter)
{
    (void)iter;
    if (reg == &RCC->CR && mask == (1UL << 17)) {
        RCC->CR |= (1UL << 17);
    } else if (reg == &RCC->CR && mask == (1UL << 25)) {
        RCC->CR |= (1UL << 25); /* SWS stays 0 */
    }
}

static uint32_t g_i2c_err_on_btf = 0UL;
static uint32_t g_i2c_err_on_txe = 0UL;
static void cb_i2c_normal_or_err(volatile uint32_t *reg, uint32_t mask, uint32_t iter)
{
    g_poll_seen = iter;
    if (reg == &I2C1->SR1 && mask == ((1UL << 0) | (1UL << 8) | (1UL << 9))) {
        I2C1->SR1 |= (1UL << 0); /* SB */
    } else if (reg == &I2C1->SR1 && (mask & (1UL << 1))) {
        I2C1->SR1 |= (1UL << 1); /* ADDR */
    } else if (reg == &I2C1->SR1 && (mask & (1UL << 7))) {
        if (g_i2c_err_on_txe != 0UL) {
            I2C1->SR1 |= g_i2c_err_on_txe;
        } else {
            I2C1->SR1 |= (1UL << 7); /* TXE */
        }
    } else if (reg == &I2C1->SR1 && (mask & (1UL << 2))) {
        if (g_i2c_err_on_btf != 0UL) {
            I2C1->SR1 |= g_i2c_err_on_btf;
        } else {
            I2C1->SR1 |= (1UL << 2); /* BTF */
        }
    }
}

static uint32_t g_iwdg_polls = 0UL;
static void cb_iwdg_clear(volatile uint32_t *reg, uint32_t mask, uint32_t iter)
{
    (void)mask;
    g_iwdg_polls = iter + 1UL;
    if (reg == &IWDG->SR && iter == 3UL) {
        IWDG->SR = 0UL;
    }
}

static void cb_flash_bsy_stuck(volatile uint32_t *reg, uint32_t mask, uint32_t iter)
{
    (void)iter;
    if (reg == &FLASH->SR && mask == (1UL << 0)) {
        FLASH->SR |= (1UL << 0); /* Emulate read-only BSY=1 staying asserted */
    }
}

static void test_fw001_timeouts_and_boundaries(void)
{
    uint16_t val;
    uint16_t hw = 0x1234U;
    g_suite = "FW-001_timeouts";

    /* FLASH BSY stuck -> must return -1 (not wrap to 0) */
    reset_all();
    FLASH->SR = (1UL << 0);
    g_mock_poll_cb = cb_flash_bsy_stuck;
    CHECK(hw_mock_flash_wait_busy() == -1, "flash_wait_busy returns -1 when BSY stuck");
    CHECK(hw_flash_erase_page(HW_FLASH_CONFIG_ADDR) == -1, "erase returns -1 when BSY stuck");
    CHECK(hw_flash_write_halfwords(HW_FLASH_CONFIG_ADDR, &hw, 2U) == -1, "write returns -1 when BSY stuck");

    /* FLASH BSY clears on exact final iteration (1000000UL) -> must return 0 */
    reset_all();
    FLASH->SR = (1UL << 0);
    g_target_reg = &FLASH->SR;
    g_set_mask = (1UL << 0);
    g_target_iter = 1000000UL;
    g_mock_poll_cb = cb_clear_at_iter;
    CHECK(hw_mock_flash_wait_busy() == 0, "flash_wait_busy succeeds when BSY clears on exact last iter");
    CHECK(g_poll_seen == 1000000UL, "flash_wait_busy polled through exact last iteration");

    /* ADC EOC stuck -> returns 4095U (NOT stale DR=1800) */
    reset_all();
    ADC1->DR = 1800UL;
    val = hw_adc_read_soil();
    CHECK(val == 4095U && hw_adc_last_timeout() == 1U, "ADC returns 4095U sentinel on EOC timeout");

    /* ADC EOC sets on exact final iteration (50000UL) -> returns DR=2123 */
    reset_all();
    ADC1->DR = 2123UL;
    g_target_reg = &ADC1->SR;
    g_set_mask = (1UL << 1);
    g_target_iter = 50000UL;
    g_mock_poll_cb = cb_set_at_iter;
    val = hw_adc_read_soil();
    CHECK(val == 2123U && hw_adc_last_timeout() == 0U, "ADC returns valid DR when EOC sets on exact last iter");

    /* I2C BUSY stuck -> returns -1 and calls recover */
    reset_all();
    I2C1->SR2 = (1UL << 1);
    {
        uint8_t b = 0xAAU;
        CHECK(hw_i2c_write(0x3CU, &b, 1U) == -1, "I2C BUSY timeout returns -1");
        CHECK(g_mock_i2c_recover_calls == 1UL, "I2C BUSY timeout triggers hw_i2c_recover");
    }

    /* I2C BTF stuck -> returns -1 and calls recover */
    reset_all();
    g_i2c_err_on_btf = 0UL;
    g_i2c_err_on_txe = 0UL;
    g_mock_poll_cb = 0;
    {
        uint8_t b = 0xAAU;
        /* Leave SR1=0 so SB wait times out */
        CHECK(hw_i2c_write(0x3CU, &b, 1U) == -1, "I2C SB timeout returns -1");
        CHECK(g_mock_i2c_recover_calls == 1UL, "I2C SB timeout triggers hw_i2c_recover");
    }
}

static void test_fw003_i2c_recovery(void)
{
    g_suite = "FW-003_i2c_recover";

    /* SDA released on pulse 3 -> stops early at 3 pulses + STOP + AF_OD restored */
    reset_all();
    GPIOB->IDR = 0UL; /* SDA stuck low */
    g_sda_release_pulse = 3UL;
    g_mock_gpio_cb = cb_i2c_release_sda;
    hw_i2c_recover();
    CHECK(g_mock_i2c_scl_pulses == 3UL, "9-pulse recovery exits early once SDA releases on pulse 3");
    CHECK(g_mock_i2c_stop_seen >= 1UL, "recovery emits manual STOP condition");
    CHECK(((GPIOB->CRL >> (6U * 4U)) & 0xFU) == 0xFU, "PB6 SCL restored to AF_OD (0xF)");
    CHECK(((GPIOB->CRL >> (7U * 4U)) & 0xFU) == 0xFU, "PB7 SDA restored to AF_OD (0xF)");
    CHECK((I2C1->CR1 & (1UL << 0)) != 0UL, "I2C1 PE re-enabled after recovery");

    /* SDA stuck low permanently -> caps strictly at 9 pulses + STOP */
    reset_all();
    GPIOB->IDR = 0UL;
    g_sda_release_pulse = 0UL;
    hw_i2c_recover();
    CHECK(g_mock_i2c_scl_pulses == 9UL, "recovery stops at exactly 9 SCL pulses if SDA stays low");
    CHECK(g_mock_i2c_stop_seen == 1UL, "recovery emits manual STOP even when SDA stays stuck");
}

static void test_fw005_flash_errors_and_bounds(void)
{
    uint16_t buf = 0x55AAU;
    uint8_t rd[4];
    g_suite = "FW-005_flash_hw";

    reset_all();
    FLASH->SR = (1UL << 2); /* PGERR */
    CHECK(hw_flash_erase_page(HW_FLASH_CONFIG_ADDR) == -1, "erase returns -1 on PGERR");
    CHECK((FLASH->SR & ((1UL << 2) | (1UL << 4) | (1UL << 5))) == ((1UL << 2) | (1UL << 4) | (1UL << 5)),
          "erase writes rc_w1 clear mask for PGERR/WRPRTERR/EOP");

    reset_all();
    FLASH->SR = (1UL << 4); /* WRPRTERR */
    CHECK(hw_flash_write_halfwords(HW_FLASH_CONFIG_ADDR, &buf, 2U) == -1,
          "write returns -1 on WRPRTERR");

    reset_all();
    CHECK(hw_flash_read(0xFFFFFFFEUL, rd, 4U) == -1, "flash_read rejects overflow addr");
    CHECK(hw_flash_write_halfwords(0x0800FFFEUL, &buf, 4U) == -1, "flash_write rejects out-of-page len");
    CHECK(hw_flash_erase_page(0x08000000UL) == -1, "flash_erase refuses non-Page-63 address");
}

static void test_fw009_fw010_clocks_and_i2c_timing(void)
{
    g_suite = "FW-009_FW-010_clocks";

    /* Normal 72 MHz HSE path */
    reset_all();
    g_mock_poll_cb = cb_clock_all_ok;
    hw_mock_clock_init_72mhz();
    hw_mock_i2c1_init();
    hw_mock_usart1_init();
    CHECK(g_sysclk_hz == 72000000UL && g_apb1_hz == 36000000UL && g_apb2_hz == 72000000UL,
          "72 MHz HSE clock globals set");
    CHECK((RCC->CR & (1UL << 19)) != 0UL, "CSSON enabled when running on HSE PLL");
    CHECK(I2C1->CR2 == 36UL && I2C1->CCR == 180UL && I2C1->TRISE == 37UL,
          "100 kHz SM I2C1 @ 36 MHz APB1 -> CCR=180, TRISE=37");
    CHECK(USART1->BRR == 625UL, "USART1 BRR=625 @ 72 MHz");

    /* CSS NMI fallback to 8 MHz HSI */
    RCC->CIR = (1UL << 7); /* CSSF */
    NMI_Handler();
    CHECK(hw_clock_css_tripped() == 1U && g_sysclk_hz == 8000000UL && RCC->CFGR == 0UL,
          "CSS NMI falls back cleanly to 8 MHz HSI");
    CHECK(SysTick->LOAD == 7999UL, "CSS NMI updates SysTick LOAD to 1 kHz @ 8 MHz");

    /* HSE fail -> 8 MHz HSI */
    reset_all();
    hw_mock_clock_init_72mhz();
    hw_mock_i2c1_init();
    hw_mock_usart1_init();
    CHECK(g_apb1_hz == 8000000UL && I2C1->CCR == 40UL && I2C1->TRISE == 9UL,
          "100 kHz SM I2C1 @ 8 MHz HSI -> CCR=40, TRISE=9");
    CHECK(USART1->BRR == 69UL, "USART1 BRR=69 @ 8 MHz HSI");

    /* HSERDY=1, PLLRDY=0 -> rolls back CFGR, FLASH->ACR, PLLON, HSEON */
    reset_all();
    g_mock_poll_cb = cb_clock_pll_fail;
    hw_mock_clock_init_72mhz();
    CHECK(g_apb1_hz == 8000000UL && RCC->CFGR == 0UL && FLASH->ACR == (1UL << 4),
          "PLL timeout rolls back RCC->CFGR and FLASH->ACR");
    CHECK((RCC->CR & ((1UL << 24) | (1UL << 16))) == 0UL,
          "PLL timeout disables PLLON and HSEON");

    /* HSERDY=1, PLLRDY=1, SWS!=PLL timeout -> rolls back cleanly */
    reset_all();
    g_mock_poll_cb = cb_clock_sws_fail;
    hw_mock_clock_init_72mhz();
    CHECK(g_sysclk_hz == 8000000UL && RCC->CFGR == 0UL,
          "SWS timeout rolls back to 8 MHz HSI");
}

static void test_fw011_i2c_errors(void)
{
    uint8_t data[2] = {0x40U, 0x55U};
    g_suite = "FW-011_i2c_errors";

    /* AF on final BTF wait returns -1 promptly without full timeout or recover */
    reset_all();
    g_i2c_err_on_txe = 0UL;
    g_i2c_err_on_btf = (1UL << 10); /* AF */
    g_mock_poll_cb = cb_i2c_normal_or_err;
    CHECK(hw_i2c_write(0x3CU, data, 2U) == -1, "final-byte AF returns -1");
    CHECK(g_poll_seen == 0UL, "final-byte AF exits on first poll without spinning");
    CHECK(I2C1->SR1 == (uint32_t)(~(1UL << 10)), "AF cleared using direct rc_w0 write-0 mask");
    CHECK((I2C1->CR1 & (1UL << 9)) != 0UL, "STOP issued on AF");
    CHECK(g_mock_i2c_recover_calls == 0UL, "plain NACK does not run 9-pulse recover");

    /* BERR mid-transfer clears flag and triggers hw_i2c_recover */
    reset_all();
    g_i2c_err_on_txe = (1UL << 8); /* BERR */
    g_i2c_err_on_btf = 0UL;
    g_mock_poll_cb = cb_i2c_normal_or_err;
    CHECK(hw_i2c_write(0x3CU, data, 2U) == -1, "BERR returns -1");
    CHECK(g_mock_i2c_recover_calls == 1UL, "BERR triggers hw_i2c_recover");
}

static void test_fw014_fw015_fw016_hardening(void)
{
    g_suite = "FW-014_015_016";

    /* FW-014: IWDG polls SR==0 before final reload */
    reset_all();
    IWDG->SR = 0x3UL;
    g_mock_poll_cb = cb_iwdg_clear;
    hw_iwdg_init();
    CHECK(IWDG->PR == 4UL && IWDG->RLR == 1250UL && IWDG->KR == 0xAAAAUL,
          "IWDG sets PR/RLR and ends with reload");
    CHECK(g_iwdg_polls == 4UL, "IWDG polled SR until PVU/RVU cleared");

    /* FW-014: does not hang if IWDG->SR stays non-zero */
    reset_all();
    IWDG->SR = 0x3UL;
    hw_iwdg_init();
    CHECK(IWDG->KR == 0xAAAAUL, "IWDG init returns cleanly on SR timeout");

    /* FW-015: PA10 pull-up, RE=0, hw_uart_putc skips DR on TXE timeout */
    reset_all();
    hw_mock_gpio_init();
    hw_mock_usart1_init();
    CHECK(((GPIOA->CRH >> ((10U - 8U) * 4U)) & 0xFU) == 0x8U, "PA10 configured input pull-up");
    CHECK((USART1->CR1 & (1UL << 2)) == 0UL, "USART1 RE disabled (TX-only)");
    USART1->DR = 0x5AU;
    USART1->SR = 0UL; /* TXE=0 stuck */
    hw_uart_putc('X');
    CHECK(USART1->DR == 0x5AU, "hw_uart_putc skips DR write on TXE timeout");

    /* FW-016: ADC calibration timeout tracked + atomic LED toggle via BSRR/BRR */
    reset_all();
    ADC1->CR2 = (1UL << 3); /* RSTCAL stuck */
    hw_mock_adc1_init();
    CHECK(hw_adc_cal_failed() == 1U, "adc1_init flags RSTCAL timeout");

    reset_all();
    GPIOC->ODR = (1UL << PIN_LED_RUN_BIT);
    hw_toggle_led_run();
    CHECK(GPIOC->BRR == (1UL << PIN_LED_RUN_BIT) && GPIOC->BSRR == 0UL,
          "hw_toggle_led_run uses BRR when ODR bit is 1");
    GPIOC->ODR = 0UL;
    GPIOC->BRR = 0UL;
    hw_toggle_led_run();
    CHECK(GPIOC->BSRR == (1UL << PIN_LED_RUN_BIT),
          "hw_toggle_led_run uses BSRR when ODR bit is 0");
}

int main(void)
{
    test_fw001_timeouts_and_boundaries();
    test_fw003_i2c_recovery();
    test_fw005_flash_errors_and_bounds();
    test_fw009_fw010_clocks_and_i2c_timing();
    test_fw011_i2c_errors();
    test_fw014_fw015_fw016_hardening();

    printf("HW mock-register tests: %d/%d passed (%d failed)\n", g_passed, g_total, g_failed);
    return (g_failed == 0) ? 0 : 1;
}
