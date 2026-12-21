; ============================================================================
; PHANTOM TITAN: THE BLINDSPOT DUEL — SNES SuperFX 3DGS Action Boss Fight
;   - TRUE 360-DEG WORLD SPACE: Titan actively rotates its 3D head to track you!
;   - IMPENETRABLE FRONT ARMOR (shots ricochet!) -> ONLY WEAKPOINT IS THE EXPOSED REAR BRAIN!
;   - BAIT / COUNTER 3D CLAW LUNGE -> STAGGERS HEAD -> BOOST-ORBIT (Shift+A/D) 180-DEG BEHIND IT!
;   - 3D EYE-GAZE CONE (lethal only in front of its eyes!) + WIDE-OPEN JAW SKILL-SHOT!
;   - 60 FPS HDMA Ch 5 Perspective Abyssal Floor + Burning Horizon Spires + World-Space 3D Lighting!
; ============================================================================

lorom

; ---- Direct Page Variables ($00:0000..$00:00FF) ----
!TMP0         = $00
!TMP1         = $02
!TMP2         = $04
!TMP3         = $06
!VR_BUF_IDX   = $08
!IRQ_FLAG     = $0A
!NMI_FLAG     = $0C
!JOY_CUR      = $0E

; Telemetry ($0010..$002F — verified by verify_titan.py)
!TEL_VBLANKS  = $10
!TEL_FRAMES   = $12
!TEL_LASTVBL  = $14
!TEL_YAW      = $16     ; live RELATIVE 3D angle (0=front face, 64/192=profile, 128=EXPOSED REAR BRAIN!)
!TEL_PITCH    = $18     ; live 3D pitch (-28..+28)
!TEL_HP       = $1A     ; Titan HP (48 -> 0)
!TEL_HANDS    = $1C     ; surviving hands bitmask (3=both, 2=R, 1=L, 0=none)
!TEL_VISIBLE  = $1E
!TEL_FPS      = $20
!TEL_STAGGER  = $22     ; >0 = Titan heading FROZEN & STAGGERED (boost behind now!)
!TEL_BACKSTAB = $24     ; rear-brain 5x backstab hits landed!
!TEL_RICOCHET = $26     ; front-armor ricochets deflected!
!TEL_STAGGERS = $28     ; claw-lunge staggers triggered!
!TEL_DODGES   = $2A     ; clean 3D gaze/claw dodges!

!JOY_PREV     = $2C
!JOY_NEW      = $2E
!PREV_VBL     = $30
!RENDER_MODE  = $32     ; 0=GAUS, 1=PTS
!PLAYER_YAW   = $34     ; Q8.8 player 360-deg world orbit angle!
!BOSS_YAW_FP  = $36     ; Q8.8 Titan independent 360-deg world facing angle!
!CAM_PITCH    = $38     ; signed pitch (-28..+28)
!LIGHT_OFF    = $3A     ; manual Q/E chiaroscuro light offset
!AI_TICK      = $3C     ; 0..179 boss attack choreography clock
!BOSS_TICK    = $3E     ; continuous biological clock
!JAW_OPEN     = $40     ; 0..2100 articulated 3D jaw drop
!BOSS_OY      = $42
!BOSS_OZ      = $44
!LH_X         = $46     ; live Left Hand 3D world position
!LH_Y         = $48
!LH_Z         = $4A
!RH_X         = $4C     ; live Right Hand 3D world position
!RH_Y         = $4E
!RH_Z         = $50
!IN_DMA       = $54
!LH_HP        = $56     ; Left Hand HP (3 -> 0)
!RH_HP        = $58     ; Right Hand HP (3 -> 0)

; Dirty-rect VRAM double-buffer tracking ($5A..$92)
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

; Blindspot Duel Combat State ($94..$CA)
!SPEC_HP      = $94     ; Titan HP (48 -> 0)
!LH_SHAT      = $96     ; 0=intact, 1..18=3D shatter, $FFFF=destroyed
!RH_SHAT      = $98     ; 0=intact, 1..18=3D shatter, $FFFF=destroyed
!LUNGE_SIDE   = $9A     ; 0=Left hand lunges next, 1=Right hand lunges next
!SHOT_TMR     = $9C     ; 0=idle, 20..1=slow approaching 3D point-light plasma bolts!
!SHOT_CD      = $9E
!SHOT_YAW     = $A0     ; relative yaw locked on fire
!SHOT_TY      = $A2
!SHOT_HIT_PND = $A4
!RETICLE_Y    = $A6
!HIT_BURST    = $A8     ; 3D molten explosion flare on backstab/crit
!RICOCHET_TMR = $AA     ; metallic armor deflection spark on armored front face!
!HIT_FLASH    = $AC
!BOSS_RECOIL  = $AE
!DEATH_STEP   = $B0
!LOCK_ON      = $B2     ; 1=BLAZING GOLD lock-on (rear brain backstab / lunging palm / wide-open mouth!)
!LOCK_TARGET  = $B4     ; 0=armored front, 1=REAR BRAIN BACKSTAB!, 2=L hand palm, 3=R hand palm, 4=open mouth!
!PROJ_Z       = $B6     ; 0=off, 1..46=outgoing 3D boss molten fireball
!PROJ_YAW     = $B8     ; world yaw of fireball
!DMG_SHAKE    = $BA
!STAGGER_TMR  = $BC     ; VBlanks Titan heading stays FROZEN -> BOOST BEHIND IT!
!GAZE_TMR     = $BE     ; >0 = Twin Crimson 3D Eye-Gaze Laser active along BOSS_YAW!
!BOOST_ACT    = $C0     ; 1=Boost-Orbit Thruster Dash active (cyan speed lines!)
!PLAYER_SHLD  = $C2     ; 5..0 player shield pips
!EFF_YAW      = $C4     ; (PLAYER_YAW - BOSS_YAW) >> 8 (0=front, 128=rear exposed brain!)
!AI_PHASE     = $C6     ; 0=stalk, 1=claw lunge, 2=roar+gaze beam
!RIB_ANG      = $C8
!P_YAW_HI     = $CA     ; high byte of PLAYER_YAW (0..255) for world scroll & lighting!

; WRAM Tables ($7E:1000..$7E:16FF; WRAM code lives in $0200..$0FFF)
!HDMA_VOID_WRAM  = $1000 ; 288 B HDMA Ch 2 obsidian-crimson void gradient
!HDMA_FLOOR_WRAM = $1140 ; 32 B HDMA Ch 5 60fps 3D perspective floor line-scroll ($210F)!
!SIN64_WRAM      = $1180 ; 64 B int8 sine LUT (-32..+32)
!CYC_WRAM        = $1200 ; 192 B (3 x 64B doubled 60fps molten/crimson rings)
!OAM_BUF         = $1400 ; 544 B ($1400..$161F)
!OAM_HI          = $1600

; ---- SNES SuperFX LoROM Header ($00:FFB0..$00:FFFF) ----
org $00FFB0
    db "01"
    db "TITN"
    db 0,0,0,0,0,0
    db $00
    db $06
    db $00, $00

org $00FFC0
    db "PHANTOM TITAN 3DGS   "
    db $20
    db $15
    db $08
    db $00
    db $01
    db $33
    db $00
    dw $0000, $FFFF

org $00FFE0
    dw $0000, $0000, EmptyHandler, EmptyHandler
    dw EmptyHandler, NmiVector, EmptyHandler, IrqVector
    dw $0000, $0000, EmptyHandler, EmptyHandler
    dw EmptyHandler, EmptyHandler, Reset, EmptyHandler

; ============================================================================
; Bank $00: 65816 Boot & Blindspot Duel Real-Time 3D Combat Loop
; ============================================================================
org $008000
arch 65816

EmptyHandler: rti
NmiVector:    jml $7E0200
IrqVector:    jml $7E0204

Reset:
    sei : clc : xce
    rep #$30 : ldx #$1FFF : txs : lda #$0000 : tcd
    sep #$20 : lda #$00 : pha : plb

    lda #$80 : sta $2100
    stz $4200 : stz $420B : stz $420C
    stz $2105 : stz $2106 : stz $2107 : stz $2108 : stz $2109
    stz $210B : stz $210C
    stz $212C : stz $212D : stz $2130 : stz $2131

    rep #$30 : ldx #$0000
.clr_dp:
    stz $0000,x : inx : inx : cpx #$0100 : bne .clr_dp

    ldx #$0000
