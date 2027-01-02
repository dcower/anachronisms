#ifndef CHQ2_ENGINE_H
#define CHQ2_ENGINE_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include "chq2_assets.h"

/* Canonical 200-token CHQ2 vocabulary (matches ml/chq2_vocab.py & chq2_engine.js) */
#define CHQ2_PAD            0u
#define CHQ2_BOS            1u
#define CHQ2_EOS            2u
#define CHQ2_BAR            3u

#define CHQ2_STYLE_BASE     4u
#define CHQ2_STYLE_KEYGEN   4u
#define CHQ2_STYLE_NES      5u
#define CHQ2_STYLE_DEMO     6u
#define CHQ2_STYLE_CHIP     7u

#define CHQ2_MODE_BASE      8u
#define CHQ2_MODE_MINOR     8u
#define CHQ2_MODE_MAJOR     9u

#define CHQ2_SEC_BASE       10u
#define CHQ2_SEC_INTRO      10u
#define CHQ2_SEC_A          11u
#define CHQ2_SEC_AP         12u
#define CHQ2_SEC_B          13u
#define CHQ2_SEC_BREAK      14u
#define CHQ2_SEC_CLIMAX     15u

#define CHQ2_TRK_LEAD       16u
#define CHQ2_TRK_HARM       17u
#define CHQ2_TRK_BASS       18u
#define CHQ2_TRK_DRUM       19u

#define CHQ2_CHORD_BASE     20u
#define CHQ2_N_CHORDS       36u

#define CHQ2_ARP_BASE       56u
#define CHQ2_N_ARP          8u

#define CHQ2_REST           64u
#define CHQ2_PITCH_BASE     65u
#define CHQ2_PITCH_MIN_MIDI 36u

#define CHQ2_DRUM_BASE      125u
#define CHQ2_N_DRUM         16u

#define CHQ2_DUR_BASE       141u
#define CHQ2_DUR_FX_BASE    157u
#define CHQ2_N_DUR_FX       32u
#define CHQ2_ENERGY_BASE    189u

#define CHQ2_N_TEMPS        4u
#define CHQ2_TOP_K          16u
#define CHQ2_MAX_BAR_TOKS   112u

/* Synth banks matching chip_synth.js / ARC_PHRASES */
typedef enum {
    CHIP_BANK_PWM1975 = 0,
    CHIP_BANK_ARCADE1994,
    CHIP_BANK_SAW2029,
    CHIP_BANK_LSD,
    CHIP_BANK_VELVET
} ChipBankId;

typedef struct {
    const char *name;
    uint8_t arp_root;
    uint8_t n_intervals;
    uint8_t intervals[4];
} Chq2ChordInfo;

/* Compact decoded 16-row polyphonic bar (~128 B) passed from Core 0 -> Core 1 */
typedef struct {
    uint8_t  lead_rows[32];    /* 16 rows x (midi/0x00=hold/0x01=rest, fx_byte) */
    uint8_t  counter_rows[32]; /* 16 rows x (midi/0x00=hold/0x01=rest, fx_byte) */
    uint8_t  bass_rows[16];    /* bit7=accent, bits0..6=midi/0x00/0x01 */
    uint8_t  drum_rows[16];    /* S-DSP bitmask: K=1,S=2,CH=4,OH=8,CR=16,TH=32,TM=64,TL=128 */
    uint8_t  chord_idx;        /* 0..35 */
    uint8_t  arp_mode;         /* 0..7 */
    uint8_t  sec_idx;          /* 0..5 */
    uint8_t  arc_idx;          /* 0..7 */
    uint8_t  bank_id;          /* ChipBankId */
    uint8_t  style_idx;        /* 0=KEYGEN, 1=NES, 2=DEMO */
    uint8_t  mode_idx;         /* 0=MINOR, 1=MAJOR */
    uint8_t  flags;            /* bit0=hasHarm, bit1=hasBass, bit2=hasDrum, bit3=echoEn,
                                  bit4=crashR0, bit5=stabR0, bit6=lowpass, bit7=arpOct12 */
    uint8_t  tokens_emitted;
    uint8_t  bar_in_song;      /* 0..31 */
    uint16_t song_num;
} Chq2Bar;

