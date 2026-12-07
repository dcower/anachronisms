; ============================================================================
; SUPER FX2 // AI GAME MIXER (1993 SNES + GSU-2 @ 21.47 MHz)
; ============================================================================
; Main CPU: Ricoh 5A22 (65C816 @ 3.58 MHz) — 60 FPS Mode 1 + OAM Game Engine
; Coprocessor: SuperFX GSU-2 @ 21.47 MHz (src/gsu_mixer.asm)
;   Engine A: 3-layer 1.58-bit MinGRU LLM (1,008 combos: A + B + C + TWIST)
;             + Live AI Art Forge (rasterizes 4 x 16x16 4bpp SNES OAM sprites
;               into Cart SRAM $70:0600..$70:07FF & streams to OBJ VRAM!)
;   Engine B: 65C816 Bytecode Compiler & 60 FPS Multi-Mechanic Runtime
;
; Controls:
;   D-Pad + B/Y : Play the invented mashup (move/flap/shoot/hop/shield)
;   X           : Pause & open beveled Code + Fused Art Inspector
;   SELECT      : Open/toggle 4-Slot Game Mixer Bar
;                   L/R (or Left/Right) : Pick slot (GAME A / B / C / TWIST)
;                   Up/Down             : Cycle slot option (live [OOD] badge!)
;                   Y                   : Next curated [OOD] showcase mashup
;                   A                   : MIX & PLAY! (live Art Forge + Code)
;   START       : Restart current mashup from frame 0
;   A (in-game) : Re-mix current combo with seed + 1
; ============================================================================

asar 1.90
lorom

incsrc "defs.inc"

; ---- SNES SuperFX LoROM Header ($00:FFB0..$00:FFFF) ----
org $00FFB0
    db "01"
    db "GMIX"
    db 0,0,0,0,0,0
    db $00                   ; Expansion Flash size (none)
    db $06                   ; Expansion RAM size: 64 KB ($70:0000-$70:FFFF)
    db $00, $00

org $00FFC0
    db "SUPERFX AI GAME MIXER" ; 21-byte SNES ROM header title
    db $20                   ; Slow LoROM
    db $15                   ; SuperFX + RAM + Battery
    db $07                   ; ROM size: 128 KB (patched by build.py)
    db $00
    db $01                   ; USA / NTSC 60 Hz
    db $33                   ; Extended header valid
    db $00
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
    stz $00,x : inx : cpx.w #$0100 : bne .clr_dp

    ; Install SuperFX RON=1 WRAM NMI trampoline at $00:0108
    lda.b #$4C : sta $0108
    rep #$20
    lda.w #WramNmiDest : sta $0109
    sep #$20

    ; Copy relocatable WRAM GSU runner & NMI handler to $0200
    ldx.w #$0000
