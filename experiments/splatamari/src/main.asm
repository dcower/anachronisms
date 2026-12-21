; ============================================================================
; SPLATAMARI (Prototype) — SNES SuperFX 3DGS Rolling & Splat Accumulation
; ============================================================================
; 60 FPS PPU Layer (WRAM NMI):
;   - BG2 4bpp warm wood/rug floor scrolling smoothly at 60 FPS
;   - OAM 60 FPS pickups (24 items), pusher character, shadow, sparkles, HUD
; 12-18 FPS SuperFX GSU-2 Layer (parallel):
;   - 3DGS Katamari ball (224 -> 900 splats in SRAM !VFX_BUF)
;   - Incremental 3D rolling matrix R + Newton-Raphson orthonormalization
;   - Live R^T splat-cluster absorption on pickup collision!
; Controls:
;   D-Pad : Roll Katamari ball around 512x512 floor arena
;   X     : Toggle Point Cloud (PTS) vs Full Gaussian Blend (GAUS)
;   B     : Reset ball & arena
; ============================================================================

lorom

; ---- WRAM Direct Page Variables ($00:0000..$00:00FF) ----
!TMP0         = $00
!TMP1         = $02
!TMP2         = $04
!TMP3         = $06
!VR_BUF_IDX   = $08     ; 0 = drawing to Buf A ($0000), 1 = Buf B ($3000)
!IRQ_FLAG     = $0A
!NMI_FLAG     = $0C
!JOY_CUR      = $0E

; Telemetry ($0010..$0023 — read by verify_splatamari.py)
!TEL_VBLANKS  = $10     ; total 60Hz VBlanks
!TEL_FRAMES   = $12     ; total 3DGS GSU frames completed
!TEL_LASTVBL  = $14     ; VBlanks for last GSU frame
!TEL_SPLATS   = $16     ; current ball splat count (224..900)
!TEL_ITEMS    = $18     ; total pickups absorbed (0..24)
!TEL_BALL_X   = $1A     ; world X (0..511)
!TEL_BALL_Z   = $1C     ; world Z (0..511)
!TEL_VISIBLE  = $1E     ; visible splats last frame
!TEL_FPS      = $20     ; integer FPS estimate

!JOY_PREV     = $22
!JOY_NEW      = $24
!PREV_VBL     = $26
!RENDER_MODE  = $28     ; 0 = GAUS, 1 = PTS
!ACC_DX       = $2A     ; accumulated signed dx since last GSU frame
!ACC_DZ       = $2C     ; accumulated signed dz since last GSU frame
!BALL_RAD_PX  = $2E     ; pickup collision radius in px (18..34)
!BALL_RAD_3D  = $30     ; 3D surface attach radius in Q1.14 (2300..3600)
!CUR_CAMDIST  = $32     ; camera distance (15600..21000 as ball grows)
!SPARK_TIMER  = $34     ; >0 shows 60 FPS pickup sparkle burst
!SPARK_X      = $36     ; screen X of sparkle
!SPARK_Y      = $38     ; screen Y of sparkle
!RESET_REQ    = $3A     ; 1 -> re-init ball & arena on next GSU launch
!Q_ABS_EN     = $3C     ; queued absorption flag for next GSU launch
!Q_ABS_PTR    = $3E     ; queued absorption ROM offset in Bank $42
!Q_ABS_CX     = $40     ; queued contact offset X
!Q_ABS_CY     = $42     ; queued contact offset Y
!Q_ABS_CZ     = $44     ; queued contact offset Z
!IN_DMA       = $46     ; 1 during forced-blank VRAM DMA (skip OAM DMA in NMI)

; Dirty-rect VRAM double-buffer tracking ($5A..$8A)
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
!OAM_IDX      = $84     ; byte offset into OAM_BUF (0..511)
!OAM_HI_IDX   = $86     ; sprite index (0..127)
!PICK_PTR     = $88
!NMI_T0       = $8A     ; dedicated NMI/OAM scratch (never collides with MainLoop !TMP0..3!)
!NMI_T1       = $8C
!NMI_T2       = $8E

; WRAM Tables ($7E:0900..$7E:0CFF)
!OAM_BUF      = $0900   ; 512B low OAM + 32B high OAM ($0900..$0B1F)
!OAM_HI       = $0B00   ; 32B high OAM table
!PICKUPS_RAM  = $0C00   ; 24 x 8B = 192B: (wx, wz, type, active)

!NUM_PICKUPS  = 24

; ---- SNES SuperFX LoROM Header ($00:FFB0..$00:FFFF) ----
org $00FFB0
    db "01"
    db "SPTM"
    db 0,0,0,0,0,0
    db $00
    db $06              ; 64 KB Expansion SRAM ($70:0000-$70:FFFF)
    db $00, $00

org $00FFC0
    db "SPLATAMARI 3DGS PROTO" ; 21-byte title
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
; Bank $00: 65816 Boot, Mode 3 Setup & Game Loop
; ============================================================================
org $008000
arch 65816

EmptyHandler:
    rti

NmiVector:
    jml $7E0200         ; WRAM-resident NMI (safe during SuperFX RON=1!)

IrqVector:
    jml $7E0204         ; WRAM-resident V-IRQ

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
    stz $2105 : stz $2106 : stz $2107 : stz $2108
    stz $210B : stz $210C
    stz $212C : stz $212D : stz $2130 : stz $2131

    ; Zero Direct Page ($0000..$00FF)
    rep #$30
    ldx #$0000
