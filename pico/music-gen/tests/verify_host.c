/*
 * Host CLI test harness for the Pi Pico SMUS v2 C engine + 32 kHz S-DSP synth.
 *
 * Modes:
 *   --bar <seed> <style> <sec> <pos> <temp>
 *       Prints: TOKENS <30 ints> | RNG <u16> | CRC <u16>
 *   --rollout <seed> <style> <temp> <n_bars>
 *       Prints per-bar tokens, state CRC16, AI BRR hex, and final RNG.
 *   --brr <timbre_id> <bar_idx>
 *       Prints 72-byte hex of Engine B output.
 *   --render-wav <style_id> <seed> <n_bars> <out.wav>
 *       Renders stereo 32 kHz 16-bit WAV using the exact Pi Pico S-DSP synth.
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>

#include "smus_assets.h"
#include "smus_engine.h"
#include "sdsp_emu.h"

static SdspEmu g_emu;

static void write_u16_le(FILE *f, uint16_t v) {
    uint8_t b[2] = { (uint8_t)(v & 0xFFu), (uint8_t)((v >> 8) & 0xFFu) };
    fwrite(b, 1, 2, f);
}

static void write_u32_le(FILE *f, uint32_t v) {
    uint8_t b[4] = {
        (uint8_t)(v & 0xFFu),
        (uint8_t)((v >> 8) & 0xFFu),
        (uint8_t)((v >> 16) & 0xFFu),
        (uint8_t)((v >> 24) & 0xFFu),
    };
    fwrite(b, 1, 4, f);
}

static int cmd_bar(int argc, char **argv) {
    if (argc < 7) return 1;
    uint16_t seed  = (uint16_t)atoi(argv[2]);
    uint8_t style  = (uint8_t)atoi(argv[3]);
    uint8_t sec    = (uint8_t)atoi(argv[4]);
    uint8_t ppos   = (uint8_t)atoi(argv[5]);
    uint8_t temp   = (uint8_t)atoi(argv[6]);

    SmusSession sess;
    smus_init_session(&sess, seed);
    uint8_t toks[SMUS_TOKENS_PER_BAR];
    smus_generate_bar(smus_llm_bin, style, sec, ppos, temp, &sess, toks);

    printf("TOKENS");
    for (int i = 0; i < SMUS_TOKENS_PER_BAR; i++) printf(" %u", toks[i]);
    printf("\nRNG %u\nCRC %u\n", sess.rng, smus_state_crc16(&sess));
    return 0;
}

static int cmd_rollout(int argc, char **argv) {
    if (argc < 6) return 1;
    uint16_t seed  = (uint16_t)atoi(argv[2]);
    uint8_t style  = (uint8_t)atoi(argv[3]);
    uint8_t temp   = (uint8_t)atoi(argv[4]);
    int n_bars     = atoi(argv[5]);

    SmusSession sess;
    smus_init_session(&sess, seed);
    for (int b = 0; b < n_bars; b++) {
        SmusBarPacket pkt;
        smus_compose_next_bar(smus_llm_bin, &sess, style, temp, &pkt);
        printf("BAR %d TOKENS", b);
        for (int i = 0; i < SMUS_TOKENS_PER_BAR; i++) printf(" %u", pkt.tokens[i]);
        printf(" CRC %u BRR ", smus_state_crc16(&sess));
        for (int i = 0; i < SMUS_AI_BRR_BYTES; i++) printf("%02x", pkt.ai_brr[i]);
        printf("\n");
    }
    printf("RNG %u\n", sess.rng);
    return 0;
}

static int cmd_brr(int argc, char **argv) {
    if (argc < 4) return 1;
    uint8_t timbre = (uint8_t)atoi(argv[2]);
    uint32_t bar_idx = (uint32_t)strtoul(argv[3], NULL, 10);
    uint8_t brr[SMUS_AI_BRR_BYTES];
    smus_synth_ai_brr_patch(smus_llm_bin, timbre, bar_idx, brr);
    for (int i = 0; i < SMUS_AI_BRR_BYTES; i++) printf("%02x", brr[i]);
    printf("\n");
    return 0;
}

static int cmd_render_wav(int argc, char **argv) {
    if (argc < 6) return 1;
    uint8_t style = (uint8_t)atoi(argv[2]);
    uint16_t seed = (uint16_t)atoi(argv[3]);
    uint32_t n_bars = (uint32_t)atoi(argv[4]);
    const char *out_path = argv[5];

    sdsp_init(&g_emu, smus_llm_bin);
    SmusSession sess;
    smus_init_session(&sess, seed);

    /* Pre-fill both ping-pong bar buffers */
    uint32_t bars_submitted = 0;
    for (int s = 0; s < 2 && bars_submitted < n_bars; s++) {
        SmusBarPacket pkt;
        smus_compose_next_bar(smus_llm_bin, &sess, style, 1, &pkt);
        sdsp_submit_bar(&g_emu, (uint8_t)s, &pkt);
        bars_submitted++;
    }

    SmusStyleMeta meta;
    smus_get_style_meta(smus_llm_bin, style, &meta);
    uint32_t samples_per_bar = (uint32_t)meta.ticks_250hz * 8u * SDSP_TICK_SAMPLES;
    uint32_t total_frames = samples_per_bar * n_bars;

    int16_t *pcm = (int16_t *)malloc((size_t)total_frames * 2u * sizeof(int16_t));
    if (!pcm) return 2;

    uint32_t done = 0;
    int32_t peak = 0;
    double sum_sq = 0.0;
    uint32_t clipped = 0;

    while (done < total_frames) {
        uint32_t chunk = total_frames - done;
        if (chunk > 256u) chunk = 256u;

        if (bars_submitted < n_bars) {
            int slot = sdsp_next_free_slot(&g_emu);
            if (slot >= 0) {
                SmusBarPacket pkt;
                smus_compose_next_bar(smus_llm_bin, &sess, style, 1, &pkt);
                sdsp_submit_bar(&g_emu, (uint8_t)slot, &pkt);
                bars_submitted++;
            }
        }

        sdsp_render_stereo(&g_emu, pcm + (size_t)done * 2u, chunk);
        for (uint32_t i = 0; i < chunk * 2u; i++) {
            int32_t s = pcm[(size_t)done * 2u + i];
            int32_t a = s < 0 ? -s : s;
            if (a > peak) peak = a;
            if (a >= 32767) clipped++;
            sum_sq += (double)s * (double)s;
        }
        done += chunk;
    }

    FILE *f = fopen(out_path, "wb");
    if (!f) { free(pcm); return 3; }

    uint32_t data_bytes = total_frames * 4u;
    fwrite("RIFF", 1, 4, f);
    write_u32_le(f, 36u + data_bytes);
    fwrite("WAVEfmt ", 1, 8, f);
    write_u32_le(f, 16u);
    write_u16_le(f, 1u);               /* PCM */
    write_u16_le(f, 2u);               /* Stereo */
    write_u32_le(f, SDSP_SAMPLE_RATE); /* 32000 Hz */
    write_u32_le(f, SDSP_SAMPLE_RATE * 4u);
    write_u16_le(f, 4u);
    write_u16_le(f, 16u);
    fwrite("data", 1, 4, f);
    write_u32_le(f, data_bytes);
    fwrite(pcm, 2, (size_t)total_frames * 2u, f);
    fclose(f);
    free(pcm);

    double rms = sqrt(sum_sq / ((double)total_frames * 2.0)) / 32768.0;
    double rms_db = 20.0 * log10(rms > 1e-9 ? rms : 1e-9);
    printf(
        "WAV %s style=%s bars=%u frames=%u peak=%d/32767 rms=%.1fdBFS clipped=%u underruns=%u\n",
        out_path, SMUS_STYLE_NAMES[style & 7u], n_bars, total_frames,
        peak, rms_db, clipped, g_emu.underrun_count
    );
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "Usage: %s --bar | --rollout | --brr | --render-wav ...\n", argv[0]);
        return 1;
    }
    if (strcmp(argv[1], "--bar") == 0) return cmd_bar(argc, argv);
    if (strcmp(argv[1], "--rollout") == 0) return cmd_rollout(argc, argv);
    if (strcmp(argv[1], "--brr") == 0) return cmd_brr(argc, argv);
    if (strcmp(argv[1], "--render-wav") == 0) return cmd_render_wav(argc, argv);
    return 1;
}
