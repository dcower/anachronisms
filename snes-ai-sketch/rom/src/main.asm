; ============================================================================
; SUPER FX2 // AI SKETCH CODER (1993 SNES + GSU-2 @ 21.47 MHz)
; ============================================================================
; Open-Ended Residual Error-Guided Sketch-to-Bytecode Synthesizer:
;   - Left 96x96 Canvas  : Interactive 16x16 Sketchpad (D-Pad + B draw + Y erase
;                          + SELECT clear + L/R 12 unseen OOD showcase drawings)
;   - Right 96x96 Canvas : Live AI Reconstruction + toggleable Residual Diff
;                          Overlay (X: cyan=match, emerald=missing, coral=over)
;   - SuperFX GSU-2      : Pure-integer 1.58-bit closed-loop residual neural
;                          program synthesizer + CSG primitive VM + 4bpp PLOT
;
; Controls:
;   D-Pad      : Move glowing sketchpad cursor (0..15, 0..15)
;   B (hold)   : Draw pixels on sketchpad
;   Y (hold)   : Erase pixels on sketchpad
;   SELECT     : Clear sketchpad to blank custom canvas
;   L / R      : Load prev/next built-in unseen OOD showcase shape (12 shapes)
;   A          : CODE IT! Run live closed-loop SuperFX residual synthesis
;   X          : Toggle Residual Diff Overlay (Clean vs Match/Miss/Overdrawn)
;   START      : Replay synthesized bytecode stroke-by-stroke on SuperFX!
; ============================================================================

asar 1.90
lorom

incsrc "defs.inc"

; ---- SNES SuperFX LoROM Header ($00:FFB0..$00:FFFF) ----
org $00FFB0
    db "01"                  ; Maker code
    db "SKTC"                ; Game code
    db 0,0,0,0,0,0           ; Reserved
    db $00                   ; Expansion Flash size (none)
    db $06                   ; Expansion RAM size: 64 KB ($70:0000-$70:FFFF)
    db $00, $00              ; Special version, chipset subtype

org $00FFC0
    db "SUPERFX AI SKETCH    " ; 21-byte SNES ROM header title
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
    lda.b #$00
    pha
    plb                      ; Data Bank = $00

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

    ; Copy relocatable WRAM GSU runner & NMI handler to $0200
    ldx.w #$0000
.copy_wram:
    lda WramCodeSrc,x
    sta $0200,x
    inx
    cpx.w #(WramCodeEnd-WramCodeSrc)
    bne .copy_wram

    ; Ensure GSU is stopped and SNES owns ROM+RAM (SCMR=$01)
    lda.b #$01 : sta $303A
    lda.b #$A0 : sta $3037     ; CFGR: IRQ mask=1, MS0=1 (fast multiplier!)
    lda.b #$10 : sta $3038     ; SCBR: default = $10 ($70:4000)
    lda.b #$01 : sta $3039     ; CLSR: 21.47 MHz high-speed mode!

    ; ---- Configure PPU Mode 1 (BG1 Dual Canvases + BG2 16-Bit HUD + OBJ Cursor) ----
    lda.b #$01 : sta $2105     ; Mode 1, 8x8 tiles
    lda.b #$03 : sta $2101     ; OBSEL: 8x8/16x16 sprites, VRAM base $6000 words!
    lda.b #$70 : sta $2107     ; BG1 tilemap at VRAM $7000 (32x32)
    lda.b #$74 : sta $2108     ; BG2 tilemap at VRAM $7400 (32x32)
    lda.b #$40 : sta $210B     ; BG1 chr=$0000, BG2 chr=$4000
    lda.b #$13 : sta $212C     ; Main screen: BG1 + BG2 + OBJ enabled!
    stz $212D

    ; Scroll init: BG1 (0, -1), BG2 (0, -1) so tile row r aligns to screen Y=r*8!
    stz $210D : stz $210D
    lda.b #$FF : sta $210E : sta $210E
    stz $210F : stz $210F
    lda.b #$FF : sta $2110 : sta $2110

    ; Clear all 64 KB of VRAM ($0000..$7FFF words)
    lda.b #$80 : sta $2115
    rep #$20
    stz $2116
    lda.w #$1809 : sta $4300
    lda.w #ZeroWord : sta $4302
    stz $4305                ; 65536 bytes
    sep #$20
    lda.b #$00 : sta $4304
    lda.b #$01 : sta $420B

    ; Upload BG2 4bpp HUD Font & Chrome (8,192 B) -> VRAM $4000 from Bank $01
    rep #$20
    lda.w #$4000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(HudTilesData&$FFFF) : sta $4302
    lda.w #8192 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Upload OBJ 4bpp Cursor & Spark Sprites (512 B) -> VRAM $6000 from Bank $01
    rep #$20
    lda.w #$6000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(ObjTilesData&$FFFF) : sta $4302
    lda.w #512 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Upload Full 256-Color Mode 1 CGRAM Palette (512 B) from Bank $01
    sep #$20
    stz $2121
    rep #$20
    lda.w #$2200 : sta $4300
    lda.w #(PalettesData&$FFFF) : sta $4302
    lda.w #512 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Clear Cart SRAM work buffers ($70:0000..$70:0DFF)
    rep #$30
    ldx.w #$0000
    lda.w #$0000
