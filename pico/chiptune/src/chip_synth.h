#ifndef CHIP_SYNTH_H
#define CHIP_SYNTH_H

#include <stdint.h>
#include <stddef.h>
#include "chq2_engine.h"

#define CHIP_SAMPLE_RATE      32000u
#define CHIP_NUM_VOICES       10u
#define CHIP_BAR_RING_SIZE    4u   /* Power of 2: 4 bars (~7 s) buffered ahead */
#define CHIP_ECHO_MAX_SAMPLES 3072u /* 96 ms @ 32 kHz stereo = 12 KB SRAM */

typedef enum {
    CHIP_ECHO_SLAPBACK = 0,
    CHIP_ECHO_DEEP     = 1,
    CHIP_ECHO_DRY      = 2
} ChipEchoMode;

typedef struct {
    const int16_t *pcm16;
    const int8_t  *pcm8;
    uint32_t total_samples;
    uint32_t loop_start;
    uint32_t loop_len;
    uint32_t pos_fp;      /* 20.12 fixed point */
    uint32_t rate_fp;     /* Q12 playback rate (4096 = 1.0x @ 32 kHz) */
    uint32_t target_rate; /* For portamento slide & vibrato center */
    uint8_t  loop;
    uint8_t  active;
    uint8_t  is_noise;    /* 1 = 15-bit LFSR chip noise voice */
    uint8_t  is_i8;       /* 1 = read pcm8 << 7 (SRAM drum), 0 = read pcm16 */
    uint8_t  vol_l;       /* 0..127 */
    uint8_t  vol_r;       /* 0..127 */
    uint8_t  echo_send;   /* 0..127 */

    /* Simple crisp tracker envelope (Q12: 0..4095) */
    int32_t  env;
    int32_t  env_decay;   /* per-tick decay or sustain level */
    uint16_t ticks_left;  /* note gate duration in tracker ticks */
    uint8_t  releasing;

    /* Tracker FX state */
    uint8_t  slide_active;
    uint8_t  vib_depth;   /* 0 = off, else semitone-fraction scale */
    uint8_t  vib_delay;   /* ticks before vibrato onset */
    uint8_t  vib_phase;   /* 0..15 */
    uint8_t  retrig_period;
    uint8_t  retrig_cnt;

    /* 60 Hz chord trill arp state (Voice 2) */
    uint8_t  arp_trill_len;
    uint32_t arp_rates[3];
    uint8_t  arp_tick;
} ChipVoice;

typedef struct {
    uint8_t delay_rows;
    uint8_t midi;
    uint8_t srcn;
    uint8_t dur_ticks;
    uint8_t vol;
} FakeEchoSlot;

typedef struct {
    /* 100% SRAM-resident Chip Soundfont (19.6 KB -> ZERO Core 1 Flash reads!) */
    int16_t      sf_wave[CHIP_SF_WAVE_SAMP];
    int8_t       sf_drum[CHIP_SF_DRUM_SAMP];
    ChipInstMeta sf_meta[CHIP_SF_NUM_INST];
    uint16_t     midi_rate_500[CHIP_MIDI_COUNT];

    /* 4-bar lock-free ring buffer (Core 0 writes -> Core 1 reads) */
    Chq2Bar  bar_ring[CHIP_BAR_RING_SIZE];
    volatile uint32_t ring_write;
    volatile uint32_t ring_read;

    /* Live user controls */
    volatile uint8_t  mute_mask;   /* bit0=Lead, bit1=Harm, bit2=Arp, bit3=Bass, bit4=Drums */
    volatile uint8_t  echo_mode;   /* ChipEchoMode */
    volatile int8_t   transpose;   /* -5..+7 semitones */
    volatile uint8_t  bpm;         /* 100..160 (default 132) */
    volatile uint8_t  paused;
    volatile uint8_t  master_vol;  /* 0..128 (default 116) */

    /* Live telemetry for OLED / LCD / LED / Serial */
    volatile uint8_t  playing;
    volatile uint8_t  cur_row;     /* 0..15 */
    volatile uint8_t  active_style;
    volatile uint8_t  active_mode;
    volatile uint8_t  active_chord;
    volatile uint8_t  active_arp;
    volatile uint8_t  active_sec;
    volatile uint8_t  active_bar_in_song;
    volatile uint16_t active_song_num;
    volatile uint8_t  voice_trig_mask;
    volatile uint32_t bars_played;
    volatile uint32_t underrun_count;
    volatile uint32_t row_counter;

    /* Internal sequencer state (Core 1) */
    Chq2Bar  cur_bar;
    uint8_t  has_bar;
    uint8_t  row_idx;        /* 0..16 */
    uint8_t  tick_in_row;    /* 0..5 */
    uint32_t tick_sample_rem;
    uint32_t lead_step_cnt;
    uint8_t  last_lead_midi;
    uint8_t  last_harm_midi;

    FakeEchoSlot fake_echo[4];

    /* 10 synth voices */
    ChipVoice voices[CHIP_NUM_VOICES];
    uint16_t  noise_lfsr;
    int32_t   noise_hp_prev;

    /* Stereo Slapback / Deep Echo ring buffer (~12 KB) */
    int16_t  echo_l[CHIP_ECHO_MAX_SAMPLES];
    int16_t  echo_r[CHIP_ECHO_MAX_SAMPLES];
    uint16_t echo_pos_l;
    uint16_t echo_pos_r;
    int32_t  echo_lp_l;
    int32_t  echo_lp_r;

    /* Master lowpass (11.5 kHz normal, ~1.8 kHz breakdown) */
    int32_t  lp_l;
    int32_t  lp_r;
    uint8_t  lowpass_active;
} ChipSynth;

void chip_synth_init(ChipSynth *syn);
void chip_synth_reset(ChipSynth *syn);

/* Ring buffer helpers (Core 0 producer) */
uint32_t chip_synth_ring_count(const ChipSynth *syn);
int      chip_synth_push_bar(ChipSynth *syn, const Chq2Bar *bar);

/* Render `n_frames` interleaved stereo int16 samples @ 32 kHz (Core 1 consumer) */
void chip_synth_render_stereo(ChipSynth *syn, int16_t *out_lr, size_t n_frames);

#endif /* CHIP_SYNTH_H */
