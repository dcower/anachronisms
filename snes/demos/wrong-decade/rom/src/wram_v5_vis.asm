; ============================================================================
; WRONG DECADE v5 — WRAM-Resident Winamp 32-Band Spectrum + 96x16 Connected-Pixel
; Oscilloscope + Live 4-Channel ProTracker Engine ($7E:A000..$7E:B7FF)
; 100% RON=1 safe: ZERO Cart ROM or Cart SRAM reads inside this file!
; ============================================================================
; Jump Table @ $7E:A000:
;   $7E:A000: V5UpdateSpectrum (jsl $7EA000) — 32-band pitch-tracked FFT + 192B BG2 map
;   $7E:A004: V5RenderScope    (jsl $7EA004) — 96x16 connected-pixel 4bpp scope (768B)
;   $7E:A008: V5EmitTrackerOam (jsl $7EA008) — Live 4-ch ProTracker tape via oam_font8
;   $7E:A00C: V5RecordRow      (jsl $7EA00C) — Step ProTracker tape on new SPC_ROW
;   $7E:A010: V5RecordMlToken  (jsl $7EA010) — Stream live MinGRU token on Freeze-Beats
; ============================================================================

V5CodeSrc:
base $A000

V5JumpSpectrum:    jsr V5UpdateSpectrum   : rtl  ; $A000
V5JumpScope:       jsr V5RenderScope      : rtl  ; $A004
V5JumpPianoOam:    jsr V5EmitPianoRollOam : rtl  ; $A008
V5JumpNoop:        rtl : nop : nop : nop         ; $A00C (unused slot)
V5JumpAppendNote:  jsr V5AppendPianoNote  : rtl  ; $A010
V5JumpAppendW1:    jsr V5AppendW1Token       : rtl  ; $A014
V5JumpSeedLeadAp:  jsr V5SeedLeadApFromLeadA : rtl  ; $A018
V5JumpLsdPal:      jsr V5UpdateLsdCrossfadePal : rtl ; $A01C
V5JumpFlatChrome:  jsr V5BlendFlatToChrome     : rtl ; $A020
V5JumpMoltenChr:   jsr V5BlendMoltenToChrome   : rtl ; $A024
V5JumpBg2PouetPal: jsr V5UpdateBg2PouetPal     : rtl ; $A028
V5JumpRidgeHdma:   jsr V5BuildRidgeHdma        : rtl ; $A02C

; ============================================================================
; 1. V5UpdateSpectrum: Full-Width 32-Band Pitch-Tracked Winamp Spectrum Analyzer
;    Reads live S-DSP !EQ_RAW[0..7], !SPC_LEAD_PITCH, !SPC_KICK_ENVX, !SPC_SNARE_HIT
;    Writes 32-col x 3-row BG2 tilemap (!WINAMP_MAP, 192 B, Pal 1 + Prio 1) -> VRAM!
; ============================================================================
V5UpdateSpectrum:
    phb
    sep #$20 : lda #$7E : pha : plb
    rep #$30

    lda !VIS_MODE : bit #$0003 : bne + : jmp .sp_exit : +

    ; Set destination VRAM word address: bit0 -> rows 23..25 ($5AE0), bit1 -> Act V rows 19..21 ($5A60)
    bit #$0002 : bne .sp_act5_dst
    lda.w #$5AE0 : sta !WINAMP_VRAM_DST : bra .sp_clr
.sp_act5_dst:
    lda.w #$5A60 : sta !WINAMP_VRAM_DST

.sp_clr:
    ; Zero !WINAMP_RAW[0..31] (16 words)
    ldx #$0000
    lda #$0000
