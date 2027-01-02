#include "sdsp_emu.h"
#include <string.h>

/* Exact Sony S-DSP 32-entry envelope rate counter periods (in 32 kHz samples) */
static const uint16_t SDSP_RATE_PERIOD[32] = {
    0, 2048, 1536, 1280, 1024, 768, 640, 512,
    384, 320, 256, 192, 160, 128, 96, 80,
    64, 48, 40, 32, 24, 20, 16, 12,
    10, 8, 6, 5, 4, 3, 2, 1
};

/* Exact 8-tap low-pass SNES echo FIR filter from spc_driver.asm (sum = 127) */
static const int8_t SDSP_FIR_COEFF[8] = { 8, 18, 28, 32, 24, 12, 4, 1 };

/* Exact 16-entry signed pitch-proportional vibrato LUT from rom/build.py */
static const int8_t SDSP_VIB_LUT[16] = {
    0, 8, 16, 20, 22, 20, 16, 8, 0, -8, -16, -20, -22, -20, -16, -8
};

static inline int16_t clamp_i16(int32_t x) {
    if (x > 32767) return 32767;
    if (x < -32768) return -32768;
    return (int16_t)x;
}

static inline uint8_t scale_dyn_vol(uint8_t base_vol, uint8_t dyn_scale) {
    return (uint8_t)(((uint32_t)base_vol * (uint32_t)dyn_scale) >> 7);
}

static inline uint8_t to_choir_midi(uint8_t m) {
    if (m < 60u) return (uint8_t)(m + 12u);
    if (m > 79u) return (uint8_t)(m - 12u);
    return m;
}

static void apply_echo_settings(SdspEmu *emu) {
    uint8_t style = emu->active_style & 7u;
    uint8_t mode  = emu->echo_mode;
    if (style == emu->last_style && mode == emu->last_echo_mode) {
        return;
    }
    emu->last_style = style;
    emu->last_echo_mode = mode;

    if (mode == SDSP_ECHO_OFF) {
        emu->echo_fb = 0;
        emu->echo_vol_l = 0;
        emu->echo_vol_r = 0;
        emu->echo_on_mask = 0x00u;
        return;
    }

    if (mode == SDSP_ECHO_CATHEDRAL) {
        emu->echo_fb = 78;
        emu->echo_len = 6u * 512u; /* 96 ms */
        emu->echo_vol_l = 54;
        emu->echo_vol_r = 50;
        emu->echo_on_mask = 0xDDu;
    } else {
        SmusStyleMeta meta;
        smus_get_style_meta(emu->model_bin, style, &meta);
        emu->echo_fb = (int8_t)meta.echo_fb;
        uint8_t edl = meta.echo_delay;
        if (edl < 1u) edl = 1u;
        if (edl > 6u) edl = 6u;
        emu->echo_len = (uint16_t)edl * 512u;
        int evl = (int)meta.echo_vol - 6;
        if (evl < 8) evl = 8;
        int evr = evl - 4;
        if (evr < 0) evr = 0;
        emu->echo_vol_l = (int8_t)evl;
        emu->echo_vol_r = (int8_t)evr;
        emu->echo_on_mask = 0xDDu; /* Lead(0), Chords(2,3), Choir(4), Snare/Hat(6,7) */
    }
    if (emu->echo_pos >= emu->echo_len) {
        emu->echo_pos = 0;
    }
}

static void key_off_mask(SdspEmu *emu, uint8_t mask) {
    for (uint32_t v = 0; v < SDSP_NUM_VOICES; v++) {
        if (mask & (1u << v)) {
            if (emu->voices[v].active) {
                emu->voices[v].env_phase = SDSP_ENV_RELEASE;
            }
        }
    }
}

