/*
 * PICO AI SYMPHONY (SMUS v2) — Dual-Core Raspberry Pi Pico Port
 *
 * Core 0 (Composer + Control):
 *   - Runs pure-integer 2-layer D=64 1.58-bit MinGRU (Engine A) + live 72-byte
 *     Sony BRR vocal formant synthesizer (Engine B) ahead of every bar (~70 ms).
 *   - Polls Grove Seeed Studio buttons (D16/D20), Rotary Angle Sensor (A0),
 *     refreshes auto-detected Grove 16x2 LCD or SSD1306 OLED, pulses onboard LED,
 *     and serves an interactive USB Serial (CDC) control & telemetry HUD.
 *
 * Core 1 (Dedicated 32 kHz Sony S-DSP Audio Engine):
 *   - Runs the 8-voice BRR sample synthesizer (30 multi-cycle instruments +
 *     double-buffered live AI BRR vocal choir), authentic hardware ADSR envelopes,
 *     250 Hz expressive 16th-note sequencer (vibrato, grace runs, portamento,
 *     choir swells), and 8-tap FIR stereo echo ring buffer -> DMA Audio Out.
 */

#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>

#include "pico/stdlib.h"
#include "pico/multicore.h"
#include "pico/rand.h"
#include "hardware/clocks.h"

#include "pico_config.h"
#include "smus_assets.h"
#include "smus_engine.h"
#include "sdsp_emu.h"
#include "audio_out.h"
#include "grove_io.h"

/* Static allocation in SRAM (~157 KB total out of 264 KB RP2040 SRAM) */
static SdspEmu     g_emu;
static SmusSession g_sess;
static GroveStatus g_grove;

static uint8_t  g_target_style = 0u; /* Randomized on boot from hardware RNG */
static uint8_t  g_temp_idx     = 1u; /* BALANCED (0.70) */
static uint16_t g_seed         = 100u;
static uint32_t g_song_num     = 1u;
static bool     g_auto_radio   = true; /* Auto-transition to new style & seed every 16-bar song */
static uint32_t g_last_gen_ms  = 0u;

static void core1_render_cb(int16_t *out_lr, size_t n_frames, void *user_ctx) {
    SdspEmu *emu = (SdspEmu *)user_ctx;
    sdsp_render_stereo(emu, out_lr, n_frames);
}

static void core1_audio_main(void) {
    audio_out_init();
    /* Signal Core 0 that audio DMA is armed */
    multicore_fifo_push_blocking(0x534D5553u);
    audio_out_run_loop(core1_render_cb, &g_emu);
}

static void print_help(void) {
    printf("\n=== PICO AI SYMPHONY (SMUS v2) ===\n");
    printf("Audio   : %s\n", audio_out_backend_name());
    printf("Display : %s\n", grove_display_name(g_grove.disp_type));
    printf("Rotary  : %s\n", g_grove.rotary_present ? "Detected on A0 (GP26)" : "Not detected");
    printf("Radio   : %s (Song #%lu, Style=%s, Seed=%u)\n",
           g_auto_radio ? "AUTO (new song every 16 bars)" : "LOCKED",
           (unsigned long)g_song_num, SMUS_STYLE_NAMES[g_target_style & 7u], (unsigned)g_seed);
    printf("Keys    : [0-7] Style | [n/p] Next/Prev Style | [j] Toggle Auto-Radio\n");
    printf("          [t] Temp | [e] Echo | [k] Transpose | [l/b/c/d/v] Mute Tracks\n");
    printf("          [r] New Song/Seed | [space] Pause | [+/-] Volume | [a] Rotary | [h] Help\n\n");
}

