#include "stm32f103_hw.h"

/* Clock globals (updated on init / CSS fallback) */
uint32_t g_sysclk_hz = 8000000UL;
uint32_t g_apb1_hz   = 8000000UL;
uint32_t g_apb2_hz   = 8000000UL;

static volatile uint32_t g_ms_ticks = 0UL;
static volatile uint8_t  g_css_tripped = 0U;
static uint8_t           g_adc_cal_err = 0U;
static uint8_t           g_adc_timeout_flag = 0U;

/* RCC / FLASH / I2C / ADC / IWDG bit definitions (RM0008 Rev 21) */
#define RCC_CR_HSEON        (1UL << 16)
#define RCC_CR_HSERDY       (1UL << 17)
#define RCC_CR_CSSON        (1UL << 19)
#define RCC_CR_PLLON        (1UL << 24)
#define RCC_CR_PLLRDY       (1UL << 25)
#define RCC_CIR_CSSF        (1UL << 7)
#define RCC_CIR_CSSC        (1UL << 23)

#define FLASH_SR_BSY        (1UL << 0)
#define FLASH_SR_PGERR      (1UL << 2)
#define FLASH_SR_WRPRTERR   (1UL << 4)
#define FLASH_SR_EOP        (1UL << 5)
#define FLASH_SR_ERR_MASK   (FLASH_SR_PGERR | FLASH_SR_WRPRTERR)
#define FLASH_WAIT_TIMEOUT  1000000UL   /* ~80 ms at 72 MHz (> 40 ms max erase) */

#define I2C_CR1_PE          (1UL << 0)
#define I2C_CR1_START       (1UL << 8)
#define I2C_CR1_STOP        (1UL << 9)
#define I2C_CR1_SWRST       (1UL << 15)

#define I2C_SR1_SB          (1UL << 0)
#define I2C_SR1_ADDR        (1UL << 1)
#define I2C_SR1_BTF         (1UL << 2)
#define I2C_SR1_TXE         (1UL << 7)
#define I2C_SR1_BERR        (1UL << 8)
#define I2C_SR1_ARLO        (1UL << 9)
#define I2C_SR1_AF          (1UL << 10)
#define I2C_SR1_OVR         (1UL << 11)
#define I2C_SR1_BUS_ERR     (I2C_SR1_BERR | I2C_SR1_ARLO)
#define I2C_SR1_ERR_MASK    (I2C_SR1_BERR | I2C_SR1_ARLO | I2C_SR1_AF | I2C_SR1_OVR)
#define I2C_SR2_BUSY        (1UL << 1)

#define ADC_SR_EOC          (1UL << 1)
#define USART_SR_TXE        (1UL << 7)
#define IWDG_SR_UPDATE_MASK ((1UL << 0) | (1UL << 1)) /* PVU | RVU */

#ifdef HW_MOCK_REGS
RCC_TypeDef     g_mock_rcc;
FLASH_TypeDef   g_mock_flash;
AFIO_TypeDef    g_mock_afio;
GPIO_TypeDef    g_mock_gpioa;
GPIO_TypeDef    g_mock_gpiob;
GPIO_TypeDef    g_mock_gpioc;
ADC_TypeDef     g_mock_adc1;
I2C_TypeDef     g_mock_i2c1;
USART_TypeDef   g_mock_usart1;
IWDG_TypeDef    g_mock_iwdg;
SysTick_TypeDef g_mock_systick;
uint8_t         g_mock_flash_mem[HW_FLASH_PAGE_SIZE];

typedef void (*hw_mock_poll_cb_t)(volatile uint32_t *reg, uint32_t mask, uint32_t iter);
typedef void (*hw_mock_gpio_cb_t)(void);
extern hw_mock_poll_cb_t g_mock_poll_cb;
extern hw_mock_gpio_cb_t g_mock_gpio_cb;
extern uint32_t          g_mock_i2c_recover_calls;
extern uint32_t          g_mock_i2c_scl_pulses;
extern uint32_t          g_mock_i2c_stop_seen;

static uint8_t s_mock_in_recover = 0U;
static uint8_t s_mock_scl_prev = 1U;
static uint8_t s_mock_sda_prev = 1U;

