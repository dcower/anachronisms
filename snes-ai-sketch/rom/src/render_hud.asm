!OP_HALT_ID = 9
; ============================================================================
; Mode 1 Graphics: Dual 96x96 Canvas Tilemap, Glowing OAM Cursor &
; Sleek 1993 16-Bit SuperFX Retail HUD Renderer
; ============================================================================
; Screen geometry (256x224 = 32x28 tiles, BG1/BG2 scroll Y=-1 so row r = Y=r*8):
;   Row 0       : Recessed metallic header bar + preset pill + status badge
;   Row 1       : Canvas titles (SKETCH XX,YY  |  AI CODE [DIFF/CLEAN])
;   Row 2       : Top beveled metallic canvas bezels (cols 1..14 & 17..30)
;   Rows 3..14  : Dual 96x96 px (12x12 tile, 6x6 px/cell) canvases + center LEDs
;   Row 15      : Bottom beveled metallic canvas bezels
;   Row 16      : Live glowing IoU % LED gauge bar + step count
;   Row 17      : Cyberdeck Bytecode Terminal top border
;   Rows 18..21 : All 8 synthesized bytecode instructions (2 cols x 4 rows)
;   Row 22      : Cyberdeck Bytecode Terminal bottom border
;   Row 23      : Contextual diff legend / status hint strip
;   Rows 24..25 : Multi-color pixel-art SNES button keycap footer
;   Rows 26..27 : Clean deep midnight overscan-safe margin
; ============================================================================

; ---- Preset Name Buffer in SRAM (unpacked by GSU-2 on preset load!) ----
!SRAM_PRESET_NAME = $700620 ; 8 B ASCII preset name (space-padded)

; ============================================================================
; InitBg1Map: Wire BG1 32x32 tilemap to Left (tiles 16..159) & Right (160..303)
; Column-major contiguous layout matches GSU-2 SCMR=$19 4bpp 128px PLOT +
; 12x384B sequential DMA!
; ============================================================================
InitBg1Map:
    rep #$30
    ; Clear entire BG1_MAP (1024 words) to blank tile 0
    ldx.w #$0000
    lda.w #$0000
.clr_bg1:
    sta !BG1_MAP,x
    inx : inx
    cpx.w #2048
    bne .clr_bg1

    ; Left Canvas: cols 2..13 (c=0..11), rows 3..14 (r=0..11), tile = 16 + c*12 + r
    lda.w #16
    sta !R_TMP2              ; running tile index
    ldx.w #$0000             ; c = 0..11
.left_col:
    stx !R_TMP0              ; save c
    ldy.w #$0000             ; r = 0..11
.left_row:
    ; map_offset = ((r + 3) * 32 + (c + 2)) * 2
    tya
    clc : adc.w #3
    asl : asl : asl : asl : asl
    clc : adc !R_TMP0
    clc : adc.w #2
    asl
    tax
    lda !R_TMP2
    sta !BG1_MAP,x
    inc !R_TMP2
    iny
    cpy.w #12
    bne .left_row
    ldx !R_TMP0
    inx
    cpx.w #12
    bne .left_col

    ; Right Canvas: cols 18..29 (c=0..11), rows 3..14 (r=0..11), tile = 160 + c*12 + r
    lda.w #160
    sta !R_TMP2
    ldx.w #$0000
.right_col:
    stx !R_TMP0
    ldy.w #$0000
.right_row:
    tya
    clc : adc.w #3
    asl : asl : asl : asl : asl
    clc : adc !R_TMP0
    clc : adc.w #18
    asl
    tax
    lda !R_TMP2
    sta !BG1_MAP,x
    inc !R_TMP2
    iny
    cpy.w #12
    bne .right_row
    ldx !R_TMP0
    inx
    cpx.w #12
    bne .right_col
    rts

; ============================================================================
; OAM Hardware Sprite Helpers & BuildOamFrame
; ============================================================================
OamClear:
    rep #$30
    stz !OAM_IDX
    sep #$20
    lda.b #$F0
    ldx.w #$0001
.oc_lp:
    sta !OAM_LO,x
    inx : inx : inx : inx
    cpx.w #512
    bcc .oc_lp
    rep #$20
    ldx.w #$0000
.oc_hi:
    stz !OAM_HI,x
    inx : inx
    cpx.w #32
    bne .oc_hi
    rts

BuildOamFrame:
    jsr OamClear
    rep #$30

    ; Sprite 0: Glowing 8x8 Bracket Cursor framing Left Sketchpad cell (cur_x, cur_y)
    ; X = 16 + cur_x * 6 - 1 = 15 + cur_x * 6
    lda !TEL_CUR_X
    asl                      ; *2
    sta !R_TMP0
    asl                      ; *4
    clc : adc !R_TMP0        ; *6
    clc : adc.w #15
    sta !OAM_X

    ; Y = 24 + cur_y * 6 - 1 - 1 (SNES OAM -1 scanline offset) = 22 + cur_y * 6
    lda !TEL_CUR_Y
    asl
    sta !R_TMP0
    asl
    clc : adc !R_TMP0
    clc : adc.w #22
    sta !OAM_Y

    ; Choose cursor tile: Coral if holding Y (erase), else pulse Gold/Cyan at ~2Hz
    lda !JOY_CUR
    bit.w #!BTN_Y
    bne .cur_erase
    lda !TEL_VBLANKS
    and.w #$0010
    bne .cur_cyan
    lda.w #$0000             ; Tile 0: Gold brackets
    bra .cur_put
.cur_cyan:
    lda.w #$0001             ; Tile 1: Cyan brackets
    bra .cur_put
.cur_erase:
    lda.w #$0002             ; Tile 2: Coral erase brackets