.cp_wram:
    lda.l WramCodeSrc,x : sta.l $7E0200,x
    inx : inx : cpx.w #WramCodeEnd-WramCodeSrc+1 : bcc .cp_wram

    sep #$20 : lda #$4C : sta $0108 : sta $010C
    rep #$20 : lda.w #$0200 : sta $0109 : lda.w #$0204 : sta $010D

    ; Clear 64 KB VRAM
    sep #$20 : lda #$80 : sta $2115
    rep #$20 : stz $2116 : lda #$1809 : sta $4300
    lda.w #ZeroWord : sta $4302 : lda #$0000 : sta $4305
    sep #$20 : stz $4304 : lda #$01 : sta $420B

    ; Mode 3: BG1=8bpp (208-col 3DGS Titan), BG2=4bpp (Burning Spires + HDMA Floor), OAM Pal 4 Additive!
    lda #$03 : sta $2105
    lda #$78 : sta $2107
    lda #$7C : sta $2108
    lda #$70 : sta $210B
    lda #$03 : sta $2101
    lda #$13 : sta $212C
    lda #$03 : sta $212D
    lda #$02 : sta $2130
    lda #$10 : sta $2131

    ; Upload Palette (512 B)
    stz $2121
    rep #$20 : lda #$2200 : sta $4300 : lda.w #PaletteData : sta $4302 : lda.w #512 : sta $4305
    sep #$20 : stz $4304 : lda #$01 : sta $420B

    ; Upload BG2 Tiles (512 B -> $7000) & Map (2,048 B -> $7C00)
    rep #$20 : lda #$7000 : sta $2116 : lda #$1801 : sta $4300 : lda.w #Bg2TilesData : sta $4302 : lda.w #512 : sta $4305
    sep #$20 : stz $4304 : lda #$01 : sta $420B
    rep #$20 : lda #$7C00 : sta $2116 : lda #$1801 : sta $4300 : lda.w #Bg2MapData : sta $4302 : lda.w #2048 : sta $4305
    sep #$20 : stz $4304 : lda #$01 : sta $420B

    ; Upload OAM Sprites (4,096 B -> $6000)
    rep #$20 : lda #$6000 : sta $2116 : lda #$1801 : sta $4300 : lda.w #OamTilesData : sta $4302 : lda.w #4096 : sta $4305
    sep #$20 : stz $4304 : lda #$01 : sta $420B

    jsr InitBg1Tilemap

    ; Init GSU-2
    sep #$20 : lda #$01 : sta $3039 : lda #$A0 : sta $3037 : lda #$01 : sta $3038 : lda #$03 : sta $303A

    rep #$30 : ldx #$0000 : lda #$0000
.clr_sram:
    sta.l $700000,x : inx : inx : cpx #$0200 : bne .clr_sram

    ldx #$0000
.cp_hdma:
    lda.l HdmaVoidData,x : sta.l $7E1000,x : inx : inx : cpx.w #288 : bne .cp_hdma
    ldx #$0000
.cp_s64:
    lda.l Sin64Data,x : sta.l $7E1180,x : inx : inx : cpx.w #64 : bne .cp_s64
    ldx #$0000
.cp_cyc:
    lda.l CycPalData,x : sta.l $7E1200,x : inx : inx : cpx.w #192 : bne .cp_cyc
    ; Copy 32 x 512 B (16 KB) View-Dependent 3DGS SH Palettes -> WRAM $7F:C000..$7F:FFFF (above staged FB!)
    ldx #$0000
.cp_vdp:
    lda.l ViewDepPalData,x : sta.l $7FC000,x : inx : inx : cpx #$4000 : bne .cp_vdp

    ; Configure HDMA Ch 2 (Obsidian-Crimson Void -> $2121/$2122) + HDMA Ch 5 (3D Perspective Floor -> $210F BG2HOFS!)
    sep #$20
    lda #$03 : sta $4320 : lda #$21 : sta $4321
    lda #$02 : sta $4350 : lda #$0F : sta $4351
    rep #$20
    lda.w #!HDMA_VOID_WRAM  : sta $4322
    lda.w #!HDMA_FLOOR_WRAM : sta $4352
    sep #$20
    lda #$7E : sta $4324 : sta $4354

    jsr ResetTitanState

    jsl $7E0208
    rep #$20 : stz $2102 : lda #$0400 : sta $4300 : lda.w #!OAM_BUF : sta $4302 : lda.w #544 : sta $4305
    sep #$20 : lda #$7E : sta $4304 : lda #$01 : sta $420B

    lda $4210 : lda #$81 : sta $4200 : lda #$0F : sta $2100

; ============================================================================
; MainLoop: THE BLINDSPOT DUEL — True 360-Deg 3D Boss Tracking & Flank Combat!
; ============================================================================
MainLoop:
    rep #$20
    lda !TEL_VBLANKS : sta !PREV_VBL

    ; Button edge toggles
    lda !JOY_NEW
    bit #$1000 : beq .no_rst    ; START (R) -> reset duel
    jsr ResetTitanState
.no_rst:
    lda !JOY_NEW
    bit #$0040 : beq .no_x      ; X -> toggle GAUS / PTS
    lda !RENDER_MODE : eor #$0001 : sta !RENDER_MODE
.no_x:
    ; B (Space): Fire Slow Approaching 3D Point-Light Plasma Bolts!
    lda !JOY_CUR : bit #$8000 : beq .no_fire
    lda !DEATH_STEP : beq .fire_alive
    cmp.w #20 : bcc .no_fire
    jsr ResetTitanState : bra .no_fire
.fire_alive:
    lda !SHOT_CD : bne .no_fire
    lda !SHOT_TMR : bne .no_fire
    lda.w #20 : sta !SHOT_TMR   ; snappy visible 3D approach lighting skull/brain/claw as it nears!
    lda.w #24 : sta !SHOT_CD
    lda !EFF_YAW   : sta !SHOT_YAW
    lda !RETICLE_Y : sta !SHOT_TY
.no_fire:
    stz !JOY_NEW

    inc !BOSS_TICK
    lda !DEATH_STEP : bne .skip_ai_inc
    lda !STAGGER_TMR : bne .skip_ai_inc ; while staggered, pause attack clock so player has full 2.3s flank window!
    inc !AI_TICK
    lda !AI_TICK : cmp.w #160 : bcc .skip_ai_inc
    stz !AI_TICK
    lda !LUNGE_SIDE : eor #$0001 : sta !LUNGE_SIDE
.skip_ai_inc:

    ; ---- 1. Twin 3D Clawed Hands & Articulated Jaw Choreography ----
    lda !BOSS_TICK : and #$003F : tax
    lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .hy_p : ora #$FF00
.hy_p:
    asl a : asl a : asl a : asl a : asl a : sta !TMP0 ; sin * 32 (±1024)
    lda.w #$FA80 : clc : adc !TMP0 : sta !LH_Y
    lda.w #$FA80 : sec : sbc !TMP0 : sta !RH_Y
    lda.w #$E780 : sta !LH_X    ; -6,272 (clean 360-deg framing!)
    lda.w #$1880 : sta !RH_X    ; +6,272
    lda.w #$FC00 : clc : adc !TMP0 : sta !LH_Z
    lda.w #$FC00 : sec : sbc !TMP0 : sta !RH_Z

    ; Default subtle breathing jaw
    lda !TMP0 : cmp #$8000 : ror a : cmp #$8000 : ror a : clc : adc.w #220 : sta !JAW_OPEN
    stz !AI_PHASE

    ; If Titan is STAGGERED: head droops & jaw hangs stunned while player BOOST-ORBITS 180 deg behind it!!
    lda !DEATH_STEP : beq + : jmp .ai_done : +
    lda !STAGGER_TMR : beq .chk_lunge
    lda.w #1100 : sta !JAW_OPEN
    lda.w #$F400 : sta !LH_Y : sta !RH_Y ; hands droop stunned -> WIDE-OPEN 360-DEG FLANK!!
    jmp .ai_done

    ; --- AI Phase 1 (AI_TICK 36..86): BAITABLE 3D CLAW LUNGE PUNCH!! ---
.chk_lunge:
    lda !AI_TICK
    cmp.w #36 : bcs + : jmp .chk_roar : +
    cmp.w #86 : bcc + : jmp .chk_roar : +
    lda.w #1 : sta !AI_PHASE
    lda !AI_TICK : sec : sbc.w #36 : sta !TMP1 ; t = 0..49
    lda !LUNGE_SIDE : beq .try_lh
    lda !RH_SHAT : bne + : jmp .do_rh_lunge : +
    lda !LH_SHAT : beq .do_lh_lunge
    jmp .chk_roar
.try_lh:
    lda !LH_SHAT : beq .do_lh_lunge
    lda !RH_SHAT : bne + : jmp .do_rh_lunge : +
    jmp .chk_roar

.do_lh_lunge:
    lda !TMP1 : cmp.w #14 : bcc .lh_wind
    cmp.w #36 : bcc .lh_atk
    lda.w #$E900 : sta !LH_X : lda.w #$F200 : sta !LH_Z : jmp .ai_done
.lh_wind:
    lda.w #$DF00 : sta !LH_X : lda.w #$0800 : sta !LH_Z : lda.w #$FE00 : sta !LH_Y : jmp .ai_done
.lh_atk:
    sec : sbc.w #14 : asl a : asl a : asl a : asl a : asl a : asl a : asl a : sta !TMP2
    lda.w #$FF00 : sec : sbc !TMP2 : cmp.w #$EF00 : bpl .lhz_ok : lda.w #$EF00