#define HW_NOP() do { } while (0)
#define FLASH_READ_PTR(addr)  ((const volatile uint8_t *)&g_mock_flash_mem[(addr) - HW_FLASH_CONFIG_ADDR])
#define FLASH_WRITE_PTR(addr) ((volatile uint16_t *)&g_mock_flash_mem[(addr) - HW_FLASH_CONFIG_ADDR])
#define MOCK_POLL(reg, mask, iter) do { \
    if (g_mock_poll_cb != 0) { g_mock_poll_cb((reg), (mask), (iter)); } \
} while (0)
#define MOCK_GPIO_EVENT(port, set_mask, clr_mask) do { \
    if ((port) == GPIOB) { \
        uint32_t sm = (set_mask), cm = (clr_mask); \
        GPIOB->ODR = (GPIOB->ODR | sm) & ~cm; \
        if (s_mock_in_recover) { \
            uint8_t scl = (uint8_t)((GPIOB->ODR >> PIN_I2C_SCL_BIT) & 1U); \
            uint8_t sda = (uint8_t)((GPIOB->ODR >> PIN_I2C_SDA_BIT) & 1U); \
            if (s_mock_scl_prev == 0U && scl == 1U && sda == 1U) { \
                g_mock_i2c_scl_pulses++; \
            } \
            if (scl == 1U && s_mock_sda_prev == 0U && sda == 1U) { \
                g_mock_i2c_stop_seen++; \
            } \
            s_mock_scl_prev = scl; \
            s_mock_sda_prev = sda; \
            if (g_mock_gpio_cb != 0) { g_mock_gpio_cb(); } \
        } \
    } \
} while (0)
#else
#define HW_NOP() __asm volatile("nop")
#define FLASH_READ_PTR(addr)  ((const volatile uint8_t *)(addr))
#define FLASH_WRITE_PTR(addr) ((volatile uint16_t *)(addr))
#define MOCK_POLL(reg, mask, iter) do { (void)(reg); (void)(mask); (void)(iter); } while (0)
#define MOCK_GPIO_EVENT(port, set_mask, clr_mask) do { (void)(port); (void)(set_mask); (void)(clr_mask); } while (0)
#endif

/* Wait until (*reg & mask) != 0 without timeout-- wraparound (FW-001). */
static int wait_reg_bits_set(volatile uint32_t *reg, uint32_t mask, uint32_t timeout)
{
    uint32_t iter = 0UL;
    for (;;) {
        MOCK_POLL(reg, mask, iter);
        if ((*reg & mask) != 0UL) {
            return 0;
        }
        if (timeout == 0UL) {
            return -1;
        }
        timeout--;
        iter++;
    }
}

/* Wait until (*reg & mask) == 0 without timeout-- wraparound (FW-001). */
static int wait_reg_bits_clear(volatile uint32_t *reg, uint32_t mask, uint32_t timeout)
{
    uint32_t iter = 0UL;
    for (;;) {
        MOCK_POLL(reg, mask, iter);
        if ((*reg & mask) == 0UL) {
            return 0;
        }
        if (timeout == 0UL) {
            return -1;
        }
        timeout--;
        iter++;
    }
}

static void delay_us_approx(uint32_t us)
{
#ifdef HW_MOCK_REGS
    (void)us;
#else
    uint32_t loops = ((g_sysclk_hz / 1000000UL) * us) / 4UL;
    if (loops < 4UL) {
        loops = 4UL;
    }
    while (loops > 0UL) {
        HW_NOP();
        loops--;
    }
#endif
}

static void clock_fallback_hsi(void)
{
    /* Restore HSI 8 MHz, /1 prescalers, 0 Flash wait states (FW-009). */
    RCC->CFGR = 0UL;
    FLASH->ACR = (1UL << 4) | 0x0UL;
    RCC->CR &= ~(RCC_CR_PLLON | RCC_CR_HSEON | RCC_CR_CSSON);
    g_sysclk_hz = 8000000UL;
    g_apb1_hz   = 8000000UL;
    g_apb2_hz   = 8000000UL;
}

/* SysTick ISR (1 kHz) */
void SysTick_Handler(void)
{
    g_ms_ticks++;
}

/* NMI ISR: recover cleanly if Clock Security System (HSE failure) fired (FW-016). */
void NMI_Handler(void)
{
    if ((RCC->CIR & RCC_CIR_CSSF) != 0UL) {
        RCC->CIR = RCC_CIR_CSSC;
        g_css_tripped = 1U;
        clock_fallback_hsi();
        SysTick->LOAD = (g_sysclk_hz / 1000UL) - 1UL;
        SysTick->VAL  = 0UL;
        return;
    }
    for (;;) {
        HW_NOP();
    }
}

static void gpio_config_pin(GPIO_TypeDef *port, uint8_t pin, uint8_t cnf_mode)
{
    if (pin < 8U) {
        uint32_t shift = (uint32_t)pin * 4U;
        port->CRL = (port->CRL & ~(0xFUL << shift)) | ((uint32_t)cnf_mode << shift);
    } else {
        uint32_t shift = (uint32_t)(pin - 8U) * 4U;
        port->CRH = (port->CRH & ~(0xFUL << shift)) | ((uint32_t)cnf_mode << shift);
    }
}