.copy_wram:
    lda WramCodeSrc,x : sta $0200,x
    inx : cpx.w #(WramCodeEnd-WramCodeSrc) : bne .copy_wram

    ; Ensure GSU is stopped and SNES owns ROM+RAM (SCMR=$03)
    lda.b #$03 : sta $303A
    lda.b #$A0 : sta $3037   ; CFGR: IRQ mask=1, fast mult MS0=1
    lda.b #$01 : sta $3038   ; CLSR: 21.47 MHz
    lda.b #$00 : sta $3039

    ; ---- Configure PPU Mode 1 (BG1 4bpp Arena + BG2 4bpp HUD + OBJ 4bpp Sprites) ----
    lda.b #$01 : sta $2105   ; Mode 1, 8x8 tiles
    lda.b #$02 : sta $2101   ; OBSEL: 8x8 / 16x16 sprites, VRAM base $4000 words!
    lda.b #$60 : sta $2107   ; BG1 tilemap at VRAM $6000 (32x32)
    lda.b #$68 : sta $2108   ; BG2 tilemap at VRAM $6800 (32x32)
    lda.b #$20 : sta $210B   ; BG1 chr=$0000, BG2 chr=$2000
    lda.b #$13 : sta $212C   ; Main screen: BG1 + BG2 + OBJ enabled!
    stz $212D

    ; Scroll init: (0, -1) so tile row r aligns to Y=r*8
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

    ; Upload BG1 4bpp Arena Tiles (4,096 B) -> VRAM $0000
    rep #$20
    lda.w #$0000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(BgTilesData&$FFFF) : sta $4302
    lda.w #4096 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Upload BG2 4bpp HUD Tiles (3,584 B) -> VRAM $2000
    rep #$20
    lda.w #$2000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(HudTilesData&$FFFF) : sta $4302
    lda.w #3584 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Upload Static OBJ 4bpp Tiles (4,096 B) -> VRAM $4000
    rep #$20
    lda.w #$4000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(ObjTilesData&$FFFF) : sta $4302
    lda.w #4096 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Upload Base 256-color CGRAM Template
    jsr UploadBaseCgram

    ; Load Curated [OOD] Showcase #0 (FLAPPY + SPACE [CLASSIC], seed=1) as boot mashup!
    rep #$30
    stz !SEL_SHOW_IDX
    jsr LoadShowcaseEntry
    lda.w #$0001 : sta !SEL_SEED
    stz !SEL_SLOT
    stz !TEL_FRAMES
    stz !TEL_GAMES
    stz !TEL_STATE
    stz !CFG_BG
    stz !CFG_PAL_A
    lda.w #$0001 : sta !CFG_PAL_B
    stz !BG1_SCRX
    stz !BG1_SCRY
    lda.w #$0001 : sta !REGEN_REQ

    ; Initial draw & turn screen ON!
    jsr BuildFusedPalettes
    jsr UploadFusedPalettes
    jsr OamClear
    jsr BuildBg1Map
    jsr DmaBg1Map
    jsr BuildHudFull
    jsr DmaHudMap
    jsr DmaOamShadow

    sep #$20
    lda.b #$81 : sta $4200   ; Enable NMI + Auto-Joypad Read
    jsr WaitVBlank
    sep #$20
    lda.b #$0F : sta $2100   ; Full brightness!
    rep #$30

; ============================================================================
; MAIN LOOP: Engine A (Live AI Art Forge + Code) -> Engine B (60 FPS Play!)
; ============================================================================
MainLoop:
    rep #$30
    lda !REGEN_REQ
    bne .start_gen
    jmp .active_loop

; ---- STATE 0: SuperFX GSU-2 Live AI Art Forge + Mixed Game-Logic Stream ----
.start_gen:
    rep #$30
    stz !REGEN_REQ
    stz !NMI_NEW_ACC
    stz !TEL_STATE           ; 0 = FORGING
    stz !FORGE_ANIM

    ; Latch selected 4-slot combo -> active TEL_*
    lda !SEL_GAME_A : sta !TEL_GAME_A
    lda !SEL_GAME_B : sta !TEL_GAME_B : sta !R_TMP1
    lda !SEL_GAME_C : sta !TEL_GAME_C : sta !R_TMP2
    lda !SEL_TWIST  : sta !TEL_TWIST  : sta !R_TMP3
    lda !SEL_SEED   : sta !TEL_SEED
    lda !TEL_GAME_A : jsr CalcPromptIdx
    sta !TEL_PROMPT_IDX
    jsr CheckOodMask : sta !TEL_IS_OOD

    stz !TEL_PROGLEN
    stz !G_SCORE
    stz !G_FRAME
    stz !G_STATUS
    lda.w #5 : sta !CFG_HP_MAX : sta !G_HP
    lda.w #12 : sta !CFG_GOAL

    ; Zero Cart SRAM ART_4BPP ($70:0600..$70:07FF) so showcase slots start clean!
    ldx.w #$0000
    lda.w #$0000