.lhz_ok:
    sta !LH_Z : lda.w #$EE00 : sta !LH_X : lda.w #$FC00 : sta !LH_Y
    ; At claw apex (t == 32): if player dodged outside front cone (|EFF_YAW| >= 24) -> TITAN STAGGERED FOR 2.3s!!
    lda !TMP1 : cmp.w #32 : bne .lh_end
    lda !EFF_YAW : cmp.w #24 : bcc .claw_hit
    cmp.w #232 : bcs .claw_hit
    ; CLEAN 3D SIDESTEP -> TITAN OVER-COMMITS & FREEZES HEADING!! BOOST BEHIND IT NOW!!
    inc !TEL_DODGES : inc !TEL_STAGGERS
    lda.w #140 : sta !STAGGER_TMR : sta !TEL_STAGGER
    lda.w #86  : sta !AI_TICK
    bra .lh_end
.claw_hit:
    lda.w #12 : sta !DMG_SHAKE
    lda !PLAYER_SHLD : beq .lh_end : dec !PLAYER_SHLD
.lh_end:
    jmp .ai_done

.do_rh_lunge:
    lda !TMP1 : cmp.w #14 : bcc .rh_wind
    cmp.w #36 : bcc .rh_atk
    lda.w #$1700 : sta !RH_X : lda.w #$F200 : sta !RH_Z : jmp .ai_done
.rh_wind:
    lda.w #$2100 : sta !RH_X : lda.w #$0800 : sta !RH_Z : lda.w #$FE00 : sta !RH_Y : jmp .ai_done
.rh_atk:
    sec : sbc.w #14 : asl a : asl a : asl a : asl a : asl a : asl a : asl a : sta !TMP2
    lda.w #$FF00 : sec : sbc !TMP2 : cmp.w #$EF00 : bpl .rhz_ok : lda.w #$EF00
.rhz_ok:
    sta !RH_Z : lda.w #$1200 : sta !RH_X : lda.w #$FC00 : sta !RH_Y
    lda !TMP1 : cmp.w #32 : bne .rh_end
    lda !EFF_YAW : cmp.w #24 : bcc .claw_hit
    cmp.w #232 : bcs .claw_hit
    inc !TEL_DODGES : inc !TEL_STAGGERS
    lda.w #140 : sta !STAGGER_TMR : sta !TEL_STAGGER
    lda.w #86  : sta !AI_TICK
.rh_end:
    jmp .ai_done

    ; --- AI Phase 2 (AI_TICK 86..146): JAW-DROP ROAR + 3D CRIMSON EYE-GAZE LASER CONE!! ---
.chk_roar:
    lda !AI_TICK
    cmp.w #86 : bcc .ai_done
    cmp.w #146 : bcs .ai_done
    lda.w #2 : sta !AI_PHASE
    lda !AI_TICK : sec : sbc.w #86 : sta !TMP1 ; t = 0..59
    cmp.w #12 : bcc .jaw_op
    cmp.w #48 : bcc .jaw_wd
    lda.w #60 : sec : sbc !TMP1 : asl a : asl a : asl a : asl a : asl a : asl a : asl a : sta !JAW_OPEN
    bra .ai_done
.jaw_op:
    asl a : asl a : asl a : asl a : asl a : asl a : asl a : sta !JAW_OPEN
    bra .ai_done
.jaw_wd:
    lda.w #2050 : sta !JAW_OPEN
    ; Fire Twin Blazing Crimson 3D Eye-Gaze Beam at t == 22 (locks boss heading while sweeping straight forward!)
    lda !TMP1 : cmp.w #22 : bne .chk_fb
    lda.w #26 : sta !GAZE_TMR
.chk_fb:
    ; Also launch 3D Molten Fireball at t == 36!
    lda !TMP1 : cmp.w #36 : bne .ai_done
    lda !PROJ_Z : bne .ai_done
    lda.w #1 : sta !PROJ_Z
    lda !BOSS_YAW_FP : xba : and #$00FF : sta !PROJ_YAW
.ai_done:

    ; ---- 2. Live 3D Blindspot & Weakpoint Lock-On Check! ----
    ;   LOCK_TARGET: 1=EXPOSED REAR BRAIN (96..160!), 2=Lunging L Palm, 3=Lunging R Palm, 4=Open Jaw, 0=ARMORED FRONT!
    stz !LOCK_ON : stz !LOCK_TARGET
    ; Check REAR BLINDSPOT CONE FIRST (EFF_YAW in 96..160 -> DEAD BEHIND SKULL -> BLAZING GOLD BACKSTAB LOCK!!)
    lda !EFF_YAW
    cmp.w #96  : bcc .lk_not_rear
    cmp.w #161 : bcs .lk_not_rear
    lda.w #1 : sta !LOCK_ON : sta !LOCK_TARGET ; TARGET = 1 (REAR EXPOSED BRAIN -> 5x BACKSTAB!!)
    bra .lk_done
.lk_not_rear:
    ; Check Lunging Claw Palm Core (mid-lunge!)
    lda !AI_PHASE : cmp.w #1 : bne .lk_mouth
    lda !LH_Z : cmp.w #$F400 : bpl .lk_rh
    lda !LH_SHAT : bne .lk_rh
    lda.w #1 : sta !LOCK_ON : lda.w #2 : sta !LOCK_TARGET : bra .lk_done
.lk_rh:
    lda !RH_Z : cmp.w #$F400 : bpl .lk_done
    lda !RH_SHAT : bne .lk_done
    lda.w #1 : sta !LOCK_ON : lda.w #3 : sta !LOCK_TARGET : bra .lk_done
.lk_mouth:
    ; Check frontal Wide-Open Molten Mouth Skill-Shot (JAW_OPEN > 1400 & facing front!)
    lda !JAW_OPEN : cmp.w #1400 : bcc .lk_done
    lda !EFF_YAW : cmp.w #32 : bcc .lk_m_ok
    cmp.w #224 : bcc .lk_done
.lk_m_ok:
    lda.w #1 : sta !LOCK_ON : lda.w #4 : sta !LOCK_TARGET
.lk_done:

    ; ---- 3. Resolve 3D Plasma Bolt Impact (FRONT RICOCHET vs. PALM STAGGER vs. 5x REAR BRAIN BACKSTAB!!) ----
    lda !SHOT_HIT_PND : bne + : jmp .no_hit : +
    stz !SHOT_HIT_PND
    lda !DEATH_STEP : beq + : jmp .no_hit : +

    lda !LOCK_TARGET
    cmp.w #1 : beq .hit_backstab
    cmp.w #2 : beq .hit_lh
    cmp.w #3 : bne + : jmp .hit_rh : +
    cmp.w #4 : beq .hit_mouth

    ; CASE 0: IMPENETRABLE FRONT TITANIUM ARMOR -> METALLIC RICOCHET SPARK, ZERO DAMAGE!!
    inc !TEL_RICOCHET
    lda.w #8 : sta !RICOCHET_TMR
    lda.w #2 : sta !HIT_FLASH
    jmp .no_hit

.hit_backstab:
    ; CASE 1: 5x MASSIVE REAR BRAIN BACKSTAB!!
    inc !TEL_BACKSTAB
    lda.w #9     : sta !HIT_BURST
    lda.w #6     : sta !HIT_FLASH
    lda.w #$1400 : sta !BOSS_RECOIL
    lda !SPEC_HP : sec : sbc.w #6 : bpl .bs_ok : lda #$0000
.bs_ok:
    sta !SPEC_HP : sta !TEL_HP
    jmp .chk_dead

.hit_mouth:
    ; CASE 4: WIDE-OPEN JAW SKILL-SHOT -> 3 DMG + INTERRUPTS & STAGGERS TITAN!
    lda.w #8     : sta !HIT_BURST
    lda.w #5     : sta !HIT_FLASH
    lda.w #$1000 : sta !BOSS_RECOIL
    stz !GAZE_TMR
    inc !TEL_STAGGERS
    lda.w #110 : sta !STAGGER_TMR : sta !TEL_STAGGER
    lda !SPEC_HP : sec : sbc.w #3 : bpl .mh_ok : lda #$0000
.mh_ok:
    sta !SPEC_HP : sta !TEL_HP
    jmp .chk_dead

.hit_lh:
    ; CASE 2: COUNTER-HIT LUNGING LEFT PALM -> INSTANT STAGGER + SHATTERS HAND ON 3RD HIT!!
    lda.w #8     : sta !HIT_BURST
    lda.w #5     : sta !HIT_FLASH
    lda.w #$0D00 : sta !BOSS_RECOIL
    inc !TEL_STAGGERS
    lda.w #140 : sta !STAGGER_TMR : sta !TEL_STAGGER
    lda.w #86  : sta !AI_TICK
    lda !LH_HP : beq .chk_dead
    dec a : sta !LH_HP : bne .no_hit
    lda.w #1 : sta !LH_SHAT
    lda !TEL_HANDS : and #$0002 : sta !TEL_HANDS
    lda !SPEC_HP : sec : sbc.w #4 : bpl .lhh_ok : lda #$0000
.lhh_ok:
    sta !SPEC_HP : sta !TEL_HP : bra .chk_dead

.hit_rh:
    ; CASE 3: COUNTER-HIT LUNGING RIGHT PALM -> INSTANT STAGGER + SHATTERS HAND ON 3RD HIT!!
    lda.w #8     : sta !HIT_BURST
    lda.w #5     : sta !HIT_FLASH
    lda.w #$0D00 : sta !BOSS_RECOIL
    inc !TEL_STAGGERS
    lda.w #140 : sta !STAGGER_TMR : sta !TEL_STAGGER
    lda.w #86  : sta !AI_TICK
    lda !RH_HP : beq .chk_dead
    dec a : sta !RH_HP : bne .no_hit
    lda.w #1 : sta !RH_SHAT
    lda !TEL_HANDS : and #$0001 : sta !TEL_HANDS
    lda !SPEC_HP : sec : sbc.w #4 : bpl .rhh_ok : lda #$0000
