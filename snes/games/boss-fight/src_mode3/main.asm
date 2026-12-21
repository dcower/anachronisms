; ============================================================================
; AETHER FX v2 — Mode 3 8bpp (112-Color Sculpted 3DGS) + 60 FPS Axelay 3D Trench
; ============================================================================
; 60 FPS PPU + 3x HDMA Layer (WRAM NMI):
;   - HDMA Ch 2: 52-band silky Space Sky + Glowing Horizon (P1 indigo/magenta -> P2 crimson/amber)
;   - HDMA Ch 3: 60 FPS Axelay 3D Perspective Neon Cyber-Trench Z-Scroll (BG2VOFS)
;   - HDMA Ch 4: 60 FPS Perspective Banking X-Parallax on the 3D Trench (BG2HOFS)
;   - PPU Hardware Additive Color Math ($2131=$10): OAM Pal 4 Lasers, Blooms, 3D-Scaled Plasma Orbs!
;   - Expressive 32x32 Banking Starfighter (Center / Bank L / Bank R / Barrel Roll) + Ground Shadow
;   - Zero-flicker OAM HUD (Phase, 12-pip Boss HP, 8-pip Shield, live FPS)
; 14-18 FPS SuperFX GSU-2 Layer (Mode 3 8bpp 184x128, 112 colors, 0 per-splat cache misses):
;   - Phase 1: AETHERION (704-splat sculpted Cyber-Seraph Skull + Hinged Jaw + Hinged Wing-Blades)
;   - Transition: Live 3D Morph AETHERION -> SOLARIS WYRM + 112-color palette flip
;   - Phase 2: SOLARIS WYRM (704-splat sculpted Horned Solar Dragon Skull + Roaring Jaw + Wings)
; ============================================================================

lorom

; ---- WRAM Direct Page Variables ($00:0000..$00:00FF) ----
!TMP0         = $00
!TMP1         = $02
!TMP2         = $04
!TMP3         = $06
!VR_BUF_IDX   = $08
!IRQ_FLAG     = $0A
!NMI_FLAG     = $0C
!JOY_CUR      = $0E

; Telemetry ($0010..$0023 — read by verify_boss.py)
!TEL_VBLANKS  = $10
!TEL_FRAMES   = $12
!TEL_LASTVBL  = $14
!TEL_BOSS_HP  = $16     ; 0..96 (Phase 1: 96..49, Phase 2: 48..0)
!TEL_PHASE    = $18     ; 0=AETHERION, 1=MORPH, 2=SOLARIS WYRM, 3=DEFEATED
!TEL_MORPH_T  = $1A     ; 0..255
!TEL_SHATTER  = $1C     ; 0..255
!TEL_VISIBLE  = $1E
!TEL_FPS      = $20

!JOY_PREV     = $22
!JOY_NEW      = $24
!PREV_VBL     = $26
!RENDER_MODE  = $28
!SHIP_X       = $2A     ; 36..220
!SHIP_Y       = $2C     ; 138..188
!FIRE_CD      = $2E
!PLAYER_SH    = $30     ; 0..8
!INVULN_TMR   = $32
!BOSS_SX      = $34
!BOSS_SY      = $36
!BOSS_OX      = $38
!BOSS_OY      = $3A
!BOSS_OZ      = $3C
!BOSS_YAW     = $3E
!BOSS_PITCH   = $40
!BOSS_TICK    = $42
!ORBS_CD      = $44
!HIT_FLASH    = $46
!SHAKE_TMR    = $48
!BOOM_TMR     = $4A
!BOOM_X       = $4C
!BOOM_Y       = $4E
!PAL_SWAPPED  = $50
!PAL_REQ      = $52     ; 1=upload P1 112-col pal, 2=upload P2 112-col pal
!IN_DMA       = $54

; Dirty-rect VRAM double-buffer tracking ($5A..$8E)
!BUF_A_MINTX  = $5A
!BUF_A_MAXTX  = $5C
!BUF_B_MINTX  = $5E
!BUF_B_MAXTX  = $60
!DMA_MINTX    = $62
!DMA_NCOLS    = $64
!DMA_C1       = $66
!BUF_A_MINTY  = $68
!BUF_A_MAXTY  = $6A
!BUF_B_MINTY  = $6C
!BUF_B_MAXTY  = $6E
!DMA_MINTY    = $70
!DMA_NROWS    = $72
!DMA_COL_B    = $74
!DMA_TILES    = $76
!DMA_PENDING  = $78
!DMA_WRAM_PTR = $7A
!DMA_VRAM_ROW = $7C
!DMA_COL_CUR  = $7E
!DMA_COL_REM  = $80
!PEND_BUF_IDX = $82
!OAM_IDX      = $84
!OAM_HI_IDX   = $86
!NMI_T0       = $8A
!NMI_T1       = $8C
!NMI_T2       = $8E
!DMA_ACTIVE   = $AC     ; 1 while NMI is streaming WRAM $7F -> VRAM chunks in pure VBlank!

!SHIP_BANK    = $90     ; 0=center, 1=left, 2=right
!ROLL_TMR     = $92
!BOMB_CD      = $94
!HIT_LX       = $98
!HIT_LY       = $9A
!SKY_P2       = $A2
!BEAM_ON      = $A4
!RET_X        = $A6
!RET_Y        = $A8
!Q_CARVE      = $AA     ; 1 when 60fps NMI queued a laser chunk-carve for next GSU frame!
!Q_SHAT_ALL   = $AE     ; 1 when boss defeated -> trigger 864-splat 3D ballistic supernova!
!GLASS_MODE   = $B2     ; 0=opaque liquid-glass 208-col, 1=SNES hardware translucent ghost-glow!
!BOSS_OX_PREV = $B4     ; previous BOSS_OX for inertial tentacle wake drag!
!BG1_SCR_X    = $B6     ; 60 FPS smooth Lissajous hardware BG1 window X offset (-32..+32)
!BG1_SCR_Y    = $B8     ; 60 FPS smooth Lissajous hardware BG1 window Y offset (-20..+44)
!SWIM_T       = $BA     ; 60 FPS smooth Lissajous swim clock!
!RECOIL_Z     = $BC     ; 3D hit recoil flinch (+960 -> 0)
!NMI_T3       = $BE     ; scratch for HDMA Ch 5 liquid silk tentacle ripple
!VORTEX_VAL   = $C0     ; 0..255 -> 3D galaxy vortex dispersion / nebula condensation!
!VORTEX_MODE  = $C2     ; 0=normal, 1=intro condense, 2=ambush unravel, 3=ambush condense
!VORTEX_DONE  = $C4     ; bit0=P1 ambush done, bit1=P2 ambush done
!SAT_ANG      = $C6     ; 0..63 live 3D Saturn-ring orbit angle for 3 volumetric shield pods!
!CAM_ORBIT    = $C8     ; 0..255 player-controlled 360-deg Free-Orbit Camera (Q/E -> SNES L/R)!
!JIGGLE_TMR   = $CA     ; 14..0 gelatinous 3D hit shudder timer!
!DIVE_TMR     = $CC     ; periodic 75-deg headfirst 3D dive-bomb attack timer!
!CUR_CAMDIST  = $CE     ; dynamic V_CAMDIST (17800 hover <-> 13000 dive-bomb rush!)

; WRAM Tables ($7E:0D80..$7E:1C7F; stack grows down from $1FFF)
!OAM_BUF      = $0D80   ; 544 B ($0D80..$0F9F)
!OAM_HI       = $0F80
!ORBS_RAM     = $0FA0   ; 6 x 8B = 48B ($0FA0..$0FCF)
!SKY_P1_WRAM  = $1000   ; 272 B HDMA Ch 2 sky P1
!SKY_P2_WRAM  = $1110   ; 272 B HDMA Ch 2 sky P2
!HOFS_WRAM    = $1240   ; 61 B HDMA Ch 4 perspective X-parallax table ($1240..$127C)
!BG1_HOFS_WRAM = $1280  ; 52 B HDMA Ch 5 60fps liquid silk tentacle ripple on BG1HOFS ($1280..$12B3)
!SIN64_WRAM   = $12C0   ; 64 B smooth signed int8 sine LUT (-32..+32) in WRAM ($12C0..$12FF)!
!TRENCH_WRAM  = $1300   ; 8 x 128B = 1,024 B HDMA Ch 3 Axelay perspective Z-scroll!
!PAL_P1_WRAM  = $1700   ; 512 B Phase 1 full CGRAM (160 static + 48 live 60fps boss colors!)
!PAL_P2_WRAM  = $1900   ; 512 B Phase 2 full CGRAM (160 static + 48 live 60fps boss colors!)
!CYC_P1_WRAM  = $1B00   ; 192 B (3 x 64B doubled 60fps bioluminescent wave rings P1)
!CYC_P2_WRAM  = $1BC0   ; 192 B (3 x 64B doubled 60fps molten-solar wave rings P2)

; ---- SNES SuperFX LoROM Header ($00:FFB0..$00:FFFF) ----
org $00FFB0
    db "01"
    db "AFX2"
    db 0,0,0,0,0,0
    db $00
    db $06              ; 64 KB Expansion SRAM
    db $00, $00

org $00FFC0
    db "AETHER FX V2 3DGS    " ; 21-byte title
    db $20
    db $15              ; SuperFX + RAM + Battery
    db $08              ; 256 KB ROM
    db $00
    db $01              ; NTSC 60 Hz
    db $33
    db $00
    dw $0000, $FFFF     ; Patched by build.py

org $00FFE0
    dw $0000, $0000, EmptyHandler, EmptyHandler
    dw EmptyHandler, NmiVector, EmptyHandler, IrqVector
    dw $0000, $0000, EmptyHandler, EmptyHandler
    dw EmptyHandler, EmptyHandler, Reset, EmptyHandler

; ============================================================================
; Bank $00: 65816 Boot, Mode 3 8bpp Setup & Boss Game Loop
; ============================================================================
org $008000
arch 65816

EmptyHandler:
    rti

NmiVector:
    jml $7E0200

IrqVector:
    jml $7E0204

Reset:
    sei
    clc
    xce
    rep #$30
    ldx #$1FFF
    txs
    lda #$0000
    tcd
    sep #$20
    lda #$00
    pha
    plb

    ; Forced blank & PPU clear
    lda #$80 : sta $2100
    stz $4200 : stz $420B : stz $420C
    stz $2105 : stz $2106 : stz $2107 : stz $2108 : stz $2109
    stz $210B : stz $210C
    stz $212C : stz $212D : stz $2130 : stz $2131

    ; Zero Direct Page ($0000..$00FF)
    rep #$30
    ldx #$0000
.clr_dp:
    stz $0000,x
    inx : inx
    cpx #$0100 : bne .clr_dp

    ; Copy WRAM-resident NMI / V-IRQ / DMA / 60fps Combat code ($7E:0200..$7E:0AFF)
    rep #$30
    ldx #$0000
