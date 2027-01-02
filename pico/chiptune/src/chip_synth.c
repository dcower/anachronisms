#include "chip_synth.h"
#include "chq2_assets.h"
#include <string.h>

#ifdef PICO_RP2040
#include "pico.h"
#define SYNTH_SRAM_FUNC(x) __not_in_flash_func(x)
#define SYNTH_SRAM_DATA    __not_in_flash("synth_lut")
#else
#define SYNTH_SRAM_FUNC(x) x
#define SYNTH_SRAM_DATA
#endif

/* Keep small Core 1 lookup tables in SRAM so Core 1 makes ZERO Flash reads! */
static const int8_t SYNTH_SRAM_DATA s_vib_lut[16] = {
    0, 8, 16, 20, 22, 20, 16, 8, 0, -8, -16, -20, -22, -20, -16, -8
};

static uint8_t s_chord_arp_root[CHQ2_N_CHORDS];
static uint8_t s_chord_n_iv[CHQ2_N_CHORDS];
static uint8_t s_chord_iv[CHQ2_N_CHORDS][4];

static inline int16_t clamp_i16(int32_t x) {
    if (x > 32767) return 32767;
    if (x < -32768) return -32768;
    return (int16_t)x;
}

static uint32_t SYNTH_SRAM_FUNC(midi_to_rate_q12)(const ChipSynth *syn, int midi, uint16_t native_hz) {
    if (midi < (int)CHIP_MIDI_MIN) midi = (int)CHIP_MIDI_MIN;
    if (midi >= (int)(CHIP_MIDI_MIN + CHIP_MIDI_COUNT)) {
        midi = (int)(CHIP_MIDI_MIN + CHIP_MIDI_COUNT - 1u);
    }
    uint32_t r500 = syn->midi_rate_500[midi - (int)CHIP_MIDI_MIN];
    if (native_hz == 1000u) return r500 >> 1;
    return r500;
}

static uint8_t SYNTH_SRAM_FUNC(lead_srcn_for_bank)(uint8_t bank, uint32_t step) {
    static const uint8_t SYNTH_SRAM_DATA pwm_seq[8] = { 2, 3, 4, 5, 6, 5, 4, 3 };
    static const uint8_t SYNTH_SRAM_DATA lsd_seq[8] = { 0, 2, 5, 7, 4, 1, 6, 3 };
    if (bank == CHIP_BANK_PWM1975)    return pwm_seq[step & 7u];
    if (bank == CHIP_BANK_ARCADE1994) return (step & 1u) ? 5u : 3u;
    if (bank == CHIP_BANK_SAW2029)    return 8u;
    if (bank == CHIP_BANK_LSD)        return lsd_seq[step & 7u];
    if (bank == CHIP_BANK_VELVET)     return 9u;
    return 3u;
}

static uint8_t SYNTH_SRAM_FUNC(measure_dur_rows)(const uint8_t *rows2, uint8_t start_row) {
    uint8_t d = 1u;
    while ((start_row + d) < 16u && rows2[(start_row + d) * 2u] == 0x00u) {
        d++;
    }
    return d;
}

static void SYNTH_SRAM_FUNC(trigger_pitched)(
    ChipSynth *syn,
    uint8_t v_idx,
    uint8_t srcn,
    int midi,
    uint16_t dur_ticks,
    uint8_t vol_l,
    uint8_t vol_r,
    uint8_t echo_send,
    uint8_t pluck
) {
    if (srcn >= CHIP_SF_NUM_INST) srcn = 3u;
    const ChipInstMeta *m = &syn->sf_meta[srcn];
    ChipVoice *v = &syn->voices[v_idx];
    memset(v, 0, sizeof(*v));

    v->pcm16         = syn->sf_wave + m->pcm_offset;
    v->pcm8          = NULL;
    v->is_i8         = 0u;
    v->total_samples = m->total_samples;
    v->loop_start    = m->loop_sample;
    v->loop_len      = (uint32_t)(m->total_samples - m->loop_sample);
    v->loop          = m->loop;
    v->rate_fp       = midi_to_rate_q12(syn, midi, m->native_hz);
    v->target_rate   = v->rate_fp;
    v->vol_l         = vol_l;
    v->vol_r         = vol_r;
    v->echo_send     = echo_send;
    v->env           = 4095;
    v->env_decay     = pluck ? 240 : 40;
    v->ticks_left    = dur_ticks > 0u ? dur_ticks : 1u;
    v->active        = 1u;
}