static void trigger_voice(
    SdspEmu *emu,
    uint8_t v_idx,
    uint8_t srcn,
    uint16_t pitch,
    uint8_t vol_l,
    uint8_t vol_r
) {
    SdspVoice *v = &emu->voices[v_idx];
    v->srcn = srcn;
    v->pitch = pitch & 0x3FFFu;
    v->vol_l = (int8_t)(vol_l & 0x7Fu);
    v->vol_r = (int8_t)(vol_r & 0x7Fu);
    v->pos_fp = 0u;
    v->active = 1u;
    v->env_phase = SDSP_ENV_ATTACK;
    v->env_level = 0;
    v->env_counter = 0u;

    if (srcn < SMUS_NUM_INSTRUMENTS) {
        const SmusInstMeta *m = &smus_inst_meta[srcn];
        v->pcm           = emu->soundfont_pcm + m->pcm_offset;
        v->total_samples = m->total_samples;
        v->loop_start    = m->attack_samples;
        v->loop_len      = m->loop_samples;
        v->loop          = m->loop;
        v->adsr1         = m->adsr1;
        v->adsr2         = m->adsr2;
    } else {
        uint8_t slot = (srcn == 31u) ? 1u : 0u;
        v->pcm           = emu->ai_pcm[slot];
        v->total_samples = SMUS_AI_PCM_SAMPLES;
        v->loop_start    = 0u;
        v->loop_len      = SMUS_AI_PCM_SAMPLES;
        v->loop          = 1u;
        v->adsr1         = SMUS_AI_CHOIR_ADSR1;
        v->adsr2         = SMUS_AI_CHOIR_ADSR2;
    }
}

static uint16_t compute_melodic_pitch(const SdspEmu *emu, int midi) {
    int m = midi + (int)emu->transpose;
    if (m < 40) m = 40;
    if (m > 87) m = 87;
    return smus_get_sdsp_pitch(emu->model_bin, m);
}

static uint16_t compute_ai_choir_pitch(const SdspEmu *emu, int midi) {
    int m = midi + (int)emu->transpose;
    if (m < 52) m = 52;
    if (m > 79) m = 79;
    return (uint16_t)((smus_get_sdsp_pitch(emu->model_bin, m) << 1) & 0x3FFFu);
}

static uint8_t compute_ai_choir_note(const SdspEmu *emu, const uint8_t *bar, uint8_t step) {
    /* Returns 0xFE = OFF/release, 0xFF = HOLD, else MIDI 60..76 */
    if (emu->ai_role == 0u) return 0xFEu;
    const uint8_t *chords = emu->model_bin + SMUS_OFF_CHORD_NOTES;
    uint8_t c1 = bar[0] & 0x0Fu;
    uint8_t c2 = bar[1] & 0x0Fu;
    const uint8_t *n1 = chords + c1 * 3u;
    const uint8_t *n2 = chords + c2 * 3u;

    if (emu->ai_role == 1u) {
        if (step == 0u) return to_choir_midi(n1[2]);
        if (step == 4u && c2 != c1) return to_choir_midi(n2[2]);
        return 0xFFu;
    } else if (emu->ai_role == 2u) {
        if (step == 0u) return to_choir_midi(n1[1]);
        if (step == 2u) return to_choir_midi(n1[2]);
        if (step == 4u) return to_choir_midi((uint8_t)(n2[0] + 12u));
        if (step == 6u) return to_choir_midi(n2[1]);
        return 0xFFu;
    } else {
        if (step == 0u) return to_choir_midi(n1[2]);
        if (step == 4u) return to_choir_midi(n2[1]);
        return 0xFFu;
    }
}

static void load_active_bar_header(SdspEmu *emu) {
    uint8_t slot = emu->active_buf & 1u;
    const SmusBarPacket *pkt = &emu->bar_buf[slot];

    /* Copy decoded AI BRR vocal PCM into this bar's double-buffered slot */
    memcpy(emu->ai_pcm[slot], pkt->ai_pcm, sizeof(emu->ai_pcm[slot]));
    emu->ai_slot = slot;

    emu->active_style   = pkt->style_id & 7u;
    emu->active_section = pkt->section_id & 3u;
    emu->active_timbre  = pkt->ai_timbre_id & 7u;
    emu->active_chord   = pkt->tokens[0] & 0x0Fu;
    emu->ai_role        = (uint8_t)((pkt->tokens[5] - 36u) & 3u);

    SmusStyleMeta meta;
    smus_get_style_meta(emu->model_bin, emu->active_style, &meta);
    emu->active_bpm = meta.bpm;
    emu->step_ticks = meta.ticks_250hz;
    emu->half_step  = meta.ticks_250hz >> 1;

    uint8_t dyn_idx = (uint8_t)((pkt->tokens[3] - 24u) & 3u);
    emu->dyn_scale  = emu->model_bin[SMUS_OFF_DYN_VOL + dyn_idx];

    apply_echo_settings(emu);
}