static void clock_init_72mhz(void)
{
    /* Enable HSE (8 MHz crystal on PD0/PD1) */
    RCC->CR |= RCC_CR_HSEON;
    if (wait_reg_bits_set(&RCC->CR, RCC_CR_HSERDY, 100000UL) == 0) {
        /* Flash prefetch enable + 2 wait states for 48..72 MHz */
        FLASH->ACR = (1UL << 4) | 0x02UL;

        /* HCLK=SYSCLK/1 (72M), PCLK2=HCLK/1 (72M), PCLK1=HCLK/2 (36M),
         * ADCCLK=PCLK2/6 (12M <= 14M), PLLSRC=HSE, PLLMUL=x9 */
        RCC->CFGR &= ~((0xFUL << 4) | (0x7UL << 8) | (0x7UL << 11) |
                       (0x3UL << 14) | (0x3UL << 16) | (0xFUL << 18));
        RCC->CFGR |= (0x0UL << 4)   /* HPRE /1 */
                   | (0x4UL << 8)   /* PPRE1 /2 */
                   | (0x0UL << 11)  /* PPRE2 /1 */
                   | (0x2UL << 14)  /* ADCPRE /6 */
                   | (0x1UL << 16)  /* PLLSRC HSE */
                   | (0x7UL << 18); /* PLLMUL x9 */

        RCC->CR |= RCC_CR_PLLON;
        if (wait_reg_bits_set(&RCC->CR, RCC_CR_PLLRDY, 100000UL) == 0) {
            RCC->CFGR = (RCC->CFGR & ~0x3UL) | 0x2UL; /* SW = PLL */
            if (wait_reg_bits_set(&RCC->CFGR, 0x8UL, 100000UL) == 0 &&
                (RCC->CFGR & 0xCUL) == 0x8UL) {
                RCC->CR |= RCC_CR_CSSON; /* Enable Clock Security System (FW-016) */
                g_sysclk_hz = 72000000UL;
                g_apb1_hz   = 36000000UL;
                g_apb2_hz   = 72000000UL;
                return;
            }
        }
    }

    /* Safe fallback on any HSE/PLL/SWS timeout: clean HSI 8 MHz state (FW-009) */
    clock_fallback_hsi();
}

static void systick_init(void)
{
    SysTick->LOAD = (g_sysclk_hz / 1000UL) - 1UL;
    SysTick->VAL  = 0UL;
    SysTick->CTRL = 0x07UL; /* CLKSOURCE=HCLK, TICKINT=1, ENABLE=1 */
}

static void gpio_init(void)
{
    /* Enable AFIO, GPIOA, GPIOB, GPIOC clocks + dummy read (RM0008, FW-016) */
    RCC->APB2ENR |= (1UL << 0) | (1UL << 2) | (1UL << 3) | (1UL << 4);
    (void)RCC->APB2ENR;

    /* Safe default output levels BEFORE configuring pins as outputs */
    GPIOA->BRR  = (1UL << PIN_PUMP_CTRL_BIT);   /* PA1 low  = pump OFF */
    GPIOA->BSRR = (1UL << PIN_UART_RX_BIT);     /* PA10 pull-up idle high (FW-015) */
    GPIOB->BRR  = (1UL << PIN_BUZZER_CTRL_BIT); /* PB0 low  = buzzer OFF */
    GPIOB->BSRR = (1UL << PIN_LED_DRY_BIT)      /* PB1 high = LED_DRY OFF */
                | (1UL << PIN_LED_AUTO_BIT)     /* PB10 high = LED_AUTO OFF */
                | (1UL << PIN_KEY_SET_BIT)      /* Pull-up bias */
                | (1UL << PIN_KEY_UP_BIT)
                | (1UL << PIN_KEY_DOWN_BIT)
                | (1UL << PIN_KEY_MANUAL_BIT)
                | (1UL << PIN_I2C_SCL_BIT)      /* Open-drain released high */
                | (1UL << PIN_I2C_SDA_BIT);
    GPIOC->BSRR = (1UL << PIN_LED_RUN_BIT);     /* PC13 high = LED_RUN OFF */

    /* Analog input: PA0 (SOIL_ADC / ADC1_IN0) */
    gpio_config_pin(GPIOA, PIN_SOIL_ADC_BIT, 0x0U);

    /* Push-pull outputs 2 MHz: PA1, PB0, PB1, PB10, PC13 */
    gpio_config_pin(GPIOA, PIN_PUMP_CTRL_BIT,   0x2U);
    gpio_config_pin(GPIOB, PIN_BUZZER_CTRL_BIT, 0x2U);
    gpio_config_pin(GPIOB, PIN_LED_DRY_BIT,     0x2U);
    gpio_config_pin(GPIOB, PIN_LED_AUTO_BIT,    0x2U);
    gpio_config_pin(GPIOC, PIN_LED_RUN_BIT,     0x2U);

    /* Keys PB12..PB15: input with internal pull-up complementing external 10k */
    gpio_config_pin(GPIOB, PIN_KEY_SET_BIT,    0x8U);
    gpio_config_pin(GPIOB, PIN_KEY_UP_BIT,     0x8U);
    gpio_config_pin(GPIOB, PIN_KEY_DOWN_BIT,   0x8U);
    gpio_config_pin(GPIOB, PIN_KEY_MANUAL_BIT, 0x8U);

    /* USART1: PA9 AF push-pull 50 MHz, PA10 input pull-up (FW-015) */
    gpio_config_pin(GPIOA, PIN_UART_TX_BIT, 0xBU);
    gpio_config_pin(GPIOA, PIN_UART_RX_BIT, 0x8U);

    /* I2C1: PB6/PB7 AF open-drain 50 MHz */
    gpio_config_pin(GPIOB, PIN_I2C_SCL_BIT, 0xFU);
    gpio_config_pin(GPIOB, PIN_I2C_SDA_BIT, 0xFU);
}

