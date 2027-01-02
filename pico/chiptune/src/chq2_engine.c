#include "chq2_engine.h"
#include <math.h>
#include <string.h>

#ifdef PICO_RP2040
#include "pico.h"
#include "hardware/structs/ssi.h"
#include "hardware/sync.h"
#define CHQ2_HOT_FUNC(x) __not_in_flash_func(x)
#else
#define CHQ2_HOT_FUNC(x) x
#endif

const char * const CHQ2_STYLE_NAMES[4] = { "KEYGEN", "NES", "DEMO", "CHIP" };
const char * const CHQ2_MODE_NAMES[2]  = { "MINOR", "MAJOR" };
const char * const CHQ2_SEC_NAMES[6]   = { "INTRO", "A", "A'", "B", "BREAK", "CLIMAX" };
const char * const CHQ2_ARP_NAMES[CHQ2_N_ARP] = {
    "OFF", "TRILL_16", "TRILL_8", "MEL_UP", "MEL_UPDN", "OCT_BNC", "CHORD_8", "SHIMMER"
};
const char * const CHQ2_TEMP_NAMES[CHQ2_N_TEMPS] = { "PUR", "BAL", "CRE", "WLD" };
const float        CHQ2_TEMPERATURES[CHQ2_N_TEMPS] = { 0.50f, 0.72f, 0.90f, 1.15f };

const Chq2ChordInfo CHQ2_CHORDS[CHQ2_N_CHORDS] = {
    { "Am",    57, 3, {0, 3, 7, 0} },
    { "F",     53, 3, {0, 4, 7, 0} },
    { "C",     48, 3, {0, 4, 7, 0} },
    { "G",     55, 3, {0, 4, 7, 0} },
    { "Dm",    50, 3, {0, 3, 7, 0} },
    { "Em",    52, 3, {0, 3, 7, 0} },
    { "E",     52, 3, {0, 4, 7, 0} },
    { "E7",    52, 4, {0, 4, 7, 10} },
    { "Am7",   57, 4, {0, 3, 7, 10} },
    { "Fmaj7", 53, 4, {0, 4, 7, 11} },
    { "Cmaj7", 48, 4, {0, 4, 7, 11} },
    { "G7",    55, 4, {0, 4, 7, 10} },
    { "Dm7",   50, 4, {0, 3, 7, 10} },
    { "Em7",   52, 4, {0, 3, 7, 10} },
    { "Asus4", 57, 3, {0, 5, 7, 0} },
    { "Esus4", 52, 3, {0, 5, 7, 0} },
    { "Dsus4", 50, 3, {0, 5, 7, 0} },
    { "Csus2", 48, 3, {0, 2, 7, 0} },
    { "Gsus4", 55, 3, {0, 5, 7, 0} },
    { "D",     50, 3, {0, 4, 7, 0} },
    { "D7",    50, 4, {0, 4, 7, 10} },
    { "A",     57, 3, {0, 4, 7, 0} },
    { "A7",    57, 4, {0, 4, 7, 10} },
    { "Fm",    53, 3, {0, 3, 7, 0} },
    { "Bb",    58, 3, {0, 4, 7, 0} },
    { "Eb",    51, 3, {0, 4, 7, 0} },
    { "Ab",    56, 3, {0, 4, 7, 0} },
    { "Bdim",  59, 3, {0, 3, 6, 0} },
    { "G#dim", 56, 3, {0, 3, 6, 0} },
    { "F#m",   54, 3, {0, 3, 7, 0} },
    { "Bm",    59, 3, {0, 3, 7, 0} },
    { "B7",    59, 4, {0, 4, 7, 10} },
    { "C_oct", 48, 2, {0, 12, 0, 0} },
    { "G_oct", 55, 2, {0, 12, 0, 0} },
    { "A_oct", 57, 2, {0, 12, 0, 0} },
    { "D_oct", 50, 2, {0, 12, 0, 0} },
};

static const uint8_t CHQ2_DRUM_MASKS[CHQ2_N_DRUM] = {
    1, 2, 4, 8, 16, 1 | 4, 2 | 4, 1 | 8,
    2 | 8, 1 | 16, 2 | 16, 1 | 2, 32, 64, 128, 1 | 128
};

/* 32 Duration+FX tokens (157..188): dur and fx_byte */
static const uint8_t DUR_FX_DUR[CHQ2_N_DUR_FX] = {
    1, 2, 3, 4, 5, 6, 7, 8,       /* cut:   157..164 */
    2, 3, 4, 6, 8, 10, 12, 16,    /* vib:   165..172 */
    1, 2, 3, 4, 6, 8, 12, 16,     /* slide: 173..180 */
    1, 2, 3, 4, 6, 8, 12, 16      /* acc:   181..188 */
};

static const uint8_t DUR_FX_BYTE[CHQ2_N_DUR_FX] = {
    0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, /* cut */
    0x44, 0x44, 0x44, 0x44, 0x44, 0x44, 0x44, 0x44, /* vib */
    0x34, 0x34, 0x34, 0x34, 0x34, 0x34, 0x34, 0x34, /* slide */
    0x92, 0x92, 0x92, 0x92, 0x92, 0x92, 0x92, 0x92  /* acc */
};

/* 8-phrase (32-bar) song arc matching ARC_PHRASES in chip_engine.js */
typedef struct {
    uint8_t sec_tok;
    uint8_t bank_id;
    uint8_t echo_en;
    uint8_t lowpass;
    uint8_t stab_r0;
    uint8_t arp_oct12;
} ArcSpec;

static const ArcSpec CHQ2_ARC[8] = {
    { CHQ2_SEC_A,      CHIP_BANK_PWM1975,    1, 0, 0, 0 }, /* 0: HOOK A */
    { CHQ2_SEC_AP,     CHIP_BANK_ARCADE1994, 1, 0, 0, 0 }, /* 1: HOOK A' */
    { CHQ2_SEC_B,      CHIP_BANK_ARCADE1994, 1, 0, 0, 0 }, /* 2: SECTION B */
    { CHQ2_SEC_B,      CHIP_BANK_SAW2029,    1, 0, 0, 0 }, /* 3: DRIVE B' */
    { CHQ2_SEC_BREAK,  CHIP_BANK_VELVET,     1, 1, 0, 0 }, /* 4: BREAKDOWN */
    { CHQ2_SEC_B,      CHIP_BANK_LSD,        1, 0, 0, 0 }, /* 5: LSD MORPH */
    { CHQ2_SEC_CLIMAX, CHIP_BANK_ARCADE1994, 1, 0, 1, 0 }, /* 6: DROP */
    { CHQ2_SEC_CLIMAX, CHIP_BANK_SAW2029,    1, 0, 0, 1 }, /* 7: CLIMAX */
};

