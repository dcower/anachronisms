; ============================================================================
; SUPER FX2 // ARC SOLVER (1993 SNES + GSU-2 @ 21.47 MHz)
; ============================================================================
; Execution-Verified Mini-ARC Program Synthesizer with On-Chip Test-Time Search
;   Main CPU    : Ricoh 5A22 (65C816 @ 3.58 MHz) — Mode 1 Multi-Grid UI + Editor
;   Coprocessor : SuperFX GSU-2 @ 21.47 MHz (src/gsu_arc.asm)
;     Engine A  : 1.58-bit REPL Spatial/Relational Encoder + 3-Layer MinGRU
;                 (Bank $41: 57,600 B = 0xE100, zero bank crossings!)
;     Engine B  : 28-Op 6x6 Grid-DSL VM + Execution-Guided Best-of-12 Search
; ============================================================================

asar 1.90
lorom

incsrc "defs.inc"

; ---- SNES SuperFX LoROM Header ($00:FFB0..$00:FFFF) ----
org $00FFB0
    db "01"                  ; Maker code
    db "ARCS"                ; Game code
    db 0,0,0,0,0,0           ; Reserved
    db $00                   ; Expansion Flash size
    db $06                   ; Expansion RAM size: 64 KB ($70:0000-$70:FFFF)
    db $00, $00              ; Special version, chipset subtype

org $00FFC0
    db "SUPERFX ARC SOLVER   " ; 21-byte SNES ROM header title
    db $20                   ; Slow LoROM
    db $15                   ; SuperFX + RAM + Battery
    db $07                   ; ROM size: 128 KB (patched by build.py)
    db $00                   ; Standard RAM size (SuperFX uses $FFBD)
    db $01                   ; USA / NTSC 60 Hz
    db $33                   ; Extended header valid
    db $00                   ; Version 1.0
    dw $0000, $FFFF          ; Checksum complement & checksum (patched by build.py)

org $00FFE4
    dw EmptyIrq, EmptyIrq, EmptyIrq, NmiHandler, EmptyIrq, EmptyIrq
org $00FFF4
    dw EmptyIrq, EmptyIrq, EmptyIrq, EmptyIrq, Reset, EmptyIrq

; ============================================================================
; Bank $00: 65C816 Main Program ($00:8000..$00:FFFF)
; ============================================================================
org $008000
arch 65816

EmptyIrq:
    rti

NmiHandler:
    jmp WramNmiDest

Reset:
    sei
    clc
    xce                      ; Native 65816 mode
    rep #$38                 ; 16-bit A/X/Y, decimal off
    ldx.w #$1FFF
    txs
    lda.w #$0000
    tcd                      ; Direct Page = $0000
    sep #$20
    lda.b #$00 : pha : plb   ; Data Bank = $00

    ; Forced blank & disable interrupts/DMA
    lda.b #$80 : sta $2100
    stz $4200 : stz $420B : stz $420C
    stz $212E : stz $212F : stz $2130 : stz $2131

    ; Clear DP ($0000..$00FF)
    ldx.w #$0000
.clr_dp:
    stz $00,x
    inx : cpx.w #$0100 : bne .clr_dp

    ; Install SuperFX RON=1 WRAM NMI trampoline at $00:0108
    lda.b #$4C : sta $0108
    rep #$20
    lda.w #WramNmiDest : sta $0109
    sep #$20

    ; Copy relocatable WRAM GSU runner & NMI handler to $7E:0200
    ldx.w #$0000
