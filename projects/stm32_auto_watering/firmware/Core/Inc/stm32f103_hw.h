#ifndef STM32F103_HW_H
#define STM32F103_HW_H

#include <stdint.h>

/* ============================================================================
 * Minimal CMSIS-style register definitions for STM32F103C8T6 (LQFP-48)
 * Clock tree: 8 MHz HSE (PD0/PD1) -> PLL x9 = 72 MHz SYSCLK
 *   AHB  = 72 MHz
 *   APB2 = 72 MHz (GPIOA/B/C, AFIO, ADC1, USART1)
 *   APB1 = 36 MHz (I2C1)
 *   ADCCLK = 72 MHz / 6 = 12 MHz
 * Flash: 64 KB (0x08000000 - 0x0800FFFF), Page 63 reserved for config
 * ============================================================================ */

#define __IO volatile

/* Peripheral base addresses */
#define PERIPH_BASE           0x40000000UL
#define APB1PERIPH_BASE       PERIPH_BASE
#define APB2PERIPH_BASE       (PERIPH_BASE + 0x00010000UL)
#define AHBPERIPH_BASE        (PERIPH_BASE + 0x00020000UL)

#define I2C1_BASE             (APB1PERIPH_BASE + 0x00005400UL)
#define IWDG_BASE             (APB1PERIPH_BASE + 0x00003000UL)

#define AFIO_BASE             (APB2PERIPH_BASE + 0x00000000UL)
#define GPIOA_BASE            (APB2PERIPH_BASE + 0x00000800UL)
#define GPIOB_BASE            (APB2PERIPH_BASE + 0x00000C00UL)
#define GPIOC_BASE            (APB2PERIPH_BASE + 0x00001000UL)
#define ADC1_BASE             (APB2PERIPH_BASE + 0x00002400UL)
#define USART1_BASE           (APB2PERIPH_BASE + 0x00003800UL)

#define RCC_BASE              (AHBPERIPH_BASE + 0x00001000UL)
#define FLASH_BASE_REG        (AHBPERIPH_BASE + 0x00002000UL)

/* Core peripheral base addresses */
#define SCS_BASE              0xE000E000UL
#define SYSTICK_BASE          (SCS_BASE + 0x0010UL)

typedef struct {
    __IO uint32_t CR;
    __IO uint32_t CFGR;
    __IO uint32_t CIR;
    __IO uint32_t APB2RSTR;
    __IO uint32_t APB1RSTR;
    __IO uint32_t AHBENR;
    __IO uint32_t APB2ENR;
    __IO uint32_t APB1ENR;
    __IO uint32_t BDCR;
    __IO uint32_t CSR;
} RCC_TypeDef;

typedef struct {
    __IO uint32_t ACR;
    __IO uint32_t KEYR;
    __IO uint32_t OPTKEYR;
    __IO uint32_t SR;
    __IO uint32_t CR;
    __IO uint32_t AR;
    __IO uint32_t RESERVED;
    __IO uint32_t OBR;
    __IO uint32_t WRPR;
} FLASH_TypeDef;

typedef struct {
    __IO uint32_t CRL;
    __IO uint32_t CRH;
    __IO uint32_t IDR;
    __IO uint32_t ODR;
    __IO uint32_t BSRR;
    __IO uint32_t BRR;
    __IO uint32_t LCKR;
} GPIO_TypeDef;

typedef struct {
    __IO uint32_t EVCR;
    __IO uint32_t MAPR;
    __IO uint32_t EXTICR[4];
    uint32_t RESERVED0;
    __IO uint32_t MAPR2;
} AFIO_TypeDef;

typedef struct {
    __IO uint32_t SR;
    __IO uint32_t CR1;
    __IO uint32_t CR2;
    __IO uint32_t SMPR1;
    __IO uint32_t SMPR2;
    __IO uint32_t JOFR1;
    __IO uint32_t JOFR2;
    __IO uint32_t JOFR3;
    __IO uint32_t JOFR4;
    __IO uint32_t HTR;
    __IO uint32_t LTR;
    __IO uint32_t SQR1;
    __IO uint32_t SQR2;
    __IO uint32_t SQR3;
    __IO uint32_t JSQR;
    __IO uint32_t JDR1;
    __IO uint32_t JDR2;
    __IO uint32_t JDR3;
    __IO uint32_t JDR4;
    __IO uint32_t DR;
} ADC_TypeDef;