.clr_art:
    sta !SRAM_ART_4BPP,x : inx : inx : cpx.w #512 : bne .clr_art

    ; Show AI Art Forge modal immediately!
    jsr BuildOamFrame
    jsr BuildHudFull
    jsr WaitVBlank
    jsr DmaForgedSprites
    jsr DmaOamShadow
    jsr DmaHudMap

    ; Snapshot VBlanks for exact Engine A timing
    rep #$30
    lda !TEL_VBLANKS : sta !PREV_VBL

    ; V_CMD = 0: Init MinGRU + 3-Token Prompt Prefill (A -> B -> C)
    lda.w #$0000    : sta !SRAM_CMD
    lda !TEL_GAME_A : sta !SRAM_GAME_A
    lda !TEL_GAME_B : sta !SRAM_GAME_B
    lda !TEL_GAME_C : sta !SRAM_GAME_C
    lda !TEL_TWIST  : sta !SRAM_TWIST
    lda !TEL_SEED   : sta !SRAM_SEED
    jsr RunGsuCommand

    ; Autoregressive streaming loop: 1 token per GSU-2 call!
.llm_tok_lp:
    rep #$30
    ; Allow user to tap SELECT mid-forge -> Mixer Bar, or A -> bump seed & re-mix!
    lda !NMI_NEW_ACC : bit.w #!BTN_SELECT : beq .no_abort_sel
    stz !NMI_NEW_ACC
    lda.w #3 : sta !TEL_STATE
    jsr BuildOamFrame
    jsr BuildHudFull
    jsr WaitVBlank
    jsr DmaOamShadow
    jsr DmaHudMap
    jmp .active_loop
.no_abort_sel:
    lda !NMI_NEW_ACC : bit.w #!BTN_A : beq .no_abort_a
    stz !NMI_NEW_ACC
    inc !SEL_SEED
    jmp .start_gen
.no_abort_a:

    ; V_CMD = 1: Step 1 LLM token on SuperFX GSU-2!
    lda.w #$0001 : sta !SRAM_CMD
    jsr RunGsuCommand

    rep #$30
    lda !SRAM_PROGLEN : sta !TEL_PROGLEN
    inc !FORGE_ANIM

    ; Live AI Art Forge preview whenever an Art opcode (0..59) or ART_DONE (60) streams!
    stz !VRAM_ART_DIRTY
    stz !PAL_DIRTY
    lda !SRAM_LAST_TOK
    cmp.w #61 : bcs .tok_hud
    lda.w #$0003 : sta !SRAM_CMD  ; V_CMD = 3 (Live Art Forge Preview!)
    jsr RunGsuCommand
    rep #$30
    lda !SRAM_PAL_A : sta !CFG_PAL_A
    lda !SRAM_PAL_B : sta !CFG_PAL_B
    jsr BuildFusedPalettes
    lda.w #$0001 : sta !VRAM_ART_DIRTY : sta !PAL_DIRTY

.tok_hud:
    jsr BuildOamFrame
    jsr BuildHudFull
    jsr WaitVBlank
    lda !PAL_DIRTY : beq + : jsr UploadFusedPalettes : +
    lda !VRAM_ART_DIRTY : beq + : jsr DmaForgedSprites : +
    jsr DmaOamShadow
    jsr DmaHudMap

    rep #$30
    lda !SRAM_DONE
    bne + : jmp .llm_tok_lp : +

    ; V_CMD = 2: Finalize AI Art Forge (apply empty-slot safety defaults + outline + exact 512 B 4bpp!)
    lda.w #$0002 : sta !SRAM_CMD
    jsr RunGsuCommand

    ; Record exact VBlanks taken by Engine A (LLM + Art Forge)
    rep #$30
    lda !TEL_VBLANKS : sec : sbc !PREV_VBL : sta !TEL_LLM_VBL
    inc !TEL_GAMES

    ; ---- Compile Unified Bytecode & Launch Silky 60 FPS Playable Mashup! ----
    jsr CompileMix
    jsr BuildFusedPalettes
    jsr ResetGame
    lda.w #$0001 : sta !TEL_STATE ; 1 = Live 60 FPS Playing!
    stz !BG1_SCRX
    stz !BG1_SCRY
    stz !NMI_NEW_ACC

    jsr BuildBg1Map
    jsr BuildOamFrame
    jsr BuildHudFull
    jsr WaitVBlank
    jsr UploadFusedPalettes
    jsr DmaForgedSprites
    jsr DmaBg1Map
    jsr DmaOamShadow
    jsr DmaHudMap
    sep #$20
    stz $210D : stz $210D
    lda.b #$FF : sta $210E : sta $210E
    rep #$30