static void SYNTH_SRAM_FUNC(trigger_oneshot)(
    ChipSynth *syn,
    uint8_t v_idx,
    uint8_t srcn,
    uint32_t rate_mul_q12,
    uint8_t vol_l,
    uint8_t vol_r,
    uint8_t echo_send
) {
    if (srcn >= CHIP_SF_NUM_INST) return;
    const ChipInstMeta *m = &syn->sf_meta[srcn];
    ChipVoice *v = &syn->voices[v_idx];
    memset(v, 0, sizeof(*v));

    v->is_i8 = m->is_i8;
    if (m->is_i8) {
        v->pcm8  = syn->sf_drum + m->pcm_offset;
        v->pcm16 = NULL;
    } else {
        v->pcm16 = syn->sf_wave + m->pcm_offset;
        v->pcm8  = NULL;
    }
    v->total_samples = m->total_samples;
    v->loop          = 0u;
    v->rate_fp       = ((uint32_t)m->base_rate_q12 * rate_mul_q12) >> 12;
    v->target_rate   = v->rate_fp;
    v->vol_l         = vol_l;
    v->vol_r         = vol_r;
    v->echo_send     = echo_send;
    v->env           = 4095;
    v->env_decay     = 0;
    v->ticks_left    = 200u;
    v->active        = 1u;
}

static void SYNTH_SRAM_FUNC(trigger_noise)(
    ChipSynth *syn,
    uint16_t dur_ticks,
    uint8_t vol_l,
    uint8_t vol_r,
    uint8_t echo_send
) {
    ChipVoice *v = &syn->voices[9];
    memset(v, 0, sizeof(*v));
    v->is_noise   = 1u;
    v->vol_l      = vol_l;
    v->vol_r      = vol_r;
    v->echo_send  = echo_send;
    v->env        = 4095;
    v->env_decay  = 900;
    v->ticks_left = dur_ticks;
    v->active     = 1u;
}

static void SYNTH_SRAM_FUNC(apply_tracker_fx)(
    const ChipSynth *syn,
    ChipVoice *v,
    uint8_t fx,
    uint8_t dur_rows,
    int cur_midi,
    uint8_t prev_midi,
    uint16_t native_hz
) {
    uint8_t hi = fx & 0xF0u;
    uint8_t lo = fx & 0x0Fu;
    if (hi == 0xE0u) {
        uint16_t cut = (uint16_t)((v->ticks_left * 52u) / 100u);
        if (cut < 2u) cut = 2u;
        v->ticks_left = cut;
    } else if (hi == 0x40u) {
        v->vib_depth = (uint8_t)(lo > 0u ? lo : 4u);
        v->vib_delay = 0u;
    } else if (hi == 0x30u && prev_midi >= 0x20u && prev_midi != (uint8_t)cur_midi) {
        v->rate_fp = midi_to_rate_q12(syn, prev_midi, native_hz);
        v->slide_active = 1u;
    } else if (hi == 0x90u) {
        v->retrig_period = (uint8_t)(lo >= 2u ? lo : 2u);
        v->retrig_cnt = 0u;
    } else if (dur_rows >= 4u) {
        v->vib_depth = 3u;
        v->vib_delay = 6u;
    }
}