/* ============================================================================
 * Fast Lookup Tables for exp(-x) & sigmoid(x) (Zero expf() in hot loops!)
 * ============================================================================ */

static float    s_exp_neg_lut[257]; /* exp(-x) for x in [0.0, 10.0] */
static float    s_sig_lut[257];     /* sigmoid(x) for x in [0.0, 8.0] (zero fdiv in SiLU!) */
static uint16_t s_exp_q14_lut[257]; /* exp(-x) in Q14 [0..16384] for x in [0.0, 8.0] */
static bool     s_luts_ready = false;

static void ensure_luts(void) {
    if (s_luts_ready) return;
    for (int i = 0; i <= 256; i++) {
        float x10 = (float)i * (10.0f / 256.0f);
        s_exp_neg_lut[i] = expf(-x10);
        float x8 = (float)i * (8.0f / 256.0f);
        float e8 = expf(-x8);
        s_sig_lut[i] = 1.0f / (1.0f + e8);
        int32_t q = (int32_t)(e8 * 16384.0f + 0.5f);
        if (q > 16384) q = 16384;
        s_exp_q14_lut[i] = (uint16_t)q;
    }
    s_luts_ready = true;
}

static inline float fast_exp_neg(float neg_x) {
    /* neg_x <= 0.0f; returns exp(neg_x) */
    float x = -neg_x;
    if (x <= 0.0f) return 1.0f;
    if (x >= 10.0f) return 0.0f;
    int idx = (int)(x * (256.0f / 10.0f));
    return s_exp_neg_lut[idx];
}

static inline float fast_silu(float x) {
    /* Zero software division: sigmoid(-x) = 1 - sigmoid(x) */
    if (x >= 0.0f) {
        if (x >= 8.0f) return x;
        int idx = (int)(x * (256.0f / 8.0f));
        return x * s_sig_lut[idx];
    } else {
        float ax = -x;
        if (ax >= 8.0f) return 0.0f;
        int idx = (int)(ax * (256.0f / 8.0f));
        return x * (1.0f - s_sig_lut[idx]);
    }
}

/* ============================================================================
 * PRNG (Exact xorshift32 parity with chq2_engine.js)
 * ============================================================================ */

static inline uint32_t seed_rng32(uint16_t seed_u16) {
    uint32_t s = (uint32_t)seed_u16 * 2654435761u;
    if (s == 0u) s = 0x9E3779B9u;
    return s;
}

static inline float next_float32(uint32_t *rng) {
    uint32_t x = *rng;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *rng = x;
    return (float)(x >> 8) * (1.0f / 16777216.0f);
}

/* ============================================================================
 * Fast Cortex-M0+ Quantized INT8xINT8 Matvec & RMSNorm & RoPE
 * ============================================================================ */

static void rms_norm(float *out, const float *x, const float *w, uint32_t dim) {
    float sum_sq = 0.0f;
    for (uint32_t i = 0; i < dim; i++) {
        float v = x[i];
        sum_sq += v * v;
    }
    float inv_rms = 1.0f / sqrtf(sum_sq * (1.0f / (float)dim) + 1e-6f);
    for (uint32_t i = 0; i < dim; i++) {
        out[i] = x[i] * inv_rms * w[i];
    }
}

static float quantize_vec_i8(const float *x, int32_t *xq, uint32_t n) {
    float max_abs = 0.0f;
    for (uint32_t i = 0; i < n; i++) {
        float a = x[i];
        if (a < 0.0f) a = -a;
        if (a > max_abs) max_abs = a;
    }
    if (max_abs < 1e-8f) {
        memset(xq, 0, n * sizeof(int32_t));
        return 0.0f;
    }
    float inv_s = 127.0f / max_abs;
    for (uint32_t i = 0; i < n; i++) {
        float s = x[i] * inv_s;
        int32_t q = (int32_t)(s >= 0.0f ? (s + 0.5f) : (s - 0.5f));
        if (q > 127) q = 127;
        else if (q < -127) q = -127;
        xq[i] = q;
    }
    return max_abs * (1.0f / 127.0f);
}

/*
 * Ultra-fast SRAM-resident 2-row SWAR INT4xINT8 matrix-vector multiply:
 *   - 2 adjacent rows x 4 columns packed as unsigned u = q + 7 in [0..14] per 32-bit Flash word
 *     (lower 16 bits = row 2k, upper 16 bits = row 2k+1).
 *   - Activations shifted to unsigned x_pos = xq + 128 in [1..255]; 16 columns accumulate into
 *     16+16 bit lanes (max 16 * 14 * 255 = 57,120 <= 65,535 -> guaranteed zero lane carry!).
 *   - Computes TWO MACs per single-cycle Cortex-M0+ MULS (~3.75 cycles/MAC -> saturates QSPI!).
 *   - On RP2040, drops SSI into ONE unbroken continuous Quad I/O read burst (64 MB/s @ 128 MHz!)
 *     while Core 1 plays 100% from SRAM with zero Flash reads.
 */
static int32_t  s_acc_buf[CHQ2_D_FF]; /* Max rows = 320, in SRAM */
static uint32_t s_x_pos[CHQ2_D_FF];   /* Unsigned shifted activations xq[c] + 128, in SRAM */