.cp_wram:
    lda.l WramCodeSrc,x
    sta.l $7E0200,x
    inx : inx
    cpx.w #WramCodeEnd-WramCodeSrc+1
    bcc .cp_wram

    ; Install SuperFX RON=1 hardware NMI ($0108) and IRQ ($010C) WRAM trampolines!
    sep #$20
    lda #$4C : sta $0108 : sta $010C
    rep #$20
    lda.w #$0200 : sta $0109
    lda.w #$0204 : sta $010D

    ; Clear 64 KB VRAM to 0
    sep #$20
    lda #$80 : sta $2115
    rep #$20
    stz $2116
    lda #$1809 : sta $4300
    lda.w #ZeroWord : sta $4302
    lda #$0000 : sta $4305
    sep #$20
    stz $4304
    lda #$01 : sta $420B

    ; Configure Mode 3: BG1=8bpp (184x128 112-color 3DGS), BG2=4bpp (Axelay 3D Trench)
    ; + Hardware Additive Color Math on OAM Pal 4..7 (glowing lasers, blooms & plasma orbs!)
    lda #$03 : sta $2105        ; Mode 3
    lda #$78 : sta $2107        ; BG1 map @ $7800
    lda #$7C : sta $2108        ; BG2 map @ $7C00
    lda #$70 : sta $210B        ; BG1 tiles @ $0000 (Buf A), BG2 tiles @ $7000
    lda #$03 : sta $2101        ; OAM tiles @ $6000, 8x8 / 16x16
    lda #$13 : sta $212C        ; Main screen: BG1 + BG2 + OBJ
    lda #$03 : sta $212D        ; Sub screen: BG1 + BG2 (addend for glowing OBJ Pal 4!)
    lda #$02 : sta $2130        ; CGWSEL: enable Subscreen color math everywhere
    lda #$10 : sta $2131        ; CGADSUB: ADD on OBJ Pal 4..7 only (OAM Pal 0 stays 100% solid!)

    ; Upload 512B initial CGRAM palette (Phase 1 AETHERION + BG2 Trench + OAM Pal 0 & Pal 4 Glow)
    stz $2121
    rep #$20
    lda #$2200 : sta $4300
    lda.w #PaletteP1Data : sta $4302
    lda.w #512 : sta $4305
    sep #$20
    stz $4304
    lda #$01 : sta $420B

    ; Upload BG2 4bpp Axelay Trench Tiles (512 B) -> VRAM $7000
    lda #$80 : sta $2115
    rep #$20
    lda #$7000 : sta $2116
    lda #$1801 : sta $4300
    lda.w #Bg2TilesData : sta $4302
    lda.w #512 : sta $4305
    sep #$20
    stz $4304
    lda #$01 : sta $420B

    ; Upload BG2 32x32 Trench Tilemap (2,048 B) -> VRAM $7C00
    rep #$20
    lda #$7C00 : sta $2116
    lda #$1801 : sta $4300
    lda.w #Bg2MapData : sta $4302
    lda.w #2048 : sta $4305
    sep #$20
    stz $4304
    lda #$01 : sta $420B

    ; Upload OAM 4bpp Sprite Tiles (4,096 B) -> VRAM $6000
    rep #$20
    lda #$6000 : sta $2116
    lda #$1801 : sta $4300
    lda.w #OamTilesData : sta $4302
    lda.w #4096 : sta $4305
    sep #$20
    stz $4304
    lda #$01 : sta $420B

    ; Build BG1 184x128 viewport tilemap @ $7800 (col 4..26, row 3..18 -> hovers right over horizon!)
    jsr InitBg1Tilemap

    ; Init GSU-2 registers (21.47 MHz, 8bpp 128px-tall column-major framebuffer @ $70:0400)
    sep #$20
    lda #$01 : sta $3039
    lda #$A0 : sta $3037
    lda #$01 : sta $3038
    lda #$03 : sta $303A        ; SCMR = 8bpp, 128px tall (RON=0, RAN=0)

    ; Zero GSU SRAM header ($70:0000..$70:01FF)
    rep #$30
    ldx #$0000
    lda #$0000
.clr_sram:
    sta.l $700000,x
    inx : inx
    cpx #$0200 : bne .clr_sram

    ; Copy Phase 1 & Phase 2 full 512B CGRAM (208 dedicated boss colors each!) -> WRAM ($1700 / $1900)
    ldx #$0000
.cp_bpals:
    lda.l PaletteP1Data,x
    sta.l $7E1700,x
    lda.l PaletteP2BossData,x
    sta.l $7E1900,x
    inx : inx
    cpx.w #512 : bne .cp_bpals

    ; Copy 384B 60 FPS Bioluminescent Cyclic Wave Rings -> WRAM ($1B00..$1C7F)
    ldx #$0000
.cp_cyc:
    lda.l CycPalData,x
    sta.l $7E1B00,x
    inx : inx
    cpx.w #384 : bne .cp_cyc

    ; Copy 64B Smooth Sine LUT -> WRAM ($12C0..$12FF) for 60 FPS Lissajous + HDMA Silk Wave!
    ldx #$0000
.cp_sin64:
    lda.l Sin64Data,x
    sta.l $7E12C0,x
    inx : inx
    cpx.w #64 : bne .cp_sin64

    ; Copy 52-band HDMA Sky Tables (544B -> WRAM $7E:1000) & 8-Phase Axelay Trench (1024B -> $7E:1300)
    ldx #$0000
.cp_sky:
    lda.l HdmaSkyData,x
    sta.l $7E1000,x
    inx : inx
    cpx.w #544 : bne .cp_sky

    ldx #$0000
.cp_tr:
    lda.l HdmaTrenchData,x
    sta.l $7E1300,x
    inx : inx
    cpx.w #1024 : bne .cp_tr

    ; Configure 4 WRAM HDMA Channels (enabled cleanly in VBlank NMI!):
    ;   Ch 2: Sky Gradient ($2121/$2122 Mode $03)
    ;   Ch 3: Axelay Perspective Trench Z-Scroll ($2110 Mode $02)
    ;   Ch 4: Perspective Banking X-Parallax ($210F Mode $02)
    ;   Ch 5: 60 FPS Smooth Glide + Liquid Silk Tentacle Undulation on BG1HOFS ($210D Mode $02)!
    sep #$20
    lda #$03 : sta $4320 : lda #$21 : sta $4321
    lda #$02 : sta $4330 : lda #$10 : sta $4331
    lda #$02 : sta $4340 : lda #$0F : sta $4341
    lda #$02 : sta $4350 : lda #$0D : sta $4351
    rep #$20
    lda.w #!SKY_P1_WRAM   : sta $4322
    lda.w #!TRENCH_WRAM   : sta $4332
    lda.w #!HOFS_WRAM     : sta $4342
    lda.w #!BG1_HOFS_WRAM : sta $4352
    sep #$20
    lda #$7E : sta $4324 : sta $4334 : sta $4344 : sta $4354

    jsr ResetBossState

    ; Build initial OAM & DMA while blanked
    jsl $7E0208
    rep #$20
    stz $2102
    lda #$0400 : sta $4300
    lda.w #!OAM_BUF : sta $4302
    lda.w #544 : sta $4305
    sep #$20
    lda #$7E : sta $4304
    lda #$01 : sta $420B

    ; Enable NMI + Auto-Joypad, unblank screen (HDMA Ch 2/3/4 enabled safely inside VBlank NMI!)
    lda $4210
    lda #$81 : sta $4200
    lda #$0F : sta $2100

; ============================================================================
; Main Loop: Boss AI/Hinged Joints -> Launch GSU-2 -> Stage Dirty WRAM -> DMA
; ============================================================================
MainLoop:
    rep #$20
    lda !TEL_VBLANKS : sta !PREV_VBL

    lda !JOY_NEW
    bit #$1000 : beq .no_rst    ; START -> reset
    jsr ResetBossState
.no_rst:
    lda !JOY_NEW
    bit #$0040 : beq .no_x      ; X -> toggle GAUS / PTS
    lda !RENDER_MODE : eor #$0001 : sta !RENDER_MODE
.no_x:
    lda !JOY_NEW
    bit #$2000 : beq .no_sel    ; SELECT (G key) -> toggle Solid Liquid-Glass / Hardware Translucent Ghost!
    lda !GLASS_MODE : eor #$0001 : sta !GLASS_MODE
.no_sel:
    stz !JOY_NEW

    ; 1. Advance Boss AI, Stately 3D Sway, Morph & Hinged Wing/Jaw Articulation
    jsr UpdateBossLogic

    ; 2. Pass Transform + 360-deg Free-Orbit Camera + 3D Satellites + Jelly Jiggle + Vortex to GSU SRAM
    rep #$20
    ; Player-controlled 360-deg Free-Orbit Camera (Q/E -> SNES L/R $0020/$0010)!
    lda !JOY_CUR : bit #$0020 : beq .no_orbl
    lda !CAM_ORBIT : sec : sbc.w #4 : and #$00FF : sta !CAM_ORBIT
.no_orbl:
    lda !JOY_CUR : bit #$0010 : beq .no_orbr
    lda !CAM_ORBIT : clc : adc.w #4 : and #$00FF : sta !CAM_ORBIT
.no_orbr:

    ; Interactive Yaw: ship orbit + 360-deg CAM_ORBIT + boss yaw!
    lda !SHIP_X : sec : sbc.w #128
    cmp #$8000 : ror a : cmp #$8000 : ror a
    clc : adc !BOSS_YAW : clc : adc !CAM_ORBIT : and #$00FF
    sta.l $700000               ; !V_YAW

    ; Interactive Pitch: flying UP/DOWN tilts 3D camera over crown or under hollow bell!
    lda !SHIP_Y : sec : sbc.w #158
    cmp #$8000 : ror a : cmp #$8000 : ror a
    clc : adc !BOSS_PITCH : and #$00FF
    sta.l $700002               ; !V_PITCH

    lda !CUR_CAMDIST : sta.l $700004 ; !V_CAMDIST (dynamic 17800 hover <-> 13000 headfirst 3D dive-bomb!)
    lda !TEL_MORPH_T : sta.l $700006 ; !V_MORPH_T
    lda !RENDER_MODE : sta.l $700048 ; !V_RMODE
    lda !VORTEX_VAL  : sta.l $70007E ; !V_VORTEX (3D nebula condensation / vortex ambush!)

    ; Update 3 Orbiting Volumetric Satellite Pods (tilted 3D Saturn ring @ $70:00C8, 120 deg apart!)
    inc !SAT_ANG
    lda !SAT_ANG : and #$003F : sta !TMP2 ; pod 1 angle
    stz !TMP3                             ; SRAM byte offset (0, 6, 12)
.sat_pos_lp:
    ; cos(a) * 288 -> SX_k (±9,216 sleek tight Saturn ring — shrinks dirty rect by ~35% for high FPS!)
    lda !TMP2 : clc : adc.w #16 : and #$003F : tax
    lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .sc_p : ora #$FF00