.rhh_ok:
    sta !SPEC_HP : sta !TEL_HP
.chk_dead:
    lda !SPEC_HP : bne .no_hit
    lda.w #1 : sta !DEATH_STEP
    lda.w #2200 : sta !JAW_OPEN
    stz !GAZE_TMR : stz !STAGGER_TMR
.no_hit:

    ; ---- 4. Advance Hand Shatters, Flash/Recoil Decay, & Titan Death Explosion ----
    ldx #$0000
.hs_lp:
    lda !LH_SHAT,x : beq .hs_wr : bmi .hs_wr
    inc a : cmp.w #19 : bcc .hs_act
    lda #$FFFF : sta !LH_SHAT,x : bra .hs_wr
.hs_act:
    sta !LH_SHAT,x : xba : asl a : asl a
.hs_wr:
    sta.l $7000DA,x
    inx : inx : cpx.w #4 : bne .hs_lp

    lda !HIT_FLASH : beq .hf_wr : dec a : sta !HIT_FLASH
.hf_wr:
    sta.l $7000E0

    lda !BOSS_RECOIL : beq .br_wr
    sec : sbc.w #$01E0 : bpl .br_ok : lda #$0000
.br_ok:
    sta !BOSS_RECOIL
.br_wr:
    sta !BOSS_OZ

    lda !DEATH_STEP : beq .alive_d
    inc !DEATH_STEP
    lda !DEATH_STEP : cmp.w #44 : bcc .d_exp
    jsr ResetTitanState : bra .d_done
.d_exp:
    xba : asl a : sta.l $7000E4 : bra .d_done
.alive_d:
    lda #$0000 : sta.l $7000E4
.d_done:

    ; ---- 5. WORLD-SPACE 3D Chiaroscuro Key Light (sweeps dynamically as you Boost-Orbit 360 deg!!) ----
    lda !P_YAW_HI : clc : adc !LIGHT_OFF : clc : adc.w #208 : and #$00FF : lsr a : lsr a : sta !TMP2
    tax : lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .lx_p : ora #$FF00
.lx_p:
    asl a : eor #$FFFF : inc a : sta.l $700006 ; !V_LIGHT_X (-64..+64)
    lda !TMP2 : clc : adc.w #16 : and #$003F : tax
    lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .lz_p : ora #$FF00
.lz_p:
    sta.l $700008                              ; !V_LIGHT_Z (-32..+32)

    ; Live 3D Moving Point Light (1: Approaching Plasma Beam, 2: Backstab Bloom, 3: Open-Mouth Molten Roar!)
    lda !SHOT_TMR : beq .pl_hb
    lda !SHOT_YAW : sec : sbc !EFF_YAW : and #$00FF : lsr a : lsr a : tax
    lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .plsx_p : ora #$FF00
.plsx_p:
    clc : adc.w #108 : sta.l $7000E6
    lda !SHOT_TY : sec : sbc.w #32 : sta !TMP0
    lda !SHOT_TMR : lsr a : clc : adc !TMP0 : sta.l $7000E8
    lda !SHOT_TMR : sta !TMP0
    lda.w #34 : sec : sbc !TMP0 : bpl .plsz_ok : lda #$0002
.plsz_ok:
    sta.l $7000EA
    lda.w #56 : sec : sbc !SHOT_TMR : sta.l $7000EC
    jmp .pl_done
.pl_hb:
    lda !HIT_BURST : beq .pl_mouth
    lda.w #108 : sta.l $7000E6
    lda !SHOT_TY : sec : sbc.w #32 : sta.l $7000E8
    lda.w #24  : sta.l $7000EA
    lda !HIT_BURST : asl a : asl a : clc : adc.w #18 : sta.l $7000EC
    jmp .pl_done
.pl_mouth:
    lda !JAW_OPEN : cmp.w #700 : bcc .pl_off
    lda.w #108 : sta.l $7000E6
    lda.w #104 : sta.l $7000E8
    lda.w #24  : sta.l $7000EA
    lda !JAW_OPEN : lsr a : lsr a : lsr a : lsr a : lsr a : clc : adc.w #10
    sta.l $7000EC : bra .pl_done
.pl_off:
    lda #$0000 : sta.l $7000EC
.pl_done:

    ; ---- 6. Upload Live 3D Relative Transform, Articulated Jaw, & Twin 3D Hands -> GSU SRAM ----
    lda !EFF_YAW   : sta.l $700000
    lda !CAM_PITCH : and #$00FF : sta.l $700002
    lda.w #20480   : sta.l $700004 ; !V_CAMDIST (canonical SPEC.md QAT distance -> exact PSNR + locked F 20!)
    lda !RENDER_MODE : sta.l $700048
    lda !JAW_OPEN : eor #$FFFF : inc a : sta.l $70000A
    lda !JAW_OPEN : lsr a : lsr a : eor #$FFFF : inc a : sta.l $700056
    lda !BOSS_TICK : lsr a : and #$003F : tax
    lda.l Sin64Data,x : and #$00FF : bit #$0080 : beq .hov_p : ora #$FF00
.hov_p:
    asl a : asl a : asl a : clc : adc.w #120 : sta.l $700052
    lda !BOSS_OZ : sta.l $700054
    lda !LH_X : sta.l $7000C8 : lda !LH_Y : sta.l $7000CA : lda !LH_Z : sta.l $7000CC
    lda !RH_X : sta.l $7000CE : lda !RH_Y : sta.l $7000D0 : lda !RH_Z : sta.l $7000D2

    ; Upload active 256-byte 3D->2D anisotropic ellipse shape LUT slice -> GSU SRAM $70:F300 via MVN!
    phb
    rep #$30
    lda !EFF_YAW : and #$00FC : asl a : asl a : asl a : asl a : asl a : asl a ; (yaw>>2) * 256
    clc : adc.w #AnisoShapeLut : tax
    ldy #$F300
    lda #$00FF
    mvn $70, $06 ; 54 70 06 -> dst=$70 (GSU SRAM $F300), src=$06 (AnisoShapeLut)
    plb

    jsl $7E020C

    rep #$20
    lda.l $70000C : sta !TEL_VISIBLE
    jsr StageDirtyRectToWram

    rep #$20
    lda !TEL_VBLANKS : sec : sbc !PREV_VBL
    bne .nz_dt : lda #$0001
.nz_dt:
    sta !TEL_LASTVBL
    sep #$20 : lda #60 : sta $4204 : stz $4205 : lda !TEL_LASTVBL : sta $4206
    nop : nop : nop : nop : nop : nop : nop : nop
    rep #$20 : lda $4214 : sta !TEL_FPS

    jmp MainLoop

; ============================================================================
; ResetTitanState
; ============================================================================
ResetTitanState:
    rep #$30
    stz !PLAYER_YAW : stz !BOSS_YAW_FP : stz !EFF_YAW : stz !TEL_YAW : stz !P_YAW_HI
    lda.w #4 : sta !CAM_PITCH : sta !TEL_PITCH
    stz !LIGHT_OFF : stz !AI_TICK : stz !BOSS_TICK : stz !AI_PHASE
    stz !JAW_OPEN : stz !TEL_STAGGER : stz !TEL_BACKSTAB : stz !TEL_RICOCHET
    stz !TEL_STAGGERS : stz !TEL_DODGES
    lda.w #48 : sta !SPEC_HP : sta !TEL_HP
    lda.w #3  : sta !TEL_HANDS
    lda.w #3  : sta !LH_HP : sta !RH_HP
    lda.w #5  : sta !PLAYER_SHLD
    stz !LH_SHAT : stz !RH_SHAT : stz !LUNGE_SIDE
    stz !SHOT_TMR : stz !SHOT_CD : stz !SHOT_HIT_PND : stz !SHOT_YAW
    lda.w #112 : sta !RETICLE_Y : sta !SHOT_TY
    stz !HIT_BURST : stz !RICOCHET_TMR : stz !HIT_FLASH : stz !BOSS_RECOIL : stz !BOSS_OZ
    stz !DEATH_STEP : stz !LOCK_ON : stz !LOCK_TARGET
    stz !PROJ_Z : stz !DMG_SHAKE : stz !STAGGER_TMR : stz !GAZE_TMR : stz !BOOST_ACT
    lda #$0000
    sta.l $7000DA : sta.l $7000DC : sta.l $7000E0 : sta.l $7000E4 : sta.l $7000EC

    lda.w #0  : sta.l $700096 : lda.w #22 : sta.l $700098
    lda.w #0  : sta.l $70009A : lda.w #15 : sta.l $70009C
    lda.w #23 : sta !BUF_A_MINTX : sta !BUF_B_MINTX
    lda.w #$FFFF : sta !BUF_A_MAXTX : sta !BUF_B_MAXTX
    lda.w #16 : sta !BUF_A_MINTY : sta !BUF_B_MINTY
    lda.w #$FFFF : sta !BUF_A_MAXTY : sta !BUF_B_MAXTY
    stz !DMA_PENDING : stz !DMA_ACTIVE : stz !VR_BUF_IDX
    rts

