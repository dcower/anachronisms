; ============================================================================
; SUPER FX2 // AI ARCADE (1993 SNES + GSU-2 @ 21.47 MHz)
; ============================================================================
; Main CPU: Ricoh 5A22 (65C816 @ 3.58 MHz) — 60 FPS Mode 1 + OAM Game Engine
; Coprocessor: SuperFX GSU-2 @ 21.47 MHz (src/gsu_arcade.asm)
;   Engine A: 3-layer 1.58-bit MinGRU LLM (streams 24..40 bytes of playable
;             micro-game bytecode into Cart SRAM $70:0100.. from Bank $41)
;   Engine B: 65C816 Bytecode Compiler & 60 FPS Mode 1 / OAM Arcade Runtime
;
; Controls:
;   D-Pad       : Move / Jump (CTRL_FREE4, CTRL_HORIZ, CTRL_JUMP, CTRL_ORBIT)
;   B / Y       : Action (Shoot Up / Shoot Right / Auto-Aim / Dash / Shield / Jump)
;   A           : Invent brand-new micro-game (seed + 1)
;   L / R / SEL : Cycle genre (SHMUP / DODGER / CATCHER / ARENA / BREAKER / RUNNER)
;   X           : Pause mid-game & inspect AI-written game ruleset
;   START       : Restart current AI-generated micro-game from frame 0
; ============================================================================

asar 1.90
lorom

incsrc "defs.inc"

; ---- SNES SuperFX LoROM Header ($00:FFB0..$00:FFFF) ----
org $00FFB0
    db "01"                  ; Maker code
    db "ARCD"                ; Game code
    db 0,0,0,0,0,0           ; Reserved
    db $00                   ; Expansion Flash size (none)
    db $06                   ; Expansion RAM size: 64 KB ($70:0000-$70:FFFF)
    db $00, $00              ; Special version, chipset subtype

org $00FFC0
    db "SUPERFX AI ARCADE    " ; 21-byte SNES ROM header title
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

    ; Ensure GSU is stopped and SNES owns ROM+RAM (SCMR=$03)
    lda.b #$03 : sta $303A
    lda.b #$A0 : sta $3037     ; CFGR: IRQ mask=1, MS0=1 (fast multiplier!)
    lda.b #$01 : sta $3038     ; CLSR: 21.47 MHz high-speed mode!
    lda.b #$00 : sta $3039

    ; ---- Configure PPU Mode 1 (BG1 4bpp Arena + BG2 4bpp HUD + OBJ 4bpp Sprites) ----
    lda.b #$01 : sta $2105     ; Mode 1, 8x8 tiles
    lda.b #$02 : sta $2101     ; OBSEL: 8x8 / 16x16 sprites, VRAM base $4000 words!
    lda.b #$60 : sta $2107     ; BG1 tilemap at VRAM $6000 (32x32)
    lda.b #$68 : sta $2108     ; BG2 tilemap at VRAM $6800 (32x32)
    lda.b #$20 : sta $210B     ; BG1 chr=$0000, BG2 chr=$2000
    lda.b #$13 : sta $212C     ; Main screen: BG1 + BG2 + OBJ enabled!
    stz $212D

    ; Scroll init: BG1 (0, -1), BG2 (0, -1) so tile row r aligns to Y=r*8!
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

    ; Upload BG1 4bpp Arena Tiles (4,096 B) -> VRAM $0000 from Bank $01
    rep #$20
    lda.w #$0000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(BgTilesData&$FFFF) : sta $4302
    lda.w #4096 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Upload BG2 4bpp HUD Font & Chrome (3,072 B) -> VRAM $2000 from Bank $01
    rep #$20
    lda.w #$2000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(HudTilesData&$FFFF) : sta $4302
    lda.w #3072 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Upload OBJ 4bpp Pixel-Art Sprites (8,192 B) -> VRAM $4000 from Bank $01
    rep #$20
    lda.w #$4000 : sta $2116
    lda.w #$1801 : sta $4300
    lda.w #(ObjTilesData&$FFFF) : sta $4302
    lda.w #8192 : sta $4305
    sep #$20
    lda.b #$01 : sta $4304
    lda.b #$01 : sta $420B

    ; Initialize default state: Genre 0 (SHMUP), Seed 0, trigger immediate generation!
    rep #$30
    stz !TEL_GENRE
    stz !PEND_GENRE
    stz !TEL_SEED
    stz !PEND_SEED
    stz !TEL_FRAMES
    stz !TEL_GAMES
    stz !TEL_STATE
    stz !CFG_BG
    stz !CFG_PAL
    stz !CFG_CTRL
    stz !BG1_SCRX
    stz !BG1_SCRY
    lda.w #$0001 : sta !REGEN_REQ

    ; Build initial dark starfield BG1 + clear OAM + upload PAL_NEON
    jsr OamClear
    jsr BuildBg1MapClean
    jsr DmaBg1Map
    jsr UploadThemePalette
    jsr BuildHudFull
    jsr DmaHudMap
    jsr DmaOamShadow

    ; Enable NMI + Auto-Joypad Read ($4200 = $81) and turn screen ON!
    sep #$20
    lda.b #$81 : sta $4200
    jsr WaitVBlank
    sep #$20
    lda.b #$0F : sta $2100
    rep #$30