static void play_current_step(SdspEmu *emu) {
    const SmusBarPacket *pkt = &emu->bar_buf[emu->active_buf & 1u];
    const uint8_t *bar = pkt->tokens;
    uint8_t step = emu->seq_step & 7u;

    emu->cur_step = step;
    emu->step_counter++;
    emu->grace_done = 0u;

    SmusStyleMeta meta;
    smus_get_style_meta(emu->model_bin, emu->active_style, &meta);

    emu->lead_expr = (uint8_t)((bar[26u + (step >> 1)] - 92u) & 3u);
    uint8_t chord_id = (step < 4u ? bar[0] : bar[1]) & 0x0Fu;
    emu->active_chord = chord_id;

    uint8_t arp_mode = (uint8_t)((bar[2] - 16u) & 7u);
    uint8_t arp_cmd  = emu->model_bin[SMUS_OFF_ARP_PATTERNS + arp_mode * 8u + step];
    if (arp_cmd == 0x10u && step == 4u && bar[1] != bar[0]) {
        arp_cmd = 0x07u;
    }

    uint8_t ai_note = compute_ai_choir_note(emu, bar, step);

    uint8_t drum_id   = (uint8_t)((bar[6u + (step >> 1)] - 40u) & 7u);
    uint8_t drum_mask = emu->model_bin[SMUS_OFF_DRUM_BEATS + drum_id * 2u + (step & 1u)];

    /* ---- PASS 1: Key-off mask ---- */
    uint8_t koff = 0u;
    uint8_t lead_tok = bar[18u + step];
    if (lead_tok != 64u) {
        koff |= 0x01u;
        if (lead_tok == 65u) {
            emu->lead_act = 0u;
            emu->slide_act = 0u;
        }
    }

    uint8_t bass_tok = bar[10u + step];
    if (bass_tok != 48u) {
        koff |= 0x02u;
    }

    if (arp_cmd != 0x10u) {
        koff |= 0x0Cu;
        if (emu->ai_role == 0u) koff |= 0x10u;
    }

    if (ai_note != 0xFFu) {
        koff |= 0x10u;
        if (ai_note == 0xFEu) emu->choir_tgt = 0u;
    }

    if (drum_mask & 0x01u) koff |= 0x20u;
    if (drum_mask & 0x32u) {
        koff |= 0x40u;
        if ((drum_mask & 0x12u) == 0x12u) koff |= 0x20u;
    }
    if (drum_mask & 0x0Cu) koff |= 0x80u;

    if (koff) key_off_mask(emu, koff);

    /* ---- PASS 2: Trigger voices ---- */
    uint8_t trig_mask = 0u;
    uint8_t mutes = emu->mute_mask;

    /* 2a. Lead (Voice 0) */
    if (mutes & 0x01u) {
        if (lead_tok == 64u) {
            /* HOLD: restore target pitch if grace ran on previous 16th */
            if (emu->lead_act && emu->lead_expr == 2u) {
                emu->voices[0].pitch = emu->lead_tgt_pitch;
            }
        } else if (lead_tok >= 66u) {
            uint8_t midi = (uint8_t)(lead_tok - 7u); /* MIDI 59..84 */
            emu->lead_midi = midi;
            uint8_t vol_r = scale_dyn_vol(meta.lead_vol, emu->dyn_scale);
            uint8_t vol_l = (uint8_t)(vol_r - (vol_r >> 4)); /* L=94%, R=100% */

            uint16_t tgt_p = compute_melodic_pitch(emu, midi);
            emu->lead_tgt_pitch = tgt_p;

            uint16_t start_p = tgt_p;
            emu->slide_act = 0u;
            if (emu->lead_expr == 3u) {
                if (emu->lead_prv_pitch != 0u) {
                    start_p = emu->lead_prv_pitch;
                } else {
                    start_p = (uint16_t)(tgt_p - (tgt_p >> 3));
                }
                emu->slide_act = 1u;
                emu->slide_div = 0u;
            }
            emu->lead_cur_pitch = start_p;
            emu->lead_prv_pitch = tgt_p;
            emu->lead_act = 1u;
            emu->lead_age = 0u;
            emu->vib_div = 0u;
            emu->vib_phase = 0u;

            trigger_voice(emu, 0u, meta.lead_patch & 7u, start_p, vol_l, vol_r);
            trig_mask |= 0x01u;
        }
    }

    /* 2b. Bass (Voice 1) */
    if ((mutes & 0x02u) && bass_tok >= 50u) {
        uint8_t midi = (uint8_t)(bass_tok - 10u); /* MIDI 40..53 */
        uint8_t vol = scale_dyn_vol(meta.bass_vol, emu->dyn_scale);
        uint16_t p = compute_melodic_pitch(emu, midi);
        trigger_voice(emu, 1u, (uint8_t)(8u + (meta.bass_patch & 7u)), p, vol, vol);
        trig_mask |= 0x02u;
    }

    /* 2c. Chords / Arp (Voices 2, 3, + 4 if Choir OFF) */
    if ((mutes & 0x04u) && arp_cmd != 0x00u && arp_cmd != 0x10u) {
        uint8_t c_srcn = (uint8_t)(16u + (meta.chord_patch & 7u));
        uint8_t c_vol  = scale_dyn_vol(meta.chord_vol, emu->dyn_scale);
        uint8_t c_vol_75 = (uint8_t)(c_vol - (c_vol >> 2));
        uint8_t oct = (arp_cmd & 0x08u) ? 12u : 0u;
        const uint8_t *cn = emu->model_bin + SMUS_OFF_CHORD_NOTES + chord_id * 3u;
        uint8_t n0 = (uint8_t)(cn[0] + oct);
        uint8_t n1 = (uint8_t)(cn[1] + oct);
        uint8_t n2 = (uint8_t)(cn[2] + oct);

        if (emu->ai_role != 0u) {
            uint8_t bits = arp_cmd & 0x07u;
            if (bits == 0x06u) {
                trigger_voice(emu, 2u, c_srcn, compute_melodic_pitch(emu, n1), c_vol, c_vol_75);
                trigger_voice(emu, 3u, c_srcn, compute_melodic_pitch(emu, n2), c_vol_75, c_vol);
                trig_mask |= 0x04u;
            } else {
                if (bits & 0x01u) {
                    trigger_voice(emu, 2u, c_srcn, compute_melodic_pitch(emu, n0), c_vol, c_vol_75);
                    trig_mask |= 0x04u;
                }
                if (bits & 0x04u) {
                    trigger_voice(emu, 3u, c_srcn, compute_melodic_pitch(emu, n2), c_vol_75, c_vol);
                    trig_mask |= 0x04u;
                } else if (bits & 0x02u) {
                    trigger_voice(emu, 3u, c_srcn, compute_melodic_pitch(emu, n1), c_vol_75, c_vol);
                    trig_mask |= 0x04u;
                }
            }
        } else {
            if (arp_cmd & 0x01u) {
                trigger_voice(emu, 2u, c_srcn, compute_melodic_pitch(emu, n0), c_vol, c_vol_75);
                trig_mask |= 0x04u;
            }
            if (arp_cmd & 0x04u) {
                trigger_voice(emu, 3u, c_srcn, compute_melodic_pitch(emu, n2), c_vol_75, c_vol);
                trig_mask |= 0x04u;
            }
            if (arp_cmd & 0x02u) {
                trigger_voice(emu, 4u, c_srcn, compute_melodic_pitch(emu, n1), c_vol, c_vol);
                trig_mask |= 0x04u;
            }
        }
    }

    /* 2d. Live AI-Synthesized BRR Vocal Choir (Voice 4) */
    if ((mutes & 0x10u) && ai_note < 0xFEu) {
        uint8_t base = scale_dyn_vol(meta.lead_vol, emu->dyn_scale);
        uint8_t v_choir = (uint8_t)(base - (base >> 2)); /* 75% of lead */
        emu->choir_tgt = 0u;
        if (emu->ai_role == 3u) {
            emu->choir_tgt = v_choir;
            v_choir >>= 1; /* start at 50% and swell */
            emu->choir_sw_v = v_choir;
            emu->choir_div = 0u;
        }
        uint8_t vol_l = v_choir;
        uint8_t vol_r = (uint8_t)(v_choir - (v_choir >> 3)); /* L=100%, R=87.5% */
        uint16_t p = compute_ai_choir_pitch(emu, ai_note);
        trigger_voice(emu, 4u, (uint8_t)(30u + (emu->ai_slot & 1u)), p, vol_l, vol_r);
        trig_mask |= 0x10u;
    }

    /* 2e. Percussion (Voices 5, 6, 7) */
    if ((mutes & 0x08u) && drum_mask != 0u) {
        uint8_t dvol = scale_dyn_vol(meta.drum_vol, emu->dyn_scale);
        if (drum_mask & 0x01u) {
            trigger_voice(emu, 5u, 24u, 0x1000u, dvol, dvol);
            trig_mask |= 0x08u;
        }
        if (drum_mask & 0x02u) {
            uint8_t vr = (uint8_t)(dvol - (dvol >> 3));
            trigger_voice(emu, 6u, 25u, 0x1000u, dvol, vr);
            trig_mask |= 0x08u;
            if (drum_mask & 0x10u) {
                trigger_voice(emu, 5u, 28u, 0x1000u, dvol, dvol);
            }
        } else if (drum_mask & 0x10u) {
            trigger_voice(emu, 6u, 28u, 0x1000u, dvol, dvol);
            trig_mask |= 0x08u;
        } else if (drum_mask & 0x20u) {
            uint8_t rv = (uint8_t)((dvol + (dvol >> 1)) >> 1); /* 75% */
            trigger_voice(emu, 6u, 29u, 0x1000u, rv, rv);
            trig_mask |= 0x08u;
        }

        if (drum_mask & 0x08u) {
            uint8_t vl = (uint8_t)(dvol - (dvol >> 2));
            trigger_voice(emu, 7u, 27u, 0x1000u, vl, dvol);
            trig_mask |= 0x08u;
        } else if (drum_mask & 0x04u) {
            uint8_t vr = (uint8_t)(dvol - (dvol >> 2));
            uint8_t vl = (uint8_t)(vr - (vr >> 2));
            trigger_voice(emu, 7u, 26u, 0x1000u, vl, vr);
            trig_mask |= 0x08u;
        }
    }

    emu->voice_trig_mask = trig_mask;
}