.sc_p:
    asl a : asl a : asl a : asl a : asl a : sta !TMP0 ; *32
    asl a : asl a : asl a : clc : adc !TMP0           ; *288
    ldx !TMP3 : sta.l $7000C8,x : inx : inx : stx !TMP3
    ; sin(a) -> SY_k = sin*96 + 800 & SZ_k = sin*288 (vivid front/back 3D occlusion!)
    lda !TMP2 : and #$003F : tax
    lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .ss_p : ora #$FF00
.ss_p:
    asl a : asl a : asl a : asl a : asl a : sta !TMP0 ; *32
    asl a : clc : adc !TMP0 : clc : adc.w #800        ; *96 + 800 -> SY_k
    ldx !TMP3 : sta.l $7000C8,x : inx : inx
    lda !TMP0 : asl a : asl a : asl a : clc : adc !TMP0 ; *288 -> SZ_k
    sta.l $7000C8,x : inx : inx : stx !TMP3
    lda !TMP2 : clc : adc.w #21 : and #$003F : sta !TMP2 ; +120 deg next pod!
    lda !TMP3 : cmp.w #18 : beq .sat_pos_done
    jmp .sat_pos_lp
.sat_pos_done:

    ; Keep BOSS_OX = 0 inside GSU framebuffer (ALL horizontal flight & ship parallax run at 60 FPS in BG1HOFS!)
    ; This keeps the double-buffer dirty rect razor-tight (~11x10 tiles -> 20-30 FPS locked!)
    lda #$0000 : sta.l $700050  ; !V_BOSS_OX = 0
    lda !BOSS_OY     : sta.l $700052
    lda !BOSS_OZ : clc : adc !RECOIL_Z : sta.l $700054
    lda !RECOIL_Z : beq .no_rec_d
    sec : sbc.w #112 : bpl .rec_ok
    lda #$0000
.rec_ok:
    sta !RECOIL_Z
.no_rec_d:

    ; Queued 3D Chunk-Carve & Full Defeat Supernova triggers (cleared once handed to GSU!)
    lda !HIT_LX : sta.l $700078
    lda !HIT_LY : sta.l $70007A
    lda !Q_CARVE : beq .no_qcarve
    sta.l $700008               ; !V_HIT_CARVE = 1
    stz !Q_CARVE
.no_qcarve:
    lda !Q_SHAT_ALL : beq .no_qshat
    sta.l $70007C               ; !V_SHAT_ALL = 1
    stz !Q_SHAT_ALL
.no_qshat:

    ; BIOLOGICAL ASYMMETRIC JET-STROKE + GELATINOUS 3D HIT JIGGLE + INERTIAL TENTACLE WAKE DRAG!
    ;   !V_BELL_RAD ($700068): snappy contraction + slow parachute glide + damped high-freq jelly jiggle on hit!
    lda !BOSS_TICK : asl a : clc : adc !BOSS_TICK : and #$007F
    asl a : tax
    lda.l BellStrokeLut,x
    sta !TMP0
    lda !JIGGLE_TMR : beq .no_jig
    dec !JIGGLE_TMR
    lda !JIGGLE_TMR : asl a : asl a : asl a : asl a : asl a : asl a : asl a : asl a ; *256
    sta !TMP1
    lda !JIGGLE_TMR : bit #$0001 : beq .jig_pos
    lda !TMP0 : sec : sbc !TMP1 : bra .jig_st
.jig_pos:
    lda !TMP0 : clc : adc !TMP1
.jig_st:
    sta !TMP0
.no_jig:
    lda !TMP0 : sta.l $700068   ; !V_BELL_RAD

    ;   !V_CORE_DY ($70006A): 90-deg lagging inner bioluminescent heart pulse!
    lda !BOSS_TICK : asl a : clc : adc !BOSS_TICK : clc : adc.w #28 : and #$007F
    asl a : tax
    lda.l BellSurgeLut,x
    sta.l $70006A               ; !V_CORE_DY

    ;   !V_TENT_W1/W2 ($70006C/$70006E): double-harmonic 3D S-wave + INERTIAL SWIM WAKE DRAG (-bg1_vx)!
    lda !BOSS_OX_PREV : sec : sbc !BG1_SCR_X ; -bg1_vx (60fps glide velocity!)
    asl a : asl a : asl a : asl a : asl a : asl a : asl a : sta !TMP0
    lda !BG1_SCR_X : sta !BOSS_OX_PREV

    lda !BOSS_TICK : asl a : asl a : and #$007F
    jsr LookupBossWave
    xba : clc : adc !TMP0       ; sinusoidal S-wave + inertial velocity wake drag!
    sta.l $70006C               ; !V_TENT_W1
    lda !BOSS_TICK : asl a : asl a : clc : adc.w #32 : and #$007F
    jsr LookupBossWave
    xba : sta.l $70006E         ; !V_TENT_W2 (90-deg helical 3D curl!)

    ; 3. Launch GSU-2 (RON=1, RAN=1) from WRAM while previous frame DMAs in parallel!
    jsl $7E020C

    ; 4. Read back visible splats & live detached chunk count, stage dirty 2D rect -> WRAM $7F
    rep #$20
    lda.l $70000C : sta !TEL_VISIBLE
    lda.l $700060 : sta !TEL_SHATTER ; live total blasted/flying 3DGS chunks!
    jsr StageDirtyRectToWram

    ; 5. Update FPS telemetry
    rep #$20
    lda !TEL_VBLANKS : sec : sbc !PREV_VBL
    bne .nz_dt : lda #$0001
.nz_dt:
    sta !TEL_LASTVBL
    sep #$20
    lda #60 : sta $4204 : stz $4205
    lda !TEL_LASTVBL : sta $4206
    nop : nop : nop : nop : nop : nop : nop : nop
    rep #$20
    lda $4214 : sta !TEL_FPS

    jmp MainLoop

; ============================================================================
; ResetBossState: Reset to Phase 1 (AETHERION), full HP (24) & Shield (8)
; ============================================================================
ResetBossState:
    rep #$30
    lda.w #96  : sta !TEL_BOSS_HP
    stz !TEL_PHASE
    stz !TEL_MORPH_T
    stz !TEL_SHATTER
    stz !HIT_FLASH
    stz !SHAKE_TMR
    stz !BOOM_TMR
    stz !PAL_SWAPPED
    stz !SKY_P2
    stz !BEAM_ON
    stz !Q_CARVE
    stz !Q_SHAT_ALL
    lda #$0000
    sta.l $70000A               ; !V_BOSS_INIT = 0 -> reload intact AURELIA-9 into SRAM!
    sta.l $700008               ; !V_HIT_CARVE = 0
    sta.l $70007C               ; !V_SHAT_ALL  = 0
    lda.w #1   : sta !PAL_REQ

    lda.w #144 : sta !SHIP_X
    lda.w #168 : sta !SHIP_Y
    lda.w #128 : sta !RET_X
    lda.w #96  : sta !RET_Y
    lda.w #8   : sta !PLAYER_SH
    stz !INVULN_TMR : stz !FIRE_CD : stz !SHIP_BANK : stz !ROLL_TMR : stz !BOMB_CD
    stz !HIT_LX : stz !HIT_LY
    lda.w #42  : sta !ORBS_CD

    lda.w #124 : sta !BOSS_SX
    lda.w #88  : sta !BOSS_SY
    stz !BOSS_OX : stz !BOSS_OY : stz !BOSS_OZ
    stz !BOSS_OX_PREV : stz !BG1_SCR_X : stz !BG1_SCR_Y : stz !SWIM_T : stz !RECOIL_Z
    stz !BOSS_YAW : stz !BOSS_PITCH : stz !BOSS_TICK
    stz !SAT_ANG : stz !CAM_ORBIT : stz !JIGGLE_TMR : stz !DIVE_TMR : stz !VORTEX_DONE
    lda.w #200   : sta !VORTEX_VAL  ; Dramatic 3D Nebula-to-Jellyfish Galaxy Condensation Intro!
    lda.w #1     : sta !VORTEX_MODE
    lda.w #17800 : sta !CUR_CAMDIST

    ; Full 184x128 clear on reset (23 cols x 16 rows)
    lda.w #0  : sta.l $700096
    lda.w #22 : sta.l $700098
    lda.w #0  : sta.l $70009A
    lda.w #15 : sta.l $70009C

    lda.w #23 : sta !BUF_A_MINTX : sta !BUF_B_MINTX
    lda.w #$FFFF : sta !BUF_A_MAXTX : sta !BUF_B_MAXTX
    lda.w #16 : sta !BUF_A_MINTY : sta !BUF_B_MINTY
    lda.w #$FFFF : sta !BUF_A_MAXTY : sta !BUF_B_MAXTY
    stz !DMA_PENDING : stz !DMA_ACTIVE : stz !VR_BUF_IDX

    ldx #$0000
    lda #$0000
.clr_o:
    sta.w !ORBS_RAM,x
    inx : inx
    cpx.w #48 : bne .clr_o
    rts

; ============================================================================
; UpdateBossLogic: Stately 3D Sway, Phase 1 -> Live 3D Morph -> Phase 2 -> Death
; ============================================================================
UpdateBossLogic:
    rep #$30
    inc !BOSS_TICK
    lda !TEL_PHASE
    beq .ph_p1
    cmp.w #1 : bne + : jmp .ph_morph : +
    cmp.w #2 : bne + : jmp .ph_p2 : +
    jmp .ph_dead

.ph_p1:
    lda !TEL_BOSS_HP : cmp.w #49 : bcs .p1_move
    lda.w #1 : sta !TEL_PHASE
    ldx #$0000
.clr_o1:
    stz.w !ORBS_RAM,x
    txa : clc : adc.w #8 : tax
    cpx.w #48 : bne .clr_o1
    jmp .ph_morph
.p1_move:
    ; 0. Handle 3D Nebula Condensation Intro (mode 1) & Mid-Fight Vortex Ambush (modes 2 & 3)!
    lda !VORTEX_MODE : beq .p1_chk_ambush
    cmp.w #1 : beq .p1_v_cond
    cmp.w #2 : beq .p1_v_unrav
.p1_v_cond:
    lda !BOSS_YAW : clc : adc.w #7 : and #$00FF : sta !BOSS_YAW
    lda !VORTEX_VAL : sec : sbc.w #9 : bpl .p1_vc_ok
    lda #$0000 : sta !VORTEX_VAL : stz !VORTEX_MODE : bra .p1_chk_ambush
.p1_vc_ok:
    sta !VORTEX_VAL : rts
.p1_v_unrav:
    lda !BOSS_YAW : clc : adc.w #10 : and #$00FF : sta !BOSS_YAW
    lda !VORTEX_VAL : clc : adc.w #14 : cmp.w #186 : bcc .p1_vu_ok
    lda.w #186 : sta !VORTEX_VAL
    lda.w #3   : sta !VORTEX_MODE ; whip across screen & re-condense!
    lda !SWIM_T : clc : adc.w #128 : sta !SWIM_T
    rts
