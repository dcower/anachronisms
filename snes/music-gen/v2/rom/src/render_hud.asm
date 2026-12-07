; ============================================================================
; SNES AI SYMPHONY (SMUS v2) — WRAM-Resident 60 FPS 5-Track HUD Renderer
; ============================================================================
; Included INSIDE the relocatable WRAM block (`base $0200`) of main.asm!
; Runs with DBR = $7E inside WramUpdateHud so ALL tilemaps ($2000/$2800) and
; mirrored tables ($3000..$33FF) use fast 16-bit absolute addressing with ZERO
; ROM or Cart SRAM reads (100% parallel while SuperFX holds RON=1, RAN=1!).
; ============================================================================

; Bank $7E 16-bit offsets (used with DBR = $7E!)
!BG1_7E         = $2000    ; 2 KB BG1 tilemap mirror
!BG2_7E         = $2800    ; 2 KB BG2 tilemap mirror
!CHORDS_7E      = $3000    ; 48 B  CHORD_NOTES[16][3]
!ARPS_7E        = $3030    ; 64 B  ARP_PATTERNS[8][8]
!DRUMS_7E       = $3070    ; 16 B  DRUM_BEATS[8][2]
!STYLEMETA_7E   = $3080    ; 128 B STYLE_META[8][16]

; Mirrored String & Row LUTs (copied from RomStringData -> $7E:3100! Matches snes_audio_runner sig!)
!STR_STYLES_7E  = $3100    ; 8 x 10 B = 80 B  ($3100..$314F)
!STR_CHORDS_7E  = $3150    ; 16 x 5 B = 80 B  ($3150..$319F)
!STR_SECS_7E    = $31A0    ; 4 x 7 B  = 28 B  ($31A0..$31BB)
!STR_TEMPS_7E   = $31BC    ; 4 x 4 B  = 16 B  ($31BC..$31CB)
!STR_KEYS_7E    = $31CC    ; 6 x 3 B  = 18 B  ($31CC..$31DD)
!STR_ECHOS_7E   = $31DE    ; 3 x 4 B  = 12 B  ($31DE..$31E9)
!STR_MUTES_7E   = $31EA    ; 6 x 5 B  = 30 B  ($31EA..$3207)
!STR_ARPS_7E    = $3208    ; 8 x 9 B  = 72 B  ($3208..$324F)
!STR_DYNS_7E    = $3250    ; 4 x 3 B  = 12 B  ($3250..$325B)
!STR_TIMBRES_7E = $325C    ; 8 x 6 B  = 48 B  ($325C..$328B)
!STR_ROLES_7E   = $328C    ; 4 x 5 B  = 20 B  ($328C..$329F)
!STR_EXPRS_7E   = $32A0    ; 4 x 4 B  = 16 B  ($32A0..$32AF)
!KEY_SEMI_7E    = $32B0    ; 6 B              ($32B0..$32B5)
!MUTE_MASK_7E   = $32B6    ; 6 B              ($32B6..$32BB)
!LEAD_ROW_7E    = $32C0    ; 28 B             ($32C0..$32DB)
!BASS_ROW_7E    = $32E0    ; 16 B             ($32E0..$32EF)
!ARC_SEC_7E     = $3300    ; 16 B  SONG_ARC_SECTION[16]
!ARC_POS_7E     = $3310    ; 16 B  SONG_ARC_POS[16]

; ============================================================================
; WramUpdateHud: Rebuild dynamic BG2 HUD rows + 5-Track Piano Rolls + 5 VUs
; ============================================================================
WramUpdateHud:
    phb
    sep #$20
    lda #$7E : pha : plb         ; DBR = $7E! (DP $00..$FF stays Bank $00!)
    rep #$30

    ; 1. Row 1: Live 3-CPU Activity LEDs at cols 22 (GSU), 25 (65816), 28 (SPC)
    lda !TEL_GSU_BUSY
    beq .gsu_led_off
    lda.w #(222+$2C00)           ; Pal 3 (Gold) ON!
    bra .gsu_led_wr