static void update_expression_tick(SdspEmu *emu) {
    /* 1. Choir Swell Crescendo (every 16 ms) */
    if (emu->choir_tgt > 0u && emu->choir_sw_v < emu->choir_tgt) {
        emu->choir_div++;
        if ((emu->choir_div & 3u) == 0u) {
            uint16_t nv = (uint16_t)emu->choir_sw_v + 3u;
            if (nv > emu->choir_tgt) nv = emu->choir_tgt;
            emu->choir_sw_v = (uint8_t)nv;
            emu->voices[4].vol_l = (int8_t)emu->choir_sw_v;
            emu->voices[4].vol_r = (int8_t)(emu->choir_sw_v - (emu->choir_sw_v >> 3));
        }
    }

    if (!emu->lead_act) return;
    if (emu->lead_age < 255u) emu->lead_age++;

    /* 2. Portamento Slide (LEAD_EXPR == 3, every 8 ms) */
    if (emu->slide_act) {
        emu->slide_div++;
        if ((emu->slide_div & 1u) == 0u) {
            int32_t diff = (int32_t)emu->lead_tgt_pitch - (int32_t)emu->lead_cur_pitch;
            int32_t delta = diff >> 2;
            if (delta == 0) {
                emu->lead_cur_pitch = emu->lead_tgt_pitch;
                emu->slide_act = 0u;
            } else {
                emu->lead_cur_pitch = (uint16_t)((int32_t)emu->lead_cur_pitch + delta);
            }
            emu->voices[0].pitch = emu->lead_cur_pitch & 0x3FFFu;
        }
        return;
    }

    /* 3. 16th-Note Grace Run (LEAD_EXPR == 2 on even steps) */
    if (emu->lead_expr == 2u) {
        if (!emu->grace_done && ((emu->cur_step & 1u) == 0u) && emu->tick_acc >= emu->half_step) {
            emu->grace_done = 1u;
            const uint8_t *bar = emu->bar_buf[emu->active_buf & 1u].tokens;
            uint8_t next_tok = bar[18u + emu->cur_step + 1u];
            uint8_t g_midi;
            if (next_tok >= 66u) {
                uint8_t next_midi = (uint8_t)(next_tok - 7u);
                uint8_t mid = (uint8_t)(((uint16_t)emu->lead_midi + next_midi) >> 1);
                g_midi = (mid != emu->lead_midi) ? mid : (uint8_t)(emu->lead_midi + 2u);
            } else {
                g_midi = (uint8_t)(emu->lead_midi + 2u);
            }
            uint16_t gp = compute_melodic_pitch(emu, g_midi);
            emu->lead_cur_pitch = gp;
            emu->voices[0].pitch = gp & 0x3FFFu;
        }
        return;
    }

    /* 4. Delayed 5.21 Hz Pitch-Proportional Vibrato (LEAD_EXPR == 1) */
    if (emu->lead_expr == 1u && emu->lead_age >= 14u) {
        emu->vib_div++;
        if (emu->vib_div >= 3u) {
            emu->vib_div = 0u;
            emu->vib_phase = (uint8_t)((emu->vib_phase + 1u) & 0x0Fu);
            int32_t vib = SDSP_VIB_LUT[emu->vib_phase];
            int32_t av = vib < 0 ? -vib : vib;
            int32_t delta = (av * (int32_t)(emu->lead_tgt_pitch >> 8)) >> 3;
            if (emu->lead_age < 26u) delta >>= 1;
            int32_t p = (int32_t)emu->lead_tgt_pitch + (vib < 0 ? -delta : delta);
            if (p < 1) p = 1;
            if (p > 0x3FFF) p = 0x3FFF;
            emu->voices[0].pitch = (uint16_t)p;
        }
    }
}

