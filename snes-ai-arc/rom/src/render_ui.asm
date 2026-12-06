; ============================================================================
; 16-Bit Retail SNES Mode 1 Renderer (BG1 Circuit + BG2 Multi-Grid/Cyberdeck + OAM)
; ============================================================================

; ---- Write single BG2 tile at (!R_ROW, !R_COL): A = tile_id | pal_bits ----
; Preserves nothing; assumes rep #$30
PutTileAt:
    pha
    lda !R_ROW
    asl a : asl a : asl a : asl a : asl a ; row * 32
    clc : adc !R_COL
    asl a                                 ; * 2 bytes per entry
    tax
    pla
    sta !BG2_MAP_BUF,x
    rts

; ---- Write ASCII string (null-terminated in Bank $00) at (!R_ROW, !R_COL) with !R_PAL ----
; Input: X = Bank $00 pointer to string
PutStr:
    rep #$30
    stx !R_PTR
    lda !R_ROW
    asl a : asl a : asl a : asl a : asl a
    clc : adc !R_COL
    asl a
    tax                      ; X = byte offset into BG2_MAP_BUF
    ldy !R_PTR               ; Y = Bank $00 string ptr
.ps_lp:
    sep #$20
    lda $0000,y
    beq .ps_done
    sec : sbc #$20           ; ASCII 32..95 -> tile 0..63
    bne .ps_ch
    lda.b #!T_PANEL          ; space -> opaque dark panel fill ($40)!
.ps_ch:
    rep #$20
    and.w #$00FF
    ora !R_PAL
    sta !BG2_MAP_BUF,x
    inx : inx
    iny
    bra .ps_lp
.ps_done:
    rep #$30
    rts

; ---- Write ASCII string with TRANSPARENT spaces (for footer keycaps on BG1!) ----
PutStrTrans:
    rep #$30
    stx !R_PTR
    lda !R_ROW
    asl a : asl a : asl a : asl a : asl a
    clc : adc !R_COL
    asl a
    tax
    ldy !R_PTR
.pst_lp:
    sep #$20
    lda $0000,y
    beq .pst_done
    sec : sbc #$20
    rep #$20
    and.w #$00FF
    ora !R_PAL
    sta !BG2_MAP_BUF,x
    inx : inx
    iny
    bra .pst_lp
.pst_done:
    rep #$30
    rts

; ---- Write 2-digit decimal number (00..99) in A at (!R_ROW, !R_COL) with !R_PAL ----
PutDec2:
    rep #$30
    sta !R_NUM_VAL
    lda !R_ROW
    asl a : asl a : asl a : asl a : asl a
    clc : adc !R_COL
    asl a
    pha                      ; save BG2 offset
    lda !R_NUM_VAL
    ldy.w #$0000
.pd2_div:
    cmp.w #10
    bcc .pd2_out
    sec : sbc.w #10
    iny
    bra .pd2_div
.pd2_out:
    plx                      ; X = BG2 offset
    pha                      ; save ones digit
    tya                      ; tens digit
    clc : adc.w #$0010       ; '0' tile = $10
    ora !R_PAL
    sta !BG2_MAP_BUF,x
    inx : inx
    pla
    clc : adc.w #$0010
    ora !R_PAL
    sta !BG2_MAP_BUF,x
    rts

; ---- Render a 6x6 ARC Grid from Cart SRAM ($70:!R_GRID_SRC) at (!R_GRID_ROW, !R_GRID_COL) ----
DrawArcGrid:
    rep #$30
    lda !R_GRID_SRC
    sta !R_PTR               ; running SRAM offset
    lda !R_GRID_ROW
    sta !R_TMP0              ; cur_row
    lda.w #$0006
    sta !R_TMP1              ; rows_left
.dg_row:
    lda !R_TMP0
    asl a : asl a : asl a : asl a : asl a
    clc : adc !R_GRID_COL
    asl a
    tax                      ; X = BG2_MAP_BUF offset
    lda.w #$0006
    sta !R_TMP2              ; cols_left
.dg_col:
    phx
    ldx !R_PTR
    sep #$20
    lda $700000,x            ; cell value 0..3
    and.b #$03
    clc : adc.b #!T_CELL0    ; $60..$63
    rep #$20
    and.w #$00FF
    ora.w #(!PAL_CELLS|!PRI_HI)
    plx
    sta !BG2_MAP_BUF,x
    inc !R_PTR
    inx : inx
    dec !R_TMP2
    bne .dg_col
    inc !R_TMP0
    dec !R_TMP1
    bne .dg_row
    rts

; ---- Build Static BG1 Midnight-Indigo Cyber-Grid & Recessed Grid Cards ----
BuildBg1Map:
    rep #$30
    ; Fill 32x28 with subtle cyber-grid dot lattice (tiles 0..3)
    ldx.w #$0000
    lda.w #$0000
    sta !R_TMP0              ; row = 0..31
.b1_r:
    lda.w #$0000
    sta !R_TMP1              ; col = 0..31
.b1_c:
    lda !R_TMP0
    beq .b1_hdr              ; Row 0 = elevated header backing
    ; Subtle circuit pattern from (row ^ col)
    lda !R_TMP0 : eor !R_TMP1 : and.w #$0007
    beq .b1_tr2
    cmp.w #$0004 : beq .b1_tr3
    lda.w #$0001             ; calm dot lattice
    bra .b1_put
.b1_tr2:
    lda.w #$0002
    bra .b1_put
.b1_tr3:
    lda.w #$0003
    bra .b1_put
.b1_hdr:
    lda.w #$000D             ; top header dark metallic backing
.b1_put:
    sta !BG1_MAP_BUF,x
    inx : inx
    inc !R_TMP1
    lda !R_TMP1 : cmp.w #32 : bne .b1_c
    inc !R_TMP0
    lda !R_TMP0 : cmp.w #32 : bne .b1_r

    ; Subtle horizontal circuit divider on Row 9
    ldx.w #(9*64)
    lda.w #32 : sta !R_TMP0
.b1_d9:
    lda.w #$000F : sta !BG1_MAP_BUF,x
    inx : inx
    dec !R_TMP0 : bne .b1_d9

    ; Paint elevated dark card interiors behind EX1 (C2..14,R3..8), EX2 (C17..29,R3..8),
    ; TEST (C2..14,R11..16), TELEMETRY (C17..29,R11..16)
    lda.w #3  : sta !R_ROW : lda.w #2  : sta !R_COL : jsr .fill_card13
    lda.w #3  : sta !R_ROW : lda.w #17 : sta !R_COL : jsr .fill_card13
    lda.w #11 : sta !R_ROW : lda.w #2  : sta !R_COL : jsr .fill_card13
    lda.w #11 : sta !R_ROW : lda.w #17 : sta !R_COL : jsr .fill_card13
    rts