.gsu_led_off:
    lda.w #(221+$2000)
.gsu_led_wr:
    sta !BG2_7E+(1*64+22*2)

    lda !TEL_VBLANKS
    and #$0004
    beq .c816_dim
    lda.w #(222+$2400)           ; Pal 1 (Cyan) ON
    bra .c816_wr
.c816_dim:
    lda.w #(222+$2000)
.c816_wr:
    sta !BG2_7E+(1*64+25*2)

    lda !SPC_LED_TMR
    beq .spc_led_off
    lda.w #(222+$2800)           ; Pal 2 (Emerald) ON!
    bra .spc_led_wr
.spc_led_off:
    lda.w #(221+$2000)
.spc_led_wr:
    sta !BG2_7E+(1*64+28*2)

    ; 2. Row 2: STY:name (cols 5..13) + Macro SECTION (cols 15..20) + Chords (cols 22..30)
    lda !TEL_PEND_STYLE
    cmp !TEL_STYLE
    beq .sty_same
    lda !TEL_PEND_STYLE
    ldy.w #$2C00                 ; Gold highlight while pending next-bar morph!
    bra .sty_draw
.sty_same:
    lda !TEL_STYLE
    ldy.w #$2040                 ; Pal 0 col 2 (Live Style Accent!)
.sty_draw:
    asl : sta !TMP0
    asl : asl : clc : adc !TMP0  ; * 10
    tax
    sty !TMP2
    ldy.w #(2*64+5*2)
    jsr WramPutStrStyle

    ; Macro Song Section badge (INTRO / VERSE / CHORUS / BRIDGE) at cols 15..20!
    lda !TEL_SECTION
    and #$0003
    sta !TMP0
    asl : asl : asl : sec : sbc !TMP0 ; * 7
    tax
    lda.w #$2C00 : sta !TMP2     ; Bright Gold section badge
    ldy.w #(2*64+15*2)
    jsr WramPutStrSec6

    ; Active Chords H1 > H2 (cols 22..30: 4 + '>' + 4)
    sep #$20
    lda !NOW_BAR_BUF+0
    rep #$20
    and #$000F
    sta !TMP0 : asl : asl : clc : adc !TMP0 ; * 5
    tax
    lda.w #$2000 : sta !TMP2
    ldy.w #(2*64+22*2)
    jsr WramPutStrChord4

    lda.w #(('>'-$20)+$2040)
    sta !BG2_7E+(2*64+26*2)

    sep #$20
    lda !NOW_BAR_BUF+1
    rep #$20
    and #$000F
    sta !TMP0 : asl : asl : clc : adc !TMP0 ; * 5
    tax
    lda.w #$2000 : sta !TMP2
    ldy.w #(2*64+27*2)
    jsr WramPutStrChord4

    ; 3. Row 3: BAR:NNN (5..7), BPM (9..11), KEY (20..21), T:TMP (25..27), DYN (29..30)
    lda !TEL_BARS_PLAY
    ldy.w #(3*64+5*2)
    jsr WramPutDec3

    lda !TEL_STYLE
    asl : asl : asl : asl
    tax
    sep #$20
    lda !STYLEMETA_7E,x
    rep #$20
    and #$00FF
    ldy.w #(3*64+9*2)
    jsr WramPutDec3

    lda !TEL_KEY_IDX
    sta !TMP0 : asl : clc : adc !TMP0 ; * 3
    tax
    lda.w #$2000 : sta !TMP2
    ldy.w #(3*64+20*2)
    jsr WramPutStrKey2

    lda !TEL_TEMP
    asl : asl
    tax
    lda.w #$2040 : sta !TMP2
    ldy.w #(3*64+25*2)
    jsr WramPutStrTemp3

    sep #$20
    lda !NOW_BAR_BUF+3
    sec : sbc #24
    rep #$20
    and #$0003
    sta !TMP0 : asl : clc : adc !TMP0 ; * 3
    tax
    lda.w #$2C00 : sta !TMP2
    ldy.w #(3*64+29*2)
    jsr WramPutStrDyn2

    ; 4. Right Studio Rack (cols 23..30)
    ;    Row 6: Live AI BRR Timbre Badge (cols 24..28: AAH/OOH/EEH/OHH/GLASS/BRASS/FLUTE/CRYS)
    sep #$20
    lda !NOW_BAR_BUF+4
    sec : sbc #28
    rep #$20
    and #$0007
    asl : sta !TMP0 : asl : clc : adc !TMP0 ; * 6
    tax
    lda.w #$3400 : sta !TMP2     ; Radiant Magenta/Violet Pal 5!
    ldy.w #(6*64+24*2)
    jsr WramPutStrTimbre5

    ;    Row 7: ECHO mode (cols 28..30: STY/CTH/OFF)
    lda !TEL_ECHO_MODE
    asl : asl
    tax
    lda.w #$2400 : sta !TMP2
    ldy.w #(7*64+28*2)
    jsr WramPutStrEcho3

    ;    Row 8: MIX/MUTE preset (cols 27..30)
    lda !TEL_MUTE_IDX
    sta !TMP0 : asl : asl : clc : adc !TMP0 ; * 5
    tax
    lda.w #$2800 : sta !TMP2
    ldy.w #(8*64+27*2)
    jsr WramPutStrMute4

    ;    Row 9: SEED (cols 26..28)
    lda !TEL_SEED
    ldy.w #(9*64+26*2)
    jsr WramPutDec3

    ;    Rows 11..15: 5 Live VU Meters! (L / V / C / B / D at cols 25..29)
    lda !VU_LEAD  : ldy.w #(11*64+25*2) : jsr WramDrawVu5
    lda !VU_CHOIR : ldy.w #(12*64+25*2) : jsr WramDrawVu5
    lda !VU_CHORD : ldy.w #(13*64+25*2) : jsr WramDrawVu5
    lda !VU_BASS  : ldy.w #(14*64+25*2) : jsr WramDrawVu5
    lda !VU_DRUM  : ldy.w #(15*64+25*2) : jsr WramDrawVu5

    ;    Row 18: GSU-2 measured bar time in centiseconds ("1.16S" at cols 25..29)
    lda !TEL_GSU_VBL
    sta !TMP0
    asl : asl : clc : adc !TMP0  ; * 5
    sta $004204
    sep #$20
    lda #$03
    sta $004206
    nop : nop : nop : nop : nop : nop : nop : nop
    rep #$20
    lda $004214
    ldy.w #(18*64+25*2)
    jsr WramPutCentisec

    ;    Row 20: Active buffer (A/B) + Underrun status (OK / UR)
    lda !TEL_ACT_BUF
    bne .buf_is_b
    lda.w #(('A'-$20)+$2800)
    bra .buf_wr