static void adc1_init(void)
{
    uint32_t i;

    g_adc_cal_err = 0U;
    RCC->APB2ENR |= (1UL << 9); /* ADC1EN */
    (void)RCC->APB2ENR;         /* RM0008 clock-enable sync read (FW-016) */

    ADC1->CR1 = 0UL;
    ADC1->CR2 = (0x7UL << 17) | (1UL << 20); /* EXTSEL=SWSTART, EXTTRIG=1 */
    ADC1->SMPR2 = 0x7UL; /* Ch0: 239.5 cycles (high immunity w/ 1k/100nF RC) */
    ADC1->SQR1 = 0UL;    /* 1 conversion */
    ADC1->SQR3 = 0UL;    /* SQ1 = Ch0 (PA0) */

    ADC1->CR2 |= (1UL << 0); /* ADON wake */
    for (i = 0UL; i < 1000UL; ++i) {
        HW_NOP();
    }

    /* Reset & run hardware calibration, flagging timeout (FW-001, FW-016) */
    ADC1->CR2 |= (1UL << 3); /* RSTCAL */
    if (wait_reg_bits_clear(&ADC1->CR2, (1UL << 3), 50000UL) != 0) {
        g_adc_cal_err = 1U;
        return;
    }
    ADC1->CR2 |= (1UL << 2); /* CAL */
    if (wait_reg_bits_clear(&ADC1->CR2, (1UL << 2), 50000UL) != 0) {
        g_adc_cal_err = 1U;
    }
}

static void i2c1_init(void)
{
    uint32_t apb1_mhz = g_apb1_hz / 1000000UL;
    uint32_t ccr_val;

    if (apb1_mhz < 2UL) {
        apb1_mhz = 2UL;
    }

    RCC->APB1ENR |= (1UL << 21); /* I2C1EN */
    (void)RCC->APB1ENR;          /* RM0008 clock-enable sync read (FW-016) */
    RCC->APB1RSTR |= (1UL << 21);
    RCC->APB1RSTR &= ~(1UL << 21);

    I2C1->CR1 = I2C_CR1_SWRST;
    I2C1->CR1 = 0UL;
    I2C1->CR2 = apb1_mhz & 0x3FUL;

#ifdef I2C_FAST_MODE_400KHZ
    /* Fast mode 400 kHz opt-in (use only with Rp <= 2.2k or C_bus <= 75 pF).
     * Ceiling division prevents >400 kHz overclock under 8 MHz HSI fallback (FW-009):
     *   36 MHz -> CCR=30 (400.0 kHz), TRISE=11
     *    8 MHz -> CCR=7  (381.0 kHz), TRISE=3 */
    ccr_val = (g_apb1_hz + (3UL * 400000UL) - 1UL) / (3UL * 400000UL);
    if (ccr_val < 1UL) {
        ccr_val = 1UL;
    }
    I2C1->CCR = (1UL << 15) | (ccr_val & 0x0FFFUL);
    I2C1->TRISE = ((apb1_mhz * 3UL) / 10UL) + 1UL; /* max t_r = 300 ns */
#else
    /* Standard mode 100 kHz default (FW-010):
     * With 4.7 kOhm pull-ups, t_r <= 1000 ns holds up to C_bus = 251 pF.
     * Full 8-page SSD1306 refresh = 8 x (5 + 130) B x 90 us ≈ 97 ms (< 200 ms / 5 Hz).
     * Ceiling division guarantees SCL <= 100 kHz on every clock (FW-009):
     *   36 MHz -> CCR=180 (100.0 kHz), TRISE=37
     *    8 MHz -> CCR=40  (100.0 kHz), TRISE=9 */
    ccr_val = (g_apb1_hz + (2UL * 100000UL) - 1UL) / (2UL * 100000UL);
    if (ccr_val < 4UL) {
        ccr_val = 4UL;
    }
    I2C1->CCR = ccr_val & 0x0FFFUL;
    I2C1->TRISE = apb1_mhz + 1UL; /* max t_r = 1000 ns */
#endif

    I2C1->CR1 |= I2C_CR1_PE;
}