.fill_card13:
    ; Fill 13x6 card interior (tile 4) + crisp metallic edge bezels around it!
    lda.w #6 : sta !R_TMP0
    lda !R_ROW : sta !R_TMP1
.fc_r:
    lda !R_TMP1 : asl a : asl a : asl a : asl a : asl a
    clc : adc !R_COL : asl a
    tax
    ; Left bezel at col-1 (tile 7)
    lda.w #$0007 : sta !BG1_MAP_BUF-2,x
    lda.w #13 : sta !R_TMP2
.fc_c:
    lda.w #$0004 : sta !BG1_MAP_BUF,x
    inx : inx
    dec !R_TMP2 : bne .fc_c
    ; Right bezel at col+13 (tile 8)
    lda.w #$0008 : sta !BG1_MAP_BUF,x
    inc !R_TMP1
    dec !R_TMP0 : bne .fc_r
    rts

; ============================================================================
; BuildHudFull: Complete BG2 Tilemap Redraw (Top Bar, 6 Grids, Telemetry,
;               Cyberdeck Program Monitor, Multi-Try Trace & SNES Keycaps!)
; ============================================================================
BuildHudFull:
    rep #$30
    ; 1. Clear entire BG2 map (1024 words = transparent tile 0)
    ldx.w #$0000
    lda.w #$0000
.clr_bg2:
    sta !BG2_MAP_BUF,x
    inx : inx
    cpx.w #2048
    bne .clr_bg2

    ; ---- ROW 0: Sleek Top Retail Title Bar ----
    ; Fill row 0 with solid dark panel bg (Pal 1)
    ldx.w #$0000
    lda.w #(!T_PANEL|!PAL_WHITE)
.r0_bg:
    sta !BG2_MAP_BUF,x : inx : inx : cpx.w #64 : bne .r0_bg

    ; Col 0: 4-color ARC mini emblem
    lda.w #(!T_LOGO|!PAL_CYAN) : sta !BG2_MAP_BUF+0
    ; Col 1..18: "SUPERFX ARC-SOLVER"
    lda.w #0 : sta !R_ROW : lda.w #1 : sta !R_COL
    lda.w #!PAL_CYAN : sta !R_PAL : ldx.w #StrTitleA : jsr PutStr
    lda.w #9 : sta !R_COL
    lda.w #!PAL_WHITE : sta !R_PAL : ldx.w #StrTitleB : jsr PutStr

    ; Col 20..25: "#01/12" or "CUSTOM"
    lda !TEL_CUSTOM : bne .r0_cust
    lda.w #20 : sta !R_COL : lda.w #!PAL_GOLD : sta !R_PAL
    ldx.w #StrHash : jsr PutStr
    lda.w #21 : sta !R_COL : lda !TEL_PUZ_IDX : inc a : jsr PutDec2
    lda.w #23 : sta !R_COL : ldx.w #StrSlash12 : jsr PutStr
    bra .r0_badge
.r0_cust:
    lda.w #20 : sta !R_COL : lda.w #!PAL_GOLD : sta !R_PAL
    ldx.w #StrCustom : jsr PutStr

.r0_badge:
    ; Col 27..31: Status pill ("RUN..", "PASS!", "FAIL ", "EDIT!", "STEP!")
    lda.w #27 : sta !R_COL
    lda !TEL_STATE
    beq .b_run
    cmp.w #$0002 : beq .b_edit
    cmp.w #$0003 : beq .b_step
    lda !TEL_SOLVED : bne .b_pass
    lda.w #!PAL_CORAL : sta !R_PAL : ldx.w #StrFail4 : jsr PutStr : bra .row1
.b_pass:
    lda.w #!PAL_GREEN : sta !R_PAL : ldx.w #StrPass4 : jsr PutStr : bra .row1
.b_run:
    lda.w #!PAL_GOLD  : sta !R_PAL : ldx.w #StrRun4  : jsr PutStr : bra .row1
.b_edit:
    lda.w #!PAL_GOLD  : sta !R_PAL : ldx.w #StrEdit4 : jsr PutStr : bra .row1
.b_step:
    lda.w #!PAL_CYAN  : sta !R_PAL : ldx.w #StrStep4 : jsr PutStr

.row1:
    ; ---- ROW 1: 3px Beveled Metallic Separator Rail ----
    ldx.w #64
    lda.w #(!T_RAIL|!PAL_WHITE)
.r1_lp:
    sta !BG2_MAP_BUF,x : inx : inx : cpx.w #128 : bne .r1_lp

    ; ---- ROW 2: EX1 & EX2 Headers + Live Glowing PASS/FAIL Badges ----
    ; Select active displayed scores (live try during search, best score when done)
    lda !SHOW_LIVE_TRY : bne .use_live_sc
    lda !TEL_BEST_EX1 : sta !TMP0
    lda !TEL_BEST_EX2 : sta !TMP1
    bra .draw_ex_hdr
.use_live_sc:
    lda !CUR_EX1 : sta !TMP0
    lda !CUR_EX2 : sta !TMP1

.draw_ex_hdr:
    ; EX1 header at Row 2, Col 2..14: "EX1" + [PASS/FAIL] + " 36/36"
    lda.w #2 : sta !R_ROW : lda.w #2 : sta !R_COL
    lda.w #!PAL_CYAN : sta !R_PAL : ldx.w #StrEx1 : jsr PutStr
    lda.w #6 : sta !R_COL
    lda !TMP0 : cmp.w #36 : bne .ex1_fl
    lda.w #(!T_PASS|!PAL_GREEN) : jsr PutTileAt
    lda.w #!PAL_GREEN : sta !R_PAL
    bra .ex1_num
.ex1_fl:
    lda.w #(!T_FAIL|!PAL_CORAL) : jsr PutTileAt
    lda.w #!PAL_CORAL : sta !R_PAL