#define CHQ2_BAR_HAS_HARM   0x01u
#define CHQ2_BAR_HAS_BASS   0x02u
#define CHQ2_BAR_HAS_DRUM   0x04u
#define CHQ2_BAR_ECHO_EN    0x08u
#define CHQ2_BAR_CRASH_R0   0x10u
#define CHQ2_BAR_STAB_R0    0x20u
#define CHQ2_BAR_LOWPASS    0x40u
#define CHQ2_BAR_ARP_OCT12  0x80u

/* INT8 KV-Cached Transformer state (~202 KB SRAM total for 192-tok context) */
typedef struct {
    int8_t  __attribute__((aligned(4))) k_cache[CHQ2_N_LAYERS][CHQ2_MAX_CTX][CHQ2_D_MODEL];
    int8_t  __attribute__((aligned(4))) v_cache[CHQ2_N_LAYERS][CHQ2_MAX_CTX][CHQ2_D_MODEL];
    float   k_scale[CHQ2_N_LAYERS][CHQ2_MAX_CTX];
    float   v_scale[CHQ2_N_LAYERS][CHQ2_MAX_CTX];

    /* Scratch activations (~4 KB) */
    float   x[CHQ2_D_MODEL];
    float   h[CHQ2_D_MODEL];
    float   q[CHQ2_D_MODEL];
    float   k[CHQ2_D_MODEL];
    float   v[CHQ2_D_MODEL];
    float   att_out[CHQ2_D_MODEL];
    float   proj[CHQ2_D_MODEL];
    float   gate[CHQ2_D_FF];
    float   up[CHQ2_D_FF];
    float   scores[CHQ2_MAX_CTX];
    float   logits[CHQ2_VOCAB_SIZE];
    int32_t xq_buf[CHQ2_D_FF]; /* Pre-quantized int32 activations for fast M0+ muls */

    uint16_t pos;
} Chq2TransformerState;

typedef struct {
    Chq2TransformerState tf;

    uint16_t seed_u16;
    uint32_t rng;
    uint8_t  style_idx;      /* 0=KEYGEN, 1=NES, 2=DEMO */
    uint8_t  mode_idx;       /* 0=MINOR, 1=MAJOR */
    uint8_t  temp_idx;       /* 0..3 */
    uint8_t  prompt[4];
    uint8_t  cur_tok;

    uint8_t  hook_a_toks[CHQ2_MAX_BAR_TOKS];
    uint8_t  hook_a_len;
    uint8_t  last_bar_toks[CHQ2_MAX_BAR_TOKS];
    uint8_t  last_bar_len;

    int16_t  last_lead_pitch_tok;
    uint8_t  consec_same_lead;
    uint32_t global_bar_idx;
    uint16_t song_num;
    uint32_t total_tokens;
    uint32_t compact_count;
} Chq2Session;

extern const Chq2ChordInfo CHQ2_CHORDS[CHQ2_N_CHORDS];
extern const char * const CHQ2_STYLE_NAMES[4];
extern const char * const CHQ2_MODE_NAMES[2];
extern const char * const CHQ2_SEC_NAMES[6];
extern const char * const CHQ2_ARP_NAMES[CHQ2_N_ARP];
extern const char * const CHQ2_TEMP_NAMES[CHQ2_N_TEMPS];
extern const float        CHQ2_TEMPERATURES[CHQ2_N_TEMPS];

/* Initialize a CHQ2-S song session (style_opt: -1=auto, 0=KEYGEN, 1=NES, 2=DEMO;
   mode_opt: -1=auto, 0=MINOR, 1=MAJOR) */
void chq2_session_init(
    Chq2Session *sess,
    uint16_t seed_u16,
    int style_opt,
    int mode_opt,
    uint8_t temp_idx,
    uint16_t song_num
);

/* Single-step KV-cached forward pass (exposed for parity testing) */
const float *chq2_forward_step(
    Chq2TransformerState *tf,
    uint8_t tok_id,
    bool compute_logits,
    uint32_t logit_lo,
    uint32_t logit_hi
);

/* Compose one complete 16-row polyphonic bar (fast_compact skips hook replay if buffer is low) */
void chq2_generate_bar(Chq2Session *sess, Chq2Bar *out_bar, bool fast_compact);

#endif /* CHQ2_ENGINE_H */