static void print_bar_log(const SmusBarPacket *pkt, uint32_t gen_ms) {
    SmusStyleMeta meta;
    smus_get_style_meta(smus_llm_bin, pkt->style_id, &meta);
    uint8_t c1 = pkt->tokens[0] & 0x0Fu;
    uint8_t c2 = pkt->tokens[1] & 0x0Fu;
    static const char * const ECHO_SHORT[3] = { "STY", "CTH", "DRY" };
    printf(
        "S%02lu B%02lu | %-9s | %s | %-5s->%-5s | VOX:%-5s | %3uBPM | %s | %s | %2lums\n",
        (unsigned long)g_song_num,
        (unsigned long)((pkt->bar_index & 15u) + 1u),
        SMUS_STYLE_NAMES[pkt->style_id & 7u],
        SMUS_SECTION_SHORT[pkt->section_id & 3u],
        SMUS_CHORD_NAMES[c1],
        SMUS_CHORD_NAMES[c2],
        SMUS_AI_TIMBRE_SHORT[pkt->ai_timbre_id & 7u],
        (unsigned)meta.bpm,
        SMUS_TEMP_NAMES[g_temp_idx & 3u],
        ECHO_SHORT[g_emu.echo_mode < 3u ? g_emu.echo_mode : 0u],
        (unsigned long)gen_ms
    );
}

static uint8_t pick_next_random_style(uint8_t current_style) {
    uint32_t r = get_rand_32();
    uint8_t next = (uint8_t)(r % (SMUS_N_STYLES - 1u));
    if (next >= (current_style & 7u)) next++;
    return next & 7u;
}

static void trigger_reseed(void) {
    g_seed = (uint16_t)(get_rand_32() & 0xFFFFu);
    g_song_num++;
    smus_init_session(&g_sess, g_seed);
    printf(">> Fresh song #%lu (style=%s, seed=%u)\n",
           (unsigned long)g_song_num, SMUS_STYLE_NAMES[g_target_style & 7u], (unsigned)g_seed);
}

static void poll_usb_serial(void) {
    int ch = getchar_timeout_us(0);
    if (ch == PICO_ERROR_TIMEOUT) return;

    static const int8_t TRANS_STEPS[6] = { 0, 2, 5, 7, -3, -2 };
    static uint8_t s_trans_idx = 0u;

    if (ch >= '0' && ch <= '7') {
        g_target_style = (uint8_t)(ch - '0');
        printf(">> Next bar morph -> %s\n", SMUS_STYLE_NAMES[g_target_style]);
    } else if (ch == 'n' || ch == 'N') {
        g_target_style = (uint8_t)((g_target_style + 1u) & 7u);
        printf(">> Next bar morph -> %s\n", SMUS_STYLE_NAMES[g_target_style]);
    } else if (ch == 'p' || ch == 'P') {
        g_target_style = (uint8_t)((g_target_style + 7u) & 7u);
        printf(">> Next bar morph -> %s\n", SMUS_STYLE_NAMES[g_target_style]);
    } else if (ch == 'j' || ch == 'J') {
        g_auto_radio = !g_auto_radio;
        printf(">> Auto-Radio Jukebox -> %s\n", g_auto_radio ? "ON" : "OFF");
    } else if (ch == 't' || ch == 'T') {
        g_temp_idx = (uint8_t)((g_temp_idx + 1u) & 3u);
        printf(">> Temperature -> %s\n", SMUS_TEMP_NAMES[g_temp_idx]);
    } else if (ch == 'e' || ch == 'E') {
        g_emu.echo_mode = (uint8_t)((g_emu.echo_mode + 1u) % 3u);
        static const char * const ENAMES[3] = { "STYLE", "CATHEDRAL", "OFF" };
        printf(">> Echo -> %s\n", ENAMES[g_emu.echo_mode]);
    } else if (ch == 'k' || ch == 'K') {
        s_trans_idx = (uint8_t)((s_trans_idx + 1u) % 6u);
        g_emu.transpose = TRANS_STEPS[s_trans_idx];
        printf(">> Transpose -> %+d semitones\n", (int)g_emu.transpose);
    } else if (ch == 'l' || ch == 'L') {
        g_emu.mute_mask ^= 0x01u;
        printf(">> Lead %s\n", (g_emu.mute_mask & 0x01u) ? "ON" : "MUTE");
    } else if (ch == 'b' || ch == 'B') {
        g_emu.mute_mask ^= 0x02u;
        printf(">> Bass %s\n", (g_emu.mute_mask & 0x02u) ? "ON" : "MUTE");
    } else if (ch == 'c' || ch == 'C') {
        g_emu.mute_mask ^= 0x04u;
        printf(">> Chords %s\n", (g_emu.mute_mask & 0x04u) ? "ON" : "MUTE");
    } else if (ch == 'd' || ch == 'D') {
        g_emu.mute_mask ^= 0x08u;
        printf(">> Drums %s\n", (g_emu.mute_mask & 0x08u) ? "ON" : "MUTE");
    } else if (ch == 'v' || ch == 'V') {
        g_emu.mute_mask ^= 0x10u;
        printf(">> AI Choir %s\n", (g_emu.mute_mask & 0x10u) ? "ON" : "MUTE");
    } else if (ch == 'r' || ch == 'R') {
        trigger_reseed();
    } else if (ch == ' ') {
        g_emu.paused ^= 1u;
        printf(">> %s\n", g_emu.paused ? "PAUSED" : "RESUMED");
    } else if (ch == '+' || ch == '=') {
        uint16_t mv = (uint16_t)g_emu.master_vol + 16u;
        if (mv > 128u) mv = 128u;
        g_emu.master_vol = (uint8_t)mv;
        printf(">> Master Volume -> %u%%\n", (unsigned)((mv * 100u) / 128u));
    } else if (ch == '-' || ch == '_') {
        int mv = (int)g_emu.master_vol - 16;
        if (mv < 16) mv = 16;
        g_emu.master_vol = (uint8_t)mv;
        printf(">> Master Volume -> %u%%\n", (unsigned)((mv * 100) / 128));
    } else if (ch == 'a' || ch == 'A') {
        g_grove.rotary_mode = (GroveRotaryMode)((g_grove.rotary_mode + 1u) % 3u);
        static const char * const RNAMES[3] = { "TEMP", "STYLE", "VOLUME" };
        printf(">> Grove Rotary A0 -> %s\n", RNAMES[g_grove.rotary_mode]);
    } else if (ch == 'h' || ch == 'H' || ch == '?') {
        print_help();
    }
}