.ex1_num:
    lda.w #8 : sta !R_COL : lda !TMP0 : jsr PutDec2
    lda.w #10 : sta !R_COL : ldx.w #StrSlash36 : jsr PutStr

    ; EX2 header at Row 2, Col 17..29: "EX2" + [PASS/FAIL] + " 36/36"
    lda.w #2 : sta !R_ROW : lda.w #17 : sta !R_COL
    lda.w #!PAL_CYAN : sta !R_PAL : ldx.w #StrEx2 : jsr PutStr
    lda.w #21 : sta !R_COL
    lda !TMP1 : cmp.w #36 : bne .ex2_fl
    lda.w #(!T_PASS|!PAL_GREEN) : jsr PutTileAt
    lda.w #!PAL_GREEN : sta !R_PAL
    bra .ex2_num
.ex2_fl:
    lda.w #(!T_FAIL|!PAL_CORAL) : jsr PutTileAt
    lda.w #!PAL_CORAL : sta !R_PAL
.ex2_num:
    lda.w #23 : sta !R_COL : lda !TMP1 : jsr PutDec2
    lda.w #25 : sta !R_COL : ldx.w #StrSlash36 : jsr PutStr

    ; ---- ROWS 3..8: EX1 (IN -> OUT) and EX2 (IN -> OUT) 6x6 Beveled Grids! ----
    lda.w #!PUZ_EX1_IN  : sta !R_GRID_SRC : lda.w #3 : sta !R_GRID_ROW : lda.w #2  : sta !R_GRID_COL : jsr DrawArcGrid
    lda.w #!PUZ_EX1_OUT : sta !R_GRID_SRC : lda.w #3 : sta !R_GRID_ROW : lda.w #9  : sta !R_GRID_COL : jsr DrawArcGrid
    lda.w #!PUZ_EX2_IN  : sta !R_GRID_SRC : lda.w #3 : sta !R_GRID_ROW : lda.w #17 : sta !R_GRID_COL : jsr DrawArcGrid
    lda.w #!PUZ_EX2_OUT : sta !R_GRID_SRC : lda.w #3 : sta !R_GRID_ROW : lda.w #24 : sta !R_GRID_COL : jsr DrawArcGrid

    ; Glowing arrows '->' at Row 5, Col 8 and Col 23
    lda.w #5 : sta !R_ROW : lda.w #8  : sta !R_COL : lda.w #(!T_ARROW|!PAL_CYAN) : jsr PutTileAt
    lda.w #5 : sta !R_ROW : lda.w #23 : sta !R_COL : lda.w #(!T_ARROW|!PAL_CYAN) : jsr PutTileAt

    ; ---- ROW 10: TEST IN / AI OUT + SEARCH TELEMETRY HEADER ----
    lda.w #10 : sta !R_ROW
    lda.w #2  : sta !R_COL : lda.w #!PAL_WHITE : sta !R_PAL : ldx.w #StrTestIn : jsr PutStr
    lda.w #9  : sta !R_COL : lda.w #!PAL_GREEN : sta !R_PAL : ldx.w #StrAiOut  : jsr PutStr
    lda.w #17 : sta !R_COL
    lda !TEL_STATE : cmp.w #$0002 : beq .hdr_edit
    cmp.w #$0003 : beq .hdr_step
    lda.w #!PAL_GOLD : sta !R_PAL : ldx.w #StrSearchHdr : jsr PutStr : bra .mid_grids
.hdr_edit:
    lda.w #!PAL_GOLD : sta !R_PAL : ldx.w #StrEditHdr : jsr PutStr : bra .mid_grids
.hdr_step:
    lda.w #!PAL_CYAN : sta !R_PAL : ldx.w #StrStepHdr : jsr PutStr

.mid_grids:
    ; ---- ROWS 11..16 (Left): UNSEEN TEST IN -> AI OUT 6x6 Grids! ----
    lda.w #!PUZ_TEST_IN : sta !R_GRID_SRC : lda.w #11 : sta !R_GRID_ROW : lda.w #2 : sta !R_GRID_COL : jsr DrawArcGrid
    lda.w #!VM_OUT_GRID : sta !R_GRID_SRC : lda.w #11 : sta !R_GRID_ROW : lda.w #9 : sta !R_GRID_COL : jsr DrawArcGrid
    lda.w #13 : sta !R_ROW : lda.w #8 : sta !R_COL : lda.w #(!T_ARROW|!PAL_GREEN) : jsr PutTileAt

    ; ---- ROWS 11..16 (Right, Col 17..29): Live Search / Edit Telemetry Card ----
    ; Fill 13x6 dark panel interior
    lda.w #11 : sta !R_TMP0
.tc_clr_r:
    lda !R_TMP0 : asl a : asl a : asl a : asl a : asl a : clc : adc.w #17 : asl a : tax
    lda.w #13 : sta !R_TMP1
    lda.w #(!T_PANEL|!PAL_WHITE)
.tc_clr_c:
    sta !BG2_MAP_BUF,x : inx : inx : dec !R_TMP1 : bne .tc_clr_c
    inc !R_TMP0 : lda !R_TMP0 : cmp.w #17 : bne .tc_clr_r

    ; Compute displayed total score in !TMP2 (0..72)
    lda !TMP0 : clc : adc !TMP1 : sta !TMP2

    ; Row 11: "TRY 02/12 OK!" (or "GO"/"NO")
    lda.w #11 : sta !R_ROW : lda.w #17 : sta !R_COL
    lda.w #!PAL_WHITE : sta !R_PAL : ldx.w #StrTry : jsr PutStr
    lda.w #21 : sta !R_COL : lda.w #!PAL_GOLD : sta !R_PAL
    lda !SHOW_LIVE_TRY : bne .t_live_idx
    lda !TEL_TRIES_RUN : bra .t_put_idx
.t_live_idx:
    lda !CUR_TRY : inc a
.t_put_idx:
    jsr PutDec2
    lda.w #23 : sta !R_COL : lda.w #!PAL_SLATE : sta !R_PAL : ldx.w #StrSlash12 : jsr PutStr
    lda.w #27 : sta !R_COL
    lda !TMP2 : cmp.w #72 : bne .t_not72
    lda.w #!PAL_GREEN : sta !R_PAL : ldx.w #StrOk : jsr PutStr : bra .row12_bar
.t_not72:
    lda !TEL_STATE : bne .t_no
    lda.w #!PAL_GOLD : sta !R_PAL : ldx.w #StrGo : jsr PutStr : bra .row12_bar
.t_no:
    lda.w #!PAL_CORAL : sta !R_PAL : ldx.w #StrNo : jsr PutStr