; ============================================================================
; MAIN LOOP: Engine A (SuperFX LLM Coding) -> Engine B (60 FPS Playable Game!)
; ============================================================================
MainLoop:
    rep #$30
    lda !REGEN_REQ
    bne .start_gen
    jmp .play_loop

    ; ---- STATE 0: SuperFX GSU-2 Engine A Streams Brand-New Game Bytecode ----
.start_gen:
    rep #$30
    stz !REGEN_REQ
    stz !INSPECT_REQ
    stz !RETRY_REQ
    stz !TEL_STATE           ; 0 = LLM generating
    lda !PEND_GENRE : sta !TEL_GENRE
    lda !PEND_SEED  : sta !TEL_SEED
    stz !TEL_PROGLEN
    stz !G_SCORE
    stz !G_FRAME
    stz !G_STATUS
    lda.w #$0003 : sta !CFG_HP_MAX : sta !G_HP

    ; Clear sprites & show "AI CODING GAME" modal immediately!
    jsr OamClear
    jsr BuildHudFull
    jsr WaitVBlank
    jsr DmaOamShadow
    jsr DmaHudMap

    ; Snapshot VBlanks for exact Engine A LLM timing
    rep #$30
    lda !TEL_VBLANKS : sta !PREV_VBL

    ; V_CMD = 0: Initialize MinGRU h[3][96] & Galois LFSR on SuperFX GSU-2
    lda.w #$0000 : sta $700000 ; V_CMD = 0
    lda !TEL_GENRE : sta $700002
    lda !TEL_SEED  : sta $700004
    jsr RunGsuCommand

    ; Autoregressive token loop: 1 token per GSU-2 call, streaming live onto HUD!
.llm_tok_lp:
    rep #$30
    lda !REGEN_REQ
    bne .start_gen

    lda.w #$0001 : sta $700000 ; V_CMD = 1 (step 1 token)
    jsr RunGsuCommand

    rep #$30
    lda $700010              ; V_PROG_LEN
    sta !TEL_PROGLEN

    ; Live-stream the newly emitted opcode onto the SNES screen!
    jsr BuildHudFull
    jsr WaitVBlank
    jsr DmaHudMap

    rep #$30
    lda $700012              ; V_DONE (1 when HALT emitted)
    beq .llm_tok_lp

    ; Record exact VBlanks taken by Engine A LLM
    rep #$30
    lda !TEL_VBLANKS
    sec : sbc !PREV_VBL
    sta !TEL_LLM_VBL
    inc !TEL_GAMES

    ; ---- Compile AI Bytecode & Launch Live 60 FPS Playable Micro-Game! ----
    jsr CompileGame
    jsr ResetGame
    lda.w #$0001 : sta !TEL_STATE  ; 1 = Live 60 FPS Playing!
    stz !BG1_SCRX
    stz !BG1_SCRY

    ; Build theme BG1 + OAM frame 0 + HUD and upload cleanly on VBlank!
    jsr BuildBg1MapClean
    jsr BuildOamFrame
    jsr BuildHudFull
    jsr WaitVBlank
    jsr UploadThemePalette
    jsr DmaBg1Map
    jsr DmaOamShadow
    jsr DmaHudMap
    ; Reset BG1 scroll registers to (0, -1)
    sep #$20
    stz $210D : stz $210D
    lda.b #$FF : sta $210E : sta $210E
    rep #$30

    ; ---- STATE 1 / 2: 60 FPS Playable Game & X-Pause Code Inspector ----