.copy_wram:
    lda WramCodeSrc,x
    sta $0200,x
    inx
    cpx.w #(WramCodeEnd-WramCodeSrc)
    bne .copy_wram

    ; Configure SuperFX GSU-2 (21.47 MHz, fast mult, SNES owns ROM+RAM initially)
    lda.b #$03 : sta $303A
    lda.b #$A0 : sta $3037
    lda.b #$01 : sta $3038
    lda.b #$00 : sta $3039

    ; ---- Configure PPU Mode 1 (BG1 4bpp Circuit + BG2 4bpp Grids/Cyberdeck + OBJ) ----
    lda.b #$01 : sta $2105     ; Mode 1, 8x8 tiles
    lda.b #$02 : sta $2101     ; OBSEL: 8x8 / 16x16 sprites, VRAM $4000 words
    lda.b #$60 : sta $2107     ; BG1 tilemap at VRAM $6000 (32x32)
    lda.b #$68 : sta $2108     ; BG2 tilemap at VRAM $6800 (32x32)
    lda.b #$20 : sta $210B     ; BG1 chr=$0000, BG2 chr=$2000
    lda.b #$13 : sta $212C     ; Main screen: BG1 + BG2 + OBJ
    stz $212D

    ; Scroll init: BG1 (0, -1), BG2 (0, -1) so tile row r aligns to Y=r*8!
    stz $210D : stz $210D
    lda.b #$FF : sta $210E : sta $210E
    stz $210F : stz $210F
    lda.b #$FF : sta $2110 : sta $2110

    ; Clear all 64 KB VRAM
    lda.b #$80 : sta $2115
    rep #$20
    stz $2116
    lda.w #$1809 : sta $4300
    lda.w #ZeroWord : sta $4302
    stz $4305
    sep #$20
    lda.b #$00 : sta $4304
    lda.b #$01 : sta $420B

    ; Upload BG1 4bpp Tiles (1,024 B) -> VRAM $0000 from Bank $01
    rep #$20
    lda.w #$0000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(Bg1TilesData&$FFFF) : sta $4302
    lda.w #1024 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Upload BG2 4bpp Tiles (4,096 B) -> VRAM $2000 from Bank $01
    rep #$20
    lda.w #$2000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(Bg2TilesData&$FFFF) : sta $4302
    lda.w #4096 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Upload OBJ 4bpp Tiles (2,048 B) -> VRAM $4000 from Bank $01
    rep #$20
    lda.w #$4000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(ObjTilesData&$FFFF) : sta $4302
    lda.w #2048 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Upload 256-color CGRAM Palette (512 B) from Bank $01
    sep #$20
    stz $2121
    rep #$20
    lda.w #$2200 : sta $4300
    lda.w #(PaletteData&$FFFF) : sta $4302
    lda.w #512 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Build static BG1 circuit + grid cards, clear OAM, load Puzzle 0!
    rep #$30
    stz !TEL_PUZ_IDX
    stz !TEL_CUSTOM
    stz !TEL_SOLVE_CNT
    jsr BuildBg1Map
    jsr DmaBg1Map
    jsr OamClear
    jsr DmaOamShadow

    ; Load built-in held-out puzzle #0 from Bank $41:$D800
    jsr LoadBuiltInPuzzle

    ; Enable NMI + Auto-Joypad Read ($4200 = $81) and turn screen ON!
    sep #$20
    lda.b #$81 : sta $4200
    jsr WaitVBlank
    sep #$20
    lda.b #$0F : sta $2100
    rep #$30

    ; Immediately run On-Chip Execution-Guided Search on Puzzle #0!
    jsr DoSolveCurrent

; ============================================================================
; MAIN INTERACTIVE LOOP (Ready / Edit Grid / Step Code)
; ============================================================================
MainLoop:
    jsr WaitVBlank
    rep #$30
    inc !ANIM_TICK

    ; Update animated OAM cursor / sprites during VBlank
    jsr BuildOamSprites
    jsr DmaOamShadow

    ; Atomically grab & clear latched button presses from NMI
    lda !JOY_LATCH
    beq MainLoop
    sta !TMP7
    stz !JOY_LATCH

    ; Dispatch depending on Edit Mode vs Normal/Step Mode
    lda !TEL_STATE
    cmp.w #$0002
    bne .not_edit
    jmp .handle_edit
.not_edit:

    ; ---- NORMAL / STEP MODE CONTROLS ----
    ; (B): Enter Live User-Editable Puzzle Mode!
    lda !TMP7 : bit.w #!BTN_B : beq .chk_lr
    lda.w #$0002 : sta !TEL_STATE
    stz !EDIT_GRID : stz !EDIT_X : stz !EDIT_Y
    jsr RedrawScreen
    bra MainLoop

.chk_lr:
    ; (R) or (SELECT): Next built-in held-out puzzle (0..11) & solve!
    lda !TMP7 : bit.w #(!BTN_R|!BTN_SELECT) : beq .chk_l
    lda !TEL_PUZ_IDX : inc a
    cmp.w #!N_PUZZLES : bcc .set_puz
    lda.w #$0000
.set_puz:
    sta !TEL_PUZ_IDX
    stz !TEL_CUSTOM
    jsr LoadBuiltInPuzzle
    jsr DoSolveCurrent
    jmp MainLoop

