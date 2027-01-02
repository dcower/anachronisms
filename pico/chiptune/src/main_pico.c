/*
 * PICO CHQ2-S — 806K-Parameter Polyphonic Chiptune Transformer on Pi Pico!
 *
 * Core 0 (256 MHz):
 *   - Runs the 4-layer D=128 SwiGLU + RoPE CHQ2-S Transformer (831 KB INT8 in Flash)
 *     with 192-token INT8 KV cache in SRAM (~1.0 s/bar @ 256 MHz).
 *   - Feeds a 4-bar lock-free ring buffer (~7 s buffered ahead) with adaptive KV
 *     compaction so Core 1 audio never underruns.
 *   - Auto-Radio Jukebox launches a brand-new hardware-RNG song (cycling KEYGEN /
 *     NES / DEMO styles & MINOR / MAJOR modes) every 32-bar song arc.
 *   - Drives Grove Seeed Studio controls/displays and USB Serial console.
 *
 * Core 1 (256 MHz):
 *   - Dedicated real-time 32 kHz 10-voice WRONG DECADE Chip BRR synthesizer
 *     (18-inst soundfont in Flash, 8-mode Keygen Arp, vibrato/slide/cut/retrig FX,
 *     15-bit LFSR noise hats/snare, stereo slapback/deep echo) -> DMA Audio Out.
 */

#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>

#include "pico/stdlib.h"
#include "pico/multicore.h"
#include "pico/rand.h"
#include "hardware/clocks.h"
#include "hardware/vreg.h"

#include "pico_config.h"
#include "chq2_assets.h"
#include "chq2_engine.h"
#include "chip_synth.h"
#include "audio_out.h"
#include "grove_io.h"

/* Static allocation in SRAM (~220 KB / 264 KB RP2040 SRAM) */
static Chq2Session g_sess;
static ChipSynth   g_syn;
static GroveStatus g_grove;

static int      g_style_opt    = -1;   /* -1=auto, 0=KEYGEN, 1=NES, 2=DEMO */
static int      g_mode_opt     = -1;   /* -1=auto, 0=MINOR, 1=MAJOR */
static uint8_t  g_temp_idx     = 1u;   /* BAL (0.72) */
static uint16_t g_song_num     = 1u;
static bool     g_auto_radio   = true; /* Auto-transition to new song every 32 bars */
static uint32_t g_last_gen_ms  = 0u;

static void __not_in_flash_func(core1_render_cb)(int16_t *out_lr, size_t n_frames, void *user_ctx) {
    ChipSynth *syn = (ChipSynth *)user_ctx;
    chip_synth_render_stereo(syn, out_lr, n_frames);
}

static void core1_audio_main(void) {
    audio_out_init();
    multicore_fifo_push_blocking(0x43485132u); /* "CHQ2" */
    audio_out_run_loop(core1_render_cb, &g_syn);
}

static void start_new_song(int style_opt, int mode_opt, bool flush_audio) {
    uint32_t r = get_rand_32();
    uint16_t seed = (uint16_t)(r & 0xFFFFu);
    int s_pick = style_opt;
    if (s_pick < 0) {
        /* Avoid repeating exact same style back-to-back in Auto-Radio */
        s_pick = (int)((g_sess.style_idx + 1u + ((r >> 16) & 1u)) % 3u);
    }
    int m_pick = mode_opt;
    if (m_pick < 0) {
        m_pick = (int)((r >> 20) & 1u);
    }
    g_song_num++;
    if (flush_audio) {
        chip_synth_reset(&g_syn);
    }
    chq2_session_init(&g_sess, seed, s_pick, m_pick, g_temp_idx, g_song_num);
    if (stdio_usb_connected()) {
        printf("\n>> Song #%u | %s %s | seed=0x%04X | %u BPM\n",
               (unsigned)g_song_num,
               CHQ2_STYLE_NAMES[g_sess.style_idx],
               CHQ2_MODE_NAMES[g_sess.mode_idx],
               (unsigned)seed,
               (unsigned)g_syn.bpm);
    }
}