.p1_vu_ok:
    sta !VORTEX_VAL : rts

.p1_chk_ambush:
    ; Trigger dramatic mid-Phase-1 3D Vortex Teleport Ambush once HP drops <= 72!
    lda !VORTEX_DONE : bit #$0001 : bne .p1_normal
    lda !TEL_BOSS_HP : cmp.w #73 : bcs .p1_normal
    lda !VORTEX_DONE : ora #$0001 : sta !VORTEX_DONE
    lda.w #2 : sta !VORTEX_MODE : stz !DIVE_TMR : rts

.p1_normal:
    ; Graceful tilted 3D biological swimming + Periodic 75-deg Headfirst 3D Dive-Bomb Attack!
    lda !SWIM_T : lsr a : lsr a : lsr a : clc : adc.w #16 : and #$003F
    tax : lda.l Sin64Data,x : and #$00FF
    bit #$0080 : beq .p1_yp : ora #$FF00
.p1_yp:
    pha
    cmp #$8000 : ror a : and #$00FF : sta !BOSS_YAW ; banks smoothly into horizontal turn!
    pla
    asl a : asl a : asl a : asl a : sta !TMP0 ; *16
    asl a : clc : adc !TMP0 : sta !BOSS_OX    ; *48 (±1536 smooth in-canvas glide -> total X sweep ~54..198!)

    ; Periodic 75-deg Headfirst Dive-Bomb every 112 GSU ticks (lasts 36 ticks: pitches -65 deg & plunges close!)
    lda !DIVE_TMR : bne .p1_diving
    lda !BOSS_TICK : and #$007F : cmp.w #72 : bne .p1_hover
    lda.w #36 : sta !DIVE_TMR
.p1_diving:
    dec !DIVE_TMR
    lda !DIVE_TMR : cmp.w #18 : bcc .p1_dive_up
    ; Plunging headfirst toward cockpit (pitch -> -44 = -62 deg, camdist -> 13200!)
    lda !CUR_CAMDIST : sec : sbc.w #260 : cmp.w #13200 : bcs .p1_cd1 : lda.w #13200
.p1_cd1:
    sta !CUR_CAMDIST
    lda.w #212 : sta !BOSS_PITCH ; -44 (-62 deg headfirst crown aimed right at your windshield!)
    bra .p1_dive_tail
.p1_dive_up:
    ; Pulling gracefully back up into deep space!
    lda !CUR_CAMDIST : clc : adc.w #260 : cmp.w #17800 : bcc .p1_cd2 : lda.w #17800
.p1_cd2:
    sta !CUR_CAMDIST
    lda.w #16 : sta !BOSS_PITCH  ; flares back up revealing dark hollow inner bowl!
.p1_dive_tail:
    stz !BOSS_OZ
    lda.w #380 : sta !BOSS_OY
    rts

.p1_hover:
    lda.w #17800 : sta !CUR_CAMDIST
    ; Smooth 3D depth swoop closer toward cockpit & gliding back!
    lda !BOSS_TICK : clc : adc.w #20 : and #$007F
    jsr LookupBossWave
    asl a : asl a : asl a : asl a : asl a : asl a ; -2048..+1984 dramatic 3D swoop!
    clc : adc.w #100 : sta !BOSS_OZ

    ; Tilted 3/4 pitch (-6..+22 -> -8..+31 deg, lets you peer right into the hollow glowing bell!)
    lda !BOSS_TICK : and #$007F
    jsr LookupBossWave
    cmp #$8000 : ror a : cmp #$8000 : ror a ; -8..+7
    clc : adc.w #10 : and #$00FF : sta !BOSS_PITCH

    ; Coupled vertical propulsion lift right after each snappy bell contraction!
    lda !BOSS_TICK : asl a : clc : adc !BOSS_TICK : and #$007F
    asl a : tax
    lda.l BellSurgeLut,x
    clc : adc.w #380 : sta !BOSS_OY
    rts

.ph_morph:
    stz !VORTEX_VAL : stz !VORTEX_MODE : stz !DIVE_TMR
    lda.w #17800 : sta !CUR_CAMDIST
    stz !BOSS_OX : stz !BOSS_OY : stz !BOSS_OZ
    lda.w #124 : sta !BOSS_SX
    lda.w #88  : sta !BOSS_SY
    lda !BOSS_YAW : clc : adc.w #5 : and #$00FF : sta !BOSS_YAW
    lda !TEL_MORPH_T : clc : adc.w #14
    cmp.w #255 : bcc .m_set
    lda.w #255 : sta !TEL_MORPH_T
    lda.w #2   : sta !TEL_PHASE
    lda.w #1   : sta !SKY_P2
    lda.w #2   : sta !PAL_REQ
    lda #$0000 : sta.l $70000A  ; !V_BOSS_INIT = 0 -> load intact SOLARIS SERAPH into SRAM!
    rts
.m_set:
    sta !TEL_MORPH_T
    cmp.w #114 : bcc .m_done
    lda !PAL_SWAPPED : bne .m_done
    lda.w #1 : sta !PAL_SWAPPED : sta !SKY_P2
    lda.w #2 : sta !PAL_REQ
.m_done:
    rts

.ph_p2:
    lda !TEL_BOSS_HP : bne .p2_move
    lda.w #3 : sta !TEL_PHASE
    lda.w #1 : sta !Q_SHAT_ALL  ; Blast ALL remaining 3DGS splats into a ballistic supernova!
    ldx #$0000
.clr_o2:
    stz.w !ORBS_RAM,x
    txa : clc : adc.w #8 : tax
    cpx.w #48 : bne .clr_o2
    rts
.p2_move:
    lda !BOSS_TICK : and #$007F
    jsr LookupBossWave
    pha
    cmp #$8000 : ror a : and #$00FF : sta !BOSS_YAW
    pla
    asl a : asl a : asl a : asl a : asl a : sta !BOSS_OX
    lda !BOSS_OX : cmp #$8000 : ror a : cmp #$8000 : ror a
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a
    cmp #$8000 : ror a : cmp #$8000 : ror a
    clc : adc.w #124 : sta !BOSS_SX

    lda !BOSS_TICK : clc : adc.w #40 : and #$007F
    jsr LookupBossWave
    asl a : asl a : asl a : asl a : asl a : asl a
    clc : adc.w #300 : sta !BOSS_OZ

    lda !BOSS_TICK : clc : adc.w #16 : and #$007F
    jsr LookupBossWave
    pha
    cmp #$8000 : ror a : cmp #$8000 : ror a : and #$00FF : sta !BOSS_PITCH
    pla
    asl a : asl a : asl a : asl a : clc : adc.w #220 : sta !BOSS_OY
    lda.w #86 : sta !BOSS_SY
    rts

.ph_dead:
    lda !BOSS_YAW : clc : adc.w #3 : and #$00FF : sta !BOSS_YAW
    rts

LookupBossWave:
    and #$007F
    cmp.w #64 : bcc .lw_up
    eor #$FFFF : inc a : clc : adc.w #127
.lw_up:
    sec : sbc.w #32
    rts

; ============================================================================
; StageDirtyRectToWram: Copy 2D dirty-rect columns (184x128 8bpp $0400/col) -> WRAM $7F
; ============================================================================
StageDirtyRectToWram:
    rep #$30
    lda.l $700096 : sta !TMP0
    lda.l $700098 : sta !TMP1
    lda.l $70009A : sta !TMP2
    lda.l $70009C : sta !TMP3

    lda !VR_BUF_IDX : bne .st_buf_b

    lda !BUF_A_MINTX : cmp !TMP0 : bcs .ua_x0
    sta !DMA_MINTX : bra .ua_x1
.ua_x0: lda !TMP0 : sta !DMA_MINTX
.ua_x1:
    lda !BUF_A_MAXTX : cmp !TMP1 : bpl .ua_x2
    lda !TMP1
.ua_x2:
    sec : sbc !DMA_MINTX : bpl .ua_x2_ok
    jmp .st_empty
.ua_x2_ok:
    inc a : sta !DMA_NCOLS

    lda !BUF_A_MINTY : cmp !TMP2 : bcs .ua_y0
    sta !DMA_MINTY : bra .ua_y1
.ua_y0: lda !TMP2 : sta !DMA_MINTY
.ua_y1:
    lda !BUF_A_MAXTY : cmp !TMP3 : bpl .ua_y2
    lda !TMP3
.ua_y2:
    sec : sbc !DMA_MINTY : bmi .st_empty
    inc a : sta !DMA_NROWS

    lda !TMP0 : sta !BUF_A_MINTX : lda !TMP1 : sta !BUF_A_MAXTX
    lda !TMP2 : sta !BUF_A_MINTY : lda !TMP3 : sta !BUF_A_MAXTY
    lda #$0000 : sta !DMA_VRAM_ROW
    bra .st_copy

.st_buf_b:
    lda !BUF_B_MINTX : cmp !TMP0 : bcs .ub_x0
    sta !DMA_MINTX : bra .ub_x1
.ub_x0: lda !TMP0 : sta !DMA_MINTX
.ub_x1:
    lda !BUF_B_MAXTX : cmp !TMP1 : bpl .ub_x2
    lda !TMP1
.ub_x2:
    sec : sbc !DMA_MINTX : bmi .st_empty
    inc a : sta !DMA_NCOLS

    lda !BUF_B_MINTY : cmp !TMP2 : bcs .ub_y0
    sta !DMA_MINTY : bra .ub_y1
.ub_y0: lda !TMP2 : sta !DMA_MINTY
.ub_y1:
    lda !BUF_B_MAXTY : cmp !TMP3 : bpl .ub_y2
    lda !TMP3
.ub_y2:
    sec : sbc !DMA_MINTY : bmi .st_empty
    inc a : sta !DMA_NROWS

    lda !TMP0 : sta !BUF_B_MINTX : lda !TMP1 : sta !BUF_B_MAXTX
    lda !TMP2 : sta !BUF_B_MINTY : lda !TMP3 : sta !BUF_B_MAXTY
    lda #$3000 : sta !DMA_VRAM_ROW
    bra .st_copy

.st_empty:
    stz !DMA_TILES : jmp .st_arm

.st_copy:
    ; 8bpp: 32 words/tile, 64 bytes/tile, $0400 bytes/col!
    lda !DMA_MINTY
    asl a : asl a : asl a : asl a : asl a
    clc : adc !DMA_VRAM_ROW : sta !DMA_VRAM_ROW

    lda !DMA_NROWS
    asl a : asl a : asl a : asl a : asl a : asl a
    sta !DMA_COL_B

    sep #$20
    lda !DMA_NCOLS : sta $4202
    lda !DMA_NROWS : sta $4203
    nop : nop : nop : nop
    rep #$20
    lda $4216 : sta !DMA_TILES

    lda !DMA_MINTY
    asl a : asl a : asl a : asl a : asl a : asl a
    sta !TMP0

    lda !DMA_MINTX
    xba : asl a : asl a         ; col * $0400
    clc : adc #$0400 : adc !TMP0
    sta !TMP2

    sep #$20
    stz $2181 : stz $2182
    lda #$01 : sta $2183

    rep #$20
    lda !DMA_NCOLS : sta !TMP1
