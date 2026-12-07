; ============================================================================
; SNES AI MUSIC — WRAM-Resident 60 FPS Mode 1 Tracker HUD & Piano Roll Renderer
; ============================================================================
; Included INSIDE the relocatable WRAM block (`base $0200`) of main.asm!
; Runs with DBR = $7E inside WramUpdateHud so ALL tilemaps ($2000/$2800) and
; mirrored tables ($3000..$32FF) use fast 16-bit absolute addressing with ZERO
; ROM or Cart SRAM reads (100% parallel while SuperFX holds RON=1, RAN=1!).
; ============================================================================

; Bank $7E 16-bit offsets (used with DBR = $7E!)
!BG1_7E        = $2000    ; 2 KB BG1 tilemap mirror
!BG2_7E        = $2800    ; 2 KB BG2 tilemap mirror
!CHORDS_7E     = $3000    ; 48 B  CHORD_NOTES[16][3]
!ARPS_7E       = $3030    ; 64 B  ARP_PATTERNS[8][8]
!DRUMS_7E      = $3070    ; 16 B  DRUM_BEATS[8][2]
!STYLEMETA_7E  = $3080    ; 128 B STYLE_META[8][16]
!STR_STYLES_7E = $3100    ; 8 x 10 B
!STR_CHORDS_7E = $3150    ; 16 x 6 B
!STR_TEMPS_7E  = $31B0    ; 4 x 4 B
!STR_KEYS_7E   = $31C0    ; 6 x 4 B
!STR_ECHOS_7E  = $31D8    ; 3 x 5 B
!STR_MUTES_7E  = $31E8    ; 6 x 6 B
!STR_ARPS_7E   = $320C    ; 8 x 9 B
!STR_DYNS_7E   = $3254    ; 4 x 3 B
!LEAD_ROW_7E   = $3270    ; 28 B
!BASS_ROW_7E   = $3290    ; 16 B

; ============================================================================
; WramUpdateHud: Rebuild dynamic BG2 HUD rows + Piano Rolls + VU Meters in $7E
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

    ; 2. Row 2: STYLE name (cols 7..15) + CHORD progression (cols 23..30)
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
    ldy.w #(2*64+7*2)
    jsr WramPutStrStyle

    ; Active Chord H1 > H2 (cols 23..30)
    sep #$20
    lda !NOW_BAR_BUF+0
    rep #$20
    and #$000F
    asl : sta !TMP0
    asl : clc : adc !TMP0        ; * 6
    tax
    lda.w #$2000 : sta !TMP2
    ldy.w #(2*64+23*2)
    jsr WramPutStrChord3

    lda.w #(('>'-$20)+$2040)
    sta !BG2_7E+(2*64+26*2)

    sep #$20
    lda !NOW_BAR_BUF+1
    rep #$20
    and #$000F
    asl : sta !TMP0
    asl : clc : adc !TMP0
    tax
    lda.w #$2000 : sta !TMP2
    ldy.w #(2*64+28*2)
    jsr WramPutStrChord3

    ; 3. Row 3: BAR:NNN (cols 5..7), BPM (cols 10..12), KEY (cols 21..22), T:TMP (cols 27..29)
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
    ldy.w #(3*64+10*2)
    jsr WramPutDec3

    lda !TEL_KEY_IDX
    asl : asl
    tax
    lda.w #$2000 : sta !TMP2
    ldy.w #(3*64+21*2)
    jsr WramPutStrKey

    lda !TEL_TEMP
    asl : asl
    tax
    lda.w #$2040 : sta !TMP2
    ldy.w #(3*64+27*2)
    jsr WramPutStrTemp

    ; 4. Right Studio Rack (cols 23..30)
    ;    Row 6: ECHO mode (cols 26..29)
    lda !TEL_ECHO_MODE
    asl : asl : clc : adc !TEL_ECHO_MODE ; * 5
    tax
    lda.w #$2400 : sta !TMP2
    ldy.w #(6*64+26*2)
    jsr WramPutStrEcho

    ;    Row 8: MIX/MUTE preset (cols 25..29)
    lda !TEL_MUTE_IDX
    asl : sta !TMP0
    asl : clc : adc !TMP0        ; * 6
    tax
    lda.w #$2800 : sta !TMP2
    ldy.w #(8*64+25*2)
    jsr WramPutStrMute

    ;    Row 10: SEED (cols 27..29)
    lda !TEL_SEED
    ldy.w #(10*64+27*2)
    jsr WramPutDec3

    ;    Rows 12..15: 4 Live VU Meters! (5 horizontal segments at cols 25..29)
    lda !VU_LEAD  : ldy.w #(12*64+25*2) : jsr WramDrawVu5
    lda !VU_CHORD : ldy.w #(13*64+25*2) : jsr WramDrawVu5
    lda !VU_BASS  : ldy.w #(14*64+25*2) : jsr WramDrawVu5
    lda !VU_DRUM  : ldy.w #(15*64+25*2) : jsr WramDrawVu5

    ;    Row 17: GSU-2 measured bar time in centiseconds ("0.92S" at cols 25..29)
    lda !TEL_GSU_VBL
    sta !TMP0
    asl : asl : clc : adc !TMP0
    sta $004204
    sep #$20
    lda #$03
    sta $004206
    nop : nop : nop : nop : nop : nop : nop : nop
    rep #$20
    lda $004214
    ldy.w #(17*64+25*2)
    jsr WramPutCentisec

    ;    Row 19: Active buffer (A/B) + Underrun status (OK / UR)
    lda !TEL_ACT_BUF
    bne .buf_is_b
    lda.w #(('A'-$20)+$2800)
    bra .buf_wr