; ============================================================================
; ACTIVE LOOP: STATE 1 (60 FPS Play) / STATE 2 (Inspector) / STATE 3 (Mixer)
; ============================================================================
.active_loop:
    rep #$30
    lda !REGEN_REQ : beq + : jmp .start_gen : +

    ; Pop NMI-latched rising-edge button taps atomically
    sei
    lda !NMI_NEW_ACC
    stz !NMI_NEW_ACC
    cli
    sta !JOY_NEW

    lda !TEL_STATE
    cmp.w #3 : bne + : jmp .handle_mixer : +
    cmp.w #2 : bne + : jmp .handle_insp  : +
    jmp .handle_play

; ---- STATE 3: 4-Slot Game Mixer Bar Controls ----
.handle_mixer:
    lda !JOY_NEW : bne + : jmp .sync_frame : +

    ; A: MIX & PLAY!
    bit.w #!BTN_A : beq .hm_sel
    lda.w #$0001 : sta !REGEN_REQ
    jmp .start_gen

.hm_sel:
    ; SELECT or B: close Mixer Bar & resume gameplay!
    lda !JOY_NEW : bit.w #(!BTN_SELECT|!BTN_B) : beq .hm_y
    lda.w #$0001 : sta !TEL_STATE
    jsr RedrawFullNow
    jmp .active_loop

.hm_y:
    ; Y: jump straight to NEXT curated [OOD] showcase mashup!
    lda !JOY_NEW : bit.w #!BTN_Y : beq .hm_lr
    lda !SEL_SHOW_IDX : inc a : and.w #$000F : sta !SEL_SHOW_IDX
    jsr LoadShowcaseEntry
    stz !SEL_SEED
    jsr RedrawFullNow
    jmp .active_loop

.hm_lr:
    ; R or RIGHT: next slot (0..3)
    lda !JOY_NEW : bit.w #(!BTN_R|!BTN_RIGHT) : beq .hm_l
    lda !SEL_SLOT : inc a : and.w #$0003 : sta !SEL_SLOT
    jsr RedrawFullNow
    jmp .active_loop
.hm_l:
    ; L or LEFT: prev slot (0..3)
    lda !JOY_NEW : bit.w #(!BTN_L|!BTN_LEFT) : beq .hm_up
    lda !SEL_SLOT : dec a : and.w #$0003 : sta !SEL_SLOT
    jsr RedrawFullNow
    jmp .active_loop

.hm_up:
    ; UP: cycle active slot +1
    lda !JOY_NEW : bit.w #!BTN_UP : beq .hm_dn
    jsr CycleSlotUp
    stz !SEL_SEED
    jsr RedrawFullNow
    jmp .active_loop

.hm_dn:
    ; DOWN: cycle active slot -1
    lda !JOY_NEW : bit.w #!BTN_DOWN : beq .hm_end
    jsr CycleSlotDown
    stz !SEL_SEED
    jsr RedrawFullNow
    jmp .active_loop

.hm_end:
    jmp .sync_frame