.cp_col_lp:
    lda #$8000 : sta $4300
    lda !TMP2  : sta $4302
    lda !DMA_COL_B : sta $4305
    sep #$20
    lda #$70 : sta $4304
    lda #$01 : sta $420B
    rep #$20
    lda !TMP2 : clc : adc #$0400 : sta !TMP2
    dec !TMP1 : bne .cp_col_lp

.st_arm:
    rep #$20
    lda !VR_BUF_IDX : sta !PEND_BUF_IDX
    eor #$0001 : sta !VR_BUF_IDX
    lda #$0001 : sta !DMA_PENDING
    rts

; ============================================================================
; InitBg1Tilemap: 184x128 8bpp viewport @ (col 4..26, row 3..18), prio 1!
; Hovers right above the y=136 glowing horizon so the boss overlaps the 3D trench!
; ============================================================================
InitBg1Tilemap:
    sep #$20
    lda #$80 : sta $2115
    rep #$30
    lda #$7800 : sta $2116
    ldy #$0000
.bg1_row:
    ldx #$0000
.bg1_col:
    cpy.w #3  : bcc .bg1_blank
    cpy.w #19 : bcs .bg1_blank
    cpx.w #4  : bcc .bg1_blank
    cpx.w #27 : bcs .bg1_blank
    txa : sec : sbc.w #4
    asl a : asl a : asl a : asl a ; (col - 4) * 16
    sta !TMP0
    tya : sec : sbc.w #3
    clc : adc !TMP0
    ora #$2000                  ; priority 1 (in front of BG2 3D trench!)
    sta $2118
    bra .bg1_next
.bg1_blank:
    lda #$0170                  ; zeroed transparent tile 368 ($2E00 / $5E00)
    sta $2118
.bg1_next:
    inx : cpx.w #32 : bne .bg1_col
    iny : cpy.w #32 : bne .bg1_row
    rts

; ============================================================================
; WRAM-RESIDENT CODE ($7E:0200..$7E:0AFF) — 60 FPS Combat + 3x HDMA + Zero-Flicker DMA
; ============================================================================
WramCodeSrc:
base $0200

WramNmiEntry:
    jmp WramNmiHandler : nop    ; $0200..$0203
WramIrqEntry:
    jmp WramIrqHandler : nop    ; $0204..$0207
WramBuildOamEntry:
    jsr WramBuildOam : rtl      ; $0208..$020B
WramRunGsuEntry:
    jsr WramRunGsuAndDma : rtl  ; $020C..$020F

WramNmiHandler:
    rep #$30
    pha : phx : phy : phb : phd
    lda #$0000 : tcd
    sep #$20
    lda #$00 : pha : plb
    lda $4210

    ; 1. 60 FPS SMOOTH LISSAJOUS HARDWARE WINDOW FLIGHT (BG1_SCR_X/Y -> ZERO wrap, ZERO GSU cost!)
    rep #$20
    inc !SWIM_T
    lda !TEL_PHASE : beq .sw_run
    cmp.w #2 : beq .sw_run
    cmp.w #1 : bne .sw_done
    ; Phase 1 Morph: glide smoothly back to dead-center (0, 0) at 1 px/VBlank!
    lda !BG1_SCR_X : beq .sw_my : bpl .sw_mxn
    inc !BG1_SCR_X : bra .sw_my
.sw_mxn: dec !BG1_SCR_X
.sw_my:
    lda !BG1_SCR_Y : beq .sw_done : bpl .sw_myn
    inc !BG1_SCR_Y : bra .sw_done
.sw_myn: dec !BG1_SCR_Y
    bra .sw_done
.sw_run:
    ; X: smooth 60 FPS sine sweep (-32..+32 px) + subtle ship parallax -> zero wrap-around, zero dirty-rect bloat!
    lda !SWIM_T : lsr a : lsr a : lsr a : and #$003F : tax
    lda.w !SIN64_WRAM,x : and #$00FF
    bit #$0080 : beq .sw_xp : ora #$FF00
.sw_xp:
    sta !BG1_SCR_X
    ; Y: 2:1 figure-8 Lissajous vertical swoop (-24..+24 px -> soars high into stars & kisses glowing horizon!)
    lda !SWIM_T : lsr a : lsr a : and #$003F : tax
    lda.w !SIN64_WRAM,x : and #$00FF
    bit #$0080 : beq .sw_yp : ora #$FF00
.sw_yp:
    sta !NMI_T0
    cmp #$8000 : ror a : cmp #$8000 : ror a ; sin / 4
    eor #$FFFF : inc a : clc : adc !NMI_T0  ; sin * 3/4 (-24..+24 px, zero wrap-around!)
    sta !BG1_SCR_Y
.sw_done:
    ; Sync live 60 FPS screen center (BOSS_SX, BOSS_SY) directly with hardware BG1 window!
    lda.w #124 : clc : adc !BG1_SCR_X : sta !BOSS_SX
    lda.w #84  : clc : adc !BG1_SCR_Y : sta !BOSS_SY

    ; Write hardware BG1VOFS ($210E = -BG1_SCR_Y) for butter-smooth 60 FPS vertical flight!
    lda #$0000 : sec : sbc !BG1_SCR_Y
    sep #$20
    sta $210E : xba : sta $210E

    ; 2. DO ALL PPU DMAs FIRST AT SCANLINE 225 (PURE VBLANK, ZERO DROPPED COLUMNS EVER!)
    lda !IN_DMA : beq + : jmp .skip_oam : +

    ; 2a. Swap full 512B CGRAM (208 dedicated Mode 3 boss colors!) if requested!
    lda !PAL_REQ : beq .do_cyc_pal
    stz !PAL_REQ
    cmp #$02 : beq .up_p2
    ldx.w #!PAL_P1_WRAM : bra .do_pal
.up_p2:
    ldx.w #!PAL_P2_WRAM
.do_pal:
    stz $2121
    rep #$20
    lda #$2200 : sta $4310
    stx $4312
    lda.w #512 : sta $4315
    sep #$20
    lda #$7E : sta $4314
    lda #$02 : sta $420B
    jmp .no_pal_swap

.do_cyc_pal:
    ; 2a-bis. Electric White-Aqua Bioluminescent Hit Flash (4 VBlanks) OR 60 FPS 3-Ring Wave Cycling!
    lda !HIT_FLASH : beq .do_3ring
    dec !HIT_FLASH
    lda #208 : sta $2121
    ldx.w #32
.hf_lp:
    lda #$FF : sta $2122 : lda #$7F : sta $2122 ; blinding electric aqua-white vein shockwave!
    dex : bne .hf_lp
    jmp .no_pal_swap
.do_3ring:
    ; 2a-bis. 60 FPS LIVE BIOLUMINESCENT PALETTE CYCLING (3 x 32B = 96B -> 0.58 scanlines, 0 GSU cost!)
    ;   Ring 1 (CGRAM 208..223): Aqua-White plasma cascading DOWN 8 dome meridian veins!
    ;   Ring 2 (CGRAM 224..239): Neon Magenta-Cyan comb-jelly wave shimmering around 360-deg rim & heart!
    ;   Ring 3 (CGRAM 240..255): Electric Gold-Cyan-Pink glow beads cascading down hair-thin filaments!
    rep #$20
    lda !SKY_P2 : beq .cyc_p1
    lda.w #!CYC_P2_WRAM : bra .cyc_go
.cyc_p1:
    lda.w #!CYC_P1_WRAM
.cyc_go:
    sta !NMI_T0                 ; base WRAM ptr for Ring 1 (+64 = Ring 2, +128 = Ring 3)
    lda #$2200 : sta $4310
    sep #$20
    lda #$7E : sta $4314

    ; Ring 1 (CGRAM 208, downward cascade every 2 VBlanks)
    lda #208 : sta $2121
    rep #$20
    lda !TEL_VBLANKS : and #$001E : eor #$001E ; reverse -> flows DOWN crown -> rim!
    clc : adc !NMI_T0 : sta $4312
    lda.w #32 : sta $4315
    sep #$20
    lda #$02 : sta $420B

    ; Ring 2 (CGRAM 224, circular shimmer around 360-deg scalloped rim)
    lda #224 : sta $2121
    rep #$20
    lda !TEL_VBLANKS : and #$001E
    clc : adc !NMI_T0 : clc : adc.w #64 : sta $4312
    lda.w #32 : sta $4315
    sep #$20
    lda #$02 : sta $420B

    ; Ring 3 (CGRAM 240, fast 60 FPS downward sparkle cascade on delicate outer filaments!)
    lda #240 : sta $2121
    rep #$20
    lda !TEL_VBLANKS : asl a : and #$001E : eor #$001E
    clc : adc !NMI_T0 : clc : adc.w #128 : sta $4312
    lda.w #32 : sta $4315
    sep #$20
    lda #$02 : sta $420B
.no_pal_swap:

    ; Live Hardware Translucent Ghost-Glass Toggle (SELECT / G key!)
    sep #$20
    lda !GLASS_MODE : beq .gl_solid
    lda #$02 : sta $212D        ; Sub screen = BG2 + Backdrop only (stars & horizon shine through BG1!)
    lda #$11 : sta $2131        ; ADD color math on BG1 jellyfish + OAM Pal 4 lasers!
    bra .gl_done
.gl_solid:
    lda #$03 : sta $212D        ; Standard solid 208-col liquid glass BG1 + additive OAM Pal 4!
    lda #$10 : sta $2131
.gl_done:

    ; 2b. DMA 544B OAM shadow buffer -> OAM on Channel 1 (~3.2 scanlines!)
    rep #$20
    stz $2102
    lda #$0400 : sta $4310
    lda.w #!OAM_BUF : sta $4312
    lda.w #544 : sta $4315
    sep #$20
    lda #$7E : sta $4314
    lda #$02 : sta $420B

    ; 2c. HIGH-THROUGHPUT 4,800 B ($12C0) PURE-VBLANK DMA (4..8 cols/VBlank, 0 dropped cols, 0 black bars!)
    ;     Finishes by ~line 258.7 -> Ch 2/3/4/5 HDMA armed by ~line 259.3 BEFORE scanline 0!
    rep #$20
    lda !DMA_ACTIVE : beq .no_vram_dma
    lda !DMA_TILES : beq .nmi_flip
    lda.w #$12C0 : sta !NMI_T3  ; 4,800 B safe pure-VBlank budget (~28.9 scanlines!)