.cur_put:
    sep #$20
    sta !OAM_LO+2
    lda !OAM_X : sta !OAM_LO+0
    lda !OAM_Y : sta !OAM_LO+1
    lda.b #$30 : sta !OAM_LO+3 ; Priority 3, OBJ Pal 0

    ; Sprite 1: Animated Emerald AI Spark while coding (state 1) or replaying (state 3)
    rep #$30
    lda !TEL_STATE
    cmp.w #$0001 : beq .show_spark
    cmp.w #$0003 : beq .show_spark
    rts
.show_spark:
    ; Float smoothly in center gap (X=124, Y=58 + (vbl & 15))
    lda !TEL_VBLANKS
    and.w #$000F
    clc : adc.w #56
    sep #$20
    sta !OAM_LO+5
    lda.b #124 : sta !OAM_LO+4
    lda.b #$03 : sta !OAM_LO+6 ; Tile 3: Emerald AI Spark
    lda.b #$30 : sta !OAM_LO+7
    rep #$30
    rts

; ============================================================================
; BG2 Tilemap Drawing Primitives (operate on !HUD_MAP in WRAM $7E:2000)
; ============================================================================

; HudOffset: returns X = (R_ROW * 32 + R_COL) * 2
HudOffset:
    rep #$30
    lda !R_ROW
    asl : asl : asl : asl : asl
    clc : adc !R_COL
    asl
    tax
    rts

; HudPutTile: write A (full tile+attr word) at (R_ROW, R_COL) and increment R_COL
HudPutTile:
    rep #$30
    pha
    jsr HudOffset
    pla
    sta !HUD_MAP,x
    inc !R_COL
    rts

; HudPutStr: write null-terminated ASCII string at Bank $00 ptr Y, using !R_PAL & !R_PANEL_OFF
HudPutStr:
    rep #$30
    sty !R_PTR
    jsr HudOffset
    ldy.w #$0000
.ps_lp:
    sep #$20
    lda (!R_PTR),y
    beq .ps_done
    sec : sbc.b #$20
    rep #$20
    and.w #$003F
    ora !R_PANEL_OFF
    ora !R_PAL
    sta !HUD_MAP,x
    inx : inx
    inc !R_COL
    iny
    bra .ps_lp
.ps_done:
    rep #$30
    rts

; HudPutDec2: write 2-digit decimal (00..99) of A at (R_ROW, R_COL)
HudPutDec2:
    rep #$30
    ldy.w #$0000
.d2_tens:
    cmp.w #10
    bcc .d2_emit
    sec : sbc.w #10
    iny
    bra .d2_tens
.d2_emit:
    pha                      ; save ones
    tya
    clc : adc.w #$0010       ; '0' - $20 = $10
    ora !R_PANEL_OFF
    ora !R_PAL
    jsr HudPutTile
    pla
    clc : adc.w #$0010
    ora !R_PANEL_OFF
    ora !R_PAL
    jsr HudPutTile
    rts

; HudPutDec3: write right-aligned 3-digit decimal (0..999) of A at (R_ROW, R_COL)
HudPutDec3:
    rep #$30
    sta !R_TMP0
    ; Hundreds
    ldy.w #$0000
    lda !R_TMP0
.d3_hun:
    cmp.w #100
    bcc .d3_hdone
    sec : sbc.w #100
    iny
    bra .d3_hun
.d3_hdone:
    sta !R_TMP0
    tya : beq .d3_hspc
    clc : adc.w #$0010
    bra .d3_hput
.d3_hspc:
    lda.w #$0000             ; space
.d3_hput:
    ora !R_PANEL_OFF : ora !R_PAL
    jsr HudPutTile
    ; Tens
    ldy.w #$0000
    lda !R_TMP0
.d3_ten:
    cmp.w #10
    bcc .d3_tdone
    sec : sbc.w #10
    iny
    bra .d3_ten
.d3_tdone:
    sta !R_TMP0
    tya : bne .d3_tdig
    ; Leading zero only if hundreds was nonzero (i.e. >= 100)
    lda !TEL_IOU_PCT
    cmp.w #100 : bcs .d3_tdig
    lda.w #$0000
    bra .d3_tput
.d3_tdig:
    tya : clc : adc.w #$0010
.d3_tput:
    ora !R_PANEL_OFF : ora !R_PAL
    jsr HudPutTile
    ; Ones
    lda !R_TMP0
    clc : adc.w #$0010
    ora !R_PANEL_OFF : ora !R_PAL
    jsr HudPutTile
    rts

; HudPutHex1: write 1 hex digit (0..F) of A & $0F at (R_ROW, R_COL)
HudPutHex1:
    rep #$30
    and.w #$000F
    cmp.w #10
    bcc .hx_num
    clc : adc.w #($0021-10) ; 'A' - $20 = $21
    bra .hx_put
.hx_num:
    clc : adc.w #$0010        ; '0' - $20 = $10
.hx_put:
    ora !R_PANEL_OFF : ora !R_PAL
    jsr HudPutTile
    rts

; ============================================================================
; BuildHudFull: Render Complete Sleek 16-Bit Retail SuperFX UI into !HUD_MAP
; ============================================================================
BuildHudFull:
    rep #$30
    ; 1. Clear entire BG2 HUD tilemap to transparent blank (0)
    ldx.w #$0000
    lda.w #$0000
.clr_hud:
    sta !HUD_MAP,x
    inx : inx
    cpx.w #2048
    bne .clr_hud

    ; ------------------------------------------------------------------------
    ; ROW 0: Recessed Metallic Header Bar + Preset Pill + Status Badge
    ; ------------------------------------------------------------------------
    stz !R_ROW
    stz !R_COL
    ldy.w #32
