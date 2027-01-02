#ifndef SMUS_ENGINE_H
#define SMUS_ENGINE_H

#include <stdint.h>
#include <stddef.h>

#define SMUS_N_LAYERS        2
#define SMUS_D_MODEL         64
#define SMUS_D_FF            64
#define SMUS_M_OUT           96
#define SMUS_N_STYLES        8
#define SMUS_N_SECTIONS      4
#define SMUS_N_PHRASE_POS    4
#define SMUS_STYLE_TOK_BASE  96
#define SMUS_SECTION_TOK_BASE 104
#define SMUS_POS_TOK_BASE    108
#define SMUS_VOCAB_SIZE      112
#define SMUS_TOKENS_PER_BAR  30
#define SMUS_STEPS_PER_BAR   8
#define SMUS_TOP_K           8
#define SMUS_N_TEMPS         4
#define SMUS_N_AI_TIMBRES    8
#define SMUS_ARC_LEN         16
#define SMUS_MIDI_BASE       40
#define SMUS_N_PITCHES       48
#define SMUS_AI_BRR_BYTES    72
#define SMUS_AI_PCM_SAMPLES  128

/* Fixed offsets inside music_llm.bin (22,006 B = 0x55F6) */
#define SMUS_OFF_CHORD_NOTES    0x0040u
#define SMUS_OFF_ARP_PATTERNS   0x0070u
#define SMUS_OFF_DRUM_BEATS     0x00B0u
#define SMUS_OFF_SLOT_BOUNDS    0x00C0u
#define SMUS_OFF_FORMANT_TABLES 0x0100u
#define SMUS_OFF_BREATH_LFO     0x0140u
#define SMUS_OFF_SONG_ARC_SEC   0x0148u
#define SMUS_OFF_SONG_ARC_POS   0x0158u
#define SMUS_OFF_CHORD_ROOT_PC  0x0168u
#define SMUS_OFF_SIN128         0x0180u
#define SMUS_OFF_SIGMOID        0x0200u
#define SMUS_OFF_TANH           0x0300u
#define SMUS_OFF_EXP            0x0400u
#define SMUS_OFF_STYLE_META     0x0800u
#define SMUS_OFF_SDSP_PITCH     0x0880u
#define SMUS_OFF_DYN_VOL        0x08E0u
#define SMUS_OFF_EMB            0x0900u
#define SMUS_OFF_LAYERS         0x2500u
#define SMUS_OFF_LM_HEAD        0x4F94u

typedef struct {
    uint8_t  bpm;
    uint8_t  ticks_250hz;
    uint8_t  lead_patch;
    uint8_t  bass_patch;
    uint8_t  chord_patch;
    uint8_t  echo_fb;
    uint8_t  echo_delay;
    uint8_t  echo_vol;
    uint8_t  lead_vol;
    uint8_t  bass_vol;
    uint8_t  chord_vol;
    uint8_t  drum_vol;
    uint16_t accent_bgr555;
    uint16_t bg_bgr555;
} SmusStyleMeta;

typedef struct {
    int8_t   h[SMUS_N_LAYERS][SMUS_D_MODEL];
    uint16_t rng;
    uint32_t bar_index;
} SmusSession;

typedef struct {
    uint8_t  tokens[SMUS_TOKENS_PER_BAR];
    uint8_t  style_id;
    uint8_t  section_id;
    uint8_t  phrase_pos;
    uint8_t  ai_timbre_id;
    uint32_t bar_index;
    uint8_t  ai_brr[SMUS_AI_BRR_BYTES];
    int16_t  ai_pcm[SMUS_AI_PCM_SAMPLES];
} SmusBarPacket;

extern const char * const SMUS_STYLE_NAMES[SMUS_N_STYLES];
extern const char * const SMUS_SECTION_SHORT[SMUS_N_SECTIONS];
extern const char * const SMUS_TEMP_NAMES[SMUS_N_TEMPS];
extern const char * const SMUS_CHORD_NAMES[16];
extern const char * const SMUS_AI_TIMBRE_SHORT[SMUS_N_AI_TIMBRES];

uint16_t smus_crc16_ccitt(const uint8_t *data, size_t len);
uint16_t smus_state_crc16(const SmusSession *sess);
uint16_t smus_lfsr_next(uint16_t rng);

/* Read style metadata directly from music_llm.bin in Flash */
void smus_get_style_meta(const uint8_t *model_bin, uint8_t style_id, SmusStyleMeta *out);
uint16_t smus_get_sdsp_pitch(const uint8_t *model_bin, int midi);
uint8_t smus_get_arc_section(const uint8_t *model_bin, uint32_t bar_index);
uint8_t smus_get_arc_pos(const uint8_t *model_bin, uint32_t bar_index);

/* Initialize persistent-state composer session */
void smus_init_session(SmusSession *sess, uint16_t seed_u16);

/* Engine A: Generate one 30-token bar with persistent hidden state */
void smus_generate_bar(
    const uint8_t *model_bin,
    uint8_t style_id,
    uint8_t section_id,
    uint8_t phrase_pos,
    uint8_t temp_idx,
    SmusSession *sess,
    uint8_t out_tokens[SMUS_TOKENS_PER_BAR]
);

/* Engine B: Pure-integer 128-sample formant synth + 72-byte Sony BRR encoder */
void smus_synth_ai_brr_patch(
    const uint8_t *model_bin,
    uint8_t timbre_id,
    uint32_t bar_idx,
    uint8_t out_brr[SMUS_AI_BRR_BYTES]
);

/* Exact Sony S-DSP 4-filter integer BRR decoder (9 bytes -> 16 signed 15-bit samples) */
size_t smus_decode_brr(
    const uint8_t *brr_bytes,
    size_t brr_len,
    int16_t *out_pcm
);

/* Convenience helper: compose next macro-arc bar + live AI BRR vocal patch */
void smus_compose_next_bar(
    const uint8_t *model_bin,
    SmusSession *sess,
    uint8_t style_id,
    uint8_t temp_idx,
    SmusBarPacket *out_pkt
);

#endif /* SMUS_ENGINE_H */
