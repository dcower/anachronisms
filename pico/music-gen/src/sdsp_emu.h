#ifndef SDSP_EMU_H
#define SDSP_EMU_H

#include <stdint.h>
#include <stddef.h>
#include "smus_engine.h"
#include "smus_assets.h"

#define SDSP_SAMPLE_RATE       32000u
#define SDSP_TICK_SAMPLES      128u   /* 32000 Hz / 250 Hz = 128 samples/tick exact */
#define SDSP_NUM_VOICES        8u
#define SDSP_ECHO_MAX_SAMPLES  3072u  /* EDL=6 -> 6 * 512 = 3072 stereo frames (96 ms) */

typedef enum {
    SDSP_ENV_OFF = 0,
    SDSP_ENV_ATTACK,
    SDSP_ENV_DECAY,
    SDSP_ENV_SUSTAIN,
    SDSP_ENV_RELEASE
} SdspEnvPhase;

typedef enum {
    SDSP_ECHO_STYLE = 0,
    SDSP_ECHO_CATHEDRAL = 1,
    SDSP_ECHO_OFF = 2
} SdspEchoMode;

typedef struct {
    const int16_t *pcm;
    uint32_t total_samples;
    uint32_t loop_start;
    uint32_t loop_len;
    uint32_t pos_fp;      /* 20.12 fixed point sample index */
    uint16_t pitch;       /* 14-bit S-DSP VxPITCH (4096 = 1.0x @ 32 kHz) */
    int8_t   vol_l;       /* 0..127 */
    int8_t   vol_r;       /* 0..127 */
    uint8_t  loop;
    uint8_t  srcn;
    uint8_t  adsr1;
    uint8_t  adsr2;
    uint8_t  active;
    uint8_t  env_phase;   /* SdspEnvPhase */
    int16_t  env_level;   /* 0..2047 (11-bit S-DSP hardware envelope) */
    uint16_t env_counter;
} SdspVoice;

typedef struct {
    const uint8_t *model_bin;

    /* Decoded 30-instrument multi-cycle BRR soundfont in SRAM (~131 KB) */
    int16_t soundfont_pcm[SMUS_SOUNDFONT_TOTAL_SAMPLES];

    /* Double-buffered live AI BRR vocal patches (SRCN 30 / 31) */
    int16_t ai_pcm[2][SMUS_AI_PCM_SAMPLES];

    /* Double-buffered bar packets (A / B ping-pong across cores) */
    SmusBarPacket bar_buf[2];
    volatile uint8_t bar_ready[2];
    volatile uint8_t active_buf;

    /* Live user controls (safe to update from Core 0 / Grove / USB serial) */
    volatile uint8_t mute_mask;   /* bit0=Lead, bit1=Bass, bit2=Chord, bit3=Drum, bit4=Choir */
    volatile uint8_t echo_mode;   /* SdspEchoMode */
    volatile int8_t  transpose;   /* -5..+7 semitones */
    volatile uint8_t paused;      /* 0=playing, 1=paused */
    volatile uint8_t master_vol;  /* 0..128 (default 96) */

    /* Live status telemetry (readable from Core 0 for OLED/LCD/LED/Serial) */
    volatile uint8_t  playing;
    volatile uint8_t  cur_step;      /* 0..7 */
    volatile uint8_t  active_style;  /* 0..7 */
    volatile uint8_t  active_section;/* 0..3 */
    volatile uint8_t  active_chord;  /* 0..15 */
    volatile uint8_t  active_timbre; /* 0..7 */
    volatile uint8_t  active_bpm;
    volatile uint8_t  voice_trig_mask; /* latched per step for LED/VU */
    volatile uint32_t bar_count;
    volatile uint32_t underrun_count;
    volatile uint32_t step_counter;

    /* Internal sequencer state (owned by Core 1 audio thread) */
    uint8_t  seq_step;     /* 0..8 */
    uint8_t  tick_acc;
    uint8_t  step_ticks;
    uint8_t  half_step;
    uint8_t  dyn_scale;
    uint8_t  ai_role;
    uint8_t  ai_slot;      /* 0 or 1 -> SRCN 30 or 31 */
    uint8_t  last_style;
    uint8_t  last_echo_mode;

    /* Expressive 16th-note Lead & Choir Swell state */
    uint8_t  lead_act;
    uint8_t  lead_midi;
    uint8_t  lead_expr;
    uint8_t  lead_age;
    uint8_t  grace_done;
    uint8_t  vib_div;
    uint8_t  vib_phase;
    uint8_t  slide_act;
    uint8_t  slide_div;
    uint16_t lead_tgt_pitch;
    uint16_t lead_cur_pitch;
    uint16_t lead_prv_pitch;
    uint8_t  choir_sw_v;
    uint8_t  choir_tgt;
    uint8_t  choir_div;

    /* 8 S-DSP voices */
    SdspVoice voices[SDSP_NUM_VOICES];

    /* Sony S-DSP Stereo 8-Tap FIR Echo Engine */
    int16_t  echo_buf_l[SDSP_ECHO_MAX_SAMPLES];
    int16_t  echo_buf_r[SDSP_ECHO_MAX_SAMPLES];
    int16_t  fir_hist_l[8];
    int16_t  fir_hist_r[8];
    uint8_t  fir_idx;
    uint16_t echo_pos;
    uint16_t echo_len;     /* 512..3072 */
    int8_t   echo_fb;
    int8_t   echo_vol_l;
    int8_t   echo_vol_r;
    uint8_t  echo_on_mask; /* EON */

    /* Subtle 1-pole S-DSP Gaussian warmth LPF state */
    int32_t  lp_l;
    int32_t  lp_r;

    /* Sample counter within current 250 Hz tick (0..127) */
    uint32_t tick_sample_rem;
} SdspEmu;

/* Initialize emulator & decode the entire 30-instrument BRR soundfont into SRAM */
void sdsp_init(SdspEmu *emu, const uint8_t *model_bin);

/* Submit a composed bar into slot (0 or 1). Returns 1 on success, 0 if slot still busy. */
int sdsp_submit_bar(SdspEmu *emu, uint8_t slot, const SmusBarPacket *pkt);

/* Check which bar slot (0 or 1) is free for Core 0 to compose into, or -1 if both full */
int sdsp_next_free_slot(const SdspEmu *emu);

/* Reset playback cleanly (e.g., on seed reset) */
void sdsp_reset_stream(SdspEmu *emu);

/* Render `n_frames` interleaved stereo int16 samples (out_lr has 2 * n_frames int16s) */
void sdsp_render_stereo(SdspEmu *emu, int16_t *out_lr, size_t n_frames);

#endif /* SDSP_EMU_H */