.play_loop:
    rep #$30
    lda !REGEN_REQ
    beq .no_regen
    jmp .start_gen
.no_regen:

    ; Check START (restart current AI-generated game from frame 0!)
    lda !RETRY_REQ
    beq .no_retry
    stz !RETRY_REQ
    stz !INSPECT_REQ
    jsr ResetGame
    lda.w #$0001 : sta !TEL_STATE
    jsr BuildOamFrame
    jsr BuildHudFull
    jsr WaitVBlank
    jsr DmaOamShadow
    jsr DmaHudMap
    jmp .play_loop
.no_retry:

    ; Check X (toggle Pause & AI Code Inspector!)
    lda !INSPECT_REQ
    beq .no_insp
    stz !INSPECT_REQ
    lda !TEL_STATE
    cmp.w #$0001 : beq .go_insp
    lda.w #$0001 : sta !TEL_STATE
    bra .insp_draw
.go_insp:
    lda.w #$0002 : sta !TEL_STATE
.insp_draw:
    jsr BuildOamFrame
    jsr BuildHudFull
    jsr WaitVBlank
    jsr DmaOamShadow
    jsr DmaHudMap
    jmp .play_loop
.no_insp:

    ; Wait for 60Hz VBlank sync, then tick 1 exact 60 FPS frame!
    jsr WaitVBlank
    rep #$30

    ; Upload OAM + HUD bars + BG1 scroll FIRST during active VBlank!
    jsr DmaOamShadow
    jsr DmaHudBarsFast

    ; Update smooth BG1 parallax scroll registers during VBlank!
    rep #$20
    lda !BG1_SCRX : lsr a : sep #$20 : sta $210D : xba : sta $210D
    rep #$20
    lda !BG1_SCRY : lsr a : dec a : sep #$20 : sta $210E : xba : sta $210E
    rep #$30

    ; If in STATE 2 (Code Inspector paused), stay frozen!
    lda !TEL_STATE
    cmp.w #$0001
    bne .stay_frozen

    ; Step Engine B by exactly 1 frame using real 60Hz SNES joypad state!
    lda !JOY_CUR
    jsr GameTick
    inc !TEL_FRAMES

    ; Advance smooth BG1 parallax scroll while game is playing!
    lda !G_STATUS : bne .no_scroll
    lda !CFG_CTRL : cmp.w #$0002 : bne .scr_vert
    ; Runner: scroll left smoothly (2 px/2 frames = 1 px/frame!)
    lda !BG1_SCRX : clc : adc.w #$0002 : sta !BG1_SCRX
    bra .no_scroll
.scr_vert:
    lda !CFG_BG : cmp.w #$0002 : beq .scr_gentle
    cmp.w #$0004 : beq .scr_gentle
    ; Vertical scroll down for Stars/Grid/Matrix/Ocean
    dec !BG1_SCRY
    bra .no_scroll
.scr_gentle:
    inc !BG1_SCRX
.no_scroll:

    ; Prepare next frame's OAM sprites & HUD bars during active scanout!
    jsr BuildOamFrame
    jsr BuildHudPlayFast

.stay_frozen:
    jmp .play_loop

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
; Include Engine B (60 FPS Game Runtime) & Mode 1 Sprite/HUD Renderer
; ============================================================================
incsrc "game_engine.asm"
incsrc "render_hud.asm"

; ============================================================================
; Relocatable WRAM Routines (copied to $7E:0200 — runs while SuperFX RON=1!)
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

    ; 60Hz Auto-Joypad Read (runs even while GSU-2 is coding -> ZERO dropped taps!)
    sep #$20