.vram_bud_lp:
    lda !DMA_C1 : beq .nmi_flip
    lda !NMI_T3 : sec : sbc !DMA_COL_B : bmi .no_vram_dma
    sta !NMI_T3
    lda.w #1 : jsr WramDmaDirtyCols
    dec !DMA_C1 : bne .vram_bud_lp
.nmi_flip:
    sep #$20
    lda !PEND_BUF_IDX : bne .nmi_sh_b
    lda #$70 : bra .nmi_set_bg
.nmi_sh_b:
    lda #$73
.nmi_set_bg:
    sta $210B
    rep #$20
    inc !TEL_FRAMES
    stz !DMA_ACTIVE
.no_vram_dma:

    ; 3. Arm ALL 4 WRAM HDMA Channels BEFORE line 0, then fill below-horizon/below-bell bands cleanly!
    rep #$20
    lda !SKY_P2 : beq .sky_1
    lda.w #!SKY_P2_WRAM : bra .sky_st
.sky_1:
    lda.w #!SKY_P1_WRAM
.sky_st:
    sta $4322

    lda !TEL_VBLANKS : lsr a : and #$0007
    xba : lsr a
    clc : adc.w #!TRENCH_WRAM : sta $4332

    ; Write line-0 entry for Ch 4 (BG2HOFS sky) & Ch 5 (BG1HOFS solid dome) FIRST, then enable $420C!
    lda !SHIP_X : sec : sbc.w #128
    cmp #$8000 : ror a : cmp #$8000 : ror a
    sta !NMI_T2
    sep #$20
    lda #127      : sta.w !HOFS_WRAM+0
    lda !NMI_T2   : sta.w !HOFS_WRAM+1
    lda !NMI_T2+1 : sta.w !HOFS_WRAM+2
    lda #9        : sta.w !HOFS_WRAM+3
    lda !NMI_T2   : sta.w !HOFS_WRAM+4
    lda !NMI_T2+1 : sta.w !HOFS_WRAM+5
    rep #$20
    lda #$0000 : sec : sbc !BG1_SCR_X : sta !NMI_T0
    lda !SHAKE_TMR : beq .b1_nsh
    dec !SHAKE_TMR
    and #$0001 : beq .b1_shn
    lda !NMI_T0 : inc a : inc a : sta !NMI_T0 : bra .b1_nsh
.b1_shn:
    lda !NMI_T0 : dec a : dec a : sta !NMI_T0
.b1_nsh:
    lda !BOSS_SY : clc : adc.w #8
    cmp.w #127 : bcc .b1_cok : lda.w #127
.b1_cok:
    cmp.w #24 : bcs .b1_cmin : lda.w #24
.b1_cmin:
    sep #$20
    sta.w !BG1_HOFS_WRAM+0
    lda !NMI_T0   : sta.w !BG1_HOFS_WRAM+1
    lda !NMI_T0+1 : sta.w !BG1_HOFS_WRAM+2

    ; ARM ALL 4 HDMA CHANNELS RIGHT HERE (BEFORE scanline 0 -> guaranteed hardware init!)
    lda #$3C : sta $420C

    ; Now safely build lower-screen bands (Ch 5 not read until ~line 80, Ch 4 not read until line 136!)
    rep #$20
    lda !TEL_VBLANKS : asl a : sta !NMI_T1
    ldx #$0003
    ldy #$0000
.b1w_lp:
    phx
    lda !NMI_T1 : and #$003F : tax
    lda.w !SIN64_WRAM,x : and #$00FF
    bit #$0080 : beq .b1w_p : ora #$FF00
.b1w_p:
    cpy.w #4 : bcc .b1w_s4
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : bra .b1w_add
.b1w_s4:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a
.b1w_add:
    clc : adc !NMI_T0 : sta !NMI_T2
    plx
    sep #$20
    lda #4        : sta.w !BG1_HOFS_WRAM,x : inx
    lda !NMI_T2   : sta.w !BG1_HOFS_WRAM,x : inx
    lda !NMI_T2+1 : sta.w !BG1_HOFS_WRAM,x : inx
    rep #$20
    lda !NMI_T1 : sec : sbc.w #5 : sta !NMI_T1
    iny : cpy.w #16 : bne .b1w_lp
    sep #$20
    stz.w !BG1_HOFS_WRAM,x

    rep #$20
    lda !SHIP_X : sec : sbc.w #128
    asl a : asl a : asl a : asl a : sta !NMI_T0
    lda !SHIP_X : sec : sbc.w #128
    cmp #$8000 : ror a : cmp #$8000 : ror a
    xba : and #$FF00 : sta !NMI_T1
    ldx #$0006
    ldy #$0012
.hofs_lp:
    lda !NMI_T1 : clc : adc !NMI_T0 : sta !NMI_T1
    xba : and #$00FF
    bit #$0080 : beq .hp_pos
    ora #$FF00
.hp_pos:
    sta !NMI_T2
    sep #$20
    lda #4 : sta.w !HOFS_WRAM,x : inx
    lda !NMI_T2 : sta.w !HOFS_WRAM,x : inx
    lda !NMI_T2+1 : sta.w !HOFS_WRAM,x : inx
    rep #$20
    dey : bne .hofs_lp
    sep #$20
    stz.w !HOFS_WRAM,x
.skip_oam:

    ; 4. Read SNES Joypad 1 ($4218)
.wait_joy:
    lda $4212 : and #$01 : bne .wait_joy
    rep #$20
    lda $4218 : sta !JOY_CUR
    lda !JOY_PREV : eor #$FFFF : and !JOY_CUR
    ora !JOY_NEW : sta !JOY_NEW
    lda !JOY_CUR : sta !JOY_PREV

    inc !TEL_VBLANKS
    lda #$0001 : sta !NMI_FLAG

    ; 5. 60 FPS Banking Starfighter Flight (2 px/VBlank) + Barrel Roll (L/R) + Plasma Bomb (Y)
    stz !SHIP_BANK
    lda !JOY_CUR
    bit #$0100 : beq .no_rt
    lda.w #2 : sta !SHIP_BANK
    lda !SHIP_X : cmp.w #236 : bcs .no_rt
    inc a : inc a : sta !SHIP_X
.no_rt:
    lda !JOY_CUR
    bit #$0200 : beq .no_lt
    lda.w #1 : sta !SHIP_BANK
    lda !SHIP_X : cmp.w #20 : bcc .no_lt
    dec a : dec a : sta !SHIP_X
.no_lt:
    lda !JOY_CUR
    bit #$0800 : beq .no_up
    lda !SHIP_Y : cmp.w #108 : bcc .no_up
    dec a : dec a : sta !SHIP_Y
.no_up:
    lda !JOY_CUR
    bit #$0400 : beq .no_dn
    lda !SHIP_Y : cmp.w #190 : bcs .no_dn
    inc a : inc a : sta !SHIP_Y
.no_dn:

    lda !ROLL_TMR : beq .chk_roll
    dec !ROLL_TMR : bra .done_roll
.chk_roll:
    lda !JOY_CUR : bit #$0080 : beq .done_roll ; SNES A (Shift) -> barrel roll deflect!
    lda.w #18 : sta !ROLL_TMR : sta !INVULN_TMR
.done_roll:

    lda !BOMB_CD : beq .chk_bomb
    dec !BOMB_CD : bra .done_bomb
.chk_bomb:
    lda !JOY_CUR : bit #$4000 : beq .done_bomb
    lda.w #75 : sta !BOMB_CD
    lda.w #8  : sta !SHAKE_TMR
    lda.w #14 : sta !BOOM_TMR
    lda !BOSS_SX : sec : sbc.w #8 : sta !BOOM_X
    lda !BOSS_SY : sec : sbc.w #8 : sta !BOOM_Y
    stz !HIT_LX
    lda.w #1800 : sta !HIT_LY   ; Plasma bomb blasts a massive crater right in the dome center!
    lda.w #1    : sta !Q_CARVE
    lda.w #6    : sta !HIT_FLASH
    lda.w #14   : sta !JIGGLE_TMR ; huge gelatinous 3D shockwave shudder!
    lda.w #1400 : sta !RECOIL_Z
    lda !TEL_PHASE : beq .bdmg
    cmp.w #2 : bne .done_bomb
.bdmg:
    lda !TEL_BOSS_HP : sec : sbc.w #4 : bpl .bdmg_ok
    lda #$0000
.bdmg_ok:
    sta !TEL_BOSS_HP
.done_bomb:

    ; 6. 60 FPS 3D Converging Additive-Glow Wingtip Beams (B button = $8000)
    ;    1:1 wide reticle sweep (X: 20..236, Y: 40..122) lets you chase & carve the swooping boss anywhere!
    lda !SHIP_X : sta !RET_X
    lda !SHIP_Y : sec : sbc.w #68 : sta !RET_Y

    stz !BEAM_ON
    lda !JOY_CUR : bit #$8000 : bne + : jmp .done_fire : +
    lda #$0001 : sta !BEAM_ON
    lda !FIRE_CD : beq .beam_hit
    dec !FIRE_CD : bra .done_fire
.beam_hit:
    lda.w #10 : sta !FIRE_CD
    lda !TEL_PHASE : beq .bchk
    cmp.w #2 : bne .done_fire
.bchk:
    lda !RET_X : sec : sbc !BOSS_SX : bpl .bhx : eor #$FFFF : inc a
.bhx:
    cmp.w #56 : bcs .done_fire
    lda !RET_Y : sec : sbc !BOSS_SY : bpl .bhy : eor #$FFFF : inc a
.bhy:
    cmp.w #52 : bcs .done_fire
    ; Direct 3D beam hit! Map reticle coords relative to 60fps gliding BOSS_SX/SY -> local 3D crater (*256)!
    lda !RET_X : sec : sbc.w #8 : sta !BOOM_X
    lda !RET_X : sec : sbc !BOSS_SX : xba : and #$FF00 : sta !HIT_LX
    lda !RET_Y : sec : sbc.w #8 : sta !BOOM_Y
    lda !BOSS_SY : sec : sbc !RET_Y : xba : and #$FF00 : sta !HIT_LY
    lda.w #1   : sta !Q_CARVE    ; Blast ~20 3DGS chunks off this exact 3D crater (or satellite pod)!
    lda.w #4   : sta !HIT_FLASH  ; 4-frame blinding electric aqua-white vein flash!
    lda.w #12  : sta !JIGGLE_TMR ; Gelatinous 3D wobble shudder through the entire bell!
    lda.w #960 : sta !RECOIL_Z   ; Instant 3D flinch recoil!
    lda.w #8   : sta !BOOM_TMR
    lda.w #4   : sta !SHAKE_TMR
    lda !TEL_BOSS_HP : beq .done_fire
    dec !TEL_BOSS_HP
.done_fire:

    ; 7. True 3D-Scaled Incoming Plasma Orbs (8x8 far -> 16x16 mid -> 32x32 rushing past cockpit!)
    lda !TEL_PHASE : beq .do_orbs
    cmp.w #2 : bne .upd_o_start