; ============================================================================
; StageDirtyRectToWram & InitBg1Tilemap
; ============================================================================
StageDirtyRectToWram:
    rep #$30
    lda.l $700096 : sta !TMP0 : lda.l $700098 : sta !TMP1
    lda.l $70009A : sta !TMP2 : lda.l $70009C : sta !TMP3

    lda !VR_BUF_IDX : bne .st_buf_b
    lda !BUF_A_MINTX : cmp !TMP0 : bcs .ua_x0 : sta !DMA_MINTX : bra .ua_x1
.ua_x0: lda !TMP0 : sta !DMA_MINTX
.ua_x1:
    lda !BUF_A_MAXTX : cmp !TMP1 : bpl .ua_x2 : lda !TMP1
.ua_x2:
    sec : sbc !DMA_MINTX : bpl .ua_x2_ok : jmp .st_empty
.ua_x2_ok:
    inc a : sta !DMA_NCOLS
    lda !BUF_A_MINTY : cmp !TMP2 : bcs .ua_y0 : sta !DMA_MINTY : bra .ua_y1
.ua_y0: lda !TMP2 : sta !DMA_MINTY
.ua_y1:
    lda !BUF_A_MAXTY : cmp !TMP3 : bpl .ua_y2 : lda !TMP3
.ua_y2:
    sec : sbc !DMA_MINTY : bmi .st_empty
    inc a : sta !DMA_NROWS
    lda !TMP0 : sta !BUF_A_MINTX : lda !TMP1 : sta !BUF_A_MAXTX
    lda !TMP2 : sta !BUF_A_MINTY : lda !TMP3 : sta !BUF_A_MAXTY
    lda #$0000 : sta !DMA_VRAM_ROW : bra .st_copy

.st_buf_b:
    lda !BUF_B_MINTX : cmp !TMP0 : bcs .ub_x0 : sta !DMA_MINTX : bra .ub_x1
.ub_x0: lda !TMP0 : sta !DMA_MINTX
.ub_x1:
    lda !BUF_B_MAXTX : cmp !TMP1 : bpl .ub_x2 : lda !TMP1
.ub_x2:
    sec : sbc !DMA_MINTX : bmi .st_empty
    inc a : sta !DMA_NCOLS
    lda !BUF_B_MINTY : cmp !TMP2 : bcs .ub_y0 : sta !DMA_MINTY : bra .ub_y1
.ub_y0: lda !TMP2 : sta !DMA_MINTY
.ub_y1:
    lda !BUF_B_MAXTY : cmp !TMP3 : bpl .ub_y2 : lda !TMP3
.ub_y2:
    sec : sbc !DMA_MINTY : bmi .st_empty
    inc a : sta !DMA_NROWS
    lda !TMP0 : sta !BUF_B_MINTX : lda !TMP1 : sta !BUF_B_MAXTX
    lda !TMP2 : sta !BUF_B_MINTY : lda !TMP3 : sta !BUF_B_MAXTY
    lda #$3000 : sta !DMA_VRAM_ROW : bra .st_copy

.st_empty:
    stz !DMA_TILES : jmp .st_arm
.st_copy:
    lda !DMA_MINTY : asl a : asl a : asl a : asl a : asl a
    clc : adc !DMA_VRAM_ROW : sta !DMA_VRAM_ROW
    lda !DMA_NROWS : asl a : asl a : asl a : asl a : asl a : asl a : sta !DMA_COL_B
    sep #$20 : lda !DMA_NCOLS : sta $4202 : lda !DMA_NROWS : sta $4203 : nop : nop : nop : nop
    rep #$20 : lda $4216 : sta !DMA_TILES

    lda !DMA_MINTY : asl a : asl a : asl a : asl a : asl a : asl a : sta !TMP0
    lda !DMA_MINTX : xba : asl a : asl a : clc : adc #$0400 : adc !TMP0 : sta !TMP2
    sep #$20 : stz $2181 : stz $2182 : lda #$01 : sta $2183
    rep #$20 : lda !DMA_NCOLS : sta !TMP1
.cp_col_lp:
    lda #$8000 : sta $4300 : lda !TMP2 : sta $4302 : lda !DMA_COL_B : sta $4305
    sep #$20 : lda #$70 : sta $4304 : lda #$01 : sta $420B
    rep #$20 : lda !TMP2 : clc : adc #$0400 : sta !TMP2
    dec !TMP1 : bne .cp_col_lp
.st_arm:
    rep #$20
    lda !VR_BUF_IDX : sta !PEND_BUF_IDX
    eor #$0001 : sta !VR_BUF_IDX
    lda #$0001 : sta !DMA_PENDING
    rts

InitBg1Tilemap:
    sep #$20 : lda #$80 : sta $2115
    rep #$30 : lda #$7800 : sta $2116
    ldy #$0000
.bg1_row:
    ldx #$0000
.bg1_col:
    cpy.w #6  : bcc .bg1_blank
    cpy.w #22 : bcs .bg1_blank
    cpx.w #4  : bcc .bg1_blank
    cpx.w #27 : bcs .bg1_blank
    txa : sec : sbc.w #4 : asl a : asl a : asl a : asl a : sta !TMP0
    tya : sec : sbc.w #6 : clc : adc !TMP0 : ora #$2000 : sta $2118
    bra .bg1_next
.bg1_blank:
    lda #$0170 : sta $2118
.bg1_next:
    inx : cpx.w #32 : bne .bg1_col
    iny : cpy.w #32 : bne .bg1_row
    rts

; ============================================================================
; WRAM-RESIDENT CODE ($7E:0200..$7E:0FFF) — 60 FPS Tracking, Boost-Orbit, HDMA Floor & Pure-VBlank DMA
; ============================================================================
WramCodeSrc:
base $0200

WramNmiEntry:     jmp WramNmiHandler : nop
WramIrqEntry:     jmp WramIrqHandler : nop
WramBuildOamEntry: jsr WramBuildOam : rtl
WramRunGsuEntry:  jsr WramRunGsuAndDma : rtl

WramNmiHandler:
    rep #$30
    pha : phx : phy : phb : phd
    lda #$0000 : tcd
    sep #$20
    lda #$00 : pha : plb
    lda $4210

    ; 1. 60 FPS Vertical Tilt + BG1 Centering (-4 px, slight cockpit bank when boosting!)
    rep #$20
    lda !CAM_PITCH : cmp #$8000 : ror a
    sep #$20
    sta $2110 : xba : sta $2110
    lda #$FC : sta $210D : lda #$FF : sta $210D
    stz $210E : stz $210E

    ; 2. PURE-VBLANK PPU DMAs FIRST
    lda !IN_DMA : beq + : jmp .skip_dma : +

    ; 2a. Zero-GSU-Cost View-Dependent 3DGS Palette DMA (512 B from WRAM $7F:(C000 + bin<<9) -> CGRAM!)
    rep #$20
    lda !EFF_YAW : clc : adc.w #4 : and #$00F8
    asl a : asl a : asl a : asl a : asl a : asl a ; bin * 512 ($0000..$3E00)
    clc : adc #$C000 : sta $4312
    lda #$2200 : sta $4310
    lda.w #512 : sta $4315
    sep #$20
    stz $2121
    lda #$7F : sta $4314
    lda #$02 : sta $420B

    ; 2b. OAM DMA (544 B)
    rep #$20 : stz $2102 : lda #$0400 : sta $4310 : lda.w #!OAM_BUF : sta $4312 : lda.w #544 : sta $4315
    sep #$20 : lda #$7E : sta $4314 : lda #$02 : sta $420B

    ; 2c. Safe Pure-VBlank Dynamic Byte-Budget VRAM DMA ($0EC0 after OAM+CGRAM -> ZERO tears!)
    rep #$20
    lda !DMA_ACTIVE : beq .no_vram_dma
    lda !DMA_TILES : beq .nmi_flip
    lda.w #$0EC0 : sta !NMI_T3
.vram_bud_lp:
    lda !DMA_C1 : beq .nmi_flip
    lda !NMI_T3 : sec : sbc !DMA_COL_B : sec : sbc.w #$0060 : bmi .no_vram_dma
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
    rep #$20 : inc !TEL_FRAMES : stz !DMA_ACTIVE
.no_vram_dma:

    ; 3. Arm HDMA Ch 2 (Obsidian-Crimson Void $04) + HDMA Ch 5 (3D Perspective Floor Line-Scroll $20) BEFORE line 0!
    ;    Write Band 0 (scanlines 0..126) BEFORE enabling $420C, then build lower floor bands (scanline 176+) after!
    rep #$20
    lda !P_YAW_HI
    ldx !DMG_SHAKE : beq .fl_nshk
    txa : bit #$0002 : beq .fl_sm
    lda !P_YAW_HI : clc : adc.w #4 : bra .fl_nshk
.fl_sm:
    lda !P_YAW_HI : sec : sbc.w #4