static void usart1_init(void)
{
    RCC->APB2ENR |= (1UL << 14); /* USART1EN */
    (void)RCC->APB2ENR;          /* RM0008 clock-enable sync read (FW-016) */
    USART1->CR1 = 0UL;
    USART1->CR2 = 0UL;
    USART1->CR3 = 0UL;
    /* 72 MHz / 115200 = 625 (0x271) -> 0.00% error; 8 MHz -> 69 (+0.64%) */
    USART1->BRR = (g_apb2_hz + 57600UL) / 115200UL;
    /* TX-only until RX command parser exists (avoids FE/NE/ORE latches, FW-015) */
    USART1->CR1 = (1UL << 13) | (1UL << 3); /* UE | TE */
}

void hw_iwdg_init(void)
{
    /* Start LSI & watchdog, unlock PR/RLR, wait PVU/RVU clear, reload (FW-014).
     * LSI ~40 kHz (30..60 kHz): /64, RLR=1250 -> 1.334 s min / 2.002 s nom. */
    IWDG->KR = 0xCCCCUL;
    IWDG->KR = 0x5555UL;
    IWDG->PR = 4UL;
    IWDG->RLR = 1250UL;
    (void)wait_reg_bits_clear(&IWDG->SR, IWDG_SR_UPDATE_MASK, 100000UL);
    IWDG->KR = 0xAAAAUL;
}

void hw_iwdg_feed(void)
{
    IWDG->KR = 0xAAAAUL;
}

void hw_init(void)
{
    clock_init_72mhz();
    systick_init();
    gpio_init();
    adc1_init();
    /* If a slave holds SDA low across MCU reset, run 9-pulse recovery first (FW-003). */
    delay_us_approx(10U);
    if ((GPIOB->IDR & (1UL << PIN_I2C_SDA_BIT)) == 0UL) {
        hw_i2c_recover();
    } else {
        i2c1_init();
    }
    usart1_init();
    hw_iwdg_init();
}

uint32_t hw_millis(void)
{
    return g_ms_ticks;
}

void hw_delay_ms(uint32_t ms)
{
    uint32_t start = hw_millis();
    while ((hw_millis() - start) < ms) {
        hw_iwdg_feed();
    }
}

uint8_t hw_clock_css_tripped(void)
{
    return g_css_tripped;
}

void hw_set_pump(uint8_t on)
{
    if (on) {
        GPIOA->BSRR = (1UL << PIN_PUMP_CTRL_BIT);
    } else {
        GPIOA->BRR = (1UL << PIN_PUMP_CTRL_BIT);
    }
}

void hw_set_buzzer(uint8_t on)
{
    if (on) {
        GPIOB->BSRR = (1UL << PIN_BUZZER_CTRL_BIT);
    } else {
        GPIOB->BRR = (1UL << PIN_BUZZER_CTRL_BIT);
    }
}

void hw_set_led_dry(uint8_t on)
{
    /* Active-low */
    if (on) {
        GPIOB->BRR = (1UL << PIN_LED_DRY_BIT);
    } else {
        GPIOB->BSRR = (1UL << PIN_LED_DRY_BIT);
    }
}

void hw_set_led_auto(uint8_t on)
{
    /* Active-low */
    if (on) {
        GPIOB->BRR = (1UL << PIN_LED_AUTO_BIT);
    } else {
        GPIOB->BSRR = (1UL << PIN_LED_AUTO_BIT);
    }
}

void hw_set_led_run(uint8_t on)
{
    /* Active-low */
    if (on) {
        GPIOC->BRR = (1UL << PIN_LED_RUN_BIT);
    } else {
        GPIOC->BSRR = (1UL << PIN_LED_RUN_BIT);
    }
}

void hw_toggle_led_run(void)
{
    /* Atomic BSRR/BRR instead of ODR ^= RMW (FW-016) */
    if ((GPIOC->ODR & (1UL << PIN_LED_RUN_BIT)) != 0UL) {
        GPIOC->BRR = (1UL << PIN_LED_RUN_BIT);
    } else {
        GPIOC->BSRR = (1UL << PIN_LED_RUN_BIT);
    }
}

uint8_t hw_read_keys_raw(void)
{
    uint32_t idr = GPIOB->IDR;
    uint8_t mask = 0U;
    /* Active-low keys -> bit=1 means pressed */
    if ((idr & (1UL << PIN_KEY_SET_BIT)) == 0UL) {
        mask |= HW_KEY_MASK_SET;
    }
    if ((idr & (1UL << PIN_KEY_UP_BIT)) == 0UL) {
        mask |= HW_KEY_MASK_UP;
    }
    if ((idr & (1UL << PIN_KEY_DOWN_BIT)) == 0UL) {
        mask |= HW_KEY_MASK_DOWN;
    }
    if ((idr & (1UL << PIN_KEY_MANUAL_BIT)) == 0UL) {
        mask |= HW_KEY_MASK_MANUAL;
    }
    return mask;
}

uint8_t hw_adc_cal_failed(void)
{
    return g_adc_cal_err;
}