static void SYNTH_SRAM_FUNC(play_row)(ChipSynth *syn) {
    const Chq2Bar *bar = &syn->cur_bar;
    uint8_t row = syn->row_idx & 15u;
    int trans = (int)syn->transpose;
    uint8_t bank = bar->bank_id;
    uint8_t mutes = syn->mute_mask;
    uint8_t trig = 0u;

    syn->cur_row = row;
    syn->row_counter++;
    syn->lowpass_active = (bar->flags & CHQ2_BAR_LOWPASS) ? 1u : 0u;

    uint8_t dm = (bar->flags & CHQ2_BAR_HAS_DRUM) ? bar->drum_rows[row] : 0u;
    uint8_t is_kick = (dm & 0x01u) ? 1u : 0u;
    uint8_t duck_num = is_kick ? 90u : 128u;

    /* 1. Voice 0: Lead */
    if (mutes & 0x01u) {
        uint8_t n = bar->lead_rows[row * 2u];
        uint8_t fx = bar->lead_rows[row * 2u + 1u];
        if (n == 0x01u) {
            syn->voices[0].releasing = 1u;
        } else if (n >= 0x20u) {
            uint8_t dur_rows = measure_dur_rows(bar->lead_rows, row);
            int midi = (int)n + trans;
            uint8_t srcn = lead_srcn_for_bank(bank, syn->lead_step_cnt++);
            uint8_t base_v = (bank == CHIP_BANK_SAW2029) ? 74u : (bank == CHIP_BANK_VELVET ? 86u : 80u);
            uint8_t vl = (uint8_t)((base_v * 110u) >> 7);
            trigger_pitched(syn, 0u, srcn, midi, (uint16_t)(dur_rows * 6u), vl, base_v, 40u, 0u);
            apply_tracker_fx(syn, &syn->voices[0], fx, dur_rows, midi, syn->last_lead_midi, syn->sf_meta[srcn].native_hz);
            syn->last_lead_midi = (uint8_t)(midi & 0x7Fu);
            trig |= 0x01u;

            if ((bar->flags & CHQ2_BAR_ECHO_EN) && !(bar->flags & CHQ2_BAR_HAS_HARM)) {
                for (int i = 0; i < 4; i++) {
                    if (syn->fake_echo[i].delay_rows == 0u) {
                        syn->fake_echo[i].delay_rows = 3u;
                        syn->fake_echo[i].midi = (uint8_t)(midi & 0x7Fu);
                        syn->fake_echo[i].srcn = srcn;
                        uint16_t dt = (uint16_t)(dur_rows * 6u);
                        syn->fake_echo[i].dur_ticks = dt > 24u ? 24u : (uint8_t)dt;
                        syn->fake_echo[i].vol = (uint8_t)(base_v >> 1);
                        break;
                    }
                }
            }
        }
    }

    for (int i = 0; i < 4; i++) {
        if (syn->fake_echo[i].delay_rows > 0u) {
            syn->fake_echo[i].delay_rows--;
            if (syn->fake_echo[i].delay_rows == 0u && (mutes & 0x02u)) {
                uint8_t v = syn->fake_echo[i].vol;
                trigger_pitched(syn, 1u, syn->fake_echo[i].srcn, syn->fake_echo[i].midi,
                                syn->fake_echo[i].dur_ticks, (uint8_t)(v >> 1), v, 48u, 0u);
                trig |= 0x02u;
            }
        }
    }

    /* 2. Voice 1: Learned Harmony */
    if ((mutes & 0x02u) && (bar->flags & CHQ2_BAR_HAS_HARM)) {
        uint8_t cn = bar->counter_rows[row * 2u];
        uint8_t cfx = bar->counter_rows[row * 2u + 1u];
        if (cn == 0x01u) {
            syn->voices[1].releasing = 1u;
        } else if (cn >= 0x20u) {
            uint8_t cd = measure_dur_rows(bar->counter_rows, row);
            int cmidi = (int)cn + trans;
            uint8_t csrcn = (bank == CHIP_BANK_SAW2029) ? 8u : (bank == CHIP_BANK_VELVET ? 9u : 5u);
            uint8_t cv = (uint8_t)((62u * duck_num) >> 7);
            trigger_pitched(syn, 1u, csrcn, cmidi, (uint16_t)(cd * 6u), (uint8_t)((cv * 72u) >> 7), cv, 40u, 0u);
            apply_tracker_fx(syn, &syn->voices[1], cfx, cd, cmidi, syn->last_harm_midi, syn->sf_meta[csrcn].native_hz);
            syn->last_harm_midi = (uint8_t)(cmidi & 0x7Fu);
            trig |= 0x02u;
        }
    }

    /* 3. Voices 2..4: 8-Mode Keygen Arpeggiator */
    if ((mutes & 0x04u) && bar->arp_mode > 0u) {
        uint8_t cidx = bar->chord_idx % CHQ2_N_CHORDS;
        int root_m = (int)s_chord_arp_root[cidx] + trans + ((bar->flags & CHQ2_BAR_ARP_OCT12) ? 12 : 0);
        if (root_m < 60) root_m += 12;
        uint8_t arp_srcn = (bank == CHIP_BANK_VELVET) ? 9u : 1u;
        uint8_t arp_duck = is_kick ? 104u : 128u;
        uint8_t mode = bar->arp_mode;
        uint8_t n_ivs_raw = s_chord_n_iv[cidx];
        const uint8_t *ivs = s_chord_iv[cidx];

        if (mode == 1u || mode == 2u) {
            if (!(mode == 2u && (row & 1u))) {
                uint8_t v = (uint8_t)((72u * arp_duck) >> 7);
                uint16_t dt = (mode == 1u) ? 5u : 6u;
                trigger_pitched(syn, 2u, arp_srcn, root_m, dt, v, (uint8_t)((v * 76u) >> 7), 16u, 0u);
                uint8_t n_ivs = n_ivs_raw >= 3u ? 3u : n_ivs_raw;
                syn->voices[2].arp_trill_len = n_ivs;
                for (uint8_t k = 0; k < n_ivs; k++) {
                    syn->voices[2].arp_rates[k] = midi_to_rate_q12(syn, root_m + ivs[k], syn->sf_meta[arp_srcn].native_hz);
                }
                syn->voices[2].arp_tick = 0u;
                trig |= 0x04u;
            }
        } else if (mode == 3u || mode == 4u || mode == 5u || mode == 7u) {
            uint8_t pat[8];
            uint8_t plen = 4u;
            uint8_t iv1 = n_ivs_raw > 1u ? ivs[1] : 4u;
            uint8_t iv2 = n_ivs_raw > 2u ? ivs[2] : 7u;
            if (mode == 3u) {
                pat[0] = 0; pat[1] = iv1; pat[2] = iv2; pat[3] = 12; plen = 4u;
            } else if (mode == 4u) {
                pat[0] = 0; pat[1] = iv1; pat[2] = iv2; pat[3] = 12; pat[4] = iv2; pat[5] = iv1; plen = 6u;
            } else if (mode == 5u) {
                pat[0] = 0; pat[1] = 12; plen = 2u;
            } else {
                pat[0] = 12; pat[1] = (uint8_t)(12 + iv1); pat[2] = 24; pat[3] = (uint8_t)(12 + iv2); plen = 4u;
            }
            int nm = root_m + pat[row % plen];
            if (nm > 100) nm = 100;
            uint8_t v = (uint8_t)(((mode == 7u ? 52u : 64u) * arp_duck) >> 7);
            trigger_pitched(syn, 2u, arp_srcn, nm, 5u, v, (uint8_t)((v * 76u) >> 7), mode == 7u ? 32u : 18u, 1u);
            trig |= 0x04u;
        } else if (mode == 6u && ((row & 1u) == 0u)) {
            uint8_t v = (uint8_t)((36u * arp_duck) >> 7);
            uint8_t n_ivs = n_ivs_raw >= 3u ? 3u : n_ivs_raw;
            for (uint8_t k = 0; k < n_ivs; k++) {
                int nm = root_m + ivs[k];
                if (nm > 96) nm = 96;
                trigger_pitched(syn, (uint8_t)(2u + k), arp_srcn, nm, 8u, v, (uint8_t)((v * 80u) >> 7), 20u, 1u);
            }
            trig |= 0x04u;
        }
    }

    /* 4. Voice 5: Bass */
    if ((mutes & 0x08u) && (bar->flags & CHQ2_BAR_HAS_BASS)) {
        uint8_t b = bar->bass_rows[row];
        uint8_t bn = b & 0x7Fu;
        if (bn == 0x01u) {
            syn->voices[5].releasing = 1u;
        } else if (bn >= 0x20u) {
            uint8_t d = 1u;
            while ((row + d) < 16u && (bar->bass_rows[row + d] & 0x7Fu) == 0x00u) d++;
            uint8_t acc = (b & 0x80u) ? 1u : 0u;
            uint8_t bsrcn = (bank == CHIP_BANK_SAW2029) ? 8u : (bank == CHIP_BANK_VELVET ? 10u : 11u);
            uint8_t bv = (uint8_t)(((acc ? 96u : 80u) * duck_num) >> 7);
            trigger_pitched(syn, 5u, bsrcn, (int)bn + trans, (uint16_t)(d * 6u), bv, bv, 8u, (bsrcn == 11u) ? 1u : 0u);
            trig |= 0x08u;
        }
    }

    /* 5. Voices 6..9: 8-Piece Chip Drums & Key Stab (all from SRAM!) */
    if (mutes & 0x10u) {
        if (is_kick) {
            trigger_oneshot(syn, 6u, 12u, 4096u, 118u, 118u, 0u);
            trig |= 0x10u;
        }
        if (dm & 0x02u) {
            trigger_oneshot(syn, 7u, 13u, 4096u, 102u, 102u, 28u);
            trigger_noise(syn, 4u, 46u, 46u, 18u);
            trig |= 0x10u;
        } else if (dm & 0x08u) {
            trigger_oneshot(syn, 8u, 17u, 4096u, 46u, 64u, 14u);
            trig |= 0x10u;
        } else if (dm & 0x04u) {
            trigger_noise(syn, 2u, 46u, 34u, 8u);
            trig |= 0x10u;
        }

        if ((dm & 0x10u) || ((bar->flags & CHQ2_BAR_CRASH_R0) && row == 0u)) {
            trigger_oneshot(syn, 8u, 14u, 4096u, 66u, 86u, 36u);
            trig |= 0x10u;
        } else if (dm & 0x20u) {
            trigger_oneshot(syn, 8u, 15u, 4874u, 88u, 62u, 24u);
            trig |= 0x10u;
        } else if (dm & 0x40u) {
            trigger_oneshot(syn, 8u, 15u, 3584u, 80u, 80u, 24u);
            trig |= 0x10u;
        } else if (dm & 0x80u) {
            trigger_oneshot(syn, 8u, 15u, 2560u, 64u, 88u, 26u);
            trig |= 0x10u;
        }

        if ((bar->flags & CHQ2_BAR_STAB_R0) && row == 0u) {
            trigger_oneshot(syn, 8u, 16u, 4096u, 92u, 92u, 52u);
            trig |= 0x10u;
        }
    }

    syn->voice_trig_mask = trig;
}