.buf_is_b:
    lda.w #(('B'-$20)+$2C00)
.buf_wr:
    sta !BG2_7E+(20*64+27*2)

    lda !TEL_UNDERRUNS
    bne .ur_bad
    lda.w #(('O'-$20)+$2800) : sta !BG2_7E+(20*64+29*2)
    lda.w #(('K'-$20)+$2800) : sta !BG2_7E+(20*64+30*2)
    bra .row21_expr
.ur_bad:
    lda.w #(('U'-$20)+$3000) : sta !BG2_7E+(20*64+29*2)
    lda.w #(('R'-$20)+$3000) : sta !BG2_7E+(20*64+30*2)

.row21_expr:
    ;    Row 21: Live Lead Expression on current beat (cols 28..30: STR/VIB/GRC/SLD)
    lda !TEL_CUR_STEP
    lsr : and #$0003
    clc : adc.w #(!NOW_BAR_BUF+26)
    tax
    sep #$20
    lda $0000,x
    sec : sbc #92
    rep #$20
    and #$0003
    asl : asl
    tax
    lda.w #$2400 : sta !TMP2
    ldy.w #(21*64+28*2)
    jsr WramPutStrExpr3

    ; 5. Row 23: ARP mode (cols 5..12), VOX role (cols 18..21), PLAY/HOLD (cols 26..29)
    sep #$20
    lda !NOW_BAR_BUF+2
    sec : sbc #16
    rep #$20
    and #$0007
    sta !TMP0
    asl : asl : asl : clc : adc !TMP0 ; * 9
    tax
    lda.w #$2800 : sta !TMP2
    ldy.w #(23*64+5*2)
    jsr WramPutStrArp8

    sep #$20
    lda !NOW_BAR_BUF+5
    sec : sbc #36
    rep #$20
    and #$0003
    sta !TMP0 : asl : asl : clc : adc !TMP0 ; * 5
    tax
    lda.w #$3400 : sta !TMP2
    ldy.w #(23*64+18*2)
    jsr WramPutStrRole4

    lda !TEL_PAUSED
    bne .st_paused
    lda.w #(('P'-$20)+$2800) : sta !BG2_7E+(23*64+26*2)
    lda.w #(('L'-$20)+$2800) : sta !BG2_7E+(23*64+27*2)
    lda.w #(('A'-$20)+$2800) : sta !BG2_7E+(23*64+28*2)
    lda.w #(('Y'-$20)+$2800) : sta !BG2_7E+(23*64+29*2)
    bra .roll_chk