.row12_bar:
    ; Row 12: 11-tile Beveled Score Gauge (Col 18..28: [L] + 9 cells + [R])
    lda.w #12 : sta !R_ROW
    lda.w #18 : sta !R_COL : lda.w #(!T_BAR_L|!PAL_WHITE) : jsr PutTileAt
    lda.w #28 : sta !R_COL : lda.w #(!T_BAR_R|!PAL_WHITE) : jsr PutTileAt
    ; Filled cells = min(9, score / 8) -> exact 9/9 at 72!
    lda !TMP2 : lsr a : lsr a : lsr a : sta !R_TMP0
    ; Palette for filled bar: green if 72, gold if >= 54, coral otherwise
    lda !TMP2 : cmp.w #72 : beq .bar_grn
    cmp.w #54 : bcs .bar_gld
    lda.w #!PAL_CORAL : sta !R_PAL : bra .bar_lp_init
.bar_grn:
    lda.w #!PAL_GREEN : sta !R_PAL : bra .bar_lp_init
.bar_gld:
    lda.w #!PAL_GOLD  : sta !R_PAL
.bar_lp_init:
    lda.w #0 : sta !R_TMP1
.bar_lp:
    lda.w #19 : clc : adc !R_TMP1 : sta !R_COL
    lda !R_TMP1 : cmp !R_TMP0 : bcs .bar_emp
    lda.w #!T_BAR_FULL : ora !R_PAL : jsr PutTileAt
    bra .bar_nx
.bar_emp:
    lda.w #(!T_BAR_EMPTY|!PAL_WHITE) : jsr PutTileAt
.bar_nx:
    inc !R_TMP1 : lda !R_TMP1 : cmp.w #9 : bne .bar_lp

    ; Row 13: "MATCH  72/72"
    lda.w #13 : sta !R_ROW : lda.w #17 : sta !R_COL
    lda.w #!PAL_SLATE : sta !R_PAL : ldx.w #StrMatch : jsr PutStr
    lda !TMP2 : cmp.w #72 : bne .sc_cl
    lda.w #!PAL_GREEN : sta !R_PAL : bra .sc_pr
.sc_cl:
    lda.w #!PAL_GOLD : sta !R_PAL
.sc_pr:
    lda.w #24 : sta !R_COL : lda !TMP2 : jsr PutDec2
    lda.w #26 : sta !R_COL : ldx.w #StrSlash72 : jsr PutStr

    ; Row 14: "BEST   72/72"
    lda.w #14 : sta !R_ROW : lda.w #17 : sta !R_COL
    lda.w #!PAL_SLATE : sta !R_PAL : ldx.w #StrBest : jsr PutStr
    lda !TEL_BEST_SCORE : cmp.w #72 : bne .bs_cl
    lda.w #!PAL_GREEN : sta !R_PAL : bra .bs_pr
.bs_cl:
    lda.w #!PAL_CYAN : sta !R_PAL
.bs_pr:
    lda.w #24 : sta !R_COL : lda !TEL_BEST_SCORE : jsr PutDec2
    lda.w #26 : sta !R_COL : ldx.w #StrSlash72 : jsr PutStr

    ; Row 15 & Row 16: Context-aware (Edit Mode vs Normal/Step!)
    lda !TEL_STATE : cmp.w #$0002 : bne .tel_norm_rows
    jmp .tel_edit_rows
.tel_norm_rows:
    ; Row 15: "OPS:03   0.3S" (real measured 21.47 MHz SuperFX elapsed time!)
    lda.w #15 : sta !R_ROW : lda.w #17 : sta !R_COL
    lda.w #!PAL_SLATE : sta !R_PAL : ldx.w #StrOps : jsr PutStr
    lda.w #21 : sta !R_COL : lda.w #!PAL_CYAN : sta !R_PAL
    lda !SHOW_LIVE_TRY : bne .ops_live
    lda !TEL_BEST_LEN : bra .ops_sub
.ops_live:
    lda !CUR_PROGLEN
.ops_sub:
    beq .ops_z : dec a
.ops_z:
    jsr PutDec2
    ; Compute tenths of second = TEL_SEARCH_VBL / 6 (60 Hz -> 10 Hz!)
    lda !TEL_SEARCH_VBL
    ldy.w #$0000
.div6_lp:
    cmp.w #6 : bcc .div6_dn
    sec : sbc.w #6 : iny : bra .div6_lp
.div6_dn:
    tya
    cmp.w #99 : bcc .t10_ok : lda.w #99
.t10_ok:
    ldx.w #$0000             ; whole seconds
.div10_lp:
    cmp.w #10 : bcc .div10_dn
    sec : sbc.w #10 : inx : bra .div10_lp
.div10_dn:
    pha                      ; tenths digit
    lda.w #25 : sta !R_COL
    txa : clc : adc.w #$0010 : ora.w #!PAL_GOLD : jsr PutTileAt
    lda.w #26 : sta !R_COL : lda.w #($0E|!PAL_GOLD) : jsr PutTileAt ; '.'
    lda.w #27 : sta !R_COL
    pla : clc : adc.w #$0010 : ora.w #!PAL_GOLD : jsr PutTileAt
    lda.w #28 : sta !R_COL : lda.w #($33|!PAL_SLATE) : jsr PutTileAt ; 'S'

    ; Row 16: Puzzle name (10 chars from Cart SRAM $70:01B4) or "CUSTOM PUZ"
    lda.w #16 : sta !R_ROW : lda.w #17 : sta !R_COL
    lda.w #(!T_DOT_CYAN|!PAL_CYAN) : jsr PutTileAt
    lda !TEL_CUSTOM : bne .r16_cust
    ; Copy 10 ASCII chars from $70:01B4 -> BG2 row 16, col 19..28
    lda.w #!PUZ_NAME : sta !R_PTR
    ldx.w #(16*64+19*2)
    lda.w #10 : sta !R_TMP0
.pnm_lp:
    phx
    ldx !R_PTR
    sep #$20
    lda $700000,x
    sec : sbc #$20
    bne .pnm_ch
    lda.b #!T_PANEL
.pnm_ch:
    rep #$20
    and.w #$00FF : ora.w #!PAL_WHITE
    plx
    sta !BG2_MAP_BUF,x
    inc !R_PTR : inx : inx
    dec !R_TMP0 : bne .pnm_lp
    bra .cyberdeck
.r16_cust:
    lda.w #19 : sta !R_COL : lda.w #!PAL_GOLD : sta !R_PAL
    ldx.w #StrCustomPuz : jsr PutStr
    bra .cyberdeck