#ifdef PICO_RP2040
static void __attribute__((noinline, naked)) CHQ2_HOT_FUNC(swar_q4_ssi_rows)(
    const uint32_t *x_pos,
    uint32_t cols_bytes,
    uint32_t n_pairs,
    int32_t *acc_buf
) {
    (void)x_pos; (void)cols_bytes; (void)n_pairs; (void)acc_buf;
    __asm__ volatile (
        ".syntax unified\n\t"
        "push  {r4, r5, r6, r7, lr}\n\t"
        "mov   r4, r8\n\t"
        "mov   r5, r9\n\t"
        "mov   r6, r10\n\t"
        "mov   r7, r11\n\t"
        "push  {r4, r5, r6, r7}\n\t"

        "mov   r8, r0\n\t"
        "adds  r1, r0, r1\n\t"
        "mov   r11, r1\n\t"
        "mov   r12, r2\n\t"
        "mov   lr, r3\n\t"

        "ldr   r5, =0x18000000\n\t"   /* XIP_SSI_BASE */
        "ldr   r7, =0x000F000F\n\t"

        "1:\n\t"
        "mov   r4, r8\n\t"
        "movs  r0, #0\n\t"
        "mov   r9, r0\n\t"
        "mov   r10, r0\n\t"

        "2:\n\t"
        "movs  r0, #0\n\t"

        /* Word 0 (cols +0..+3): poll SSI_SR.RFNE (bit 3), read DR0, rev byte-swap */
        "3: ldr r1, [r5, #0x28]\n\t"
        "lsls  r1, r1, #28\n\t"
        "bpl   3b\n\t"
        "ldr   r1, [r5, #0x60]\n\t"
        "rev   r1, r1\n\t"
        "ldmia r4!, {r2, r3}\n\t"
        "movs  r6, r1\n\t" "ands r6, r7\n\t" "muls r6, r2\n\t" "adds r0, r0, r6\n\t" "lsrs r1, r1, #4\n\t"
        "movs  r6, r1\n\t" "ands r6, r7\n\t" "muls r6, r3\n\t" "adds r0, r0, r6\n\t" "lsrs r1, r1, #4\n\t"
        "ldmia r4!, {r2, r3}\n\t"
        "movs  r6, r1\n\t" "ands r6, r7\n\t" "muls r6, r2\n\t" "adds r0, r0, r6\n\t" "lsrs r1, r1, #4\n\t"
        "ands  r1, r7\n\t" "muls r1, r3\n\t" "adds r0, r0, r1\n\t"

        /* Word 1 (cols +4..+7) */
        "4: ldr r1, [r5, #0x28]\n\t"
        "lsls  r1, r1, #28\n\t"
        "bpl   4b\n\t"
        "ldr   r1, [r5, #0x60]\n\t"
        "rev   r1, r1\n\t"
        "ldmia r4!, {r2, r3}\n\t"
        "movs  r6, r1\n\t" "ands r6, r7\n\t" "muls r6, r2\n\t" "adds r0, r0, r6\n\t" "lsrs r1, r1, #4\n\t"
        "movs  r6, r1\n\t" "ands r6, r7\n\t" "muls r6, r3\n\t" "adds r0, r0, r6\n\t" "lsrs r1, r1, #4\n\t"
        "ldmia r4!, {r2, r3}\n\t"
        "movs  r6, r1\n\t" "ands r6, r7\n\t" "muls r6, r2\n\t" "adds r0, r0, r6\n\t" "lsrs r1, r1, #4\n\t"
        "ands  r1, r7\n\t" "muls r1, r3\n\t" "adds r0, r0, r1\n\t"

        /* Word 2 (cols +8..+11) */
        "5: ldr r1, [r5, #0x28]\n\t"
        "lsls  r1, r1, #28\n\t"
        "bpl   5b\n\t"
        "ldr   r1, [r5, #0x60]\n\t"
        "rev   r1, r1\n\t"
        "ldmia r4!, {r2, r3}\n\t"
        "movs  r6, r1\n\t" "ands r6, r7\n\t" "muls r6, r2\n\t" "adds r0, r0, r6\n\t" "lsrs r1, r1, #4\n\t"
        "movs  r6, r1\n\t" "ands r6, r7\n\t" "muls r6, r3\n\t" "adds r0, r0, r6\n\t" "lsrs r1, r1, #4\n\t"
        "ldmia r4!, {r2, r3}\n\t"
        "movs  r6, r1\n\t" "ands r6, r7\n\t" "muls r6, r2\n\t" "adds r0, r0, r6\n\t" "lsrs r1, r1, #4\n\t"
        "ands  r1, r7\n\t" "muls r1, r3\n\t" "adds r0, r0, r1\n\t"

        /* Word 3 (cols +12..+15) */
        "6: ldr r1, [r5, #0x28]\n\t"
        "lsls  r1, r1, #28\n\t"
        "bpl   6b\n\t"
        "ldr   r1, [r5, #0x60]\n\t"
        "rev   r1, r1\n\t"
        "ldmia r4!, {r2, r3}\n\t"
        "movs  r6, r1\n\t" "ands r6, r7\n\t" "muls r6, r2\n\t" "adds r0, r0, r6\n\t" "lsrs r1, r1, #4\n\t"
        "movs  r6, r1\n\t" "ands r6, r7\n\t" "muls r6, r3\n\t" "adds r0, r0, r6\n\t" "lsrs r1, r1, #4\n\t"
        "ldmia r4!, {r2, r3}\n\t"
        "movs  r6, r1\n\t" "ands r6, r7\n\t" "muls r6, r2\n\t" "adds r0, r0, r6\n\t" "lsrs r1, r1, #4\n\t"
        "ands  r1, r7\n\t" "muls r1, r3\n\t" "adds r0, r0, r1\n\t"

        /* Unpack 16+16 bit lanes into 32-bit r9 (even) and r10 (odd) */
        "uxth  r6, r0\n\t"
        "add   r9, r9, r6\n\t"
        "lsrs  r0, r0, #16\n\t"
        "add   r10, r10, r0\n\t"

        "cmp   r4, r11\n\t"
        "beq   7f\n\t"
        "b     2b\n\t"

        "7:\n\t"
        "mov   r4, lr\n\t"
        "mov   r2, r9\n\t"
        "mov   r3, r10\n\t"
        "stmia r4!, {r2, r3}\n\t"
        "mov   lr, r4\n\t"

        "mov   r2, r12\n\t"
        "subs  r2, r2, #1\n\t"
        "mov   r12, r2\n\t"
        "beq   8f\n\t"
        "b     1b\n\t"

        "8:\n\t"
        "pop   {r4, r5, r6, r7}\n\t"
        "mov   r8, r4\n\t"
        "mov   r9, r5\n\t"
        "mov   r10, r6\n\t"
        "mov   r11, r7\n\t"
        "pop   {r4, r5, r6, r7, pc}\n\t"
        ".ltorg\n\t"
    );
}
#endif

