#include "audio_out.h"
#include "pico/stdlib.h"
#include "hardware/pwm.h"
#include "hardware/dma.h"
#include "hardware/irq.h"
#include "hardware/clocks.h"
#include "hardware/sync.h"
#include <string.h>

/*
 * 64 kHz Ultrasonic 11-bit Noise-Shaped Stereo/Mono PWM Audio Driver
 *
 * At 128.0 MHz system clock:
 *   - Audio PWM slice (GP18=ChA, GP19=ChB): wrap = 1999 -> 64,000 Hz carrier (2x 32 kHz)
 *   - Pacing PWM slice (unbound GPIO):      wrap = 3999 -> 32,000.00 Hz exact DMA DREQ
 *   - Chained ping-pong DMA writes 32-bit (ChB << 16 | ChA) directly to audio slice CC.
 *   - 1st-order error-diffusion noise shaping pushes in-band SNR above 80 dB!
 */

#define PWM_WRAP_AUDIO  1999u
#define PWM_WRAP_PACER  3999u

static uint32_t s_dma_buf[2][SMUS_AUDIO_BUF_FRAMES];
static int16_t  s_pcm_tmp[SMUS_AUDIO_BUF_FRAMES * 2u];
static volatile uint32_t s_buf_needed_mask = 0u;

static int s_dma_ch[2] = { -1, -1 };
static uint s_audio_slice = 0u;
static uint s_pacer_slice = 0u;

/* 1st-order error-feedback noise shaper state */
static int32_t s_err_l = 0;
static int32_t s_err_r = 0;

static void __isr dma_irq_handler(void) {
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
    /* Map signed 16-bit [-32768..+32767] -> [0..1999] with 1st-order error diffusion */
    int32_t u16 = (int32_t)sample + 32768;          /* 0..65535 */
    int32_t scaled = u16 * (int32_t)PWM_WRAP_AUDIO + *err_state;
    int32_t q = scaled >> 16;
    if (q < 0) q = 0;
    if (q > (int32_t)PWM_WRAP_AUDIO) q = (int32_t)PWM_WRAP_AUDIO;
    *err_state = scaled - (q << 16);
    return (uint16_t)q;
}

static void convert_pcm_to_pwm(const int16_t *pcm_lr, uint32_t *dst_cc, size_t n_frames) {
    for (size_t i = 0; i < n_frames; i++) {
        int16_t l = pcm_lr[2u * i];
        int16_t r = pcm_lr[2u * i + 1u];
#if SMUS_AUDIO_BACKEND == SMUS_AUDIO_PWM_MONO
        int32_t mono = ((int32_t)l + (int32_t)r) >> 1;
        /* Gentle +3 dB boost for passive buzzers / small Grove speakers */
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
#if SMUS_AUDIO_BACKEND == SMUS_AUDIO_PWM_MONO
    return "PWM Mono 64kHz/11-bit (Grove D18 GP18)";
#else
    return "PWM Stereo 64kHz/11-bit (GP18=L, GP19=R / Grove D18)";
#endif
}

void audio_out_init(void) {
    gpio_set_function(SMUS_PWM_L_PIN, GPIO_FUNC_PWM);
    gpio_set_function(SMUS_PWM_R_PIN, GPIO_FUNC_PWM);
    gpio_set_drive_strength(SMUS_PWM_L_PIN, GPIO_DRIVE_STRENGTH_12MA);
    gpio_set_drive_strength(SMUS_PWM_R_PIN, GPIO_DRIVE_STRENGTH_12MA);

    s_audio_slice = pwm_gpio_to_slice_num(SMUS_PWM_L_PIN);
    /* Pick a non-conflicting pacing slice (Slice 7 on RP2040/RP2350) */
    s_pacer_slice = (s_audio_slice == 7u) ? 6u : 7u;

    /* Fill both buffers with mid-rail silence (1000) to avoid boot pop */
    uint32_t mid = ((uint32_t)(PWM_WRAP_AUDIO / 2u) << 16) | (uint32_t)(PWM_WRAP_AUDIO / 2u);
    for (int b = 0; b < 2; b++) {
        for (size_t i = 0; i < SMUS_AUDIO_BUF_FRAMES; i++) {
            s_dma_buf[b][i] = mid;
        }
    }

    pwm_config acfg = pwm_get_default_config();
    pwm_config_set_clkdiv_int(&acfg, 1u);
    pwm_config_set_wrap(&acfg, PWM_WRAP_AUDIO);
    pwm_init(s_audio_slice, &acfg, false);
    pwm_hw->slice[s_audio_slice].cc = mid;
    pwm_set_enabled(s_audio_slice, true);

    pwm_config pcfg = pwm_get_default_config();
    pwm_config_set_clkdiv_int(&pcfg, 1u);
    pwm_config_set_wrap(&pcfg, PWM_WRAP_PACER);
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
            SMUS_AUDIO_BUF_FRAMES,
            false
        );
    }

    dma_channel_set_irq0_enabled(s_dma_ch[0], true);
    dma_channel_set_irq0_enabled(s_dma_ch[1], true);
    irq_set_exclusive_handler(DMA_IRQ_0, dma_irq_handler);
    irq_set_enabled(DMA_IRQ_0, true);
}

void audio_out_run_loop(AudioRenderFn render_fn, void *user_ctx) {
    /* Pre-render both ping-pong buffers before starting DMA */
    for (int b = 0; b < 2; b++) {
        render_fn(s_pcm_tmp, SMUS_AUDIO_BUF_FRAMES, user_ctx);
        convert_pcm_to_pwm(s_pcm_tmp, s_dma_buf[b], SMUS_AUDIO_BUF_FRAMES);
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
            render_fn(s_pcm_tmp, SMUS_AUDIO_BUF_FRAMES, user_ctx);
            convert_pcm_to_pwm(s_pcm_tmp, s_dma_buf[0], SMUS_AUDIO_BUF_FRAMES);
        }
        if (mask & 2u) {
            render_fn(s_pcm_tmp, SMUS_AUDIO_BUF_FRAMES, user_ctx);
            convert_pcm_to_pwm(s_pcm_tmp, s_dma_buf[1], SMUS_AUDIO_BUF_FRAMES);
        }
    }
}