; ---- STATE 2: Code + Fused Art Inspector Controls ----
.handle_insp:
    lda !JOY_NEW : bne + : jmp .sync_frame : +
    ; X or B: resume gameplay
    bit.w #(!BTN_X|!BTN_B) : beq .hi_sel
    lda.w #$0001 : sta !TEL_STATE
    jsr RedrawFullNow
    jmp .active_loop
.hi_sel:
    ; SELECT: open 4-Slot Mixer Bar
    lda !JOY_NEW : bit.w #!BTN_SELECT : beq .hi_st
    lda.w #3 : sta !TEL_STATE
    jsr RedrawFullNow
    jmp .active_loop
.hi_st:
    ; START: restart current mashup
    lda !JOY_NEW : bit.w #!BTN_START : beq .sync_frame
    jsr ResetGame
    stz !BG1_SCRX : stz !BG1_SCRY
    lda.w #$0001 : sta !TEL_STATE
    jsr RedrawFullNow
    jmp .active_loop

; ---- STATE 1: Live 60 FPS Play Controls ----
.handle_play:
    lda !JOY_NEW : beq .sync_frame
    ; SELECT: open 4-Slot Game Mixer Bar!
    bit.w #!BTN_SELECT : beq .hp_x
    lda.w #3 : sta !TEL_STATE
    jsr RedrawFullNow
    jmp .active_loop
.hp_x:
    ; X: open Code + Fused Art Inspector!
    lda !JOY_NEW : bit.w #!BTN_X : beq .hp_st
    lda.w #2 : sta !TEL_STATE
    jsr RedrawFullNow
    jmp .active_loop
.hp_st:
    ; START: restart current mashup from frame 0!
    lda !JOY_NEW : bit.w #!BTN_START : beq .hp_a
    jsr ResetGame
    stz !BG1_SCRX : stz !BG1_SCRY
    jsr RedrawFullNow
    jmp .active_loop
.hp_a:
    ; A: re-mix current combo with seed + 1!
    lda !JOY_NEW : bit.w #!BTN_A : beq .sync_frame
    inc !SEL_SEED
    lda.w #$0001 : sta !REGEN_REQ
    jmp .start_gen

; ---- 60Hz VBlank Sync & 60 FPS Frame Tick ----
.sync_frame:
    jsr WaitVBlank
    rep #$30

    jsr DmaOamShadow
    jsr DmaHudBarsFast

    ; Update smooth BG1 parallax scroll registers during VBlank!
    rep #$20
    lda !BG1_SCRX : lsr a : sep #$20 : sta $210D : xba : sta $210D
    rep #$20
    lda !BG1_SCRY : lsr a : dec a : sep #$20 : sta $210E : xba : sta $210E
    rep #$30

    ; Only tick Engine B when in STATE 1 (PLAYING)!
    lda !TEL_STATE : cmp.w #$0001 : bne .stay_paused

    lda !JOY_CUR
    jsr GameTick
    inc !TEL_FRAMES

    ; Smooth BG1 parallax scroll matching active mashup!
    lda !G_STATUS : bne .no_scroll
    lda !CFG_BG : cmp.w #3 : beq .no_scroll  ; Highway stays crisp with lanes!
    lda !CFG_MOVE : beq .scr_horiz
    lda !CFG_BG : cmp.w #1 : beq .scr_horiz
    dec !BG1_SCRY : bra .no_scroll
.scr_horiz:
    inc !BG1_SCRX
.no_scroll:

    jsr BuildOamFrame
    jsr BuildHudPlayFast

.stay_paused:
    jmp .active_loop

; ============================================================================
; Mixer Bar & UI Helper Subroutines
; ============================================================================
RedrawFullNow:
    rep #$30
    jsr BuildOamFrame
    jsr BuildHudFull
    jsr WaitVBlank
    jsr DmaOamShadow
    jsr DmaHudMap
    rts