.hdr_bg:
    lda.w #(!T_HDR_STRIP|!HUD_WHITE)
    jsr HudPutTile
    dey : bne .hdr_bg

    ; Col 1: Stylus Emblem + "SFX SKETCH" (panel-backed!)
    lda.w #1 : sta !R_COL
    lda.w #(!T_EMB_STYLUS|!HUD_WHITE)
    jsr HudPutTile
    lda.w #$0040 : sta !R_PANEL_OFF
    lda.w #!HUD_WHITE : sta !R_PAL
    ldy.w #StrTitle
    jsr HudPutStr

    ; Cols 13..22: Rounded Gold Pill with Active Preset Name (8 chars!)
    lda.w #13 : sta !R_COL
    lda.w #(!T_PILL_GOLD|!HUD_GOLD)
    jsr HudPutTile

    ; Print either "CUSTOM  " or 8-char SRAM_PRESET_NAME
    lda !TEL_CUSTOM
    bne .hdr_custom
    lda.w #!HUD_GOLD : sta !R_PAL
    ldx.w #$0000
.hdr_pname:
    sep #$20
    lda !SRAM_PRESET_NAME,x
    cmp.b #$20 : bcs .hp_ok
    lda.b #$20
.hp_ok:
    sec : sbc.b #$20
    rep #$20
    and.w #$003F
    ora.w #$0040
    ora.w #!HUD_GOLD
    phx
    jsr HudPutTile
    plx
    inx
    cpx.w #8
    bne .hdr_pname
    bra .hdr_pill_r
.hdr_custom:
    lda.w #!HUD_CYAN : sta !R_PAL
    ldy.w #StrCustom
    jsr HudPutStr
.hdr_pill_r:
    lda.w #(!T_PILL_GOLD|!HUD_GOLD|!FLIP_H)
    jsr HudPutTile

    ; Cols 23..30: Status Badge Pill (DRAW / CODE / DONE / PLAY)
    lda.w #23 : sta !R_COL
    lda.w #(!T_PILL_SLATE|!HUD_WHITE)
    jsr HudPutTile
    lda !TEL_STATE
    cmp.w #$0001 : beq .st_code
    cmp.w #$0002 : beq .st_done
    cmp.w #$0003 : beq .st_play
    ; State 0: DRAW
    lda.w #!HUD_CYAN : sta !R_PAL
    ldy.w #StrStDraw
    jsr HudPutStr
    bra .st_cap
.st_code:
    lda.w #!HUD_GOLD : sta !R_PAL
    ldy.w #StrStCode
    jsr HudPutStr
    bra .st_cap
.st_done:
    lda.w #!HUD_GREEN : sta !R_PAL
    ldy.w #StrStDone
    jsr HudPutStr
    bra .st_cap
.st_play:
    lda.w #!HUD_CYAN : sta !R_PAL
    ldy.w #StrStPlay
    jsr HudPutStr
.st_cap:
    lda.w #(!T_PILL_SLATE|!HUD_WHITE|!FLIP_H)
    jsr HudPutTile

    ; ------------------------------------------------------------------------
    ; ROW 1: Canvas Sub-Headers (SKETCH XX,YY  |  AI CODE [DIFF/CLEAN])
    ; ------------------------------------------------------------------------
    lda.w #1 : sta !R_ROW
    stz !R_PANEL_OFF
    lda.w #2 : sta !R_COL
    lda.w #!HUD_CYAN : sta !R_PAL
    ldy.w #StrSketchHdr
    jsr HudPutStr
    ; Live Cursor Coordinates XX,YY
    lda.w #!HUD_WHITE : sta !R_PAL
    lda !TEL_CUR_X : jsr HudPutDec2
    lda.w #((','-$20)|!HUD_SLATE) : jsr HudPutTile
    lda !TEL_CUR_Y : jsr HudPutDec2

    ; Right header: AI CODE + [DIFF] or [CLEAN]
    lda.w #18 : sta !R_COL
    lda.w #!HUD_GOLD : sta !R_PAL
    ldy.w #StrAiHdr
    jsr HudPutStr
    lda !TEL_DIFF_MODE
    beq .hdr_clean
    lda.w #!HUD_GREEN : sta !R_PAL
    ldy.w #StrDiffOn
    jsr HudPutStr
    bra .row2_bezel
.hdr_clean:
    lda.w #!HUD_SLATE : sta !R_PAL
    ldy.w #StrClean
    jsr HudPutStr

    ; ------------------------------------------------------------------------
    ; ROWS 2..15: Dual Symmetrical Beveled Metallic Canvas Frames + Center LEDs
    ; ------------------------------------------------------------------------
.row2_bezel:
    ; Top bezel row 2 (Left cols 1..14, Right cols 17..30)
    lda.w #2 : sta !R_ROW
    lda.w #1 : sta !R_COL : jsr DrawBezelTop
    lda.w #17 : sta !R_COL : jsr DrawBezelTop

    ; Side rails rows 3..14
    lda.w #3 : sta !R_ROW
.side_lp:
    lda !R_ROW
    cmp.w #3 : beq .side_ext_top
    cmp.w #14 : beq .side_ext_bot
    cmp.w #8 : beq .side_rivet
    cmp.w #9 : beq .side_rivet
    lda.w #(!T_BZ_LEFT|!HUD_WHITE)
    bra .side_put
.side_ext_top:
    lda.w #(!T_BZ_CEXT_V|!HUD_WHITE)
    bra .side_put
.side_ext_bot:
    lda.w #(!T_BZ_CEXT_V|!HUD_WHITE|!FLIP_V)
    bra .side_put
.side_rivet:
    lda.w #(!T_BZ_RIVET|!HUD_WHITE)
.side_put:
    sta !R_TMP0
    ; Left frame left/right rails (cols 1 and 14)
    lda.w #1  : sta !R_COL : lda !R_TMP0 : jsr HudPutTile
    lda.w #14 : sta !R_COL : lda !R_TMP0 : ora.w #!FLIP_H : jsr HudPutTile
    ; Right frame left/right rails (cols 17 and 30)
    lda.w #17 : sta !R_COL : lda !R_TMP0 : jsr HudPutTile
    lda.w #30 : sta !R_COL : lda !R_TMP0 : ora.w #!FLIP_H : jsr HudPutTile

    inc !R_ROW
    lda !R_ROW
    cmp.w #15
    bne .side_lp

    ; Center gap (cols 15..16): 8 vertical step LEDs (rows 5..12, col 15) + flow >> (col 16)
    ldy.w #$0000             ; step idx 0..7