.clr_sram:
    sta $700000,x
    inx : inx
    cpx.w #$0E00
    bne .clr_sram

    ; Initialize cursor at center (8, 8) and Preset 0 (HEART)
    lda.w #8 : sta !TEL_CUR_X : sta !TEL_CUR_Y
    stz !TEL_PRESET
    stz !TEL_STATE
    stz !TEL_DIFF_MODE
    stz !TEL_STEPS
    stz !TEL_VIEW_STEP
    stz !TEL_IOU_PCT
    stz !TEL_CUSTOM
    stz !TEL_RUNS

    ; Build BG1 dual-canvas tilemap & upload during forced blank
    jsr InitBg1Map
    jsr DmaBg1Map

    ; Load Preset 0 onto Left Sketchpad & plot both canvases during forced blank!
    lda.w #$0000
    jsr LoadPresetAndPlot

    ; Build initial HUD + OAM and upload during forced blank
    jsr BuildOamFrame
    jsr BuildHudFull
    jsr DmaHudMap
    jsr DmaOamShadow
    jsr DmaLeftCanvas
    jsr DmaRightCanvas

    ; Enable NMI + Auto-Joypad Read ($4200 = $81) and turn screen ON!
    sep #$20
    lda.b #$81 : sta $4200
    jsr WaitVBlank
    sep #$20
    lda.b #$0F : sta $2100
    rep #$30

    ; Boot immediately into coding Preset 0 so viewer sees live AI synthesis right away!
    jsr RunAiSynthesis

; ============================================================================
; MAIN INTERACTIVE LOOP (60 Hz VBlank synced)
; ============================================================================
MainLoop:
    jsr WaitVBlank
    rep #$30

    ; 1. Ultra-safe VBlank DMA updates (<= 2.8 KB/VBlank = 17 scanlines -> ZERO clipping on bsnes!)
    jsr DmaOamShadow

    lda !DIRTY_LEFT
    beq .chk_dma_r
    cmp.w #$0002 : beq .dl_h0
    stz !DIRTY_LEFT
    jsr DmaLeftHalf1
    bra .dma_done
.dl_h0:
    lda.w #$0001 : sta !DIRTY_LEFT
    jsr DmaLeftHalf0
    bra .dma_done
.chk_dma_r:
    lda !DIRTY_RIGHT
    beq .chk_dma_hud
    cmp.w #$0002 : beq .dr_h0
    stz !DIRTY_RIGHT
    jsr DmaRightHalf1
    bra .dma_done
.dr_h0:
    lda.w #$0001 : sta !DIRTY_RIGHT
    jsr DmaRightHalf0
    bra .dma_done
.chk_dma_hud:
    lda !DIRTY_HUD
    beq .dma_done
    stz !DIRTY_HUD
    jsr DmaHudMap
.dma_done:

    ; 2. Atomically consume NMI-latched button edges so ZERO taps are ever dropped!
    sei
    lda !JOY_LATCH
    sta !JOY_NEW
    stz !JOY_LATCH
    cli

    ; 3. Check A ($0080): "CODE IT!" — Run live closed-loop SuperFX synthesis!
    lda !JOY_NEW
    bit.w #!BTN_A
    beq .chk_lr
    jsr RunAiSynthesis
    jmp MainLoop

    ; 4. Check R ($0010) / L ($0020): Switch between 12 built-in OOD showcase shapes