static void print_help(void) {
    printf("\n=== PICO CHQ2-S (806K Polyphonic Chiptune Transformer @ %lu MHz) ===\n",
           (unsigned long)(clock_get_hz(clk_sys) / 1000000u));
    printf("Model   : chiptune_chq2_s.bin (INT4 SWAR + Raw QSPI SSI, L=4 D=128 H=4 Dff=320, KV=%u)\n",
           (unsigned)CHQ2_MAX_CTX);
    printf("Audio   : %s\n", audio_out_backend_name());
    printf("Display : %s\n", grove_display_name(g_grove.disp_type));
    printf("Rotary  : %s\n", g_grove.rotary_present ? "Detected on A0 (GP26)" : "Not detected");
    printf("Radio   : %s (Song #%u, %s %s, %u BPM)\n",
           g_auto_radio ? "AUTO (new song every 32 bars)" : "LOCKED",
           (unsigned)g_song_num,
           CHQ2_STYLE_NAMES[g_sess.style_idx],
           CHQ2_MODE_NAMES[g_sess.mode_idx],
           (unsigned)g_syn.bpm);
    printf("Keys    : [0] KEYGEN [1] NES [2] DEMO | [m] Minor/Major | [j] Toggle Auto-Radio\n");
    printf("          [t] Temp | [e] Echo | [k] Transpose | [b/B] BPM -/+ | [+/-] Vol\n");
    printf("          [l/h/a/s/d] Mute Lead/Harm/Arp/Bass/Drums | [r] New Song | [space] Pause\n\n");
}

static void print_bar_log(const Chq2Bar *b, uint32_t gen_ms, uint32_t ring_q) {
    printf(
        "S%02u B%02u/32 | %-6s %-3s | %-6s | %-5s | ARP:%-8s | %2utok | %4lums | Q=%lu/4 | ur=%lu\n",
        (unsigned)b->song_num,
        (unsigned)(b->bar_in_song + 1u),
        CHQ2_STYLE_NAMES[b->style_idx & 3u],
        b->mode_idx ? "MAJ" : "MIN",
        CHQ2_SEC_NAMES[b->sec_idx < 6u ? b->sec_idx : 1u],
        CHQ2_CHORDS[b->chord_idx % CHQ2_N_CHORDS].name,
        CHQ2_ARP_NAMES[b->arp_mode & 7u],
        (unsigned)b->tokens_emitted,
        (unsigned long)gen_ms,
        (unsigned long)ring_q,
        (unsigned long)g_syn.underrun_count
    );
}