.chk_l:
    ; (L): Previous built-in held-out puzzle (0..11) & solve!
    lda !TMP7 : bit.w #!BTN_L : beq .chk_a
    lda !TEL_PUZ_IDX : bne .dec_puz
    lda.w #!N_PUZZLES
.dec_puz:
    dec a : bra .set_puz

.chk_a:
    ; (A): Solve / Re-solve current puzzle (built-in or custom!)
    lda !TMP7 : bit.w #!BTN_A : beq .chk_st
    jsr DoSolveCurrent
    jmp MainLoop

.chk_st:
    ; (START): Next Try Seed (seed + 1) & run fresh Best-of-12 search!
    lda !TMP7 : bit.w #!BTN_START : beq .chk_x
    inc !TEL_SEED
    jsr DoSolveCurrent
    jmp MainLoop

.chk_x:
    ; (X): Step through synthesized bytecode 1 instruction at a time on TEST IN!
    lda !TMP7 : bit.w #!BTN_X : beq .done_norm
    lda !TEL_BEST_LEN : cmp.w #2 : bcc .done_norm
    lda !TEL_STATE : cmp.w #$0003 : beq .step_adv
    ; Enter Step Mode at step 1 (first op!)
    lda.w #$0003 : sta !TEL_STATE
    lda.w #$0001 : sta !TEL_STEP_IDX
    bra .run_step_vm
.step_adv:
    inc !TEL_STEP_IDX
    lda !TEL_BEST_LEN : dec a ; max_ops = best_len - 1 (exclude HALT)
    cmp !TEL_STEP_IDX : bcs .run_step_vm
    ; Wrapped past last op -> return to full READY view!
    lda.w #$0001 : sta !TEL_STATE
    stz !TEL_STEP_IDX
    lda !TEL_BEST_LEN : jsr RunVmBestPrefix
    jsr RedrawScreen
    jmp MainLoop
.run_step_vm:
    lda !TEL_STEP_IDX : jsr RunVmBestPrefix
    jsr RedrawScreen
.done_norm:
    jmp MainLoop

    ; ---- LIVE USER-EDITABLE GRID MODE (!TEL_STATE == 2) ----
.handle_edit:
    ; (A): Exit Edit Mode & immediately synthesize bytecode for custom puzzle!
    lda !TMP7 : bit.w #!BTN_A : beq .ed_b
    jsr DoSolveCurrent
    jmp MainLoop

.ed_b:
    ; (B): Exit Edit Mode back to Ready view
    lda !TMP7 : bit.w #!BTN_B : beq .ed_up
    lda.w #$0001 : sta !TEL_STATE
    jsr RedrawScreen
    jmp MainLoop

.ed_up:
    lda !TMP7 : bit.w #!BTN_UP : beq .ed_dn
    lda !EDIT_Y : bne .eu_ok : lda.w #6
.eu_ok:
    dec a : sta !EDIT_Y : jmp .ed_redraw

.ed_dn:
    lda !TMP7 : bit.w #!BTN_DOWN : beq .ed_lt
    lda !EDIT_Y : inc a : cmp.w #6 : bcc .ed_ok : lda.w #0
.ed_ok:
    sta !EDIT_Y : bra .ed_redraw

.ed_lt:
    lda !TMP7 : bit.w #!BTN_LEFT : beq .ed_rt
    lda !EDIT_X : bne .el_ok : lda.w #6
.el_ok:
    dec a : sta !EDIT_X : bra .ed_redraw

.ed_rt:
    lda !TMP7 : bit.w #!BTN_RIGHT : beq .ed_r
    lda !EDIT_X : inc a : cmp.w #6 : bcc .er_ok : lda.w #0
.er_ok:
    sta !EDIT_X : bra .ed_redraw

.ed_r:
    ; (R): Next editable grid (0..4: EX1_IN..TEST_IN)
    lda !TMP7 : bit.w #!BTN_R : beq .ed_l
    lda !EDIT_GRID : inc a : cmp.w #5 : bcc .egr_ok : lda.w #0
.egr_ok:
    sta !EDIT_GRID : bra .ed_redraw

.ed_l:
    ; (L): Previous editable grid (0..4)
    lda !TMP7 : bit.w #!BTN_L : beq .ed_paint
    lda !EDIT_GRID : bne .egl_ok : lda.w #5
.egl_ok:
    dec a : sta !EDIT_GRID : bra .ed_redraw

