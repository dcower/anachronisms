#include "audio_out.h"
#include "audio_i2s.pio.h"
#include "pico/stdlib.h"
#include "hardware/pio.h"
#include "hardware/dma.h"
#include "hardware/irq.h"
#include "hardware/clocks.h"
#include "hardware/sync.h"

/*
 * Exact 32.000 kHz 16-bit Philips Stereo I2S DMA Audio Driver
 * Works with PCM5102A, MAX98357A, UDA1334A, Pimoroni Pico Audio Pack, etc.
 *
 * At 128.0 MHz sysclk:
 *   64 PIO cycles/stereo frame -> clkdiv = 128,000,000 / (32,000 * 64) = 62.500 exact!
 */

static uint32_t s_dma_buf[2][SMUS_AUDIO_BUF_FRAMES];
static int16_t  s_pcm_tmp[SMUS_AUDIO_BUF_FRAMES * 2u];
static volatile uint32_t s_buf_needed_mask = 0u;

static PIO  s_pio = pio0;
static uint s_sm  = 0u;
static int  s_dma_ch[2] = { -1, -1 };

static void __isr i2s_dma_irq_handler(void) {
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

static void pack_pcm_to_i2s(const int16_t *pcm_lr, uint32_t *dst_words, size_t n_frames) {
    for (size_t i = 0; i < n_frames; i++) {
        uint16_t l = (uint16_t)pcm_lr[2u * i];
        uint16_t r = (uint16_t)pcm_lr[2u * i + 1u];
        /* Upper 16 bits -> LRCK=1 (Right), Lower 16 bits -> LRCK=0 (Left) */
        dst_words[i] = ((uint32_t)r << 16) | (uint32_t)l;
    }
}

const char *audio_out_backend_name(void) {
    return "I2S 16-bit Stereo 32kHz (DIN=GP2, BCK=GP3, LRCK=GP4)";
}

void audio_out_init(void) {
    uint offset = pio_add_program(s_pio, &audio_i2s_program);
    s_sm = pio_claim_unused_sm(s_pio, true);
    audio_i2s_program_init(s_pio, s_sm, offset, SMUS_I2S_DATA_PIN, SMUS_I2S_CLOCK_BASE);

    /* Exact divider for 32,000 Hz stereo 16-bit I2S: sysclk / (32000 * 64) */
    uint32_t sys_hz = clock_get_hz(clk_sys);
    uint32_t div_x256 = (uint32_t)(((uint64_t)sys_hz * 256ull) / (32000ull * 64ull));
    pio_sm_set_clkdiv_int_frac(s_pio, s_sm, (uint16_t)(div_x256 >> 8), (uint8_t)(div_x256 & 0xFFu));

    s_dma_ch[0] = dma_claim_unused_channel(true);
    s_dma_ch[1] = dma_claim_unused_channel(true);

    for (int i = 0; i < 2; i++) {
        dma_channel_config c = dma_channel_get_default_config(s_dma_ch[i]);
        channel_config_set_transfer_data_size(&c, DMA_SIZE_32);
        channel_config_set_read_increment(&c, true);
        channel_config_set_write_increment(&c, false);
        channel_config_set_dreq(&c, pio_get_dreq(s_pio, s_sm, true));
        channel_config_set_chain_to(&c, s_dma_ch[i ^ 1]);
        dma_channel_configure(
            s_dma_ch[i],
            &c,
            &s_pio->txf[s_sm],
            s_dma_buf[i],
            SMUS_AUDIO_BUF_FRAMES,
            false
        );
    }

    dma_channel_set_irq0_enabled(s_dma_ch[0], true);
    dma_channel_set_irq0_enabled(s_dma_ch[1], true);
    irq_set_exclusive_handler(DMA_IRQ_0, i2s_dma_irq_handler);
    irq_set_enabled(DMA_IRQ_0, true);
}

void audio_out_run_loop(AudioRenderFn render_fn, void *user_ctx) {
    for (int b = 0; b < 2; b++) {
        render_fn(s_pcm_tmp, SMUS_AUDIO_BUF_FRAMES, user_ctx);
        pack_pcm_to_i2s(s_pcm_tmp, s_dma_buf[b], SMUS_AUDIO_BUF_FRAMES);
    }

    s_buf_needed_mask = 0u;
    dma_channel_start(s_dma_ch[0]);
    pio_sm_set_enabled(s_pio, s_sm, true);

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
            pack_pcm_to_i2s(s_pcm_tmp, s_dma_buf[0], SMUS_AUDIO_BUF_FRAMES);
        }
        if (mask & 2u) {
            render_fn(s_pcm_tmp, SMUS_AUDIO_BUF_FRAMES, user_ctx);
            pack_pcm_to_i2s(s_pcm_tmp, s_dma_buf[1], SMUS_AUDIO_BUF_FRAMES);
        }
    }
}