static void poll_usb_serial(void) {
    int ch = getchar_timeout_us(0);
    if (ch == PICO_ERROR_TIMEOUT) return;

    static const int8_t TRANS_STEPS[6] = { 0, 2, 5, 7, -3, -2 };
    static uint8_t s_trans_idx = 0u;

    if (ch >= '0' && ch <= '2') {
        g_style_opt = ch - '0';
        start_new_song(g_style_opt, g_mode_opt, true);
    } else if (ch == 'm' || ch == 'M') {
        g_mode_opt = (g_sess.mode_idx ^ 1u);
        start_new_song(g_sess.style_idx, g_mode_opt, true);
    } else if (ch == 'j' || ch == 'J') {
        g_auto_radio = !g_auto_radio;
        if (g_auto_radio) { g_style_opt = -1; g_mode_opt = -1; }
        printf(">> Auto-Radio Jukebox -> %s\n", g_auto_radio ? "ON" : "OFF");
    } else if (ch == 't' || ch == 'T') {
        g_temp_idx = (uint8_t)((g_temp_idx + 1u) & 3u);
        g_sess.temp_idx = g_temp_idx;
        printf(">> Temperature -> %s (%.2f)\n", CHQ2_TEMP_NAMES[g_temp_idx], CHQ2_TEMPERATURES[g_temp_idx]);
    } else if (ch == 'e' || ch == 'E') {
        g_syn.echo_mode = (uint8_t)((g_syn.echo_mode + 1u) % 3u);
        static const char * const ENAMES[3] = { "SLAPBACK", "DEEP", "DRY" };
        printf(">> Echo -> %s\n", ENAMES[g_syn.echo_mode]);
    } else if (ch == 'k' || ch == 'K') {
        s_trans_idx = (uint8_t)((s_trans_idx + 1u) % 6u);
        g_syn.transpose = TRANS_STEPS[s_trans_idx];
        printf(">> Transpose -> %+d semitones\n", (int)g_syn.transpose);
    } else if (ch == 'b') {
        if (g_syn.bpm > 104u) g_syn.bpm -= 4u;
        printf(">> Tempo -> %u BPM\n", (unsigned)g_syn.bpm);
    } else if (ch == 'B') {
        if (g_syn.bpm < 156u) g_syn.bpm += 4u;
        printf(">> Tempo -> %u BPM\n", (unsigned)g_syn.bpm);
    } else if (ch == 'l' || ch == 'L') {
        g_syn.mute_mask ^= 0x01u;
        printf(">> Lead %s\n", (g_syn.mute_mask & 0x01u) ? "ON" : "MUTE");
    } else if (ch == 'h' || ch == 'H') {
        g_syn.mute_mask ^= 0x02u;
        printf(">> Harmony %s\n", (g_syn.mute_mask & 0x02u) ? "ON" : "MUTE");
    } else if (ch == 'a' || ch == 'A') {
        g_syn.mute_mask ^= 0x04u;
        printf(">> Arp %s\n", (g_syn.mute_mask & 0x04u) ? "ON" : "MUTE");
    } else if (ch == 's' || ch == 'S') {
        g_syn.mute_mask ^= 0x08u;
        printf(">> Bass %s\n", (g_syn.mute_mask & 0x08u) ? "ON" : "MUTE");
    } else if (ch == 'd' || ch == 'D') {
        g_syn.mute_mask ^= 0x10u;
        printf(">> Drums %s\n", (g_syn.mute_mask & 0x10u) ? "ON" : "MUTE");
    } else if (ch == 'r' || ch == 'R') {
        start_new_song(g_style_opt, g_mode_opt, true);
    } else if (ch == ' ') {
        g_syn.paused ^= 1u;
        printf(">> %s\n", g_syn.paused ? "PAUSED" : "RESUMED");
    } else if (ch == '+' || ch == '=') {
        uint16_t mv = (uint16_t)g_syn.master_vol + 16u;
        if (mv > 128u) mv = 128u;
        g_syn.master_vol = (uint8_t)mv;
        printf(">> Volume -> %u%%\n", (unsigned)((mv * 100u) / 128u));
    } else if (ch == '-' || ch == '_') {
        int mv = (int)g_syn.master_vol - 16;
        if (mv < 16) mv = 16;
        g_syn.master_vol = (uint8_t)mv;
        printf(">> Volume -> %u%%\n", (unsigned)((mv * 100) / 128));
    } else if (ch == 'o' || ch == 'O') {
        g_grove.rotary_mode = (GroveRotaryMode)((g_grove.rotary_mode + 1u) % 3u);
        static const char * const RNAMES[3] = { "TEMP", "BPM", "VOLUME" };
        printf(">> Grove Rotary A0 -> %s\n", RNAMES[g_grove.rotary_mode]);
    } else if (ch == '?') {
        print_help();
    }
}

