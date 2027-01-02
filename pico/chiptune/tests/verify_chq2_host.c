#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>

#include "chq2_assets.h"
#include "chq2_engine.h"
#include "chip_synth.h"

static Chq2Session g_sess;
static ChipSynth   g_syn;

static void write_u16_le(FILE *f, uint16_t v) {
    uint8_t b[2] = { (uint8_t)(v & 0xFFu), (uint8_t)((v >> 8) & 0xFFu) };
    fwrite(b, 1, 2, f);
}

static void write_u32_le(FILE *f, uint32_t v) {
    uint8_t b[4] = {
        (uint8_t)(v & 0xFFu), (uint8_t)((v >> 8) & 0xFFu),
        (uint8_t)((v >> 16) & 0xFFu), (uint8_t)((v >> 24) & 0xFFu)
    };
    fwrite(b, 1, 4, f);
}

static int cmd_logits(int argc, char **argv) {
    /* Feed a sequence of token IDs and print all 200 logits after the final token */
    if (argc < 3) return 1;
    g_sess.tf.pos = 0u;
    const float *logits = NULL;
    for (int i = 2; i < argc; i++) {
        uint8_t tok = (uint8_t)atoi(argv[i]);
        bool last = (i == argc - 1);
        logits = chq2_forward_step(&g_sess.tf, tok, last, 0, CHQ2_VOCAB_SIZE);
    }
    for (uint32_t v = 0; v < CHQ2_VOCAB_SIZE; v++) {
        printf("%.6f%c", logits[v], (v + 1u == CHQ2_VOCAB_SIZE) ? '\n' : ' ');
    }
    return 0;
}

static int cmd_render_wav(int argc, char **argv) {
    if (argc < 6) return 1;
    int style = atoi(argv[2]);
    uint16_t seed = (uint16_t)atoi(argv[3]);
    uint32_t n_bars = (uint32_t)atoi(argv[4]);
    const char *out_path = argv[5];

    chip_synth_init(&g_syn);
    chq2_session_init(&g_sess, seed, style, -1, 1, 1);

    uint32_t bpm = g_syn.bpm;
    uint32_t samples_per_bar = (80000u / bpm) * 96u;
    uint32_t total_frames = samples_per_bar * n_bars;

    int16_t *pcm = (int16_t *)malloc((size_t)total_frames * 2u * sizeof(int16_t));
    if (!pcm) return 2;

    uint32_t bars_pushed = 0u;
    while (bars_pushed < n_bars && chip_synth_ring_count(&g_syn) < CHIP_BAR_RING_SIZE) {
        Chq2Bar b;
        chq2_generate_bar(&g_sess, &b, false);
        chip_synth_push_bar(&g_syn, &b);
        bars_pushed++;
    }

    uint32_t done = 0u;
    int32_t peak = 0;
    uint32_t clipped = 0u;
    double sum_sq = 0.0;

    while (done < total_frames) {
        uint32_t chunk = total_frames - done;
        if (chunk > 256u) chunk = 256u;

        while (bars_pushed < n_bars && chip_synth_ring_count(&g_syn) < CHIP_BAR_RING_SIZE) {
            Chq2Bar b;
            chq2_generate_bar(&g_sess, &b, false);
            chip_synth_push_bar(&g_syn, &b);
            bars_pushed++;
        }

        chip_synth_render_stereo(&g_syn, pcm + (size_t)done * 2u, chunk);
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
    write_u16_le(f, 1u);
    write_u16_le(f, 2u);
    write_u32_le(f, CHIP_SAMPLE_RATE);
    write_u32_le(f, CHIP_SAMPLE_RATE * 4u);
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
        "WAV %s style=%s/%s bars=%u toks=%u compacts=%u peak=%d/32767 rms=%.1fdBFS clipped=%u underruns=%u\n",
        out_path,
        CHQ2_STYLE_NAMES[g_sess.style_idx], CHQ2_MODE_NAMES[g_sess.mode_idx],
        n_bars, g_sess.total_tokens, g_sess.compact_count,
        peak, rms_db, clipped, g_syn.underrun_count
    );
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2) return 1;
    if (strcmp(argv[1], "--logits") == 0) return cmd_logits(argc, argv);
    if (strcmp(argv[1], "--render-wav") == 0) return cmd_render_wav(argc, argv);
    return 1;
}