static void __attribute__((noinline)) CHQ2_HOT_FUNC(matvec_q4_i8)(
    float *out,
    const int32_t *xq,
    float x_scale,
    const Chq2MatQ4 *mat,
    uint32_t row_start,
    uint32_t row_end
) {
    /* Align to 2-row SWAR pair boundaries */
    row_start &= ~1u;
    row_end    = (row_end + 1u) & ~1u;
    if (row_end > mat->rows) row_end = mat->rows;
    if (row_end <= row_start) return;

    const uint32_t cols = mat->cols;
    const uint32_t n_rows = row_end - row_start;
    const uint32_t n_pairs = n_rows >> 1;
    const uint32_t words_per_pair = cols >> 2; /* 4 cols x 2 rows per uint32 */
    const uint32_t *w_base = mat->words + (row_start >> 1) * words_per_pair;
    const float *scales = mat->scales;
    const int16_t *row_sum_q = mat->row_sum_q;

    int32_t sum_x = 0;
    for (uint32_t c = 0; c < cols; c++) {
        int32_t v = xq[c];
        sum_x += v;
        s_x_pos[c] = (uint32_t)(v + 128);
    }
    const int32_t bias_common = 7 * sum_x + 896 * (int32_t)cols;

#ifdef PICO_RP2040
    const uint32_t n_words = n_pairs * words_per_pair;
    /* Mask Core 0 IRQs only (Core 1 keeps playing 100% from SRAM with zero Flash reads!).
       Issue ONE unbroken continuous Quad I/O read burst straight from SSI DR0. */
    uint32_t irq_state = save_and_disable_interrupts();
    while (ssi_hw->sr & SSI_SR_BUSY_BITS) {}
    uint32_t saved_ctrlr1 = ssi_hw->ctrlr1;
    ssi_hw->ssienr = 0u;
    ssi_hw->ctrlr1 = n_words - 1u;
    ssi_hw->ssienr = 1u;
    /* Flash stays in continuous read mode (boot2): INST_L=0 -> {ADDR[23:0], MODE=0xA0} */
    uint32_t addr24 = ((uint32_t)w_base) & 0x00FFFFFFu;
    ssi_hw->dr0 = (addr24 << 8) | 0xA0u;

    swar_q4_ssi_rows(s_x_pos, cols << 2, n_pairs, s_acc_buf);

    while (ssi_hw->sr & SSI_SR_BUSY_BITS) {}
    while (ssi_hw->sr & SSI_SR_RFNE_BITS) { (void)ssi_hw->dr0; }
    ssi_hw->ssienr = 0u;
    ssi_hw->ctrlr1 = saved_ctrlr1;
    ssi_hw->ssienr = 1u;
    restore_interrupts(irq_state);
#else
    const uint32_t *wp = w_base;
    const uint32_t n_blocks16 = cols >> 4;
    for (uint32_t pi = 0; pi < n_pairs; pi++) {
        const uint32_t *xp = s_x_pos;
        uint32_t acc_e = 0u;
        uint32_t acc_o = 0u;
        for (uint32_t bi = 0; bi < n_blocks16; bi++) {
            uint32_t pair = 0u;
            for (uint32_t k = 0; k < 4u; k++) {
                uint32_t w = *wp++;
                pair += (w & 0x000F000Fu) * xp[0]; w >>= 4;
                pair += (w & 0x000F000Fu) * xp[1]; w >>= 4;
                pair += (w & 0x000F000Fu) * xp[2]; w >>= 4;
                pair += (w & 0x000F000Fu) * xp[3];
                xp += 4;
            }
            acc_e += (pair & 0xFFFFu);
            acc_o += (pair >> 16);
        }
        s_acc_buf[pi * 2u]      = (int32_t)acc_e;
        s_acc_buf[pi * 2u + 1u] = (int32_t)acc_o;
    }
#endif

    for (uint32_t ri = 0; ri < n_rows; ri++) {
        uint32_t r = row_start + ri;
        int32_t dot = s_acc_buf[ri] - ((int32_t)row_sum_q[r] << 7) - bias_common;
        out[r] = (float)dot * (scales[r] * x_scale);
    }
}

static void apply_rope_q14(float *vec, uint32_t pos) {
    const uint32_t half = CHQ2_HEAD_DIM >> 1;
    const int16_t *cos_row = chq2_rope_cos_q14 + pos * half;
    const int16_t *sin_row = chq2_rope_sin_q14 + pos * half;
    const float inv_q14 = 1.0f / 16384.0f;

    for (uint32_t h = 0; h < CHQ2_N_HEADS; h++) {
        float *hv = vec + h * CHQ2_HEAD_DIM;
        for (uint32_t i = 0; i < half; i++) {
            float x0 = hv[i * 2u];
            float x1 = hv[i * 2u + 1u];
            float c = (float)cos_row[i] * inv_q14;
            float s = (float)sin_row[i] * inv_q14;
            hv[i * 2u]      = x0 * c - x1 * s;
            hv[i * 2u + 1u] = x0 * s + x1 * c;
        }
    }
}

static float quantize_head_to_i8(const float *src, int8_t *dst, uint32_t dim) {
    float max_abs = 0.0f;
    for (uint32_t i = 0; i < dim; i++) {
        float a = src[i];
        if (a < 0.0f) a = -a;
        if (a > max_abs) max_abs = a;
    }
    if (max_abs < 1e-8f) {
        memset(dst, 0, dim);
        return 0.0f;
    }
    float inv_s = 127.0f / max_abs;
    for (uint32_t i = 0; i < dim; i++) {
        float s = src[i] * inv_s;
        int32_t q = (int32_t)(s >= 0.0f ? (s + 0.5f) : (s - 0.5f));
        if (q > 127) q = 127;
        else if (q < -127) q = -127;
        dst[i] = (int8_t)q;
    }
    return max_abs * (1.0f / 127.0f);
}

/* ============================================================================
 * Single-Step INT8 KV-Cached Transformer Forward Pass
 * ============================================================================ */