.vled_lp:
    tya : clc : adc.w #5 : sta !R_ROW
    lda.w #15 : sta !R_COL
    tya : cmp !TEL_VIEW_STEP : bcs .vled_off
    lda.w #(!T_VSTEP_1|!HUD_GREEN)
    bra .vled_put
.vled_off:
    lda.w #(!T_VSTEP_0|!HUD_WHITE)
.vled_put:
    phy
    jsr HudPutTile
    ply
    iny
    cpy.w #8
    bne .vled_lp

    ; Glowing >> flow arrows in col 16 rows 8..9
    lda !TEL_STATE : bne .flow_lit
    lda.w #(!T_FLOW_OFF|!HUD_WHITE)
    bra .flow_put
.flow_lit:
    lda.w #(!T_FLOW_ON|!HUD_GOLD)
.flow_put:
    sta !R_TMP0
    lda.w #8 : sta !R_ROW : lda.w #16 : sta !R_COL : lda !R_TMP0 : jsr HudPutTile
    lda.w #9 : sta !R_ROW : lda.w #16 : sta !R_COL : lda !R_TMP0 : jsr HudPutTile

    ; Bottom bezel row 15 (V-flip of top bezel!)
    lda.w #15 : sta !R_ROW
    lda.w #1  : sta !R_COL : jsr DrawBezelBot
    lda.w #17 : sta !R_COL : jsr DrawBezelBot

    ; ------------------------------------------------------------------------
    ; ROW 16: Live Glowing IoU % LED Gauge Bar + Step Counter
    ; ------------------------------------------------------------------------
    lda.w #16 : sta !R_ROW
    stz !R_PANEL_OFF

    ; Determine IoU color tier: >=75% Emerald, >=40% Gold, >0% Coral, 0% Slate
    lda !TEL_IOU_PCT
    beq .iou_slate
    cmp.w #75 : bcs .iou_green
    cmp.w #40 : bcs .iou_gold
    lda.w #!HUD_RED : bra .iou_col_ok
.iou_slate:
    lda.w #!HUD_SLATE : bra .iou_col_ok
.iou_gold:
    lda.w #!HUD_GOLD : bra .iou_col_ok
.iou_green:
    lda.w #!HUD_GREEN
.iou_col_ok:
    sta !R_TMP2              ; active LED gauge palette word

    ; Cols 1..4: "IOU "
    lda.w #1 : sta !R_COL
    lda.w #!HUD_WHITE : sta !R_PAL
    ldy.w #StrIouLbl : jsr HudPutStr

    ; Cols 5..8: " 91%"
    lda !R_TMP2 : sta !R_PAL
    lda !TEL_IOU_PCT : jsr HudPutDec3
    lda.w #(('%'-$20)) : ora !R_TMP2 : jsr HudPutTile

    ; Cols 10..24: 15-tile LED Gauge (left cap + 13 mid tiles + right cap)
    ; lit_segs = (iou_pct * 15) / 100  (computed cleanly via 16-bit add loop -> 0..15)
    lda !TEL_IOU_PCT
    asl : asl : asl : asl    ; *16
    sec : sbc !TEL_IOU_PCT   ; *15
    ldy.w #$0000
.div100:
    cmp.w #100 : bcc .div100_done
    sec : sbc.w #100
    iny
    bra .div100
.div100_done:
    ; If iou > 0 and lit_segs == 0, show at least 1 cap lit!
    cpy.w #0 : bne .segs_ok
    lda !TEL_IOU_PCT : beq .segs_ok
    ldy.w #1
.segs_ok:
    sty !R_TMP1              ; lit_segs (0..15)

    lda.w #10 : sta !R_COL
    ; Left cap (seg 0)
    lda !R_TMP1 : beq .gc_l0
    lda.w #!T_GAUGE_L1 : ora !R_TMP2 : bra .gc_lput
.gc_l0:
    lda.w #(!T_GAUGE_L0|!HUD_WHITE)
.gc_lput:
    jsr HudPutTile

    ; 13 mid segments (segs 1..13)
    ldy.w #1
.gm_lp:
    tya : cmp !R_TMP1 : bcs .gm_empty
    ; Active tip if y+1 == lit_segs and lit_segs < 15
    inc a : cmp !R_TMP1 : bne .gm_full
    lda.w #!T_GAUGE_TIP : ora !R_TMP2 : bra .gm_put
.gm_full:
    lda.w #!T_GAUGE_M1 : ora !R_TMP2 : bra .gm_put
.gm_empty:
    lda.w #(!T_GAUGE_M0|!HUD_WHITE)
.gm_put:
    phy : jsr HudPutTile : ply
    iny
    cpy.w #14
    bne .gm_lp

    ; Right cap (seg 14)
    lda !R_TMP1 : cmp.w #15 : bcc .gc_r0
    lda.w #(!T_GAUGE_L1|!FLIP_H) : ora !R_TMP2 : bra .gc_rput
.gc_r0:
    lda.w #(!T_GAUGE_L0|!HUD_WHITE|!FLIP_H)
.gc_rput:
    jsr HudPutTile

    ; Cols 26..30: "S 6/8"
    lda.w #26 : sta !R_COL
    lda.w #!HUD_SLATE : sta !R_PAL
    lda.w #(('S'-$20)|!HUD_SLATE) : jsr HudPutTile
    lda.w #!HUD_GOLD : sta !R_PAL
    lda !TEL_VIEW_STEP : clc : adc.w #$0010 : ora.w #!HUD_GOLD : jsr HudPutTile
    lda.w #(('/'-$20)|!HUD_SLATE) : jsr HudPutTile
    lda.w #(('8'-$20)|!HUD_WHITE) : jsr HudPutTile

    ; ------------------------------------------------------------------------
    ; ROW 17: Cyberdeck Bytecode Terminal Top Border
    ; ------------------------------------------------------------------------
    lda.w #17 : sta !R_ROW
    stz !R_COL
    lda.w #(!T_TERM_TL|!HUD_WHITE) : jsr HudPutTile
    ldy.w #30