uint8_t hw_adc_last_timeout(void)
{
    return g_adc_timeout_flag;
}

uint16_t hw_adc_read_soil(void)
{
    /* Clear EOC with rc_w0 direct write, start conversion, wait safely (FW-001). */
    ADC1->SR = (uint32_t)(~ADC_SR_EOC);
    ADC1->CR2 |= (1UL << 22); /* SWSTART */
    if (wait_reg_bits_set(&ADC1->SR, ADC_SR_EOC, 50000UL) != 0) {
        g_adc_timeout_flag = 1U;
        return 4095U; /* Fail-safe open-circuit sentinel */
    }
    g_adc_timeout_flag = 0U;
    return (uint16_t)(ADC1->DR & 0x0FFFUL);
}

/* True 9-SCL-pulse + manual STOP I2C1 bus recovery (FW-003). */
void hw_i2c_recover(void)
{
    uint8_t pulse;
    const uint32_t scl = (1UL << PIN_I2C_SCL_BIT);
    const uint32_t sda = (1UL << PIN_I2C_SDA_BIT);

#ifdef HW_MOCK_REGS
    g_mock_i2c_recover_calls++;
    s_mock_in_recover = 1U;
    s_mock_scl_prev = 1U;
    s_mock_sda_prev = (uint8_t)((GPIOB->IDR >> PIN_I2C_SDA_BIT) & 1U);
#endif

    /* Disable I2C1 peripheral before taking pins as GPIO */
    I2C1->CR1 &= ~I2C_CR1_PE;

    /* Release both open-drain lines high before switching mode */
    GPIOB->BSRR = scl | sda;
#ifdef HW_MOCK_REGS
    GPIOB->ODR |= (scl | sda);
    s_mock_scl_prev = 1U;
    s_mock_sda_prev = 1U;
#endif
    gpio_config_pin(GPIOB, PIN_I2C_SCL_BIT, 0x6U); /* GP open-drain 2 MHz */
    gpio_config_pin(GPIOB, PIN_I2C_SDA_BIT, 0x6U);
    delay_us_approx(5U);

    /* Clock up to 9 SCL pulses until slave releases SDA high */
    for (pulse = 0U; pulse < 9U; ++pulse) {
        if ((GPIOB->IDR & sda) != 0UL) {
            break;
        }
        GPIOB->BRR = scl;
        MOCK_GPIO_EVENT(GPIOB, 0UL, scl);
        delay_us_approx(5U);

        GPIOB->BSRR = scl;
        MOCK_GPIO_EVENT(GPIOB, scl, 0UL);
        delay_us_approx(5U);
    }

    /* Issue manual STOP condition: SCL low -> SDA low -> SCL high -> SDA high */
    GPIOB->BRR = scl;
    MOCK_GPIO_EVENT(GPIOB, 0UL, scl);
    delay_us_approx(5U);

    GPIOB->BRR = sda;
    MOCK_GPIO_EVENT(GPIOB, 0UL, sda);
    delay_us_approx(5U);

    GPIOB->BSRR = scl;
    MOCK_GPIO_EVENT(GPIOB, scl, 0UL);
    delay_us_approx(5U);

    GPIOB->BSRR = sda;
    MOCK_GPIO_EVENT(GPIOB, sda, 0UL);
    delay_us_approx(5U);

    /* Restore PB6/PB7 to AF open-drain 50 MHz and re-init I2C1 */
    gpio_config_pin(GPIOB, PIN_I2C_SCL_BIT, 0xFU);
    gpio_config_pin(GPIOB, PIN_I2C_SDA_BIT, 0xFU);

#ifdef HW_MOCK_REGS
    s_mock_in_recover = 0U;
#endif
    i2c1_init();
}

static void i2c_handle_error(uint32_t sr1)
{
    uint32_t errs = sr1 & I2C_SR1_ERR_MASK;
    if (errs != 0UL) {
        /* RM0008: SR1 error bits are rc_w0 (direct write 0 clears; 1 ignored) */
        I2C1->SR1 = ~errs;
    }
    I2C1->CR1 |= I2C_CR1_STOP;
    if ((errs & I2C_SR1_BUS_ERR) != 0UL) {
        hw_i2c_recover();
    }
}