static void advance_sequencer_step(SdspEmu *emu) {
    if (emu->seq_step >= 8u) {
        uint8_t cur = emu->active_buf & 1u;
        uint8_t nxt = cur ^ 1u;
        emu->bar_ready[cur] = 0u;
        if (!emu->bar_ready[nxt]) {
            emu->underrun_count++;
            return;
        }
        emu->active_buf = nxt;
        emu->bar_count++;
        emu->seq_step = 0u;
        load_active_bar_header(emu);
    }
    play_current_step(emu);
    emu->seq_step++;
}

static void process_250hz_tick(SdspEmu *emu) {
    apply_echo_settings(emu);
    if (emu->paused) return;

    if (!emu->playing) {
        if (emu->bar_ready[0]) {
            emu->active_buf = 0u;
            emu->seq_step = 0u;
            emu->tick_acc = 0u;
            emu->playing = 1u;
            emu->bar_count = 1u;
            load_active_bar_header(emu);
            play_current_step(emu);
            emu->seq_step = 1u;
        }
        return;
    }

    emu->tick_acc++;
    if (emu->tick_acc >= emu->step_ticks) {
        emu->tick_acc -= emu->step_ticks;
        advance_sequencer_step(emu);
    } else {
        update_expression_tick(emu);
    }
}