.st_paused:
    lda.w #(('H'-$20)+$3000) : sta !BG2_7E+(23*64+26*2)
    lda.w #(('O'-$20)+$3000) : sta !BG2_7E+(23*64+27*2)
    lda.w #(('L'-$20)+$3000) : sta !BG2_7E+(23*64+28*2)
    lda.w #(('D'-$20)+$3000) : sta !BG2_7E+(23*64+29*2)

.roll_chk:
    ; 6. Rebuild 5-Track Dual-Bar Piano Rolls when dirty!
    lda !ROLL_DIRTY
    beq .hud_done
    stz !ROLL_DIRTY
    jsr WramRenderNowRoll
    jsr WramRenderNextRoll
.hud_done:
    plb
    rts

; ============================================================================
; WramRenderNowRoll / WramRenderNextRoll (5 Tracks: LEAD/VOX/CHRD/BASS/DRUM!)
; ============================================================================
WramRenderNowRoll:
    rep #$30
    lda.w #5            : sta !ROLL_COL0
    lda !TEL_BARS_PLAY
    bne .has_now
    jmp WramClearRollPane
.has_now:
    lda.w #!NOW_BAR_BUF : sta !ROLL_SRC
    lda.w #$2400        : sta !ROLL_PAL_L  ; Cyan LEAD
    lda.w #$3400        : sta !ROLL_PAL_V  ; Radiant Magenta VOX (AI Choir!)
    lda.w #$2800        : sta !ROLL_PAL_C  ; Emerald CHRD
    lda.w #$2C00        : sta !ROLL_PAL_B  ; Gold BASS
    lda.w #$3000        : sta !ROLL_PAL_D  ; Coral DRUM
    jmp WramRenderBarCommon

WramRenderNextRoll:
    rep #$30
    lda !NEXT_BAR_VALID
    bne .has_next
    lda.w #14 : sta !ROLL_COL0
    jsr WramClearRollPane
    lda.w #(('G'-$20)+$2C00) : sta !BG2_7E+(6*64+15*2)
    lda.w #(('S'-$20)+$2C00) : sta !BG2_7E+(6*64+16*2)
    lda.w #(('U'-$20)+$2C00) : sta !BG2_7E+(6*64+17*2)
    lda.w #(('.'-$20)+$2C00) : sta !BG2_7E+(6*64+18*2)
    lda.w #(('.'-$20)+$2C00) : sta !BG2_7E+(6*64+19*2)
    lda.w #(('.'-$20)+$2C00) : sta !BG2_7E+(6*64+20*2)
    lda !TEL_VBLANKS
    sec : sbc !GSU_START_VBL
    lsr : lsr : lsr
    cmp #$0008 : bcc .gp_ok
    lda #$0007