const float *chq2_forward_step(
    Chq2TransformerState *tf,
    uint8_t tok_id,
    bool compute_logits,
    uint32_t logit_lo,
    uint32_t logit_hi
) {
    ensure_luts();
    uint32_t pos = tf->pos;
    if (pos >= CHQ2_MAX_CTX) pos = CHQ2_MAX_CTX - 1u;

    /* 1. Embedding lookup */
    const float e_sc = chq2_weights.tok_emb.scales[tok_id];
    const int8_t *e_row = chq2_weights.tok_emb.data + (size_t)tok_id * CHQ2_D_MODEL;
    for (uint32_t i = 0; i < CHQ2_D_MODEL; i++) {
        tf->x[i] = (float)e_row[i] * e_sc;
    }

    const float inv_sqrt_d = 0.176776695f; /* 1 / sqrt(32) */
    const uint32_t seq_len = pos + 1u;

    for (uint32_t l = 0; l < CHQ2_N_LAYERS; l++) {
        const Chq2BlockWeights *blk = &chq2_weights.blocks[l];

        /* Pre-Attention RMSNorm -> quantize ONCE for Q, K, V */
        rms_norm(tf->h, tf->x, blk->rms_att, CHQ2_D_MODEL);
        float h_sc = quantize_vec_i8(tf->h, tf->xq_buf, CHQ2_D_MODEL);

        matvec_q4_i8(tf->q, tf->xq_buf, h_sc, &blk->wq, 0, CHQ2_D_MODEL);
        matvec_q4_i8(tf->k, tf->xq_buf, h_sc, &blk->wk, 0, CHQ2_D_MODEL);
        matvec_q4_i8(tf->v, tf->xq_buf, h_sc, &blk->wv, 0, CHQ2_D_MODEL);

        apply_rope_q14(tf->q, pos);
        apply_rope_q14(tf->k, pos);

        /* Store K and V into per-token INT8 KV cache */
        tf->k_scale[l][pos] = quantize_head_to_i8(tf->k, tf->k_cache[l][pos], CHQ2_D_MODEL);
        tf->v_scale[l][pos] = quantize_head_to_i8(tf->v, tf->v_cache[l][pos], CHQ2_D_MODEL);

        /* Multi-head causal attention (pure-integer QK^T dot product!) */
        for (uint32_t h = 0; h < CHQ2_N_HEADS; h++) {
            uint32_t h_off = h * CHQ2_HEAD_DIM;
            float q_sc = quantize_vec_i8(tf->q + h_off, tf->xq_buf, CHQ2_HEAD_DIM);
            float q_mul = q_sc * inv_sqrt_d;

            float max_sc = -1e30f;
            for (uint32_t t = 0; t < seq_len; t++) {
                const uint32_t *kp = (const uint32_t *)(&tf->k_cache[l][t][h_off]);
                const int32_t *qp = tf->xq_buf;
                int32_t dot = 0;
                for (uint32_t w = 0; w < (CHQ2_HEAD_DIM >> 2); w++) {
                    uint32_t p = kp[w];
                    dot += (int32_t)(int8_t)(p)         * qp[0];
                    dot += (int32_t)(int8_t)(p >> 8)    * qp[1];
                    dot += (int32_t)(int8_t)(p >> 16)   * qp[2];
                    dot += (((int32_t)p) >> 24)         * qp[3];
                    qp += 4;
                }
                float sc = (float)dot * (q_mul * tf->k_scale[l][t]);
                tf->scores[t] = sc;
                if (sc > max_sc) max_sc = sc;
            }

            /* Pure-integer Q14 softmax via s_exp_q14_lut (zero soft-float inside exp loop!) */
            static int32_t w_q14[CHQ2_MAX_CTX];
            int32_t denom_q14 = 0;
            for (uint32_t t = 0; t < seq_len; t++) {
                float dx = max_sc - tf->scores[t];
                int32_t wq = 0;
                if (dx <= 0.0f) {
                    wq = 16384;
                } else if (dx < 8.0f) {
                    int idx = (int)(dx * (256.0f / 8.0f));
                    wq = (int32_t)s_exp_q14_lut[idx];
                }
                w_q14[t] = wq;
                denom_q14 += wq;
            }
            float inv_denom = (denom_q14 > 0) ? (1.0f / (float)denom_q14) : 0.0f;

            /* Weighted V accumulation (pure integer Q14 weights!) */
            int32_t acc_v[CHQ2_HEAD_DIM];
            memset(acc_v, 0, sizeof(acc_v));
            float max_w = 0.0f;
            for (uint32_t t = 0; t < seq_len; t++) {
                float wt = (w_q14[t] > 0) ? ((float)w_q14[t] * tf->v_scale[l][t]) : 0.0f;
                tf->scores[t] = wt;
                if (wt > max_w) max_w = wt;
            }
            if (max_w > 1e-10f) {
                float w_to_q = 16383.0f / max_w;
                float q_to_f = (max_w * inv_denom) * (1.0f / 16383.0f);
                for (uint32_t t = 0; t < seq_len; t++) {
                    if (w_q14[t] == 0) continue;
                    int32_t wt_q = (int32_t)(tf->scores[t] * w_to_q + 0.5f);
                    if (wt_q == 0) continue;
                    const uint32_t *vp = (const uint32_t *)(&tf->v_cache[l][t][h_off]);
                    for (uint32_t w = 0; w < (CHQ2_HEAD_DIM >> 2); w++) {
                        uint32_t p = vp[w];
                        uint32_t d = w << 2;
                        acc_v[d]     += wt_q * (int32_t)(int8_t)(p);
                        acc_v[d + 1] += wt_q * (int32_t)(int8_t)(p >> 8);
                        acc_v[d + 2] += wt_q * (int32_t)(int8_t)(p >> 16);
                        acc_v[d + 3] += wt_q * (((int32_t)p) >> 24);
                    }
                }
                for (uint32_t d = 0; d < CHQ2_HEAD_DIM; d++) {
                    tf->att_out[h_off + d] = (float)acc_v[d] * q_to_f;
                }
            } else {
                memset(tf->att_out + h_off, 0, CHQ2_HEAD_DIM * sizeof(float));
            }
        }

        /* Output projection + residual */
        float ao_sc = quantize_vec_i8(tf->att_out, tf->xq_buf, CHQ2_D_MODEL);
        matvec_q4_i8(tf->proj, tf->xq_buf, ao_sc, &blk->wo, 0, CHQ2_D_MODEL);
        for (uint32_t i = 0; i < CHQ2_D_MODEL; i++) tf->x[i] += tf->proj[i];

        /* Pre-FFN RMSNorm -> quantize ONCE for w_gate and w_up */
        rms_norm(tf->h, tf->x, blk->rms_ffn, CHQ2_D_MODEL);
        float f_sc = quantize_vec_i8(tf->h, tf->xq_buf, CHQ2_D_MODEL);
        matvec_q4_i8(tf->gate, tf->xq_buf, f_sc, &blk->w_gate, 0, CHQ2_D_FF);
        matvec_q4_i8(tf->up,   tf->xq_buf, f_sc, &blk->w_up,   0, CHQ2_D_FF);

        for (uint32_t i = 0; i < CHQ2_D_FF; i++) {
            tf->gate[i] = fast_silu(tf->gate[i]) * tf->up[i];
        }

        float g_sc = quantize_vec_i8(tf->gate, tf->xq_buf, CHQ2_D_FF);
        matvec_q4_i8(tf->proj, tf->xq_buf, g_sc, &blk->w_down, 0, CHQ2_D_MODEL);
        for (uint32_t i = 0; i < CHQ2_D_MODEL; i++) tf->x[i] += tf->proj[i];
    }

    tf->pos = (uint16_t)(pos + 1u);

    if (!compute_logits) return NULL;
    rms_norm(tf->h, tf->x, chq2_weights.rms_final, CHQ2_D_MODEL);
    float lm_sc = quantize_vec_i8(tf->h, tf->xq_buf, CHQ2_D_MODEL);
    matvec_q4_i8(tf->logits, tf->xq_buf, lm_sc, &chq2_weights.lm_head, logit_lo, logit_hi);
    return tf->logits;
}