static inline void step_voice_adsr(SdspVoice *v) {
    if (v->env_phase == SDSP_ENV_RELEASE) {
        v->env_level -= 8;
        if (v->env_level <= 0) {
            v->env_level = 0;
            v->env_phase = SDSP_ENV_OFF;
            v->active = 0u;
        }
        return;
    }

    uint32_t rate = 0u;
    if (v->env_phase == SDSP_ENV_ATTACK) {
        rate = (uint32_t)(v->adsr1 & 0x0Fu) * 2u + 1u;
    } else if (v->env_phase == SDSP_ENV_DECAY) {
        rate = (uint32_t)((v->adsr1 >> 4) & 0x07u) * 2u + 16u;
    } else if (v->env_phase == SDSP_ENV_SUSTAIN) {
        rate = (uint32_t)(v->adsr2 & 0x1Fu);
    }

    uint16_t period = SDSP_RATE_PERIOD[rate & 31u];
    if (period == 0u) return;

    v->env_counter++;
    if (v->env_counter < period) return;
    v->env_counter = 0u;

    if (v->env_phase == SDSP_ENV_ATTACK) {
        int32_t step = ((v->adsr1 & 0x0Fu) == 15u) ? 1024 : 32;
        int32_t lv = (int32_t)v->env_level + step;
        if (lv >= 2047) {
            v->env_level = 2047;
            v->env_phase = SDSP_ENV_DECAY;
        } else {
            v->env_level = (int16_t)lv;
        }
    } else if (v->env_phase == SDSP_ENV_DECAY) {
        int32_t lv = (int32_t)v->env_level;
        lv -= ((lv - 1) >> 8) + 1;
        if (lv < 0) lv = 0;
        v->env_level = (int16_t)lv;
        int32_t sl_thresh = (int32_t)(((v->adsr2 >> 5) & 0x07u) + 1u) << 8;
        if (lv <= sl_thresh) {
            v->env_phase = SDSP_ENV_SUSTAIN;
        }
    } else if (v->env_phase == SDSP_ENV_SUSTAIN) {
        int32_t lv = (int32_t)v->env_level;
        lv -= ((lv - 1) >> 8) + 1;
        if (lv <= 0) {
            v->env_level = 0;
            v->env_phase = SDSP_ENV_OFF;
            v->active = 0u;
        } else {
            v->env_level = (int16_t)lv;
        }
    }
}