.gp_ok:
    sta !TMP0
    ldx #$0000
    ldy.w #(7*64+14*2)
.gp_lp:
    txa : cmp !TMP0
    bcc .gp_lit : beq .gp_lit
    lda.w #(216+$2000) : bra .gp_st
.gp_lit:
    lda.w #(220+$2C00)
.gp_st:
    sta !BG2_7E,y
    iny : iny : inx
    cpx #$0008 : bne .gp_lp
    rts

.has_next:
    lda.w #!NEXT_BAR_BUF : sta !ROLL_SRC
    lda.w #14            : sta !ROLL_COL0
    lda.w #$3800         : sta !ROLL_PAL_L ; Pal 6 cool slate-lavender preview!
    sta !ROLL_PAL_V : sta !ROLL_PAL_C : sta !ROLL_PAL_B : sta !ROLL_PAL_D

WramRenderBarCommon:
    jsr WramClearRollPane

    ; ---- 1. LEAD Track (rows 5..9, SMUS v2 tokens 18..25: 64=HOLD, 65=REST, 66..91) ----
    lda #$0002 : sta !TMP3
    ldx #$0000
.lead_lp:
    phx
    txa : clc : adc.w #18 : clc : adc !ROLL_SRC : tax
    sep #$20
    lda $0000,x
    rep #$20
    and #$00FF
    cmp.w #65 : beq .lead_next
    cmp.w #64 : beq .lead_hold
    bcc .lead_next
    cmp.w #92 : bcs .lead_next
    sec : sbc.w #64 : tax
    sep #$20
    lda !LEAD_ROW_7E,x
    rep #$20
    and #$00FF : sta !TMP3
    lda.w #210 : ora !ROLL_PAL_L
    bra .lead_plot
.lead_hold:
    lda.w #211 : ora !ROLL_PAL_L
.lead_plot:
    sta !TMP1
    lda !TMP3 : clc : adc #$0005
    asl : asl : asl : asl : asl : asl : sta !TMP2
    pla : pha
    clc : adc !ROLL_COL0 : asl : clc : adc !TMP2 : tax
    lda !TMP1 : sta !BG2_7E,x
.lead_next:
    plx : inx : cpx #$0008 : bne .lead_lp

    ; ---- 2. LIVE AI BRR CHOIR / VOX Track (rows 11..12, from bar[5] AI_VOICE_ROLE) ----
    ldx !ROLL_SRC
    sep #$20
    lda $0005,x : sec : sbc #36 : and #$03
    rep #$20
    and #$00FF
    bne .vox_on                  ; 0 = OFF
    jmp .vox_done
.vox_on:
    cmp #$0002 : beq .vox_counter
    cmp #$0003 : beq .vox_swell
    ; Role 1 (SUSTAINED_HARMONY): row 11 attack on 0 & 4, sustain bars between!
    lda !ROLL_COL0 : asl : clc : adc.w #(11*64) : tax
    lda.w #210 : ora !ROLL_PAL_V : sta !BG2_7E+0,x : sta !BG2_7E+8,x
    lda.w #211 : ora !ROLL_PAL_V
    sta !BG2_7E+2,x : sta !BG2_7E+4,x : sta !BG2_7E+6,x
    sta !BG2_7E+10,x : sta !BG2_7E+12,x : sta !BG2_7E+14,x
    jmp .vox_done
.vox_counter:
    ; Role 2 (SOARING_COUNTER): 4-note phrase stepping rows 12 -> 11 -> 11 -> 12!
    lda !ROLL_COL0 : asl : sta !ROLL_TMP_X
    lda !ROLL_TMP_X : clc : adc.w #(12*64) : tax
    lda.w #210 : ora !ROLL_PAL_V : sta !BG2_7E+0,x : sta !BG2_7E+12,x
    lda.w #211 : ora !ROLL_PAL_V : sta !BG2_7E+2,x : sta !BG2_7E+14,x
    lda !ROLL_TMP_X : clc : adc.w #(11*64) : tax
    lda.w #210 : ora !ROLL_PAL_V : sta !BG2_7E+4,x : sta !BG2_7E+8,x
    lda.w #211 : ora !ROLL_PAL_V : sta !BG2_7E+6,x : sta !BG2_7E+10,x
    jmp .vox_done