typedef struct {
    __IO uint32_t CR1;
    __IO uint32_t CR2;
    __IO uint32_t OAR1;
    __IO uint32_t OAR2;
    __IO uint32_t DR;
    __IO uint32_t SR1;
    __IO uint32_t SR2;
    __IO uint32_t CCR;
    __IO uint32_t TRISE;
} I2C_TypeDef;

typedef struct {
    __IO uint32_t SR;
    __IO uint32_t DR;
    __IO uint32_t BRR;
    __IO uint32_t CR1;
    __IO uint32_t CR2;
    __IO uint32_t CR3;
    __IO uint32_t GTPR;
} USART_TypeDef;

typedef struct {
    __IO uint32_t KR;
    __IO uint32_t PR;
    __IO uint32_t RLR;
    __IO uint32_t SR;
} IWDG_TypeDef;

typedef struct {
    __IO uint32_t CTRL;
    __IO uint32_t LOAD;
    __IO uint32_t VAL;
    __IO uint32_t CALIB;
} SysTick_TypeDef;

#ifdef HW_MOCK_REGS
extern RCC_TypeDef     g_mock_rcc;
extern FLASH_TypeDef   g_mock_flash;
extern AFIO_TypeDef    g_mock_afio;
extern GPIO_TypeDef    g_mock_gpioa;
extern GPIO_TypeDef    g_mock_gpiob;
extern GPIO_TypeDef    g_mock_gpioc;
extern ADC_TypeDef     g_mock_adc1;
extern I2C_TypeDef     g_mock_i2c1;
extern USART_TypeDef   g_mock_usart1;
extern IWDG_TypeDef    g_mock_iwdg;
extern SysTick_TypeDef g_mock_systick;
extern uint8_t         g_mock_flash_mem[1024];

#define RCC       (&g_mock_rcc)
#define FLASH     (&g_mock_flash)
#define AFIO      (&g_mock_afio)
#define GPIOA     (&g_mock_gpioa)
#define GPIOB     (&g_mock_gpiob)
#define GPIOC     (&g_mock_gpioc)
#define ADC1      (&g_mock_adc1)
#define I2C1      (&g_mock_i2c1)
#define USART1    (&g_mock_usart1)
#define IWDG      (&g_mock_iwdg)
#define SysTick   (&g_mock_systick)
#else
#define RCC       ((RCC_TypeDef *)RCC_BASE)
#define FLASH     ((FLASH_TypeDef *)FLASH_BASE_REG)
#define AFIO      ((AFIO_TypeDef *)AFIO_BASE)
#define GPIOA     ((GPIO_TypeDef *)GPIOA_BASE)
#define GPIOB     ((GPIO_TypeDef *)GPIOB_BASE)
#define GPIOC     ((GPIO_TypeDef *)GPIOC_BASE)
#define ADC1      ((ADC_TypeDef *)ADC1_BASE)
#define I2C1      ((I2C_TypeDef *)I2C1_BASE)
#define USART1    ((USART_TypeDef *)USART1_BASE)
#define IWDG      ((IWDG_TypeDef *)IWDG_BASE)
#define SysTick   ((SysTick_TypeDef *)SYSTICK_BASE)
#endif

/* ============================================================================
 * Unified Hardware Pinout Contract (STM32F103C8T6 LQFP-48)
 * Matches PCB schematic/netlist 1-to-1
 * ============================================================================ */
#define PIN_LED_RUN_PORT      GPIOC
#define PIN_LED_RUN_BIT       13U   /* PC13, Pin 2, active-low green heartbeat */

#define PIN_SOIL_ADC_PORT     GPIOA
#define PIN_SOIL_ADC_BIT      0U    /* PA0, Pin 10, ADC1_IN0 */

#define PIN_PUMP_CTRL_PORT    GPIOA
#define PIN_PUMP_CTRL_BIT     1U    /* PA1, Pin 11, active-high -> Q1 AO3400A */

#define PIN_BUZZER_CTRL_PORT  GPIOB
#define PIN_BUZZER_CTRL_BIT   0U    /* PB0, Pin 18, active-high -> Q2 AO3400A */

#define PIN_LED_DRY_PORT      GPIOB
#define PIN_LED_DRY_BIT       1U    /* PB1, Pin 19, active-low red warning LED */