.fl_nshk:
    sta !NMI_T0                 ; base 1.0x scroll (stars + distant burning spires!)
    sep #$20
    lda #127 : sta.w !HDMA_FLOOR_WRAM+0
    lda !NMI_T0 : sta.w !HDMA_FLOOR_WRAM+1
    lda !NMI_T0+1 : sta.w !HDMA_FLOOR_WRAM+2
    lda #$24 : sta $420C        ; Enable HDMA Ch 2 ($04) + Ch 5 ($20) = $24!

    ; Build lower-screen 3D perspective floor bands (scanlines 127..223 -> progressively faster 1.0x -> 3.0x scroll!)
    sep #$20
    lda #49 : sta.w !HDMA_FLOOR_WRAM+3 ; scanlines 127..175: 1.0x burning spires!
    lda !NMI_T0 : sta.w !HDMA_FLOOR_WRAM+4 : lda !NMI_T0+1 : sta.w !HDMA_FLOOR_WRAM+5
    rep #$20
    lda !NMI_T0 : lsr a : lsr a : clc : adc !NMI_T0 : sta !NMI_T1 ; 1.25x
    sep #$20
    lda #8 : sta.w !HDMA_FLOOR_WRAM+6 : lda !NMI_T1 : sta.w !HDMA_FLOOR_WRAM+7 : lda !NMI_T1+1 : sta.w !HDMA_FLOOR_WRAM+8
    rep #$20
    lda !NMI_T0 : lsr a : clc : adc !NMI_T0 : sta !NMI_T1 ; 1.5x
    sep #$20
    lda #8 : sta.w !HDMA_FLOOR_WRAM+9 : lda !NMI_T1 : sta.w !HDMA_FLOOR_WRAM+10 : lda !NMI_T1+1 : sta.w !HDMA_FLOOR_WRAM+11
    rep #$20
    lda !NMI_T0 : asl a : sta !NMI_T1 ; 2.0x
    sep #$20
    lda #8 : sta.w !HDMA_FLOOR_WRAM+12 : lda !NMI_T1 : sta.w !HDMA_FLOOR_WRAM+13 : lda !NMI_T1+1 : sta.w !HDMA_FLOOR_WRAM+14
    rep #$20
    lda !NMI_T0 : lsr a : clc : adc !NMI_T1 : sta !NMI_T2 ; 2.5x
    sep #$20
    lda #8 : sta.w !HDMA_FLOOR_WRAM+15 : lda !NMI_T2 : sta.w !HDMA_FLOOR_WRAM+16 : lda !NMI_T2+1 : sta.w !HDMA_FLOOR_WRAM+17
    rep #$20
    lda !NMI_T0 : clc : adc !NMI_T1 : sta !NMI_T2 ; 3.0x foreground floor rushing past!
    sep #$20
    lda #16 : sta.w !HDMA_FLOOR_WRAM+18 : lda !NMI_T2 : sta.w !HDMA_FLOOR_WRAM+19 : lda !NMI_T2+1 : sta.w !HDMA_FLOOR_WRAM+20
    stz.w !HDMA_FLOOR_WRAM+21
.skip_dma:

    ; 4. Read SNES Joypad 1
.wait_joy:
    lda $4212 : and #$01 : bne .wait_joy
    rep #$20
    lda $4218 : sta !JOY_CUR
    lda !JOY_PREV : eor #$FFFF : and !JOY_CUR : ora !JOY_NEW : sta !JOY_NEW
    lda !JOY_CUR : sta !JOY_PREV

    inc !TEL_VBLANKS
    lda #$0001 : sta !NMI_FLAG

    ; 5. 60 FPS TRUE 360-DEG PLAYER ORBIT + BOOST-ORBIT THRUSTER DASH (Shift/A + Left/Right)!!
    stz !BOOST_ACT
    lda !JOY_CUR : bit #$0300 : beq .py_done
    ; Check Boost-Orbit Thruster (SNES A = $0080 -> Shift / V): 3x FAST 180-deg whip behind staggered Titan!!
    lda !JOY_CUR : bit #$0080 : beq .norm_spd
    lda.w #1 : sta !BOOST_ACT
    lda.w #$0520 : sta !NMI_T0  ; ~5.1 deg/VBlank (180 deg in 0.58s!!)
    bra .apply_py
.norm_spd:
    lda.w #$01B0 : sta !NMI_T0  ; ~1.7 deg/VBlank normal strafe (SLOWER than Titan tracking -> must stagger or boost!)
.apply_py:
    lda !JOY_CUR : bit #$0100 : beq .py_lt
    lda !PLAYER_YAW : clc : adc !NMI_T0 : sta !PLAYER_YAW : bra .py_done
.py_lt:
    lda !PLAYER_YAW : sec : sbc !NMI_T0 : sta !PLAYER_YAW
.py_done:
    lda !PLAYER_YAW : xba : and #$00FF : sta !P_YAW_HI

    ; 6. 60 FPS AUTONOMOUS 3D TITAN HEAD TRACKING!!
    ;    Titan turns its 3D skull at $0220/VBlank to keep its armored eyes LOCKED ON YOU —
    ;    UNLESS STAGGERED (STAGGER_TMR > 0), mid-Claw-Lunge (AI_PHASE=1), or firing Gaze Beam (GAZE_TMR > 0)!
    lda !STAGGER_TMR : beq .chk_track
    dec !STAGGER_TMR
    lda !STAGGER_TMR : sta !TEL_STAGGER
    bra .boss_yaw_done          ; HEADING FROZEN!! BOOST BEHIND THE SKULL NOW!!
.chk_track:
    lda !DEATH_STEP : bne .boss_yaw_done
    lda !GAZE_TMR   : bne .boss_yaw_done ; locked heading while sweeping gaze laser!
    lda !AI_PHASE   : cmp.w #1 : beq .boss_yaw_done ; locked heading during claw lunge!
    ; Compute signed 16-bit shortest-arc diff = PLAYER_YAW - BOSS_YAW_FP
    lda !PLAYER_YAW : sec : sbc !BOSS_YAW_FP
    beq .boss_yaw_done
    bpl .trk_pos
    ; Negative diff: if >= -$0220 snap directly, else turn -$0220!
    cmp.w #$FDE0 : bcs .trk_snap
    lda !BOSS_YAW_FP : sec : sbc.w #$0220 : sta !BOSS_YAW_FP : bra .boss_yaw_done
.trk_pos:
    cmp.w #$0220 : bcc .trk_snap
    lda !BOSS_YAW_FP : clc : adc.w #$0220 : sta !BOSS_YAW_FP : bra .boss_yaw_done
.trk_snap:
    lda !PLAYER_YAW : sta !BOSS_YAW_FP
.boss_yaw_done:

    ; Compute EXACT relative 3D viewing angle: EFF_YAW = (PLAYER_YAW - BOSS_YAW_FP) >> 8 (0=FRONT, 128=REAR BRAIN!)
    lda !PLAYER_YAW : sec : sbc !BOSS_YAW_FP : xba : and #$00FF : sta !EFF_YAW : sta !TEL_YAW

    ; Up / Down: Tilt camera pitch (-28..+28) & aim 3D reticle!
    lda !JOY_CUR : bit #$0800 : beq .no_up
    lda !CAM_PITCH : sec : sbc.w #1 : cmp.w #$FFE4 : bmi .no_up : sta !CAM_PITCH
.no_up:
    lda !JOY_CUR : bit #$0400 : beq .no_dn
    lda !CAM_PITCH : inc a : cmp.w #29 : bpl .no_dn : sta !CAM_PITCH
.no_dn:
    lda !CAM_PITCH : sta !TEL_PITCH
    cmp #$8000 : ror a : clc : adc.w #112 : sta !RETICLE_Y

    ; Q / E (L/R): Manually rotate world key light
    lda !JOY_CUR : bit #$0020 : beq .no_ll
    lda !LIGHT_OFF : sec : sbc.w #2 : and #$00FF : sta !LIGHT_OFF
.no_ll:
    lda !JOY_CUR : bit #$0010 : beq .no_lr
    lda !LIGHT_OFF : clc : adc.w #2 : and #$00FF : sta !LIGHT_OFF
.no_lr:

    ; Advance 60 FPS Timers, Twin Crimson 3D Eye-Gaze Cone Hit Check, & Outgoing 3D Fireball
    lda !SHOT_CD      : beq .ncd : dec !SHOT_CD
.ncd:
    lda !HIT_BURST    : beq .nhb : dec !HIT_BURST
.nhb:
    lda !RICOCHET_TMR : beq .nrc : dec !RICOCHET_TMR
.nrc:
    lda !DMG_SHAKE    : beq .nsh : dec !DMG_SHAKE
.nsh:
    lda !SHOT_TMR : beq .nsh_t
    dec a : sta !SHOT_TMR : bne .nsh_t
    lda.w #1 : sta !SHOT_HIT_PND
.nsh_t:

    ; 3D Eye-Gaze Beam Cone (ONLY lethal if player is standing right in front of its eyes: |EFF_YAW| < 24!)
    lda !GAZE_TMR : beq .gz_done
    dec a : sta !GAZE_TMR
    cmp.w #10 : bne .gz_done    ; impact check mid-beam!
    lda !EFF_YAW : cmp.w #24 : bcc .gz_hit
    cmp.w #232 : bcs .gz_hit
    inc !TEL_DODGES : bra .gz_done ; CLEAN 3D GAZE SIDESTEP!!