static void SYNTH_SRAM_FUNC(step_tracker_tick)(ChipSynth *syn) {
    if (syn->paused) return;

    if (!syn->has_bar) {
        if (syn->ring_write != syn->ring_read) {
            syn->cur_bar = syn->bar_ring[syn->ring_read & (CHIP_BAR_RING_SIZE - 1u)];
            __sync_synchronize();
            syn->ring_read++;
            syn->has_bar = 1u;
            syn->playing = 1u;
            syn->row_idx = 0u;
            syn->tick_in_row = 0u;
            syn->bars_played++;
            syn->active_style       = syn->cur_bar.style_idx;
            syn->active_mode        = syn->cur_bar.mode_idx;
            syn->active_chord       = syn->cur_bar.chord_idx;
            syn->active_arp         = syn->cur_bar.arp_mode;
            syn->active_sec         = syn->cur_bar.sec_idx;
            syn->active_bar_in_song = syn->cur_bar.bar_in_song;
            syn->active_song_num    = syn->cur_bar.song_num;
        } else {
            return;
        }
    }

    if (syn->tick_in_row == 0u) {
        if (syn->row_idx >= 16u) {
            if (syn->ring_write != syn->ring_read) {
                syn->cur_bar = syn->bar_ring[syn->ring_read & (CHIP_BAR_RING_SIZE - 1u)];
                __sync_synchronize();
                syn->ring_read++;
                syn->row_idx = 0u;
                syn->bars_played++;
                syn->active_style       = syn->cur_bar.style_idx;
                syn->active_mode        = syn->cur_bar.mode_idx;
                syn->active_chord       = syn->cur_bar.chord_idx;
                syn->active_arp         = syn->cur_bar.arp_mode;
                syn->active_sec         = syn->cur_bar.sec_idx;
                syn->active_bar_in_song = syn->cur_bar.bar_in_song;
                syn->active_song_num    = syn->cur_bar.song_num;
            } else {
                syn->underrun_count++;
                return;
            }
        }
        play_row(syn);
        syn->row_idx++;
    } else {
        for (uint32_t i = 0; i < CHIP_NUM_VOICES; i++) {
            ChipVoice *v = &syn->voices[i];
            if (!v->active) continue;

            if (v->arp_trill_len >= 2u) {
                v->arp_tick++;
                v->rate_fp = v->arp_rates[v->arp_tick % v->arp_trill_len];
            }
            if (v->slide_active) {
                int32_t diff = (int32_t)v->target_rate - (int32_t)v->rate_fp;
                int32_t step = diff >> 1;
                if (step == 0) {
                    v->rate_fp = v->target_rate;
                    v->slide_active = 0u;
                } else {
                    v->rate_fp = (uint32_t)((int32_t)v->rate_fp + step);
                }
            } else if (v->vib_depth > 0u) {
                if (v->vib_delay > 0u) {
                    v->vib_delay--;
                } else {
                    v->vib_phase = (uint8_t)((v->vib_phase + 2u) & 15u);
                    int32_t vib = s_vib_lut[v->vib_phase];
                    int32_t delta = ((int32_t)v->target_rate * vib * (int32_t)v->vib_depth) >> 13;
                    int32_t nr = (int32_t)v->target_rate + delta;
                    if (nr < 16) nr = 16;
                    v->rate_fp = (uint32_t)nr;
                }
            }
            if (v->retrig_period > 0u) {
                v->retrig_cnt++;
                if (v->retrig_cnt >= v->retrig_period) {
                    v->retrig_cnt = 0u;
                    v->env = 4095;
                }
            }
            if (v->env_decay > 0 && !v->releasing) {
                v->env -= v->env_decay;
                if (v->env < 768) v->env = 768;
            }
            if (v->ticks_left > 0u) {
                v->ticks_left--;
                if (v->ticks_left == 0u) v->releasing = 1u;
            }
        }
    }

    syn->tick_in_row++;
    if (syn->tick_in_row >= 6u) syn->tick_in_row = 0u;
}

