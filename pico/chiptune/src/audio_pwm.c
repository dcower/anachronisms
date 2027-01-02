#include "audio_out.h"
#include "pico/stdlib.h"
#include "hardware/pwm.h"
#include "hardware/dma.h"
#include "hardware/irq.h"
#include "hardware/clocks.h"
#include "hardware/sync.h"
#include <string.h>

/*
 * 64 kHz Ultrasonic Noise-Shaped Stereo/Mono PWM Audio Driver
 * Dynamically adapts wrap to clk_sys:
 *   - At 256.0 MHz: wrap = 3999 (12-bit 64 kHz carrier), pacer = 7999 (32.000 kHz exact)
 *   - At 128.0 MHz: wrap = 1999 (11-bit 64 kHz carrier), pacer = 3999 (32.000 kHz exact)
 */

static uint32_t s_dma_buf[2][CHQ2_AUDIO_BUF_FRAMES];
static int16_t  s_pcm_tmp[CHQ2_AUDIO_BUF_FRAMES * 2u];
static volatile uint32_t s_buf_needed_mask = 0u;

static int      s_dma_ch[2] = { -1, -1 };
static uint     s_audio_slice = 0u;
static uint     s_pacer_slice = 0u;
static uint32_t s_pwm_wrap    = 3999u;

static int32_t s_err_l = 0;
#if CHQ2_AUDIO_BACKEND != CHQ2_AUDIO_PWM_MONO
static int32_t s_err_r = 0;
#endif

static void __isr __not_in_flash_func(dma_irq_handler)(void) {
    uint32_t ints = dma_hw->ints0;
    if (ints & (1u << s_dma_ch[0])) {
        dma_hw->ints0 = (1u << s_dma_ch[0]);
        dma_channel_set_read_addr(s_dma_ch[0], s_dma_buf[0], false);
        s_buf_needed_mask |= 1u;
    }
    if (ints & (1u << s_dma_ch[1])) {
        dma_hw->ints0 = (1u << s_dma_ch[1]);
        dma_channel_set_read_addr(s_dma_ch[1], s_dma_buf[1], false);
        s_buf_needed_mask |= 2u;
    }
    __sev();
}

static inline uint16_t quantize_pwm_shaped(int16_t sample, int32_t *err_state) {
    int32_t u16 = (int32_t)sample + 32768;
    int32_t scaled = u16 * (int32_t)s_pwm_wrap + *err_state;
    int32_t q = scaled >> 16;
    if (q < 0) q = 0;
    if (q > (int32_t)s_pwm_wrap) q = (int32_t)s_pwm_wrap;
    *err_state = scaled - (q << 16);
    return (uint16_t)q;
}

static void __not_in_flash_func(convert_pcm_to_pwm)(const int16_t *pcm_lr, uint32_t *dst_cc, size_t n_frames) {
    for (size_t i = 0; i < n_frames; i++) {
        int16_t l = pcm_lr[2u * i];
        int16_t r = pcm_lr[2u * i + 1u];
#if CHQ2_AUDIO_BACKEND == CHQ2_AUDIO_PWM_MONO
        int32_t mono = ((int32_t)l + (int32_t)r) >> 1;
        mono = (mono * 3) >> 1;
        if (mono > 32767) mono = 32767;
        if (mono < -32768) mono = -32768;
        uint16_t ql = quantize_pwm_shaped((int16_t)mono, &s_err_l);
        uint16_t qr = ql;
#else
        uint16_t ql = quantize_pwm_shaped(l, &s_err_l);
        uint16_t qr = quantize_pwm_shaped(r, &s_err_r);
#endif
        dst_cc[i] = ((uint32_t)qr << 16) | (uint32_t)ql;
    }
}

const char *audio_out_backend_name(void) {
#if CHQ2_AUDIO_BACKEND == CHQ2_AUDIO_PWM_MONO
    return "PWM Mono 64kHz/12-bit (Grove D18 GP18)";
#else
    return "PWM Stereo 64kHz/12-bit (GP18=L, GP19=R / Grove D18)";
#endif
}