int hw_i2c_write(uint8_t addr7, const uint8_t *data, uint16_t len)
{
    uint16_t i;
    uint32_t sr1;

    if (data == 0 || len == 0U) {
        return -1;
    }

    /* Wait until bus is not busy */
    if (wait_reg_bits_clear(&I2C1->SR2, I2C_SR2_BUSY, 20000UL) != 0) {
        hw_i2c_recover();
        return -1;
    }

    /* Generate START */
    I2C1->CR1 |= I2C_CR1_START;
    if (wait_reg_bits_set(&I2C1->SR1, I2C_SR1_SB | I2C_SR1_BUS_ERR, 20000UL) != 0) {
        hw_i2c_recover();
        return -1;
    }
    sr1 = I2C1->SR1;
    if ((sr1 & I2C_SR1_BUS_ERR) != 0UL || (sr1 & I2C_SR1_SB) == 0UL) {
        i2c_handle_error(sr1);
        return -1;
    }

    /* Send 7-bit address + write bit (0) */
    I2C1->DR = (uint32_t)((uint32_t)addr7 << 1);
    if (wait_reg_bits_set(&I2C1->SR1, I2C_SR1_ADDR | I2C_SR1_ERR_MASK, 20000UL) != 0) {
        I2C1->CR1 |= I2C_CR1_STOP;
        hw_i2c_recover();
        return -1;
    }
    sr1 = I2C1->SR1;
    if ((sr1 & I2C_SR1_ERR_MASK) != 0UL || (sr1 & I2C_SR1_ADDR) == 0UL) {
        i2c_handle_error(sr1);
        return -1;
    }
    (void)I2C1->SR1;
    (void)I2C1->SR2;

    for (i = 0U; i < len; ++i) {
        if (wait_reg_bits_set(&I2C1->SR1, I2C_SR1_TXE | I2C_SR1_ERR_MASK, 20000UL) != 0) {
            I2C1->CR1 |= I2C_CR1_STOP;
            hw_i2c_recover();
            return -1;
        }
        sr1 = I2C1->SR1;
        if ((sr1 & I2C_SR1_ERR_MASK) != 0UL) {
            i2c_handle_error(sr1);
            return -1;
        }
        I2C1->DR = data[i];
    }

    /* Wait BTF or any error (catches final-byte NACK immediately, FW-011) */
    if (wait_reg_bits_set(&I2C1->SR1, I2C_SR1_BTF | I2C_SR1_ERR_MASK, 20000UL) != 0) {
        I2C1->CR1 |= I2C_CR1_STOP;
        hw_i2c_recover();
        return -1;
    }
    sr1 = I2C1->SR1;
    if ((sr1 & I2C_SR1_ERR_MASK) != 0UL) {
        i2c_handle_error(sr1);
        return -1;
    }

    I2C1->CR1 |= I2C_CR1_STOP;
    return 0;
}

void hw_uart_putc(char c)
{
    /* Do NOT write DR if TXE wait times out (FW-001, FW-015) */
    if (wait_reg_bits_set(&USART1->SR, USART_SR_TXE, 50000UL) != 0) {
        return;
    }
    USART1->DR = (uint8_t)c;
}

void hw_uart_puts(const char *s)
{
    if (s == 0) {
        return;
    }
    while (*s != '\0') {
        hw_uart_putc(*s++);
    }
}

void hw_uart_write_u32(uint32_t v)
{
    char buf[12];
    uint8_t n = 0U;
    do {
        buf[n++] = (char)('0' + (v % 10UL));
        v /= 10UL;
    } while (v != 0UL && n < sizeof(buf));
    while (n > 0U) {
        hw_uart_putc(buf[--n]);
    }
}

void hw_uart_write_i32(int32_t v)
{
    if (v < 0) {
        hw_uart_putc('-');
        hw_uart_write_u32((uint32_t)(-(v + 1)) + 1UL);
    } else {
        hw_uart_write_u32((uint32_t)v);
    }
}

static void flash_unlock(void)
{
    if ((FLASH->CR & (1UL << 7)) != 0UL) {
        FLASH->KEYR = 0x45670123UL;
        FLASH->KEYR = 0xCDEF89ABUL;
    }
}

static void flash_lock(void)
{
    FLASH->CR |= (1UL << 7);
}

static int flash_wait_busy(void)
{
    return wait_reg_bits_clear(&FLASH->SR, FLASH_SR_BSY, FLASH_WAIT_TIMEOUT);
}

static int flash_check_and_clear_status(void)
{
    uint32_t sr = FLASH->SR;
    int err = ((sr & FLASH_SR_ERR_MASK) != 0UL) ? -1 : 0;
    FLASH->SR = FLASH_SR_ERR_MASK | FLASH_SR_EOP;
    return err;
}

int hw_flash_read(uint32_t addr, void *dst, uint16_t len)
{
    uint8_t *d = (uint8_t *)dst;
    const volatile uint8_t *s;
    uint16_t i;

    if (dst == 0 || addr < HW_FLASH_CONFIG_ADDR || len > HW_FLASH_PAGE_SIZE ||
        (addr - HW_FLASH_CONFIG_ADDR) > (uint32_t)(HW_FLASH_PAGE_SIZE - len)) {
        return -1;
    }
    s = FLASH_READ_PTR(addr);
    for (i = 0U; i < len; ++i) {
        d[i] = s[i];
    }
    return 0;
}