void chip_synth_init(ChipSynth *syn) {
    memset(syn, 0, sizeof(*syn));

    /* Copy entire 19.6 KB Chip Soundfont + chord/pitch tables to SRAM once at boot! */
    memcpy(syn->sf_wave, chip_sf_wave_flash, sizeof(syn->sf_wave));
    memcpy(syn->sf_drum, chip_sf_drum_flash, sizeof(syn->sf_drum));
    memcpy(syn->sf_meta, chip_sf_meta, sizeof(syn->sf_meta));
    memcpy(syn->midi_rate_500, chip_midi_rate_500_q12, sizeof(syn->midi_rate_500));

    for (uint32_t i = 0; i < CHQ2_N_CHORDS; i++) {
        s_chord_arp_root[i] = CHQ2_CHORDS[i].arp_root;
        s_chord_n_iv[i]     = CHQ2_CHORDS[i].n_intervals;
        for (uint32_t k = 0; k < 4u; k++) s_chord_iv[i][k] = CHQ2_CHORDS[i].intervals[k];
    }

    syn->mute_mask  = 0x1Fu;
    syn->echo_mode  = CHIP_ECHO_SLAPBACK;
    syn->bpm        = 132u;
    syn->master_vol = 116u;
    syn->noise_lfsr = 0x7FFFu;
}