.do_orbs:
    lda !ORBS_CD : beq .spawn_o
    dec !ORBS_CD : bra .upd_o_start
.spawn_o:
    ldx #$0000
.find_o:
    lda.w !ORBS_RAM,x : beq .mk_o
    txa : clc : adc.w #8 : tax
    cpx.w #48 : bne .find_o
    bra .rst_ocd
.mk_o:
    lda #$0001 : sta.w !ORBS_RAM+0,x
    ; Aim 3D ray toward player ship! (vx = (SHIP_X - BOSS_SX)>>2, vy = (SHIP_Y - BOSS_SY)>>2)
    lda !SHIP_X : sec : sbc !BOSS_SX : cmp #$8000 : ror a : cmp #$8000 : ror a
    sta.w !ORBS_RAM+2,x
    lda !SHIP_Y : sec : sbc !BOSS_SY : cmp #$8000 : ror a : cmp #$8000 : ror a
    sta.w !ORBS_RAM+4,x
    lda.w #12 : sta.w !ORBS_RAM+6,x ; z_depth starts far at boss core (12 -> 116!)
.rst_ocd:
    lda !TEL_PHASE : beq .ocd_p1
    lda.w #34 : bra .ocd_st
.ocd_p1:
    lda.w #48
.ocd_st:
    sta !ORBS_CD

.upd_o_start:
    lda !INVULN_TMR : beq .no_inv_d
    dec !INVULN_TMR
.no_inv_d:
    lda !BOOM_TMR : beq .no_bm_d
    dec !BOOM_TMR
.no_bm_d:

    ldx #$0000
.upd_o:
    lda.w !ORBS_RAM,x : beq .nxt_o
    lda.w !ORBS_RAM+6,x : clc : adc.w #2 ; z_depth rushes toward camera!
    cmp.w #116 : bcs .kill_o
    sta.w !ORBS_RAM+6,x
    ; Hit check when orb reaches ship Z-plane (z_depth in 86..102)
    cmp.w #86 : bcc .nxt_o
    cmp.w #102 : bcs .nxt_o
    lda !INVULN_TMR : bne .nxt_o
    ; Compute approximate screen X/Y at z~96 (~3x of vx/vy):
    lda.w !ORBS_RAM+2,x : asl a : clc : adc.w !ORBS_RAM+2,x : clc : adc !BOSS_SX
    sec : sbc !SHIP_X : bpl .oxp : eor #$FFFF : inc a
.oxp:
    cmp.w #16 : bcs .nxt_o
    lda.w !ORBS_RAM+4,x : asl a : clc : adc.w !ORBS_RAM+4,x : clc : adc !BOSS_SY
    sec : sbc !SHIP_Y : bpl .oyp : eor #$FFFF : inc a
.oyp:
    cmp.w #16 : bcs .nxt_o
    stz.w !ORBS_RAM,x
    lda.w #30 : sta !INVULN_TMR
    lda.w #8  : sta !SHAKE_TMR
    lda !PLAYER_SH : beq .nxt_o : dec !PLAYER_SH
    bra .nxt_o
.kill_o:
    stz.w !ORBS_RAM,x
.nxt_o:
    txa : clc : adc.w #8 : tax
    cpx.w #48 : bne .upd_o

    jsr WramBuildOam

    rep #$30
    pld : plb : ply : plx : pla
    rti

WramIrqHandler:
    rep #$30
    pha : phb : phd
    lda #$0000 : tcd
    sep #$20
    lda #$00 : pha : plb
    lda $4211
    rep #$20
    lda #$0001 : sta !IRQ_FLAG
    rep #$30
    pld : plb : pla
    rti

; ---- WramBuildOam: Banking 32x32 Ship, Additive Beams, 3D-Scaled Orbs, Shadow, HUD ----
WramBuildOam:
    rep #$30
    ldx #$0000
    lda #$F000
.clr_oam:
    sta.w !OAM_BUF,x
    inx : inx : inx : inx
    cpx.w #512 : bne .clr_oam
    ldx #$0000
    lda #$0000
.clr_hi:
    sta.w !OAM_HI,x
    inx : inx
    cpx.w #32 : bne .clr_hi
    stz !OAM_IDX : stz !OAM_HI_IDX

    ; 1. Expressive 32x32 Banking Starfighter (Neutral $00 / Bank L $20 / Bank R $28, Pal 0 opaque!)
    lda !ROLL_TMR : beq .sh_norm
    lda !ROLL_TMR : and #$0004 : beq .sh_r
    bra .sh_l
.sh_norm:
    lda !INVULN_TMR : and #$0002 : bne .skip_ship
    lda !SHIP_BANK : beq .sh_c
    cmp.w #1 : beq .sh_l
.sh_r:
    lda.w #$3028 : bra .dr_ship
.sh_l:
    lda.w #$3020 : bra .dr_ship
.sh_c:
    lda.w #$3000
.dr_ship:
    sta !NMI_T2
    lda !SHIP_X : sec : sbc.w #16 : sta !NMI_T0
    lda !SHIP_Y : sec : sbc.w #16 : sta !NMI_T1
    lda !NMI_T2 : jsr WramEmit16x16
    lda !SHIP_X : sta !NMI_T0
    lda !NMI_T2 : clc : adc.w #2 : jsr WramEmit16x16
    lda !SHIP_X : sec : sbc.w #16 : sta !NMI_T0
    lda !SHIP_Y : sta !NMI_T1
    lda !NMI_T2 : clc : adc.w #4 : jsr WramEmit16x16
    lda !SHIP_X : sta !NMI_T0
    lda !NMI_T2 : clc : adc.w #6 : jsr WramEmit16x16
.skip_ship:

    ; 1b. Boss Ground Shadow on the 3D Neon Trench directly underneath the boss!
    lda !BOSS_SX : sec : sbc.w #16 : sta !NMI_T0
    lda.w #154 : sta !NMI_T1
    lda.w #$1042 : jsr WramEmit16x16
    lda !BOSS_SX : sta !NMI_T0
    lda.w #$5042 : jsr WramEmit16x16

    ; 2. Big 32x32 Red-Gold Lock-On Reticle (Pal 0 opaque)
    lda !RET_X : sec : sbc.w #16 : sta !NMI_T0
    lda !RET_Y : sec : sbc.w #16 : sta !NMI_T1
    lda.w #$3008 : jsr WramEmit16x16
    lda !RET_X : sta !NMI_T0
    lda.w #$7008 : jsr WramEmit16x16
    lda !RET_X : sec : sbc.w #16 : sta !NMI_T0
    lda !RET_Y : sta !NMI_T1
    lda.w #$B008 : jsr WramEmit16x16
    lda !RET_X : sta !NMI_T0
    lda.w #$F008 : jsr WramEmit16x16

    ; 3. Continuous 3D Converging Wingtip Laser Beams on OAM Pal 4 ($380A/$780A -> ADDITIVE GLOW!)
    ;    4 seamlessly overlapping vertical-taper energy lances from wide wingtips into reticle!
    lda !BEAM_ON : bne + : jmp .no_beam : +
    lda !TEL_VBLANKS : and #$0003 : asl a : sta !NMI_T2 ; 0,2,4,6 px forward energy pulse!

    ; Segment 1 (t = 0: wingtip origin SHIP_X-20 left, SHIP_X+4 right)
    lda !SHIP_X : sec : sbc.w #20 : sta !NMI_T0
    lda !SHIP_Y : sec : sbc.w #18 : sec : sbc !NMI_T2 : sta !NMI_T1
    lda.w #$380A : jsr WramEmit16x16
    lda !SHIP_X : clc : adc.w #4  : sta !NMI_T0
    lda.w #$780A : jsr WramEmit16x16
    ; Segment 2 (t = 1/4: exact linear lerp from wingtip -> RET_X-8!)
    lda !SHIP_X : sec : sbc.w #20 : clc : adc !RET_X : sec : sbc.w #8 : lsr a
    clc : adc !SHIP_X : sec : sbc.w #20 : lsr a : sta !NMI_T0
    lda !SHIP_Y : sec : sbc.w #18 : clc : adc !RET_Y : sec : sbc.w #6 : lsr a
    clc : adc !SHIP_Y : sec : sbc.w #18 : lsr a : sec : sbc !NMI_T2 : sta !NMI_T1
    lda.w #$380A : jsr WramEmit16x16
    lda !SHIP_X : clc : adc.w #4  : clc : adc !RET_X : sec : sbc.w #8 : lsr a
    clc : adc !SHIP_X : clc : adc.w #4  : lsr a : sta !NMI_T0
    lda.w #$780A : jsr WramEmit16x16
    ; Segment 3 (t = 1/2: exact midpoint!)
    lda !SHIP_X : sec : sbc.w #20 : clc : adc !RET_X : sec : sbc.w #8 : lsr a : sta !NMI_T0
    lda !SHIP_Y : sec : sbc.w #18 : clc : adc !RET_Y : sec : sbc.w #6 : lsr a : sec : sbc !NMI_T2 : sta !NMI_T1
    lda.w #$380A : jsr WramEmit16x16
    lda !SHIP_X : clc : adc.w #4  : clc : adc !RET_X : sec : sbc.w #8 : lsr a : sta !NMI_T0
    lda.w #$780A : jsr WramEmit16x16
    ; Segment 4 (t = 3/4: exact convergence into reticle!)
    lda !SHIP_X : sec : sbc.w #20 : clc : adc !RET_X : sec : sbc.w #8 : lsr a
    clc : adc !RET_X : sec : sbc.w #8 : lsr a : sta !NMI_T0
    lda !SHIP_Y : sec : sbc.w #18 : clc : adc !RET_Y : sec : sbc.w #6 : lsr a
    clc : adc !RET_Y : sec : sbc.w #6 : lsr a : sec : sbc !NMI_T2 : sta !NMI_T1
    lda.w #$380A : jsr WramEmit16x16
    lda !SHIP_X : clc : adc.w #4  : clc : adc !RET_X : sec : sbc.w #8 : lsr a
    clc : adc !RET_X : sec : sbc.w #8 : lsr a : sta !NMI_T0
    lda.w #$780A : jsr WramEmit16x16
    ; Blazing Additive Starburst Bloom ($380C) inside Reticle!
    lda !RET_X : sec : sbc.w #8 : sta !NMI_T0
    lda !RET_Y : sec : sbc.w #8 : sta !NMI_T1
    lda.w #$380C : jsr WramEmit16x16
.no_beam:

    ; 4. Hit Explosion Additive Bloom ($380C)
    lda !BOOM_TMR : beq .no_boom
    lda !BOOM_X : sta !NMI_T0
    lda !BOOM_Y : sta !NMI_T1
    lda.w #$380C : jsr WramEmit16x16