.tt_lp:
    lda.w #(!T_TERM_H|!HUD_WHITE) : jsr HudPutTile
    dey : bne .tt_lp
    lda.w #(!T_TERM_TL|!HUD_WHITE|!FLIP_H) : jsr HudPutTile
    ; Center T-junction at col 15
    lda.w #15 : sta !R_COL
    lda.w #(!T_TERM_T|!HUD_WHITE) : jsr HudPutTile
    ; Embedded title pill on top border: " AI BYTECODE " at col 2
    lda.w #2 : sta !R_COL
    lda.w #$0040 : sta !R_PANEL_OFF
    lda.w #!HUD_GOLD : sta !R_PAL
    ldy.w #StrTermHdr : jsr HudPutStr
    ; Right header label: " SUPERFX 8-OP " at col 17
    lda.w #17 : sta !R_COL
    lda.w #!HUD_CYAN : sta !R_PAL
    ldy.w #StrTermSub : jsr HudPutStr

    ; ------------------------------------------------------------------------
    ; ROWS 18..21: All 8 Synthesized Bytecode Instructions (2 cols x 4 rows!)
    ; ------------------------------------------------------------------------
    ldy.w #$0000             ; row_i = 0..3
.bc_row_lp:
    sty !R_TMP3
    tya : clc : adc.w #18 : sta !R_ROW
    ; Left border col 0
    stz !R_COL
    lda.w #(!T_TERM_V|!HUD_WHITE) : jsr HudPutTile
    ; Fill cols 1..30 with dark recessed panel first
    ldx.w #30
.bc_fill:
    lda.w #(!T_PANEL|!HUD_WHITE)
    phx : jsr HudPutTile : plx
    dex : bne .bc_fill
    ; Right border col 31
    lda.w #(!T_TERM_V|!HUD_WHITE|!FLIP_H) : jsr HudPutTile
    ; Center divider col 15
    lda.w #15 : sta !R_COL
    lda.w #(!T_TERM_DIV|!HUD_WHITE) : jsr HudPutTile

    ; Format Left Instruction (step = row_i, cols 1..14)
    lda !R_TMP3 : sta !R_STEP_IDX
    lda.w #1 : sta !R_COL
    jsr FormatBytecodeSlot

    ; Format Right Instruction (step = row_i + 4, cols 17..30)
    lda !R_TMP3 : clc : adc.w #4 : sta !R_STEP_IDX
    lda.w #17 : sta !R_COL
    jsr FormatBytecodeSlot

    ldy !R_TMP3
    iny
    cpy.w #4
    bne .bc_row_lp

    ; ------------------------------------------------------------------------
    ; ROW 22: Cyberdeck Bytecode Terminal Bottom Border
    ; ------------------------------------------------------------------------
    lda.w #22 : sta !R_ROW
    stz !R_COL
    lda.w #(!T_TERM_TL|!HUD_WHITE|!FLIP_V) : jsr HudPutTile
    ldy.w #30
.tb_lp:
    lda.w #(!T_TERM_H|!HUD_WHITE|!FLIP_V) : jsr HudPutTile
    dey : bne .tb_lp
    lda.w #(!T_TERM_TL|!HUD_WHITE|!FLIP_HV) : jsr HudPutTile
    lda.w #15 : sta !R_COL
    lda.w #(!T_TERM_T|!HUD_WHITE|!FLIP_V) : jsr HudPutTile

    ; ------------------------------------------------------------------------
    ; ROW 23: Contextual Diff Legend OR Interactive Status Hint
    ; ------------------------------------------------------------------------
    lda.w #23 : sta !R_ROW
    stz !R_PANEL_OFF
    lda !TEL_DIFF_MODE
    beq .hint_normal
    ; Diff Legend: ●MATCH  ●MISS  ●OVER
    lda.w #3 : sta !R_COL
    lda.w #(!T_DOT|!HUD_CYAN) : jsr HudPutTile
    lda.w #!HUD_CYAN : sta !R_PAL : ldy.w #StrLegMatch : jsr HudPutStr
    lda.w #12 : sta !R_COL
    lda.w #(!T_DOT|!HUD_GREEN) : jsr HudPutTile
    lda.w #!HUD_GREEN : sta !R_PAL : ldy.w #StrLegMiss : jsr HudPutStr
    lda.w #21 : sta !R_COL
    lda.w #(!T_DOT|!HUD_RED) : jsr HudPutTile
    lda.w #!HUD_RED : sta !R_PAL : ldy.w #StrLegOver : jsr HudPutStr
    bra .row24_footer
.hint_normal:
    lda !TEL_STATE
    cmp.w #$0001 : beq .hint_coding
    lda.w #2 : sta !R_COL
    lda.w #!HUD_SLATE : sta !R_PAL
    ldy.w #StrHintIdle : jsr HudPutStr
    bra .row24_footer
.hint_coding:
    lda.w #3 : sta !R_COL
    lda.w #!HUD_GOLD : sta !R_PAL
    ldy.w #StrHintCode : jsr HudPutStr

    ; ------------------------------------------------------------------------
    ; ROWS 24..25: Multi-Color Pixel-Art SNES Button Keycap Footer
    ; ------------------------------------------------------------------------