.gz_hit:
    lda.w #12 : sta !DMG_SHAKE
    lda !PLAYER_SHLD : beq .gz_done : dec !PLAYER_SHLD
.gz_done:

    lda !PROJ_Z : beq .prj_done
    inc a : sta !PROJ_Z : cmp.w #46 : bcc .prj_done
    lda !PROJ_YAW : sec : sbc !P_YAW_HI : and #$00FF
    cmp.w #22 : bcc .prj_hit : cmp.w #234 : bcs .prj_hit
    inc !TEL_DODGES : bra .prj_clr
.prj_hit:
    lda.w #10 : sta !DMG_SHAKE
    lda !PLAYER_SHLD : beq .prj_clr : dec !PLAYER_SHLD
.prj_clr:
    stz !PROJ_Z
.prj_done:

    jsr WramBuildOam

    rep #$30
    pld : plb : ply : plx : pla
    rti

WramIrqHandler:
    rep #$30 : pha : phb : phd
    lda #$0000 : tcd : sep #$20 : lda #$00 : pha : plb : lda $4211
    rep #$20 : lda #$0001 : sta !IRQ_FLAG
    rep #$30 : pld : plb : pla : rti

; ---- WramBuildOam: Blindspot Duel Combat VFX (Ricochet, Eye-Gaze Lasers, Boost Streaks) + Diegetic HUD ----
WramBuildOam:
    rep #$30
    ldx #$0000 : lda #$F000
.clr_oam:
    sta.w !OAM_BUF,x : inx : inx : inx : inx : cpx.w #512 : bne .clr_oam
    ldx #$0000 : lda #$0000
.clr_hi:
    sta.w !OAM_HI,x : inx : inx : cpx.w #32 : bne .clr_hi
    stz !OAM_IDX : stz !OAM_HI_IDX

    ; 1. 3D Aiming Reticle (snaps tight in BLAZING GOLD on Rear Brain Backstab / Lunging Palm / Open Mouth!)
    lda !LOCK_ON : beq .ret_cy
    lda.w #10 : sta !NMI_T2 : lda.w #$3021 : sta !NMI_T3 : bra .ret_go
.ret_cy:
    lda.w #14 : sta !NMI_T2 : lda.w #$3820 : sta !NMI_T3
.ret_go:
    lda.w #124 : sec : sbc !NMI_T2 : sta !NMI_T0
    lda !RETICLE_Y : sec : sbc !NMI_T2 : sta !NMI_T1
    lda !NMI_T3 : jsr WramEmit8x8
    lda.w #124 : clc : adc !NMI_T2 : sta !NMI_T0
    lda !NMI_T3 : ora #$4000 : jsr WramEmit8x8
    lda !RETICLE_Y : clc : adc !NMI_T2 : sta !NMI_T1
    lda !NMI_T3 : ora #$C000 : jsr WramEmit8x8
    lda.w #124 : sec : sbc !NMI_T2 : sta !NMI_T0
    lda !NMI_T3 : ora #$8000 : jsr WramEmit8x8

    ; 2. Slow Approaching 3D Converging Twin Plasma Bolts (SHOT_TMR 20 -> 1)
    lda !SHOT_TMR : bne + : jmp .no_bolts : +
    lda !SHOT_YAW : sec : sbc !EFF_YAW : and #$00FF : lsr a : lsr a : tax
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : beq .bsx_p : ora #$FF00
.bsx_p:
    asl a : clc : adc.w #124 : sta !RIB_ANG
    lda !SHOT_TMR : sta !NMI_T2
    asl a : sta !NMI_T3
    clc : adc !SHOT_TY : sta !NMI_T1
    lda !NMI_T2 : cmp.w #10 : bcc .bolt_sm
    lda !NMI_T1 : sec : sbc.w #8 : sta !NMI_T1
    lda !RIB_ANG : sec : sbc.w #4 : sec : sbc !NMI_T3 : sta !NMI_T0 : lda.w #$3800 : jsr WramEmit16x16
    lda !RIB_ANG : sec : sbc.w #4 : clc : adc !NMI_T3 : sta !NMI_T0 : lda.w #$3800 : jsr WramEmit16x16
    bra .no_bolts
.bolt_sm:
    lda !NMI_T1 : sec : sbc.w #4 : sta !NMI_T1
    lda !RIB_ANG : sec : sbc !NMI_T3 : sta !NMI_T0 : lda.w #$3822 : jsr WramEmit8x8
    lda !RIB_ANG : clc : adc !NMI_T3 : sta !NMI_T0 : lda.w #$3822 : jsr WramEmit8x8
.no_bolts:

    ; 3. 3D Surface Impact Flare Burst (Backstab / Palm / Open Mouth) OR Metallic Armor Ricochet Sparks!
    lda !HIT_BURST : beq .chk_ric
    lda.w #120 : sta !NMI_T0 : lda !SHOT_TY : sec : sbc.w #8 : sta !NMI_T1
    lda.w #$3804 : jsr WramEmit16x16
.chk_ric:
    lda !RICOCHET_TMR : beq .no_ric
    lda.w #120 : sta !NMI_T0 : lda !SHOT_TY : sec : sbc.w #8 : sta !NMI_T1
    lda.w #$3806 : jsr WramEmit16x16 ; crisp metallic deflection sparks -> ARMORED FRONT!
.no_ric:

    ; 4. Twin Blazing Crimson 3D Eye-Gaze Beams (sweeps straight along BOSS_YAW -> watch it miss when you flank!)
    lda !GAZE_TMR : bne + : jmp .no_gaze : +
    lda !EFF_YAW : lsr a : lsr a : sta !RIB_ANG
    clc : adc.w #16 : and #$003F : tax
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : bne .no_gaze ; behind skull -> eyes facing away!
    ldx !RIB_ANG
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : beq .gzx_p : ora #$FF00
.gzx_p:
    asl a : eor #$FFFF : inc a : clc : adc.w #120 : sta !NMI_T2 ; gaze center sweeps opposite EFF_YAW!
    ; Emit twin converging-outward crimson eye laser beams (3 depth steps each!)
    lda.w #96 : sta !NMI_T1
    lda !NMI_T2 : sec : sbc.w #14 : sta !NMI_T0 : lda.w #$3808 : jsr WramEmit16x16
    lda !NMI_T2 : clc : adc.w #14 : sta !NMI_T0 : lda.w #$3808 : jsr WramEmit16x16
    lda.w #120 : sta !NMI_T1
    lda !NMI_T2 : sec : sbc.w #24 : sta !NMI_T0 : lda.w #$3808 : jsr WramEmit16x16
    lda !NMI_T2 : clc : adc.w #24 : sta !NMI_T0 : lda.w #$3808 : jsr WramEmit16x16
    lda.w #148 : sta !NMI_T1
    lda !NMI_T2 : sec : sbc.w #38 : sta !NMI_T0 : lda.w #$3808 : jsr WramEmit16x16
    lda !NMI_T2 : clc : adc.w #38 : sta !NMI_T0 : lda.w #$3808 : jsr WramEmit16x16
.no_gaze:

    ; 5. Outgoing 3D Boss Molten Fireball (flies along PROJ_YAW -> orbit to dodge!)
    lda !PROJ_Z : bne + : jmp .no_bprj : +
    lda !PROJ_YAW : sec : sbc !P_YAW_HI : and #$00FF : lsr a : lsr a : sta !RIB_ANG
    clc : adc.w #16 : and #$003F : tax
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : bne .no_bprj
    ldx !RIB_ANG
    lda.w !SIN64_WRAM,x : and #$00FF : bit #$0080 : beq .bp_pos
    ora #$FF00 : eor #$FFFF : inc a : stz !NMI_T3 : bra .bp_mul
.bp_pos:
    ldy #$0001 : sty !NMI_T3
.bp_mul:
    sep #$20 : sta $4202 : lda !PROJ_Z : sta $4203 : nop : nop : nop : nop
    rep #$20 : lda $4216 : lsr a : lsr a : lsr a
    ldy !NMI_T3 : bne .bp_add : eor #$FFFF : inc a
.bp_add:
    clc : adc.w #120
    cmp.w #16 : bcc .no_bprj : cmp.w #232 : bcs .no_bprj
    sta !NMI_T0
    lda !PROJ_Z : lsr a : lsr a : clc : adc.w #118 : sta !NMI_T1
    lda !PROJ_Z : cmp.w #18 : bcc .bp_sm
    lda.w #$3002 : jsr WramEmit16x16 : bra .no_bprj
.bp_sm:
    lda !NMI_T0 : clc : adc.w #4 : sta !NMI_T0
    lda !NMI_T1 : clc : adc.w #4 : sta !NMI_T1
    lda.w #$3023 : jsr WramEmit8x8