.tel_edit_rows:
    ; Edit Mode Row 15: "GRID: EX1 IN "
    lda.w #15 : sta !R_ROW : lda.w #17 : sta !R_COL
    lda.w #!PAL_GOLD : sta !R_PAL
    lda !EDIT_GRID : asl a : tax
    lda EditGridNamePtrs,x : tax
    jsr PutStr
    ; Edit Mode Row 16: "PAINT:" + 4 color block swatches!
    lda.w #16 : sta !R_ROW : lda.w #17 : sta !R_COL
    lda.w #!PAL_WHITE : sta !R_PAL : ldx.w #StrPaint : jsr PutStr
    lda.w #24 : sta !R_COL : lda.w #(!T_CELL0+0|!PAL_CELLS) : jsr PutTileAt
    lda.w #25 : sta !R_COL : lda.w #(!T_CELL0+1|!PAL_CELLS) : jsr PutTileAt
    lda.w #26 : sta !R_COL : lda.w #(!T_CELL0+2|!PAL_CELLS) : jsr PutTileAt
    lda.w #27 : sta !R_COL : lda.w #(!T_CELL0+3|!PAL_CELLS) : jsr PutTileAt

    ; ========================================================================
    ; ROWS 17..23: Bottom Cyberdeck Live Execution-Guided Program Monitor!
    ; ========================================================================
.cyberdeck:
    ; Top border (Row 17, Cols 1..30)
    lda.w #17 : sta !R_ROW
    lda.w #1  : sta !R_COL : lda.w #(!T_CTL|!PAL_WHITE) : jsr PutTileAt
    lda.w #30 : sta !R_COL : lda.w #(!T_CTR|!PAL_WHITE) : jsr PutTileAt
    ldx.w #(17*64+4) : lda.w #28 : sta !R_TMP0
    lda.w #(!T_BTOP|!PAL_WHITE)
.cd_top:
    sta !BG2_MAP_BUF,x : inx : inx : dec !R_TMP0 : bne .cd_top

    ; Interior rows 18, 19, 20, 22: left/right rails + dark panel fill
    lda.w #18 : jsr .cd_fill_row
    lda.w #19 : jsr .cd_fill_row
    lda.w #20 : jsr .cd_fill_row
    lda.w #22 : jsr .cd_fill_row

    ; Horizontal T-Divider (Row 21, Cols 1..30)
    lda.w #21 : sta !R_ROW
    lda.w #1  : sta !R_COL : lda.w #(!T_DIV_L|!PAL_WHITE) : jsr PutTileAt
    lda.w #30 : sta !R_COL : lda.w #(!T_DIV_R|!PAL_WHITE) : jsr PutTileAt
    ldx.w #(21*64+4) : lda.w #28 : sta !R_TMP0
    lda.w #(!T_DIV_M|!PAL_WHITE)
.cd_div:
    sta !BG2_MAP_BUF,x : inx : inx : dec !R_TMP0 : bne .cd_div

    ; Bottom border (Row 23, Cols 1..30)
    lda.w #23 : sta !R_ROW
    lda.w #1  : sta !R_COL : lda.w #(!T_CBL|!PAL_WHITE) : jsr PutTileAt
    lda.w #30 : sta !R_COL : lda.w #(!T_CBR|!PAL_WHITE) : jsr PutTileAt
    ldx.w #(23*64+4) : lda.w #28 : sta !R_TMP0
    lda.w #(!T_BBOT|!PAL_WHITE)
.cd_bot:
    sta !BG2_MAP_BUF,x : inx : inx : dec !R_TMP0 : bne .cd_bot

    ; ---- Row 18: Cyberdeck Header + Live Verdict ----
    lda.w #18 : sta !R_ROW
    lda.w #2  : sta !R_COL : lda.w #(!T_SPARK|!PAL_GOLD) : jsr PutTileAt
    lda.w #4  : sta !R_COL
    lda !SHOW_LIVE_TRY : bne .cd_h_live
    lda.w #!PAL_CYAN : sta !R_PAL : ldx.w #StrSynthHdr : jsr PutStr
    bra .cd_h_verdict
.cd_h_live:
    lda.w #!PAL_GOLD : sta !R_PAL : ldx.w #StrCandHdr : jsr PutStr
.cd_h_verdict:
    lda.w #23 : sta !R_COL
    lda !TMP2 : cmp.w #72 : bne .cd_hv_no
    lda.w #!PAL_GREEN : sta !R_PAL : ldx.w #StrSolved : jsr PutStr : bra .cd_row19
.cd_hv_no:
    lda !TEL_STATE : bne .cd_hv_fl
    lda.w #!PAL_GOLD : sta !R_PAL : ldx.w #StrTesting : jsr PutStr : bra .cd_row19
.cd_hv_fl:
    lda.w #!PAL_CORAL : sta !R_PAL : ldx.w #StrPartial : jsr PutStr

.cd_row19:
    ; ---- Row 19: Live Bytecode Pipeline (e.g. "> GRAV_D > ROT90 > SWAP12") ----
    lda !SHOW_LIVE_TRY : bne .pr_live
    lda.w #!BEST_PROG : sta !R_PROG_PTR
    lda !TEL_BEST_LEN : sta !R_PROG_LEN
    bra .pr_hl
.pr_live:
    lda.w #!TRY_PROG  : sta !R_PROG_PTR
    lda !CUR_PROGLEN  : sta !R_PROG_LEN
.pr_hl:
    lda.w #$FFFF : sta !R_HL_STEP
    lda !TEL_STATE : cmp.w #$0003 : bne .pr_draw
    lda !TEL_STEP_IDX : beq .pr_draw
    dec a : sta !R_HL_STEP

.pr_draw:
    lda.w #19 : sta !R_ROW
    lda.w #2  : sta !R_COL
    lda.w #0  : sta !R_OP_IDX
    lda !R_PROG_LEN : beq .cd_row20
.pr_op_lp:
    lda !R_OP_IDX : cmp !R_PROG_LEN : bcs .cd_row20
    ; Read opcode byte from Cart SRAM
    lda !R_PROG_PTR : clc : adc !R_OP_IDX : tax
    sep #$20
    lda $700000,x
    rep #$20
    and.w #$00FF
    cmp.w #28 : bcs .cd_row20
    sta !R_TMP0              ; opcode 0..27

    ; Stop if out of columns (max col 29)
    lda !R_COL : cmp.w #25 : bcs .cd_row20

    ; Draw glowing chevron '>' before each op
    lda.w #(!T_CHEV|!PAL_SLATE) : jsr PutTileAt
    inc !R_COL

    ; Pick color: GOLD if highlighted step, GREEN if HALT, CYAN/WHITE for ops
    lda !R_OP_IDX : cmp !R_HL_STEP : beq .op_c_gld
    lda !R_TMP0 : cmp.w #27 : beq .op_c_grn
    lda !TMP2 : cmp.w #72 : beq .op_c_wht
    lda.w #!PAL_CYAN : sta !R_PAL : bra .op_put_nm