.ed_paint:
    ; (Y) or (X): Cycle cell color 0 -> 1 -> 2 -> 3 -> 0 directly in Cart SRAM!
    lda !TMP7 : bit.w #(!BTN_Y|!BTN_X) : beq .ed_clr
    jsr EditCycleCell
    lda.w #$0001 : sta !TEL_CUSTOM
    bra .ed_redraw

.ed_clr:
    ; (START): Clear active 6x6 grid to all 0
    lda !TMP7 : bit.w #!BTN_START : beq .ed_done
    jsr EditClearGrid
    lda.w #$0001 : sta !TEL_CUSTOM

.ed_redraw:
    jsr RedrawScreen
.ed_done:
    jmp MainLoop

; ============================================================================
; Core Subroutines: LoadBuiltInPuzzle, DoSolveCurrent, RunVmBestPrefix, Edit
; ============================================================================
LoadBuiltInPuzzle:
    rep #$30
    lda.w #$0003 : sta $700000         ; V_CMD = 3 (LOAD_PUZZLE)
    lda !TEL_PUZ_IDX : sta $700002     ; V_PUZ_IDX
    jsr RunGsuCommand
    rep #$30
    lda $7001BE                        ; PUZ_SEED_MEM (default seed_u16)
    sta !TEL_SEED
    rts

; ---- Run full Execution-Guided Best-of-12 Search LIVE on SuperFX GSU-2 ----
DoSolveCurrent:
    rep #$30
    stz !TEL_STATE           ; 0 = SEARCHING
    stz !TEL_TRIES_RUN
    stz !TEL_BEST_SCORE
    stz !TEL_BEST_EX1
    stz !TEL_BEST_EX2
    stz !TEL_BEST_TRY
    stz !TEL_BEST_LEN
    stz !TEL_SOLVED
    stz !TEL_SEARCH_VBL
    stz !TEL_STEP_IDX
    stz !CUR_TRY
    stz !CUR_EX1
    stz !CUR_EX2
    stz !CUR_PROGLEN
    stz !HIST_SHOW_LEN
    lda.w #$0001 : sta !SHOW_LIVE_TRY

    ; Zero VM_OUT_GRID (36 B) and TRY_HIST (96 B) in Cart SRAM
    ldx.w #$0000
    lda.w #$0000
.z_out:
    sta $700250,x : inx : inx : cpx.w #36 : bne .z_out
    ldx.w #$0000
.z_hist:
    sta $7002A0,x : inx : inx : cpx.w #96 : bne .z_hist

    ; Show initial "SEARCHING..." screen before starting GSU!
    jsr RedrawScreen

    ; ---- Step 1: V_CMD = 0 (ENCODE: precompute CTX0[96] & init LFSR) ----
    lda !TEL_VBLANKS : sta !PREV_VBL
    lda.w #$0000 : sta $700000         ; V_CMD = 0
    lda !TEL_SEED : sta $700004        ; V_SEED
    jsr RunGsuCommand
    rep #$30
    lda !TEL_VBLANKS : sec : sbc !PREV_VBL
    clc : adc !TEL_SEARCH_VBL : sta !TEL_SEARCH_VBL

    ; ---- Step 2: Best-of-12 Candidate Loop (try = 0..11) ----
    stz !CUR_TRY
.try_lp:
    rep #$30
    ; Run V_CMD = 1 (TRY_ONE) on SuperFX GSU-2
    lda !TEL_VBLANKS : sta !PREV_VBL
    lda.w #$0001 : sta $700000         ; V_CMD = 1
    lda !CUR_TRY : sta $700006         ; V_TRY_IDX
    jsr RunGsuCommand
    rep #$30
    lda !TEL_VBLANKS : sec : sbc !PREV_VBL
    clc : adc !TEL_SEARCH_VBL : sta !TEL_SEARCH_VBL

    ; Read outputs from Cart SRAM mailbox
    lda $70000A : sta !CUR_PROGLEN     ; V_PROG_LEN
    lda $70000C : sta !CUR_EX1         ; V_EX1_SCORE
    lda $70000E : sta !CUR_EX2         ; V_EX2_SCORE
    lda $700008 : sta !TEL_END_RNG     ; V_RNG

    ; Record into TRY_HIST[CUR_TRY] (8 B: prog[0..4], prog_len, ex1_score, ex2_score)
    lda !CUR_TRY : asl a : asl a : asl a : tax
    sep #$20
    lda $700280 : sta $7002A0,x
    lda $700281 : sta $7002A1,x
    lda $700282 : sta $7002A2,x
    lda $700283 : sta $7002A3,x
    lda $700284 : sta $7002A4,x
    lda !CUR_PROGLEN : sta $7002A5,x
    lda !CUR_EX1     : sta $7002A6,x
    lda !CUR_EX2     : sta $7002A7,x
    rep #$20

    inc !HIST_SHOW_LEN
    inc !TEL_TRIES_RUN

    ; Compute total_score = ex1_score + ex2_score; update best if STRICTLY greater (SPEC.md §5.4)!
    lda !CUR_EX1 : clc : adc !CUR_EX2 : sta !TMP5
    ; On try 0 always accept (even if score==0 so best_prog is valid!); else strict >
    lda !CUR_TRY : beq .upd_best
    lda !TEL_BEST_SCORE : cmp !TMP5 : bcs .no_upd