.nmi_joy:
    lda $4212 : and.b #$01 : bne .nmi_joy
    rep #$20
    lda $4218 : sta !JOY_CUR
    eor !JOY_PREV
    and !JOY_CUR
    sta !JOY_NEW
    lda !JOY_CUR : sta !JOY_PREV

    lda !JOY_NEW : beq .nmi_done

    ; A ($0080): Invent brand-new game (seed + 1)!
    bit.w #$0080 : beq .nj_r
    inc !PEND_SEED
    lda.w #$0001 : sta !REGEN_REQ
.nj_r:
    ; R ($0010) or SELECT ($2000): Next genre (0..5) & invent!
    lda !JOY_NEW : bit.w #$2010 : beq .nj_l
    lda !PEND_GENRE : inc a
    cmp.w #$0006 : bcc .nj_sg
    lda.w #$0000
.nj_sg:
    sta !PEND_GENRE
    lda.w #$0001 : sta !REGEN_REQ
.nj_l:
    ; L ($0020): Previous genre (0..5) & invent!
    lda !JOY_NEW : bit.w #$0020 : beq .nj_x
    lda !PEND_GENRE : bne .nj_dg
    lda.w #$0006
.nj_dg:
    dec a : sta !PEND_GENRE
    lda.w #$0001 : sta !REGEN_REQ
.nj_x:
    ; X ($0040): Toggle Pause & AI Code Inspector!
    lda !JOY_NEW : bit.w #$0040 : beq .nj_st
    lda.w #$0001 : sta !INSPECT_REQ
.nj_st:
    ; START ($1000): Restart current game!
    lda !JOY_NEW : bit.w #$1000 : beq .nmi_done
    lda.w #$0001 : sta !RETRY_REQ
.nmi_done:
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
    lda.b #$03 : sta $303A     ; RON=0, RAN=0 -> return ROM+RAM to SNES!
    rts
base off
WramCodeEnd:

; ============================================================================
; Bank $01: SuperFX GSU-2 Engine A ($01:8000..$01:89FF) + 4bpp Pixel Art Assets
; ============================================================================
incsrc "gsu_arcade.asm"

org $018A00
ObjTilesData:
    incbin "../out/obj_tiles.bin"    ; 8,192 B ($01:8A00..$01:A9FF)
BgTilesData:
    incbin "../out/bg_tiles.bin"     ; 4,096 B ($01:AA00..$01:B9FF)
HudTilesData:
    incbin "../out/hud_tiles.bin"    ; 3,072 B ($01:BA00..$01:C5FF)
PalettesData:
    incbin "../out/palettes.bin"     ; 3,072 B ($01:C600..$01:D1FF)