.row24_footer:
    stz !R_PANEL_OFF
    ; Row 24: (A)CODE   (B)DRAW   (Y)ERASE  (SL)CLEAR
    lda.w #24 : sta !R_ROW
    lda.w #2 : sta !R_COL
    lda.w #(!T_BTN_A|!HUD_WHITE) : jsr HudPutTile
    lda.w #!HUD_GOLD : sta !R_PAL : ldy.w #StrKeyCode : jsr HudPutStr

    lda.w #9 : sta !R_COL
    lda.w #(!T_BTN_B|!HUD_WHITE) : jsr HudPutTile
    lda.w #!HUD_WHITE : sta !R_PAL : ldy.w #StrKeyDraw : jsr HudPutStr

    lda.w #16 : sta !R_COL
    lda.w #(!T_BTN_Y|!HUD_WHITE) : jsr HudPutTile
    lda.w #!HUD_WHITE : sta !R_PAL : ldy.w #StrKeyErase : jsr HudPutStr

    lda.w #23 : sta !R_COL
    lda.w #(!T_BTN_SL_L|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BTN_SL_R|!HUD_WHITE) : jsr HudPutTile
    lda.w #!HUD_SLATE : sta !R_PAL : ldy.w #StrKeyClr : jsr HudPutStr

    ; Row 25: (L)(R)SHAPE  (X)DIFF   (ST)REPLAY  (+)MOV
    lda.w #25 : sta !R_ROW
    lda.w #2 : sta !R_COL
    lda.w #(!T_BTN_L|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BTN_R|!HUD_WHITE) : jsr HudPutTile
    lda.w #!HUD_WHITE : sta !R_PAL : ldy.w #StrKeyShape : jsr HudPutStr

    lda.w #11 : sta !R_COL
    lda.w #(!T_BTN_X|!HUD_WHITE) : jsr HudPutTile
    lda !TEL_DIFF_MODE : bne .kx_on
    lda.w #!HUD_SLATE : bra .kx_put
.kx_on:
    lda.w #!HUD_CYAN
.kx_put:
    sta !R_PAL : ldy.w #StrKeyDiff : jsr HudPutStr

    lda.w #18 : sta !R_COL
    lda.w #(!T_BTN_ST_L|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BTN_ST_R|!HUD_WHITE) : jsr HudPutTile
    lda.w #!HUD_WHITE : sta !R_PAL : ldy.w #StrKeyReplay : jsr HudPutStr

    lda.w #27 : sta !R_COL
    lda.w #(!T_BTN_DPAD|!HUD_WHITE) : jsr HudPutTile
    lda.w #!HUD_SLATE : sta !R_PAL : ldy.w #StrKeyMov : jsr HudPutStr

    rts

; ---- Helper: Draw 14-tile Top/Bottom Beveled Metallic Canvas Bezel ----
DrawBezelTop:
    rep #$30
    lda.w #(!T_BZ_CORNER|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BZ_CEXT_H|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BZ_TRIM|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BZ_TRIM|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE) : jsr HudPutTile
    lda.w #(!T_BZ_CEXT_H|!HUD_WHITE|!FLIP_H) : jsr HudPutTile
    lda.w #(!T_BZ_CORNER|!HUD_WHITE|!FLIP_H) : jsr HudPutTile
    rts

DrawBezelBot:
    rep #$30
    lda.w #(!T_BZ_CORNER|!HUD_WHITE|!FLIP_V)  : jsr HudPutTile
    lda.w #(!T_BZ_CEXT_H|!HUD_WHITE|!FLIP_V)  : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE|!FLIP_V)  : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE|!FLIP_V)  : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE|!FLIP_V)  : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE|!FLIP_V)  : jsr HudPutTile
    lda.w #(!T_BZ_TRIM|!HUD_WHITE|!FLIP_V)  : jsr HudPutTile
    lda.w #(!T_BZ_TRIM|!HUD_WHITE|!FLIP_V)  : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE|!FLIP_V)  : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE|!FLIP_V)  : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE|!FLIP_V)  : jsr HudPutTile
    lda.w #(!T_BZ_TOP|!HUD_WHITE|!FLIP_V)  : jsr HudPutTile
    lda.w #(!T_BZ_CEXT_H|!HUD_WHITE|!FLIP_HV) : jsr HudPutTile
    lda.w #(!T_BZ_CORNER|!HUD_WHITE|!FLIP_HV) : jsr HudPutTile
    rts

; ============================================================================
; FormatBytecodeSlot: Print 14-char instruction for !R_STEP_IDX (0..7)
; Reads 4 bytes from !SRAM_PROG_BUF + step*4: [OP, X, Y, PARAM]
; Syntax-colored: ADD=Emerald, SUB=Coral, HALT=Gold, Active=Highlight!
; ============================================================================
FormatBytecodeSlot:
    rep #$30
    lda.w #$0040 : sta !R_PANEL_OFF

    ; Empty slot if step >= TEL_STEPS
    lda !R_STEP_IDX
    cmp !TEL_STEPS
    bcc .has_inst
    ; Print dim "1:---"
    lda !R_STEP_IDX : clc : adc.w #$0011 ; '1'..'8'
    ora.w #($0040|!HUD_SLATE) : jsr HudPutTile
    lda.w #!HUD_SLATE : sta !R_PAL
    ldy.w #StrEmptySlot : jsr HudPutStr
    rts

.has_inst:
    ; Check if this is the active/highlighted step (step + 1 == TEL_VIEW_STEP)
    lda !R_STEP_IDX
    inc a
    cmp !TEL_VIEW_STEP
    beq .is_active
    ; Dim steps > TEL_VIEW_STEP during replay
    lda !R_STEP_IDX
    cmp !TEL_VIEW_STEP
    bcs .is_future
    lda.w #$0000 : sta !R_TMP2 ; normal executed step
    bra .read_op
.is_active:
    lda.w #$0001 : sta !R_TMP2 ; active step!
    bra .read_op
.is_future:
    lda.w #$0002 : sta !R_TMP2 ; future replay step (slate)

.read_op:
    ; Prefix: '>' chevron if active, else step digit '1'..'8'
    lda !R_TMP2
    cmp.w #$0001 : beq .put_chev
    lda !R_STEP_IDX : clc : adc.w #$0011
    ora.w #($0040|!HUD_SLATE) : jsr HudPutTile
    lda.w #((':'-$20)|$0040|!HUD_SLATE) : jsr HudPutTile
    bra .fetch_bytes
