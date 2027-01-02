#ifndef PICO_CONFIG_H
#define PICO_CONFIG_H

/* ============================================================================
 * Raspberry Pi Pico (RP2040 / RP2350) SMUS v2 Hardware Pinout Configuration
 * ============================================================================
 * Defaults are aligned with the Seeed Studio Grove Shield for Pi Pico so
 * Grove modules plug in solder-free with zero conflicts across PWM and I2S.
 */

/* Audio backend selection (override via CMake -DSMMS_AUDIO_BACKEND=...) */
#define SMUS_AUDIO_PWM_STEREO  0   /* GP18=Left, GP19=Right (Grove D18 works as mono/L too!) */
#define SMUS_AUDIO_PWM_MONO    1   /* GP18=Mono (L+R)/2 (ideal for Grove Passive Buzzer / Speaker on D18) */
#define SMUS_AUDIO_I2S         2   /* PIO 16-bit stereo I2S (PCM5102A / MAX98357A / Pimoroni Audio Pack) */

#ifndef SMUS_AUDIO_BACKEND
#define SMUS_AUDIO_BACKEND SMUS_AUDIO_PWM_STEREO
#endif

/* System clock: 128.0 MHz gives exact 64 kHz PWM (2x 32 kHz) and exact 32.000 kHz I2S */
#define SMUS_SYS_CLOCK_KHZ     128000u

/* Audio DMA half-buffer size: 128 stereo frames = 4.0 ms = 1 exact 250 Hz sequencer tick */
#define SMUS_AUDIO_BUF_FRAMES  128u

/* --- PWM Audio Pins (Grove Shield D18 = GP18/GP19, PWM Slice 1 Ch A & B) --- */
#ifndef SMUS_PWM_L_PIN
#define SMUS_PWM_L_PIN         18u
#endif
#ifndef SMUS_PWM_R_PIN
#define SMUS_PWM_R_PIN         19u
#endif

/* --- I2S Audio Pins (3-wire Philips I2S: DIN, BCK, LRCK = BCK + 1) --- */
/* Note: For Pimoroni Pico Audio Pack, set DATA=9, CLOCK_BASE=10 */
#ifndef SMUS_I2S_DATA_PIN
#define SMUS_I2S_DATA_PIN      2u
#endif
#ifndef SMUS_I2S_CLOCK_BASE
#define SMUS_I2S_CLOCK_BASE    3u  /* BCK = GP3, LRCK/WS = GP4 */
#endif

/* --- Grove Controls (Seeed Studio Grove Shield for Pi Pico) --- */
#ifndef SMUS_BTN_STYLE_PIN
#define SMUS_BTN_STYLE_PIN     16u /* Grove D16: Short=Next Style, Double=Reseed, Long=Echo */
#endif
#ifndef SMUS_BTN_TEMP_PIN
#define SMUS_BTN_TEMP_PIN      20u /* Grove D20: Short=Next Temp, Long=Pause/Resume */
#endif
#ifndef SMUS_ROTARY_PIN
#define SMUS_ROTARY_PIN        26u /* Grove A0 (ADC0): Sampling Temp / Style / Volume */
#endif

/* --- Grove I2C Displays (Auto-probed on BOTH I2C0 GP8/9 and I2C1 GP6/7) --- */
#define SMUS_I2C0_SDA_PIN      8u
#define SMUS_I2C0_SCL_PIN      9u
#define SMUS_I2C1_SDA_PIN      6u
#define SMUS_I2C1_SCL_PIN      7u

#endif /* PICO_CONFIG_H */