/* ============================================================================
 * Grammar-Constrained Sampling & Smart KV Compaction
 * ============================================================================ */

static uint8_t sample_from_allowed(
    const float *logits,
    const uint8_t *allowed,
    uint32_t n_allowed,
    float temp,
    uint32_t *rng
) {
    if (n_allowed == 1u) return allowed[0];
    float inv_t = 1.0f / (temp > 1e-4f ? temp : 1e-4f);

    uint8_t top_ids[CHQ2_TOP_K];
    float   top_vals[CHQ2_TOP_K];
    uint32_t k_lim = n_allowed < CHQ2_TOP_K ? n_allowed : CHQ2_TOP_K;
    uint32_t count = 0;

    for (uint32_t i = 0; i < n_allowed; i++) {
        uint8_t id = allowed[i];
        float val = logits[id] * inv_t;
        int32_t ins = -1;
        for (uint32_t j = 0; j < count; j++) {
            if (val > top_vals[j]) {
                ins = (int32_t)j;
                break;
            }
        }
        if (ins != -1) {
            uint32_t end = count < (k_lim - 1u) ? count : (k_lim - 1u);
            for (uint32_t k = end; k > (uint32_t)ins; k--) {
                top_vals[k] = top_vals[k - 1u];
                top_ids[k]  = top_ids[k - 1u];
            }
            top_vals[ins] = val;
            top_ids[ins]  = id;
            if (count < k_lim) count++;
        } else if (count < k_lim) {
            top_vals[count] = val;
            top_ids[count]  = id;
            count++;
        }
    }

    float max_v = top_vals[0];
    float probs[CHQ2_TOP_K];
    float sum = 0.0f;
    for (uint32_t i = 0; i < count; i++) {
        float e = fast_exp_neg(top_vals[i] - max_v);
        probs[i] = e;
        sum += e;
    }

    float r = next_float32(rng) * sum;
    for (uint32_t i = 0; i < count; i++) {
        r -= probs[i];
        if (r <= 0.0f) return top_ids[i];
    }
    return top_ids[count - 1u];
}

static void compact_kv_if_needed(
    Chq2Session *sess,
    const uint8_t *cur_bar_toks,
    uint8_t cur_bar_len,
    bool fast_compact
) {
    (void)fast_compact;
    bool is_emergency = (cur_bar_toks != NULL);
    /* Leave 84 tokens of headroom inside 176-tok KV cache so dense bars finish cleanly;
       on bar boundary compact with prompt-only (4 tokens) to eliminate multi-second spikes! */
    uint16_t limit = is_emergency ? (CHQ2_MAX_CTX - 4u) : (CHQ2_MAX_CTX - 84u);
    if (sess->tf.pos < limit) return;

    uint8_t replay[CHQ2_MAX_CTX];
    uint16_t rlen = 0;

    for (uint32_t i = 0; i < 4u; i++) replay[rlen++] = sess->prompt[i];

    if (is_emergency) {
        /* Preserve prompt + current partial bar */
        for (uint8_t i = 0; i < cur_bar_len && rlen < CHQ2_MAX_CTX - 12u; i++) {
            replay[rlen++] = cur_bar_toks[i];
        }
    }

    sess->tf.pos = 0u;
    for (uint16_t i = 0; i + 1u < rlen; i++) {
        chq2_forward_step(&sess->tf, replay[i], false, 0, 0);
    }
    sess->cur_tok = replay[rlen - 1u];
    sess->compact_count++;
}

static void step_fixed(Chq2Session *sess, uint8_t tok_id, uint8_t *bar_toks, uint8_t *bar_len) {
    compact_kv_if_needed(sess, bar_toks, *bar_len, true);
    chq2_forward_step(&sess->tf, sess->cur_tok, false, 0, 0);
    sess->cur_tok = tok_id;
    if (*bar_len < CHQ2_MAX_BAR_TOKS) bar_toks[(*bar_len)++] = tok_id;
}

static uint8_t step_sample(
    Chq2Session *sess,
    const uint8_t *allowed,
    uint32_t n_allowed,
    float temp,
    uint8_t *bar_toks,
    uint8_t *bar_len,
    int16_t pen_tok,
    float pen_val
) {
    compact_kv_if_needed(sess, bar_toks, *bar_len, true);
    uint32_t lo = allowed[0];
    uint32_t hi = allowed[0];
    for (uint32_t i = 1; i < n_allowed; i++) {
        if (allowed[i] < lo) lo = allowed[i];
        if (allowed[i] > hi) hi = allowed[i];
    }
    chq2_forward_step(&sess->tf, sess->cur_tok, true, lo, hi + 1u);
    if (pen_tok >= (int16_t)lo && pen_tok <= (int16_t)hi && pen_val > 0.0f) {
        sess->tf.logits[pen_tok] -= pen_val;
    }
    uint8_t chosen = sample_from_allowed(sess->tf.logits, allowed, n_allowed, temp, &sess->rng);
    sess->cur_tok = chosen;
    if (*bar_len < CHQ2_MAX_BAR_TOKS) bar_toks[(*bar_len)++] = chosen;
    sess->total_tokens++;
    return chosen;
}

static uint32_t build_dur_allowed(uint8_t kind, uint8_t ev_tok, uint8_t rem_rows, uint8_t *out) {
    uint32_t n = 0;
    for (uint8_t d = 1u; d <= rem_rows; d++) {
        out[n++] = (uint8_t)(CHQ2_DUR_BASE + d - 1u);
    }
    if (kind != 3u && ev_tok != CHQ2_REST) {
        for (uint8_t i = 0; i < CHQ2_N_DUR_FX; i++) {
            if (DUR_FX_DUR[i] <= rem_rows) {
                out[n++] = (uint8_t)(CHQ2_DUR_FX_BASE + i);
            }
        }
    }
    return n;
}