.clr_dp:
    stz $0000,x
    inx : inx
    cpx #$0100
    bne .clr_dp

    ; Copy WRAM-resident NMI / V-IRQ / DMA / 60fps Update code ($7E:0200..$7E:08FF)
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
    lda.w #$0200 : sta $0109    ; JMP WramNmiEntry ($0200)
    lda.w #$0204 : sta $010D    ; JMP WramIrqEntry ($0204)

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

    ; Configure Mode 1: BG1=4bpp (224x192 3DGS, Pal 1), BG2=4bpp (Floor, Pal 0)
    lda #$01 : sta $2105
    lda #$2C : sta $2107        ; BG1 map @ $2C00 (32x32)
    lda #$5C : sta $2108        ; BG2 map @ $5C00 (32x32)
    lda #$70 : sta $210B        ; BG1 tiles @ $0000 (Buf A), BG2 tiles @ $7000
    lda #$03 : sta $2101        ; OAM tiles @ $6000, 8x8 small / 16x16 large
    lda #$13 : sta $212C        ; Main screen: BG1 + BG2 + OBJ

    ; Upload 512B non-overlapping CGRAM palette (BG2 0..15, 3DGS 16..127, OAM 128..191)
    stz $2121
    rep #$20
    lda #$2200 : sta $4300
    lda.w #PaletteData : sta $4302
    lda.w #512 : sta $4305
    sep #$20
    stz $4304
    lda #$01 : sta $420B

    ; Upload BG2 4bpp Floor Tiles (512 B) -> VRAM $7000
    lda #$80 : sta $2115
    rep #$20
    lda #$7000 : sta $2116
    lda #$1801 : sta $4300
    lda.w #Bg2TilesData : sta $4302
    lda.w #512 : sta $4305
    sep #$20
    stz $4304
    lda #$01 : sta $420B

    ; Upload OAM 4bpp Sprite Tiles (1,536 B) -> VRAM $6000
    rep #$20
    lda #$6000 : sta $2116
    lda #$1801 : sta $4300
    lda.w #OamTilesData : sta $4302
    lda.w #1536 : sta $4305
    sep #$20
    stz $4304
    lda #$01 : sta $420B

    ; Build BG1 32x32 Tilemap @ $7400 (central 20x16 = 160x128 3DGS viewport, priority 1!)
    jsr InitBg1Tilemap
    ; Build BG2 32x32 Scrolling Floor Tilemap @ $7800 (warm wood planks + central rug!)
    jsr InitBg2FloorMap

    ; Init GSU-2 registers (21.47 MHz, 4bpp 192px-tall column-major framebuffer @ $70:0400)
    sep #$20
    lda #$01 : sta $3039        ; CLSR = 21.47 MHz
    lda #$A0 : sta $3037        ; CFGR = fast multiply + IRQ mask
    lda #$01 : sta $3038        ; SCBR = $01 ($0400)
    lda #$21 : sta $303A        ; SCMR = 4bpp, 192px tall (RON=0, RAN=0)

    ; Zero GSU SRAM header ($70:0000..$70:01FF)
    rep #$30
    ldx #$0000
    lda #$0000
.clr_sram:
    sta.l $700000,x
    inx : inx
    cpx #$0200
    bne .clr_sram

    ; Initialize gameplay state & arena pickups
    jsr ResetGameState

    ; Build initial OAM shadow buffer & DMA to OAM while blanked
    jsl $7E0208                 ; WramBuildOam
    sep #$20
    rep #$20
    stz $2102
    lda #$0400 : sta $4300
    lda.w #!OAM_BUF : sta $4302
    lda.w #544 : sta $4305
    sep #$20
    lda #$7E : sta $4304
    lda #$01 : sta $420B

    ; Enable NMI + Auto-Joypad, unblank screen
    lda $4210
    lda #$81 : sta $4200
    lda #$0F : sta $2100

; ============================================================================
; Main Loop: Launch GSU-2 -> Wait GSU -> Stage Dirty WRAM -> Overlapped DMA
; ============================================================================
MainLoop:
    rep #$20
    lda !TEL_VBLANKS
    sta !PREV_VBL

    ; Check B button reset or X button PTS toggle
    lda !JOY_NEW
    bit #$8000                  ; B button -> reset game
    beq .no_rst
    jsr ResetGameState
.no_rst:
    lda !JOY_NEW
    bit #$0040                  ; X button -> toggle GAUS / PTS
    beq .no_x
    lda !RENDER_MODE
    eor #$0001
    sta !RENDER_MODE
.no_x:
    stz !JOY_NEW

    ; 1. Check pickup collisions & queue 1 absorption per GSU frame if touching
    jsr CheckPickupCollision
    ; 1b. Select up to 4 nearest active pickups in view -> SRAM !V_WPK_TAB for 3DGS floor rendering!
    jsr SelectVisibleWorldPickups

    ; 2. Pass rolling deltas + camera + absorption params to GSU SRAM (while RAN=0!)
    rep #$20
    ; Atomically consume accumulated 60Hz (ACC_DX, ACC_DZ) -> (V_DROLL, V_DPITCH)
    sei
    lda !ACC_DZ : stz !ACC_DZ
    cli
    ; Convert px motion -> angle delta (~2x for lively Katamari rolling!)
    asl a
    sta.l $700000               ; !V_DPITCH

    sei
    lda !ACC_DX : stz !ACC_DX
    cli
    asl a
    sta.l $700002               ; !V_DROLL

    lda !CUR_CAMDIST : sta.l $700004 ; !V_CAMDIST
    lda !RENDER_MODE : sta.l $700048 ; !V_RMODE

    lda !Q_ABS_EN
    beq .no_abs_pass
    sta.l $700070               ; !V_ABSORB_EN = 1
    lda !Q_ABS_PTR : sta.l $700072
    lda.w #96      : sta.l $700074
    lda !Q_ABS_CX  : sta.l $700076
    lda !Q_ABS_CY  : sta.l $700078
    lda !Q_ABS_CZ  : sta.l $70007A
    stz !Q_ABS_EN
