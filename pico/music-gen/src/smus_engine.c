#include "smus_engine.h"
#include <string.h>

const char * const SMUS_STYLE_NAMES[SMUS_N_STYLES] = {
    "OVERWORLD", "BOSS", "WATER", "STARLIGHT",
    "DUNGEON", "FOREST", "CYBER", "VICTORY"
};

const char * const SMUS_SECTION_SHORT[SMUS_N_SECTIONS] = {
    "INT", "VRS", "CHR", "BRG"
};

const char * const SMUS_TEMP_NAMES[SMUS_N_TEMPS] = {
    "PUR", "BAL", "CRE", "WLD"
};

const char * const SMUS_CHORD_NAMES[16] = {
    "Cadd9", "Dm7", "Em7", "Fmaj7", "G", "Am7", "Bb", "D",
    "E", "A", "Bm7", "Fm", "Ab", "Cm", "G/B", "Esus4"
};

const char * const SMUS_AI_TIMBRE_SHORT[SMUS_N_AI_TIMBRES] = {
    "AAH", "OOH", "EEH", "OHH", "GLASS", "BRASS", "FLUTE", "CRYS"
};

static inline int8_t clamp_i8(int32_t x) {
    if (x < -127) return -127;
    if (x > 127) return 127;
    return (int8_t)x;
}