int hw_flash_erase_page(uint32_t page_addr)
{
    int rc;
    /* Guard: ONLY allow erasing reserved config Page 63 */
    if (page_addr != HW_FLASH_CONFIG_ADDR) {
        return -1;
    }
    /* No cpsid i: SysTick_Handler only touches SRAM (g_ms_ticks), never FLASH regs (FW-005). */
    flash_unlock();
    FLASH->SR = FLASH_SR_ERR_MASK | FLASH_SR_EOP;
    rc = flash_wait_busy();
    if (rc == 0) {
        FLASH->CR |= (1UL << 1);  /* PER */
        FLASH->AR = page_addr;
        FLASH->CR |= (1UL << 6);  /* STRT */
        rc = flash_wait_busy();
        FLASH->CR &= ~(1UL << 1); /* Clear PER */
        if (flash_check_and_clear_status() != 0) {
            rc = -1;
        }
    }
    flash_lock();
    return rc;
}

int hw_flash_write_halfwords(uint32_t addr, const void *src, uint16_t len)
{
    const uint16_t *s = (const uint16_t *)src;
    volatile uint16_t *d;
    uint16_t words = (uint16_t)(len / 2U);
    uint16_t i;
    int rc = 0;

    if (src == 0 || (len & 1U) != 0U || (addr & 1U) != 0U ||
        addr < HW_FLASH_CONFIG_ADDR || len > HW_FLASH_PAGE_SIZE ||
        (addr - HW_FLASH_CONFIG_ADDR) > (uint32_t)(HW_FLASH_PAGE_SIZE - len)) {
        return -1;
    }

    d = FLASH_WRITE_PTR(addr);
    flash_unlock();
    FLASH->SR = FLASH_SR_ERR_MASK | FLASH_SR_EOP;
    if (flash_wait_busy() != 0) {
        rc = -1;
    } else {
        FLASH->CR |= (1UL << 0); /* PG */
        for (i = 0U; i < words; ++i) {
            d[i] = s[i];
            if (flash_wait_busy() != 0) {
                rc = -1;
                break;
            }
            if (flash_check_and_clear_status() != 0) {
                rc = -1;
                break;
            }
            if (d[i] != s[i]) {
                rc = -1;
                break;
            }
        }
        FLASH->CR &= ~(1UL << 0); /* Clear PG */
    }
    flash_lock();
    return rc;
}

#ifdef HW_MOCK_REGS
void hw_mock_reset(void)
{
    uint32_t i;
    uint8_t *p;
    p = (uint8_t *)&g_mock_rcc;     for (i = 0; i < sizeof(g_mock_rcc); ++i) p[i] = 0U;
    p = (uint8_t *)&g_mock_flash;   for (i = 0; i < sizeof(g_mock_flash); ++i) p[i] = 0U;
    p = (uint8_t *)&g_mock_afio;    for (i = 0; i < sizeof(g_mock_afio); ++i) p[i] = 0U;
    p = (uint8_t *)&g_mock_gpioa;   for (i = 0; i < sizeof(g_mock_gpioa); ++i) p[i] = 0U;
    p = (uint8_t *)&g_mock_gpiob;   for (i = 0; i < sizeof(g_mock_gpiob); ++i) p[i] = 0U;
    p = (uint8_t *)&g_mock_gpioc;   for (i = 0; i < sizeof(g_mock_gpioc); ++i) p[i] = 0U;
    p = (uint8_t *)&g_mock_adc1;    for (i = 0; i < sizeof(g_mock_adc1); ++i) p[i] = 0U;
    p = (uint8_t *)&g_mock_i2c1;    for (i = 0; i < sizeof(g_mock_i2c1); ++i) p[i] = 0U;
    p = (uint8_t *)&g_mock_usart1;  for (i = 0; i < sizeof(g_mock_usart1); ++i) p[i] = 0U;
    p = (uint8_t *)&g_mock_iwdg;    for (i = 0; i < sizeof(g_mock_iwdg); ++i) p[i] = 0U;
    p = (uint8_t *)&g_mock_systick; for (i = 0; i < sizeof(g_mock_systick); ++i) p[i] = 0U;
    for (i = 0; i < sizeof(g_mock_flash_mem); ++i) g_mock_flash_mem[i] = 0xFFU;
    g_sysclk_hz = 8000000UL;
    g_apb1_hz   = 8000000UL;
    g_apb2_hz   = 8000000UL;
    g_ms_ticks  = 0UL;
    g_css_tripped = 0U;
    g_adc_cal_err = 0U;
    g_adc_timeout_flag = 0U;
    g_mock_flash.CR = (1UL << 7); /* Locked at reset */
}

void hw_mock_clock_init_72mhz(void) { clock_init_72mhz(); }
void hw_mock_adc1_init(void)        { adc1_init(); }
void hw_mock_i2c1_init(void)        { i2c1_init(); }
void hw_mock_gpio_init(void)        { gpio_init(); }
void hw_mock_usart1_init(void)      { usart1_init(); }
int  hw_mock_flash_wait_busy(void)  { return flash_wait_busy(); }
#endif