.no_abs_pass:

    ; 3. Launch GSU-2 (RON=1, RAN=1) from WRAM while previous frame DMAs in parallel!
    jsl $7E020C                 ; WramRunGsuAndDma

    ; 4. Read back GSU telemetry (ball splat count, visible splats, dirty bounds)
    rep #$20
    lda.l $700006 : sta !TEL_SPLATS
    lda.l $70000C : sta !TEL_VISIBLE

    ; Compute dirty 2D union with target VRAM buffer and stage to WRAM $7F!
    jsr StageDirtyRectToWram

    ; Update FPS telemetry
    rep #$20
    lda !TEL_VBLANKS
    sec : sbc !PREV_VBL
    bne .nz_dt
    lda #$0001
.nz_dt:
    sta !TEL_LASTVBL
    ; Rough FPS = 60 / dt
    sep #$20
    lda #60 : sta $4204
    stz $4205
    lda !TEL_LASTVBL : sta $4206
    nop : nop : nop : nop : nop : nop : nop : nop
    rep #$20
    lda $4214
    sta !TEL_FPS

    jmp MainLoop

; ============================================================================
; ResetGameState: Reset ball to (256, 256), restore 24 pickups, re-init GSU ball
; ============================================================================
ResetGameState:
    rep #$30
    lda.w #256 : sta !TEL_BALL_X : sta !TEL_BALL_Z
    stz !TEL_ITEMS
    stz !ACC_DX : stz !ACC_DZ
    stz !Q_ABS_EN : stz !SPARK_TIMER
    lda.w #20 : sta !BALL_RAD_PX
    lda.w #1950 : sta !BALL_RAD_3D
    lda.w #16400 : sta !CUR_CAMDIST
    lda.w #192 : sta !TEL_SPLATS

    ; Tell GSU to re-copy 224-splat core ball & reset R = I
    lda #$0000
    sta.l $70000A               ; !V_BALL_INIT = 0
    sta.l $700080               ; !V_NORM_CNT = 0
    lda.w #0  : sta.l $700096   ; V_MIN_TX = 0
    lda.w #27 : sta.l $700098   ; V_MAX_TX = 27 (full 28-col clear on reset)
    lda.w #0  : sta.l $70009A   ; V_MIN_TY = 0
    lda.w #23 : sta.l $70009C   ; V_MAX_TY = 23 (full 24-row clear on reset)

    ; Dirty bounds init
    lda.w #28 : sta !BUF_A_MINTX : sta !BUF_B_MINTX
    lda.w #$FFFF : sta !BUF_A_MAXTX : sta !BUF_B_MAXTX
    lda.w #24 : sta !BUF_A_MINTY : sta !BUF_B_MINTY
    lda.w #$FFFF : sta !BUF_A_MAXTY : sta !BUF_B_MAXTY
    stz !DMA_PENDING
    stz !VR_BUF_IDX

    ; Copy initial 24 pickups from ROM -> WRAM !PICKUPS_RAM
    ldx #$0000
.cp_pk:
    lda.l PickupsData,x
    sta.w !PICKUPS_RAM,x
    inx : inx
    cpx.w #192
    bne .cp_pk
    rts

; ============================================================================
; CheckPickupCollision: If ball overlaps an active pickup, queue R^T absorption!
; ============================================================================
CheckPickupCollision:
    rep #$30
    lda !Q_ABS_EN
    beq .cpc_start
    rts
.cpc_start:

    ldx #$0000
.cpc_lp:
    lda.w !PICKUPS_RAM+6,x      ; active?
    bne .cpc_act
    jmp .cpc_next
.cpc_act:

    ; dx = wx - ball_x
    lda.w !PICKUPS_RAM+0,x
    sec : sbc !TEL_BALL_X
    sta !TMP0                   ; signed dx
    bpl .dx_pos
    eor #$FFFF : inc a
.dx_pos:
    cmp !BALL_RAD_PX
    bcc .dx_ok
    jmp .cpc_next
.dx_ok:

    ; dz = wz - ball_z
    lda.w !PICKUPS_RAM+2,x
    sec : sbc !TEL_BALL_Z
    sta !TMP1                   ; signed dz
    bpl .dz_pos
    eor #$FFFF : inc a
.dz_pos:
    cmp !BALL_RAD_PX
    bcc .dz_ok
    jmp .cpc_next
