#ifndef PICO_CONFIG_H
#define PICO_CONFIG_H

/* Audio backend selection */
#define CHQ2_AUDIO_PWM_STEREO  0   /* GP18=L, GP19=R (Grove D18 works as mono/L too!) */
#define CHQ2_AUDIO_PWM_MONO    1   /* GP18=(L+R)/2 +3dB (Grove Passive Buzzer / Speaker on D18) */
#define CHQ2_AUDIO_I2S         2   /* PIO 16-bit stereo I2S (PCM5102A / MAX98357A) */

#ifndef CHQ2_AUDIO_BACKEND
#define CHQ2_AUDIO_BACKEND CHQ2_AUDIO_PWM_STEREO
#endif

/* 256.0 MHz @ 1.20V gives ~1.0 s/bar CHQ2-S Transformer inference,
   exact 64.000 kHz 12-bit PWM (2x 32 kHz), and exact 125.000 I2S clkdiv!
   QSPI Flash runs at 256 / 2 = 128 MHz (within W25Q16JV 133 MHz spec). */
#ifndef CHQ2_SYS_CLOCK_KHZ
#define CHQ2_SYS_CLOCK_KHZ     256000u
#endif

/* Audio DMA half-buffer size: 128 stereo frames = 4.0 ms */
#define CHQ2_AUDIO_BUF_FRAMES  128u

/* --- PWM Audio Pins (Grove Shield D18 = GP18/GP19, PWM Slice 1) --- */
#ifndef CHQ2_PWM_L_PIN
#define CHQ2_PWM_L_PIN         18u
#endif
#ifndef CHQ2_PWM_R_PIN
#define CHQ2_PWM_R_PIN         19u
#endif

/* --- I2S Audio Pins (3-wire Philips I2S: DIN, BCK, LRCK = BCK + 1) --- */
#ifndef CHQ2_I2S_DATA_PIN
#define CHQ2_I2S_DATA_PIN      2u
#endif
#ifndef CHQ2_I2S_CLOCK_BASE
#define CHQ2_I2S_CLOCK_BASE    3u  /* BCK = GP3, LRCK = GP4 */
#endif

/* --- Grove Controls (Seeed Studio Grove Shield for Pi Pico) --- */
#ifndef CHQ2_BTN_STYLE_PIN
#define CHQ2_BTN_STYLE_PIN     16u /* Grove D16: Short=New Song/Next Style, Double=Reseed, Long=Echo */
#endif
#ifndef CHQ2_BTN_TEMP_PIN
#define CHQ2_BTN_TEMP_PIN      20u /* Grove D20: Short=Next Temp, Long=Pause/Resume */
#endif
#ifndef CHQ2_ROTARY_PIN
#define CHQ2_ROTARY_PIN        26u /* Grove A0 (ADC0): Temp / BPM / Volume */
#endif

/* --- Grove I2C Displays (Auto-probed on BOTH I2C0 GP8/9 and I2C1 GP6/7) --- */
#define CHQ2_I2C0_SDA_PIN      8u
#define CHQ2_I2C0_SCL_PIN      9u
#define CHQ2_I2C1_SDA_PIN      6u
#define CHQ2_I2C1_SCL_PIN      7u

#endif /* PICO_CONFIG_H */