.put_chev:
    lda !R_STEP_IDX : clc : adc.w #$0011
    ora.w #($0040|!HUD_HILITE) : jsr HudPutTile
    lda.w #(!T_CHEVRON|!HUD_HILITE) : jsr HudPutTile

.fetch_bytes:
    lda !R_STEP_IDX : asl : asl : tax
    sep #$20
    lda !SRAM_PROG_BUF+0,x : sta !TMP0 ; OP
    lda !SRAM_PROG_BUF+1,x : sta !TMP1 ; X
    lda !SRAM_PROG_BUF+2,x : sta !TMP2 ; Y
    lda !SRAM_PROG_BUF+3,x : sta !TMP3 ; PARAM
    rep #$20
    lda !TMP0 : and.w #$00FF : sta !TMP0
    lda !TMP1 : and.w #$00FF : sta !TMP1
    lda !TMP2 : and.w #$00FF : sta !TMP2
    lda !TMP3 : and.w #$00FF : sta !TMP3

    ; Clamp OP to valid mnemonic table range (0..15)
    lda !TMP0
    cmp.w #16 : bcc .op_ok
    lda.w #0
.op_ok:
    sta !TMP0

    ; Choose syntax palette from OpPalTbl (overridden by HILITE/SLATE if active/future)
    lda !R_TMP2
    cmp.w #$0001 : beq .pal_hi
    cmp.w #$0002 : beq .pal_fut
    lda !TMP0 : asl : tax
    lda OpPalTbl,x
    bra .pal_set
.pal_hi:
    lda.w #!HUD_HILITE : bra .pal_set
.pal_fut:
    lda.w #!HUD_SLATE
.pal_set:
    sta !R_PAL

    ; Print 5-char opcode mnemonic from OpNameTbl[op * 6] (null-terminated)
    lda !TMP0 : asl : sta !R_TMP0
    asl : clc : adc !R_TMP0  ; *6
    clc : adc.w #OpNameTbl
    tay
    jsr HudPutStr

    ; If OP == HALT (or op >= !OP_HALT_ID), skip coords!
    lda !TMP0
    cmp.w #!OP_HALT_ID
    bne .not_halt
    rts
.not_halt:

    ; Print " X,Y P" compactly in remaining 7 chars: " X,Y P" (hex/dec 0..F)
    ; Format: " XX,YY P" -> 1+1+1+1+1+1+1 = 7 chars if hex, or " X,Y S" (dec for 0..9, A..F for 10..15)!
    ; Even clearer: 1-space + hex/dec X (0..F), ',', Y (0..F), ' ', Param (2 chars)!
    lda.w #($0040|!HUD_SLATE) : jsr HudPutTile ; space
    lda !R_TMP2 : cmp.w #$0002 : beq .c_fut
    lda !R_TMP2 : cmp.w #$0001 : beq .c_hi
    lda.w #!HUD_WHITE : bra .c_set
.c_hi:
    lda.w #!HUD_HILITE : bra .c_set
.c_fut:
    lda.w #!HUD_SLATE
.c_set:
    sta !R_PAL
    lda !TMP1 : jsr HudPutHex1
    lda.w #((','-$20)|$0040|!HUD_SLATE) : jsr HudPutTile
    lda !TMP2 : jsr HudPutHex1
    lda.w #($0040|!HUD_SLATE) : jsr HudPutTile
    ; Param formatting in gold (2 crisp chars matching SPEC.md ISA):
    ;   RECT+/RECT- (0,1): hex(p1), hex(p2)  (e.g. A6)
    ;   CIRC+/CIRC- (2,3): 'R', hex(p1)      (e.g. R5)
    ;   HLIN/VLIN/DGR/DGL (4..7): 'L', hex(p1) (e.g. L9)
    ;   TRI+ (8): hex(p1), 'U'/'D'           (e.g. 5U)
    lda !R_TMP2 : bne .p_keep
    lda.w #!HUD_GOLD : sta !R_PAL
.p_keep:
    lda !TMP3 : lsr : lsr : lsr : lsr : and.w #$000F : sta !R_TMP0 ; p1
    lda !TMP3 : and.w #$000F : sta !R_TMP1                         ; p2
    lda !TMP0
    cmp.w #2 : bcc .fmt_rect
    cmp.w #4 : bcc .fmt_circ
    cmp.w #8 : bcc .fmt_line
    ; Op 8: TRI+ -> hex(p1) + 'U'/'D'
    lda !R_TMP0 : jsr HudPutHex1
    lda !R_TMP1 : and.w #$0001 : bne .tri_d
    lda.w #(('U'-$20)|$0040) : ora !R_PAL : jsr HudPutTile
    bra .slot_done
.tri_d:
    lda.w #(('D'-$20)|$0040) : ora !R_PAL : jsr HudPutTile
    bra .slot_done
.fmt_rect:
    lda !R_TMP0 : jsr HudPutHex1
    lda !R_TMP1 : jsr HudPutHex1
    bra .slot_done
.fmt_circ:
    lda.w #(('R'-$20)|$0040) : ora !R_PAL : jsr HudPutTile
    lda !R_TMP0 : jsr HudPutHex1
    bra .slot_done
.fmt_line:
    lda.w #(('L'-$20)|$0040) : ora !R_PAL : jsr HudPutTile
    lda !R_TMP0 : jsr HudPutHex1
.slot_done:
    rts

; ============================================================================
; VBlank DMA Routines (100% tear-free inside NTSC VBlank!)
; ============================================================================
DmaHudMap:
    sep #$20
    lda.b #$80 : sta $2115
    rep #$20
    lda.w #$7400 : sta $2116 ; BG2 tilemap VRAM $7400
    lda.w #$1801 : sta $4300
    lda.w #(!HUD_MAP&$FFFF) : sta $4302
    lda.w #2048 : sta $4305
    sep #$20
    lda.b #$7E : sta $4304
    lda.b #$01 : sta $420B
    rep #$30
    rts