.no_bprj:

    ; 6. Boost-Orbit Thruster Cockpit Speed Lines (when holding Shift + A/D to whip 180 deg around Titan!)
    lda !BOOST_ACT : beq .no_bst
    lda !TEL_VBLANKS : and #$0007 : asl a : asl a : sta !NMI_T2
    lda.w #14 : clc : adc !NMI_T2 : sta !NMI_T0 : lda.w #52  : sta !NMI_T1 : lda.w #$3828 : jsr WramEmit8x8
    lda.w #228 : sec : sbc !NMI_T2 : sta !NMI_T0 : lda.w #68  : sta !NMI_T1 : lda.w #$3828 : jsr WramEmit8x8
    lda.w #22 : clc : adc !NMI_T2 : sta !NMI_T0 : lda.w #142 : sta !NMI_T1 : lda.w #$3828 : jsr WramEmit8x8
    lda.w #218 : sec : sbc !NMI_T2 : sta !NMI_T0 : lda.w #158 : sta !NMI_T1 : lda.w #$3828 : jsr WramEmit8x8
.no_bst:

    ; 7. Ultra-Clean Diegetic HUD:
    ;    Top-left: 5 Player Shield Pips | Top-right: F 20 | Bottom-center: Status Gem + 12-Seg Boss HP + Hand Pips!
    lda.w #8  : sta !NMI_T1
    lda.w #10 : sta !NMI_T0
    ldy #$0000
.sh_lp:
    tya : cmp !PLAYER_SHLD : bcs .sh_em
    lda.w #$3029 : bra .sh_go
.sh_em: lda.w #$302A
.sh_go:
    phy : jsr WramEmit8x8 : ply
    lda !NMI_T0 : clc : adc.w #8 : sta !NMI_T0
    iny : cpy.w #5 : bne .sh_lp

    ; Diegetic Threat/Stagger/Backstab Gem right above center of Boss HP bar (Y=198, X=124!)
    lda.w #124 : sta !NMI_T0 : lda.w #198 : sta !NMI_T1
    lda !STAGGER_TMR : beq .chk_gz_gem
    lda.w #$302B : jsr WramEmit8x8 : bra .gem_done ; BLAZING AMBER STAGGER -> BOOST BEHIND IT NOW!!
.chk_gz_gem:
    lda !LOCK_TARGET : cmp.w #1 : bne .chk_red_gem
    lda.w #$302B : jsr WramEmit8x8 : bra .gem_done ; GOLD BACKSTAB LOCK!!
.chk_red_gem:
    lda !EFF_YAW : cmp.w #32 : bcc .emit_red
    cmp.w #224 : bcc .gem_done
.emit_red:
    lda.w #$302C : jsr WramEmit8x8                 ; RED EYE LOCK (ARMORED FRONT!)
.gem_done:

    ; Bottom-Center Boss HP Bar (Y=208) + Flanking Left/Right Hand Core Pips
    lda.w #208 : sta !NMI_T1
    lda.w #72  : sta !NMI_T0
    lda !LH_SHAT : bne .lhp_b : lda.w #$3026 : bra .lhp_e
.lhp_b: lda.w #$3027
.lhp_e: jsr WramEmit8x8
    lda.w #86 : sta !NMI_T0
    lda !SPEC_HP : clc : adc.w #3 : lsr a : lsr a : sta !NMI_T2
    ldy #$0000
.hp_lp:
    tya : cmp !NMI_T2 : bcs .hp_em : lda.w #$3024 : bra .hp_go
.hp_em: lda.w #$3025
.hp_go:
    phy : jsr WramEmit8x8 : ply
    lda !NMI_T0 : clc : adc.w #7 : sta !NMI_T0
    iny : cpy.w #12 : bne .hp_lp
    lda.w #176 : sta !NMI_T0
    lda !RH_SHAT : bne .rhp_b : lda.w #$3026 : bra .rhp_e
.rhp_b: lda.w #$3027
.rhp_e: jsr WramEmit8x8

    ; Top-right FPS ("F 20")
    lda.w #8 : sta !NMI_T1 : lda.w #216 : sta !NMI_T0 : lda.w #$306A : jsr WramEmit8x8
    lda !TEL_FPS : sta !NMI_T2 : lda.w #226 : sta !NMI_T0 : jsr WramEmitDec2
    rts

WramEmit16x16:
    rep #$30
    ldx !OAM_IDX : cpx.w #512 : bcs .e16_done
    sta.w !OAM_BUF+2,x
    sep #$20 : lda !NMI_T0 : sta.w !OAM_BUF+0,x : lda !NMI_T1 : sta.w !OAM_BUF+1,x
    rep #$20 : lda !OAM_HI_IDX : lsr a : lsr a : tay
    lda !OAM_HI_IDX : and #$0003
    sep #$20
    beq .sh0 : cmp #$01 : beq .sh1 : cmp #$02 : beq .sh2
    lda #$80 : bra .set_sz
.sh0: lda #$02 : bra .set_sz
.sh1: lda #$08 : bra .set_sz
.sh2: lda #$20
.set_sz:
    ora.w !OAM_HI,y : sta.w !OAM_HI,y
    rep #$20 : lda !OAM_IDX : clc : adc.w #4 : sta !OAM_IDX : inc !OAM_HI_IDX
.e16_done: rts

WramEmit8x8:
    rep #$30
    ldx !OAM_IDX : cpx.w #512 : bcs .e8_done
    sta.w !OAM_BUF+2,x
    sep #$20 : lda !NMI_T0 : sta.w !OAM_BUF+0,x : lda !NMI_T1 : sta.w !OAM_BUF+1,x
    rep #$20 : lda !OAM_IDX : clc : adc.w #4 : sta !OAM_IDX : inc !OAM_HI_IDX
.e8_done: rts

WramEmitDec2:
    rep #$30
    lda !NMI_T2 : ldx #$0000
.d2_10:
    cmp.w #10 : bcc .d2_done : sec : sbc.w #10 : inx : bra .d2_10
.d2_done:
    sta !NMI_T2
    txa : ora.w #$3060 : jsr WramEmit8x8
    lda !NMI_T0 : clc : adc.w #8 : sta !NMI_T0
    lda !NMI_T2 : ora.w #$3060 : jsr WramEmit8x8
    rts

WramRunGsuAndDma:
    rep #$20
    lda !DMA_PENDING : beq .launch_gsu
    stz !DMA_PENDING : stz !DMA_WRAM_PTR
    lda !DMA_MINTX : sta !DMA_COL_CUR : lda !DMA_NCOLS : sta !DMA_C1
    lda #$0001 : sta !DMA_ACTIVE
.launch_gsu:
    sep #$20 : lda #$1B : sta $303A : lda #$01 : sta $3034
    rep #$20 : lda #$8000 : sta $301E
.wait_both:
    sep #$20 : lda $3030 : and #$20 : bne .wait_both
    rep #$20 : lda !DMA_ACTIVE : bne .wait_both
    sep #$20 : lda #$03 : sta $303A
    rts

WramDmaDirtyCols:
    rep #$20 : sta !DMA_COL_REM
.wdc_lp:
    lda !DMA_COL_CUR : xba : asl a : clc : adc !DMA_VRAM_ROW : sta $2116
    lda #$1801 : sta $4310 : lda !DMA_WRAM_PTR : sta $4312 : lda !DMA_COL_B : sta $4315
    sep #$20 : lda #$80 : sta $2115 : lda #$7F : sta $4314 : lda #$02 : sta $420B
    rep #$20 : lda !DMA_WRAM_PTR : clc : adc !DMA_COL_B : sta !DMA_WRAM_PTR
    inc !DMA_COL_CUR : dec !DMA_COL_REM : bne .wdc_lp
    rts

assert pc() <= $0FFF, "WRAM code exceeded $0200..$0FFF!"
base off
WramCodeEnd:

; ---- Bank $00 Embedded Assets ----
ZeroWord:     dw $0000
PaletteData:  incbin "../out/palette.bin"
CycPalData:   incbin "../out/cyc_pal.bin"
HdmaVoidData: incbin "../out/hdma_void.bin"
Sin64Data:    incbin "../out/sin64_lut.bin"
Bg2TilesData: incbin "../out/bg2_tiles.bin"
Bg2MapData:   incbin "../out/bg2_map.bin"
OamTilesData: incbin "../out/oam_tiles.bin"

; ---- Bank $01: SuperFX GSU-2 Mode 3 3DGS Phantom Titan Engine ----
incsrc "gsu_titan.asm"

; ---- Bank $02..$03 (GSU Linear Bank $41): Shared 3DGS Math + Custom Super-Gaussian Stamps ----
org $028000
    incbin "../../../snes/gaussian-splats/rom/out/luts.bin"
org $02B000
    incbin "../../../snes/gaussian-splats/rom/out/speed_luts.bin"

; ---- Bank $04 (GSU Linear Bank $42:$0000): 560-Splat Real 3DGS DamagedHelmet ----
org $048000
    incbin "../out/titan_bank42.bin"

; ---- Bank $05 ($05:8000..$05:BFFF): 32 x 512 B View-Dependent 3DGS SH Palettes ----
org $058000
ViewDepPalData: incbin "../out/viewdep_pals.bin"

; ---- Bank $06 ($06:8000..$06:BFFF): 64 x 256 B 3D->2D Anisotropic Ellipse Shape LUT ----
org $068000
AnisoShapeLut:  incbin "../out/aniso_shape_lut.bin"

org $07FFFF
    db $00