void audio_out_init(void) {
    uint32_t sys_hz = clock_get_hz(clk_sys);
    s_pwm_wrap = (sys_hz / 64000u) - 1u;
    uint32_t pacer_wrap = (sys_hz / 32000u) - 1u;

    gpio_set_function(CHQ2_PWM_L_PIN, GPIO_FUNC_PWM);
    gpio_set_function(CHQ2_PWM_R_PIN, GPIO_FUNC_PWM);
    gpio_set_drive_strength(CHQ2_PWM_L_PIN, GPIO_DRIVE_STRENGTH_12MA);
    gpio_set_drive_strength(CHQ2_PWM_R_PIN, GPIO_DRIVE_STRENGTH_12MA);

    s_audio_slice = pwm_gpio_to_slice_num(CHQ2_PWM_L_PIN);
    s_pacer_slice = (s_audio_slice == 7u) ? 6u : 7u;

    uint16_t half = (uint16_t)(s_pwm_wrap >> 1);
    uint32_t mid = ((uint32_t)half << 16) | (uint32_t)half;
    for (int b = 0; b < 2; b++) {
        for (size_t i = 0; i < CHQ2_AUDIO_BUF_FRAMES; i++) s_dma_buf[b][i] = mid;
    }

    pwm_config acfg = pwm_get_default_config();
    pwm_config_set_clkdiv_int(&acfg, 1u);
    pwm_config_set_wrap(&acfg, (uint16_t)s_pwm_wrap);
    pwm_init(s_audio_slice, &acfg, false);
    pwm_hw->slice[s_audio_slice].cc = mid;
    pwm_set_enabled(s_audio_slice, true);

    pwm_config pcfg = pwm_get_default_config();
    pwm_config_set_clkdiv_int(&pcfg, 1u);
    pwm_config_set_wrap(&pcfg, (uint16_t)pacer_wrap);
    pwm_init(s_pacer_slice, &pcfg, false);

    s_dma_ch[0] = dma_claim_unused_channel(true);
    s_dma_ch[1] = dma_claim_unused_channel(true);

    for (int i = 0; i < 2; i++) {
        dma_channel_config c = dma_channel_get_default_config(s_dma_ch[i]);
        channel_config_set_transfer_data_size(&c, DMA_SIZE_32);
        channel_config_set_read_increment(&c, true);
        channel_config_set_write_increment(&c, false);
        channel_config_set_dreq(&c, pwm_get_dreq(s_pacer_slice));
        channel_config_set_chain_to(&c, s_dma_ch[i ^ 1]);
        dma_channel_configure(
            s_dma_ch[i],
            &c,
            &pwm_hw->slice[s_audio_slice].cc,
            s_dma_buf[i],
            CHQ2_AUDIO_BUF_FRAMES,
            false
        );
    }

    dma_channel_set_irq0_enabled(s_dma_ch[0], true);
    dma_channel_set_irq0_enabled(s_dma_ch[1], true);
    irq_set_exclusive_handler(DMA_IRQ_0, dma_irq_handler);
    irq_set_enabled(DMA_IRQ_0, true);
}

void __not_in_flash_func(audio_out_run_loop)(AudioRenderFn render_fn, void *user_ctx) {
    for (int b = 0; b < 2; b++) {
        render_fn(s_pcm_tmp, CHQ2_AUDIO_BUF_FRAMES, user_ctx);
        convert_pcm_to_pwm(s_pcm_tmp, s_dma_buf[b], CHQ2_AUDIO_BUF_FRAMES);
    }

    s_buf_needed_mask = 0u;
    dma_channel_start(s_dma_ch[0]);
    pwm_set_enabled(s_pacer_slice, true);

    while (1) {
        uint32_t saved = save_and_disable_interrupts();
        uint32_t mask = s_buf_needed_mask;
        s_buf_needed_mask = 0u;
        restore_interrupts(saved);
        if (!mask) {
            __wfe();
            continue;
        }
        if (mask & 1u) {
            render_fn(s_pcm_tmp, CHQ2_AUDIO_BUF_FRAMES, user_ctx);
            convert_pcm_to_pwm(s_pcm_tmp, s_dma_buf[0], CHQ2_AUDIO_BUF_FRAMES);
        }
        if (mask & 2u) {
            render_fn(s_pcm_tmp, CHQ2_AUDIO_BUF_FRAMES, user_ctx);
            convert_pcm_to_pwm(s_pcm_tmp, s_dma_buf[1], CHQ2_AUDIO_BUF_FRAMES);
        }
    }
}