.buf_is_b:
    lda.w #(('B'-$20)+$2C00)
.buf_wr:
    sta !BG2_7E+(19*64+27*2)

    lda !TEL_UNDERRUNS
    bne .ur_bad
    lda.w #(('O'-$20)+$2800) : sta !BG2_7E+(19*64+29*2)
    lda.w #(('K'-$20)+$2800) : sta !BG2_7E+(19*64+30*2)
    bra .row23
.ur_bad:
    lda.w #(('U'-$20)+$3000) : sta !BG2_7E+(19*64+29*2)
    lda.w #(('R'-$20)+$3000) : sta !BG2_7E+(19*64+30*2)

.row23:
    ; 5. Row 23: ARP mode (cols 5..12), DYN (cols 18..19), PLAY/HOLD (cols 26..29)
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
    jsr WramPutStrArp

    sep #$20
    lda !NOW_BAR_BUF+3
    sec : sbc #24
    rep #$20
    and #$0003
    sta !TMP0
    asl : clc : adc !TMP0        ; * 3
    tax
    lda.w #$2C00 : sta !TMP2
    ldy.w #(23*64+18*2)
    jsr WramPutStrDyn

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
    ; 6. Rebuild Piano Rolls when dirty!
    lda !ROLL_DIRTY
    beq .hud_done
    stz !ROLL_DIRTY
    jsr WramRenderNowRoll
    jsr WramRenderNextRoll
.hud_done:
    plb
    rts

; ============================================================================
; WramRenderNowRoll / WramRenderNextRoll (called with DBR = $7E!)
; ============================================================================
WramRenderNowRoll:
    rep #$30
    lda.w #5            : sta !ROLL_COL0
    lda !TEL_BARS_PLAY
    bne .has_now
    jmp WramClearRollPane
.has_now:
    lda.w #!NOW_BAR_BUF : sta !ROLL_SRC
    lda.w #$2400        : sta !ROLL_PAL_L
    lda.w #$2800        : sta !ROLL_PAL_C
    lda.w #$2C00        : sta !ROLL_PAL_B
    lda.w #$3000        : sta !ROLL_PAL_D
    jmp WramRenderBarCommon

WramRenderNextRoll:
    rep #$30
    lda !NEXT_BAR_VALID
    bne .has_next
    lda.w #14 : sta !ROLL_COL0
    jsr WramClearRollPane
    lda.w #(('G'-$20)+$2C00) : sta !BG2_7E+(7*64+15*2)
    lda.w #(('S'-$20)+$2C00) : sta !BG2_7E+(7*64+16*2)
    lda.w #(('U'-$20)+$2C00) : sta !BG2_7E+(7*64+17*2)
    lda.w #(('.'-$20)+$2C00) : sta !BG2_7E+(7*64+18*2)
    lda.w #(('.'-$20)+$2C00) : sta !BG2_7E+(7*64+19*2)
    lda.w #(('.'-$20)+$2C00) : sta !BG2_7E+(7*64+20*2)
    lda !TEL_VBLANKS
    sec : sbc !GSU_START_VBL
    lsr : lsr : lsr
    cmp #$0008 : bcc .gp_ok
    lda #$0007
.gp_ok:
    sta !TMP0
    ldx #$0000
    ldy.w #(8*64+14*2)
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
    lda.w #$3400         : sta !ROLL_PAL_L
    sta !ROLL_PAL_C : sta !ROLL_PAL_B : sta !ROLL_PAL_D

WramRenderBarCommon:
    jsr WramClearRollPane

    ; ---- 1. LEAD Track (rows 5..10, tokens 16..23) ----
    lda #$0002 : sta !TMP3
    ldx #$0000