; LoadShowcaseEntry: Loads OOD_SHOWCASE[!SEL_SHOW_IDX] -> SEL_GAME_A/B/C/TWIST
LoadShowcaseEntry:
    rep #$30
    lda !SEL_SHOW_IDX : and.w #$000F : asl a : asl a : tax
    sep #$20
    lda !GMIX_SHOWCASE+0,x
    cmp.b #$FF : bne .lse_ok
    rep #$20 : stz !SEL_SHOW_IDX : ldx.w #$0000 : sep #$20
    lda !GMIX_SHOWCASE+0,x
.lse_ok:
    rep #$20 : and.w #$00FF : sta !SEL_GAME_A : sep #$20
    lda !GMIX_SHOWCASE+1,x : rep #$20 : and.w #$00FF : sta !SEL_GAME_B : sep #$20
    lda !GMIX_SHOWCASE+2,x : rep #$20 : and.w #$00FF : sta !SEL_GAME_C : sep #$20
    lda !GMIX_SHOWCASE+3,x : rep #$20 : and.w #$00FF : sta !SEL_TWIST
    rts

CycleSlotUp:
    rep #$30
    lda !SEL_SLOT
    beq .csu_a
    cmp.w #1 : beq .csu_b
    cmp.w #2 : beq .csu_c
    lda !SEL_TWIST : inc a : and.w #$0003 : sta !SEL_TWIST : rts
.csu_a:
    lda !SEL_GAME_A : inc a : cmp.w #6 : bcc + : lda.w #0 : + : sta !SEL_GAME_A : rts
.csu_b:
    lda !SEL_GAME_B : inc a : cmp.w #6 : bcc + : lda.w #0 : + : sta !SEL_GAME_B : rts
.csu_c:
    lda !SEL_GAME_C : inc a : cmp.w #7 : bcc + : lda.w #0 : + : sta !SEL_GAME_C : rts

CycleSlotDown:
    rep #$30
    lda !SEL_SLOT
    beq .csd_a
    cmp.w #1 : beq .csd_b
    cmp.w #2 : beq .csd_c
    lda !SEL_TWIST : dec a : and.w #$0003 : sta !SEL_TWIST : rts
.csd_a:
    lda !SEL_GAME_A : bne + : lda.w #6 : + : dec a : sta !SEL_GAME_A : rts
.csd_b:
    lda !SEL_GAME_B : bne + : lda.w #6 : + : dec a : sta !SEL_GAME_B : rts
.csd_c:
    lda !SEL_GAME_C : bne + : lda.w #7 : + : dec a : sta !SEL_GAME_C : rts

; ============================================================================
; RunGsuCommand & WaitVBlank
; ============================================================================
RunGsuCommand:
    sep #$20
    lda.b #$A0 : sta $3037   ; CFGR: fast mult, IRQ masked
    lda.b #$01 : sta $3038   ; CLSR: 21.47 MHz
    lda.b #$01 : sta $3034   ; PBR = $01 (GSU code bank)
    lda.b #$1B : sta $303A   ; SCMR: RON=1, RAN=1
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
; Include Engine B (60 FPS Multi-Mechanic Runtime) & Mode 1 Renderer
; ============================================================================
incsrc "game_engine.asm"
incsrc "render_hud.asm"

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

    ; 60Hz Auto-Joypad Read (ZERO dropped taps even while SuperFX runs!)
    sep #$20
.nmi_joy:
    lda $4212 : and.b #$01 : bne .nmi_joy
    rep #$20
    lda $4218 : sta !JOY_CUR
    eor !JOY_PREV
    and !JOY_CUR
    ora !NMI_NEW_ACC
    sta !NMI_NEW_ACC
    lda !JOY_CUR : sta !JOY_PREV

    pla
    plp
    rti

WramRunGsuDest:
    rep #$20
    lda.w #$8000 : sta $301E ; R15 = $8000 -> starts GSU-2!
    sep #$20