DmaBg1Map:
    sep #$20
    lda.b #$80 : sta $2115
    rep #$20
    lda.w #$7000 : sta $2116 ; BG1 tilemap VRAM $7000
    lda.w #$1801 : sta $4300
    lda.w #(!BG1_MAP&$FFFF) : sta $4302
    lda.w #2048 : sta $4305
    sep #$20
    lda.b #$7E : sta $4304
    lda.b #$01 : sta $420B
    rep #$30
    rts

DmaOamShadow:
    sep #$20
    stz $2102 : stz $2103
    rep #$20
    lda.w #$0400 : sta $4300
    lda.w #!OAM_LO : sta $4302
    lda.w #544 : sta $4305
    sep #$20
    lda.b #$00 : sta $4304
    lda.b #$01 : sta $420B
    rep #$30
    rts

; DmaLeftHalf0/1: 6 cols x 384 B = 2,304 B (only 14 scanlines -> 21+ scanlines VBlank margin!)
DmaLeftHalf0:
    sep #$20 : lda.b #$80 : sta $2115
    rep #$20 : lda.w #$0100 : sta $2116
    lda.w #(!SRAM_FB_LEFT&$FFFF)
    bra DmaCanvas6Cols

DmaLeftHalf1:
    sep #$20 : lda.b #$80 : sta $2115
    rep #$20 : lda.w #$0580 : sta $2116
    lda.w #((!SRAM_FB_LEFT+$0C00)&$FFFF)
    bra DmaCanvas6Cols

DmaRightHalf0:
    sep #$20 : lda.b #$80 : sta $2115
    rep #$20 : lda.w #$0A00 : sta $2116
    lda.w #(!SRAM_FB_RIGHT&$FFFF)
    bra DmaCanvas6Cols

DmaRightHalf1:
    sep #$20 : lda.b #$80 : sta $2115
    rep #$20 : lda.w #$0E80 : sta $2116
    lda.w #((!SRAM_FB_RIGHT+$0C00)&$FFFF)
DmaCanvas6Cols:
    sta !R_TMP0
    ldy.w #6
.dc_lp:
    rep #$20
    lda.w #$1801 : sta $4300
    lda !R_TMP0  : sta $4302
    lda.w #384   : sta $4305 ; 12 tiles x 32 B
    sep #$20
    lda.b #$70   : sta $4304
    lda.b #$01   : sta $420B
    rep #$20
    lda !R_TMP0 : clc : adc.w #$0200 : sta !R_TMP0
    dey
    bne .dc_lp
    rep #$30
    rts

; Boot-only full canvas upload (called during forced blank!)
DmaLeftCanvas:
    jsr DmaLeftHalf0
    jsr DmaLeftHalf1
    rts

DmaRightCanvas:
    jsr DmaRightHalf0
    jsr DmaRightHalf1
    rts

; ============================================================================
; Static UI Strings & Opcode Mnemonic Tables (aligned with SPEC.md!)
; ============================================================================
StrTitle:      db "SFX SKETCH",0
StrCustom:     db "CUSTOM  ",0
StrStDraw:     db " DRAW ",0
StrStCode:     db " CODE ",0
StrStDone:     db " DONE ",0
StrStPlay:     db " PLAY ",0
StrSketchHdr:  db "SKETCH ",0
StrAiHdr:      db "AI CODE ",0
StrDiffOn:     db "DIFF",0
StrClean:      db "CLN ",0
StrIouLbl:     db "IOU ",0
StrTermHdr:    db " AI BYTECODE ",0
StrTermSub:    db " RESIDUAL VM ",0
StrEmptySlot:  db ":---         ",0
StrLegMatch:   db "MATCH",0
StrLegMiss:    db "MISS",0
StrLegOver:    db "OVER",0
StrHintIdle:   db "DRAW ANYTHING - PRESS A!",0
StrHintCode:   db "SUPERFX SYNTHESIZING CODE...",0
StrKeyCode:    db "CODE",0
StrKeyDraw:    db "DRAW",0
StrKeyErase:   db "ERASE",0
StrKeyClr:     db "CLR",0
StrKeyShape:   db "SHAPE",0
StrKeyDiff:    db "DIFF",0
StrKeyReplay:  db "PLAY",0
StrKeyMov:     db "MOV",0

; Placeholder ISA table (will be locked 1:1 to snes-ai-sketch/ml/SPEC.md!)
OpNameTbl:
    db "RECT+",0 ; 0
    db "RECT-",0 ; 1
    db "CIRC+",0 ; 2
    db "CIRC-",0 ; 3
    db "HLIN+",0 ; 4
    db "VLIN+",0 ; 5
    db "DGR+ ",0 ; 6
    db "DGL+ ",0 ; 7
    db "TRI+ ",0 ; 8
    db "HALT ",0 ; 9
    db "OP10 ",0 ; 10
    db "OP11 ",0 ; 11
    db "OP12 ",0 ; 12
    db "OP13 ",0 ; 13
    db "OP14 ",0 ; 14
    db "OP15 ",0 ; 15

OpPalTbl:
    dw !HUD_GREEN ; 0 RECT+
    dw !HUD_RED   ; 1 RECT-
    dw !HUD_GREEN ; 2 CIRC+
    dw !HUD_RED   ; 3 CIRC-
    dw !HUD_CYAN  ; 4 HLIN+
    dw !HUD_CYAN  ; 5 VLIN+
    dw !HUD_CYAN  ; 6 DG_R+
    dw !HUD_CYAN  ; 7 DG_L+
    dw !HUD_GREEN ; 8 TRI+
    dw !HUD_GOLD  ; 9 HALT
    dw !HUD_SLATE ; 10
    dw !HUD_SLATE ; 11
    dw !HUD_SLATE ; 12
    dw !HUD_SLATE ; 13
    dw !HUD_SLATE ; 14
    dw !HUD_SLATE ; 15