.vox_swell:
    ; Role 3 (CHOIR_SWELL): twin cathedral swell bars across rows 11 & 12!
    lda !ROLL_COL0 : asl : clc : adc.w #(11*64) : tax
    lda.w #212 : ora !ROLL_PAL_V : sta !BG2_7E+0,x
    lda.w #211 : ora !ROLL_PAL_V : sta !BG2_7E+2,x : sta !BG2_7E+4,x : sta !BG2_7E+6,x
    lda !ROLL_COL0 : asl : clc : adc.w #(12*64) : tax
    lda.w #212 : ora !ROLL_PAL_V : sta !BG2_7E+8,x
    lda.w #211 : ora !ROLL_PAL_V : sta !BG2_7E+10,x : sta !BG2_7E+12,x : sta !BG2_7E+14,x
.vox_done:

    ; ---- 3. CHORD Track (rows 14..16) ----
    ldx !ROLL_SRC
    sep #$20
    lda $0002,x : sec : sbc #16 : and #$07
    rep #$20
    and #$00FF : asl : asl : asl : sta !TMP0
    stz !TMP3
    ldx #$0000
.ch_lp:
    phx
    txa : clc : adc !TMP0 : tax
    sep #$20
    lda !ARPS_7E,x
    rep #$20
    and #$00FF
    beq .ch_rest
    cmp #$0010 : bne .ch_trig
    lda !TMP3 : sta !TMP1
    lda.w #211 : ora !ROLL_PAL_C : sta !TMP2
    bra .ch_plot_bits
.ch_rest:
    stz !TMP3 : bra .ch_next
.ch_trig:
    sta !TMP3 : sta !TMP1
    lda.w #212 : ora !ROLL_PAL_C : sta !TMP2
.ch_plot_bits:
    pla : pha : clc : adc !ROLL_COL0 : asl : sta !ROLL_TMP_X
    lda !TMP1 : and #$0004 : beq .ch_b1
    lda !ROLL_TMP_X : clc : adc.w #(14*64) : tax
    lda !TMP2 : sta !BG2_7E,x
.ch_b1:
    lda !TMP1 : and #$0002 : beq .ch_b0
    lda !ROLL_TMP_X : clc : adc.w #(15*64) : tax
    lda !TMP2 : sta !BG2_7E,x
.ch_b0:
    lda !TMP1 : and #$0001 : beq .ch_next
    lda !ROLL_TMP_X : clc : adc.w #(16*64) : tax
    lda !TMP2 : sta !BG2_7E,x
.ch_next:
    plx : inx : cpx #$0008 : bne .ch_lp

    ; ---- 4. BASS Track (rows 18..19, SMUS v2 tokens 10..17: 48=HOLD, 49=REST, 50..63) ----
    lda #$0001 : sta !TMP3
    ldx #$0000
.bass_lp:
    phx
    txa : clc : adc.w #10 : clc : adc !ROLL_SRC : tax
    sep #$20
    lda $0000,x
    rep #$20
    and #$00FF
    cmp.w #49 : beq .bass_next
    cmp.w #48 : beq .bass_hold
    bcc .bass_next
    cmp.w #64 : bcs .bass_next
    sec : sbc.w #48 : tax
    sep #$20
    lda !BASS_ROW_7E,x
    rep #$20
    and #$00FF : sta !TMP3
    lda.w #210 : ora !ROLL_PAL_B
    bra .bass_plot
.bass_hold:
    lda.w #211 : ora !ROLL_PAL_B