void chip_synth_reset(ChipSynth *syn) {
    syn->ring_read = syn->ring_write;
    syn->has_bar = 0u;
    syn->playing = 0u;
    syn->row_idx = 0u;
    syn->tick_in_row = 0u;
    syn->last_lead_midi = 0u;
    syn->last_harm_midi = 0u;
    memset(syn->fake_echo, 0, sizeof(syn->fake_echo));
    for (uint32_t i = 0; i < CHIP_NUM_VOICES; i++) {
        syn->voices[i].releasing = 1u;
    }
}

uint32_t chip_synth_ring_count(const ChipSynth *syn) {
    return syn->ring_write - syn->ring_read;
}

int chip_synth_push_bar(ChipSynth *syn, const Chq2Bar *bar) {
    if ((syn->ring_write - syn->ring_read) >= CHIP_BAR_RING_SIZE) return 0;
    syn->bar_ring[syn->ring_write & (CHIP_BAR_RING_SIZE - 1u)] = *bar;
    __sync_synchronize();
    syn->ring_write++;
    return 1;
}

void __attribute__((optimize("no-jump-tables"))) SYNTH_SRAM_FUNC(chip_synth_render_stereo)(ChipSynth *syn, int16_t *out_lr, size_t n_frames) {
    uint32_t bpm = syn->bpm;
    if (bpm < 90u) bpm = 90u;
    if (bpm > 170u) bpm = 170u;
    uint32_t samples_per_tick = 80000u / bpm;

    uint16_t echo_len_l = (syn->echo_mode == CHIP_ECHO_DEEP) ? 2600u : 2048u;
    uint16_t echo_len_r = (syn->echo_mode == CHIP_ECHO_DEEP) ? 3072u : 2380u;
    int32_t  echo_fb    = (syn->echo_mode == CHIP_ECHO_DEEP) ? 56 : (syn->echo_mode == CHIP_ECHO_SLAPBACK ? 32 : 0);
    int32_t  echo_wet   = (syn->echo_mode == CHIP_ECHO_DEEP) ? 52 : (syn->echo_mode == CHIP_ECHO_SLAPBACK ? 34 : 0);

    for (size_t f = 0; f < n_frames; f++) {
        if (syn->tick_sample_rem == 0u) {
            step_tracker_tick(syn);
            syn->tick_sample_rem = samples_per_tick;
        }
        syn->tick_sample_rem--;

        if (syn->paused) {
            out_lr[2u * f] = 0;
            out_lr[2u * f + 1u] = 0;
            continue;
        }

        int32_t mix_l = 0, mix_r = 0;
        int32_t ein_l = 0, ein_r = 0;

        for (uint32_t vi = 0; vi < CHIP_NUM_VOICES; vi++) {
            ChipVoice *v = &syn->voices[vi];
            if (!v->active) continue;

            int32_t samp = 0;
            if (v->is_noise) {
                uint16_t lfsr = syn->noise_lfsr;
                uint16_t bit = (uint16_t)((lfsr ^ (lfsr >> 1)) & 1u);
                lfsr = (uint16_t)((lfsr >> 1) | (bit << 14));
                syn->noise_lfsr = lfsr;
                int32_t raw = bit ? 14000 : -14000;
                int32_t hp = raw - syn->noise_hp_prev;
                syn->noise_hp_prev = (syn->noise_hp_prev * 3 + raw) >> 2;
                samp = hp;
            } else {
                uint32_t idx0 = v->pos_fp >> 12;
                uint32_t frac = v->pos_fp & 0xFFFu;
                uint32_t idx1 = idx0 + 1u;
                if (idx1 >= v->total_samples) {
                    idx1 = v->loop ? v->loop_start : (v->total_samples - 1u);
                }
                int32_t s0, s1;
                if (v->is_i8) {
                    s0 = (int32_t)v->pcm8[idx0] << 7;
                    s1 = (int32_t)v->pcm8[idx1] << 7;
                } else {
                    s0 = v->pcm16[idx0];
                    s1 = v->pcm16[idx1];
                }
                samp = (s0 + (((s1 - s0) * (int32_t)frac) >> 12)) << 1;

                uint32_t next_fp = v->pos_fp + v->rate_fp;
                uint32_t tot_fp  = v->total_samples << 12;
                if (next_fp >= tot_fp) {
                    if (v->loop && v->loop_len > 0u) {
                        uint32_t lfp = v->loop_len << 12;
                        while (next_fp >= tot_fp) next_fp -= lfp;
                    } else {
                        v->active = 0u;
                        continue;
                    }
                }
                v->pos_fp = next_fp;
            }

            if (v->releasing) {
                v->env -= 18;
                if (v->env <= 0) {
                    v->env = 0;
                    v->active = 0u;
                    continue;
                }
            }

            samp = (samp * v->env) >> 12;
            int32_t vl = (samp * (int32_t)v->vol_l) >> 7;
            int32_t vr = (samp * (int32_t)v->vol_r) >> 7;
            mix_l += vl;
            mix_r += vr;

            if (v->echo_send > 0u) {
                ein_l += (vl * (int32_t)v->echo_send) >> 7;
                ein_r += (vr * (int32_t)v->echo_send) >> 7;
            }
        }

        int32_t out_l = (mix_l * 76) >> 7;
        int32_t out_r = (mix_r * 76) >> 7;

        int16_t dl = syn->echo_l[syn->echo_pos_l];
        int16_t dr = syn->echo_r[syn->echo_pos_r];
        syn->echo_lp_l += ((int32_t)dl - syn->echo_lp_l) >> 1;
        syn->echo_lp_r += ((int32_t)dr - syn->echo_lp_r) >> 1;

        if (echo_wet > 0) {
            out_l += (syn->echo_lp_l * echo_wet) >> 7;
            out_r += (syn->echo_lp_r * echo_wet) >> 7;
        }

        syn->echo_l[syn->echo_pos_l] = clamp_i16(ein_l + ((syn->echo_lp_r * echo_fb) >> 7));
        syn->echo_r[syn->echo_pos_r] = clamp_i16(ein_r + ((syn->echo_lp_l * echo_fb) >> 7));

        if (++syn->echo_pos_l >= echo_len_l) syn->echo_pos_l = 0u;
        if (++syn->echo_pos_r >= echo_len_r) syn->echo_pos_r = 0u;

        int32_t mv = (int32_t)syn->master_vol;
        out_l = (out_l * mv) >> 7;
        out_r = (out_r * mv) >> 7;

        if (syn->lowpass_active) {
            syn->lp_l += (out_l - syn->lp_l) >> 2;
            syn->lp_r += (out_r - syn->lp_r) >> 2;
        } else {
            syn->lp_l += ((out_l - syn->lp_l) * 3) >> 2;
            syn->lp_r += ((out_r - syn->lp_r) * 3) >> 2;
        }

        out_lr[2u * f]      = clamp_i16(syn->lp_l);
        out_lr[2u * f + 1u] = clamp_i16(syn->lp_r);
    }
}