.upd_best:
    lda !TMP5        : sta !TEL_BEST_SCORE
    lda !CUR_EX1     : sta !TEL_BEST_EX1
    lda !CUR_EX2     : sta !TEL_BEST_EX2
    lda !CUR_TRY     : sta !TEL_BEST_TRY
    lda !CUR_PROGLEN : sta !TEL_BEST_LEN
    sep #$20
    lda $700280 : sta $700290
    lda $700281 : sta $700291
    lda $700282 : sta $700292
    lda $700283 : sta $700293
    lda $700284 : sta $700294
    rep #$20
.no_upd:

    ; Execute current candidate on PUZ_TEST_IN -> VM_OUT_GRID so viewer watches AI OUT live!
    jsr RunVmCurrentTry

    ; Update screen live after EVERY candidate try (so TRY 1 FAIL -> TRY 2 SOLVED is visible!)
    inc !ANIM_TICK
    jsr RedrawScreen

    ; Stop immediately if 72/72 EXACT PASS!
    lda !TMP5 : cmp.w #72 : bne .try_fail
    lda.w #$0001 : sta !TEL_SOLVED
    bra .search_done

.try_fail:
    ; Brief readable visual hold (6 VBlanks = 0.1s) on failed tries so viewer sees the try!
    lda.w #6 : sta !TMP6
.hold_lp:
    jsr WaitVBlank
    rep #$30
    inc !ANIM_TICK
    jsr BuildOamSprites
    jsr DmaOamShadow
    dec !TMP6 : bne .hold_lp

    inc !CUR_TRY
    lda !CUR_TRY : cmp.w #!N_TRIES : bcs .search_done
    jmp .try_lp

.search_done:
    ; Finalize: run BEST_PROG on PUZ_TEST_IN -> VM_OUT_GRID and display final result!
    lda !TEL_BEST_LEN : jsr RunVmBestPrefix
    stz !SHOW_LIVE_TRY
    lda.w #$0001 : sta !TEL_STATE      ; 1 = READY
    inc !TEL_SOLVE_CNT
    jsr RedrawScreen
    rts

; ---- Run V_CMD=2 (RUN_VM) with TRY_PROG[0..CUR_PROGLEN-1] on PUZ_TEST_IN ----
RunVmCurrentTry:
    rep #$30
    ; Copy PUZ_TEST_IN ($70:0190) -> VM_IN_GRID ($70:022C) (18 words)
    ldx.w #$0000
.cp_t1:
    lda $700190,x : sta $70022C,x
    inx : inx : cpx.w #36 : bne .cp_t1
    ; Copy TRY_PROG ($70:0280) -> VM_PROG ($70:0288) (6 B = 3 words)
    lda $700280 : sta $700288
    lda $700282 : sta $70028A
    lda $700284 : sta $70028C
    lda.w #$0002 : sta $700000         ; V_CMD = 2 (RUN_VM)
    lda !CUR_PROGLEN : sta $700010     ; V_VM_LEN
    jsr RunGsuCommand
    rep #$30
    rts

; ---- Run V_CMD=2 (RUN_VM) with BEST_PROG[0..A-1] on PUZ_TEST_IN ----
RunVmBestPrefix:
    rep #$30
    sta $700010                        ; V_VM_LEN = A
    ldx.w #$0000
.cp_t2:
    lda $700190,x : sta $70022C,x
    inx : inx : cpx.w #36 : bne .cp_t2
    lda $700290 : sta $700288
    lda $700292 : sta $70028A
    lda $700294 : sta $70028C
    lda.w #$0002 : sta $700000         ; V_CMD = 2 (RUN_VM)
    jsr RunGsuCommand
    rep #$30
    rts