.op_c_gld:
    lda.w #!PAL_GOLD  : sta !R_PAL : bra .op_put_nm
.op_c_grn:
    lda.w #!PAL_GREEN : sta !R_PAL : bra .op_put_nm
.op_c_wht:
    lda.w #!PAL_WHITE : sta !R_PAL
.op_put_nm:
    ; Look up short 6-char opcode name (compact so 4 ops fit on 1 crisp line!)
    lda !R_TMP0 : asl a : tax
    lda OpShortPtrs,x : tax
    jsr PutStrAndAdvance

    inc !R_OP_IDX
    bra .pr_op_lp

.cd_row20:
    ; ---- Row 20: Live Multi-Try History Trace (T1:54 T2:72! ...) ----
    lda.w #20 : sta !R_ROW
    lda.w #2  : sta !R_COL
    lda !HIST_SHOW_LEN : bne .hs_has
    jmp .cd_row22
.hs_has:
    ; Show up to 4 most recent tries (start = max(0, HIST_SHOW_LEN - 4))
    sec : sbc.w #4 : bpl .hs_ok
    lda.w #0
.hs_ok:
    sta !R_TMP0              ; try_idx to print
.hs_lp:
    lda !R_TMP0 : cmp !HIST_SHOW_LEN : bcc .hs_in
    jmp .cd_row22
.hs_in:
    lda !R_COL : cmp.w #24 : bcc .hs_go
    jmp .cd_row22
.hs_go:

    ; Read ex1 + ex2 from TRY_HIST + try_idx*8 + 6..7
    lda !R_TMP0 : asl a : asl a : asl a : clc : adc.w #!TRY_HIST : tax
    sep #$20
    lda $700006,x : clc : adc $700007,x
    rep #$20
    and.w #$00FF
    sta !R_TMP1              ; score 0..72

    ; Color: GREEN if 72, CORAL if current failed try, SLATE for earlier tries
    cmp.w #72 : beq .hs_grn
    lda.w #!PAL_SLATE : sta !R_PAL : bra .hs_pr
.hs_grn:
    lda.w #!PAL_GREEN : sta !R_PAL
.hs_pr:
    ; Print "T" + 1-based try number + ":" + 2-digit score + " "
    lda.w #($34) : ora !R_PAL : jsr PutTileAt ; 'T' = $54-$20 = $34
    inc !R_COL
    lda !R_TMP0 : inc a
    cmp.w #10 : bcs .hs_2d
    clc : adc.w #$0010 : ora !R_PAL : jsr PutTileAt
    inc !R_COL
    bra .hs_col
.hs_2d:
    jsr PutDec2 : inc !R_COL : inc !R_COL
.hs_col:
    lda.w #($1A) : ora !R_PAL : jsr PutTileAt ; ':' = $3A-$20 = $1A
    inc !R_COL
    lda !R_TMP1 : jsr PutDec2
    inc !R_COL : inc !R_COL
    lda !R_TMP1 : cmp.w #72 : bne .hs_sp
    lda.w #($01) : ora.w #!PAL_GREEN : jsr PutTileAt ; '!'
    inc !R_COL
.hs_sp:
    inc !R_COL
    inc !R_TMP0
    jmp .hs_lp

.cd_row22:
    ; ---- Row 22: Contextual Status / Help Line ----
    lda.w #22 : sta !R_ROW : lda.w #2 : sta !R_COL
    lda !TEL_STATE
    beq .st_search
    cmp.w #$0002 : beq .st_edit
    cmp.w #$0003 : beq .st_step
    lda !TEL_SOLVED : bne .st_ok
    lda.w #!PAL_CORAL : sta !R_PAL : ldx.w #StrStatFail : jsr PutStr : bra .keycaps
.st_ok:
    lda.w #!PAL_GREEN : sta !R_PAL : ldx.w #StrStatOk : jsr PutStr : bra .keycaps
.st_search:
    lda.w #!PAL_GOLD  : sta !R_PAL : ldx.w #StrStatRun : jsr PutStr : bra .keycaps
.st_edit:
    lda.w #!PAL_GOLD  : sta !R_PAL : ldx.w #StrStatEdit : jsr PutStr : bra .keycaps
.st_step:
    lda.w #!PAL_CYAN  : sta !R_PAL : ldx.w #StrStatStep : jsr PutStr
    lda.w #7 : sta !R_COL : lda.w #!PAL_GOLD : sta !R_PAL
    lda !TEL_STEP_IDX : jsr PutDec2
    lda.w #9 : sta !R_COL : lda.w #!PAL_SLATE : sta !R_PAL
    lda.w #($0F|!PAL_SLATE) : jsr PutTileAt ; '/'
    lda.w #10 : sta !R_COL : lda !TEL_BEST_LEN : beq .stp_z : dec a
.stp_z:
    jsr PutDec2

    ; ========================================================================
    ; ROWS 25..26: Crisp Pixel-Art SNES Button Keycap Dock!
    ; ========================================================================
.keycaps:
    lda !TEL_STATE : cmp.w #$0002 : bne .keys_norm
    jmp .keys_edit