; 80 x 16-byte Null-Terminated Opcode Mnemonics ($01:D200..$01:D6FF)
org $01D200
OpNamesTbl:
    db "BG_STARS     ",0,0,0 ;  0
    db "BG_GRID      ",0,0,0 ;  1
    db "BG_SUNSET    ",0,0,0 ;  2
    db "BG_MATRIX    ",0,0,0 ;  3
    db "BG_CAVE      ",0,0,0 ;  4
    db "BG_OCEAN     ",0,0,0 ;  5
    db "PAL_NEON     ",0,0,0 ;  6
    db "PAL_FIRE     ",0,0,0 ;  7
    db "PAL_MINT     ",0,0,0 ;  8
    db "PAL_GOLD     ",0,0,0 ;  9
    db "PAL_CYBER    ",0,0,0 ; 10
    db "PAL_ROYAL    ",0,0,0 ; 11
    db "GRAV_NONE    ",0,0,0 ; 12
    db "GRAV_LOW     ",0,0,0 ; 13
    db "GRAV_MED     ",0,0,0 ; 14
    db "GRAV_HIGH    ",0,0,0 ; 15
    db "BOUNDS_CLAMP ",0,0,0 ; 16
    db "BOUNDS_WRAP  ",0,0,0 ; 17
    db "CTRL_FREE4   ",0,0,0 ; 18
    db "CTRL_HORIZ   ",0,0,0 ; 19
    db "CTRL_JUMP    ",0,0,0 ; 20
    db "CTRL_ORBIT   ",0,0,0 ; 21
    db "SPD_SLOW     ",0,0,0 ; 22
    db "SPD_MED      ",0,0,0 ; 23
    db "SPD_FAST     ",0,0,0 ; 24
    db "ACT_SHOOT_UP ",0,0,0 ; 25
    db "ACT_SHOOT_RT ",0,0,0 ; 26
    db "ACT_SHOOT_AIM",0,0,0 ; 27
    db "ACT_DASH     ",0,0,0 ; 28
    db "ACT_SHIELD   ",0,0,0 ; 29
    db "ACT_NONE     ",0,0,0 ; 30
    db "PLAYER_SHIP  ",0,0,0 ; 31
    db "PLAYER_BOT   ",0,0,0 ; 32
    db "PLAYER_PADDLE",0,0,0 ; 33
    db "PLAYER_RUNNER",0,0,0 ; 34
    db "ENT_A        ",0,0,0 ; 35
    db "ENT_B        ",0,0,0 ; 36
    db "SPR_ALIEN    ",0,0,0 ; 37
    db "SPR_METEOR   ",0,0,0 ; 38
    db "SPR_ORB      ",0,0,0 ; 39
    db "SPR_DRONE    ",0,0,0 ; 40
    db "SPR_GEM      ",0,0,0 ; 41
    db "SPR_BLOCK    ",0,0,0 ; 42
    db "SPR_SPIKE    ",0,0,0 ; 43
    db "SPAWN_TOP    ",0,0,0 ; 44
    db "SPAWN_RIGHT  ",0,0,0 ; 45
    db "SPAWN_EDGE   ",0,0,0 ; 46
    db "SPAWN_GRID   ",0,0,0 ; 47
    db "SPAWN_RAIN   ",0,0,0 ; 48
    db "RATE_SLOW    ",0,0,0 ; 49
    db "RATE_MED     ",0,0,0 ; 50
    db "RATE_FAST    ",0,0,0 ; 51
    db "AI_FALL      ",0,0,0 ; 52
    db "AI_SINE      ",0,0,0 ; 53
    db "AI_CHASE     ",0,0,0 ; 54
    db "AI_BOUNCE    ",0,0,0 ; 55
    db "AI_SWOOP     ",0,0,0 ; 56
    db "AI_SCROLL_L  ",0,0,0 ; 57
    db "AI_STATIC    ",0,0,0 ; 58
    db "FIRE_NONE    ",0,0,0 ; 59
    db "FIRE_DOWN    ",0,0,0 ; 60
    db "FIRE_AIM     ",0,0,0 ; 61
    db "FIRE_RING    ",0,0,0 ; 62
    db "FIRE_SPREAD  ",0,0,0 ; 63
    db "ON_SHOT_KILL ",0,0,0 ; 64
    db "ON_SHOT_BNCE ",0,0,0 ; 65
    db "ON_TOUCH_SCR ",0,0,0 ; 66
    db "ON_TOUCH_HURT",0,0,0 ; 67
    db "ON_TOUCH_BNCE",0,0,0 ; 68
    db "ON_MISS_HURT ",0,0,0 ; 69
    db "GOAL_SCORE_10",0,0,0 ; 70
    db "GOAL_SCORE_20",0,0,0 ; 71
    db "GOAL_SURV_15S",0,0,0 ; 72
    db "GOAL_CLEARALL",0,0,0 ; 73
    db "HP_1         ",0,0,0 ; 74
    db "HP_3         ",0,0,0 ; 75
    db "HP_5         ",0,0,0 ; 76
    db "ON_MISS_SCORE",0,0,0 ; 77
    db "HALT         ",0,0,0 ; 78
    db "NOP          ",0,0,0 ; 79

; Pad code+art base to exact 64 KB ($01:FFFF); Bank $41 (arcade_llm.bin) patched by build.py!
org $01FFFF
    db $00