.chk_lr:
    lda !JOY_NEW
    bit.w #!BTN_R
    beq .chk_l
    lda !TEL_PRESET
    inc a
    cmp.w #12 : bcc .do_preset
    lda.w #$0000
    bra .do_preset
.chk_l:
    lda !JOY_NEW
    bit.w #!BTN_L
    beq .chk_sel
    lda !TEL_PRESET
    bne .dec_p
    lda.w #12
.dec_p:
    dec a
.do_preset:
    sta !TEL_PRESET
    jsr LoadPresetAndPlot
    lda.w #$0002 : sta !DIRTY_LEFT : sta !DIRTY_RIGHT
    lda.w #$0001 : sta !DIRTY_HUD
    jsr BuildHudFull
    jsr BuildOamFrame
    jmp MainLoop

    ; 5. Check SELECT ($2000): Clear Sketchpad to blank custom canvas!
.chk_sel:
    lda !JOY_NEW
    bit.w #!BTN_SELECT
    beq .chk_x
    jsr ClearCustomCanvas
    lda.w #$0002 : sta !DIRTY_LEFT : sta !DIRTY_RIGHT
    lda.w #$0001 : sta !DIRTY_HUD
    jsr BuildHudFull
    jsr BuildOamFrame
    jmp MainLoop

    ; 6. Check X ($0040): Toggle Residual Diff Overlay (Clean vs Match/Miss/Over)!
.chk_x:
    lda !JOY_NEW
    bit.w #!BTN_X
    beq .chk_start
    lda !TEL_DIFF_MODE
    eor.w #$0001
    sta !TEL_DIFF_MODE
    jsr PlotRightCanvasNow
    lda.w #$0002 : sta !DIRTY_RIGHT
    lda.w #$0001 : sta !DIRTY_HUD
    jsr BuildHudFull
    jsr BuildOamFrame
    jmp MainLoop

    ; 7. Check START ($1000): Stroke-by-stroke Bytecode Replay on SuperFX!
.chk_start:
    lda !JOY_NEW
    bit.w #!BTN_START
    beq .chk_replay_tick
    lda !TEL_STEPS
    beq .chk_replay_tick
    lda.w #$0003 : sta !TEL_STATE  ; 3 = REPLAY
    stz !TEL_VIEW_STEP
    lda.w #1 : sta !REPLAY_TMR     ; trigger step 1 immediately next frame!
    jsr BuildHudFull
    lda.w #$0001 : sta !DIRTY_HUD
    jmp .handle_sketchpad

    ; 8. Active Replay Cadence (advances 1 stroke every 12 frames!)
.chk_replay_tick:
    lda !TEL_STATE
    cmp.w #$0003
    bne .handle_sketchpad
    dec !REPLAY_TMR
    bne .handle_sketchpad
    lda.w #12 : sta !REPLAY_TMR
    inc !TEL_VIEW_STEP
    ; Execute PROG_BUF[0..TEL_VIEW_STEP-1] natively on SuperFX GSU-2!
    lda.w #$0002 : sta !SRAM_CMD        ; CMD 2 = REPLAY_UPTO
    lda !TEL_VIEW_STEP : sta !SRAM_ARG0
    jsr RunGsuCompute
    jsr SyncMetricsFromSram
    jsr PlotRightCanvasNow
    lda !TEL_VIEW_STEP
    cmp !TEL_STEPS
    bcc .rep_more
    lda.w #$0002 : sta !TEL_STATE       ; Replay complete -> DONE!
.rep_more:
    jsr BuildHudFull
    lda.w #$0002 : sta !DIRTY_RIGHT
    lda.w #$0001 : sta !DIRTY_HUD

    ; 9. Interactive 16x16 Sketchpad Controls (D-Pad move + B draw + Y erase!)
.handle_sketchpad:
    rep #$30
    stz !TMP5                ; 1 if cursor or pixel changed this frame

    ; Move cursor on D-pad edge OR smooth 7-frame auto-repeat while held
    lda !JOY_NEW
    and.w #!BTN_DPAD
    bne .dpad_move_fresh
    lda !JOY_CUR
    and.w #!BTN_DPAD
    beq .dpad_reset
    dec !DPAD_REP_TMR
    bne .chk_paint
    lda.w #6 : sta !DPAD_REP_TMR
    lda !JOY_CUR
    bra .dpad_apply
