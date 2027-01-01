#include "stm32f103_hw.h"

/* Clock globals (updated on init) */
uint32_t g_sysclk_hz = 8000000UL;
uint32_t g_apb1_hz   = 8000000UL;
uint32_t g_apb2_hz   = 8000000UL;

static volatile uint32_t g_ms_ticks = 0UL;

/* SysTick ISR (1 kHz) */
void SysTick_Handler(void)
{
    g_ms_ticks++;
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
    uint32_t timeout;

    /* Enable HSE (8 MHz crystal on PD0/PD1) */
    RCC->CR |= (1UL << 16); /* HSEON */
    timeout = 100000UL;
    while (((RCC->CR & (1UL << 17)) == 0UL) && (timeout-- > 0UL)) {
    }

    if ((RCC->CR & (1UL << 17)) != 0UL) {
        /* Flash prefetch enable + 2 wait states for 72 MHz */
        FLASH->ACR = (1UL << 4) | 0x02UL;

        /* HCLK=SYSCLK/1 (72M), PCLK2=HCLK/1 (72M), PCLK1=HCLK/2 (36M),
         * ADCCLK=PCLK2/6 (12M), PLLSRC=HSE, PLLMUL=x9 */
        RCC->CFGR &= ~((0xFUL << 4) | (0x7UL << 8) | (0x7UL << 11) |
                       (0x3UL << 14) | (0x3UL << 16) | (0xFUL << 18));
        RCC->CFGR |= (0x0UL << 4)   /* HPRE /1 */
                   | (0x4UL << 8)   /* PPRE1 /2 */
                   | (0x0UL << 11)  /* PPRE2 /1 */
                   | (0x2UL << 14)  /* ADCPRE /6 */
                   | (0x1UL << 16)  /* PLLSRC HSE */
                   | (0x7UL << 18); /* PLLMUL x9 */

        RCC->CR |= (1UL << 24); /* PLLON */
        timeout = 100000UL;
        while (((RCC->CR & (1UL << 25)) == 0UL) && (timeout-- > 0UL)) {
        }
        if ((RCC->CR & (1UL << 25)) != 0UL) {
            RCC->CFGR = (RCC->CFGR & ~0x3UL) | 0x2UL; /* SW = PLL */
            timeout = 100000UL;
            while (((RCC->CFGR & 0xCUL) != 0x8UL) && (timeout-- > 0UL)) {
            }
            g_sysclk_hz = 72000000UL;
            g_apb1_hz   = 36000000UL;
            g_apb2_hz   = 72000000UL;
            return;
        }
    }

    /* Safe fallback if HSE fails: stay on 8 MHz HSI */
    g_sysclk_hz = 8000000UL;
    g_apb1_hz   = 8000000UL;
    g_apb2_hz   = 8000000UL;
}

static void systick_init(void)
{
    SysTick->LOAD = (g_sysclk_hz / 1000UL) - 1UL;
    SysTick->VAL  = 0UL;
    SysTick->CTRL = 0x07UL; /* CLKSOURCE=HCLK, TICKINT=1, ENABLE=1 */
}

static void gpio_init(void)
{
    /* Enable AFIO, GPIOA, GPIOB, GPIOC clocks */
    RCC->APB2ENR |= (1UL << 0) | (1UL << 2) | (1UL << 3) | (1UL << 4);

    /* Safe default output levels BEFORE configuring pins as outputs */
    GPIOA->BRR  = (1UL << PIN_PUMP_CTRL_BIT);   /* PA1 low  = pump OFF */
    GPIOB->BRR  = (1UL << PIN_BUZZER_CTRL_BIT); /* PB0 low  = buzzer OFF */
    GPIOB->BSRR = (1UL << PIN_LED_DRY_BIT)      /* PB1 high = LED_DRY OFF */
                | (1UL << PIN_LED_AUTO_BIT)     /* PB10 high = LED_AUTO OFF */
                | (1UL << PIN_KEY_SET_BIT)      /* Pull-up bias */
                | (1UL << PIN_KEY_UP_BIT)
                | (1UL << PIN_KEY_DOWN_BIT)
                | (1UL << PIN_KEY_MANUAL_BIT);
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

    /* USART1: PA9 AF push-pull 50 MHz, PA10 floating input */
    gpio_config_pin(GPIOA, PIN_UART_TX_BIT, 0xBU);
    gpio_config_pin(GPIOA, PIN_UART_RX_BIT, 0x4U);

    /* I2C1: PB6/PB7 AF open-drain 50 MHz */
    gpio_config_pin(GPIOB, PIN_I2C_SCL_BIT, 0xFU);
    gpio_config_pin(GPIOB, PIN_I2C_SDA_BIT, 0xFU);
}