void sdsp_init(SdspEmu *emu, const uint8_t *model_bin) {
    memset(emu, 0, sizeof(*emu));
    emu->model_bin  = model_bin;
    emu->mute_mask  = 0x1Fu; /* All 5 tracks ON */
    emu->echo_mode  = SDSP_ECHO_STYLE;
    emu->master_vol = 128u;
    emu->step_ticks = 62u;
    emu->half_step  = 31u;
    emu->last_style = 0xFFu;
    emu->last_echo_mode = 0xFFu;
    emu->echo_len   = 3u * 512u;
    emu->tick_sample_rem = 0u;

    /* Decode all 30 multi-cycle BRR instruments into SRAM (~3 ms on RP2040) */
    for (uint32_t i = 0; i < SMUS_NUM_INSTRUMENTS; i++) {
        const SmusInstMeta *m = &smus_inst_meta[i];
        smus_decode_brr(
            smus_brr_data + m->brr_start_off,
            m->brr_end_off - m->brr_start_off,
            emu->soundfont_pcm + m->pcm_offset
        );
    }

    apply_echo_settings(emu);
}

int sdsp_submit_bar(SdspEmu *emu, uint8_t slot, const SmusBarPacket *pkt) {
    slot &= 1u;
    if (emu->bar_ready[slot]) return 0;
    emu->bar_buf[slot] = *pkt;
    __sync_synchronize();
    emu->bar_ready[slot] = 1u;
    return 1;
}

int sdsp_next_free_slot(const SdspEmu *emu) {
    if (!emu->playing) {
        if (!emu->bar_ready[0]) return 0;
        if (!emu->bar_ready[1]) return 1;
        return -1;
    }
    uint8_t inactive = (emu->active_buf ^ 1u) & 1u;
    if (!emu->bar_ready[inactive]) return (int)inactive;
    return -1;
}

void sdsp_reset_stream(SdspEmu *emu) {
    emu->playing = 0u;
    emu->bar_ready[0] = 0u;
    emu->bar_ready[1] = 0u;
    emu->active_buf = 0u;
    emu->seq_step = 0u;
    emu->tick_acc = 0u;
    emu->bar_count = 0u;
    emu->lead_act = 0u;
    emu->slide_act = 0u;
    emu->lead_prv_pitch = 0u;
    emu->choir_tgt = 0u;
    key_off_mask(emu, 0xFFu);
}