.dpad_reset:
    stz !DPAD_REP_TMR
    bra .chk_paint
.dpad_move_fresh:
    lda.w #14 : sta !DPAD_REP_TMR
    lda !JOY_NEW
.dpad_apply:
    sta !TMP0
    bit.w #!BTN_LEFT : beq .dm_r
    lda !TEL_CUR_X : beq .dm_r
    dec !TEL_CUR_X : inc !TMP5
.dm_r:
    lda !TMP0 : bit.w #!BTN_RIGHT : beq .dm_u
    lda !TEL_CUR_X : cmp.w #15 : bcs .dm_u
    inc !TEL_CUR_X : inc !TMP5
.dm_u:
    lda !TMP0 : bit.w #!BTN_UP : beq .dm_d
    lda !TEL_CUR_Y : beq .dm_d
    dec !TEL_CUR_Y : inc !TMP5
.dm_d:
    lda !TMP0 : bit.w #!BTN_DOWN : beq .chk_paint
    lda !TEL_CUR_Y : cmp.w #15 : bcs .chk_paint
    inc !TEL_CUR_Y : inc !TMP5

    ; Continuous B (draw=1) or Y (erase=0) at (TEL_CUR_X, TEL_CUR_Y)
.chk_paint:
    lda !JOY_CUR
    bit.w #!BTN_B
    bne .paint_on
    bit.w #!BTN_Y
    bne .paint_off
    bra .paint_done

.paint_on:
    lda.w #$0001
    bra .do_paint
.paint_off:
    lda.w #$0000
.do_paint:
    sta !TMP1                ; desired pixel value (0 or 1)
    ; idx = cur_y * 16 + cur_x
    lda !TEL_CUR_Y
    asl : asl : asl : asl
    clc : adc !TEL_CUR_X
    tax
    sep #$20
    lda !SRAM_TARGET,x
    cmp !TMP1
    beq .paint_unchanged
    lda !TMP1
    sta !SRAM_TARGET,x
    rep #$20
    lda.w #$0001
    sta !TEL_CUSTOM
    lda.w #$0002
    sta !DIRTY_LEFT
    inc !TMP5
    ; If we were in DONE/REPLAY state, transition cleanly to EDIT/DRAW
    stz !TEL_STATE
    jsr PlotLeftCanvasNow
    bra .paint_done
.paint_unchanged:
    rep #$20

.paint_done:
    lda !TMP5
    beq .oam_only
    jsr BuildHudFull
    lda.w #$0001 : sta !DIRTY_HUD
.oam_only:
    jsr BuildOamFrame
    jmp MainLoop

; ============================================================================
; High-Level Actions: LoadPreset, ClearCustomCanvas, RunAiSynthesis
; ============================================================================

; LoadPresetAndPlot: A = preset_id (0..11)
LoadPresetAndPlot:
    rep #$30
    sta !TEL_PRESET
    stz !TEL_CUSTOM
    stz !TEL_STATE
    stz !TEL_STEPS
    stz !TEL_VIEW_STEP
    stz !TEL_IOU_PCT
    stz !TEL_INTER
    stz !TEL_UNION

    ; GSU CMD 4 = LOAD_PRESET(preset_id) -> unpacks 16x16 bitmap to SRAM_TARGET + name!
    lda.w #$0004 : sta !SRAM_CMD
    lda !TEL_PRESET : sta !SRAM_ARG0
    jsr RunGsuCompute

    ; Clear SRAM_RENDERED (256 B) & SRAM_PROG_BUF (32 B)
    ldx.w #$0000
    lda.w #$0000
.lp_clr_r:
    sta !SRAM_RENDERED,x
    inx : inx
    cpx.w #256
    bne .lp_clr_r
    ldx.w #$0000
.lp_clr_p:
    sta !SRAM_PROG_BUF,x
    inx : inx
    cpx.w #32
    bne .lp_clr_p

    jsr PlotLeftCanvasNow
    jsr PlotRightCanvasNow
    rts

ClearCustomCanvas:
    rep #$30
    lda.w #$0001 : sta !TEL_CUSTOM
    stz !TEL_STATE
    stz !TEL_STEPS
    stz !TEL_VIEW_STEP
    stz !TEL_IOU_PCT
    stz !TEL_INTER
    stz !TEL_UNION
    ldx.w #$0000
    lda.w #$0000