#define PIN_LED_AUTO_PORT     GPIOB
#define PIN_LED_AUTO_BIT      10U   /* PB10, Pin 21, active-low auto LED */

#define PIN_KEY_SET_PORT      GPIOB
#define PIN_KEY_SET_BIT       12U   /* PB12, Pin 25, active-low */

#define PIN_KEY_UP_PORT       GPIOB
#define PIN_KEY_UP_BIT        13U   /* PB13, Pin 26, active-low */

#define PIN_KEY_DOWN_PORT     GPIOB
#define PIN_KEY_DOWN_BIT      14U   /* PB14, Pin 27, active-low */

#define PIN_KEY_MANUAL_PORT   GPIOB
#define PIN_KEY_MANUAL_BIT    15U   /* PB15, Pin 28, active-low */

#define PIN_UART_TX_PORT      GPIOA
#define PIN_UART_TX_BIT       9U    /* PA9, Pin 30, USART1_TX */
#define PIN_UART_RX_PORT      GPIOA
#define PIN_UART_RX_BIT       10U   /* PA10, Pin 31, USART1_RX */

#define PIN_I2C_SCL_PORT      GPIOB
#define PIN_I2C_SCL_BIT       6U    /* PB6, Pin 42, I2C1_SCL (100 kHz default) */
#define PIN_I2C_SDA_PORT      GPIOB
#define PIN_I2C_SDA_BIT       7U    /* PB7, Pin 43, I2C1_SDA (100 kHz default) */

/* Flash config page (Page 63, top 1 KB of 64 KB Flash) */
#define HW_FLASH_PAGE_SIZE        1024U
#define HW_FLASH_CONFIG_ADDR      0x0800FC00UL

/* Key bitmask for hw_read_keys_raw() (bit=1 means pressed) */
#define HW_KEY_MASK_SET           (1U << 0)
#define HW_KEY_MASK_UP            (1U << 1)
#define HW_KEY_MASK_DOWN          (1U << 2)
#define HW_KEY_MASK_MANUAL        (1U << 3)

/* Clock state */
extern uint32_t g_sysclk_hz;
extern uint32_t g_apb1_hz;
extern uint32_t g_apb2_hz;

/* Initialization & tick API */
void hw_init(void);
uint32_t hw_millis(void);
void hw_delay_ms(uint32_t ms);
uint8_t hw_clock_css_tripped(void);

/* Digital outputs */
void hw_set_pump(uint8_t on);
void hw_set_buzzer(uint8_t on);
void hw_set_led_dry(uint8_t on);
void hw_set_led_auto(uint8_t on);
void hw_set_led_run(uint8_t on);
void hw_toggle_led_run(void);

/* Inputs */
uint8_t hw_read_keys_raw(void);
uint16_t hw_adc_read_soil(void);
uint8_t hw_adc_cal_failed(void);
uint8_t hw_adc_last_timeout(void);

/* I2C1 (100 kHz Standard Mode default for 4.7k pull-up margin;
 * define I2C_FAST_MODE_400KHZ for 400 kHz Fm when C_bus <= 75 pF or Rp=2.2k) */
int hw_i2c_write(uint8_t addr7, const uint8_t *data, uint16_t len);
void hw_i2c_recover(void);

/* USART1 (115200 8N1, TX-only; PA10 pulled up) */
void hw_uart_putc(char c);
void hw_uart_puts(const char *s);
void hw_uart_write_u32(uint32_t v);
void hw_uart_write_i32(int32_t v);

/* Watchdog */
void hw_iwdg_init(void);
void hw_iwdg_feed(void);

/* Flash Page 63 persistence */
int hw_flash_read(uint32_t addr, void *dst, uint16_t len);
int hw_flash_erase_page(uint32_t page_addr);
int hw_flash_write_halfwords(uint32_t addr, const void *src, uint16_t len);

#ifdef HW_MOCK_REGS
void hw_mock_reset(void);
void hw_mock_clock_init_72mhz(void);
void hw_mock_adc1_init(void);
void hw_mock_i2c1_init(void);
void hw_mock_gpio_init(void);
void hw_mock_usart1_init(void);
int  hw_mock_flash_wait_busy(void);
#endif

#endif /* STM32F103_HW_H */