static inline uint16_t read_u16_le(const uint8_t *p) {
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

uint16_t smus_crc16_ccitt(const uint8_t *data, size_t len) {
    uint16_t crc = 0x0000u;
    for (size_t i = 0; i < len; i++) {
        crc ^= (uint16_t)data[i] << 8;
        for (int b = 0; b < 8; b++) {
            if (crc & 0x8000u) {
                crc = (uint16_t)((crc << 1) ^ 0x1021u);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

uint16_t smus_state_crc16(const SmusSession *sess) {
    return smus_crc16_ccitt((const uint8_t *)sess->h, sizeof(sess->h));
}

uint16_t smus_lfsr_next(uint16_t rng) {
    uint16_t lsb = rng & 1u;
    rng >>= 1;
    if (lsb) {
        rng ^= 0xB400u;
    }
    return rng;
}

void smus_get_style_meta(const uint8_t *model_bin, uint8_t style_id, SmusStyleMeta *out) {
    const uint8_t *p = model_bin + SMUS_OFF_STYLE_META + (size_t)(style_id & 7u) * 16u;
    out->bpm           = p[0];
    out->ticks_250hz   = p[1];
    out->lead_patch    = p[2];
    out->bass_patch    = p[3];
    out->chord_patch   = p[4];
    out->echo_fb       = p[5];
    out->echo_delay    = p[6];
    out->echo_vol      = p[7];
    out->lead_vol      = p[8];
    out->bass_vol      = p[9];
    out->chord_vol     = p[10];
    out->drum_vol      = p[11];
    out->accent_bgr555 = read_u16_le(p + 12);
    out->bg_bgr555     = read_u16_le(p + 14);
}

uint16_t smus_get_sdsp_pitch(const uint8_t *model_bin, int midi) {
    if (midi < SMUS_MIDI_BASE) midi = SMUS_MIDI_BASE;
    if (midi >= SMUS_MIDI_BASE + SMUS_N_PITCHES) midi = SMUS_MIDI_BASE + SMUS_N_PITCHES - 1;
    const uint8_t *p = model_bin + SMUS_OFF_SDSP_PITCH + (size_t)(midi - SMUS_MIDI_BASE) * 2u;
    return read_u16_le(p);
}

uint8_t smus_get_arc_section(const uint8_t *model_bin, uint32_t bar_index) {
    return model_bin[SMUS_OFF_SONG_ARC_SEC + (bar_index & 15u)];
}

uint8_t smus_get_arc_pos(const uint8_t *model_bin, uint32_t bar_index) {
    return model_bin[SMUS_OFF_SONG_ARC_POS + (bar_index & 15u)];
}

void smus_init_session(SmusSession *sess, uint16_t seed_u16) {
    memset(sess->h, 0, sizeof(sess->h));
    uint16_t rng = (uint16_t)(seed_u16 ^ 0x9E37u);
    if (rng == 0u) rng = 0xACE1u;
    sess->rng = rng;
    sess->bar_index = 0u;
}

/* ============================================================================
 * Engine A: Pure-Integer 1.58-Bit Ternary MinGRU + ReLU FFN
 * ============================================================================
 * Each M x 64 ternary block in music_llm.bin is laid out as:
 *   - M * 16 bytes packed ternary weights (4 weights/byte, 2 bits each: 1=+1, 2=-1, 0/3=0)
 *   - M bytes int8 bias
 *   - 2 bytes uint16 LE mult_q15
 */

static inline int8_t scaled_dot_row_64(
    const uint8_t *block_base,
    uint32_t rows,
    uint32_t row_idx,
    const int8_t vec[64]
) {
    const uint8_t *wrow = block_base + row_idx * 16u;
    const int8_t *bias = (const int8_t *)(block_base + rows * 16u);
    const uint16_t mult_q15 = read_u16_le(block_base + rows * 17u);

    int32_t acc = 0;
    const int8_t *vp = vec;

    for (int b = 0; b < 16; b++) {
        uint32_t byte = wrow[b];
        uint32_t c0 = byte & 3u;
        uint32_t c1 = (byte >> 2) & 3u;
        uint32_t c2 = (byte >> 4) & 3u;
        uint32_t c3 = (byte >> 6) & 3u;

        if (c0 == 1u) acc += vp[0];
        else if (c0 == 2u) acc -= vp[0];

        if (c1 == 1u) acc += vp[1];
        else if (c1 == 2u) acc -= vp[1];

        if (c2 == 1u) acc += vp[2];
        else if (c2 == 2u) acc -= vp[2];

        if (c3 == 1u) acc += vp[3];
        else if (c3 == 2u) acc -= vp[3];

        vp += 4;
    }

    int32_t prod = acc * (int32_t)mult_q15;
    int32_t val = prod >> 15;
    return clamp_i8(val + (int32_t)bias[row_idx]);
}

static void forward_layers(
    const uint8_t *model_bin,
    uint8_t tok,
    int8_t h[SMUS_N_LAYERS][SMUS_D_MODEL],
    int8_t out_x[SMUS_D_MODEL]
) {
    const int8_t *emb = (const int8_t *)(model_bin + SMUS_OFF_EMB + (size_t)tok * SMUS_D_MODEL);
    memcpy(out_x, emb, SMUS_D_MODEL);

    const uint8_t *sig_lut = model_bin + SMUS_OFF_SIGMOID;
    const int8_t  *tanh_lut = (const int8_t *)(model_bin + SMUS_OFF_TANH);

    /* Each 64x64 ternary block = 64*16 + 64 + 2 = 1090 B; 5 blocks/layer = 5450 B */
    const uint32_t BLOCK_64_BYTES = 1090u;
    const uint32_t LAYER_BYTES = 5450u;

    int8_t tmp[SMUS_D_FF];

    for (uint32_t l = 0; l < SMUS_N_LAYERS; l++) {
        const uint8_t *lbase = model_bin + SMUS_OFF_LAYERS + l * LAYER_BYTES;
        const uint8_t *w_z  = lbase;
        const uint8_t *w_h  = lbase + 1u * BLOCK_64_BYTES;
        const uint8_t *w_o  = lbase + 2u * BLOCK_64_BYTES;
        const uint8_t *w_up = lbase + 3u * BLOCK_64_BYTES;
        const uint8_t *w_dn = lbase + 4u * BLOCK_64_BYTES;

        int8_t *hl = h[l];

        for (uint32_t i = 0; i < SMUS_D_MODEL; i++) {
            int32_t z_pre = scaled_dot_row_64(w_z, SMUS_D_MODEL, i, out_x);
            int32_t h_pre = scaled_dot_row_64(w_h, SMUS_D_MODEL, i, out_x);
            int32_t z_u8  = (int32_t)sig_lut[z_pre + 128];
            int32_t ht_i8 = (int32_t)tanh_lut[h_pre + 128];
            int32_t num   = (255 - z_u8) * ((int32_t)hl[i] + 128)
                          + z_u8 * (ht_i8 + 128) + 128;
            hl[i] = clamp_i8((num >> 8) - 128);
        }

        for (uint32_t j = 0; j < SMUS_D_MODEL; j++) {
            int32_t o_val = scaled_dot_row_64(w_o, SMUS_D_MODEL, j, hl);
            out_x[j] = clamp_i8((int32_t)out_x[j] + o_val);
        }

        for (uint32_t m = 0; m < SMUS_D_FF; m++) {
            int8_t v = scaled_dot_row_64(w_up, SMUS_D_FF, m, out_x);
            tmp[m] = v > 0 ? v : 0;
        }

        for (uint32_t j = 0; j < SMUS_D_MODEL; j++) {
            int32_t d_val = scaled_dot_row_64(w_dn, SMUS_D_MODEL, j, tmp);
            out_x[j] = clamp_i8((int32_t)out_x[j] + d_val);
        }
    }
}

void smus_generate_bar(
    const uint8_t *model_bin,
    uint8_t style_id,
    uint8_t section_id,
    uint8_t phrase_pos,
    uint8_t temp_idx,
    SmusSession *sess,
    uint8_t out_tokens[SMUS_TOKENS_PER_BAR]
) {
    const uint8_t *slot_bounds = model_bin + SMUS_OFF_SLOT_BOUNDS;
    const uint8_t *exp_lut     = model_bin + SMUS_OFF_EXP + (size_t)(temp_idx & 3u) * 256u;
    const uint8_t *lm_head     = model_bin + SMUS_OFF_LM_HEAD;

    int8_t x[SMUS_D_MODEL];

    /* Bar Conditioning Prefix Steps 0 & 1 (layers only, no LFSR step) */
    forward_layers(model_bin, (uint8_t)(SMUS_STYLE_TOK_BASE + (style_id & 7u)), sess->h, x);
    forward_layers(model_bin, (uint8_t)(SMUS_SECTION_TOK_BASE + (section_id & 3u)), sess->h, x);

    uint8_t tok = (uint8_t)(SMUS_POS_TOK_BASE + (phrase_pos & 3u));
    uint16_t cur_rng = sess->rng;

    int32_t top_vals[SMUS_TOP_K];
    uint8_t top_ids[SMUS_TOP_K];
    uint8_t weights[SMUS_TOP_K];

    for (uint32_t pos = 0; pos < SMUS_TOKENS_PER_BAR; pos++) {
        uint8_t lo = slot_bounds[pos * 2u];
        uint8_t hi = slot_bounds[pos * 2u + 1u];

        forward_layers(model_bin, tok, sess->h, x);

        uint32_t span = (uint32_t)(hi - lo + 1u);
        uint32_t k_lim = span < SMUS_TOP_K ? span : SMUS_TOP_K;
        uint32_t count = 0;

        for (uint32_t v = lo; v <= hi; v++) {
            int32_t val = (int32_t)scaled_dot_row_64(lm_head, SMUS_M_OUT, v, x);
            int32_t insert_at = -1;
            for (uint32_t idx = 0; idx < count; idx++) {
                if (val > top_vals[idx]) {
                    insert_at = (int32_t)idx;
                    break;
                }
            }
            if (insert_at != -1) {
                uint32_t end = count < (k_lim - 1u) ? count : (k_lim - 1u);
                for (uint32_t k = end; k > (uint32_t)insert_at; k--) {
                    top_vals[k] = top_vals[k - 1u];
                    top_ids[k]  = top_ids[k - 1u];
                }
                top_vals[insert_at] = val;
                top_ids[insert_at]  = (uint8_t)v;
                if (count < k_lim) count++;
            } else if (count < k_lim) {
                top_vals[count] = val;
                top_ids[count]  = (uint8_t)v;
                count++;
            }
        }

        int32_t max_v = top_vals[0];
        uint32_t sum_w = 0;
        for (uint32_t i = 0; i < count; i++) {
            int32_t diff = max_v - top_vals[i];
            if (diff > 255) diff = 255;
            uint8_t w = exp_lut[diff];
            weights[i] = w;
            sum_w += w;
        }

        cur_rng = smus_lfsr_next(cur_rng);
        uint32_t thresh = ((uint32_t)(cur_rng & 0xFFu) * sum_w) >> 8;
        uint32_t acc = 0;
        uint8_t chosen = top_ids[count - 1u];
        for (uint32_t i = 0; i < count; i++) {
            acc += weights[i];
            if (acc > thresh) {
                chosen = top_ids[i];
                break;
            }
        }

        out_tokens[pos] = chosen;
        tok = chosen;
    }

    /* Bar Tail State Commit: feed final LEAD_EXPR_B3 (slot 29) back into persistent h */
    forward_layers(model_bin, out_tokens[SMUS_TOKENS_PER_BAR - 1u], sess->h, x);
    sess->rng = cur_rng;
}

/* ============================================================================
 * Engine B: Pure-Integer On-Chip Formant/FM BRR Synthesizer (72 Bytes)
 * ============================================================================ */

void smus_synth_ai_brr_patch(
    const uint8_t *model_bin,
    uint8_t timbre_id,
    uint32_t bar_idx,
    uint8_t out_brr[SMUS_AI_BRR_BYTES]
) {
    const int8_t *base_w = (const int8_t *)(model_bin + SMUS_OFF_FORMANT_TABLES + (size_t)(timbre_id & 7u) * 8u);
    const int8_t *lfo    = (const int8_t *)(model_bin + SMUS_OFF_BREATH_LFO);
    const int8_t *sin128 = (const int8_t *)(model_bin + SMUS_OFF_SIN128);

    int8_t w[8];
    w[0] = base_w[0];
    for (uint32_t j = 1; j < 8; j++) {
        int8_t bw = base_w[j];
        w[j] = (bw != 0) ? clamp_i8((int32_t)bw + (int32_t)lfo[(bar_idx + j) & 7u]) : 0;
    }

    int16_t pcm[SMUS_AI_PCM_SAMPLES];
    for (uint32_t i = 0; i < SMUS_AI_PCM_SAMPLES; i++) {
        int32_t acc = 0;
        for (uint32_t j = 0; j < 8; j++) {
            acc += (int32_t)w[j] * (int32_t)sin128[((j + 1u) * i) & 127u];
        }
        int32_t s = acc >> 1;
        if (s < -14336) s = -14336;
        else if (s > 14336) s = 14336;
        pcm[i] = (int16_t)s;
    }

    int32_t prev_old1 = 0;
    uint8_t nibs[16];
    uint8_t best_nibs[16];

    for (uint32_t b = 0; b < 8; b++) {
        uint32_t base = b * 16u;
        uint32_t dst  = b * 9u;

        if (b == 0u) {
            int32_t peak = 0;
            for (uint32_t m = 0; m < 16; m++) {
                int32_t a = pcm[base + m];
                if (a < 0) a = -a;
                if (a > peak) peak = a;
            }
            int32_t shift = 0;
            while (shift < 12 && ((7 << shift) >> 1) < peak) {
                shift++;
            }

            int32_t old1 = 0;
            int32_t half = shift >= 2 ? (1 << (shift - 2)) : 0;
            int32_t rsh  = shift - 1;
            for (uint32_t m = 0; m < 16; m++) {
                int32_t x = pcm[base + m];
                int32_t q;
                if (shift == 0) q = x << 1;
                else if (shift == 1) q = x;
                else q = (x + half) >> rsh;
                if (q < -8) q = -8;
                else if (q > 7) q = 7;
                old1 = (q << shift) >> 1;
                nibs[m] = (uint8_t)(q & 0x0F);
            }

            out_brr[dst] = (uint8_t)((shift << 4) | 0x02);
            for (uint32_t k = 0; k < 8; k++) {
                out_brr[dst + 1u + k] = (uint8_t)((nibs[2u * k] << 4) | nibs[2u * k + 1u]);
            }
            prev_old1 = old1;
        } else {
            int32_t best_err   = 0x7FFF;
            int32_t best_shift = 12;
            int32_t best_old1  = prev_old1;
            memset(best_nibs, 0, sizeof(best_nibs));

            for (int32_t shift = 4; shift <= 12; shift++) {
                int32_t cur_old1 = prev_old1;
                int32_t err = 0;
                int ok = 1;
                int32_t half = 1 << (shift - 2);
                int32_t rsh  = shift - 1;

                for (uint32_t m = 0; m < 16; m++) {
                    int32_t x = pcm[base + m];
                    int32_t pred = cur_old1 + ((-cur_old1) >> 4);
                    int32_t diff = x - pred;
                    int32_t q = (diff + half) >> rsh;
                    if (q < -8) q = -8;
                    else if (q > 7) q = 7;
                    int32_t dec = pred + ((q << shift) >> 1);
                    if (dec < -16384 || dec > 16383) {
                        ok = 0;
                        break;
                    }
                    int32_t ae = x - dec;
                    if (ae < 0) ae = -ae;
                    err += (ae >> 2);
                    if (err > 0x7FFF) err = 0x7FFF;
                    nibs[m] = (uint8_t)(q & 0x0F);
                    cur_old1 = dec;
                }

                if (ok && err < best_err) {
                    best_err = err;
                    best_shift = shift;
                    best_old1 = cur_old1;
                    memcpy(best_nibs, nibs, sizeof(best_nibs));
                }
            }

            out_brr[dst] = (uint8_t)((best_shift << 4) | 0x06 | (b == 7u ? 0x01 : 0x00));
            for (uint32_t k = 0; k < 8; k++) {
                out_brr[dst + 1u + k] = (uint8_t)((best_nibs[2u * k] << 4) | best_nibs[2u * k + 1u]);
            }
            prev_old1 = best_old1;
        }
    }
}

/* ============================================================================
 * Exact Sony S-DSP 4-Filter Integer BRR Decoder (Filters 0..3)
 * ============================================================================ */

static inline int32_t sdsp_filter_pred(uint32_t flt, int32_t p1, int32_t p2) {
    if (flt == 0u) return 0;
    if (flt == 1u) return p1 + ((-p1) >> 4);
    if (flt == 2u) return (p1 << 1) + ((-p1 * 3) >> 5) - p2 + (p2 >> 4);
    return (p1 << 1) + ((-p1 * 13) >> 6) - p2 + ((p2 * 3) >> 4);
}

static inline int16_t sdsp_clamp15(int32_t s) {
    if (s > 32767) s = 32767;
    else if (s < -32768) s = -32768;
    s &= 0x7FFF;
    if (s >= 0x4000) s -= 0x8000;
    return (int16_t)s;
}

size_t smus_decode_brr(const uint8_t *brr_bytes, size_t brr_len, int16_t *out_pcm) {
    size_t n_blocks = brr_len / 9u;
    int32_t p1 = 0;
    int32_t p2 = 0;
    size_t out_idx = 0;

    for (size_t b = 0; b < n_blocks; b++) {
        const uint8_t *blk = brr_bytes + b * 9u;
        uint32_t hdr   = blk[0];
        uint32_t shift = (hdr >> 4) & 0x0Fu;
        uint32_t flt   = (hdr >> 2) & 0x03u;

        for (size_t bi = 0; bi < 8; bi++) {
            uint8_t byte = blk[1u + bi];
            for (int t = 0; t < 2; t++) {
                int32_t nib = (t == 0) ? ((byte >> 4) & 0x0F) : (byte & 0x0F);
                int32_t sn  = (nib >= 8) ? (nib - 16) : nib;
                int32_t delta = (shift <= 12u) ? ((sn << shift) >> 1) : (sn < 0 ? -2048 : 0);
                int32_t pred  = sdsp_filter_pred(flt, p1, p2);
                int16_t s     = sdsp_clamp15(pred + delta);
                out_pcm[out_idx++] = s;
                p2 = p1;
                p1 = s;
            }
        }
    }
    return out_idx;
}

void smus_compose_next_bar(
    const uint8_t *model_bin,
    SmusSession *sess,
    uint8_t style_id,
    uint8_t temp_idx,
    SmusBarPacket *out_pkt
) {
    uint32_t bar_idx = sess->bar_index;
    uint8_t sec  = smus_get_arc_section(model_bin, bar_idx);
    uint8_t ppos = smus_get_arc_pos(model_bin, bar_idx);

    smus_generate_bar(model_bin, style_id, sec, ppos, temp_idx, sess, out_pkt->tokens);

    uint8_t timbre_id = (uint8_t)((out_pkt->tokens[4] - 28u) & 7u);
    smus_synth_ai_brr_patch(model_bin, timbre_id, bar_idx, out_pkt->ai_brr);
    smus_decode_brr(out_pkt->ai_brr, SMUS_AI_BRR_BYTES, out_pkt->ai_pcm);

    out_pkt->style_id     = style_id & 7u;
    out_pkt->section_id   = sec;
    out_pkt->phrase_pos   = ppos;
    out_pkt->ai_timbre_id = timbre_id;
    out_pkt->bar_index    = bar_idx;

    sess->bar_index = bar_idx + 1u;
}