.cc_lp:
    sta !SRAM_TARGET,x
    sta !SRAM_RENDERED,x
    inx : inx
    cpx.w #256
    bne .cc_lp
    ldx.w #$0000
.cc_p:
    sta !SRAM_PROG_BUF,x
    inx : inx
    cpx.w #32
    bne .cc_p
    jsr PlotLeftCanvasNow
    jsr PlotRightCanvasNow
    rts

; RunAiSynthesis: Closed-loop step-by-step SuperFX residual program synthesis!
RunAiSynthesis:
    rep #$30
    lda.w #$0001 : sta !TEL_STATE ; 1 = AI_CODING
    stz !TEL_STEPS
    stz !TEL_VIEW_STEP
    stz !TEL_IOU_PCT
    stz !TEL_INTER
    stz !TEL_UNION

    ; Snapshot VBlanks for hardware speed telemetry
    lda !TEL_VBLANKS : sta !PREV_VBL

    ; CMD 0 = SKETCH_INIT (clears RENDERED, computes initial union, resets step=0)
    lda.w #$0000 : sta !SRAM_CMD
    jsr RunGsuCompute
    jsr SyncMetricsFromSram
    jsr PlotRightCanvasNow
    jsr BuildHudFull
    jsr BuildOamFrame
    jsr FlushRightAndHud

    ; If blank target (V_DONE == 1 right after INIT), finish immediately!
    rep #$30
    lda !SRAM_DONE
    bne .synth_done

    ; Closed-loop Step 0..7: each step runs on 21.47 MHz SuperFX & streams live!
.synth_lp:
    rep #$30
    lda.w #$0001 : sta !SRAM_CMD  ; CMD 1 = SKETCH_STEP (1 residual-guided step!)
    jsr RunGsuCompute
    jsr SyncMetricsFromSram

    lda !SRAM_PROG_LEN : sta !TEL_STEPS : sta !TEL_VIEW_STEP

    ; Flash Residual Diff Overlay while intermediate steps close in (clean on final step unless X=ON!)
    lda !SRAM_DONE
    bne .plot_final
    lda.w #$0002             ; Right canvas in Residual Diff Overlay during live steps!
    jsr PlotRightCanvasMode
    bra .stream_vbl
.plot_final:
    jsr PlotRightCanvasNow
.stream_vbl:
    jsr BuildHudFull
    jsr BuildOamFrame
    jsr FlushRightAndHud

    rep #$30
    lda !SRAM_DONE
    beq .synth_lp

.synth_done:
    ; Record exact VBlanks taken & transition to DONE!
    lda !TEL_VBLANKS
    sec : sbc !PREV_VBL
    sta !TEL_AI_VBL
    inc !TEL_RUNS
    lda.w #$0002 : sta !TEL_STATE ; 2 = AI_DONE

    ; Final clean HUD + Right canvas settle
    jsr PlotRightCanvasNow
    jsr BuildHudFull
    jsr BuildOamFrame
    jsr FlushRightAndHud
    rts

; FlushRightAndHud: 3 ultra-safe VBlanks (<= 2.8 KB/VBlank = 17 scanlines!)
FlushRightAndHud:
    jsr WaitVBlank
    jsr DmaOamShadow
    jsr DmaRightHalf0
    jsr WaitVBlank
    jsr DmaOamShadow
    jsr DmaRightHalf1
    jsr WaitVBlank
    jsr DmaOamShadow
    jsr DmaHudMap
    rts

SyncMetricsFromSram:
    rep #$30
    lda !SRAM_INTER   : sta !TEL_INTER
    lda !SRAM_UNION   : sta !TEL_UNION
    lda !SRAM_IOU_PCT : sta !TEL_IOU_PCT

    ; Mirror PROG_BUF(32B)->$7E:0700, TARGET(256B)->$7E:0720, RENDERED(256B)->$7E:0820,
    ; H(128B)->$7E:0920, LOGITS_OP(16B)->$7E:09A0 so bsnes WRAM dumps audit 100% bit-exact!
    ldx.w #$0000
.sm_prog:
    lda !SRAM_PROG_BUF,x : sta $7E0700,x
    inx : inx : cpx.w #32 : bne .sm_prog
    ldx.w #$0000