.no_boom:

    ; 5. True 3D-Scaled Incoming Plasma Orbs (8x8 far -> 16x16 mid -> 32x32 huge close-up, Pal 4 Glow!)
    ldx #$0000
.dr_o:
    lda.w !ORBS_RAM,x : bne + : jmp .dr_on : +
    ; Scale factor s = z_depth >> 5 (0..3): pos = BOSS + vx * (s+1)
    lda.w !ORBS_RAM+6,x : lsr a : lsr a : lsr a : lsr a : lsr a : sta !NMI_T2 ; 0..3
    ; Compute X = BOSS_SX + vx * (s+1)
    lda !BOSS_SX : sta !NMI_T0
    lda !BOSS_SY : clc : adc.w #12 : sta !NMI_T1
    ldy !NMI_T2 : iny
.sc_lp:
    lda !NMI_T0 : clc : adc.w !ORBS_RAM+2,x : sta !NMI_T0
    lda !NMI_T1 : clc : adc.w !ORBS_RAM+4,x : sta !NMI_T1
    dey : bne .sc_lp

    lda !NMI_T1 : cmp.w #208 : bcc + : jmp .dr_on : +
    lda.w !ORBS_RAM+6,x
    cmp.w #42 : bcc .orb_8
    cmp.w #80 : bcc .orb_16
    ; HUGE 32x32 Additive Plasma Sphere rushing right past your windshield!
    lda !NMI_T0 : sec : sbc.w #16 : sta !NMI_T0
    lda !NMI_T1 : sec : sbc.w #16 : sta !NMI_T1
    lda.w #$3844 : phx : jsr WramEmit16x16 : plx
    lda !NMI_T0 : clc : adc.w #16 : sta !NMI_T0
    lda.w #$7844 : phx : jsr WramEmit16x16 : plx
    lda !NMI_T0 : sec : sbc.w #16 : sta !NMI_T0
    lda !NMI_T1 : clc : adc.w #16 : sta !NMI_T1
    lda.w #$B844 : phx : jsr WramEmit16x16 : plx
    lda !NMI_T0 : clc : adc.w #16 : sta !NMI_T0
    lda.w #$F844 : phx : jsr WramEmit16x16 : plx
    bra .dr_on
.orb_16:
    lda !NMI_T0 : sec : sbc.w #8 : sta !NMI_T0
    lda !NMI_T1 : sec : sbc.w #8 : sta !NMI_T1
    lda.w #$380E : phx : jsr WramEmit16x16 : plx
    bra .dr_on
.orb_8:
    lda.w #$3840 : phx : jsr WramEmit8x8 : plx
.dr_on:
    txa : clc : adc.w #8 : tax
    cpx.w #48 : beq + : jmp .dr_o : +

    ; 6. Zero-Flicker OAM Top/Bottom HUD (Pal 0 opaque, Priority 3!)
    ;    Top-left: "P1"/"P2" + 12 framed red/gold HP bar pips
    lda.w #10 : sta !NMI_T0
    lda.w #8  : sta !NMI_T1
    lda.w #$306A : jsr WramEmit8x8  ; 'P'
    lda.w #18 : sta !NMI_T0
    lda !TEL_PHASE : cmp.w #2 : bcc .hp1
    lda.w #$3062 : bra .hpd         ; '2'
.hp1:
    lda.w #$3061                    ; '1'
.hpd:
    jsr WramEmit8x8

    lda !TEL_BOSS_HP : clc : adc.w #7 : lsr a : lsr a : lsr a : sta !NMI_T2 ; 0..12 filled segments (96 HP)
    lda.w #30 : sta !NMI_T0
    ldy #$0000
.hp_lp:
    cpy !NMI_T2 : bcs .hp_em
    lda.w #$306E : bra .hp_wr
.hp_em:
    lda.w #$3070
.hp_wr:
    phy : jsr WramEmit8x8 : ply
    lda !NMI_T0 : clc : adc.w #8 : sta !NMI_T0
    iny : cpy.w #12 : bne .hp_lp

    ; Top-right: "F" + 2-digit FPS
    lda.w #216 : sta !NMI_T0
    lda.w #$306D : jsr WramEmit8x8  ; 'F'
    lda !TEL_FPS : sta !NMI_T2
    lda.w #226 : sta !NMI_T0
    jsr WramEmitDec2

    ; Bottom-left: "S" + 8 framed cyan Shield bar pips (at Y=198, well above line-212 blank!)
    lda.w #10  : sta !NMI_T0
    lda.w #198 : sta !NMI_T1
    lda.w #$306C : jsr WramEmit8x8  ; 'S'
    lda.w #20 : sta !NMI_T0
    ldy #$0000
.sh_lp:
    cpy !PLAYER_SH : bcs .sh_em
    lda.w #$306F : bra .sh_wr
.sh_em:
    lda.w #$3070
.sh_wr:
    phy : jsr WramEmit8x8 : ply
    lda !NMI_T0 : clc : adc.w #8 : sta !NMI_T0
    iny : cpy.w #8 : bne .sh_lp
    rts

WramEmit16x16:
    rep #$30
    ldx !OAM_IDX
    cpx.w #512 : bcs .e16_done
    sta.w !OAM_BUF+2,x
    sep #$20
    lda !NMI_T0 : sta.w !OAM_BUF+0,x
    lda !NMI_T1 : sta.w !OAM_BUF+1,x
    rep #$20
    lda !OAM_HI_IDX : lsr a : lsr a : tay
    lda !OAM_HI_IDX : and #$0003
    sep #$20
    beq .sh0
    cmp #$01 : beq .sh1
    cmp #$02 : beq .sh2
    lda #$80 : bra .set_sz
.sh0: lda #$02 : bra .set_sz
.sh1: lda #$08 : bra .set_sz
.sh2: lda #$20
.set_sz:
    ora.w !OAM_HI,y : sta.w !OAM_HI,y
    rep #$20
    lda !OAM_IDX : clc : adc.w #4 : sta !OAM_IDX
    inc !OAM_HI_IDX
.e16_done:
    rts

WramEmit8x8:
    rep #$30
    ldx !OAM_IDX
    cpx.w #512 : bcs .e8_done
    sta.w !OAM_BUF+2,x
    sep #$20
    lda !NMI_T0 : sta.w !OAM_BUF+0,x
    lda !NMI_T1 : sta.w !OAM_BUF+1,x
    rep #$20
    lda !OAM_IDX : clc : adc.w #4 : sta !OAM_IDX
    inc !OAM_HI_IDX
.e8_done:
    rts

WramEmitDec2:
    rep #$30
    lda !NMI_T2 : ldx #$0000
.d2_10:
    cmp.w #10 : bcc .d2_10_done
    sec : sbc.w #10 : inx : bra .d2_10
.d2_10_done:
    sta !NMI_T2
    txa : ora.w #$3060 : jsr WramEmit8x8
    lda !NMI_T0 : clc : adc.w #8 : sta !NMI_T0
    lda !NMI_T2 : ora.w #$3060 : jsr WramEmit8x8
    rts

; ---- WramRunGsuAndDma: Launch GSU-2, arm pure-VBlank NMI VRAM DMA in parallel, wait both! ----
WramRunGsuAndDma:
    ; 1. If a staged frame is ready in WRAM $7F, arm NMI pure-VBlank DMA BEFORE launching GSU!
    rep #$20
    lda !DMA_PENDING : beq .launch_gsu
    stz !DMA_PENDING
    stz !DMA_WRAM_PTR
    lda !DMA_MINTX : sta !DMA_COL_CUR
    lda !DMA_NCOLS : sta !DMA_C1
    lda #$0001 : sta !DMA_ACTIVE

.launch_gsu:
    sep #$20
    lda #$1B : sta $303A        ; SCMR = 8bpp, 128px, RON=1, RAN=1
    lda #$01 : sta $3034
    rep #$20
    lda #$8000 : sta $301E      ; GSU GO! (NMI streams WRAM $7F -> VRAM in parallel during VBlank!)

    ; Wait for both GSU-2 AND pure-VBlank NMI DMA to finish (WRAM $7F safe before next StageDirtyRect!)
.wait_both:
    sep #$20
    lda $3030 : and #$20 : bne .wait_both
    rep #$20
    lda !DMA_ACTIVE : bne .wait_both
    sep #$20
    lda #$03 : sta $303A
    rts

WramDmaDirtyCols:
    rep #$20
    sta !DMA_COL_REM
.wdc_lp:
    lda !DMA_COL_CUR
    xba : asl a                 ; col * 512 VRAM words (16 x 32 words)
    clc : adc !DMA_VRAM_ROW
    sta $2116
    lda #$1801 : sta $4310      ; Channel 1 (safe in NMI!)
    lda !DMA_WRAM_PTR : sta $4312
    lda !DMA_COL_B : sta $4315
    sep #$20
    lda #$80 : sta $2115
    lda #$7F : sta $4314
    lda #$02 : sta $420B        ; Go Ch 1!
    rep #$20
    lda !DMA_WRAM_PTR : clc : adc !DMA_COL_B : sta !DMA_WRAM_PTR
    inc !DMA_COL_CUR
    dec !DMA_COL_REM
    bne .wdc_lp
    rts

assert pc() <= $0D7F, "WRAM code exceeded $0200..$0D7F!"
base off
WramCodeEnd:

; ---- Bank $00 Embedded Assets ----
ZeroWord:
    dw $0000
PaletteP1Data:
    incbin "../out/palette_p1.bin"
PaletteP2BossData:
    incbin "../out/palette_p2_boss.bin"
CycPalData:
    incbin "../out/cyc_pal.bin"
BellStrokeLut:
    incbin "../out/bell_stroke_lut.bin"
BellSurgeLut:
    incbin "../out/bell_surge_lut.bin"
Sin64Data:
    incbin "../out/sin64_lut.bin"
HdmaSkyData:
    incbin "../out/hdma_sky.bin"
HdmaTrenchData:
    incbin "../out/hdma_trench.bin"
Bg2TilesData:
    incbin "../out/bg2_tiles.bin"
Bg2MapData:
    incbin "../out/bg2_map.bin"
OamTilesData:
    incbin "../out/oam_tiles.bin"

; ============================================================================
; Bank $01: SuperFX GSU-2 Mode 3 8bpp Boss Engine ($01:8000)
; ============================================================================
incsrc "gsu_boss.asm"

; ============================================================================
; Bank $02..$03 (GSU Linear Bank $41): Shared 3DGS Math + Stamp LUTs
; ============================================================================
org $028000
    incbin "../../../gaussian-splats/rom/out/luts.bin"

org $02B000
    incbin "../../../gaussian-splats/rom/out/speed_luts.bin"

; (stamp_luts.bin is embedded at file offset 0x17000 by build.py)

; ============================================================================
; Bank $04 (GSU Linear Bank $42:$0000): AETHERION ($0000) + SOLARIS WYRM ($2200)
; ============================================================================
org $048000
    incbin "../out/boss_bank42.bin"

org $07FFFF
    db $00