static void handle_grove_controls(void) {
    GroveBtnEvent ev_style = GROVE_BTN_NONE;
    GroveBtnEvent ev_temp  = GROVE_BTN_NONE;
    grove_poll_buttons(&ev_style, &ev_temp);

    if (ev_style == GROVE_BTN_SHORT) {
        int next_s = (int)((g_sess.style_idx + 1u) % 3u);
        start_new_song(next_s, -1, true);
    } else if (ev_style == GROVE_BTN_DOUBLE) {
        start_new_song(-1, -1, true);
    } else if (ev_style == GROVE_BTN_LONG) {
        g_syn.echo_mode = (uint8_t)((g_syn.echo_mode + 1u) % 3u);
        printf(">> [Grove D16] Echo -> %u\n", (unsigned)g_syn.echo_mode);
    }

    if (ev_temp == GROVE_BTN_SHORT) {
        g_temp_idx = (uint8_t)((g_temp_idx + 1u) & 3u);
        g_sess.temp_idx = g_temp_idx;
        printf(">> [Grove D20] Temp -> %s\n", CHQ2_TEMP_NAMES[g_temp_idx]);
    } else if (ev_temp == GROVE_BTN_LONG) {
        g_syn.paused ^= 1u;
        printf(">> [Grove D20] %s\n", g_syn.paused ? "PAUSED" : "RESUMED");
    }

    uint16_t pm = 0;
    if (grove_poll_rotary(&g_grove, &pm)) {
        if (g_grove.rotary_mode == GROVE_ROTARY_TEMP) {
            uint8_t nt = (uint8_t)((pm * 4u) / 1001u);
            if (nt != g_temp_idx) {
                g_temp_idx = nt;
                g_sess.temp_idx = nt;
                printf(">> [Grove A0] Temp -> %s\n", CHQ2_TEMP_NAMES[nt]);
            }
        } else if (g_grove.rotary_mode == GROVE_ROTARY_BPM) {
            g_syn.bpm = (uint8_t)(108u + (pm * 48u) / 1000u);
        } else {
            g_syn.master_vol = (uint8_t)(16u + (pm * 112u) / 1000u);
        }
    }
}

int main(void) {
    /* 1.20V core voltage for rock-solid 256.0 MHz RP2040 Transformer throughput */
    vreg_set_voltage(VREG_VOLTAGE_1_20);
    sleep_ms(10);
    set_sys_clock_khz(CHQ2_SYS_CLOCK_KHZ, true);
    stdio_init_all();

    grove_init(&g_grove);
    chip_synth_init(&g_syn);

    /* Hardware RNG boot seed */
    uint32_t boot_rnd = get_rand_32();
    uint16_t boot_seed = (uint16_t)(boot_rnd & 0xFFFFu);
    chq2_session_init(&g_sess, boot_seed, (int)((boot_rnd >> 16) % 3u), (int)((boot_rnd >> 20) & 1u), g_temp_idx, g_song_num);

    /* Pre-compose 3 bars before starting Core 1 audio DMA (~5.4 s buffered!) */
    for (int i = 0; i < 3; i++) {
        Chq2Bar bar;
        uint32_t t0 = to_ms_since_boot(get_absolute_time());
        chq2_generate_bar(&g_sess, &bar, i >= 2);
        g_last_gen_ms = to_ms_since_boot(get_absolute_time()) - t0;
        chip_synth_push_bar(&g_syn, &bar);
    }

    multicore_launch_core1(core1_audio_main);
    (void)multicore_fifo_pop_blocking();

    bool banner_printed = false;

    while (1) {
        if (!banner_printed && stdio_usb_connected()) {
            sleep_ms(120);
            print_help();
            banner_printed = true;
        }

        /* Keep 4-bar audio ring buffer topped up ahead of Core 1 */
        uint32_t q = chip_synth_ring_count(&g_syn);
        if (q < CHIP_BAR_RING_SIZE) {
            /* Auto-Radio: launch a fresh song every 32 bars (8 phrases) */
            if (g_auto_radio && g_sess.global_bar_idx > 0u && (g_sess.global_bar_idx & 31u) == 0u) {
                start_new_song(g_style_opt, g_mode_opt, false);
            }

            Chq2Bar bar;
            bool fast_compact = (q <= 2u);
            uint32_t t0 = to_ms_since_boot(get_absolute_time());
            chq2_generate_bar(&g_sess, &bar, fast_compact);
            g_last_gen_ms = to_ms_since_boot(get_absolute_time()) - t0;
            chip_synth_push_bar(&g_syn, &bar);

            if (stdio_usb_connected()) {
                print_bar_log(&bar, g_last_gen_ms, chip_synth_ring_count(&g_syn));
            }
        }

        handle_grove_controls();
        poll_usb_serial();
        grove_update_led(&g_syn);
        grove_update_display(&g_grove, &g_syn, g_temp_idx, g_last_gen_ms);

        sleep_ms(2);
    }
    return 0;
}