.sm_tr:
    lda !SRAM_TARGET,x   : sta $7E0720,x
    lda !SRAM_RENDERED,x : sta $7E0820,x
    inx : inx : cpx.w #256 : bne .sm_tr
    ldx.w #$0000
.sm_hl:
    lda $700980,x : sta $7E0920,x
    inx : inx : cpx.w #128 : bne .sm_hl
    ldx.w #$0000
.sm_lop:
    lda $700C80,x : sta $7E09A0,x
    inx : inx : cpx.w #16 : bne .sm_lop
    rts

; ============================================================================
; SuperFX GSU-2 Dispatchers (Compute & Hardware 4bpp Canvas PLOT)
; ============================================================================
RunGsuCompute:
    sep #$20
    lda.b #$A0 : sta $3037     ; CFGR: fast mult, IRQ masked
    lda.b #$10 : sta $3038     ; SCBR default ($70:4000)
    lda.b #$01 : sta $3039     ; CLSR: 21.47 MHz
    lda.b #$01 : sta $3034     ; PBR = $01 (GSU code bank)
    lda.b #$19 : sta $303A     ; SCMR: RON=1, RAN=1, HT=00 (128px), MD=01 (4bpp)
    jsr WramRunGsuDest
    rep #$30
    rts

PlotLeftCanvasNow:
    rep #$30
    lda.w #$0003 : sta !SRAM_CMD
    lda.w #$0000 : sta !SRAM_ARG0 ; 0 = Left Sketchpad
    sep #$20
    lda.b #$A0 : sta $3037
    lda.b #$10 : sta $3038        ; SCBR = $10 ($70:4000)
    lda.b #$01 : sta $3039        ; CLSR = 21.47 MHz
    lda.b #$01 : sta $3034
    lda.b #$19 : sta $303A
    jsr WramRunGsuDest
    rep #$30
    rts

PlotRightCanvasNow:
    rep #$30
    lda !TEL_DIFF_MODE
    beq .prc_clean
    lda.w #$0002                  ; 2 = Right Diff Overlay
    bra PlotRightCanvasMode
.prc_clean:
    lda.w #$0001                  ; 1 = Right Clean AI Reconstruction
PlotRightCanvasMode:
    rep #$30
    sta !SRAM_ARG0
    lda.w #$0003 : sta !SRAM_CMD
    sep #$20
    lda.b #$A0 : sta $3037
    lda.b #$18 : sta $3038        ; SCBR = $18 ($70:6000)
    lda.b #$01 : sta $3039        ; CLSR = 21.47 MHz
    lda.b #$01 : sta $3034
    lda.b #$19 : sta $303A
    jsr WramRunGsuDest
    rep #$30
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
; Include Mode 1 HUD, Bezel & OAM Renderer
; ============================================================================
incsrc "render_hud.asm"

; ============================================================================
; Relocatable WRAM Routines (copied to $7E:0200 — runs safely while RON=1!)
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

    ; 60Hz Auto-Joypad Read (runs even while SuperFX RON=1 -> ZERO dropped taps!)
    sep #$20
.nmi_joy:
    lda $4212 : and.b #$01 : bne .nmi_joy
    rep #$20
    lda $4218 : sta !JOY_CUR
    eor !JOY_PREV
    and !JOY_CUR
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
    lda $3030                ; SFR bit 5 ($20) = G (GSU Running)
    and.b #$20 : bne .wait_gsu
    lda.b #$01 : sta $303A     ; RON=0, RAN=0 -> return ROM+RAM to SNES!
    rts
base off
WramCodeEnd:

; ============================================================================
; Bank $01: SuperFX GSU-2 Engine ($01:8000..$01:AFFF) + 4bpp Mode 1 Art Assets
; ============================================================================
incsrc "gsu_sketch.asm"

org $01B000
HudTilesData:
    incbin "../out/hud_tiles.bin"    ; 8,192 B ($01:B000..$01:CFFF)
ObjTilesData:
    incbin "../out/obj_tiles.bin"    ;   512 B ($01:D000..$01:D1FF)
PalettesData:
    incbin "../out/palettes.bin"     ;   512 B ($01:D200..$01:D3FF)

; Pad code+art base to exact 64 KB ($01:FFFF); Bank $41 (sketch_llm.bin) patched by build.py!
org $01FFFF
    db $00