; ---- Cycle cell color 0->1->2->3->0 at (EDIT_GRID, EDIT_X, EDIT_Y) ----
EditCycleCell:
    rep #$30
    lda !EDIT_GRID : asl a : tax
    lda EditGridSramPtrs,x : sta !TMP0
    ; offset = EDIT_Y * 6 + EDIT_X
    lda !EDIT_Y : asl a : sta !TMP1 : asl a : clc : adc !TMP1
    clc : adc !EDIT_X : clc : adc !TMP0
    tax
    sep #$20
    lda $700000,x
    inc a : and.b #$03
    sta $700000,x
    rep #$30
    rts

; ---- Clear active EDIT_GRID (36 B) to all 0 ----
EditClearGrid:
    rep #$30
    lda !EDIT_GRID : asl a : tax
    lda EditGridSramPtrs,x : tax
    lda.w #18 : sta !TMP0
    lda.w #$0000
.ecg_lp:
    sta $700000,x : inx : inx
    dec !TMP0 : bne .ecg_lp
    rts

; ---- Full UI Redraw + VBlank DMA ----
RedrawScreen:
    jsr BuildHudFull
    jsr BuildOamSprites
    jsr WaitVBlank
    jsr DmaBg2Map
    jsr DmaOamShadow
    rep #$30
    rts

; ============================================================================
; RunGsuCommand & WaitVBlank
; ============================================================================
RunGsuCommand:
    sep #$20
    lda.b #$A0 : sta $3037     ; CFGR: fast mult, IRQ masked
    lda.b #$01 : sta $3038     ; CLSR: 21.47 MHz
    lda.b #$01 : sta $3034     ; PBR = $01 (GSU code bank)
    lda.b #$1B : sta $303A     ; SCMR: RON=1, RAN=1
    jsr WramRunGsuDest
    rts

WaitVBlank:
    rep #$20
    stz !NMI_FLAG
.wv_lp:
    wai
    lda !NMI_FLAG
    beq .wv_lp
    rts

ZeroWord:
    dw $0000

; ============================================================================
; Include 16-Bit Mode 1 Renderer
; ============================================================================
incsrc "render_ui.asm"

; ============================================================================
; Relocatable WRAM Routines ($7E:0200 — runs safely while SuperFX RON=1!)
; ============================================================================
WramCodeSrc:
base $0200
WramNmiDest:
    php
    rep #$30
    pha
    sep #$20
    lda $4210                ; Acknowledge NMI
    rep #$20
    inc !TEL_VBLANKS
    lda.w #$0001 : sta !NMI_FLAG

    ; 60Hz Auto-Joypad Read (runs even while GSU-2 is searching -> ZERO dropped taps!)
    sep #$20
.nmi_joy:
    lda $4212 : and.b #$01 : bne .nmi_joy
    rep #$20
    lda $4218 : sta !JOY_CUR
    eor !JOY_PREV
    and !JOY_CUR
    sta !JOY_NEW
    ora !JOY_LATCH
    sta !JOY_LATCH
    lda !JOY_CUR : sta !JOY_PREV

    pla
    plp
    rti

WramRunGsuDest:
    rep #$20
    lda.w #$8000 : sta $301E   ; R15 = $8000 -> starts GSU-2!
    sep #$20
.wait_gsu:
    lda $3030                  ; SFR bit 5 ($20) = G (GSU Running)
    and.b #$20 : bne .wait_gsu
    lda.b #$03 : sta $303A     ; RON=0, RAN=0 -> return ROM+RAM to SNES!
    rts
base off
WramCodeEnd:

; ============================================================================
; Bank $01: SuperFX GSU-2 Engine A+B ($01:8000..$01:99FF) + 4bpp Art Assets
; ============================================================================
incsrc "gsu_arc.asm"

org $01A000
Bg1TilesData:
    incbin "../out/bg1_tiles.bin"    ; 1,024 B ($01:A000..$01:A3FF)
Bg2TilesData:
    incbin "../out/bg2_tiles.bin"    ; 4,096 B ($01:A400..$01:B3FF)
ObjTilesData:
    incbin "../out/obj_tiles.bin"    ; 2,048 B ($01:B400..$01:BBFF)
PaletteData:
    incbin "../out/palette.bin"      ;   512 B ($01:BC00..$01:BDFF)

; Pad code+art base to exact 64 KB ($01:FFFF); Bank $41 (arc_llm.bin) patched by build.py!
org $01FFFF
    db $00