static void handle_grove_controls(void) {
    GroveBtnEvent ev_style = GROVE_BTN_NONE;
    GroveBtnEvent ev_temp  = GROVE_BTN_NONE;
    grove_poll_buttons(&ev_style, &ev_temp);

    if (ev_style == GROVE_BTN_SHORT) {
        g_target_style = (uint8_t)((g_target_style + 1u) & 7u);
        printf(">> [Grove D16] Style -> %s\n", SMUS_STYLE_NAMES[g_target_style]);
    } else if (ev_style == GROVE_BTN_DOUBLE) {
        trigger_reseed();
    } else if (ev_style == GROVE_BTN_LONG) {
        g_emu.echo_mode = (uint8_t)((g_emu.echo_mode + 1u) % 3u);
        printf(">> [Grove D16] Echo mode -> %u\n", (unsigned)g_emu.echo_mode);
    }

    if (ev_temp == GROVE_BTN_SHORT) {
        g_temp_idx = (uint8_t)((g_temp_idx + 1u) & 3u);
        printf(">> [Grove D20] Temp -> %s\n", SMUS_TEMP_NAMES[g_temp_idx]);
    } else if (ev_temp == GROVE_BTN_LONG) {
        g_emu.paused ^= 1u;
        printf(">> [Grove D20] %s\n", g_emu.paused ? "PAUSED" : "RESUMED");
    }

    uint16_t pm = 0;
    if (grove_poll_rotary(&g_grove, &pm)) {
        if (g_grove.rotary_mode == GROVE_ROTARY_TEMP) {
            uint8_t nt = (uint8_t)((pm * 4u) / 1001u);
            if (nt != g_temp_idx) {
                g_temp_idx = nt;
                printf(">> [Grove A0] Temp -> %s\n", SMUS_TEMP_NAMES[g_temp_idx]);
            }
        } else if (g_grove.rotary_mode == GROVE_ROTARY_STYLE) {
            uint8_t ns = (uint8_t)((pm * 8u) / 1001u);
            if (ns != g_target_style) {
                g_target_style = ns;
                printf(">> [Grove A0] Style -> %s\n", SMUS_STYLE_NAMES[g_target_style]);
            }
        } else {
            g_emu.master_vol = (uint8_t)(16u + (pm * 112u) / 1000u);
        }
    }
}