.bass_plot:
    sta !TMP1
    lda !TMP3 : clc : adc.w #18
    asl : asl : asl : asl : asl : asl : sta !TMP2
    pla : pha
    clc : adc !ROLL_COL0 : asl : clc : adc !TMP2 : tax
    lda !TMP1 : sta !BG2_7E,x
.bass_next:
    plx : inx : cpx #$0008 : bne .bass_lp

    ; ---- 5. DRUM Track (rows 21..22, SMUS v2 tokens 6..9: 40..47) ----
    ldx #$0000
.drm_lp:
    phx
    txa : lsr : clc : adc #$0006 : clc : adc !ROLL_SRC : tax
    sep #$20
    lda $0000,x : sec : sbc #40 : and #$07 : asl
    rep #$20
    and #$00FF : sta !TMP0
    pla : pha : and #$0001 : clc : adc !TMP0 : tax
    sep #$20
    lda !DRUMS_7E,x
    rep #$20
    and #$00FF : beq .drm_next
    sta !TMP1
    pla : pha : clc : adc !ROLL_COL0 : asl : sta !ROLL_TMP_X
    lda !TMP1 : and #$002C : beq .drm_low ; Hat ($04), Crash ($08), or Rim ($20)
    lda !ROLL_TMP_X : clc : adc.w #(21*64) : tax
    lda.w #214 : ora !ROLL_PAL_D : sta !BG2_7E,x
.drm_low:
    lda !TMP1 : and #$0013 : beq .drm_next ; Kick ($01), Snare ($02), Tom ($10)
    lda !ROLL_TMP_X : clc : adc.w #(22*64) : tax
    lda !TMP1 : and #$0012 : beq .drm_kick
    lda.w #215 : bra .drm_low_st
.drm_kick:
    lda.w #213
.drm_low_st:
    ora !ROLL_PAL_D : sta !BG2_7E,x
.drm_next:
    plx : inx : cpx #$0008 : bne .drm_lp
    rts

WramClearRollPane:
    rep #$30
    lda !ROLL_COL0 : asl : sta !TMP0
    ldx.w #(5*64)  : jsr .clr5
    ldx.w #(11*64) : jsr .clr2
    ldx.w #(14*64) : jsr .clr3
    ldx.w #(18*64) : jsr .clr2
    ldx.w #(21*64) : jsr .clr2
    rts
.clr5:
    jsr .clr2
.clr3:
    jsr .clr1
.clr2:
    jsr .clr1
.clr1:
    txa : clc : adc !TMP0 : tay
    lda.w #$2000
    sta !BG2_7E+0,y  : sta !BG2_7E+2,y
    sta !BG2_7E+4,y  : sta !BG2_7E+6,y
    sta !BG2_7E+8,y  : sta !BG2_7E+10,y
    sta !BG2_7E+12,y : sta !BG2_7E+14,y
    txa : clc : adc.w #64 : tax
    rts

; ============================================================================
; WramDrawVu5 & String/Number Helpers (All run with DBR = $7E!)
; ============================================================================
WramDrawVu5:
    sta !TMP0
    ldx #$0000
.vu_lp:
    txa : cmp !TMP0 : bcs .vu_off
    cpx #$0004 : beq .vu_red
    cpx #$0003 : beq .vu_yel
    lda.w #(217+$2000) : bra .vu_st
.vu_yel:
    lda.w #(218+$2000) : bra .vu_st
.vu_red:
    lda.w #(219+$2000) : bra .vu_st
.vu_off:
    lda.w #(216+$2000)
.vu_st:
    sta !BG2_7E,y
    iny : iny : inx : cpx #$0005 : bne .vu_lp
    rts

WramPutStrStyle:
    lda #$0009 : sta !TMP1
.lp:
    sep #$20 : lda !STR_STYLES_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrSec6:
    lda #$0006 : sta !TMP1
.lp:
    sep #$20 : lda !STR_SECS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrChord4:
    lda #$0004 : sta !TMP1