static void adc1_init(void)
{
    uint32_t timeout;

    RCC->APB2ENR |= (1UL << 9); /* ADC1EN */
    ADC1->CR1 = 0UL;
    ADC1->CR2 = (0x7UL << 17) | (1UL << 20); /* EXTSEL=SWSTART, EXTTRIG=1 */
    ADC1->SMPR2 = 0x7UL; /* Ch0: 239.5 cycles (high immunity w/ 1k/100nF RC) */
    ADC1->SQR1 = 0UL;    /* 1 conversion */
    ADC1->SQR3 = 0UL;    /* SQ1 = Ch0 (PA0) */

    ADC1->CR2 |= (1UL << 0); /* ADON wake */
    for (timeout = 0UL; timeout < 1000UL; ++timeout) {
        __asm volatile("nop");
    }

    /* Reset & run hardware calibration */
    ADC1->CR2 |= (1UL << 3); /* RSTCAL */
    timeout = 50000UL;
    while (((ADC1->CR2 & (1UL << 3)) != 0UL) && (timeout-- > 0UL)) {
    }
    ADC1->CR2 |= (1UL << 2); /* CAL */
    timeout = 50000UL;
    while (((ADC1->CR2 & (1UL << 2)) != 0UL) && (timeout-- > 0UL)) {
    }
}

static void i2c1_init(void)
{
    uint32_t apb1_mhz = g_apb1_hz / 1000000UL;
    uint32_t ccr_val;

    RCC->APB1ENR |= (1UL << 21); /* I2C1EN */
    RCC->APB1RSTR |= (1UL << 21);
    RCC->APB1RSTR &= ~(1UL << 21);

    I2C1->CR1 = (1UL << 15); /* SWRST */
    I2C1->CR1 = 0UL;
    I2C1->CR2 = apb1_mhz & 0x3FUL;

    /* Fast mode 400 kHz: DUTY=0 -> T_total = 3 * CCR * T_pclk1 */
    ccr_val = g_apb1_hz / (3UL * 400000UL);
    if (ccr_val < 1UL) {
        ccr_val = 1UL;
    }
    I2C1->CCR = (1UL << 15) | (ccr_val & 0x0FFFUL);
    /* Max rise time in Fast mode = 300 ns */
    I2C1->TRISE = ((apb1_mhz * 3UL) / 10UL) + 1UL;
    I2C1->CR1 |= (1UL << 0); /* PE */
}

static void usart1_init(void)
{
    RCC->APB2ENR |= (1UL << 14); /* USART1EN */
    USART1->CR1 = 0UL;
    USART1->CR2 = 0UL;
    USART1->CR3 = 0UL;
    /* 72 MHz / 115200 = 625 (0x271) -> 0.00% error */
    USART1->BRR = (g_apb2_hz + 57600UL) / 115200UL;
    USART1->CR1 = (1UL << 13) | (1UL << 3) | (1UL << 2); /* UE | TE | RE */
}