int main(void) {
    /* 128.0 MHz gives exact 64.000 kHz PWM (2x 32 kHz) and exact 32.000 kHz I2S */
    set_sys_clock_khz(SMUS_SYS_CLOCK_KHZ, true);
    stdio_init_all();

    grove_init(&g_grove);

    /* True hardware RNG boot seed (RP2040 ROSC + unique ID) so every power-on is unique */
    uint32_t boot_rnd = get_rand_32();
    g_seed = (uint16_t)(boot_rnd & 0xFFFFu);
    g_target_style = (uint8_t)((boot_rnd >> 16) & 7u);

    /* Decode 30-instrument multi-cycle BRR soundfont into SRAM */
    sdsp_init(&g_emu, smus_llm_bin);
    smus_init_session(&g_sess, g_seed);

    /* Pre-compose first two bars before starting Core 1 audio DMA */
    for (uint8_t slot = 0; slot < 2u; slot++) {
        SmusBarPacket pkt;
        uint32_t t0 = to_ms_since_boot(get_absolute_time());
        smus_compose_next_bar(smus_llm_bin, &g_sess, g_target_style, g_temp_idx, &pkt);
        g_last_gen_ms = to_ms_since_boot(get_absolute_time()) - t0;
        sdsp_submit_bar(&g_emu, slot, &pkt);
    }

    /* Launch Core 1 dedicated 32 kHz S-DSP audio engine */
    multicore_launch_core1(core1_audio_main);
    (void)multicore_fifo_pop_blocking();

    /* Give USB CDC a moment if connected, then print banner */
    bool banner_printed = false;

    while (1) {
        if (!banner_printed && stdio_usb_connected()) {
            sleep_ms(120);
            print_help();
            banner_printed = true;
        }

        /* 1. Keep inactive bar buffer always filled ahead of playback */
        int free_slot = sdsp_next_free_slot(&g_emu);
        if (free_slot >= 0) {
            /* Auto-Radio: at the end of every 16-bar song arc, launch a fresh song in a new style */
            if (g_auto_radio && g_sess.bar_index > 0u && (g_sess.bar_index & 15u) == 0u) {
                g_target_style = pick_next_random_style(g_target_style);
                g_seed = (uint16_t)(get_rand_32() & 0xFFFFu);
                g_song_num++;
                smus_init_session(&g_sess, g_seed);
                if (stdio_usb_connected()) {
                    printf("\n>> [Auto-Radio] Song #%lu -> %s (seed=%u)\n",
                           (unsigned long)g_song_num,
                           SMUS_STYLE_NAMES[g_target_style],
                           (unsigned)g_seed);
                }
            }

            SmusBarPacket pkt;
            uint32_t t0 = to_ms_since_boot(get_absolute_time());
            smus_compose_next_bar(smus_llm_bin, &g_sess, g_target_style, g_temp_idx, &pkt);
            g_last_gen_ms = to_ms_since_boot(get_absolute_time()) - t0;
            sdsp_submit_bar(&g_emu, (uint8_t)free_slot, &pkt);
            if (stdio_usb_connected()) {
                print_bar_log(&pkt, g_last_gen_ms);
            }
        }

        /* 2. Poll Grove buttons/rotary + USB serial + update LED & display */
        handle_grove_controls();
        poll_usb_serial();
        grove_update_led(&g_emu);
        grove_update_display(&g_grove, &g_emu, g_target_style, g_temp_idx, g_last_gen_ms);

        sleep_ms(4);
    }
    return 0;
}