static void decode_dur_tok(uint8_t tok, uint8_t *out_dur, uint8_t *out_fx) {
    if (tok >= CHQ2_DUR_BASE && tok < CHQ2_DUR_BASE + 16u) {
        *out_dur = (uint8_t)(tok - CHQ2_DUR_BASE + 1u);
        *out_fx  = 0x00u;
    } else if (tok >= CHQ2_DUR_FX_BASE && tok < CHQ2_DUR_FX_BASE + CHQ2_N_DUR_FX) {
        uint8_t idx = (uint8_t)(tok - CHQ2_DUR_FX_BASE);
        *out_dur = DUR_FX_DUR[idx];
        *out_fx  = DUR_FX_BYTE[idx];
    } else {
        *out_dur = 1u;
        *out_fx  = 0x00u;
    }
}

void chq2_session_init(
    Chq2Session *sess,
    uint16_t seed_u16,
    int style_opt,
    int mode_opt,
    uint8_t temp_idx,
    uint16_t song_num
) {
    ensure_luts();
    sess->seed_u16 = seed_u16;
    sess->rng = seed_rng32(seed_u16);
    sess->tf.pos = 0u;
    sess->temp_idx = temp_idx & 3u;
    sess->song_num = song_num;

    uint8_t style_idx;
    if (style_opt >= 0 && style_opt <= 2) style_idx = (uint8_t)style_opt;
    else style_idx = (uint8_t)(seed_u16 % 3u);

    uint8_t mode_idx;
    if (mode_opt >= 0 && mode_opt <= 1) mode_idx = (uint8_t)mode_opt;
    else mode_idx = (uint8_t)((seed_u16 >> 2) & 1u);

    sess->style_idx = style_idx;
    sess->mode_idx  = mode_idx;

    sess->prompt[0] = CHQ2_BOS;
    sess->prompt[1] = (uint8_t)(CHQ2_STYLE_BASE + style_idx);
    sess->prompt[2] = (uint8_t)(CHQ2_MODE_BASE + mode_idx);
    sess->prompt[3] = (uint8_t)(CHQ2_ENERGY_BASE + 2u); /* HIGH */

    sess->hook_a_len = 0u;
    sess->last_bar_len = 0u;
    sess->last_lead_pitch_tok = -1;
    sess->consec_same_lead = 0u;
    sess->global_bar_idx = 0u;
    sess->total_tokens = 0u;
    sess->compact_count = 0u;

    for (uint32_t i = 0; i < 3u; i++) {
        chq2_forward_step(&sess->tf, sess->prompt[i], false, 0, 0);
    }
    sess->cur_tok = sess->prompt[3];
}