.wait_gsu:
    lda $3030                ; SFR bit 5 ($20) = G (GSU Running)
    and.b #$20 : bne .wait_gsu
    lda.b #$03 : sta $303A   ; RON=0, RAN=0 -> return ROM+RAM to SNES!
    rts
base off
WramCodeEnd:

; ============================================================================
; Bank $01: SuperFX GSU-2 Engine A ($01:8000..$01:8FFF) + 4bpp Art + OpNames
; ============================================================================
incsrc "gsu_mixer.asm"

org $019000
ObjTilesData:
    incbin "../out/obj_tiles.bin"    ; 4,096 B ($01:9000..$01:9FFF)
BgTilesData:
    incbin "../out/bg_tiles.bin"     ; 4,096 B ($01:A000..$01:AFFF)
HudTilesData:
    incbin "../out/hud_tiles.bin"    ; 3,584 B ($01:B000..$01:BDFF)
BaseCgramData:
    incbin "../out/base_cgram.bin"   ;   512 B ($01:BE00..$01:BFFF)

; 104 x 16-byte Null-Terminated Opcode Mnemonics ($01:C000..$01:C67F)
org $01C000
OpNamesTbl:
    db "PAL_A_SPACE  ",0,0,0 ;   0
    db "PAL_A_FLAPPY ",0,0,0 ;   1
    db "PAL_A_BRICK  ",0,0,0 ;   2
    db "PAL_A_SNAKE  ",0,0,0 ;   3
    db "PAL_A_FROG   ",0,0,0 ;   4
    db "PAL_A_ASTRO  ",0,0,0 ;   5
    db "PAL_B_SPACE  ",0,0,0 ;   6
    db "PAL_B_FLAPPY ",0,0,0 ;   7
    db "PAL_B_BRICK  ",0,0,0 ;   8
    db "PAL_B_SNAKE  ",0,0,0 ;   9
    db "PAL_B_FROG   ",0,0,0 ;  10
    db "PAL_B_ASTRO  ",0,0,0 ;  11
    db "FORGE_HERO   ",0,0,0 ;  12
    db "FORGE_ENEMY  ",0,0,0 ;  13
    db "FORGE_HAZARD ",0,0,0 ;  14
    db "FORGE_PICKUP ",0,0,0 ;  15
    db "RAMP_A       ",0,0,0 ;  16
    db "RAMP_B       ",0,0,0 ;  17
    db "RAMP_BLEND   ",0,0,0 ;  18
    db "RAMP_HOT     ",0,0,0 ;  19
    db "H_SHIP       ",0,0,0 ;  20
    db "H_BIRD       ",0,0,0 ;  21
    db "H_PADDLE     ",0,0,0 ;  22
    db "H_VIPER      ",0,0,0 ;  23
    db "H_FROG       ",0,0,0 ;  24
    db "H_DELTA      ",0,0,0 ;  25
    db "A_WINGS      ",0,0,0 ;  26
    db "A_BEAK       ",0,0,0 ;  27
    db "A_BUMPER     ",0,0,0 ;  28
    db "A_FANGS      ",0,0,0 ;  29
    db "A_LEGS       ",0,0,0 ;  30
    db "A_THRUST     ",0,0,0 ;  31
    db "E_ALIEN      ",0,0,0 ;  32
    db "E_PIPE       ",0,0,0 ;  33
    db "E_BRICK      ",0,0,0 ;  34
    db "E_CAR        ",0,0,0 ;  35
    db "E_METEOR     ",0,0,0 ;  36
    db "E_DRONE      ",0,0,0 ;  37
    db "E_TURRET     ",0,0,0 ;  38
    db "E_SPIKES     ",0,0,0 ;  39
    db "Z_PIPE       ",0,0,0 ;  40
    db "Z_BRICK      ",0,0,0 ;  41
    db "Z_CAR        ",0,0,0 ;  42
    db "Z_ROCK       ",0,0,0 ;  43
    db "Z_LASER      ",0,0,0 ;  44
    db "Z_NEON       ",0,0,0 ;  45
    db "P_APPLE      ",0,0,0 ;  46
    db "P_STAR       ",0,0,0 ;  47
    db "P_RING       ",0,0,0 ;  48
    db "P_GEM        ",0,0,0 ;  49
    db "P_LILY       ",0,0,0 ;  50
    db "P_COIN       ",0,0,0 ;  51
    db "P_HALO       ",0,0,0 ;  52
    db "P_SPARK      ",0,0,0 ;  53
    db "Z_SHIELD     ",0,0,0 ;  54
    db "Z_CROWN      ",0,0,0 ;  55
    db "BG_STARS     ",0,0,0 ;  56
    db "BG_SKY       ",0,0,0 ;  57
    db "BG_GRID      ",0,0,0 ;  58
    db "BG_HIGHWAY   ",0,0,0 ;  59
    db "ART_DONE     ",0,0,0 ;  60
    db "MOVE_FLAP    ",0,0,0 ;  61
    db "MOVE_HORIZ   ",0,0,0 ;  62
    db "MOVE_FREE4   ",0,0,0 ;  63
    db "MOVE_LANE_HOP",0,0,0 ;  64
    db "MOVE_DRIFT   ",0,0,0 ;  65
    db "SPD_SLOW     ",0,0,0 ;  66
    db "SPD_MED      ",0,0,0 ;  67
    db "SPD_FAST     ",0,0,0 ;  68
    db "TOOL_LASER_UP",0,0,0 ;  69
    db "TOOL_LASER_FW",0,0,0 ;  70
    db "TOOL_BALL    ",0,0,0 ;  71
    db "TOOL_TRAIL   ",0,0,0 ;  72
    db "TOOL_SHIELD  ",0,0,0 ;  73
    db "WORLD_PIPES  ",0,0,0 ;  74
    db "WORLD_BRICKS ",0,0,0 ;  75
    db "WORLD_TRAFFIC",0,0,0 ;  76
    db "ENEMY_NONE   ",0,0,0 ;  77
    db "ENEMY_ALIENS ",0,0,0 ;  78
    db "ENEMY_METEORS",0,0,0 ;  79
    db "ENEMY_DRONES ",0,0,0 ;  80
    db "EFIRE_NONE   ",0,0,0 ;  81
    db "EFIRE_DOWN   ",0,0,0 ;  82
    db "EFIRE_AIM    ",0,0,0 ;  83
    db "RATE_SLOW    ",0,0,0 ;  84
    db "RATE_MED     ",0,0,0 ;  85
    db "RATE_FAST    ",0,0,0 ;  86
    db "PICKUP_NONE  ",0,0,0 ;  87
    db "PICKUP_DRIFT ",0,0,0 ;  88
    db "PICKUP_ARENA ",0,0,0 ;  89
    db "SCORE_KILL   ",0,0,0 ;  90
    db "SCORE_GATE   ",0,0,0 ;  91
    db "SCORE_BRICK  ",0,0,0 ;  92
    db "SCORE_PICKUP ",0,0,0 ;  93
    db "GOAL_12      ",0,0,0 ;  94
    db "GOAL_20      ",0,0,0 ;  95
    db "HP_3         ",0,0,0 ;  96
    db "HP_5         ",0,0,0 ;  97
    db "TWIST_CLASSIC",0,0,0 ;  98
    db "TWIST_LOWGRAV",0,0,0 ;  99
    db "TWIST_TURBO  ",0,0,0 ; 100
    db "TWIST_CHAOS  ",0,0,0 ; 101
    db "HALT         ",0,0,0 ; 102
    db "NOP          ",0,0,0 ; 103

; Pad code+art base to exact 64 KB ($01:FFFF); Bank $41 (mixer_llm.bin) patched by build.py!
org $01FFFF
    db $00