void sdsp_render_stereo(SdspEmu *emu, int16_t *out_lr, size_t n_frames) {
    for (size_t f = 0; f < n_frames; f++) {
        if (emu->tick_sample_rem == 0u) {
            process_250hz_tick(emu);
            emu->tick_sample_rem = SDSP_TICK_SAMPLES;
        }
        emu->tick_sample_rem--;

        /* Pause silences output cleanly */
        if (emu->paused) {
            out_lr[2u * f]     = 0;
            out_lr[2u * f + 1] = 0;
            continue;
        }

        int32_t mix_l = 0;
        int32_t mix_r = 0;
        int32_t echo_in_l = 0;
        int32_t echo_in_r = 0;

        /* Mix all 8 S-DSP voices */
        for (uint32_t vi = 0; vi < SDSP_NUM_VOICES; vi++) {
            SdspVoice *v = &emu->voices[vi];
            if (!v->active) continue;

            uint32_t idx0 = v->pos_fp >> 12;
            uint32_t frac = v->pos_fp & 0xFFFu;
            uint32_t idx1 = idx0 + 1u;
            if (idx1 >= v->total_samples) {
                idx1 = v->loop ? v->loop_start : (v->total_samples - 1u);
            }

            /* Sony S-DSP outputs 15-bit BRR << 1 into 16-bit envelope multiplier */
            int32_t s0 = v->pcm[idx0];
            int32_t s1 = v->pcm[idx1];
            int32_t samp = (s0 + (((s1 - s0) * (int32_t)frac) >> 12)) << 1;

            /* Apply 11-bit S-DSP hardware ADSR envelope */
            samp = (samp * (int32_t)v->env_level) >> 11;

            int32_t vl = (samp * (int32_t)v->vol_l) >> 7;
            int32_t vr = (samp * (int32_t)v->vol_r) >> 7;
            mix_l += vl;
            mix_r += vr;

            if (emu->echo_on_mask & (1u << vi)) {
                echo_in_l += vl;
                echo_in_r += vr;
            }

            /* Step 14-bit pitch accumulator */
            uint32_t next_fp = v->pos_fp + (uint32_t)v->pitch;
            uint32_t total_fp = v->total_samples << 12;
            if (next_fp >= total_fp) {
                if (v->loop && v->loop_len > 0u) {
                    uint32_t loop_fp = v->loop_len << 12;
                    while (next_fp >= total_fp) {
                        next_fp -= loop_fp;
                    }
                } else {
                    v->active = 0u;
                    v->env_phase = SDSP_ENV_OFF;
                    continue;
                }
            }
            v->pos_fp = next_fp;
            step_voice_adsr(v);
        }

        /* Sony S-DSP Master Volume ($48 = 72/128, matching spc_driver.asm) */
        int32_t out_l = (mix_l * 72) >> 7;
        int32_t out_r = (mix_r * 72) >> 7;

        /* Sony S-DSP Stereo 8-Tap FIR Echo */
        if (emu->echo_len > 0u) {
            uint16_t epos = emu->echo_pos;
            int16_t el = emu->echo_buf_l[epos];
            int16_t er = emu->echo_buf_r[epos];

            uint8_t fi = emu->fir_idx;
            emu->fir_hist_l[fi] = el;
            emu->fir_hist_r[fi] = er;

            int32_t fl = 0;
            int32_t fr = 0;
            for (int k = 0; k < 8; k++) {
                uint8_t hi = (uint8_t)((fi - k) & 7u);
                int32_t c = SDSP_FIR_COEFF[k];
                fl += (int32_t)emu->fir_hist_l[hi] * c;
                fr += (int32_t)emu->fir_hist_r[hi] * c;
            }
            fl >>= 7;
            fr >>= 7;
            emu->fir_idx = (uint8_t)((fi + 1u) & 7u);

            if (emu->echo_mode != SDSP_ECHO_OFF) {
                out_l += (fl * (int32_t)emu->echo_vol_l) >> 7;
                out_r += (fr * (int32_t)emu->echo_vol_r) >> 7;
            }

            /* Cross-subtle stereo echo feedback */
            int32_t fb_l = echo_in_l + ((fl * (int32_t)emu->echo_fb) >> 7);
            int32_t fb_r = echo_in_r + ((fr * (int32_t)emu->echo_fb) >> 7);
            emu->echo_buf_l[epos] = clamp_i16(fb_l);
            emu->echo_buf_r[epos] = clamp_i16(fb_r);

            epos++;
            if (epos >= emu->echo_len) epos = 0u;
            emu->echo_pos = epos;
        }

        /* Apply user master volume (0..128) */
        int32_t mv = (int32_t)emu->master_vol;
        out_l = (out_l * mv) >> 7;
        out_r = (out_r * mv) >> 7;

        /* Subtle 1-pole S-DSP Gaussian warmth filter (~11 kHz @ 32 kHz: alpha = 0.75) */
        emu->lp_l += ((out_l - emu->lp_l) * 3) >> 2;
        emu->lp_r += ((out_r - emu->lp_r) * 3) >> 2;

        out_lr[2u * f]     = clamp_i16(emu->lp_l);
        out_lr[2u * f + 1] = clamp_i16(emu->lp_r);
    }
}