void hw_iwdg_init(void)
{
    /* LSI ~40 kHz, /64 -> 625 Hz; reload 1250 -> ~2.0 s timeout */
    IWDG->KR = 0x5555UL;
    IWDG->PR = 4UL;
    IWDG->RLR = 1250UL;
    IWDG->KR = 0xAAAAUL;
    IWDG->KR = 0xCCCCUL;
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
    i2c1_init();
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
    GPIOC->ODR ^= (1UL << PIN_LED_RUN_BIT);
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

uint16_t hw_adc_read_soil(void)
{
    uint32_t timeout = 50000UL;
    ADC1->SR &= ~(1UL << 1);  /* Clear EOC */
    ADC1->CR2 |= (1UL << 22); /* SWSTART */
    while (((ADC1->SR & (1UL << 1)) == 0UL) && (timeout-- > 0UL)) {
    }
    if (timeout == 0UL) {
        return 4095U;
    }
    return (uint16_t)(ADC1->DR & 0x0FFFUL);
}

void hw_i2c_recover(void)
{
    i2c1_init();
}

int hw_i2c_write(uint8_t addr7, const uint8_t *data, uint16_t len)
{
    uint32_t timeout;
    uint16_t i;

    if (data == 0 || len == 0U) {
        return -1;
    }

    /* Wait until bus not busy */
    timeout = 20000UL;
    while (((I2C1->SR2 & (1UL << 1)) != 0UL) && (timeout-- > 0UL)) {
    }
    if (timeout == 0UL) {
        hw_i2c_recover();
        return -1;
    }

    /* Generate START */
    I2C1->CR1 |= (1UL << 8);
    timeout = 20000UL;
    while (((I2C1->SR1 & (1UL << 0)) == 0UL) && (timeout-- > 0UL)) {
    }
    if (timeout == 0UL) {
        hw_i2c_recover();
        return -1;
    }

    /* Send 7-bit address + write bit (0) */
    I2C1->DR = (uint32_t)((uint32_t)addr7 << 1);
    timeout = 20000UL;
    while (((I2C1->SR1 & ((1UL << 1) | (1UL << 10))) == 0UL) && (timeout-- > 0UL)) {
    }
    if (timeout == 0UL || ((I2C1->SR1 & (1UL << 10)) != 0UL)) {
        I2C1->SR1 &= ~(1UL << 10);
        I2C1->CR1 |= (1UL << 9); /* STOP */
        return -1;
    }
    (void)I2C1->SR1;
    (void)I2C1->SR2;

    for (i = 0U; i < len; ++i) {
        timeout = 20000UL;
        while (((I2C1->SR1 & ((1UL << 7) | (1UL << 10))) == 0UL) && (timeout-- > 0UL)) {
        }
        if (timeout == 0UL || ((I2C1->SR1 & (1UL << 10)) != 0UL)) {
            I2C1->SR1 &= ~(1UL << 10);
            I2C1->CR1 |= (1UL << 9);
            return -1;
        }
        I2C1->DR = data[i];
    }

    /* Wait BTF */
    timeout = 20000UL;
    while (((I2C1->SR1 & (1UL << 2)) == 0UL) && (timeout-- > 0UL)) {
    }
    I2C1->CR1 |= (1UL << 9); /* STOP */
    return (timeout == 0UL) ? -1 : 0;
}

void hw_uart_putc(char c)
{
    uint32_t timeout = 50000UL;
    while (((USART1->SR & (1UL << 7)) == 0UL) && (timeout-- > 0UL)) {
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
    uint32_t timeout = 100000UL;
    while (((FLASH->SR & (1UL << 0)) != 0UL) && (timeout-- > 0UL)) {
    }
    return (timeout > 0UL) ? 0 : -1;
}

int hw_flash_read(uint32_t addr, void *dst, uint16_t len)
{
    uint8_t *d = (uint8_t *)dst;
    const volatile uint8_t *s = (const volatile uint8_t *)addr;
    uint16_t i;

    if (dst == 0 || addr < HW_FLASH_CONFIG_ADDR ||
        (addr + len) > (HW_FLASH_CONFIG_ADDR + HW_FLASH_PAGE_SIZE)) {
        return -1;
    }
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
    __asm volatile("cpsid i");
    flash_unlock();
    FLASH->SR = (1UL << 2) | (1UL << 4) | (1UL << 5); /* Clear flags */
    rc = flash_wait_busy();
    if (rc == 0) {
        FLASH->CR |= (1UL << 1);  /* PER */
        FLASH->AR = page_addr;
        FLASH->CR |= (1UL << 6);  /* STRT */
        rc = flash_wait_busy();
        FLASH->CR &= ~(1UL << 1); /* Clear PER */
    }
    flash_lock();
    __asm volatile("cpsie i");
    return rc;
}

int hw_flash_write_halfwords(uint32_t addr, const void *src, uint16_t len)
{
    const uint16_t *s = (const uint16_t *)src;
    volatile uint16_t *d = (volatile uint16_t *)addr;
    uint16_t words = (uint16_t)(len / 2U);
    uint16_t i;
    int rc = 0;

    if (src == 0 || (len & 1U) != 0U || (addr & 1U) != 0U ||
        addr < HW_FLASH_CONFIG_ADDR ||
        (addr + len) > (HW_FLASH_CONFIG_ADDR + HW_FLASH_PAGE_SIZE)) {
        return -1;
    }

    __asm volatile("cpsid i");
    flash_unlock();
    FLASH->SR = (1UL << 2) | (1UL << 4) | (1UL << 5);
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
            if (d[i] != s[i]) {
                rc = -1;
                break;
            }
        }
        FLASH->CR &= ~(1UL << 0); /* Clear PG */
    }
    flash_lock();
    __asm volatile("cpsie i");
    return rc;
}