.keys_norm:
    ; Row 25: (A)SOLVE  (L)(R)PUZZLE  (B)EDIT
    lda.w #25 : sta !R_ROW
    lda.w #2  : sta !R_COL : lda.w #(!T_KEY_A|!PAL_WHITE) : jsr PutTileAt
    lda.w #3  : sta !R_COL : lda.w #!PAL_WHITE : sta !R_PAL : ldx.w #StrKeySolve : jsr PutStrTrans
    lda.w #10 : sta !R_COL : lda.w #(!T_KEY_L|!PAL_WHITE) : jsr PutTileAt
    lda.w #11 : sta !R_COL : lda.w #(!T_KEY_R|!PAL_WHITE) : jsr PutTileAt
    lda.w #12 : sta !R_COL : lda.w #!PAL_WHITE : sta !R_PAL : ldx.w #StrKeyPuz : jsr PutStrTrans
    lda.w #20 : sta !R_COL : lda.w #(!T_KEY_B|!PAL_WHITE) : jsr PutTileAt
    lda.w #21 : sta !R_COL : lda.w #!PAL_WHITE : sta !R_PAL : ldx.w #StrKeyEdit : jsr PutStrTrans

    ; Row 26: (X)STEP CODE    (ST)NEXT TRY
    lda.w #26 : sta !R_ROW
    lda.w #3  : sta !R_COL : lda.w #(!T_KEY_X|!PAL_WHITE) : jsr PutTileAt
    lda.w #4  : sta !R_COL : lda.w #!PAL_CYAN : sta !R_PAL : ldx.w #StrKeyStep : jsr PutStrTrans
    lda.w #16 : sta !R_COL : lda.w #(!T_KEY_ST|!PAL_WHITE) : jsr PutTileAt
    lda.w #17 : sta !R_COL : lda.w #!PAL_GOLD : sta !R_PAL : ldx.w #StrKeyNext : jsr PutStrTrans
    rts

.keys_edit:
    ; Edit Mode Row 25: (Y)PAINT  (L)(R)GRID   (B)DONE
    lda.w #25 : sta !R_ROW
    lda.w #2  : sta !R_COL : lda.w #(!T_KEY_Y|!PAL_WHITE) : jsr PutTileAt
    lda.w #3  : sta !R_COL : lda.w #!PAL_GREEN : sta !R_PAL : ldx.w #StrKeyPaint : jsr PutStrTrans
    lda.w #10 : sta !R_COL : lda.w #(!T_KEY_L|!PAL_WHITE) : jsr PutTileAt
    lda.w #11 : sta !R_COL : lda.w #(!T_KEY_R|!PAL_WHITE) : jsr PutTileAt
    lda.w #12 : sta !R_COL : lda.w #!PAL_WHITE : sta !R_PAL : ldx.w #StrKeyGrid : jsr PutStrTrans
    lda.w #20 : sta !R_COL : lda.w #(!T_KEY_B|!PAL_WHITE) : jsr PutTileAt
    lda.w #21 : sta !R_COL : lda.w #!PAL_WHITE : sta !R_PAL : ldx.w #StrKeyDone : jsr PutStrTrans

    ; Edit Mode Row 26: (A)SOLVE CUSTOM  (ST)CLEAR
    lda.w #26 : sta !R_ROW
    lda.w #2  : sta !R_COL : lda.w #(!T_KEY_A|!PAL_WHITE) : jsr PutTileAt
    lda.w #3  : sta !R_COL : lda.w #!PAL_GOLD : sta !R_PAL : ldx.w #StrKeySolveCust : jsr PutStrTrans
    lda.w #19 : sta !R_COL : lda.w #(!T_KEY_ST|!PAL_WHITE) : jsr PutTileAt
    lda.w #20 : sta !R_COL : lda.w #!PAL_CORAL : sta !R_PAL : ldx.w #StrKeyClear : jsr PutStrTrans
    rts

; ---- Helper: fill cyberdeck row A (left border, 28 dark panel tiles, right border) ----
.cd_fill_row:
    sta !R_ROW
    asl a : asl a : asl a : asl a : asl a : asl a ; row * 64
    tax
    lda.w #(!T_BLEFT|!PAL_WHITE)  : sta !BG2_MAP_BUF+2,x
    lda.w #(!T_BRIGHT|!PAL_WHITE) : sta !BG2_MAP_BUF+60,x
    inx : inx : inx : inx
    lda.w #28 : sta !R_TMP0
    lda.w #(!T_PANEL|!PAL_WHITE)
.cfr_lp:
    sta !BG2_MAP_BUF,x : inx : inx : dec !R_TMP0 : bne .cfr_lp
    rts

; ---- PutStrAndAdvance: prints string X at (!R_ROW,!R_COL) & advances !R_COL ----
PutStrAndAdvance:
    rep #$30
    stx !R_PTR
    lda !R_ROW : asl a : asl a : asl a : asl a : asl a : clc : adc !R_COL : asl a : tax
    ldy !R_PTR
.psa_lp:
    sep #$20
    lda $0000,y
    beq .psa_done
    sec : sbc #$20
    rep #$20
    and.w #$00FF : ora !R_PAL
    sta !BG2_MAP_BUF,x
    inx : inx : iny
    inc !R_COL
    lda !R_COL : cmp.w #30 : bcs .psa_done
    bra .psa_lp
.psa_done:
    rep #$30
    rts

; ============================================================================
; OAM Sprite Builder (Pulsing Edit Cursor & Animated Search Spark)
; ============================================================================
OamClear:
    rep #$30
    ldx.w #$0000
    lda.w #$E000             ; Y = 224 (offscreen!)
.oc_lo:
    sta !OAM_LO,x
    stz !OAM_LO+2,x
    inx : inx : inx : inx
    cpx.w #512
    bne .oc_lo
    ldx.w #$0000
    lda.w #$0000
.oc_hi:
    sta !OAM_HI,x
    inx : inx
    cpx.w #32
    bne .oc_hi
    rts

BuildOamSprites:
    jsr OamClear
    rep #$30
    lda !TEL_STATE
    cmp.w #$0002 : beq .oam_edit
    cmp.w #$0000 : beq .oam_search
    rts

.oam_edit:
    ; Pulsing 8x8 glowing gold Edit Cursor at active (EDIT_GRID, EDIT_X, EDIT_Y)!
    lda !EDIT_GRID : asl a : tax
    lda EditGridOriginCol,x : clc : adc !EDIT_X : asl a : asl a : asl a
    sta !R_TMP0              ; pixel X
    lda EditGridOriginRow,x : clc : adc !EDIT_Y : asl a : asl a : asl a
    sta !R_TMP1              ; pixel Y (matches BG tile row when V-scroll = -1!)
    lda !ANIM_TICK : and.w #$0010 : lsr a : lsr a : lsr a : lsr a ; tile 0 or 1
    sta !R_TMP2
    sep #$20
    lda !R_TMP0 : sta !OAM_LO+0
    lda !R_TMP1 : sta !OAM_LO+1
    lda !R_TMP2 : sta !OAM_LO+2
    lda.b #$30  : sta !OAM_LO+3 ; priority 3 (above BG2!), OBJ Pal 0 (gold/white)
    rep #$30
    rts