.lead_lp:
    phx
    txa : clc : adc.w #16 : clc : adc !ROLL_SRC : tax
    sep #$20
    lda $0000,x                  ; $7E:00A0/$00C0 -> same as $00:00A0/$00C0!
    rep #$20
    and #$00FF
    cmp.w #53 : beq .lead_next
    cmp.w #52 : beq .lead_hold
    bcc .lead_next
    cmp.w #80 : bcs .lead_next
    sec : sbc.w #52 : tax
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

    ; ---- 2. CHORD Track (rows 12..14) ----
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
    lda !ROLL_TMP_X : clc : adc.w #(12*64) : tax
    lda !TMP2 : sta !BG2_7E,x
.ch_b1:
    lda !TMP1 : and #$0002 : beq .ch_b0
    lda !ROLL_TMP_X : clc : adc.w #(13*64) : tax
    lda !TMP2 : sta !BG2_7E,x
.ch_b0:
    lda !TMP1 : and #$0001 : beq .ch_next
    lda !ROLL_TMP_X : clc : adc.w #(14*64) : tax
    lda !TMP2 : sta !BG2_7E,x
.ch_next:
    plx : inx : cpx #$0008 : bne .ch_lp

    ; ---- 3. BASS Track (rows 16..18, tokens 8..15) ----
    lda #$0001 : sta !TMP3
    ldx #$0000
.bass_lp:
    phx
    txa : clc : adc.w #8 : clc : adc !ROLL_SRC : tax
    sep #$20
    lda $0000,x
    rep #$20
    and #$00FF
    cmp.w #37 : beq .bass_next
    cmp.w #36 : beq .bass_hold
    bcc .bass_next
    cmp.w #52 : bcs .bass_next
    sec : sbc.w #36 : tax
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
    lda !TMP3 : clc : adc #$0010
    asl : asl : asl : asl : asl : asl : sta !TMP2
    pla : pha
    clc : adc !ROLL_COL0 : asl : clc : adc !TMP2 : tax
    lda !TMP1 : sta !BG2_7E,x
.bass_next:
    plx : inx : cpx #$0008 : bne .bass_lp

    ; ---- 4. DRUM Track (rows 20..21) ----
    ldx #$0000
.drm_lp:
    phx
    txa : lsr : clc : adc #$0004 : clc : adc !ROLL_SRC : tax
    sep #$20
    lda $0000,x : sec : sbc #28 : and #$07 : asl
    rep #$20
    and #$00FF : sta !TMP0
    pla : pha : and #$0001 : clc : adc !TMP0 : tax
    sep #$20
    lda !DRUMS_7E,x
    rep #$20
    and #$00FF : beq .drm_next
    sta !TMP1
    pla : pha : clc : adc !ROLL_COL0 : asl : sta !ROLL_TMP_X
    lda !TMP1 : and #$000C : beq .drm_low
    lda !ROLL_TMP_X : clc : adc.w #(20*64) : tax
    lda.w #214 : ora !ROLL_PAL_D : sta !BG2_7E,x
.drm_low:
    lda !TMP1 : and #$0013 : beq .drm_next
    lda !ROLL_TMP_X : clc : adc.w #(21*64) : tax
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
    ldx.w #(5*64)  : jsr .clr6
    ldx.w #(12*64) : jsr .clr3
    ldx.w #(16*64) : jsr .clr3
    ldx.w #(20*64) : jsr .clr2
    rts
.clr6:
    jsr .clr3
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

WramPutStrChord3:
    lda #$0003 : sta !TMP1
.lp:
    sep #$20 : lda !STR_CHORDS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrTemp:
    lda #$0003 : sta !TMP1
.lp:
    sep #$20 : lda !STR_TEMPS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrKey:
    lda #$0002 : sta !TMP1
.lp:
    sep #$20 : lda !STR_KEYS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrEcho:
    lda #$0004 : sta !TMP1
.lp:
    sep #$20 : lda !STR_ECHOS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrMute:
    lda #$0005 : sta !TMP1
.lp:
    sep #$20 : lda !STR_MUTES_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrArp:
    lda #$0008 : sta !TMP1
.lp:
    sep #$20 : lda !STR_ARPS_7E,x : sec : sbc #$20 : rep #$20
    and #$00FF : clc : adc !TMP2 : sta !BG2_7E,y
    inx : iny : iny : dec !TMP1 : bne .lp
    rts

WramPutStrDyn:
    lda #$0002 : sta !TMP1
.lp:
    sep #$20 : lda !STR_DYNS_7E,x : sec : sbc #$20 : rep #$20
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
    inx : cpx.w #17 : bne .ph_lp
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