.lp:
    sep #$20 : lda !STR_CHORDS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrTemp3:
    lda #$0003 : sta !TMP1
.lp:
    sep #$20 : lda !STR_TEMPS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrKey2:
    lda #$0002 : sta !TMP1
.lp:
    sep #$20 : lda !STR_KEYS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrEcho3:
    lda #$0003 : sta !TMP1
.lp:
    sep #$20 : lda !STR_ECHOS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrMute4:
    lda #$0004 : sta !TMP1
.lp:
    sep #$20 : lda !STR_MUTES_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrArp8:
    lda #$0008 : sta !TMP1
.lp:
    sep #$20 : lda !STR_ARPS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrDyn2:
    lda #$0002 : sta !TMP1
.lp:
    sep #$20 : lda !STR_DYNS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrTimbre5:
    lda #$0005 : sta !TMP1
.lp:
    sep #$20 : lda !STR_TIMBRES_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrRole4:
    lda #$0004 : sta !TMP1
.lp:
    sep #$20 : lda !STR_ROLES_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrExpr3:
    lda #$0003 : sta !TMP1
.lp:
    sep #$20 : lda !STR_EXPRS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutCentisec:
    ldx.w #100 : jsr WramDigitDiv
    pha
    lda.w #(('.'-$20)+$2000) : sta !BG2_7E,y : iny : iny
    pla
    ldx.w #10 : jsr WramDigitDiv
    clc : adc.w #('0'-$20) : ora #$2000 : sta !BG2_7E,y : iny : iny
    lda.w #(('S'-$20)+$2080) : sta !BG2_7E,y : iny : iny
    rts

WramPutDec3:
    ldx.w #100 : jsr WramDigitDiv
    ldx.w #10  : jsr WramDigitDiv
    clc : adc.w #('0'-$20) : ora #$2000 : sta !BG2_7E,y : iny : iny
    rts

WramDigitDiv:
    stx !TMP1 : ldx #$0000
.wd_lp:
    cmp !TMP1 : bcc .wd_done
    sec : sbc !TMP1 : inx : bra .wd_lp
.wd_done:
    pha : txa : clc : adc.w #('0'-$20) : ora #$2000
    sta !BG2_7E,y : iny : iny : pla
    rts

; ============================================================================
; WramUpdateOamPlayhead & WramSyncStyleTheme (called from WramVBlankDma, DBR=$00)
; ============================================================================
WramUpdateOamPlayhead:
    rep #$30
    lda !TEL_CUR_STEP
    and #$0007 : asl : asl : asl : clc : adc.w #40 : sta !TMP0
    lda !TEL_PAUSED : bne .ph_no_sub
    lda !STEP_VBL_CNT : lsr
    cmp #$0008 : bcc .ph_sub_ok
    lda #$0007
.ph_sub_ok:
    clc : adc !TMP0 : sta !TMP0
.ph_no_sub:
    sep #$20
    stz $2102 : stz $2103
    lda !TMP0 : sec : sbc #$02 : sta $2104
    lda #31  : sta $2104
    lda #225 : sta $2104
    lda #$30 : sta $2104

    ldx #$0000
    lda #39 : sta !TMP1
.ph_lp:
    lda !TMP0 : sta $2104
    lda !TMP1 : sta $2104
    lda #224  : sta $2104
    lda #$30  : sta $2104
    lda !TMP1 : clc : adc #$08 : sta !TMP1
    inx : cpx.w #18 : bne .ph_lp ; 18 rows (rows 5..22 covering all 5 tracks!)
    rts

WramSyncStyleTheme:
    rep #$30
    lda !TEL_STYLE : asl : asl : asl : asl : tax
    sep #$20
    lda #$02 : sta $2121
    lda $7E308C,x : sta $2122
    lda $7E308D,x : sta $2122
    lda #130 : sta $2121
    lda $7E308C,x : sta $2122
    lda $7E308D,x : sta $2122
    stz $2121
    lda $7E308E,x : sta $2122
    lda $7E308F,x : sta $2122
    rts