void chq2_generate_bar(Chq2Session *sess, Chq2Bar *out_bar, bool fast_compact) {
    memset(out_bar, 0, sizeof(*out_bar));
    compact_kv_if_needed(sess, NULL, 0u, fast_compact);

    uint32_t bar_in_song = sess->global_bar_idx & 31u; /* 8 phrases x 4 bars = 32 bars */
    uint8_t  arc_idx     = (uint8_t)((bar_in_song >> 2) & 7u);
    uint8_t  bi          = (uint8_t)(bar_in_song & 3u);
    const ArcSpec *arc   = &CHQ2_ARC[arc_idx];

    float base_temp = CHQ2_TEMPERATURES[sess->temp_idx & 3u];
    float temp = (arc_idx == 5u)
        ? (base_temp + 0.16f < 1.16f ? base_temp + 0.16f : 1.16f)
        : (base_temp + 0.08f > 0.55f ? base_temp + 0.08f : 0.55f);

    uint8_t bar_toks[CHQ2_MAX_BAR_TOKS] = {0};
    uint8_t bar_len = 0u;
    uint32_t start_toks = sess->total_tokens;

    step_fixed(sess, CHQ2_BAR, bar_toks, &bar_len);
    step_fixed(sess, arc->sec_tok, bar_toks, &bar_len);

    uint8_t chord_allowed[CHQ2_N_CHORDS];
    for (uint8_t i = 0; i < CHQ2_N_CHORDS; i++) chord_allowed[i] = (uint8_t)(CHQ2_CHORD_BASE + i);
    uint8_t chord_tok = step_sample(sess, chord_allowed, CHQ2_N_CHORDS, temp, bar_toks, &bar_len, -1, 0.0f);

    uint8_t arp_allowed[CHQ2_N_ARP];
    for (uint8_t i = 0; i < CHQ2_N_ARP; i++) arp_allowed[i] = (uint8_t)(CHQ2_ARP_BASE + i);
    uint8_t arp_tok = step_sample(sess, arp_allowed, CHQ2_N_ARP, temp, bar_toks, &bar_len, -1, 0.0f);

    uint8_t chord_idx = (uint8_t)(chord_tok - CHQ2_CHORD_BASE);
    if (chord_idx >= CHQ2_N_CHORDS) chord_idx = 0u;
    uint8_t arp_mode = (uint8_t)(arp_tok - CHQ2_ARP_BASE);
    if (arp_mode >= CHQ2_N_ARP) arp_mode = 0u;

    /* Track specs: 0=LEAD(55..95), 1=HARM(48..88), 2=BASS(36..67), 3=DRUM(125..140) */
    static const uint8_t TRK_HDR[4] = { CHQ2_TRK_LEAD, CHQ2_TRK_HARM, CHQ2_TRK_BASS, CHQ2_TRK_DRUM };
    static const uint8_t TRK_LO[4]  = {
        CHQ2_PITCH_BASE + (55 - 36),
        CHQ2_PITCH_BASE + (48 - 36),
        CHQ2_PITCH_BASE + (36 - 36),
        CHQ2_DRUM_BASE
    };
    static const uint8_t TRK_HI[4]  = {
        CHQ2_PITCH_BASE + (95 - 36),
        CHQ2_PITCH_BASE + (88 - 36),
        CHQ2_PITCH_BASE + (67 - 36),
        CHQ2_DRUM_BASE + CHQ2_N_DRUM - 1u
    };

    uint8_t ev_allowed[48];
    uint8_t dur_allowed[48];
    uint8_t bass_pitches[16];
    uint8_t n_bass_pitches = 0u;

    uint8_t flags = 0u;
    uint8_t bar_lead_onsets = 0u;
    uint8_t bar_cur_rest = 0u;
    uint8_t bar_max_rest = 0u;
    uint64_t lead_uniq_mask = 0ull;

    for (uint8_t kind = 0; kind < 4u; kind++) {
        step_fixed(sess, TRK_HDR[kind], bar_toks, &bar_len);

        uint32_t n_ev = 0u;
        ev_allowed[n_ev++] = CHQ2_REST;
        for (uint8_t t = TRK_LO[kind]; t <= TRK_HI[kind]; t++) {
            ev_allowed[n_ev++] = t;
        }

        uint8_t rem = 16u;
        uint8_t row = 0u;
        while (rem > 0u) {
            int16_t pen_tok = -1;
            float   pen_val = 0.0f;
            if (kind == 0u && sess->consec_same_lead >= 3u && sess->last_lead_pitch_tok >= 0) {
                pen_tok = sess->last_lead_pitch_tok;
                pen_val = 1.8f * (float)(sess->consec_same_lead - 2u);
            }

            uint8_t ev = step_sample(sess, ev_allowed, n_ev, temp, bar_toks, &bar_len, pen_tok, pen_val);
            uint32_t n_dur = build_dur_allowed(kind, ev, rem, dur_allowed);
            uint8_t dt = step_sample(sess, dur_allowed, n_dur, temp, bar_toks, &bar_len, -1, 0.0f);

            uint8_t dur = 1u, fx = 0u;
            decode_dur_tok(dt, &dur, &fx);
            if (dur > rem) dur = rem;

            if (kind == 0u) {
                if (ev == CHQ2_REST) {
                    for (uint8_t k = 0; k < dur && (row + k) < 16u; k++) {
                        out_bar->lead_rows[(row + k) * 2u] = 0x01u;
                    }
                    bar_cur_rest = (uint8_t)(bar_cur_rest + dur);
                    if (bar_cur_rest > bar_max_rest) bar_max_rest = bar_cur_rest;
                } else {
                    bar_cur_rest = 0u;
                    bar_lead_onsets++;
                    uint8_t midi = (uint8_t)(CHQ2_PITCH_MIN_MIDI + (ev - CHQ2_PITCH_BASE));
                    lead_uniq_mask |= (1ull << (midi & 63u));
                    if (ev == sess->last_lead_pitch_tok) sess->consec_same_lead++;
                    else { sess->last_lead_pitch_tok = ev; sess->consec_same_lead = 1u; }
                    out_bar->lead_rows[row * 2u]      = midi;
                    out_bar->lead_rows[row * 2u + 1u] = fx;
                }
            } else if (kind == 1u) {
                if (ev == CHQ2_REST) {
                    for (uint8_t k = 0; k < dur && (row + k) < 16u; k++) {
                        out_bar->counter_rows[(row + k) * 2u] = 0x01u;
                    }
                } else {
                    flags |= CHQ2_BAR_HAS_HARM;
                    uint8_t midi = (uint8_t)(CHQ2_PITCH_MIN_MIDI + (ev - CHQ2_PITCH_BASE));
                    out_bar->counter_rows[row * 2u]      = midi;
                    out_bar->counter_rows[row * 2u + 1u] = fx;
                }
            } else if (kind == 2u) {
                if (ev == CHQ2_REST) {
                    for (uint8_t k = 0; k < dur && (row + k) < 16u; k++) {
                        out_bar->bass_rows[row + k] = 0x01u;
                    }
                } else {
                    flags |= CHQ2_BAR_HAS_BASS;
                    uint8_t midi = (uint8_t)(CHQ2_PITCH_MIN_MIDI + (ev - CHQ2_PITCH_BASE));
                    if (n_bass_pitches < 16u) bass_pitches[n_bass_pitches++] = midi;
                    uint8_t acc = (fx == 0x92u || (row & 3u) == 0u) ? 0x80u : 0x00u;
                    out_bar->bass_rows[row] = (uint8_t)(midi | acc);
                }
            } else {
                if (ev != CHQ2_REST) {
                    flags |= CHQ2_BAR_HAS_DRUM;
                    out_bar->drum_rows[row] = CHQ2_DRUM_MASKS[(ev - CHQ2_DRUM_BASE) & 15u];
                }
            }

            row = (uint8_t)(row + dur);
            rem = (uint8_t)(rem - dur);
        }
    }

    /* Auto-center bass octave per bar so bass always sits punchily in C2..G3 */
    if (n_bass_pitches > 0u) {
        for (uint8_t i = 1; i < n_bass_pitches; i++) {
            uint8_t key = bass_pitches[i];
            int j = (int)i - 1;
            while (j >= 0 && bass_pitches[j] > key) {
                bass_pitches[j + 1] = bass_pitches[j];
                j--;
            }
            bass_pitches[j + 1] = key;
        }
        if (bass_pitches[n_bass_pitches >> 1] > 55u) {
            for (uint8_t r = 0; r < 16u; r++) {
                uint8_t b = out_bar->bass_rows[r];
                uint8_t n = b & 0x7Fu;
                if (n >= 0x20u) {
                    uint8_t shifted = (n >= 48u) ? (uint8_t)(n - 12u) : 36u;
                    out_bar->bass_rows[r] = (uint8_t)(shifted | (b & 0x80u));
                }
            }
        }
    }

    if (!(flags & CHQ2_BAR_HAS_HARM) && arc->echo_en) flags |= CHQ2_BAR_ECHO_EN;
    if (bi == 0u && (flags & CHQ2_BAR_HAS_DRUM) && (arc_idx == 0u || arc_idx == 6u)) flags |= CHQ2_BAR_CRASH_R0;
    if (arc->stab_r0 && bi == 0u) flags |= CHQ2_BAR_STAB_R0;
    if (arc->lowpass) flags |= CHQ2_BAR_LOWPASS;
    if (arc->arp_oct12) flags |= CHQ2_BAR_ARP_OCT12;

    out_bar->chord_idx      = chord_idx;
    out_bar->arp_mode       = arp_mode;
    out_bar->sec_idx        = (uint8_t)(arc->sec_tok - CHQ2_SEC_BASE);
    out_bar->arc_idx        = arc_idx;
    out_bar->bank_id        = arc->bank_id;
    out_bar->style_idx      = sess->style_idx;
    out_bar->mode_idx       = sess->mode_idx;
    out_bar->flags          = flags;
    out_bar->tokens_emitted = (uint8_t)(sess->total_tokens - start_toks);
    out_bar->bar_in_song    = (uint8_t)bar_in_song;
    out_bar->song_num       = sess->song_num;

    /* Pin first healthy melodic bar into hook_a_toks so KV compaction remembers the song hook */
    uint32_t uniq_cnt = (uint32_t)__builtin_popcountll(lead_uniq_mask);
    if (sess->hook_a_len == 0u && bar_lead_onsets >= 2u && bar_max_rest <= 8u && uniq_cnt >= 2u) {
        memcpy(sess->hook_a_toks, bar_toks, bar_len);
        sess->hook_a_len = bar_len;
    }
    memcpy(sess->last_bar_toks, bar_toks, bar_len);
    sess->last_bar_len = bar_len;

    sess->global_bar_idx++;
}