.oam_search:
    ; Animated cyan search spark gliding over the 3 arrows during Best-of-12 search!
    lda !ANIM_TICK : and.w #$0008 : lsr a : lsr a : lsr a : clc : adc.w #2 ; tile 2 or 3
    sta !R_TMP2
    sep #$20
    ; Spark 0 on EX1 arrow (Col 8, Row 5 -> X=64, Y=40)
    lda.b #64 : sta !OAM_LO+0 : lda.b #40 : sta !OAM_LO+1
    lda !R_TMP2 : sta !OAM_LO+2 : lda.b #$32 : sta !OAM_LO+3
    ; Spark 1 on EX2 arrow (Col 23, Row 5 -> X=184, Y=40)
    lda.b #184 : sta !OAM_LO+4 : lda.b #40 : sta !OAM_LO+5
    lda !R_TMP2 : sta !OAM_LO+6 : lda.b #$32 : sta !OAM_LO+7
    ; Spark 2 on TEST arrow (Col 8, Row 13 -> X=64, Y=104)
    lda.b #64 : sta !OAM_LO+8 : lda.b #104 : sta !OAM_LO+9
    lda !R_TMP2 : sta !OAM_LO+10 : lda.b #$34 : sta !OAM_LO+11
    rep #$30
    rts

; ============================================================================
; DMA Helpers (called during VBlank!)
; ============================================================================
DmaBg1Map:
    sep #$20
    lda.b #$80 : sta $2115
    rep #$20
    lda.w #$6000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(!BG1_MAP_BUF&$FFFF) : sta $4302
    lda.w #2048 : sta $4305
    sep #$20
    lda.b #$7E : sta $4304
    lda.b #$01 : sta $420B
    rep #$30
    rts

DmaBg2Map:
    sep #$20
    lda.b #$80 : sta $2115
    rep #$20
    lda.w #$6800 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(!BG2_MAP_BUF&$FFFF) : sta $4302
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

; ============================================================================
; UI String & Layout Tables (Bank $00)
; ============================================================================
EditGridOriginCol: dw 2, 9, 17, 24, 2
EditGridOriginRow: dw 3, 3, 3, 3, 11
EditGridSramPtrs:  dw !PUZ_EX1_IN, !PUZ_EX1_OUT, !PUZ_EX2_IN, !PUZ_EX2_OUT, !PUZ_TEST_IN
EditGridNamePtrs:  dw StrEg0, StrEg1, StrEg2, StrEg3, StrEg4

StrEg0: db "GRID: EX1 IN ",0
StrEg1: db "GRID: EX1 OUT",0
StrEg2: db "GRID: EX2 IN ",0
StrEg3: db "GRID: EX2 OUT",0
StrEg4: db "GRID: TEST IN",0

StrTitleA:       db "SUPERFX ",0
StrTitleB:       db "ARC-SOLVER",0
StrHash:         db "#",0
StrSlash12:      db "/12",0
StrSlash36:      db "/36",0
StrSlash72:      db "/72",0
StrCustom:       db "CUSTOM",0
StrCustomPuz:    db "USER PUZ  ",0
StrPass4:        db "PASS",0
StrFail4:        db "FAIL",0
StrRun4:         db "RUN.",0
StrEdit4:        db "EDIT",0
StrStep4:        db "STEP",0
StrEx1:          db "EX1",0
StrEx2:          db "EX2",0
StrTestIn:       db "TEST  ",0
StrAiOut:        db "AI OUT",0
StrSearchHdr:    db "TEST-TIME FX ",0
StrEditHdr:      db "LIVE GRID ED ",0
StrStepHdr:      db "STEP TRACE   ",0
StrTry:          db "TRY ",0
StrOk:           db "OK",0
StrGo:           db "FX",0
StrNo:           db "NO",0
StrMatch:        db "SCORE  ",0
StrBest:         db "BEST   ",0
StrOps:          db "OPS:",0
StrSd:           db "SD:",0
StrPaint:        db "COLOR: ",0
StrSynthHdr:     db "BYTECODE PROGRAM",0
StrCandHdr:      db "LIVE CANDIDATE  ",0
StrSolved:       db "SOLVED!",0
StrTesting:      db "TESTING",0
StrPartial:      db "PARTIAL",0
StrStatOk:       db "VERIFIED 72/72! A:RE-SOLVE  ",0
StrStatFail:     db "BEST PARTIAL  ST:NEXT SEED  ",0
StrStatRun:      db "SEARCHING ON 21MHZ SUPERFX..",0
StrStatEdit:     db "D-PAD MOVE  Y:PAINT  A:SOLVE",0
StrStatStep:     db "STEP   /   PRESS X FOR NEXT ",0
StrKeySolve:     db "SOLVE",0
StrKeyPuz:       db "PUZZLE",0
StrKeyEdit:      db "EDIT GRID",0
StrKeyStep:      db "STEP CODE",0
StrKeyNext:      db "NEXT TRY",0
StrKeyPaint:     db "PAINT",0
StrKeyGrid:      db "GRID",0
StrKeyDone:      db "DONE",0
StrKeySolveCust: db "SOLVE CUSTOM",0
StrKeyClear:     db "CLEAR",0

; Compact 5..6 char mnemonics so 4 ops + HALT fit cleanly on 1 cyberdeck line!
OpShortPtrs:
    dw Op00, Op01, Op02, Op03, Op04, Op05, Op06, Op07
    dw Op08, Op09, Op10, Op11, Op12, Op13, Op14, Op15
    dw Op16, Op17, Op18, Op19, Op20, Op21, Op22, Op23
    dw Op24, Op25, Op26, Op27

Op00: db "ROT90",0
Op01: db "ROT180",0
Op02: db "ROT270",0
Op03: db "FLIP_H",0
Op04: db "FLIP_V",0
Op05: db "TRANSP",0
Op06: db "GRAV_D",0
Op07: db "GRAV_U",0
Op08: db "GRAV_L",0
Op09: db "GRAV_R",0
Op10: db "SHFT_R",0
Op11: db "SHFT_D",0
Op12: db "MIR_LR",0
Op13: db "MIR_TB",0
Op14: db "FILLBB",0
Op15: db "OUTLIN",0
Op16: db "HOLLOW",0
Op17: db "TILE22",0
Op18: db "SWP12",0
Op19: db "SWP23",0
Op20: db "SWP13",0
Op21: db "C1>C2",0
Op22: db "C2>C3",0
Op23: db "C3>C1",0
Op24: db "DEL_C1",0
Op25: db "DEL_C2",0
Op26: db "INVERT",0
Op27: db "HALT",0