.dz_ok:

    ; --- COLLISION! Absorb pickup X! ---
    stz.w !PICKUPS_RAM+6,x      ; active = 0 (vanishes from 60Hz OAM immediately!)
    inc !TEL_ITEMS

    ; Compute ROM offset in Bank $42: $0C00 + type * 576
    lda.w !PICKUPS_RAM+4,x      ; type 0..3
    asl a                       ; *2
    tay
    lda.w PickupRomOffs,y
    sta !Q_ABS_PTR

    ; Anchor pickup cleanly onto the OUTER surface of the Katamari ball at contact point!
    ; In GsuXformSram, object-space coords are halved during projection, so matching
    ; SelectVisibleWorldPickups (cam_ox = dx*96, cam_oz = -dz*48) means object-space
    ; surface offset is CX = dx * 160 (approx 128+32), CZ = -dz * 128, CY = -BALL_RAD_3D * 0.4!
    ; That anchors the miniature relic PROUDLY ON THE SURFACE so it rotates Katamari-style!
    lda !TMP0
    asl a : asl a : asl a : asl a : asl a : sta !TMP2 ; *32
    asl a : asl a : clc : adc !TMP2                   ; *160
    sta !Q_ABS_CX

    lda !TMP1
    eor #$FFFF : inc a                                ; -dz
    asl a : asl a : asl a : asl a : asl a : asl a : asl a ; *128
    sta !Q_ABS_CZ

    ; CY = -(BALL_RAD_3D >> 2) so absorbed objects stick out around the ball's equator/lower rim!
    lda !BALL_RAD_3D
    lsr a : lsr a
    eor #$FFFF : inc a
    sta !Q_ABS_CY

    lda #$0001 : sta !Q_ABS_EN

    ; Trigger 60 FPS OAM sparkle burst at screen contact position
    lda !TMP0 : clc : adc.w #120 : sta !SPARK_X
    lda !TMP1 : clc : adc.w #112 : sta !SPARK_Y
    lda.w #12 : sta !SPARK_TIMER

    ; Grow ball radius & gently pull camera back so growing ball + anchored relics stay framed!
    lda !BALL_RAD_PX
    cmp.w #32 : bcs .no_grow_px
    inc a : sta !BALL_RAD_PX
.no_grow_px:
    lda !BALL_RAD_3D
    cmp.w #3100 : bcs .no_grow_3d
    clc : adc.w #95 : sta !BALL_RAD_3D
.no_grow_3d:
    lda !CUR_CAMDIST
    cmp.w #22000 : bcs .cpc_done
    clc : adc.w #320 : sta !CUR_CAMDIST
    bra .cpc_done

.cpc_next:
    txa : clc : adc.w #8 : tax
    cpx.w #192
    beq .cpc_done
    jmp .cpc_lp
.cpc_done:
    rts

PickupRomOffs:
    dw $0C00, $1080, $1500, $1980

; ============================================================================
; SelectVisibleWorldPickups: Find up to 4 active pickups within the 160x128 3D
; viewport and write their camera-space 3D offsets into SRAM !V_WPK_TAB ($70:00D0)
; so the SuperFX renders them in true 3DGS perspective & depth-sorted with the ball!
; ============================================================================
SelectVisibleWorldPickups:
    rep #$30
    stz !TMP3                   ; count of selected pickups (0..4)
    ldx #$0000                  ; byte offset into $70:00D0 (0, 8, 16, 24)
    ldy #$0000                  ; byte offset into !PICKUPS_RAM (0..191)
.swp_lp:
    lda.w !PICKUPS_RAM+6,y      ; active?
    bne .swp_act
    jmp .swp_next
.swp_act:
    ; dx = wx - ball_x (keep if |dx| < 116)
    lda.w !PICKUPS_RAM+0,y
    sec : sbc !TEL_BALL_X
    sta !TMP0
    bpl .swp_dxp
    eor #$FFFF : inc a
.swp_dxp:
    cmp.w #116
    bcc .swp_dx_ok
    jmp .swp_next
.swp_dx_ok:
    ; dz = wz - ball_z (keep if |dz| < 96)
    lda.w !PICKUPS_RAM+2,y
    sec : sbc !TEL_BALL_Z
    sta !TMP1
    bpl .swp_dzp
    eor #$FFFF : inc a
.swp_dzp:
    cmp.w #96
    bcc .swp_dz_ok
    jmp .swp_next
.swp_dz_ok:
    ; Write ROM offset ($0C00 + type * 1152) -> $70:00D0,x
    phx
    lda.w !PICKUPS_RAM+4,y
    asl a : tax
    lda.w PickupRomOffs,x
    plx
    sta.l $7000D0,x

    ; cam_ox = dx * 96 (1:1 screen-space lock with 60 FPS floor scroll!)
    lda !TMP0
    asl a : asl a : asl a : asl a : asl a : sta !TMP2 ; *32
    asl a : clc : adc !TMP2                           ; *96
    sta.l $7000D2,x

    ; cam_oy = -350 - dz * 64 (clean vertical separation matching floor scroll!)
    lda !TMP1
    asl a : asl a : asl a : asl a : asl a : asl a     ; *64
    eor #$FFFF : inc a                                ; -dz * 64
    sec : sbc.w #350
    sta.l $7000D4,x

    ; cam_oz = -dz * 48 (up = further into screen +Z, down = closer -Z -> real depth sort!)
    lda !TMP1
    asl a : asl a : asl a : asl a : sta !TMP2 ; *16
    asl a : clc : adc !TMP2                   ; *48
    eor #$FFFF : inc a                        ; -dz * 48
    sta.l $7000D6,x

    txa : clc : adc.w #8 : tax
    inc !TMP3
    lda !TMP3
    cmp.w #4
    beq .swp_done
.swp_next:
    tya : clc : adc.w #8 : tay
    cpy.w #192
    beq .swp_done
    jmp .swp_lp
.swp_done:
    lda !TMP3
    sta.l $7000CE               ; !V_WPK_CNT
    rts

; ============================================================================
; StageDirtyRectToWram: Copy 2D dirty-rect columns from SRAM $70:0400 -> WRAM $7F
; ============================================================================
StageDirtyRectToWram:
    rep #$30
    lda.l $700096 : sta !TMP0   ; cur min_tx
    lda.l $700098 : sta !TMP1   ; cur max_tx
    lda.l $70009A : sta !TMP2   ; cur min_ty
    lda.l $70009C : sta !TMP3   ; cur max_ty

    lda !VR_BUF_IDX
    bne .st_buf_b

    ; Union with Buf A previous bounds
    lda !BUF_A_MINTX : cmp !TMP0 : bcs .ua_x0
    sta !DMA_MINTX : bra .ua_x1
.ua_x0:
    lda !TMP0 : sta !DMA_MINTX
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
.ua_y0:
    lda !TMP2 : sta !DMA_MINTY
.ua_y1:
    lda !BUF_A_MAXTY : cmp !TMP3 : bpl .ua_y2
    lda !TMP3
.ua_y2:
    sec : sbc !DMA_MINTY : bmi .st_empty
    inc a : sta !DMA_NROWS

    lda !TMP0 : sta !BUF_A_MINTX
    lda !TMP1 : sta !BUF_A_MAXTX
    lda !TMP2 : sta !BUF_A_MINTY
    lda !TMP3 : sta !BUF_A_MAXTY
    lda #$0000 : sta !DMA_VRAM_ROW
    bra .st_copy

.st_buf_b:
    lda !BUF_B_MINTX : cmp !TMP0 : bcs .ub_x0
    sta !DMA_MINTX : bra .ub_x1
.ub_x0:
    lda !TMP0 : sta !DMA_MINTX
.ub_x1:
    lda !BUF_B_MAXTX : cmp !TMP1 : bpl .ub_x2
    lda !TMP1
.ub_x2:
    sec : sbc !DMA_MINTX : bmi .st_empty
    inc a : sta !DMA_NCOLS

    lda !BUF_B_MINTY : cmp !TMP2 : bcs .ub_y0
    sta !DMA_MINTY : bra .ub_y1
.ub_y0:
    lda !TMP2 : sta !DMA_MINTY
.ub_y1:
    lda !BUF_B_MAXTY : cmp !TMP3 : bpl .ub_y2
    lda !TMP3
.ub_y2:
    sec : sbc !DMA_MINTY : bmi .st_empty
    inc a : sta !DMA_NROWS

    lda !TMP0 : sta !BUF_B_MINTX
    lda !TMP1 : sta !BUF_B_MAXTX
    lda !TMP2 : sta !BUF_B_MINTY
    lda !TMP3 : sta !BUF_B_MAXTY
    lda #$3000 : sta !DMA_VRAM_ROW
    bra .st_copy

.st_empty:
    stz !DMA_TILES
    jmp .st_arm

.st_copy:
    ; DMA_VRAM_ROW += DMA_MINTY * 16 (16 words per 4bpp tile)
    lda !DMA_MINTY
    asl a : asl a : asl a : asl a
    clc : adc !DMA_VRAM_ROW
    sta !DMA_VRAM_ROW

    ; DMA_COL_B = DMA_NROWS * 32 (32 bytes per 4bpp tile)
    lda !DMA_NROWS
    asl a : asl a : asl a : asl a : asl a
    sta !DMA_COL_B

    ; DMA_TILES = DMA_NCOLS * DMA_NROWS
    sep #$20
    lda !DMA_NCOLS : sta $4202
    lda !DMA_NROWS : sta $4203
    nop : nop : nop : nop
    rep #$20
    lda $4216 : sta !DMA_TILES

    ; DMA DMA_NCOLS columns from SRAM $70:($0400 + col*768 + minty*32) -> WRAM $7F:0000+ via $2180!
    lda !DMA_MINTY
    asl a : asl a : asl a : asl a : asl a
    sta !TMP0                   ; row byte offset

    lda !DMA_MINTX
    xba : sta !TMP1             ; col * 256
    asl a : clc : adc !TMP1     ; col * 768
    clc : adc #$0400 : adc !TMP0
    sta !TMP2                   ; running SRAM src addr

    ; Set WRAM $2181..$2183 = $7F:0000 (bank bit 0 = 1 -> $7F)
    sep #$20
    stz $2181 : stz $2182
    lda #$01 : sta $2183

    rep #$20
    lda !DMA_NCOLS : sta !TMP1
.cp_col_lp:
    lda #$8000 : sta $4300      ; DMA Ch 0: 1-byte write to $2180 (WMDATA)
    lda !TMP2  : sta $4302      ; SRAM src addr
    lda !DMA_COL_B : sta $4305  ; byte count
    sep #$20
    lda #$70 : sta $4304        ; src bank $70 (Cart SRAM)
    lda #$01 : sta $420B        ; Go Ch 0!
    rep #$20
    lda !TMP2 : clc : adc #$0300 : sta !TMP2
    dec !TMP1
    bne .cp_col_lp

.st_arm:
    rep #$20
    lda !VR_BUF_IDX : sta !PEND_BUF_IDX
    eor #$0001 : sta !VR_BUF_IDX
    lda #$0001 : sta !DMA_PENDING
    rts

; ============================================================================
; InitBg1Tilemap: 224x192 column-major viewport @ (col 2..29, row 3..26), Pal 1, Prio 1
; ============================================================================
InitBg1Tilemap:
    sep #$20
    lda #$80 : sta $2115
    rep #$30
    lda #$2C00 : sta $2116
    ldy #$0000                  ; row 0..31
.bg1_row:
    ldx #$0000                  ; col 0..31
.bg1_col:
    cpy.w #3  : bcc .bg1_blank
    cpy.w #27 : bcs .bg1_blank
    cpx.w #2  : bcc .bg1_blank
    cpx.w #30 : bcs .bg1_blank
    ; tile = (col - 2) * 24 + (row - 3), priority 1 + Palette 1 ($2400)
    txa : sec : sbc.w #2
    asl a : asl a : asl a       ; *8
    sta !TMP0
    asl a : clc : adc !TMP0     ; *24
    sta !TMP0
    tya : sec : sbc.w #3
    clc : adc !TMP0
    ora #$2400
    sta $2118
    bra .bg1_next
.bg1_blank:
    lda #$02A0                  ; transparent zero tile (VRAM $2A00 / $5A00)
    sta $2118
.bg1_next:
    inx : cpx.w #32 : bne .bg1_col
    iny : cpy.w #32 : bne .bg1_row
    rts

; ============================================================================
; InitBg2FloorMap: 32x32 repeating warm wood-plank + woven-rug floor @ $5C00
; ============================================================================
InitBg2FloorMap:
    sep #$20
    lda #$80 : sta $2115
    rep #$30
    lda #$5C00 : sta $2116
    ldy #$0000
.bg2_row:
    ldx #$0000
.bg2_col:
    ; Put a woven rug patch in the middle (col 10..21, row 10..21)
    cpy.w #10 : bcc .wood
    cpy.w #22 : bcs .wood
    cpx.w #10 : bcc .wood
    cpx.w #22 : bcs .wood
    lda #$0003                  ; woven rug tile
    bra .bg2_wr
.wood:
    tya : and #$0001
    bne .w_dark
    txa : and #$0003
    beq .w_seam
    lda #$0000
    bra .bg2_wr
.w_seam:
    lda #$0002
    bra .bg2_wr
.w_dark:
    lda #$0001
.bg2_wr:
    sta $2118
    inx : cpx.w #32 : bne .bg2_col
    iny : cpy.w #32 : bne .bg2_row
    rts

; ============================================================================
; WRAM-RESIDENT CODE ($7E:0200..$7E:08FF) — Safe while SuperFX RON=1!
; ============================================================================
WramCodeSrc:
base $0200

; Fixed 4-byte-aligned jump table at $7E:0200, $7E:0204, $7E:0208, $7E:020C
WramNmiEntry:
    jmp WramNmiHandler : nop    ; $0200..$0203 (4 bytes)
WramIrqEntry:
    jmp WramIrqHandler : nop    ; $0204..$0207 (4 bytes)
WramBuildOamEntry:
    jsr WramBuildOam : rtl      ; $0208..$020B (4 bytes)
WramRunGsuEntry:
    jsr WramRunGsuAndDma : rtl  ; $020C..$020F (4 bytes)

; ---- 60 FPS NMI Handler (runs in WRAM while SuperFX renders in parallel!) ----
WramNmiHandler:
    rep #$30
    pha : phx : phy : phb : phd
    lda #$0000 : tcd
    sep #$20
    lda #$00 : pha : plb
    lda $4210                   ; acknowledge NMI

    ; 1. Update 60 FPS scrolling BG2 wood floor (BG2HOFS = BALL_X, BG2VOFS = BALL_Z)
    lda !TEL_BALL_X   : sta $210F
    lda !TEL_BALL_X+1 : sta $210F
    lda !TEL_BALL_Z   : sta $2110
    lda !TEL_BALL_Z+1 : sta $2110

    ; 2. DMA 544B OAM shadow buffer -> OAM on Channel 1 (zero conflict with Ch 0!)
    lda !IN_DMA
    bne .skip_oam
    rep #$20
    stz $2102
    lda #$0400 : sta $4310
    lda.w #!OAM_BUF : sta $4312
    lda.w #544 : sta $4315
    sep #$20
    lda #$7E : sta $4314
    lda #$02 : sta $420B
.skip_oam:

    ; 3. Read SNES Joypad 1 ($4218)
.wait_joy:
    lda $4212
    and #$01
    bne .wait_joy
    rep #$20
    lda $4218
    sta !JOY_CUR
    lda !JOY_PREV : eor #$FFFF : and !JOY_CUR
    ora !JOY_NEW : sta !JOY_NEW
    lda !JOY_CUR : sta !JOY_PREV

    inc !TEL_VBLANKS
    lda #$0001 : sta !NMI_FLAG

    ; 4. 60 FPS D-pad movement (2 px/VBlank, clamped to [32..480]) + accumulate GSU roll deltas!
    lda !JOY_CUR
    bit #$0100                  ; RIGHT
    beq .no_rt
    lda !TEL_BALL_X : cmp.w #480 : bcs .no_rt
    inc a : inc a : sta !TEL_BALL_X
    inc !ACC_DX : inc !ACC_DX
.no_rt:
    lda !JOY_CUR
    bit #$0200                  ; LEFT
    beq .no_lt
    lda !TEL_BALL_X : cmp.w #32 : bcc .no_lt
    dec a : dec a : sta !TEL_BALL_X
    dec !ACC_DX : dec !ACC_DX
.no_lt:
    lda !JOY_CUR
    bit #$0800                  ; UP
    beq .no_up
    lda !TEL_BALL_Z : cmp.w #32 : bcc .no_up
    dec a : dec a : sta !TEL_BALL_Z
    dec !ACC_DZ : dec !ACC_DZ
.no_up:
    lda !JOY_CUR
    bit #$0400                  ; DOWN
    beq .no_dn
    lda !TEL_BALL_Z : cmp.w #480 : bcs .no_dn
    inc a : inc a : sta !TEL_BALL_Z
    inc !ACC_DZ : inc !ACC_DZ
.no_dn:

    lda !SPARK_TIMER
    beq .no_sp_dec
    dec !SPARK_TIMER
.no_sp_dec:

    ; 5. Rebuild 60 FPS OAM shadow buffer right here in WRAM!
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

; ---- WramBuildOam: Build 60 FPS OAM sprites (Pusher, Shadow, Sparkle, Pickups, HUD) ----
WramBuildOam:
    rep #$30
    ; Hide all 128 OAM sprites (Y = 240) and clear high OAM table
    ldx #$0000
    lda #$F000
.clr_oam:
    sta.w !OAM_BUF,x
    inx : inx : inx : inx
    cpx.w #512
    bne .clr_oam
    ldx #$0000
    lda #$0000
.clr_hi:
    sta.w !OAM_HI,x
    inx : inx
    cpx.w #32
    bne .clr_hi

    stz !OAM_IDX
    stz !OAM_HI_IDX

    ; --- Sprite 0: Tiny Pusher Character (16x16, tile $08, Pal 0, Prio 3) below ball ---
    lda.w #120 : sta !NMI_T0    ; X = 120
    lda.w #132 : sta !NMI_T1    ; Y = 132 (right behind bottom of Katamari ball!)
    lda.w #$3008                ; prio 3, pal 0, tile $08
    jsr WramEmit16x16

    ; --- Sprite 1: Contact Shadow (16x16, tile $0A, Pal 0, Prio 1 behind ball) ---
    lda.w #120 : sta !NMI_T0
    lda.w #130 : sta !NMI_T1
    lda.w #$100A                ; prio 1, pal 0, tile $0A
    jsr WramEmit16x16

    ; --- Sprite 2 (optional): Pickup Sparkle Burst (16x16, tile $0C, Pal 0, Prio 3) ---
    lda !SPARK_TIMER
    beq .no_spark
    lda !SPARK_X : sta !NMI_T0
    lda !SPARK_Y : sta !NMI_T1
    lda.w #$300C
    jsr WramEmit16x16
.no_spark:

    ; (All pickups are rendered in real 3DGS by GsuXformWorldPickups — zero 2D OAM pickups!)

    ; --- Minimal Top-Left 8x8 OAM HUD: "S" + 3-digit SPLATS, "I" + 2-digit ITEMS ---
    lda.w #12 : sta !NMI_T0
    lda.w #10 : sta !NMI_T1
    lda.w #$302A : jsr WramEmit8x8  ; 'S'

    ; 3-digit TEL_SPLATS (224..900)
    lda !TEL_SPLATS : sta !NMI_T2
    lda.w #22 : sta !NMI_T0
    jsr WramEmitDec3

    lda.w #56 : sta !NMI_T0
    lda.w #$302C : jsr WramEmit8x8  ; 'I'
    lda !TEL_ITEMS : sta !NMI_T2
    lda.w #66 : sta !NMI_T0
    jsr WramEmitDec2

    ; Top-right "F" + 2-digit FPS
    lda.w #216 : sta !NMI_T0
    lda.w #$302D : jsr WramEmit8x8  ; 'F'
    lda !TEL_FPS : sta !NMI_T2
    lda.w #226 : sta !NMI_T0
    jsr WramEmitDec2
    rts

; Emit 16x16 OAM sprite: !NMI_T0=X(0..247), !NMI_T1=Y(0..215), A=(attr<<8)|tile
WramEmit16x16:
    rep #$30
    ldx !OAM_IDX
    cpx.w #512 : bcs .e16_done
    sta.w !OAM_BUF+2,x
    sep #$20
    lda !NMI_T0 : sta.w !OAM_BUF+0,x
    lda !NMI_T1 : sta.w !OAM_BUF+1,x
    ; Set size bit (bit 1 of 2-bit pair) in OAM_HI[OAM_HI_IDX >> 2]
    rep #$20
    lda !OAM_HI_IDX
    lsr a : lsr a
    tay
    lda !OAM_HI_IDX : and #$0003
    sep #$20
    beq .sh0
    cmp #$01 : beq .sh1
    cmp #$02 : beq .sh2
    lda #$80 : bra .set_sz
.sh0:
    lda #$02 : bra .set_sz
.sh1:
    lda #$08 : bra .set_sz
.sh2:
    lda #$20
.set_sz:
    ora.w !OAM_HI,y
    sta.w !OAM_HI,y
    rep #$20
    lda !OAM_IDX : clc : adc.w #4 : sta !OAM_IDX
    inc !OAM_HI_IDX
.e16_done:
    rts

; Emit 8x8 OAM sprite: !NMI_T0=X, !NMI_T1=Y, A=(attr<<8)|tile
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

; Emit 3-digit decimal !NMI_T2 at (!NMI_T0, !NMI_T1)
WramEmitDec3:
    rep #$30
    lda !NMI_T2 : ldx #$0000
.d3_100:
    cmp.w #100 : bcc .d3_100_done
    sec : sbc.w #100 : inx : bra .d3_100
.d3_100_done:
    sta !NMI_T2
    txa : ora.w #$3020 : jsr WramEmit8x8
    lda !NMI_T0 : clc : adc.w #8 : sta !NMI_T0
WramEmitDec2:
    rep #$30
    lda !NMI_T2 : ldx #$0000
.d2_10:
    cmp.w #10 : bcc .d2_10_done
    sec : sbc.w #10 : inx : bra .d2_10
.d2_10_done:
    sta !NMI_T2
    txa : ora.w #$3020 : jsr WramEmit8x8
    lda !NMI_T0 : clc : adc.w #8 : sta !NMI_T0
    lda !NMI_T2 : ora.w #$3020 : jsr WramEmit8x8
    rts

; ---- WramRunGsuAndDma: Launch GSU-2, overlap VRAM DMA of previous frame, wait GSU ----
WramRunGsuAndDma:
    sep #$20
    lda #$39 : sta $303A        ; SCMR = 4bpp, 192px, RON=1, RAN=1
    lda #$01 : sta $3034        ; PBR = Bank $01
    rep #$20
    lda #$8000 : sta $301E      ; R15 = GsuMain -> GSU GO!

    ; While GSU renders Frame N+1 in parallel, DMA staged Frame N (WRAM $7F -> VRAM)!
    lda !DMA_PENDING
    beq .wait_gsu
    stz !DMA_PENDING
    jsr WramDmaFramebufferAndSwap