.sp_zlp:
    sta.w !WINAMP_RAW,x : inx : inx : cpx.w #32 : bne .sp_zlp

    ; v8 Twist Live Proof (#785): when VIS_MODE bit 4 ($0010) active, drive 32-band meter from REAL MinGRU logits!
    lda !VIS_MODE : bit #$0010 : beq .sp_audio
    ldx #$0000
.sp_ml_lp:
    lda.w !ML_VIS_BARS,x : sta.w !WINAMP_RAW,x
    inx : inx : cpx.w #32 : bne .sp_ml_lp
    jmp .sp_ballistics
.sp_audio:

    ; ---- A. Sub-Bass & Kick Wall (Bands 0..5) ----
    ; kick_h = (SPC_KICK_ENVX >> 3) + (EQ_RAW[4] >> 1) [0..23]
    lda.w !EQ_RAW+4 : and #$000F : lsr a : sta !NMI_T0
    lda !SPC_KICK_ENVX : lsr a : lsr a : lsr a : clc : adc !NMI_T0
    cmp.w #24 : bcc .kh_ok : lda.w #24
.kh_ok:
    sta !NMI_T0              ; NMI_T0 = kick_h
    ; bass_h = EQ_RAW[3] + (EQ_RAW[3] >> 2) [0..18]
    lda.w !EQ_RAW+3 : and #$000F : sta !NMI_T1 : lsr a : lsr a : clc : adc !NMI_T1
    sta !NMI_T1              ; NMI_T1 = bass_h

    ; band 0 = (kick*3)>>2, band 1 = kick, band 2 = max(kick, bass) + 2, band 3 = bass + (kick>>2), band 4 = bass, band 5 = (bass*3)>>2
    lda !NMI_T0 : lsr a : sta !NMI_T2 : lsr a : clc : adc !NMI_T2 : ldx.w #0 : jsr V5MaxBand
    lda !NMI_T0 : ldx.w #1 : jsr V5MaxBand
    lda !NMI_T0 : cmp !NMI_T1 : bcs .b2k : lda !NMI_T1
.b2k:
    ldx.w #2 : jsr V5MaxBand
    lda !NMI_T0 : lsr a : lsr a : clc : adc !NMI_T1 : ldx.w #3 : jsr V5MaxBand
    lda !NMI_T1 : ldx.w #4 : jsr V5MaxBand
    lda !NMI_T1 : lsr a : sta !NMI_T2 : lsr a : clc : adc !NMI_T2 : ldx.w #5 : jsr V5MaxBand

    ; ---- B. Low-Mid: Bass 2nd/3rd Harmonics + V2 Chord Arp Shimmer (Bands 6..14 -> ZERO dead middle gap!) ----
    ; Bass harmonics bridge cols 6..12 continuously even when V2 arp rests!
    lda !NMI_T1 : lsr a : sta !NMI_T2 : lsr a : clc : adc !NMI_T2 ; 0.75x bass
    ldx.w #6 : jsr V5MaxBand
    lda !NMI_T2 : lsr a : lsr a : clc : adc !NMI_T2               ; 0.62x bass
    ldx.w #7 : jsr V5MaxBand
    lda !NMI_T2 : ldx.w #8 : jsr V5MaxBand                        ; 0.50x bass
    ldx.w #9 : jsr V5MaxBand
    lda !NMI_T2 : lsr a : sta !NMI_T0 : lsr a : clc : adc !NMI_T0 ; 0.37x bass
    ldx.w #10 : jsr V5MaxBand
    ldx.w #11 : jsr V5MaxBand
    lda !NMI_T0 : ldx.w #12 : jsr V5MaxBand                       ; 0.25x bass
    ; V2 Chord Arp shimmer dances across cols 7..14 (center 9..12 + ±2 shoulders!)
    lda.w !EQ_RAW+2 : and #$000F : sta !NMI_T0 : lsr a : clc : adc !NMI_T0 : sta !NMI_T0 ; arp_h (0..22)
    lda !SPC_ROW : and #$0003 : clc : adc.w #9 : sta !NMI_T2      ; center in 9..12!
    tax : lda !NMI_T0 : jsr V5MaxBand
    lda !NMI_T0 : lsr a : clc : adc !NMI_T0 : lsr a               ; 0.75x arp
    ldx !NMI_T2 : dex : jsr V5MaxBand
    ldx !NMI_T2 : inx : jsr V5MaxBand
    lda !NMI_T0 : lsr a                                           ; 0.50x arp
    ldx !NMI_T2 : dex : dex : jsr V5MaxBand
    ldx !NMI_T2 : inx : inx : jsr V5MaxBand

    ; ---- C. LIVE PITCH-TRACKED MELODY MOUNTAIN (Bands 8..24 -> overlaps seamlessly w/ Low-Mid!) ----
    ; lead_h = EQ_RAW[0] + (EQ_RAW[0] >> 1) + (2 if nz) [0..24]
    lda.w !EQ_RAW+0 : and #$000F : beq .no_lead_b
    sta !NMI_T0 : lsr a : clc : adc !NMI_T0 : clc : adc.w #2
    cmp.w #24 : bcc .lh_ok : lda.w #24
.lh_ok:
    sta !NMI_T0              ; NMI_T0 = lead_h
    ; Map live SPC_LEAD_PITCH (0..63) -> center band pk_col in 11..20 (covers 8..23 cleanly!)
    lda !SPC_LEAD_PITCH : lsr a : lsr a
    cmp.w #10 : bcc .pc_ok : lda.w #9
.pc_ok:
    clc : adc.w #11 : sta !NMI_T2 ; NMI_T2 = pk_col (11..20)

    ; 7-band Gaussian-like FFT bell centered on pk_col!
    ldx !NMI_T2 : lda !NMI_T0 : jsr V5MaxBand                       ; center = 1.00x
    lda !NMI_T0 : lsr a : sta !NMI_T3 : lsr a : clc : adc !NMI_T3   ; 0.75x
    ldx !NMI_T2 : dex : jsr V5MaxBand
    ldx !NMI_T2 : inx : jsr V5MaxBand
    lda !NMI_T0 : lsr a                                             ; 0.50x
    ldx !NMI_T2 : dex : dex : jsr V5MaxBand
    ldx !NMI_T2 : inx : inx : jsr V5MaxBand
    lda !NMI_T0 : lsr a : lsr a                                     ; 0.25x
    ldx !NMI_T2 : dex : dex : dex : jsr V5MaxBand
    ldx !NMI_T2 : inx : inx : inx : jsr V5MaxBand
.no_lead_b:
    ; V1 Stereo Echo secondary harmonic lobe (offset +3 from pitch!)
    lda.w !EQ_RAW+1 : and #$000F : beq .no_echo_b
    sta !NMI_T0 : lsr a : lsr a : clc : adc !NMI_T0 : sta !NMI_T0   ; 1.25x echo
    lda !SPC_LEAD_PITCH : lsr a : lsr a : cmp.w #8 : bcc .ec_ok : lda.w #7
.ec_ok:
    clc : adc.w #14 : sta !NMI_T2
    ldx !NMI_T2 : lda !NMI_T0 : jsr V5MaxBand
    lda !NMI_T0 : lsr a : ldx !NMI_T2 : dex : jsr V5MaxBand
    ldx !NMI_T2 : inx : jsr V5MaxBand
.no_echo_b:

    ; ---- D. Treble: Snare Crack (24..26) + Hi-Hat Sizzle (27..29) + Crash/Air (30..31) ----
    lda.w !EQ_RAW+5 : and #$000F : sta !NMI_T0 : lsr a : clc : adc !NMI_T0
    ldy !SPC_SNARE_HIT : beq .sn_ok : lda.w #22
.sn_ok:
    sta !NMI_T0
    ldx.w #25 : jsr V5MaxBand
    lda !NMI_T0 : lsr a : clc : adc !NMI_T0 : lsr a : ldx.w #24 : jsr V5MaxBand
    ldx.w #26 : jsr V5MaxBand

    lda.w !EQ_RAW+6 : and #$000F : sta !NMI_T0 : lsr a : clc : adc !NMI_T0 : sta !NMI_T0
    ldx.w #28 : jsr V5MaxBand
    lda !NMI_T0 : lsr a : clc : adc !NMI_T0 : lsr a : ldx.w #27 : jsr V5MaxBand
    ldx.w #29 : jsr V5MaxBand

    lda.w !EQ_RAW+7 : and #$000F : sta !NMI_T0 : lsr a : clc : adc !NMI_T0 : sta !NMI_T0
    ldx.w #30 : jsr V5MaxBand
    lda !NMI_T0 : lsr a : ldx.w #31 : jsr V5MaxBand

    ; ---- E. Winamp Ballistics + Peak-Hold + 192 B BG2 Tilemap Encode (col = 0..31) ----
.sp_ballistics:
    stz !NMI_T3              ; col = 0..31
.col_lp:
    ldx !NMI_T3
    sep #$20
    lda.w !WINAMP_RAW,x
    cmp.w !WINAMP_H,x : bcs .w_atk
    lda.w !WINAMP_H,x : beq .w_pk
    cmp #14 : bcs .w_fast_dec
    lda !TEL_VBLANKS : and #$02 : bne .w_pk
.w_fast_dec:
    lda.w !WINAMP_H,x : dec a
.w_atk:
    sta.w !WINAMP_H,x
.w_pk:
    lda.w !WINAMP_H,x : cmp.w !WINAMP_PK,x : bcc .w_pdec
    sta.w !WINAMP_PK,x : lda #14 : sta.w !WINAMP_HOLD,x : bra .w_enc
.w_pdec:
    lda.w !WINAMP_HOLD,x : beq .w_pdrp : dec a : sta.w !WINAMP_HOLD,x : bra .w_enc
.w_pdrp:
    lda !TEL_VBLANKS : and #$03 : bne .w_enc
    lda.w !WINAMP_PK,x : beq .w_enc : dec a : sta.w !WINAMP_PK,x
.w_enc:
    rep #$20
    lda.w !WINAMP_H,x  : and #$00FF : sta !NMI_T0 ; h (0..24)
    lda.w !WINAMP_PK,x : and #$00FF : sta !NMI_T1 ; pk (0..24)
    txa : asl a : tay                              ; Y = col * 2 (0..62)

    ; Row 2 (Bottom, heights 1..8 -> tiles 217..220 = $24D9..$24DC, offset +128)
    lda !NMI_T0 : beq .r2_pk
    cmp.w #8 : bcc .r2_part
    lda.w #$24DC : bra .r2_st
.r2_part:
    dec a : lsr a : clc : adc.w #$24D9 : bra .r2_st
.r2_pk:
    ; v12: Suppress orphan floating white peak dots when column is empty (pk <= 2 OR Twist Break BG2_MODE==6)!
    lda !BG2_MODE : cmp.w #6 : beq .r2_zero
    lda !NMI_T1 : cmp.w #3 : bcc .r2_zero : cmp.w #9 : bcs .r2_zero
    jsr V5PeakTile : bra .r2_st
.r2_zero:
    lda #$0000
.r2_st:
    sta.w !WINAMP_MAP+128,y

    ; Row 1 (Mid, heights 9..16 -> tiles 221..224 = $24DD..$24E0, offset +64)
    lda !NMI_T0 : sec : sbc.w #8 : bmi .r1_pk : beq .r1_pk
    cmp.w #8 : bcc .r1_part
    lda.w #$24E0 : bra .r1_st
.r1_part:
    dec a : lsr a : clc : adc.w #$24DD : bra .r1_st
.r1_pk:
    lda !NMI_T1 : sec : sbc.w #8 : bmi .r1_zero : beq .r1_zero
    cmp.w #9 : bcs .r1_zero
    jsr V5PeakTile : bra .r1_st
.r1_zero:
    lda #$0000
.r1_st:
    sta.w !WINAMP_MAP+64,y

    ; Row 0 (Top, heights 17..24 -> tiles 225..228 = $24E1..$24E4, offset +0)
    lda !NMI_T0 : sec : sbc.w #16 : bmi .r0_pk : beq .r0_pk
    cmp.w #8 : bcc .r0_part
    lda.w #$24E4 : bra .r0_st
.r0_part:
    dec a : lsr a : clc : adc.w #$24E1 : bra .r0_st
.r0_pk:
    lda !NMI_T1 : sec : sbc.w #16 : bmi .r0_zero : beq .r0_zero
    cmp.w #9 : bcs .r0_zero
    jsr V5PeakTile : bra .r0_st
.r0_zero:
    lda #$0000
.r0_st:
    sta.w !WINAMP_MAP+0,y

    inc !NMI_T3 : lda !NMI_T3 : cmp.w #32 : bcs + : jmp .col_lp : +
    lda #$0001 : sta !EQ_MAP_DMA_REQ

.sp_exit:
    plb
    rts

; Helper: V5MaxBand(X = col 0..31, A = val) — +50% punchy Winamp gain, clamps col & val<=24!
V5MaxBand:
    cpx.w #32 : bcs .mb_done
    cmp.w #0 : beq .mb_zero
    pha : lsr a : clc : adc 1,s : ply             ; *1.50 so peaks kiss blazing crimson/magenta top tier!
.mb_zero:
    cmp.w #24 : bcc .mb_c : lda.w #24
.mb_c:
    sep #$20
    cmp.w !WINAMP_RAW,x : bcc .mb_skip
    sta.w !WINAMP_RAW,x
.mb_skip:
    rep #$20
.mb_done:
    rts

; Helper: V5PeakTile(A = local height 1..8) -> BG2 tilemap word ($24E5..$24E7 = tiles 229..231!)
V5PeakTile:
    cmp.w #4 : bcc .pk_b
    cmp.w #7 : bcc .pk_m
    lda.w #$24E7 : rts       ; tile 231: top white cap (y=0..1)
.pk_m:
    lda.w #$24E6 : rts       ; tile 230: mid white cap (y=3..4)
.pk_b:
    lda.w #$24E5 : rts       ; tile 229: bot white cap (y=6..7)

; ============================================================================
; 2. V5RenderScope: 96 x 16 px TRUE CONNECTED-PIXEL WINAMP OSCILLOSCOPE!
;    Ultra-fast 48 x 2-px paired connected trace (~4,800 cycles = 8% of frame!)
;    Draws solid white-hot core (color 3) + neon cyan glow halo (color 1)
;    into 24 dynamic BG2 tiles ($C200..$C4FF -> VRAM $7E80..$7FFF, chars 232..255!)
; ============================================================================
V5RenderScope:
    phb
    sep #$20 : lda #$7E : pha : plb
    rep #$30

    lda !VIS_MODE : bit #$0004 : bne + : jmp .sc_exit : +

    ; 1. Fast clear bitplanes 0+1 (first 16 B) of all 22 tiles (11x2 = 88x16 px -> $7E80..$7FDF, ZERO $7FE0 border alias!)
    ldx #$0000
.sc_clr:
    stz.w !OSC_TILES+0,x  : stz.w !OSC_TILES+2,x  : stz.w !OSC_TILES+4,x  : stz.w !OSC_TILES+6,x
    stz.w !OSC_TILES+8,x  : stz.w !OSC_TILES+10,x : stz.w !OSC_TILES+12,x : stz.w !OSC_TILES+14,x
    txa : clc : adc.w #32 : tax
    cpx.w #704 : bne .sc_clr

    ; 2. Live audio-reactive carrier (lead pitch) + harmonic (bass/kick) + snare crackle!
    lda !SPC_LEAD_PITCH : and #$000F : clc : adc.w #9 : sta.w !OSC_S2 ; freq1 (9..24 per 2px step!)
    lda !TEL_VBLANKS : asl a : asl a : asl a : clc : adc !TEL_VBLANKS : and #$00FF : sta.w !OSC_S0
    lda !TEL_VBLANKS : asl a : asl a : clc : adc !TEL_VBLANKS : and #$00FF : sta.w !OSC_S1
    ; amp_mode: 0=quiet(±3), 1=mid(±5), 2=loud(±6) from Lead + Bass ENVX!
    lda.w !EQ_RAW+0 : and #$000F : sta !NMI_T0
    lda.w !EQ_RAW+3 : and #$000F : clc : adc !NMI_T0
    cmp.w #14 : bcs .sa2
    cmp.w #5  : bcs .sa1
    lda #$0000 : bra .sa_st
.sa1: lda #$0001 : bra .sa_st
.sa2: lda #$0002
.sa_st:
    sta.w !OSC_S3

    ; 3. Render 12 tile columns x 4 paired 2-px steps = 48 connected segments across 96 px!
    stz.w !OSC_S4            ; tx_off = 0, 32, ..., 352
    lda.w #$FFFF : sta.w !OSC_PREV_Y
.sc_tx_lp:
    stz.w !OSC_S5            ; pair = 0..3 ($C0, $30, $0C, $03)
.sc_px_lp:
    ; Unsigned sine 0..255 via EOR #$80 -> 0..15 in 4 shifts (ZERO sign-extension branches!)
    ldx.w !OSC_S0
    lda.w !SIN256_WRAM,x : and #$00FF : eor #$0080
    lsr a : lsr a : lsr a : lsr a ; 0..15!
    ldy.w !OSC_S3
    cpy.w #2 : beq .s1_ok
    cpy.w #1 : beq .s1_m
    lsr a : clc : adc.w #4 : bra .s1_ok ; mode 0: 4..11
.s1_m:
    sta !NMI_T0 : lsr a : lsr a : sta !NMI_T1
    lda !NMI_T0 : sec : sbc !NMI_T1 : clc : adc.w #2 ; mode 1: 2..13
.s1_ok:
    sta !NMI_T0
    ; 2nd harmonic bass ripple (-2..+1 px)
    ldx.w !OSC_S1
    lda.w !SIN256_WRAM,x : and #$00FF : eor #$0080
    lsr a : lsr a : lsr a : lsr a : lsr a : lsr a ; 0..3
    clc : adc !NMI_T0 : dec a
    ; Snare crackle jitter (±2 px alternating) when SPC_SNARE_HIT != 0 — preserve A!
    ldy !SPC_SNARE_HIT : beq .s_nosn
    pha : lda.w !OSC_S5 : bit #$0001 : beq .sn_add
    pla : dec a : dec a : bra .s_nosn
.sn_add:
    pla : inc a : inc a
.s_nosn:
    ; Clamp cleanly into [1..14] (explicit signed check via cmp #$8000 so ldy NEVER masks negative $FFFF!)
    cmp.w #$8000 : bcc .sy_lo : lda.w #1 : bra .sy_ok
.sy_lo:
    cmp.w #1 : bcs .sy_hi : lda.w #1 : bra .sy_ok
.sy_hi:
    cmp.w #15 : bcc .sy_ok : lda.w #14
.sy_ok:
    sta !NMI_T1              ; NMI_T1 = cur_y (1..14)

    ; Vertical connected span [y_lo .. y_hi] from prev_y to cur_y!
    lda.w !OSC_PREV_Y : bpl .has_prev
    lda !NMI_T1
.has_prev:
    cmp !NMI_T1 : bcc .sp_ord
    sta !NMI_T3 : lda !NMI_T1 : sta !NMI_T2 : bra .sp_draw
.sp_ord:
    sta !NMI_T2 : lda !NMI_T1 : sta !NMI_T3
.sp_draw:
    lda !NMI_T1 : sta.w !OSC_PREV_Y

    ; 2-px paired bitmask ($C0, $30, $0C, $03) in both low & high bytes (= color 3 white-hot core!)
    ldx.w !OSC_S5
    lda.w ScopePairMaskLut,x : and #$00FF : sta !NMI_T0
    xba : ora !NMI_T0 : sta !NMI_T0

    ; Fast LUT halo above y_lo & below y_hi (bitplane 0 ONLY = color 1 neon cyan glow!)
    lda !NMI_T2 : dec a : asl a : tax
    lda.w ScopeRowOffLut,x : clc : adc.w !OSC_S4 : tax
    sep #$20 : lda.w !OSC_TILES,x : ora !NMI_T0 : sta.w !OSC_TILES,x : rep #$20
    lda !NMI_T3 : inc a : asl a : tax
    lda.w ScopeRowOffLut,x : clc : adc.w !OSC_S4 : tax
    sep #$20 : lda.w !OSC_TILES,x : ora !NMI_T0 : sta.w !OSC_TILES,x : rep #$20

    ; Connected vertical white-hot core from y_lo..y_hi via fast ScopeRowOffLut!
    lda !NMI_T2 : asl a : tay
    lda !NMI_T3 : asl a : sta.w !OSC_S6
.span_lp:
    lda.w ScopeRowOffLut,y : clc : adc.w !OSC_S4 : tax
    lda.w !OSC_TILES,x : ora !NMI_T0 : sta.w !OSC_TILES,x
    cpy.w !OSC_S6 : beq .span_done
    iny : iny : bra .span_lp
.span_done:
    lda.w !OSC_S0 : clc : adc.w !OSC_S2 : and #$00FF : sta.w !OSC_S0
    lda.w !OSC_S1 : clc : adc.w #7      : and #$00FF : sta.w !OSC_S1

    inc.w !OSC_S5 : lda.w !OSC_S5 : cmp.w #4 : bcs + : jmp .sc_px_lp : +
    lda.w !OSC_S4 : clc : adc.w #32 : sta.w !OSC_S4
    cmp.w #352 : bcs + : jmp .sc_tx_lp : + ; 11 columns x 32 B = 352 B!

    lda #$0001 : sta !SCOPE_DMA_REQ

.sc_exit:
    plb
    rts

ScopePairMaskLut:
    db $C0, $30, $0C, $03

ScopeRowOffLut:
    dw 0, 2, 4, 6, 8, 10, 12, 14
    dw 352, 354, 356, 358, 360, 362, 364, 366

; ============================================================================
; 3. V5AppendPianoNote: Append REAL MinGRU melody note (bar, row, pitch, dur)
;    into live Piano Roll phrase buffer (!PR_BUF_W1/LEADA/LEADB/LEDAP)!
;    Inputs in WRAM: !PR_TARG_BUF (0..3), !PR_ARG_POS (0..63), !PR_ARG_PITCH (57..79), !PR_ARG_DUR (1..16)
; ============================================================================
V5AppendPianoNote:
    phb
    sep #$20 : lda #$7E : pha : plb
    rep #$30

    lda.w !PR_TARG_BUF : and #$0007 : sta.w !PR_GEN_BUF
    asl a : tax
    lda.w !PR_COUNTS,x : cmp.w #32 : bcc + : jmp .ap_done : + ; cap 32 notes per 4-bar phrase
    ; dest = !PR_BUF_W1 + buf*128 + cnt*4
    asl a : asl a : sta.w !PR_T0
    lda.w !PR_TARG_BUF : and #$0007 : xba : lsr a : clc : adc.w !PR_T0 : tay ; Y = dest offset in $C500..$C6FF

    ; Update live write-head cursor = pos64 + min(dur, 4) (clamped <= 63)
    lda.w !PR_ARG_POS : and #$003F : sta.w !PR_T1
    clc : adc.w !PR_ARG_DUR : cmp.w #64 : bcc .gc_ok : lda.w #63
.gc_ok:
    sta.w !PR_GEN_CUR

    ; Map pitch_tok (57..79) -> pitch_y (0..19: high note E6=0 at top, low note C4=19 at bottom!)
    lda.w !PR_ARG_PITCH : sec : sbc.w #57 : bpl .py_lo : lda #$0000
.py_lo:
    cmp.w #20 : bcc .py_ok : lda.w #19
.py_ok:
    sta.w !PR_T2 : lda.w #19 : sec : sbc.w !PR_T2 : sta.w !PR_T2 ; PR_T2 = y_off (0..19)

    ; Map eff_dur (1..16) -> dur_tile (0=4px tile 245, 1=6px tile 246, 2=8px tile 247)
    lda.w !PR_ARG_DUR
    cmp.w #4 : bcs .dt2
    cmp.w #3 : beq .dt1
    lda #$0000 : bra .dt_ok
.dt1: lda #$0001 : bra .dt_ok
.dt2: lda #$0002
.dt_ok:
    sta.w !PR_T3

    ; Store 4-byte note record [pos64, y_off, dur_tile, dur_rows]!
    sep #$20
    lda.w !PR_T1 : sta.w !PR_BUF_W1+0,y
    lda.w !PR_T2 : sta.w !PR_BUF_W1+1,y
    lda.w !PR_T3 : sta.w !PR_BUF_W1+2,y
    lda.w !PR_ARG_DUR : sta.w !PR_BUF_W1+3,y
    rep #$20

    lda.w !PR_TARG_BUF : and #$0007 : asl a : tax
    inc.w !PR_COUNTS,x
.ap_done:
    plb
    rts

; ============================================================================
; 4. V5AppendW1Token(A = chord/bass/drum token 0..55): Progressively populate
;    W1 Bar 1 Decrunch Piano Roll left-to-right BEFORE LEAD_A starts at stage 13!
; ============================================================================
V5AppendW1Token:
    phb
    pha
    sep #$20 : lda #$7E : pha : plb
    rep #$30
    stz.w !PR_GEN_BUF
    lda.w !PR_COUNTS+0 : cmp.w #28 : bcs .w1_pop
    asl a : asl a : tay
    ; pos64 = cnt * 2 (advances 0..54 left-to-right across Bar 1 Decrunch!)
    lda.w !PR_COUNTS+0 : asl a : sta.w !PR_T1 : inc a : inc a : sta.w !PR_GEN_CUR
    pla
    ; Map token -> musical Y lane (0..18)
    and #$000F : sta.w !PR_T2 : lda.w #17 : sec : sbc.w !PR_T2 : sta.w !PR_T2
    sep #$20
    lda.w !PR_T1 : sta.w !PR_BUF_W1+0,y
    lda.w !PR_T2 : sta.w !PR_BUF_W1+1,y
    lda #1       : sta.w !PR_BUF_W1+2,y ; 6px pill
    lda #2       : sta.w !PR_BUF_W1+3,y
    rep #$20
    inc.w !PR_COUNTS+0
    plb : rts
.w1_pop:
    pla : plb : rts

; ============================================================================
; 4B. V5SeedLeadApFromLeadA: Copy LEAD_A bars 0..2 (pos64 < 48) -> LEAD_AP (buf 3)
;     so Act IV (b24..31) shows ALL 4 REAL BARS of LEAD_AP (bars 0..2 + new bar 3)!
; ============================================================================
V5SeedLeadApFromLeadA:
    phb
    sep #$20 : lda #$7E : pha : plb
    rep #$30
    stz.w !PR_COUNTS+6       ; reset LEAD_AP count = 0
    lda.w !PR_COUNTS+2 : beq .sl_done ; LEAD_A count
    sta.w !PR_T3
    ldx #$0000               ; src offset in !PR_BUF_LEADA
    ldy #$0000               ; dst offset in !PR_BUF_LEDAP
.sl_lp:
    lda.w !PR_BUF_LEADA+0,x : and #$00FF : cmp.w #48 : bcs .sl_nxt
    lda.w !PR_BUF_LEADA+0,x : sta.w !PR_BUF_LEDAP+0,y
    lda.w !PR_BUF_LEADA+2,x : sta.w !PR_BUF_LEDAP+2,y
    iny : iny : iny : iny
    inc.w !PR_COUNTS+6
.sl_nxt:
    inx : inx : inx : inx
    dec.w !PR_T3 : bne .sl_lp
.sl_done:
    lda.w #3 : sta.w !PR_GEN_BUF
    lda.w #48 : sta.w !PR_GEN_CUR
    plb
    rts

; ============================================================================
; 5. V5EmitPianoRollOam: Real Live Piano Roll (BOTH Progressive Gen & Playback!)
;    Tiles (oam_band3.bin #753):
;      245..247 ($F5..$F7): 4/6/8px glowing note bars w/ dark contrast outline
;      248 ($F8): Bright white vertical playhead / write-head laser cursor
;      249 ($F9): Subtle vertical 4-bar measure divider tick
;      250 ($FA): Blinding white-hot active / freshly-generated note flash pill!
; ============================================================================
V5EmitPianoRollOam:
    phb
    sep #$20 : lda #$7E : pha : plb
    rep #$30

    lda !VIS_MODE : bit #$0010 : bne .pr_gen_mode
    bit #$0008 : bne + : jmp .pr_exit : +
    jmp .pr_play_mode

; ---- MODE A: WIDE HEROIC LIVE PROOF PIANO ROLL (v8 Twist Proof b23 r8..b25 r7!) ----
; Region: x=16..239 (224 px wide = pos64*3.5), y=132..164 cleanly underneath "by a neural network" (y=58..108)!
.pr_gen_mode:
    ; 1. Emit 3 subtle measure dividers (tile 249=$F9, dotted line @ +3px -> x=69, 125, 181 hits exact 72, 128, 184!)
    lda.w #69  : jsr V5EmitDivGen
    lda.w #125 : jsr V5EmitDivGen
    lda.w #181 : jsr V5EmitDivGen

    ; 2. Emit bright white scanning write-head laser (tile 248=$F8, core @ +3px -> x=13+pos*3.5, stacked 4x @ y=132..156!)
    lda.w !PR_GEN_CUR : and #$003F : sta !NMI_T0
    asl a : clc : adc !NMI_T0 : sta !NMI_T1          ; pos*3
    lda !NMI_T0 : lsr a : clc : adc !NMI_T1 : clc : adc.w #13 : sta !NMI_T0 ; sx = 13 + pos*3.5
    lda.w #132 : sta !NMI_T1 : lda.w #$3EF8 : jsr V5FastOam8
    lda.w #140 : sta !NMI_T1 : lda.w #$3EF8 : jsr V5FastOam8
    lda.w #148 : sta !NMI_T1 : lda.w #$3EF8 : jsr V5FastOam8
    lda.w #156 : sta !NMI_T1 : lda.w #$3EF8 : jsr V5FastOam8

    ; 3. Emit ALL 0..cnt-1 progressively generated notes in active !PR_GEN_BUF!
    lda.w !PR_GEN_BUF : and #$0007 : asl a : tax
    lda.w !PR_COUNTS,x : bne + : jmp .pr_exit : +
    sta !NMI_T3              ; remaining count
    lda.w !PR_GEN_BUF : and #$0007 : xba : lsr a : tay ; Y = buf base offset in !PR_BUF_W1
.gm_lp:
    lda.w !PR_BUF_W1+0,y : and #$003F : sta !NMI_T0
    asl a : clc : adc !NMI_T0 : sta !NMI_T1
    lda !NMI_T0 : lsr a : clc : adc !NMI_T1 : clc : adc.w #16 : sta !NMI_T0 ; sx
    lda.w !PR_BUF_W1+1,y : and #$001F : clc : adc.w #135 : sta !NMI_T1      ; sy (135..154 inside 132..164!)
    ; Newest freshly generated note (NMI_T3 == 1) flashes blinding white-hot tile 250 ($FA)!
    lda !NMI_T3 : cmp.w #1 : beq .gm_new
    lda.w !PR_BUF_W1+2,y : and #$0003 : clc : adc.w #$3EF5 : bra .gm_em
.gm_new:
    lda.w #$3EFA
.gm_em:
    phy : jsr V5FastOam8 : ply
    iny : iny : iny : iny
    dec !NMI_T3 : bne .gm_lp
    jmp .pr_exit

; ---- MODE B: LIVE PLAYBACK PIANO ROLL (100% 1:1 LOCKED TO spc_order_default.bin!) ----
; Region: Top-Left x=12..139 (128 px wide = pos64*2), y=16..39 beside Top-Right Connected Scope!
.pr_play_mode:
    ; Look up EXACT (buf_idx<<4 | sub_bar) from PianoBarLut[SPC_BAR] matching spc_order_default.bin bit-for-bit!
    lda !SPC_BAR : cmp.w #46 : bcc .pm_inrng : jmp .pr_exit
.pm_inrng:
    tax
    lda.w PianoBarLut,x : and #$00FF : pha
    lsr a : lsr a : lsr a : lsr a : sta.w !OSC_S5 ; OSC_S5 = exact buf_idx (0..4, $F = no lead this bar)!
    cmp.w #!PR_NBUF : bcc .pm_bok : pla : jmp .pr_exit
.pm_bok:
    pla : and #$0003 : asl a : asl a : asl a : asl a
    clc : adc !SPC_ROW : sta !NMI_T2              ; NMI_T2 = exact play_pos64 (0..63)!

    ; 1. Emit 3 subtle bar dividers (tile 249=$F9, dotted line @ +3px -> x=41,73,105 lands on exact px 44,76,108!)
    lda.w #41  : jsr V5EmitDivPlay
    lda.w #73  : jsr V5EmitDivPlay
    lda.w #105 : jsr V5EmitDivPlay

    ; 2. Emit bright white vertical scanning playhead (tile 248=$F8, core @ +3px -> x = 9 + pos64*2 + half_row!)
    lda !NMI_T2 : asl a : clc : adc.w #9 : sta !NMI_T0
    lda !VBL_SUB : cmp.w #3 : bcc .pm_nohalf
    inc !NMI_T0                                   ; exact 50/50 3-VBl half-row glide!
.pm_nohalf:
    lda.w #20 : sta !NMI_T1 : lda.w #$3EF8 : jsr V5FastOam8
    lda.w #28 : sta !NMI_T1 : lda.w #$3EF8 : jsr V5FastOam8
    lda.w #36 : sta !NMI_T1 : lda.w #$3EF8 : jsr V5FastOam8

    ; 3. Emit ALL real MinGRU-composed notes of this EXACT active 4-bar phrase!
    lda.w !OSC_S5 : asl a : tax
    lda.w !PR_COUNTS,x : bne .pm_has : jmp .pr_exit
.pm_has:
    sta !NMI_T3                                   ; remaining notes
    lda.w !OSC_S5 : xba : lsr a : tay             ; Y = buf base offset in !PR_BUF_W1
.pm_lp:
    lda.w !PR_BUF_W1+0,y : and #$003F : sta.w !OSC_S6 ; note start pos64
    asl a : clc : adc.w #12 : sta !NMI_T0             ; sx = 12 + pos64*2
    lda.w !PR_BUF_W1+1,y : and #$001F : clc : adc.w #20 : sta !NMI_T1 ; sy = 20 + pitch_y (20..39, clean 4px top margin!)
    ; Check if playhead (!NMI_T2) is currently striking this note: pos64 <= play_pos64 < pos64 + dur_rows!
    lda !NMI_T2 : cmp.w !OSC_S6 : bcc .pm_upcoming
    lda.w !PR_BUF_W1+3,y : and #$001F : clc : adc.w !OSC_S6
    cmp !NMI_T2 : beq .pm_played : bcc .pm_played
    ; ACTIVE SOUNDING NOTE -> Blinding white-hot flash pill (tile 250=$FA, Pal 7 Mint-White)!
    lda.w #$3EFA : bra .pm_em
.pm_played:
    ; Already-played note -> Warm glowing Gold (Pal 6 $3CF5..$3CF7)!
    lda.w !PR_BUF_W1+2,y : and #$0003 : clc : adc.w #$3CF5 : bra .pm_em
.pm_upcoming:
    ; Upcoming note -> Crisp Electric Mint-Cyan (Pal 7 $3EF5..$3EF7)!
    lda.w !PR_BUF_W1+2,y : and #$0003 : clc : adc.w #$3EF5
.pm_em:
    phy : jsr V5FastOam8 : ply
    iny : iny : iny : iny
    dec !NMI_T3 : bne .pm_lp

.pr_exit:
    plb
    rts

; Build-generated exact 1:1 mirror of spc/out/spc_order_default.bin lead_ref (byte 5) for SPC_BAR 0..38:
;   hi nibble = PR buf (0=OUTRO, 1=LEAD_A, 2=LEAD_B, 3=LEAD_LSD/AP, 4=LEAD_C, $F=hide), lo nibble = sub_bar
incsrc "../out/piano_bar_lut.inc"

; Helpers for measure dividers & ultra-fast 8x8 OAM emit
V5EmitDivGen:
    sta !NMI_T0
    lda.w #132 : sta !NMI_T1 : lda.w #$3EF9 : jsr V5FastOam8
    lda.w #140 : sta !NMI_T1 : lda.w #$3EF9 : jsr V5FastOam8
    lda.w #148 : sta !NMI_T1 : lda.w #$3EF9 : jsr V5FastOam8
    lda.w #156 : sta !NMI_T1 : lda.w #$3EF9 : jmp V5FastOam8

V5EmitDivPlay:
    sta !NMI_T0
    lda.w #20 : sta !NMI_T1 : lda.w #$3CF9 : jsr V5FastOam8
    lda.w #28 : sta !NMI_T1 : lda.w #$3CF9 : jsr V5FastOam8
    lda.w #36 : sta !NMI_T1 : lda.w #$3CF9 : jmp V5FastOam8

V5FastOam8:
    ldx !OAM_IDX : cpx.w #512 : bcs .fo_full
    sta.w !OAM_BUF+2,x
    sep #$20
    lda !NMI_T0 : sta.w !OAM_BUF+0,x
    lda !NMI_T1 : sta.w !OAM_BUF+1,x
    rep #$20
    lda !OAM_IDX : clc : adc.w #4 : sta !OAM_IDX
    inc !OAM_HI_IDX
.fo_full:
    rts

; ============================================================================
; 6. V5UpdateLsdCrossfadePal ($7E:A01C, SHADER_EN == 4):
;    Smooth 5-step RGB555 crossfade (LSD_PAL_T = 0..4) from real T-800 Chrome
;    (!CGRAM_STAGE+64) -> cycling liquid-acid rainbow (!LSD_PAL_WRAM)!
;    Uses zero-bleed half-adder avg(A,B) = ((A&$7BDE)>>1) + ((B&$7BDE)>>1)!
; ============================================================================
V5UpdateLsdCrossfadePal:
    phb
    sep #$20 : lda #$7E : pha : plb
    rep #$30
    ; Rotating rainbow phase offset in bytes (0, 4, ..., 252 — identical to SHADER_EN=2!)
    lda !TEL_VBLANKS : and #$007E : asl a : tax
    ldy #$0000
    lda !LSD_PAL_T : and #$0007 : sta !NMI_T3 ; 0=pure A, 1=25% B, 2=50% B, 3=75% B, 4=pure B
.xf_lp:
    lda !NMI_T3 : beq .xf_pure_a
    cmp.w #4 : bcs .xf_pure_b
    ; Compute mid = avg(A, B) in !NMI_T2
    lda.w !CGRAM_STAGE+64,y : and #$7BDE : lsr a : sta !NMI_T0
    lda.w !LSD_PAL_WRAM,x   : and #$7BDE : lsr a : clc : adc !NMI_T0 : sta !NMI_T2
    lda !NMI_T3 : cmp.w #2 : beq .xf_st_mid
    bcc .xf_25
    ; t == 3 (75% B): avg(B, mid)
    lda !NMI_T2 : and #$7BDE : lsr a : sta !NMI_T0
    lda.w !LSD_PAL_WRAM,x : and #$7BDE : lsr a : clc : adc !NMI_T0 : bra .xf_wr
.xf_25:
    ; t == 1 (25% B): avg(A, mid)
    lda !NMI_T2 : and #$7BDE : lsr a : sta !NMI_T0
    lda.w !CGRAM_STAGE+64,y : and #$7BDE : lsr a : clc : adc !NMI_T0 : bra .xf_wr
.xf_st_mid:
    lda !NMI_T2 : bra .xf_wr
.xf_pure_a:
    lda.w !CGRAM_STAGE+64,y : bra .xf_wr
.xf_pure_b:
    lda.w !LSD_PAL_WRAM,x
.xf_wr:
    sta.w !CGRAM_BG1_SHADED,y
    inx : inx : cpx.w #320 : bcc .xf_wx : ldx #$0000
.xf_wx:
    iny : iny : cpy.w #320 : bne .xf_lp
    lda #$0001 : sta !BG1_PAL_REQ
    plb
    rts

; ============================================================================
; 7. V5BlendFlatToChrome ($7E:A020, SHADER_EN == 5):
;    Smooth 5-step RGB555 crossfade (LSD_PAL_T = 0..4) from static Flat 2D
;    matte palette (!LSD_PAL_WRAM) -> live 60 Hz Trick B Chrome (!CGRAM_BG1_SHADED)!
; ============================================================================
V5BlendFlatToChrome:
    phb
    sep #$20 : lda #$7E : pha : plb
    rep #$30
    ldy #$0000
    lda !LSD_PAL_T : and #$0007 : sta !NMI_T3 ; 0=pure Flat2D, 1=25% Chr, 2=50%, 3=75%, 4=100% Chrome
.fc_lp:
    lda !NMI_T3 : beq .fc_pure_a
    cmp.w #4 : bcs .fc_done                   ; already 100% live chrome in !CGRAM_BG1_SHADED!
    lda.w !LSD_PAL_WRAM,y    : and #$7BDE : lsr a : sta !NMI_T0
    lda.w !CGRAM_BG1_SHADED,y : and #$7BDE : lsr a : clc : adc !NMI_T0 : sta !NMI_T2 ; mid=50%
    lda !NMI_T3 : cmp.w #2 : beq .fc_st_mid
    bcc .fc_25
    ; t == 3 (75% Chrome): avg(Chrome, mid)
    lda !NMI_T2 : and #$7BDE : lsr a : sta !NMI_T0
    lda.w !CGRAM_BG1_SHADED,y : and #$7BDE : lsr a : clc : adc !NMI_T0 : bra .fc_wr
.fc_25:
    ; t == 1 (25% Chrome): avg(Flat2D, mid)
    lda !NMI_T2 : and #$7BDE : lsr a : sta !NMI_T0
    lda.w !LSD_PAL_WRAM,y : and #$7BDE : lsr a : clc : adc !NMI_T0 : bra .fc_wr
.fc_st_mid:
    lda !NMI_T2 : bra .fc_wr
.fc_pure_a:
    lda.w !LSD_PAL_WRAM,y
.fc_wr:
    sta.w !CGRAM_BG1_SHADED,y
    iny : iny : cpy.w #320 : bne .fc_lp
.fc_done:
    lda #$0001 : sta !BG1_PAL_REQ
    plb
    rts

; ============================================================================
; 8. V5BlendMoltenToChrome ($7E:A024, SHADER_EN == 6):
;    v12.4 Ultra-Fast Unbranched 5-Step (0..4) Zero-Bleed RGB555 Molten Magma -> T2 Mirror Chrome!
;    Hoists step selection OUTSIDE the 144-entry loop (~18 scanlines total -> ZERO NMI overrun!).
;    Reads !LSD_PAL_WRAM (endo_molten_pal) & !CGRAM_STAGE+64 (endo_pal) -> !CGRAM_BG1_SHADED!
;    Keeps CGRAM 176..191 (blazing white-hot crimson Terminator eyes) 100% LOCKED from endo_pal!
; ============================================================================
V5BlendMoltenToChrome:
    phb
    sep #$20 : lda #$7E : pha : plb
    rep #$30
    ; Copy blazing crimson eye ramp (176..191, bytes 288..318 = 16 words) cleanly first!
    ldy.w #288
.mc_ey:
    lda.w !CGRAM_STAGE+64,y : sta.w !CGRAM_BG1_SHADED,y
    iny : iny : cpy.w #320 : bne .mc_ey

    lda !LSD_PAL_T : and #$0007 : sta !NMI_T3 ; 0=100% Molten, 1=25% Chr, 2=50%, 3=75%, 4=100% Chrome
    beq .mc_t0
    cmp.w #4 : bcs .mc_t4
    cmp.w #2 : beq .mc_t2
    bcc .mc_t1
    jmp .mc_t3

.mc_t0: ; 100% Pure Blazing Molten Goo (~6 scanlines!)
    ldy #$0000
.mc_l0:
    lda.w !LSD_PAL_WRAM,y : sta.w !CGRAM_BG1_SHADED,y
    iny : iny : cpy.w #288 : bne .mc_l0
    jmp .mc_done

.mc_t4: ; 100% Hardened T2 Mirror Chrome (~6 scanlines!)
    ldy #$0000
.mc_l4:
    lda.w !CGRAM_STAGE+64,y : sta.w !CGRAM_BG1_SHADED,y
    iny : iny : cpy.w #288 : bne .mc_l4
    jmp .mc_done

.mc_t2: ; 50% Cooling Magma-Chrome = avg(M, C) (~12 scanlines!)
    ldy #$0000
.mc_l2:
    lda.w !LSD_PAL_WRAM,y   : and #$7BDE : lsr a : sta !NMI_T0
    lda.w !CGRAM_STAGE+64,y : and #$7BDE : lsr a : clc : adc !NMI_T0
    sta.w !CGRAM_BG1_SHADED,y
    iny : iny : cpy.w #288 : bne .mc_l2
    jmp .mc_done

.mc_t1: ; 25% Chrome / 75% Molten = avg(M, avg(M, C)) (~18 scanlines!)
    ldy #$0000
.mc_l1:
    lda.w !LSD_PAL_WRAM,y   : and #$7BDE : lsr a : sta !NMI_T0
    lda.w !CGRAM_STAGE+64,y : and #$7BDE : lsr a : clc : adc !NMI_T0
    and #$7BDE : lsr a : clc : adc !NMI_T0
    sta.w !CGRAM_BG1_SHADED,y
    iny : iny : cpy.w #288 : bne .mc_l1
    bra .mc_done

.mc_t3: ; 75% Chrome / 25% Molten = avg(C, avg(M, C)) (~18 scanlines!)
    ldy #$0000
.mc_l3:
    lda.w !CGRAM_STAGE+64,y : and #$7BDE : lsr a : sta !NMI_T0
    lda.w !LSD_PAL_WRAM,y   : and #$7BDE : lsr a : clc : adc !NMI_T0
    and #$7BDE : lsr a : clc : adc !NMI_T0
    sta.w !CGRAM_BG1_SHADED,y
    iny : iny : cpy.w #288 : bne .mc_l3

.mc_done:
    lda #$0001 : sta !BG1_PAL_REQ
    plb
    rts

; ============================================================================
; 9. V5UpdateBg2PouetPal ($7E:A028):
;    v12.9 30 Hz Pouet Neon Wireframe Mountain CGRAM Pulse (BG2_MODE==1)
;          + Act II Vaporwave City Twinkling Windows & Beat Grid Pulse (BG2_MODE==3)!
;    Updates ONLY BG2 Pal 0 (CGRAM 1..15 -> !CGRAM_STAGE+2, sets !BG2_PAL_REQ=1, 0.2 scanlines!)
;    ZERO interference with BG1 shaders or !DEFER_PAL_FLIP!
; ============================================================================
V5UpdateBg2PouetPal:
    phb
    sep #$20 : lda #$7E : pha : plb
    rep #$30
    lda !BG2_MODE : cmp.w #1 : beq .bp_ridge
    cmp.w #3 : bne .bp_exit
    jmp .bp_city
.bp_exit:
    plb
    rts

.bp_ridge:
    ; Compute smooth neon pulse boost = (SPC_KICK_ENVX >> 5) + (snare ? 4 : 0) + slow sine shimmer (0..3) -> 0..10!
    lda !TEL_VBLANKS : asl a : clc : adc !TEL_VBLANKS : and #$00FF : tax
    lda.w !SIN256_WRAM,x : and #$00FF : clc : adc.w #128 : and #$00FF : lsr a : lsr a : lsr a : lsr a : lsr a : lsr a ; 0..3
    sta !NMI_T0
    lda !SPC_KICK_ENVX : lsr a : lsr a : lsr a : lsr a : lsr a ; 0..3
    clc : adc !NMI_T0 : sta !NMI_T0
    lda !SHADER_SPEC : beq .br_ns
    lda !NMI_T0 : clc : adc.w #4 : sta !NMI_T0
.br_ns:
    ; Pulse CGRAM 3..8 (bytes +6..+16: wireframe ribs, strata, ridge contour, glowing peak rim, apex glint!)
    ldx.w #6
.br_lp:
    lda.w !BG2_BASE_PAL,x : sta !NMI_T1
    ; R += boost (clamped <= 31)
    and #$001F : clc : adc !NMI_T0 : cmp.w #32 : bcc .br_r : lda.w #31
.br_r:
    sta !NMI_T2
    ; G += (boost*3)>>2 (warm amber -> blazing electric orange-gold!)
    lda !NMI_T0 : lsr a : sta !NMI_T3 : lsr a : clc : adc !NMI_T3 : sta !NMI_T3
    lda !NMI_T1 : lsr a : lsr a : lsr a : lsr a : lsr a : and #$001F
    clc : adc !NMI_T3 : cmp.w #32 : bcc .br_g : lda.w #31
.br_g:
    asl a : asl a : asl a : asl a : asl a : ora !NMI_T2 : sta !NMI_T2
    ; B += boost>>2 (slight incandescent white-hot tip on snare!)
    lda !NMI_T0 : lsr a : lsr a : sta !NMI_T3
    lda !NMI_T1 : xba : lsr a : lsr a : and #$001F
    clc : adc !NMI_T3 : cmp.w #32 : bcc .br_b : lda.w #31
.br_b:
    asl a : asl a : xba : ora !NMI_T2
    sta.w !CGRAM_STAGE,x
    inx : inx : cpx.w #18 : bne .br_lp
    lda #$0001 : sta !BG2_PAL_REQ
    plb
    rts

.bp_city:
    ; v12.9 Upgrade #7: Act II 1994 Vaporwave City 30 Hz Twinkling Windows (10,11,12) + Kick-Pulsing Grid (4,5,13,14)!
    ; 1. Staggered 3-channel sparkling skyscraper windows & rooftop beacons (CGRAM 10, 11, 12 = +20, +22, +24)
    lda !TEL_VBLANKS : lsr a : lsr a : and #$000F : asl a : tax
    lda.w CityTwinkleLut,x : sta.w !CGRAM_STAGE+20          ; idx 10: cyan/white/violet twinkle A
    lda !TEL_VBLANKS : lsr a : lsr a : clc : adc.w #5 : and #$000F : asl a : tax
    lda.w CityTwinkleLut,x : sta.w !CGRAM_STAGE+22          ; idx 11: magenta/gold/violet twinkle B
    lda !TEL_VBLANKS : lsr a : lsr a : clc : adc.w #11 : and #$000F : asl a : tax
    lda.w CityTwinkleLut,x : sta.w !CGRAM_STAGE+24          ; idx 12: gold/cyan/white rooftop beacons C

    ; 2. Kick/snare beat pulse on cyan rails (4, 14 = +8, +28) & hot magenta bars (5, 13 = +10, +26)!
    lda !SPC_KICK_ENVX : lsr a : lsr a : lsr a : lsr a : sta !NMI_T0 ; 0..7
    lda !SHADER_SPEC : beq .bc_ns
    lda !NMI_T0 : clc : adc.w #5 : sta !NMI_T0
.bc_ns:
    ldx.w #8  : jsr V5BoostBg2Color ; idx 4:  electric-cyan rails & tower trim
    ldx.w #10 : jsr V5BoostBg2Color ; idx 5:  hot-magenta speed bars & tower trim
    ldx.w #26 : jsr V5BoostBg2Color ; idx 13: bright magenta horizon bar
    ldx.w #28 : jsr V5BoostBg2Color ; idx 14: pale-cyan horizon core
    lda #$0001 : sta !BG2_PAL_REQ
    plb
    rts

; Helper: V5BoostBg2Color(X = byte offset in !BG2_BASE_PAL, !NMI_T0 = boost 0..12) -> !CGRAM_STAGE,x (clamped RGB555)
V5BoostBg2Color:
    lda.w !BG2_BASE_PAL,x : sta !NMI_T1
    and #$001F : clc : adc !NMI_T0 : cmp.w #32 : bcc .bbc_r : lda.w #31
.bbc_r:
    sta !NMI_T2
    lda !NMI_T1 : lsr a : lsr a : lsr a : lsr a : lsr a : and #$001F
    clc : adc !NMI_T0 : cmp.w #32 : bcc .bbc_g : lda.w #31
.bbc_g:
    asl a : asl a : asl a : asl a : asl a : ora !NMI_T2 : sta !NMI_T2
    lda !NMI_T1 : xba : lsr a : lsr a : and #$001F
    clc : adc !NMI_T0 : cmp.w #32 : bcc .bbc_b : lda.w #31
.bbc_b:
    asl a : asl a : xba : ora !NMI_T2
    sta.w !CGRAM_STAGE,x
    rts

; 16-entry Vaporwave Skyscraper Window & Beacon Twinkle Palette (BGR555):
; Cycles smoothly through dark-violet (off) -> electric cyan -> dazzling white -> hot magenta -> vaporwave gold!
CityTwinkleLut:
    dw $2446, $3C88, $7F67, $7FFF, $7FC7, $51AC, $2446, $346A
    dw $655F, $7EFF, $64DF, $3C8C, $2446, $2B5F, $377F, $7FFF

; ============================================================================
; 10. V5BuildRidgeHdma ($7E:A02C):
;     v12.9 Pouet 60 FPS Wireframe Mountain HDMA (called from WramBuildHdmaTables .h_logo!)
;     DBR is ALREADY Back Bank ($7E or $7F)! Static LUT reads MUST use lda.l $7E0000+...!
;     - Ch 4 (!HDMA_BG2HOFS): Logo wave (y=16..55) + 14x4 perspective parallax & sine wave (y=96..151) + Winamp lock!
;     - Ch 3 (!HDMA_BG2VOFS, Act I !SCROLL_EN==0 ONLY): 14x4 beat-pulsing & breathing peaks (y=96..151, base pinned @ y=151!)
; ============================================================================
V5BuildRidgeHdma:
    ; ---- Part A: Ch 4 (!HDMA_BG2HOFS) ----
    sep #$20
    lda #16 : sta.w !HDMA_BG2HOFS+0 : stz.w !HDMA_BG2HOFS+1 : stz.w !HDMA_BG2HOFS+2
    ldx #$0003 : ldy #$0000
.rh_logo_lp:
    rep #$20
    tya : asl a : asl a : asl a : clc : adc !TEL_VBLANKS : clc : adc !TEL_VBLANKS : and #$00FF
    phx : tax : lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .rhlp : ora #$FF00
.rhlp:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a
    plx : sta !NMI_T0
    sep #$20
    lda #2 : sta.w !HDMA_BG2HOFS,x : inx
    lda !NMI_T0 : sta.w !HDMA_BG2HOFS,x : inx
    lda !NMI_T0+1 : sta.w !HDMA_BG2HOFS,x : inx
    iny : cpy.w #20 : bne .rh_logo_lp

    ; Sky gap y=56..95 (40 lines): HOFS = 0
    lda #40 : sta.w !HDMA_BG2HOFS,x : inx : stz.w !HDMA_BG2HOFS,x : inx : stz.w !HDMA_BG2HOFS,x : inx

    ; 14 x 4-line Cohesive Pouet Wireframe Mountains (y=96..151):
    ; Uniform base scroll (keeps every triangle slope 100% intact & connected — ZERO shard slicing!)
    ; + smooth low-frequency traveling Pouet sine raster-wave (±3 px on peaks, tapering to 0 at y=151 horizon base!)
    rep #$20
    lda !TEL_VBLANKS : sta !NMI_T1                     ; Uniform smooth scroll across entire connected ridge!
    ldy #$0000                                         ; b = 0..13
.rh_mtn_lp:
    rep #$20
    ; Gentle cohesive sine shimmer = SIN256[(t*3 + b*8) & 255] >> 5 (±4 px peaks -> ±2 px mid -> 0 at base b=12..13!)
    cpy.w #12 : bcs .rh_nowav
    tya : asl a : asl a : asl a                        ; b * 8 (gentle continuous curve, NEVER tears triangles!)
    clc : adc !TEL_VBLANKS : clc : adc !TEL_VBLANKS : clc : adc !TEL_VBLANKS
    and #$00FF : phx : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : bit #$0080 : beq .rhwp : ora #$FF00
.rhwp:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a ; ±4 px
    cpy.w #8 : bcc .rh_wfull
    cmp #$8000 : ror a                                 ; ±2 px smooth taper toward horizon base
.rh_wfull:
    plx : clc : adc !NMI_T1 : bra .rh_wr
.rh_nowav:
    lda !NMI_T1
.rh_wr:
    sta !NMI_T0
    sep #$20
    lda #4 : sta.w !HDMA_BG2HOFS,x : inx
    lda !NMI_T0   : sta.w !HDMA_BG2HOFS,x : inx
    lda !NMI_T0+1 : sta.w !HDMA_BG2HOFS,x : inx
    rep #$20
    iny : cpy.w #14 : bne .rh_mtn_lp

    ; Below horizon (y=152..207, 56 lines): ROCK-SOLID LOCK HOFS = 0 for BOTH Act I & Act V Winamp EQ!
    sep #$20
    lda #56 : sta.w !HDMA_BG2HOFS,x : inx : stz.w !HDMA_BG2HOFS,x : inx : stz.w !HDMA_BG2HOFS,x : inx
    stz.w !HDMA_BG2HOFS,x
    lda !HDMA_MASK : ora #$10 : sta !HDMA_MASK

    ; ---- Part B: Ch 3 (!HDMA_BG2VOFS) Beat-Pulsing & Breathing Wireframe Peaks (Act I !SCROLL_EN==0 ONLY!) ----
    rep #$20
    lda !SCROLL_EN : beq .rh_vofs
    rts
.rh_vofs:
    ; Lock y=0..95 (WRONG DECADE logo + sky) to VOFS = $FFFF (-1)!
    sep #$20
    lda #96 : sta.w !HDMA_BG2VOFS+0 : lda #$FF : sta.w !HDMA_BG2VOFS+1 : sta.w !HDMA_BG2VOFS+2
    ldx #$0003
    ; Compute breathing amplitude amp = (SPC_KICK_ENVX >> 4) + ((SIN256[t*2]+128)>>6) -> 0..11 px vertical stretch!
    rep #$20
    lda !TEL_VBLANKS : asl a : and #$00FF : phx : tax
    lda.l $7E0000+!SIN256_WRAM,x : and #$00FF : clc : adc.w #128 : and #$00FF
    lsr a : lsr a : lsr a : lsr a : lsr a : lsr a : sta !NMI_T1 ; 0..3 continuous breath
    plx
    lda !SPC_KICK_ENVX : lsr a : lsr a : lsr a : lsr a          ; 0..7 kick pump
    clc : adc !NMI_T1 : sta !NMI_T1                             ; NMI_T1 = amp (0..10 px!)

    ldy #$0000                                                  ; b = 0..13 (y=96..151)
.rh_v_lp:
    rep #$20
    ; Monotonic smooth vertical stretch dy = ((13 - b) * amp) >> 3 -> peaks stretch UP +0..+12 px, base (b=13) PINNED at 0!
    ; MUST use 24-bit long $004202/$004203/$004216 because DBR = $7E/$7F (HDMA Back Bank)!
    tya : eor #$FFFF : inc a : clc : adc.w #13                  ; A = 13 - b (13..0)
    sep #$20 : sta.l $004202 : lda !NMI_T1 : sta.l $004203 : nop : nop : nop : nop
    rep #$20 : lda.l $004216 : lsr a : lsr a : lsr a : sta !NMI_T2 ; dy = ((13-b)*amp) >> 3
.rh_vwr:
    lda #$FFFF : clc : adc !NMI_T2 : sta !NMI_T0
    sep #$20
    lda #4 : sta.w !HDMA_BG2VOFS,x : inx
    lda !NMI_T0   : sta.w !HDMA_BG2VOFS,x : inx
    lda !NMI_T0+1 : sta.w !HDMA_BG2VOFS,x : inx
    rep #$20 : iny : cpy.w #14 : beq + : jmp .rh_v_lp : +

    ; Lock y=152..207 (Winamp EQ) to VOFS = $FFFF (-1)!
    sep #$20
    lda #56 : sta.w !HDMA_BG2VOFS,x : inx : lda #$FF : sta.w !HDMA_BG2VOFS,x : inx : sta.w !HDMA_BG2VOFS,x : inx
    stz.w !HDMA_BG2VOFS,x
    lda !HDMA_MASK : ora #$08 : sta !HDMA_MASK
    rts

assert pc() <= $B800, "v5 WRAM visualizer exceeded $A000..$B800!"
base off
V5CodeEnd:
