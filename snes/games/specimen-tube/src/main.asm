; ============================================================================
; SPECIMEN TUBE — Metroid-Inspired SNES SuperFX 3DGS Containment Chamber
; ============================================================================
;   - 30 FPS SuperFX GSU-2 Mode 3 8bpp (208 colors: 20x8 Real-Time 3D Directional Lit + 48 live 60fps!)
;   - 60 FPS 360-deg Panoramic Ceres Research Lab (BG2 scrolls 1:1 with 3D camera orbit!)
;   - Real-Time 3D Directional World-Space Lighting synced 1:1 with the Lab Skylight Window!
;   - Hardware Additive Color Math ($2131=$10) curved glass reflections & sweeping laser scanner!
;   - 60 FPS Bioluminescent Palette Cycling + subtle HDMA Ch 5 underwater silk tentacle ripple!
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

; Telemetry ($0010..$0023 — read by verify_tube.py)
!TEL_VBLANKS  = $10
!TEL_FRAMES   = $12
!TEL_LASTVBL  = $14
!TEL_YAW      = $16     ; 0..255 live 360-deg camera orbit yaw
!TEL_PITCH    = $18     ; signed camera pitch (-40..+40)
!TEL_LIGHT    = $1A     ; 0..255 spotlight offset (0 = locked to lab skylight!)
!TEL_SCAN_Y   = $1C     ; 0=off, else 48..172 laser scanner Y
!TEL_VISIBLE  = $1E
!TEL_FPS      = $20

!JOY_PREV     = $22
!JOY_NEW      = $24
!PREV_VBL     = $26
!RENDER_MODE  = $28     ; 0=GAUS, 1=PTS
!GLASS_MODE   = $2A     ; 0=solid liquid-glass, 1=translucent additive ghost-glass
!AUTO_ORBIT   = $2C     ; 1=smooth cinematic 60fps auto-orbit, 0=manual orbit
!CAM_YAW_FP   = $2E     ; Q8.8 smooth 60fps camera orbit yaw (high byte = 0..255!)
!CAM_PITCH    = $30     ; signed pitch (-36..+36)
!LIGHT_OFF    = $32     ; 0..255 manual spotlight offset (Q/E -> SNES L/R)
!SAT_ANG      = $34     ; 0..63 live 3D orbital angle for 3 golden bio-orbs
!SPEC_TICK    = $36     ; specimen biological animation clock
!SCAN_Y       = $38     ; 0=off, 48..172 laser scanner sweep Y
!STARTLE_TMR  = $3A     ; gentle bell pulse reaction when scanner passes or glass tapped!
!BOSS_OY      = $3C
!BOSS_OZ      = $3E
!TEL_HP       = $40     ; telemetry: specimen HP (32..0)
!TEL_ORBS     = $42     ; telemetry: intact golden shield orbs (3..0)
!TEL_CHIPS    = $44     ; telemetry: 3D quadrant armor breach mask ($00..$F0)
!TEL_PROJ_Z   = $46     ; telemetry: active boss 3D fireball Z (0..48)
!TEL_DODGES   = $48     ; telemetry: clean 3D orbital dodges!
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
!NMI_T3       = $90
!DMA_ACTIVE   = $92
!SPEC_HP      = $94     ; specimen HP (32 -> 0)
!ORB_HP_0     = $96     ; 3 words ($96,$98,$9A): per-orb HP (3 -> 0)
!ORB_SHAT_0   = $9C     ; 3 words ($9C,$9E,$A0): 0=intact, 1..18=3D shatter, $FFFF=gone
!SHOT_TMR     = $A2     ; 0=idle, 8..1=twin converging 3D plasma bolts
!SHOT_CD      = $A4     ; fire cooldown (VBlanks)
!RETICLE_Y    = $A6     ; 3D reticle screen Y (tracks pitch!)
!HIT_BURST    = $A8     ; 3D impact flare timer
!HIT_FLASH    = $AA     ; 0..6 -> real-time 3D impact lighting on front hemisphere!
!BOSS_RECOIL  = $AC     ; 0..$1200 -> physical 3D Z-recoil into cylinder!
!CHIP_BITS    = $AE     ; 4-bit 3D quadrant armor breach mask ($10/$20/$40/$80)
!DEATH_STEP   = $B0     ; 0=alive, 1..48=3D dissolution + laser overdrive
!LOCK_ON      = $B2     ; 1=golden 3D lock-on active!
!LOCK_ORB_IDX = $B4     ; $FFFF=none, 0/2/4=intact orb lined up in front of reticle!
!ATK_CD       = $B6     ; boss 3D fireball cooldown
!PROJ_Z       = $B8     ; 0=off, 1..48=outgoing 3D boss plasma orb depth
!PROJ_YAW     = $BA     ; world-space yaw angle of boss fireball (orbit to dodge!)
!DMG_SHAKE    = $BC     ; screen shudder if boss fireball hits glass!
!ORBS_ALIVE   = $BE     ; 3..0 surviving golden orbs
!BUB_TICK     = $C0     ; rising 3D micro-bubble clock
!CAP_DY       = $C2     ; vertical pitch parallax offset for 3D cylinder caps
!RIB_ANG      = $C4     ; temp angle for 3D cylinder ribs & LEDs
!SHOT_HIT_PND = $C6     ; 1=converging 3D shot just struck surface!
!SHOT_YAW     = $C8     ; world yaw locked when slow 3D plasma beam was fired!
!SHOT_TY      = $CA     ; reticle Y locked when slow 3D plasma beam was fired!
!SCAN_Z_TMR   = $CC     ; 0=off, 1..64=front-to-back 3D Z-depth CT-scan slice!

; WRAM Tables ($7E:1000..$7E:16FF; WRAM code lives in $0200..$0FFF)
!OAM_BUF        = $1400   ; 544 B ($1400..$161F)
!OAM_HI         = $1600
!HDMA_LAB_WRAM  = $1000   ; 288 B HDMA Ch 2 lab ambient lighting gradient
!BG1_HOFS_WRAM  = $1140   ; 64 B HDMA Ch 5 subtle 60fps underwater tentacle silk ripple
!SIN64_WRAM   = $1180   ; 64 B smooth signed int8 sine LUT (-32..+32)
!CYC_WRAM     = $1200   ; 192 B (3 x 64B doubled 60fps bioluminescent cyclic rings)

; ---- SNES SuperFX LoROM Header ($00:FFB0..$00:FFFF) ----
org $00FFB0
    db "01"
    db "TUBE"
    db 0,0,0,0,0,0
    db $00
    db $06              ; 64 KB Expansion SRAM
    db $00, $00

org $00FFC0
    db "SPECIMEN TUBE 3DGS   "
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
; Bank $00: 65816 Boot, Mode 3 Lab Chamber Setup & 30 FPS Main Loop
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
    lda #$00 : pha : plb

    ; Forced blank & PPU clear
    lda #$80 : sta $2100
    stz $4200 : stz $420B : stz $420C
    stz $2105 : stz $2106 : stz $2107 : stz $2108 : stz $2109
    stz $210B : stz $210C
    stz $212C : stz $212D : stz $2130 : stz $2131

    ; Zero Direct Page
    rep #$30
    ldx #$0000
.clr_dp:
    stz $0000,x
    inx : inx
    cpx #$0100 : bne .clr_dp

    ; Copy WRAM-resident NMI / DMA / 60fps Orbit code -> $7E:0200
    ldx #$0000
.cp_wram:
    lda.l WramCodeSrc,x
    sta.l $7E0200,x
    inx : inx
    cpx.w #WramCodeEnd-WramCodeSrc+1
    bcc .cp_wram

    ; Install SuperFX RON=1 hardware NMI ($0108) & IRQ ($010C) WRAM trampolines!
    sep #$20
    lda #$4C : sta $0108 : sta $010C
    rep #$20
    lda.w #$0200 : sta $0109
    lda.w #$0204 : sta $010D

    ; Clear 64 KB VRAM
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

    ; Mode 3: BG1=8bpp (208-col 3DGS Specimen), BG2=4bpp (360-deg Ceres Lab), OAM Pal 4 Additive Glass!
    lda #$03 : sta $2105
    lda #$78 : sta $2107        ; BG1 map @ $7800
    lda #$7C : sta $2108        ; BG2 map @ $7C00
    lda #$70 : sta $210B        ; BG1 tiles @ $0000, BG2 tiles @ $7000
    lda #$03 : sta $2101        ; OAM tiles @ $6000, 8x8 / 16x16
    lda #$13 : sta $212C        ; Main: BG1 + BG2 + OBJ
    lda #$03 : sta $212D        ; Sub: BG1 + BG2 (addend for glowing glass reflections & scanner!)
    lda #$02 : sta $2130        ; CGWSEL: Subscreen color math everywhere
    lda #$10 : sta $2131        ; CGADSUB: ADD on OBJ Pal 4..7 (curved glass sheen + scanner!)

    ; Upload 512B CGRAM Palette
    stz $2121
    rep #$20
    lda #$2200 : sta $4300
    lda.w #PaletteData : sta $4302
    lda.w #512 : sta $4305
    sep #$20
    stz $4304
    lda #$01 : sta $420B

    ; Upload BG2 Lab Tiles (512 B) -> VRAM $7000
    lda #$80 : sta $2115
    rep #$20
    lda #$7000 : sta $2116
    lda #$1801 : sta $4300
    lda.w #Bg2TilesData : sta $4302
    lda.w #512 : sta $4305
    sep #$20
    stz $4304
    lda #$01 : sta $420B

    ; Upload BG2 32x32 Panoramic Lab Map (2,048 B) -> VRAM $7C00
    rep #$20
    lda #$7C00 : sta $2116
    lda #$1801 : sta $4300
    lda.w #Bg2MapData : sta $4302
    lda.w #2048 : sta $4305
    sep #$20
    stz $4304
    lda #$01 : sta $420B

    ; Upload OAM Containment Tube Sprites (4,096 B) -> VRAM $6000
    rep #$20
    lda #$6000 : sta $2116
    lda #$1801 : sta $4300
    lda.w #OamTilesData : sta $4302
    lda.w #4096 : sta $4305
    sep #$20
    stz $4304
    lda #$01 : sta $420B

    ; Build BG1 184x128 viewport centered inside the glass cylinder (col 4..26, row 6..21 -> Y=48..175!)
    jsr InitBg1Tilemap

    ; Init GSU-2 registers (21.47 MHz, 8bpp 128px column-major framebuffer @ $70:0400)
    sep #$20
    lda #$01 : sta $3039
    lda #$A0 : sta $3037
    lda #$01 : sta $3038
    lda #$03 : sta $303A

    ; Zero GSU SRAM header ($70:0000..$70:01FF)
    rep #$30
    ldx #$0000
    lda #$0000
.clr_sram:
    sta.l $700000,x
    inx : inx
    cpx #$0200 : bne .clr_sram

    ; Copy HDMA Lab Gradient (288B -> $1000), Sin64 (64B -> $1180), CycPal (192B -> $1200) to WRAM
    ldx #$0000
.cp_hdma:
    lda.l HdmaLabData,x : sta.l $7E1000,x
    inx : inx
    cpx.w #288 : bne .cp_hdma
    ldx #$0000
.cp_s64:
    lda.l Sin64Data,x : sta.l $7E1180,x
    inx : inx
    cpx.w #64 : bne .cp_s64
    ldx #$0000
.cp_cyc:
    lda.l CycPalData,x : sta.l $7E1200,x
    inx : inx
    cpx.w #192 : bne .cp_cyc

    ; Configure 2 WRAM HDMA Channels (Ch 2: Lab Backdrop Gradient, Ch 5: Subtle Underwater Silk Ripple!)
    sep #$20
    lda #$03 : sta $4320 : lda #$21 : sta $4321
    lda #$02 : sta $4350 : lda #$0D : sta $4351
    rep #$20
    lda.w #!HDMA_LAB_WRAM : sta $4322
    lda.w #!BG1_HOFS_WRAM : sta $4352
    sep #$20
    lda #$7E : sta $4324 : sta $4354

    jsr ResetTubeState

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

    ; Enable NMI + Auto-Joypad, unblank screen
    lda $4210
    lda #$81 : sta $4200
    lda #$0F : sta $2100

; ============================================================================
; Main Loop: 3D Directional Lab Lighting + Orbiting Bio-Orbs + 30 FPS GSU-2!
; ============================================================================
MainLoop:
    rep #$20
    lda !TEL_VBLANKS : sta !PREV_VBL

    ; Handle button edge toggles
    lda !JOY_NEW
    bit #$1000 : beq .no_rst    ; START (R) -> reset camera & auto-orbit
    jsr ResetTubeState
.no_rst:
    lda !JOY_NEW
    bit #$0040 : beq .no_x      ; X -> toggle GAUS / PTS
    lda !RENDER_MODE : eor #$0001 : sta !RENDER_MODE
.no_x:
    lda !JOY_NEW
    bit #$2000 : beq .no_sel    ; SELECT (G) -> toggle Solid Glass / Translucent Ghost-Glow!
    lda !GLASS_MODE : eor #$0001 : sta !GLASS_MODE
.no_sel:
    lda !JOY_NEW
    bit #$4000 : beq .no_y      ; Y (C) -> toggle Auto-Orbit ON/OFF
    lda !AUTO_ORBIT : eor #$0001 : sta !AUTO_ORBIT
.no_y:
    lda !JOY_NEW
    bit #$0080 : beq .no_scan   ; A (Shift/V) -> Front-to-Back 3D Z-Depth "CT-Scan" Volumetric Slice!
    lda !SCAN_Z_TMR : bne .no_scan
    lda.w #1  : sta !SCAN_Z_TMR
    lda.w #14 : sta !STARTLE_TMR
.no_scan:
    ; B (Space): Fire Slow Approaching 3D Point-Light Plasma Beam (locks world yaw so you can orbit it!)
    lda !JOY_CUR : bit #$8000 : beq .no_fire
    lda !DEATH_STEP : beq .fire_alive
    cmp.w #20 : bcc .no_fire
    jsr ResetTubeState : bra .no_fire
.fire_alive:
    lda !SHOT_CD : bne .no_fire
    lda !SHOT_TMR : bne .no_fire
    lda.w #28 : sta !SHOT_TMR   ; slow 28-frame (~0.47s) visible 3D approach lighting the jellyfish as it nears!
    lda.w #32 : sta !SHOT_CD
    lda !TEL_YAW   : sta !SHOT_YAW
    lda !RETICLE_Y : sta !SHOT_TY
.no_fire:
    stz !JOY_NEW

    ; Advance serene biological breathing & orbital bio-orbs
    inc !SPEC_TICK
    inc !SAT_ANG

    ; 0. Real-Time 3D Target Lock-On Check (is an intact golden orb swinging across the FRONT of our 3D reticle?)
    lda #$FFFF : sta !LOCK_ORB_IDX
    stz !LOCK_ON
    lda !TEL_YAW : lsr a : lsr a : and #$003F : sta !TMP0 ; cam_a (0..63)
    lda !SAT_ANG : lsr a : and #$003F : sta !TMP2         ; orb0_a (0..63)
    ldx #$0000
.lk_lp:
    lda !ORB_SHAT_0,x : bne .lk_nxt ; only intact orbs!
    lda !TMP2 : sec : sbc !TMP0 : and #$003F ; delta = (orb_a - cam_a) & 63; FRONT CENTER = 48!
    cmp.w #41 : bcc .lk_nxt
    cmp.w #56 : bcs .lk_nxt
    stx !LOCK_ORB_IDX
    lda.w #1 : sta !LOCK_ON
    bra .lk_done
.lk_nxt:
    lda !TMP2 : clc : adc.w #21 : and #$003F : sta !TMP2
    inx : inx : cpx.w #6 : bne .lk_lp
    ; If all 3 golden shield orbs are shattered -> core is exposed -> golden lock-on!
    lda !ORBS_ALIVE : bne .lk_done
    lda.w #1 : sta !LOCK_ON
.lk_done:

    ; 0b. Resolve 3D Converging Plasma Shot Impact!
    lda !SHOT_HIT_PND : bne + : jmp .no_hit_res : +
    stz !SHOT_HIT_PND
    lda !DEATH_STEP : beq + : jmp .no_hit_res : +
    lda.w #7     : sta !HIT_BURST
    lda.w #6     : sta !HIT_FLASH   ; real-time 3D muzzle/impact flash on front hemisphere!
    lda.w #14    : sta !STARTLE_TMR ; biological contraction flinch!
    lda.w #$1100 : sta !BOSS_RECOIL ; physical 3D depth recoil deeper into cylinder!

    ldx !LOCK_ORB_IDX : bmi .hit_specimen
    ; DIRECT 3D HIT ON AN ORBITING GOLDEN SHIELD ORB!
    lda !ORB_HP_0,x : beq .hit_specimen
    dec a : sta !ORB_HP_0,x
    bne .no_hit_res
    ; ORB SHATTERS IN 3D!!
    lda.w #1 : sta !ORB_SHAT_0,x
    lda !ORBS_ALIVE : beq .no_dec_oa
    dec a : sta !ORBS_ALIVE : sta !TEL_ORBS
.no_dec_oa:
    lda !SPEC_HP : sec : sbc.w #2 : bpl .orb_hp_ok : lda #$0000
.orb_hp_ok:
    sta !SPEC_HP : sta !TEL_HP
    bra .chk_boss_dead

.hit_specimen:
    ; Shot struck the 3D jellyfish specimen!
    lda !ORBS_ALIVE : beq .hit_unshielded
    ; Shield orbs still active -> 1 chip dmg (keep alive down to 4 HP until at least 1 orb breaks!)
    lda !SPEC_HP : cmp.w #5 : bcc .no_hit_res
    dec a : sta !SPEC_HP : sta !TEL_HP
    bra .no_hit_res
.hit_unshielded:
    ; SHIELDS DOWN -> 4x HEAVY DAMAGE + CARVE REAL 3D QUADRANT ARMOR BREACH ON FACING SIDE!
    lda !TEL_YAW : lsr a : lsr a : clc : adc.w #56 : lsr a : lsr a : lsr a : lsr a : and #$0003
    tax : lda.w #$0010
.qsh_lp:
    cpx #$0000 : beq .qsh_ok
    asl a : dex : bra .qsh_lp
.qsh_ok:
    ora !CHIP_BITS : sta !CHIP_BITS : sta !TEL_CHIPS
    lda !SPEC_HP : sec : sbc.w #4 : bpl .sp_hp_ok : lda #$0000
.sp_hp_ok:
    sta !SPEC_HP : sta !TEL_HP
.chk_boss_dead:
    lda !SPEC_HP : bne .no_hit_res
    lda.w #1  : sta !DEATH_STEP
    lda.w #48 : sta !SCAN_Y     ; Containment Laser Overdrive Finisher!
.no_hit_res:

    ; 0c. Advance 3D Orb Shatter Animations, Flash/Recoil Decay, Boss 3D Counter-Attack, & Death Dissolution!
    ldx #$0000
.os_lp:
    lda !ORB_SHAT_0,x
    beq .os_wr
    bmi .os_wr                  ; already $FFFF destroyed
    inc a
    cmp.w #19 : bcc .os_act
    lda #$FFFF : sta !ORB_SHAT_0,x : bra .os_wr
.os_act:
    sta !ORB_SHAT_0,x
    xba : asl a : asl a         ; timer << 10 -> GSU radial 3D shatter!
.os_wr:
    sta.l $7000DA,x             ; !V_ORB_STATE[k]
    inx : inx : cpx.w #6 : bne .os_lp

    lda !HIT_FLASH : beq .hf_wr
    dec a : sta !HIT_FLASH
.hf_wr:
    sta.l $7000E0               ; !V_HIT_FLASH

    lda !BOSS_RECOIL : beq .br_wr
    sec : sbc.w #$0220 : bpl .br_ok : lda #$0000
.br_ok:
    sta !BOSS_RECOIL
.br_wr:
    sta !BOSS_OZ

    lda !CHIP_BITS : sta.l $7000E2 ; !V_CHIP_BITS

    ; Boss 3D Counter-Attack (launches 3D fireball along current world yaw -> orbit left/right to dodge!)
    lda !DEATH_STEP : bne .do_death
    lda #$0000 : sta.l $7000E4  ; !V_DEATH_TMR = 0
    lda !PROJ_Z : bne .atk_done
    lda !ATK_CD : beq .fire_boss
    dec a : sta !ATK_CD
    cmp.w #16 : bcs .atk_done
    and #$0002 : beq .atk_done
    lda.w #3 : sta.l $7000E0    ; glowing telegraph pulse right before firing!
    bra .atk_done
.fire_boss:
    lda.w #1   : sta !PROJ_Z : sta !TEL_PROJ_Z
    lda !TEL_YAW : sta !PROJ_YAW
    lda.w #70  : sta !ATK_CD
    bra .atk_done
.do_death:
    inc !DEATH_STEP
    lda !DEATH_STEP
    cmp.w #22 : bne .no_sc2
    lda.w #48 : sta !SCAN_Y     ; second overdrive laser sweep!
.no_sc2:
    cmp.w #46 : bcc .d_go
    jsr ResetTubeState : bra .atk_done
.d_go:
    xba : asl a                 ; step << 9 -> graceful 3D upward stardust dissolution!
    sta.l $7000E4
.atk_done:

    ; 1. Compute Exact 3D Directional World-Space Light Vector (V_LIGHT_X, V_LIGHT_Z)
    ;    Locked 1:1 to the Lab Skylight Window on BG2 (plus optional manual Q/E LIGHT_OFF)!
    ;      V_LIGHT_X = -sin(rel_ang) * 96   (high-contrast sculptural 3D shading across dome!)
    ;      V_LIGHT_Z = -cos(rel_ang) * 96   (dramatic backlit silhouette <-> front-lit!)
    lda !TEL_YAW : clc : adc !LIGHT_OFF : and #$00FF : lsr a : lsr a ; 0..63
    sta !TMP2
    tax : lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .lx_p : ora #$FF00
.lx_p:
    sta !TMP0 : asl a : clc : adc !TMP0 ; sin * 96 (-96..+96)
    eor #$FFFF : inc a                  ; -sin * 96
    sta.l $700006                       ; !V_LIGHT_X
    lda !TMP2 : clc : adc.w #16 : and #$003F
    tax : lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .lz_p : ora #$FF00
.lz_p:
    sta !TMP0 : asl a : clc : adc !TMP0 ; cos * 96 (-96..+96)
    eor #$FFFF : inc a                  ; -cos * 96
    sta.l $700008                       ; !V_LIGHT_Z

    ; Pass live 3D camera transform + scanner beam Y!
    lda !TEL_YAW   : sta.l $700000
    lda !CAM_PITCH : and #$00FF : sta.l $700002
    lda.w #12600   : sta.l $700004 ; !V_CAMDIST (HUGE wall-to-wall specimen at 20-25 FPS!)
    lda !RENDER_MODE : sta.l $700048

    ; Scanner Y mapped to BG1 viewport coords (sy+16 = SCAN_Y - 48 + 16 = SCAN_Y - 32)
    lda !SCAN_Y : beq .sc_off
    sec : sbc.w #32 : bra .sc_st
.sc_off:
    lda #$0000
.sc_st:
    sta.l $70000A               ; !V_SCAN_Y

    ; Front-to-Back 3D Z-Depth "CT-Scan" Slice (!V_SCAN_Z: sweeps z_idx 26 -> 152 across huge dome & heart!)
    lda !SCAN_Z_TMR : beq .sz_off
    asl a : clc : adc.w #24 : bra .sz_st
.sz_off:
    lda #$0000
.sz_st:
    sta.l $7000EE               ; !V_SCAN_Z

    ; Live 3D Moving Point Light (Priority: 1) Slow Approaching Plasma Beam, 2) Impact Bloom,
    ;                             3) Outgoing Boss 3D Fireball, 4) Inside-Out Boss Charge Telegraph!)
    lda !SHOT_TMR : beq .pl_chk_hb
    ; 1) Slow Approaching Plasma Beam -> lights up nearest front dome tip first, then blooms across curve!
    lda !SHOT_YAW : sec : sbc !TEL_YAW : and #$00FF : lsr a : lsr a : tax
    lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .plsx_p : ora #$FF00
.plsx_p:
    clc : adc.w #108 : sta.l $7000E6 ; !V_PLIGHT_X (shifts cleanly if you orbit mid-flight!)
    lda !SHOT_TY : sec : sbc.w #32 : sta !TMP0
    lda !SHOT_TMR : lsr a : clc : adc !TMP0 : sta.l $7000E8 ; !V_PLIGHT_Y
    lda !SHOT_TMR : sta !TMP0 : asl a : clc : adc !TMP0     ; SHOT_TMR * 3
    sta !TMP0 : lda.w #86 : sec : sbc !TMP0 : bpl .plsz_ok : lda #$0004
.plsz_ok:
    sta.l $7000EA               ; !V_PLIGHT_Z (4 -> 83: approaches from front glass straight onto huge dome!)
    lda.w #78 : sec : sbc !SHOT_TMR : sta.l $7000EC ; !V_PLIGHT_P (50 -> 77: brightens as it nears!)
    jmp .pl_done
.pl_chk_hb:
    lda !HIT_BURST : beq .pl_chk_bp
    ; 2) Crisp 3D Impact Point-Light Bloom decaying right on the struck surface
    lda.w #108 : sta.l $7000E6
    lda !SHOT_TY : sec : sbc.w #32 : sta.l $7000E8
    lda.w #72  : sta.l $7000EA
    lda !HIT_BURST : asl a : asl a : asl a : clc : adc.w #20 : sta.l $7000EC
    jmp .pl_done
.pl_chk_bp:
    lda !PROJ_Z : beq .pl_chk_chg
    ; 3) Outgoing Boss 3D Fireball -> sweeps light OUT from hollow core -> front dome rim -> fading into glass!
    lda !PROJ_YAW : sec : sbc !TEL_YAW : and #$00FF : lsr a : lsr a : tax
    lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .plbx_p : ora #$FF00
.plbx_p:
    clc : adc.w #108 : sta.l $7000E6
    lda !PROJ_Z : lsr a : lsr a : clc : adc.w #72 : sta.l $7000E8
    lda !PROJ_Z : asl a : sta !TMP0
    lda.w #95 : sec : sbc !TMP0 : bpl .plbz_ok : lda #$0008
.plbz_ok:
    sta.l $7000EA               ; !V_PLIGHT_Z (93 inside core -> 28 front dome -> 8 glass!)
    lda.w #86 : sec : sbc !TMP0 : bpl .plbp_ok : lda #$0000
.plbp_ok:
    sta.l $7000EC               ; !V_PLIGHT_P (84 blazing inside -> fades out cleanly as it exits!)
    bra .pl_done
.pl_chk_chg:
    lda !DEATH_STEP : bne .pl_off
    lda !ATK_CD : cmp.w #18 : bcs .pl_off
    ; 4) Inside-Out Boss Charge Telegraph -> lights translucent jellyfish FROM THE INSIDE OUT!
    lda.w #108 : sta.l $7000E6
    lda.w #74  : sta.l $7000E8
    lda.w #95  : sta.l $7000EA  ; dead center inside hollow dome!
    lda.w #18  : sec : sbc !ATK_CD : sta !TMP0 : asl a : clc : adc !TMP0 : clc : adc.w #24
    sta.l $7000EC               ; builds 24 -> 75 right before launch!
    bra .pl_done
.pl_off:
    lda #$0000 : sta.l $7000EC
.pl_done:

    ; 2. Compute Live 3D Tilted Orbital Positions for the 3 Golden Bio-Orbs ($70:00C8, 120 deg apart!)
    lda !SAT_ANG : lsr a : and #$003F : sta !TMP2 ; smooth serene orbit inside the glass cylinder!
    stz !TMP3
.sat_lp:
    ; SX = cos(a) * 224 (±7,168 -> stays 100% cleanly INSIDE the curved glass cylinder walls!)
    lda !TMP2 : clc : adc.w #16 : and #$003F : tax
    lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .sc_p : ora #$FF00
.sc_p:
    asl a : asl a : asl a : asl a : asl a : sta !TMP0 ; *32
    asl a : asl a : asl a : sec : sbc !TMP0           ; *224 (±7,168)
    ldx !TMP3 : sta.l $7000C8,x : inx : inx : stx !TMP3
    ; SY = sin(a) * 96 + 600 (tilted 3D Saturn ring!) & SZ = sin(a) * 224 (passes IN FRONT OF & BEHIND dome!)
    lda !TMP2 : and #$003F : tax
    lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .ss_p : ora #$FF00
.ss_p:
    asl a : asl a : asl a : asl a : asl a : sta !TMP0 ; *32
    asl a : clc : adc !TMP0 : clc : adc.w #600        ; *96 + 600 -> SY
    ldx !TMP3 : sta.l $7000C8,x : inx : inx
    lda !TMP0 : asl a : asl a : asl a : sec : sbc !TMP0 ; *224 -> SZ (±7,168)
    sta.l $7000C8,x : inx : inx : stx !TMP3
    lda !TMP2 : clc : adc.w #21 : and #$003F : sta !TMP2
    lda !TMP3 : cmp.w #18 : beq .sat_done
    jmp .sat_lp
.sat_done:

    ; 3. Serene Biological Underwater Bell Stroke + Gentle Floating Hover + 3D S-Wave Tentacles!
    lda !SPEC_TICK : asl a : and #$007F : asl a : tax
    lda.l BellStrokeLut,x : sta !TMP0
    ; Gentle excited pulse when Containment Scanner passes!
    lda !STARTLE_TMR : beq .no_st
    dec !STARTLE_TMR
    lda !TMP0 : sec : sbc.w #1800 : sta !TMP0
.no_st:
    lda !TMP0 : sta.l $700068   ; !V_BELL_RAD
    lda !SPEC_TICK : asl a : and #$007F : asl a : tax
    lda.l BellSurgeLut,x : sta.l $70006A ; !V_CORE_DY
    clc : adc.w #120 : sta.l $700052     ; !V_BOSS_OY (centers giant dome + ribbons cleanly inside 13 tile rows!)
    lda !BOSS_OZ : sta.l $700054         ; !V_BOSS_OZ (physical 3D depth recoil on plasma impact!)

    ; Smooth double-harmonic 3D S-wave tentacles (uses smooth Sin64Data!)
    lda !SPEC_TICK : lsr a : and #$003F : tax
    lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .tw1p : ora #$FF00
.tw1p:
    asl a : asl a : asl a : asl a : asl a : asl a : asl a ; *128 (±4096 graceful underwater flow!)
    sta.l $70006C               ; !V_TENT_W1
    lda !SPEC_TICK : lsr a : clc : adc.w #16 : and #$003F : tax
    lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .tw2p : ora #$FF00
.tw2p:
    asl a : asl a : asl a : asl a : asl a : asl a : asl a
    sta.l $70006E               ; !V_TENT_W2

    ; 4. Launch GSU-2 in parallel with pure-VBlank VRAM DMA!
    jsl $7E020C

    ; 5. Read back visible count & stage dirty rect -> WRAM $7F
    rep #$20
    lda.l $70000C : sta !TEL_VISIBLE
    jsr StageDirtyRectToWram

    ; 6. Update live FPS telemetry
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
; ResetTubeState: Start at dramatic 3/4 Side-Lit Angle (YAW=196 -> skylight on right!)
; ============================================================================
ResetTubeState:
    rep #$30
    lda.w #$C400 : sta !CAM_YAW_FP ; YAW = 196 (275 deg -> blazing lab skylight on right side of tube!)
    lda.w #196   : sta !TEL_YAW
    lda.w #10    : sta !CAM_PITCH  ; slight upward 3/4 look into the hollow translucent dome!
    sta !TEL_PITCH
    stz !LIGHT_OFF : stz !TEL_LIGHT
    lda.w #1     : sta !AUTO_ORBIT ; serene cinematic 360-deg auto-pivot by default!
    stz !SCAN_Y : stz !TEL_SCAN_Y : stz !STARTLE_TMR
    stz !SPEC_TICK : stz !SAT_ANG
    lda.w #32 : sta !SPEC_HP : sta !TEL_HP
    lda.w #3  : sta !ORBS_ALIVE : sta !TEL_ORBS
    sta !ORB_HP_0 : sta !ORB_HP_0+2 : sta !ORB_HP_0+4
    stz !ORB_SHAT_0 : stz !ORB_SHAT_0+2 : stz !ORB_SHAT_0+4
    stz !SHOT_TMR : stz !SHOT_CD : stz !SHOT_HIT_PND
    stz !HIT_BURST : stz !HIT_FLASH : stz !BOSS_RECOIL : stz !BOSS_OZ
    stz !CHIP_BITS : stz !TEL_CHIPS : stz !DEATH_STEP
    stz !LOCK_ON : lda #$FFFF : sta !LOCK_ORB_IDX
    lda.w #55 : sta !ATK_CD
    stz !PROJ_Z : stz !TEL_PROJ_Z : stz !DMG_SHAKE : stz !TEL_DODGES
    lda.w #112 : sta !RETICLE_Y : sta !SHOT_TY
    stz !SCAN_Z_TMR : lda !TEL_YAW : sta !SHOT_YAW
    lda #$0000
    sta.l $7000DA : sta.l $7000DC : sta.l $7000DE
    sta.l $7000E0 : sta.l $7000E2 : sta.l $7000E4
    sta.l $7000EC : sta.l $7000EE

    ; Full 184x128 clear on reset
    lda.w #0  : sta.l $700096
    lda.w #22 : sta.l $700098
    lda.w #0  : sta.l $70009A
    lda.w #15 : sta.l $70009C
    lda.w #23 : sta !BUF_A_MINTX : sta !BUF_B_MINTX
    lda.w #$FFFF : sta !BUF_A_MAXTX : sta !BUF_B_MAXTX
    lda.w #16 : sta !BUF_A_MINTY : sta !BUF_B_MINTY
    lda.w #$FFFF : sta !BUF_A_MAXTY : sta !BUF_B_MAXTY
    stz !DMA_PENDING : stz !DMA_ACTIVE : stz !VR_BUF_IDX
    rts

; ============================================================================
; StageDirtyRectToWram: Copy 2D dirty-rect columns -> WRAM $7F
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
    xba : asl a : asl a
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
; InitBg1Tilemap: 184x128 8bpp centered dead-center inside Glass Tube (col 4..26, row 6..21 -> Y=48..175!)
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
    cpy.w #6  : bcc .bg1_blank
    cpy.w #22 : bcs .bg1_blank
    cpx.w #4  : bcc .bg1_blank
    cpx.w #27 : bcs .bg1_blank
    txa : sec : sbc.w #4
    asl a : asl a : asl a : asl a
    sta !TMP0
    tya : sec : sbc.w #6
    clc : adc !TMP0
    ora #$2000                  ; priority 1 (in front of BG2 lab room, behind OAM glass tube!)
    sta $2118
    bra .bg1_next
.bg1_blank:
    lda #$0170                  ; zeroed transparent tile ($2E00 / $5E00)
    sta $2118
.bg1_next:
    inx : cpx.w #32 : bne .bg1_col
    iny : cpy.w #32 : bne .bg1_row
    rts

; ============================================================================
; WRAM-RESIDENT CODE ($7E:0200..$7E:0BFF) — 60 FPS 360-Deg Orbit + Bioluminescence + 30 FPS DMA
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

    ; 1. Sync 60 FPS BG2 360-deg Panoramic Lab Room scroll with live 3D camera orbit yaw (+ brief hit shake!)
    lda !TEL_YAW
    ldx !DMG_SHAKE : beq .no_shk
    txa : bit #$02 : beq .shk_m
    lda !TEL_YAW : clc : adc #$03 : bra .no_shk
.shk_m:
    lda !TEL_YAW : sec : sbc #$03
.no_shk:
    sta $210F : stz $210F
    rep #$20
    lda !CAM_PITCH : cmp #$8000 : ror a
    sep #$20
    sta $2110 : xba : sta $2110
    stz $210E : stz $210E       ; BG1VOFS = 0 (specimen centered cleanly inside glass cylinder!)

    ; 2. PURE-VBLANK PPU DMAs FIRST (line 225 -> line 258 -> 30 FPS LOCKED, 0 dropped cols!)
    lda !IN_DMA : beq + : jmp .skip_dma : +

    ; 2a. 60 FPS Live Bioluminescent Palette Cycling (3 x 32B = 96B -> CGRAM 208..255!)
    rep #$20
    lda #$2200 : sta $4310
    sep #$20
    lda #$7E : sta $4314

    ; Ring 1 (CGRAM 208: aqua plasma cascading down 8 dome ribs)
    lda #208 : sta $2121
    rep #$20
    lda !TEL_VBLANKS : and #$001E : eor #$001E
    clc : adc.w #!CYC_WRAM : sta $4312
    lda.w #32 : sta $4315
    sep #$20
    lda #$02 : sta $420B

    ; Ring 2 (CGRAM 224: neon magenta-cyan shimmer around 360-deg scalloped rim & heart)
    lda #224 : sta $2121
    rep #$20
    lda !TEL_VBLANKS : and #$001E
    clc : adc.w #!CYC_WRAM+64 : sta $4312
    lda.w #32 : sta $4315
    sep #$20
    lda #$02 : sta $420B

    ; Ring 3 (CGRAM 240: golden-emerald sparkle cascade on filaments & orbiting bio-orbs)
    lda #240 : sta $2121
    rep #$20
    lda !TEL_VBLANKS : asl a : and #$001E : eor #$001E
    clc : adc.w #!CYC_WRAM+128 : sta $4312
    lda.w #32 : sta $4315
    sep #$20
    lda #$02 : sta $420B

    ; Live Hardware Translucent Ghost-Glass Toggle (G key!)
    lda !GLASS_MODE : beq .gl_solid
    lda #$02 : sta $212D
    lda #$11 : sta $2131        ; ADD glow on BG1 specimen + OAM Pal 4 glass reflections!
    bra .gl_done
.gl_solid:
    lda #$03 : sta $212D
    lda #$10 : sta $2131        ; Crisp solid 208-col liquid glass BG1 + additive glass tube sheen!
.gl_done:

    ; 2b. DMA 544B OAM Shadow Buffer -> OAM on Channel 1
    rep #$20
    stz $2102
    lda #$0400 : sta $4310
    lda.w #!OAM_BUF : sta $4312
    lda.w #544 : sta $4315
    sep #$20
    lda #$7E : sta $4314
    lda #$02 : sta $420B

    ; 2c. 4,992 B ($1380) Pure-VBlank Dynamic Byte-Budget VRAM DMA -> 6 cols/VBlank @ 13 rows = 20-25 FPS LOCKED!
    rep #$20
    lda !DMA_ACTIVE : beq .no_vram_dma
    lda !DMA_TILES : beq .nmi_flip
    lda.w #$1380 : sta !NMI_T3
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

    ; 3. Arm HDMA Ch 2 (Lab Ambient Gradient) + Ch 5 (Subtle Underwater Tentacle Silk Wave on BG1HOFS) BEFORE line 0!
    ;    BG1HOFS = -4 ($FFFC) shifts BG1 +4 px right so sx=92 lands at EXACT X=128 (dead-center of X=56..199 tube!)
    sep #$20
    lda #112 : sta.w !BG1_HOFS_WRAM+0 ; scanlines 0..111 (upper dome & orbiting orbs): rock-solid -4!
    lda #$FC : sta.w !BG1_HOFS_WRAM+1
    lda #$FF : sta.w !BG1_HOFS_WRAM+2
    lda #$24 : sta $420C        ; Enable HDMA Ch 2 ($04) + Ch 5 ($20) = $24!

    ; Build lower-tube underwater silk wave bands (scanlines 112..175, not read by HDMA until line 112!)
    rep #$20
    lda !TEL_VBLANKS : sta !NMI_T1
    ldx #$0003
    ldy #$0000                  ; 16 bands x 4 scanlines = 64 scanlines of gentle ±1..±2 px liquid flow!
.b1w_lp:
    phx
    lda !NMI_T1 : and #$003F : tax
    lda.w !SIN64_WRAM,x : and #$00FF
    bit #$0080 : beq .b1w_p : ora #$FF00
.b1w_p:
    cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a ; ±2 px silky underwater flow!
    sec : sbc.w #4              ; keep centered at BG1HOFS = -4!
    sta !NMI_T2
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
.skip_dma:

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

    ; 5. 60 FPS Smooth 360-Deg Camera Pivot + Vertical Tilt + Combat Timers + 3D Projectile Flight!
    inc !BUB_TICK
    lda !JOY_CUR : bit #$0300 : beq .chk_auto
    stz !AUTO_ORBIT             ; manual takeover on Left/Right!
    bit #$0100 : beq .chk_lt
    lda !CAM_YAW_FP : clc : adc.w #$0200 : sta !CAM_YAW_FP ; snappy 2.0 deg/VBlank right orbit!
    bra .yaw_done
.chk_lt:
    lda !CAM_YAW_FP : sec : sbc.w #$0200 : sta !CAM_YAW_FP
    bra .yaw_done
.chk_auto:
    lda !AUTO_ORBIT : beq .yaw_done
    lda !CAM_YAW_FP : clc : adc.w #$0080 : sta !CAM_YAW_FP ; serene 0.5 px/VBlank cinematic 360-deg orbit!
.yaw_done:
    lda !CAM_YAW_FP : xba : and #$00FF : sta !TEL_YAW

    ; Up/Down: smooth camera pitch tilt (-34..+34) + 3D Reticle vertical aim & cylinder perspective shift!
    lda !JOY_CUR : bit #$0800 : beq .no_up
    lda !CAM_PITCH : sec : sbc.w #1 : cmp.w #$FFDE : bmi .no_up ; min -34
    sta !CAM_PITCH
.no_up:
    lda !JOY_CUR : bit #$0400 : beq .no_dn
    lda !CAM_PITCH : inc a : cmp.w #35 : bpl .no_dn ; max +34
    sta !CAM_PITCH
.no_dn:
    lda !CAM_PITCH : sta !TEL_PITCH
    ; Reticle Y = 112 + (CAM_PITCH >> 1) (clamped naturally to 95..129 inside glass cylinder!)
    cmp #$8000 : ror a : clc : adc.w #112 : sta !RETICLE_Y
    ; Cylinder cap vertical parallax shift = CAM_PITCH >> 3 (-4..+4 px!)
    lda !CAM_PITCH : cmp #$8000 : ror a : cmp #$8000 : ror a : cmp #$8000 : ror a : sta !CAP_DY

    ; Q/E (SNES L/R $0020/$0010): manually sweep the 3D Directional Lab Spotlight around the specimen!
    lda !JOY_CUR : bit #$0020 : beq .no_ll
    lda !LIGHT_OFF : sec : sbc.w #2 : and #$00FF : sta !LIGHT_OFF
.no_ll:
    lda !JOY_CUR : bit #$0010 : beq .no_lr
    lda !LIGHT_OFF : clc : adc.w #2 : and #$00FF : sta !LIGHT_OFF
.no_lr:
    lda !LIGHT_OFF : sta !TEL_LIGHT

    ; Advance 60 FPS Combat Timers (converging 3D plasma bolts, burst flare, shake, outgoing 3D boss fireball!)
    lda !SHOT_CD : beq .ncd : dec !SHOT_CD
.ncd:
    lda !HIT_BURST : beq .nhb : dec !HIT_BURST
.nhb:
    lda !DMG_SHAKE : beq .nsh : dec !DMG_SHAKE
.nsh:
    lda !SHOT_TMR : beq .nsh_t
    dec a : sta !SHOT_TMR
    bne .nsh_t
    lda.w #1 : sta !SHOT_HIT_PND ; converging 3D bolts just impacted specimen surface!
.nsh_t:

    ; Advance 60 FPS Outgoing 3D Boss Plasma Fireball (PROJ_Z: 1 -> 48; orbit >= 24 deg away to sidestep!)
    lda !PROJ_Z : beq .prj_done
    inc a : sta !PROJ_Z : sta !TEL_PROJ_Z
    cmp.w #48 : bcc .prj_done
    ; Reached the glass wall! Check if player orbited out of its 3D world-angle cone!
    lda !PROJ_YAW : sec : sbc !TEL_YAW : and #$00FF
    cmp.w #22 : bcc .prj_hit
    cmp.w #234 : bcs .prj_hit
    inc !TEL_DODGES             ; CLEAN 3D ORBITAL SIDESTEP DODGE!
    bra .prj_clr
.prj_hit:
    lda.w #12 : sta !DMG_SHAKE  ; containment glass shudder!
.prj_clr:
    stz !PROJ_Z : stz !TEL_PROJ_Z
.prj_done:

    ; Advance Front-to-Back 3D Z-Depth CT-Scan Slice (1..64 over ~1.07s!)
    lda !SCAN_Z_TMR : beq .szt_done
    inc a : cmp.w #65 : bcc .szt_ok
    lda #$0000
.szt_ok:
    sta !SCAN_Z_TMR
.szt_done:

    ; Advance Containment Laser Scanner Sweep (2 px/VBlank down glass cylinder!)
    lda !SCAN_Y : beq .sc_done
    inc a : inc a
    cmp.w #174 : bcc .sc_ok
    lda #$0000
.sc_ok:
    sta !SCAN_Y : sta !TEL_SCAN_Y
.sc_done:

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

; ---- WramBuildOam: 3D Elliptical Containment Cylinder + Pri3/Pri2 Orbiting Ribs + 3D Combat + Diegetic HUD ----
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

    ; --- A. Minimal Clean Diegetic HUD (always crispest on top!) ---
    ; Top-left: "S09" + 3 Golden Shield Orb Pips + 8-segment Specimen HP Bar
    lda.w #6  : sta !NMI_T1
    lda.w #8  : sta !NMI_T0 : lda.w #$306D : jsr WramEmit8x8 ; 'S'
    lda.w #16 : sta !NMI_T0 : lda.w #$3060 : jsr WramEmit8x8 ; '0'
    lda.w #24 : sta !NMI_T0 : lda.w #$3069 : jsr WramEmit8x8 ; '9'
    ; 3 Golden Shield Orb Pips (X=36, 44, 52)
    lda.w #36 : sta !NMI_T0
    ldy #$0000
.pip_lp:
    lda.w !ORB_SHAT_0,y : bne .pip_brk
    lda.w #$304B : bra .pip_em
.pip_brk:
    lda.w #$304C
.pip_em:
    phy : jsr WramEmit8x8 : ply
    lda !NMI_T0 : clc : adc.w #8 : sta !NMI_T0
    iny : iny : cpy.w #6 : bne .pip_lp
    ; 8-Segment Specimen HP Bar (Y=15, X=8..64; each segment = 4 HP)
    lda.w #15 : sta !NMI_T1
    lda.w #8  : sta !NMI_T0
    lda !SPEC_HP : clc : adc.w #3 : lsr a : lsr a : sta !NMI_T2 ; 0..8 filled pips
    ldy #$0000
.hp_lp:
    tya : cmp !NMI_T2 : bcs .hp_em
    lda.w #$3049 : bra .hp_go
.hp_em:
    lda.w #$304A
.hp_go:
    phy : jsr WramEmit8x8 : ply
    lda !NMI_T0 : clc : adc.w #7 : sta !NMI_T0
    iny : cpy.w #8 : bne .hp_lp
    ; Top-right: "F" + 2-digit FPS
    lda.w #6   : sta !NMI_T1
    lda.w #216 : sta !NMI_T0 : lda.w #$306A : jsr WramEmit8x8 ; 'F'
    lda !TEL_FPS : sta !NMI_T2
    lda.w #226 : sta !NMI_T0 : jsr WramEmitDec2

    ; --- B. 3D Combat Visuals (Reticle, Twin Converging 3D Plasma Bolts, Impact Burst, Outgoing 3D Boss Fireball!) ---
    ; B1. 3D Aiming Reticle (4 corners around (128, RETICLE_Y); snaps tight in BLAZING GOLD on 3D lock-on!)
    lda !LOCK_ON : beq .ret_cy
    lda.w #10 : sta !NMI_T2     ; tight golden lock-on radius
    lda.w #$304D : sta !NMI_T3  ; gold Pal 0 corner
    bra .ret_go
.ret_cy:
    lda.w #15 : sta !NMI_T2     ; calm cyan reticle radius
    lda.w #$3844 : sta !NMI_T3  ; additive cyan corner
.ret_go:
    ; Top-left corner
    lda.w #124 : sec : sbc !NMI_T2 : sta !NMI_T0
    lda !RETICLE_Y : sec : sbc !NMI_T2 : sta !NMI_T1
    lda !NMI_T3 : jsr WramEmit8x8
    ; Top-right corner (H-flip $4000)
    lda.w #124 : clc : adc !NMI_T2 : sta !NMI_T0
    lda !NMI_T3 : ora #$4000 : jsr WramEmit8x8
    ; Bottom-right corner (H+V-flip $C000)
    lda !RETICLE_Y : clc : adc !NMI_T2 : sta !NMI_T1
    lda !NMI_T3 : ora #$C000 : jsr WramEmit8x8
    ; Bottom-left corner (V-flip $8000)
    lda.w #124 : sec : sbc !NMI_T2 : sta !NMI_T0
    lda !NMI_T3 : ora #$8000 : jsr WramEmit8x8

    ; B2. Slow Approaching 3D Converging Twin Plasma Beam (SHOT_TMR 28 -> 1; tracks world angle SHOT_YAW!)
    lda !SHOT_TMR : bne + : jmp .no_bolts : +
    ; World-angle horizontal parallax drift if player orbits while slow beam is in flight!
    lda !SHOT_YAW : sec : sbc !TEL_YAW : and #$00FF : lsr a : lsr a : tax
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : beq .bsx_p : ora #$FF00
.bsx_p:
    asl a : clc : adc.w #124 : sta !RIB_ANG ; beam convergence center X (124 + 2*sin(rel))
    lda !SHOT_TMR : sta !NMI_T2
    asl a : sta !NMI_T3                     ; dx = t * 2 (56 -> 2 px smooth convergence!)
    clc : adc !SHOT_TY : sta !NMI_T1        ; y = SHOT_TY + t * 2 (glides up from lower glass!)
    lda !NMI_T2 : cmp.w #14 : bcc .bolt_sm
    ; Near-glass bright 16x16 twin plasma orbs + trailing 8x8 plasma sparks!
    lda !NMI_T1 : sec : sbc.w #8 : sta !NMI_T1
    lda !RIB_ANG : sec : sbc.w #4 : sec : sbc !NMI_T3 : sta !NMI_T0 : lda.w #$382E : jsr WramEmit16x16
    lda !RIB_ANG : sec : sbc.w #4 : clc : adc !NMI_T3 : sta !NMI_T0 : lda.w #$382E : jsr WramEmit16x16
    lda !NMI_T1 : clc : adc.w #10 : sta !NMI_T1
    lda !RIB_ANG : sec : sbc !NMI_T3 : sec : sbc.w #6 : sta !NMI_T0 : lda.w #$3845 : jsr WramEmit8x8
    lda !RIB_ANG : clc : adc !NMI_T3 : clc : adc.w #6 : sta !NMI_T0 : lda.w #$3845 : jsr WramEmit8x8
    bra .no_bolts
.bolt_sm:
    ; Deep-tank concentrated 8x8 twin plasma bolts closing right onto the lit 3D jellyfish curve!
    lda !NMI_T1 : sec : sbc.w #4 : sta !NMI_T1
    lda !RIB_ANG : sec : sbc !NMI_T3 : sta !NMI_T0 : lda.w #$3845 : jsr WramEmit8x8
    lda !RIB_ANG : clc : adc !NMI_T3 : sta !NMI_T0 : lda.w #$3845 : jsr WramEmit8x8
.no_bolts:

    ; B3. 3D Surface Impact Flare Burst
    lda !HIT_BURST : beq .no_hb
    lda.w #120 : sta !NMI_T0
    lda !RETICLE_Y : sec : sbc.w #8 : sta !NMI_T1
    lda.w #$3842 : jsr WramEmit16x16
.no_hb:

    ; B4. Outgoing 3D Boss Plasma Fireball (projects along world angle PROJ_YAW -> orbit left/right to dodge!)
    lda !PROJ_Z : bne + : jmp .no_bprj : +
    lda !PROJ_YAW : sec : sbc !TEL_YAW : and #$00FF : lsr a : lsr a : sta !RIB_ANG ; rel64 (0..63)
    clc : adc.w #16 : and #$003F : tax
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : bne .no_bprj ; behind camera -> off screen!
    ldx !RIB_ANG
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : beq .bp_pos
    ora #$FF00 : eor #$FFFF : inc a : stz !NMI_T3 : bra .bp_mul ; neg flag (NMI_T3=0)
.bp_pos:
    ldy #$0001 : sty !NMI_T3                                    ; pos flag (NMI_T3=1)
.bp_mul:
    sep #$20
    sta $4202
    lda !PROJ_Z : sta $4203
    nop : nop : nop : nop
    rep #$20
    lda $4216 : lsr a : lsr a : lsr a ; |dx| = (|sin| * PROJ_Z) >> 3
    ldy !NMI_T3 : bne .bp_add
    eor #$FFFF : inc a
.bp_add:
    clc : adc.w #120
    cmp.w #20  : bcc .no_bprj
    cmp.w #228 : bcs .no_bprj
    sta !NMI_T0
    lda !PROJ_Z : lsr a : lsr a : clc : adc.w #104 : sta !NMI_T1
    lda !PROJ_Z : cmp.w #20 : bcc .bp_sm
    lda.w #$3040 : jsr WramEmit16x16 : bra .no_bprj
.bp_sm:
    lda !NMI_T0 : clc : adc.w #4 : sta !NMI_T0
    lda !NMI_T1 : clc : adc.w #4 : sta !NMI_T1
    lda.w #$3046 : jsr WramEmit8x8
.no_bprj:

    ; --- C. 3D Orbiting Elliptical Collar LEDs (8 spaced around circular rim; follow TRUE elliptical perspective curves!) ---
    lda !TEL_YAW : lsr a : lsr a : and #$003F : sta !RIB_ANG
    ldy #$0000
.led_lp:
    lda !RIB_ANG : clc : adc.w #16 : and #$003F : tax
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : bne .led_nxt ; cos < 0 -> behind steel collar!
    cmp.w #4 : bcc .led_nxt
    lsr a : lsr a : lsr a : sta !NMI_T2 ; elliptical arch offset (0..4 px)
    ldx !RIB_ANG
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : beq .lx_ok : ora #$FF00
.lx_ok:
    asl a : clc : adc.w #124 : sta !NMI_T0 ; x = 124 + 2*sin(a) (60..188 across collar!)
    ; Top collar arches UP in center (-cos/8); bottom pedestal arches DOWN in center (+cos/8)!
    lda.w #35 : sec : sbc !CAP_DY : sec : sbc !NMI_T2 : sta !NMI_T1
    lda.w #$3047 : phy : jsr WramEmit8x8 : ply
    lda.w #181 : sec : sbc !CAP_DY : clc : adc !NMI_T2 : sta !NMI_T1
    lda.w #$3047 : phy : jsr WramEmit8x8 : ply
.led_nxt:
    lda !RIB_ANG : clc : adc.w #8 : and #$003F : sta !RIB_ANG
    iny : cpy.w #8 : bne .led_lp

    ; --- D. 3D Elliptical Perspective-Arched Top Collar & Bottom Pedestal (top arches UP, bottom bows DOWN!) ---
    lda.w #31 : sec : sbc !CAP_DY : sta !NMI_T2 ; base top Y
    lda.w #56 : sta !NMI_T0
    ldy #$0000
.top_lp:
    lda.w WramArchY,y : and #$00FF : sta !NMI_T3
    lda !NMI_T2 : sec : sbc !NMI_T3 : sta !NMI_T1
    lda.w #$3002
    cpy #$0000 : bne .t_not0 : lda.w #$3000 : bra .t_em
.t_not0:
    cpy #$0008 : bne .t_em : lda.w #$3004
.t_em:
    phy : jsr WramEmit16x16 : ply
    lda !NMI_T0 : clc : adc.w #16 : sta !NMI_T0
    iny : cpy.w #9 : bne .top_lp

    lda.w #175 : sec : sbc !CAP_DY : sta !NMI_T2 ; base bot Y (bows FORWARD in 3D!)
    lda.w #56  : sta !NMI_T0
    ldy #$0000
.bot_lp:
    lda.w WramArchY,y : and #$00FF : clc : adc !NMI_T2 : sta !NMI_T1
    lda.w #$3008
    cpy #$0000 : bne .b_not0 : lda.w #$3006 : bra .b_em
.b_not0:
    cpy #$0008 : bne .b_em : lda.w #$300A
.b_em:
    phy : jsr WramEmit16x16 : ply
    lda !NMI_T0 : clc : adc.w #16 : sta !NMI_T0
    iny : cpy.w #9 : bne .bot_lp

    ; Red warning flash LEDs on top cap when glass takes a hit!
    lda !DMG_SHAKE : beq .no_dmg_led
    lda.w #57 : sta !NMI_T0 : lda.w #30 : sec : sbc !CAP_DY : sta !NMI_T1 : lda.w #$3026 : jsr WramEmit16x16
    lda.w #183 : sta !NMI_T0 : lda.w #$3026 : jsr WramEmit16x16
.no_dmg_led:

    ; Brushed-Steel Ceiling & Floor Support Struts
    lda.w #14 : sec : sbc !CAP_DY : sta !NMI_T1
    lda.w #76 : sta !NMI_T0 : lda.w #$3024 : jsr WramEmit16x16
    lda.w #164 : sta !NMI_T0 : lda.w #$3024 : jsr WramEmit16x16
    lda.w #0  : sta !NMI_T1
    lda.w #76 : sta !NMI_T0 : lda.w #$3024 : jsr WramEmit16x16
    lda.w #164 : sta !NMI_T0 : lda.w #$3024 : jsr WramEmit16x16
    lda.w #191 : sec : sbc !CAP_DY : sta !NMI_T1
    lda.w #76  : sta !NMI_T0 : lda.w #$3024 : jsr WramEmit16x16
    lda.w #120 : sta !NMI_T0 : lda.w #$3024 : jsr WramEmit16x16
    lda.w #164 : sta !NMI_T0 : lda.w #$3024 : jsr WramEmit16x16
    lda.w #207 : sec : sbc !CAP_DY : sta !NMI_T1
    lda.w #76  : sta !NMI_T0 : lda.w #$3024 : jsr WramEmit16x16
    lda.w #120 : sta !NMI_T0 : lda.w #$3024 : jsr WramEmit16x16
    lda.w #164 : sta !NMI_T0 : lda.w #$3024 : jsr WramEmit16x16

    ; --- E. Containment Laser Scanner Ring (Pal 4 Additive Glow cleanly INSIDE glass walls!) ---
    lda !SCAN_Y : beq .no_scan_oam
    sec : sbc.w #8 : sta !NMI_T1
    lda.w #72 : sta !NMI_T0
    ldy #$0007
.sc_lp:
    lda.w #$3822 : phy : jsr WramEmit16x16 : ply
    lda !NMI_T0 : clc : adc.w #16 : sta !NMI_T0
    dey : bne .sc_lp
.no_scan_oam:

    ; --- F. 3D Curved Glass Cylinder (Static Rim Walls + Sliding Skylight Glare + Pri3/Pri2 Orbiting Depth Ribs!) ---
    ; F1. Static Curved Left & Right Cylinder Glass Walls (Y=46..173)
    lda.w #46 : sec : sbc !CAP_DY : sta !NMI_T1
    ldy #$0008
.gl_lp:
    lda.w #56  : sta !NMI_T0 : lda.w #$380C : phy : jsr WramEmit16x16 : ply
    lda.w #184 : sta !NMI_T0 : lda.w #$380E : phy : jsr WramEmit16x16 : ply
    lda !NMI_T1 : clc : adc.w #16 : sta !NMI_T1
    dey : bne .gl_lp

    ; F2. Smooth Top & Bottom Liquid Rim Glow (X=72..168)
    lda.w #45 : sec : sbc !CAP_DY : sta !NMI_T1
    lda.w #72 : sta !NMI_T0
    ldy #$0007
.cn_lp:
    lda.w #$3820 : phy : jsr WramEmit16x16 : ply
    lda !NMI_T0 : clc : adc.w #16 : sta !NMI_T0
    dey : bne .cn_lp
    lda.w #161 : sec : sbc !CAP_DY : sta !NMI_T1
    lda.w #72  : sta !NMI_T0
    ldy #$0007
.cb_lp:
    lda.w #$B820 : phy : jsr WramEmit16x16 : ply
    lda !NMI_T0 : clc : adc.w #16 : sta !NMI_T0
    dey : bne .cb_lp

    ; F3. Live Convex Glass Skylight Reflection Band (slides across curved front glass synced to room skylight!)
    lda !TEL_YAW : clc : adc !LIGHT_OFF : and #$00FF : lsr a : lsr a : tax
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : beq .sg_p : ora #$FF00
.sg_p:
    sta !NMI_T2 : cmp #$8000 : ror a : clc : adc !NMI_T2 ; sin * 1.5 (-48..+48)
    eor #$FFFF : inc a : clc : adc.w #120 : sta !NMI_T0  ; x = 120 - 1.5*sin (72..168!)
    lda.w #60 : sta !NMI_T1
    ldy #$0006
.sg_lp:
    lda.w #$382C : phy : jsr WramEmit16x16 : ply
    lda !NMI_T1 : clc : adc.w #16 : sta !NMI_T1
    dey : bne .sg_lp

    ; F4. TWO Opposite Orbiting Curved-Glass Depth Ribs (SNES Hardware OAM Pri 3 FRONT vs Pri 2 BEHIND specimen!!)
    lda !TEL_YAW : lsr a : lsr a : and #$003F : sta !RIB_ANG
    ldy #$0000
.rib_outer:
    ldx !RIB_ANG
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : beq .rx_p : ora #$FF00
.rx_p:
    asl a : clc : adc.w #120 : sta !NMI_T0 ; x = 120 + 2*sin(a) (cosine-foreshortened cylindrical orbit!)
    cmp.w #66  : bcc .rib_nxt
    cmp.w #175 : bcs .rib_nxt
    lda !RIB_ANG : clc : adc.w #16 : and #$003F : tax
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : bne .rib_bk
    lda.w #$3828 : bra .rib_go  ; FRONT arc (cos >= 0) -> OAM Pri 3 (glides IN FRONT OF 3D jellyfish!)
.rib_bk:
    lda.w #$282A                ; BACK arc (cos < 0)  -> OAM Pri 2 (glides BEHIND 3D jellyfish, IN FRONT OF BG2!)
.rib_go:
    sta !NMI_T3
    lda.w #54 : sta !NMI_T1
    ldx #$0007
.rib_in:
    lda !NMI_T3 : phx : phy : jsr WramEmit16x16 : ply : plx
    lda !NMI_T1 : clc : adc.w #16 : sta !NMI_T1
    dex : bne .rib_in
.rib_nxt:
    lda !RIB_ANG : clc : adc.w #32 : and #$003F : sta !RIB_ANG ; opposite side of cylinder (180 deg)!
    iny : cpy.w #2 : bne .rib_outer

    ; F5. 4 Rising 3D Containment Fluid Micro-Bubbles (Pri 3 IN FRONT / Pri 2 BEHIND jellyfish!)
    lda !BUB_TICK : lsr a : lsr a : lsr a : clc : adc !TEL_YAW : lsr a : lsr a : and #$003F : sta !RIB_ANG
    ldy #$0000
.bub_lp:
    ldx !RIB_ANG
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : beq .bx_p : ora #$FF00
.bx_p:
    sta !NMI_T2 : cmp #$8000 : ror a : clc : adc !NMI_T2 ; ±48 px inside liquid cylinder
    clc : adc.w #124 : sta !NMI_T0
    tya : xba : lsr a : lsr a : lsr a : clc : adc !BUB_TICK : and #$007F
    sta !NMI_T2 : lda.w #168 : sec : sbc !NMI_T2
    cmp.w #52 : bcs .by_ok : clc : adc.w #112
.by_ok:
    sta !NMI_T1
    lda !RIB_ANG : clc : adc.w #16 : and #$003F : tax
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : bne .bub_bk
    lda.w #$3848 : bra .bub_em  ; Pri 3 bubble IN FRONT OF specimen
.bub_bk:
    lda.w #$2848                ; Pri 2 bubble BEHIND specimen!
.bub_em:
    phy : jsr WramEmit8x8 : ply
    lda !RIB_ANG : clc : adc.w #16 : and #$003F : sta !RIB_ANG
    iny : cpy.w #4 : bne .bub_lp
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

; ---- WramRunGsuAndDma: Launch GSU-2 & Pure-VBlank NMI VRAM DMA in Parallel ----
WramRunGsuAndDma:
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
    lda #$8000 : sta $301E      ; GSU GO!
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
    xba : asl a                 ; col * 512 VRAM words
    clc : adc !DMA_VRAM_ROW
    sta $2116
    lda #$1801 : sta $4310
    lda !DMA_WRAM_PTR : sta $4312
    lda !DMA_COL_B : sta $4315
    sep #$20
    lda #$80 : sta $2115
    lda #$7F : sta $4314
    lda #$02 : sta $420B
    rep #$20
    lda !DMA_WRAM_PTR : clc : adc !DMA_COL_B : sta !DMA_WRAM_PTR
    inc !DMA_COL_CUR
    dec !DMA_COL_REM
    bne .wdc_lp
    rts

WramArchY:
    db 0, 1, 2, 3, 3, 3, 2, 1, 0

assert pc() <= $0FFF, "WRAM code exceeded $0200..$0FFF!"
base off
WramCodeEnd:

; ---- Bank $00 Embedded Assets ----
ZeroWord:
    dw $0000
PaletteData:
    incbin "../out/palette.bin"
CycPalData:
    incbin "../out/cyc_pal.bin"
HdmaLabData:
    incbin "../out/hdma_lab.bin"
BellStrokeLut:
    incbin "../out/bell_stroke_lut.bin"
BellSurgeLut:
    incbin "../out/bell_surge_lut.bin"
Sin64Data:
    incbin "../out/sin64_lut.bin"
Bg2TilesData:
    incbin "../out/bg2_tiles.bin"
Bg2MapData:
    incbin "../out/bg2_map.bin"
OamTilesData:
    incbin "../out/oam_tiles.bin"

; ============================================================================
; Bank $01: SuperFX GSU-2 Mode 3 8bpp Specimen Tube Engine ($01:8000)
; ============================================================================
incsrc "gsu_tube.asm"

; ============================================================================
; Bank $02..$03 (GSU Linear Bank $41): Shared 3DGS Math + Stamp LUTs
; ============================================================================
org $028000
    incbin "../../../gaussian-splats/rom/out/luts.bin"

org $02B000
    incbin "../../../gaussian-splats/rom/out/speed_luts.bin"

; (stamp_luts.bin is embedded at file offset 0x17000 by build.py)

; ============================================================================
; Bank $04 (GSU Linear Bank $42:$0000): 576-Splat AURELIA-9 + 3 Bio-Orbs
; ============================================================================
org $048000
    incbin "../out/specimen_bank42.bin"

org $07FFFF
    db $00