.wait_gsu:
    sep #$20
    lda $3030
    and #$20
    bne .wait_gsu
    lda #$21 : sta $303A        ; RON=0, RAN=0
    rts

; ---- Overlapped Forced-Blank WRAM $7F -> VRAM Dirty-Rect DMA + Buffer Flip ----
WramDmaFramebufferAndSwap:
    rep #$20
    stz !DMA_WRAM_PTR
    lda !DMA_MINTX : sta !DMA_COL_CUR

    lda !DMA_TILES
    cmp.w #224                  ; <= 223 4bpp tiles (7,136 B): 1 VBlank!
    bcs .multi_chunk

    jsr WramWaitLine208Blank
    rep #$20
    lda !DMA_TILES
    beq .do_flip
    lda !DMA_NCOLS
    jsr WramDmaDirtyCols
    bra .do_flip

.multi_chunk:
    cmp.w #448                  ; 224..447 tiles: 2 VBlanks; >= 448 tiles: 3 VBlanks!
    bcs .three_chunks

    lda !DMA_NCOLS : lsr a : sta !DMA_C1
    jsr WramWaitLine208Blank
    rep #$20
    lda !DMA_C1
    jsr WramDmaDirtyCols
    sep #$20
    stz !IN_DMA
    lda #$0F : sta $2100

    jsr WramWaitLine208Blank
    rep #$20
    lda !DMA_NCOLS : sec : sbc !DMA_C1
    jsr WramDmaDirtyCols
    bra .do_flip

.three_chunks:
    ; DMA_NCOLS is 19..28 here -> split into 9 + 9 + (cols - 18)
    jsr WramWaitLine208Blank
    rep #$20
    lda.w #9
    jsr WramDmaDirtyCols
    sep #$20
    stz !IN_DMA
    lda #$0F : sta $2100

    jsr WramWaitLine208Blank
    rep #$20
    lda.w #9
    jsr WramDmaDirtyCols
    sep #$20
    stz !IN_DMA
    lda #$0F : sta $2100

    jsr WramWaitLine208Blank
    rep #$20
    lda !DMA_NCOLS : sec : sbc.w #18
    jsr WramDmaDirtyCols

.do_flip:
    sep #$20
    lda !PEND_BUF_IDX
    bne .show_b
    lda #$70 : bra .set_bg      ; BG1=$0000 (Buf A), BG2=$7000
.show_b:
    lda #$73                    ; BG1=$3000 (Buf B), BG2=$7000
.set_bg:
    sta $210B
    rep #$20
    inc !TEL_FRAMES
    sep #$20
    stz !IN_DMA
    lda #$0F : sta $2100
    rts

WramDmaDirtyCols:
    rep #$20
    sta !DMA_COL_REM
.wdc_lp:
    lda !DMA_COL_CUR
    xba : sta !TMP0             ; col * 256
    lsr a : clc : adc !TMP0     ; col * 384 VRAM words (24 tiles x 16 words)
    clc : adc !DMA_VRAM_ROW
    sta $2116
    lda #$1801 : sta $4300
    lda !DMA_WRAM_PTR : sta $4302
    lda !DMA_COL_B : sta $4305
    sep #$20
    lda #$80 : sta $2115
    lda #$7F : sta $4304
    lda #$01 : sta $420B
    rep #$20
    lda !DMA_WRAM_PTR : clc : adc !DMA_COL_B : sta !DMA_WRAM_PTR
    inc !DMA_COL_CUR
    dec !DMA_COL_REM
    bne .wdc_lp
    rts

WramWaitLine208Blank:
    rep #$20
    stz !IRQ_FLAG
    lda.w #208 : sta $4209
    sep #$20
    lda $4211
    lda #$A1 : sta $4200        ; NMI + V-IRQ + Auto-Joy
    cli
.ww_lp:
    wai
    rep #$20
    lda !IRQ_FLAG
    beq .ww_lp
    sep #$20
    lda #$81 : sta $4200
    sei
    lda #$01 : sta !IN_DMA
    lda #$80 : sta $2100        ; Forced blank ON at scanline 208
    rts

assert pc() <= $08FF, "WRAM code exceeded $0200..$08FF!"
base off
WramCodeEnd:

; ---- Bank $00 Embedded Prototype Assets ----
ZeroWord:
    dw $0000
PaletteData:
    incbin "../out/palette.bin"
Bg2TilesData:
    incbin "../out/bg2_tiles.bin"
OamTilesData:
    incbin "../out/oam_tiles.bin"
PickupsData:
    incbin "../out/pickups.bin"

; ============================================================================
; Bank $01: SuperFX GSU-2 Splatamari Engine ($01:8000)
; ============================================================================
incsrc "gsu_splatamari.asm"

; ============================================================================
; Bank $02..$03 (GSU Linear Bank $41): Shared 3DGS Math + Stamp LUTs
; ============================================================================
org $028000
    incbin "../../../snes/gaussian-splats/rom/out/luts.bin"

org $02B000
    incbin "../../../snes/gaussian-splats/rom/out/speed_luts.bin"

; (stamp_luts.bin is embedded at file offset 0x17000 = GSU $41:7000..$FA0F by build.py)

; ============================================================================
; Bank $04 (GSU Linear Bank $42:$0000): Core Ball + 4x48 Junk Splat Clusters
; ============================================================================
org $048000
    incbin "../out/splatamari_bank42.bin"

org $07FFFF
    db $00
