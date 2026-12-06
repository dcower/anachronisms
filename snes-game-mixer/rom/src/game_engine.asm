; ============================================================================
; Engine B: Bit-Exact 65C816 60 FPS Multi-Mechanic Game Runtime (GMIX v1)
; ============================================================================
; Implements snes-game-mixer/ml/SPEC.md Section 3.3 & Section 4 bit-for-bit:
;   - CompileMix: scans PROG_BUF ($70:0100) into MixConfig + safety guards
;   - ResetGame: deterministic init for all concurrent mechanics + LFSR
;   - GameTick: 60 FPS exact update (FLAP/HORIZ/FREE4/LANE_HOP/DRIFT,
;     LASER_UP/FWD/AIM, BALL, TRAIL, SHIELD, PIPES, BRICKS, TRAFFIC,
;     ALIENS/METEORS/DRONES, PICKUPS, 4 TWISTS) + cosmetic particles
;   - BuildStateSnap: canonical 342-byte serializer at !SNAP_BUF ($1800)
; ============================================================================

; ---- Lookup Tables (word-aligned, zero-mul, zero-div) ----
HeroSpdTbl:
    ; SLOW (0..3)
    dw $01A0, $01A0, $0240, $01E0
    ; MED (4..7)
    dw $0240, $0240, $0300, $0280
    ; FAST (8..11)
    dw $02E0, $02E0, $03C0, $0340

FlapGravTbl:
    dw $002C, $0018, $0038, $0030
FlapVelTbl:
    dw $FC20, $FD20, $FB80, $FBE0   ; -0x03E0, -0x02E0, -0x0480, -0x0420
PipeSpdTbl:
    dw $0120, $0100, $01A0, $0160
PipeGapHalfTbl:
    dw 32, 36, 30, 29               ; PIPE_GAP >> 1 (64,72,60,58)
BallSpdTbl:
    dw $01B0, $0140, $0250, $0200
CarSpdTbl:
    dw $0140, $0110, $01E0, $01A0
CarSpdFTbl:
    dw $01C0, $0170, $0280, $0240
RateIntTbl:
    ; SLOW
    dw 68, 72, 50, 48
    ; MED
    dw 48, 52, 36, 34
    ; FAST
    dw 34, 38, 26, 24
ShotCdTbl:
    dw 10, 10, 8, 8
EfireCdTbl:
    dw 72, 76, 56, 44

; Brick pixel coordinates for b = 0..9 (word arrays!)
BrickXTbl:
    dw 32, 76, 120, 164, 208, 32, 76, 120, 164, 208
BrickYTbl:
    dw 34, 34, 34, 34, 34, 56, 56, 56, 56, 56

; Traffic car lane Y pixel coords for c = 0..5 (LANE_Y[c >> 1])
CarLaneYTbl:
    dw 88, 88, 124, 124, 160, 160

BitMaskTbl:
    dw $0001, $0002, $0004, $0008, $0010, $0020, $0040, $0080

; ============================================================================
; Deterministic Helpers
; ============================================================================

; NextRng: 16-bit Galois LFSR (poly 0xB400), returns new G_RNG in A (16-bit)
NextRng:
    rep #$20
    lda !G_RNG
    lsr a
    bcc .nr_ok
    eor.w #$B400
.nr_ok:
    sta !G_RNG
    rts

; RandX192: A = raw rng -> returns pixel X (24..215) in A
RandX192:
    rep #$20
    and.w #$00FF
    cmp.w #192
    bcc .rx_ok
    sec : sbc.w #192
.rx_ok:
    clc : adc.w #24
    rts

; RandY128: A = raw rng -> returns pixel Y (44..171) in A
RandY128:
    rep #$20
    and.w #$007F
    clc : adc.w #44
    rts

; Mul16: !G_SCR0 * !G_SCR1 -> low 16 bits in A
Mul16:
    rep #$30
    lda.w #$0000
    ldx.w #16
.m16_lp:
    lsr !G_SCR1
    bcc .m16_sk
    clc : adc !G_SCR0
.m16_sk:
    asl !G_SCR0
    dex
    bne .m16_lp
    rts

; OctantVel: inputs !G_OCT_DX, !G_OCT_DY, !G_OCT_CARD, !G_OCT_DIAG, !G_OCT_DEFVY
;            outputs !G_OCT_VX, !G_OCT_VY
OctantVel:
    rep #$30
    ; adx = abs(dx) -> !G_SCR0
    lda !G_OCT_DX : bpl .ov_dxp : eor.w #$FFFF : inc a
.ov_dxp:
    sta !G_SCR0
    ; ady = abs(dy) -> !G_SCR1
    lda !G_OCT_DY : bpl .ov_dyp : eor.w #$FFFF : inc a
.ov_dyp:
    sta !G_SCR1
    ; if adx == 0 and ady == 0 -> (0, def_vy)
    ora !G_SCR0
    bne .ov_nz
    stz !G_OCT_VX
    lda !G_OCT_DEFVY : sta !G_OCT_VY
    rts
.ov_nz:
    ; if adx > (ady << 1) -> (±card, 0)
    lda !G_SCR1 : asl a
    cmp !G_SCR0
    bcs .ov_chk_y            ; if (ady<<1) >= adx -> not horiz
    stz !G_OCT_VY
    lda !G_OCT_DX : bmi .ov_xn
    lda !G_OCT_CARD : sta !G_OCT_VX : rts
.ov_xn:
    lda.w #$0000 : sec : sbc !G_OCT_CARD : sta !G_OCT_VX : rts

.ov_chk_y:
    ; if ady > (adx << 1) -> (0, ±card)
    lda !G_SCR0 : asl a
    cmp !G_SCR1
    bcs .ov_diag
    stz !G_OCT_VX
    lda !G_OCT_DY : bmi .ov_yn
    lda !G_OCT_CARD : sta !G_OCT_VY : rts
.ov_yn:
    lda.w #$0000 : sec : sbc !G_OCT_CARD : sta !G_OCT_VY : rts

.ov_diag:
    lda !G_OCT_DX : bmi .ov_dxn
    lda !G_OCT_DIAG : bra .ov_dxs
.ov_dxn:
    lda.w #$0000 : sec : sbc !G_OCT_DIAG
.ov_dxs:
    sta !G_OCT_VX
    lda !G_OCT_DY : bmi .ov_dyn
    lda !G_OCT_DIAG : bra .ov_dys
.ov_dyn:
    lda.w #$0000 : sec : sbc !G_OCT_DIAG
.ov_dys:
    sta !G_OCT_VY
    rts

; MarkRule: A = opcode (0..103), sets G_LAST_RULE, G_RULE_FLASH=20, and G_RULE_SEEN bit!
MarkRule:
    rep #$30
    sta !G_LAST_RULE
    lda.w #20 : sta !G_RULE_FLASH
    ; Set bit in !G_RULE_SEEN[op >> 3] |= (1 << (op & 7))
    lda !G_LAST_RULE
    and.w #$0007 : asl a : tax
    lda BitMaskTbl,x : sta !G_SCR5
    lda !G_LAST_RULE : lsr a : lsr a : lsr a : tax
    sep #$20
    lda !G_RULE_SEEN,x
    ora !G_SCR5
    sta !G_RULE_SEEN,x
    rep #$20
    rts

; SpawnParticle: !G_SCR0 = px, !G_SCR1 = py, !G_SCR2 = kind (0=expl, 1=sparkle, 2=big)
SpawnParticle:
    rep #$30
    ldx.w #$0000
.sp_lp:
    lda !PART_TTL,x : beq .sp_fnd
    inx : inx : cpx.w #32 : bne .sp_lp
    rts
.sp_fnd:
    lda.w #12 : sta !PART_TTL,x
    lda !G_SCR0 : sta !PART_X,x
    lda !G_SCR1 : sta !PART_Y,x
    lda !G_SCR2 : sta !PART_KIND,x
    rts

; SpawnPbul: !G_PB_X, !G_PB_Y, !G_PB_VX, !G_PB_VY -> lowest free pbul 0..5
SpawnPbul:
    rep #$30
    ldx.w #$0000
.spb_lp:
    lda !PBUL_ACT,x : beq .spb_fnd
    inx : inx : cpx.w #12 : bne .spb_lp
    rts
.spb_fnd:
    lda !G_PB_X  : sta !PBUL_X,x
    lda !G_PB_Y  : sta !PBUL_Y,x
    lda !G_PB_VX : sta !PBUL_VX,x
    lda !G_PB_VY : sta !PBUL_VY,x
    lda.w #$0001 : sta !PBUL_ACT,x
    rts

; SpawnEbul: !G_PB_X, !G_PB_Y, !G_PB_VX, !G_PB_VY -> lowest free ebul 0..7
SpawnEbul:
    rep #$30
    ldx.w #$0000
.seb_lp:
    lda !EBUL_ACT,x : beq .seb_fnd
    inx : inx : cpx.w #16 : bne .seb_lp
    rts
.seb_fnd:
    lda !G_PB_X  : sta !EBUL_X,x
    lda !G_PB_Y  : sta !EBUL_Y,x
    lda !G_PB_VX : sta !EBUL_VX,x
    lda !G_PB_VY : sta !EBUL_VY,x
    lda.w #$0001 : sta !EBUL_ACT,x
    rts

; HurtHero: if shield_timer == 0 and invuln == 0 -> hp = max(0, hp-1), invuln = 45
HurtHero:
    rep #$20
    lda !G_SHLD_TMR : bne .hh_ret
    lda !G_INVULN   : bne .hh_ret
    lda !G_HP : beq .hh_inv
    dec a : sta !G_HP
.hh_inv:
    lda.w #45 : sta !G_INVULN
.hh_ret:
    rts

; ============================================================================
; CompileMix: Compiles PROG_BUF ($70:0100) into MixConfig ($1000..$101D)
; ============================================================================
CompileMix:
    rep #$30
    ; Defaults (SPEC.md 3.3)
    stz !CFG_PAL_A
    lda.w #$0001 : sta !CFG_PAL_B
    stz !CFG_BG
    lda.w #$0002 : sta !CFG_MOVE      ; FREE4
    lda.w #$0001 : sta !CFG_SPD       ; MED
    stz !CFG_TOOLS
    stz !CFG_WORLD
    stz !CFG_ENEMY
    stz !CFG_EFIRE
    lda.w #$0001 : sta !CFG_RATE      ; MED
    stz !CFG_PICKUP
    stz !CFG_SCORE_MASK
    lda.w #12    : sta !CFG_GOAL
    lda.w #5     : sta !CFG_HP_MAX
    stz !CFG_TWIST

    ldx.w #$0000
.cm_lp:
    cpx !TEL_PROGLEN : bcc + : jmp .cm_done : +
    lda !SRAM_PROG_BUF,x
    and.w #$00FF
    inx
    cmp.w #102 : bne + : jmp .cm_done : +  ; HALT

    cmp.w #6 : bcs .cm_palb
    sta !CFG_PAL_A : jmp .cm_lp
.cm_palb:
    cmp.w #12 : bcs .cm_bg
    sec : sbc.w #6 : sta !CFG_PAL_B : jmp .cm_lp
.cm_bg:
    cmp.w #56 : bcc .cm_skip
    cmp.w #60 : bcs .cm_move
    sec : sbc.w #56 : sta !CFG_BG : jmp .cm_lp
.cm_skip:
    jmp .cm_lp
.cm_move:
    cmp.w #61 : bcc .cm_skip          ; 60 = ART_DONE
    cmp.w #66 : bcs .cm_spd
    sec : sbc.w #61 : sta !CFG_MOVE : jmp .cm_lp
.cm_spd:
    cmp.w #69 : bcs .cm_tools
    sec : sbc.w #66 : sta !CFG_SPD : jmp .cm_lp
.cm_tools:
    cmp.w #74 : bcs .cm_world
    sec : sbc.w #69 : asl a : tay
    lda BitMaskTbl,y : ora !CFG_TOOLS : sta !CFG_TOOLS : jmp .cm_lp
.cm_world:
    cmp.w #77 : bcs .cm_enemy
    sec : sbc.w #74 : asl a : tay
    lda BitMaskTbl,y : ora !CFG_WORLD : sta !CFG_WORLD : jmp .cm_lp
.cm_enemy:
    cmp.w #81 : bcs .cm_efire
    sec : sbc.w #77 : sta !CFG_ENEMY : jmp .cm_lp
.cm_efire:
    cmp.w #84 : bcs .cm_rate
    sec : sbc.w #81 : sta !CFG_EFIRE : jmp .cm_lp
.cm_rate:
    cmp.w #87 : bcs .cm_pickup
    sec : sbc.w #84 : sta !CFG_RATE : jmp .cm_lp
.cm_pickup:
    cmp.w #90 : bcs .cm_score
    sec : sbc.w #87 : sta !CFG_PICKUP : jmp .cm_lp
.cm_score:
    cmp.w #94 : bcs .cm_goal
    sec : sbc.w #90 : asl a : tay
    lda BitMaskTbl,y : ora !CFG_SCORE_MASK : sta !CFG_SCORE_MASK : jmp .cm_lp
.cm_goal:
    cmp.w #94 : bne .cm_g20
    lda.w #12 : sta !CFG_GOAL : jmp .cm_lp
.cm_g20:
    cmp.w #95 : bne .cm_hp3
    lda.w #20 : sta !CFG_GOAL : jmp .cm_lp
.cm_hp3:
    cmp.w #96 : bne .cm_hp5
    lda.w #3 : sta !CFG_HP_MAX : jmp .cm_lp
.cm_hp5:
    cmp.w #97 : bne .cm_twist
    lda.w #5 : sta !CFG_HP_MAX : jmp .cm_lp
.cm_twist:
    cmp.w #98 : bcc .cm_skip2
    cmp.w #102 : bcs .cm_skip2
    sec : sbc.w #98 : sta !CFG_TWIST
.cm_skip2:
    jmp .cm_lp

.cm_done:
    ; Safety guards (SPEC.md 3.3)
    lda !CFG_WORLD : ora !CFG_ENEMY : ora !CFG_PICKUP : bne .cm_sg2
    lda.w #$0001 : sta !CFG_ENEMY
.cm_sg2:
    lda !CFG_TOOLS : bne .cm_sg3
    lda !CFG_ENEMY : bne .cm_set_l
    lda !CFG_WORLD : bit.w #$0002 : beq .cm_sg3
.cm_set_l:
    lda.w #$0001 : sta !CFG_TOOLS
.cm_sg3:
    lda !CFG_SCORE_MASK : bne .cm_ret
    lda.w #$000F : sta !CFG_SCORE_MASK
.cm_ret:
    rts

; ============================================================================
; ResetGame: Exact MixerSim.reset() matching SPEC.md Section 4.3
; ============================================================================
ResetGame:
    rep #$30
    ; game_rng = ((seed ^ (((prompt_idx + 1) * 0x5A3D) & 0xFFFF)) ^ 0xA55A) & 0xFFFF; 0 -> 0xBEEF
    lda !TEL_PROMPT_IDX : inc a : sta !G_SCR0
    lda.w #$5A3D : sta !G_SCR1
    jsr Mul16
    eor !TEL_SEED
    eor.w #$A55A
    bne .rg_ok
    lda.w #$BEEF
.rg_ok:
    sta !G_RNG

    stz !G_FRAME
    stz !G_SCORE
    lda !CFG_HP_MAX : sta !G_HP
    stz !G_STATUS
    stz !G_INVULN
    stz !G_SHOT_CD
    stz !G_SHLD_TMR
    stz !G_SHLD_CD
    stz !G_HOP_CD
    stz !G_FROG_X
    stz !G_PREV_PAD
    lda.w #$00FF : sta !G_LAST_RULE
    stz !G_RULE_FLASH
    stz !G_PVX
    stz !G_PVY

    ; Clear rule-seen bitmask & cosmetic particles
    ldx.w #$0000
.rg_clr_rs:
    stz !G_RULE_SEEN,x : inx : inx : cpx.w #16 : bne .rg_clr_rs
    ldx.w #$0000
.rg_clr_pt:
    stz !PART_TTL,x : inx : inx : cpx.w #32 : bne .rg_clr_pt

    ; Initial Hero Position by CFG_MOVE
    lda !CFG_MOVE
    beq .rg_p0
    cmp.w #1 : beq .rg_p1
    cmp.w #2 : beq .rg_p2
    cmp.w #3 : beq .rg_p3
    ; 4: DRIFT (120, 128)
    lda.w #$7800 : sta !G_PX
    lda.w #$8000 : sta !G_PY
    brl .rg_clr_arrays
.rg_p0: ; FLAP (56, 104)
    lda.w #$3800 : sta !G_PX
    lda.w #$6800 : sta !G_PY
    brl .rg_clr_arrays
.rg_p1: ; HORIZ (120, 186)
    lda.w #$7800 : sta !G_PX
    lda.w #$BA00 : sta !G_PY
    brl .rg_clr_arrays
.rg_p2: ; FREE4 (120, 136)
    lda.w #$7800 : sta !G_PX
    lda.w #$8800 : sta !G_PY
    brl .rg_clr_arrays
.rg_p3: ; LANE_HOP (120, 184)
    lda.w #$7800 : sta !G_PX
    lda.w #$B800 : sta !G_PY

.rg_clr_arrays:
    ; Zero entire entity/bullet/pipe/car/ball/trail/pickup region ($1200..$13BF)
    ldx.w #$0000
.rg_za:
    stz $1200,x : inx : inx : cpx.w #$01C0 : bne .rg_za

    ; Cache twist * 2 in !G_TW_OFF
    lda !CFG_TWIST : asl a : sta !G_TW_OFF : tay

    ; Pipes (world_mask & 1): pipe[0]=(136<<8, 96), pipe[1]=(236<<8, 116)
    lda !CFG_WORLD : bit.w #$0001 : beq .rg_no_pipes
    lda.w #$8800 : sta !PIPE_X+0
    lda.w #96    : sta !PIPE_GAPY+0
    stz !PIPE_SCORED+0
    lda.w #$0001 : sta !PIPE_ACTIVE+0
    lda.w #$EC00 : sta !PIPE_X+2
    lda.w #116   : sta !PIPE_GAPY+2
    stz !PIPE_SCORED+2
    lda.w #$0001 : sta !PIPE_ACTIVE+2
    bra .rg_bricks
.rg_no_pipes:
    lda.w #96 : sta !PIPE_GAPY+0 : sta !PIPE_GAPY+2

.rg_bricks:
    lda !CFG_WORLD : bit.w #$0002 : beq .rg_cars
    ldx.w #$0000
    lda.w #$0001
.rg_bk_lp:
    sta !BRICK_ACT,x : inx : inx : cpx.w #20 : bne .rg_bk_lp

.rg_cars:
    lda !CFG_WORLD : bit.w #$0004 : beq .rg_balls
    ldy !G_TW_OFF
    lda CarSpdTbl,y : sta !G_SCR0     ; +sp
    lda.w #$0000 : sec : sbc CarSpdFTbl,y : sta !G_SCR1 ; -spf
    lda.w #$1800 : sta !CAR_X+0  : lda !G_SCR0 : sta !CAR_VX+0  : lda.w #1 : sta !CAR_ACT+0
    lda.w #$9800 : sta !CAR_X+2  : lda !G_SCR0 : sta !CAR_VX+2  : lda.w #1 : sta !CAR_ACT+2
    lda.w #$4000 : sta !CAR_X+4  : lda !G_SCR1 : sta !CAR_VX+4  : lda.w #1 : sta !CAR_ACT+4
    lda.w #$C000 : sta !CAR_X+6  : lda !G_SCR1 : sta !CAR_VX+6  : lda.w #1 : sta !CAR_ACT+6
    lda.w #$6400 : sta !CAR_X+8  : lda !G_SCR0 : sta !CAR_VX+8  : lda.w #1 : sta !CAR_ACT+8
    lda.w #$DC00 : sta !CAR_X+10 : lda !G_SCR0 : sta !CAR_VX+10 : lda.w #1 : sta !CAR_ACT+10

.rg_balls:
    lda !CFG_TOOLS : bit.w #$0004 : beq .rg_trail
    ldy !G_TW_OFF
    lda BallSpdTbl,y : sta !G_SCR0    ; +bs
    lda.w #$7800 : sta !BALL_X+0
    lda.w #$6800 : sta !BALL_Y+0
    lda !G_SCR0  : sta !BALL_VX+0 : sta !BALL_VY+0
    lda.w #$0001 : sta !BALL_ACT+0
    lda !CFG_TWIST : cmp.w #3 : bne .rg_trail
    lda.w #$8800 : sta !BALL_X+2
    lda.w #$5C00 : sta !BALL_Y+2
    lda.w #$0000 : sec : sbc !G_SCR0 : sta !BALL_VX+2
    lda !G_SCR0  : sta !BALL_VY+2
    lda.w #$0001 : sta !BALL_ACT+2

.rg_trail:
    lda !CFG_TOOLS : bit.w #$0008 : beq .rg_no_trail
    lda.w #4 : sta !G_TRAIL_LEN
    stz !G_TRAIL_CD
    ldx.w #$0000
.rg_tr_lp:
    lda !G_PX : sta !TRAIL_X,x
    lda !G_PY : sta !TRAIL_Y,x
    inx : inx : cpx.w #16 : bne .rg_tr_lp
    bra .rg_spawners
.rg_no_trail:
    stz !G_TRAIL_LEN
    stz !G_TRAIL_CD

.rg_spawners:
    lda !CFG_ENEMY : beq .rg_no_en
    lda.w #18 : bra .rg_st_en
.rg_no_en:
    lda.w #$FFFF
.rg_st_en:
    sta !G_SPAWN_TMR

    lda !CFG_PICKUP
    cmp.w #2 : beq .rg_pk_arena
    cmp.w #1 : beq .rg_pk_drift
    lda.w #$FFFF : sta !G_PICKUP_TMR
    bra .rg_done
.rg_pk_drift:
    lda.w #32 : sta !G_PICKUP_TMR
    bra .rg_done
.rg_pk_arena:
    lda.w #$FFFF : sta !G_PICKUP_TMR
    ldx.w #$0000
.rg_pka_lp:
    phx
    jsr NextRng : jsr RandX192 : xba : and.w #$FF00 : sta !G_SCR0
    jsr NextRng : jsr RandY128 : xba : and.w #$FF00 : sta !G_SCR1
    plx
    lda !G_SCR0 : sta !PK_X,x
    lda !G_SCR1 : sta !PK_Y,x
    stz !PK_VX,x : stz !PK_VY,x
    lda.w #$0001 : sta !PK_ACT,x
    inx : inx : cpx.w #4 : bne .rg_pka_lp

.rg_done:
    jsr BuildStateSnap
    rts

; ============================================================================
; GameTick: Exact MixerSim.step_frame(pad) — A = 16-bit SNES joypad mask
; ============================================================================
GameTick:
    rep #$30
    sta !G_PAD
    lda !G_STATUS : beq .gt_run
    lda !G_PAD : sta !G_PREV_PAD
    jmp .gt_particles

.gt_run:
    ; pressed = pad & (~prev_pad)
    lda !G_PREV_PAD : eor.w #$FFFF : and !G_PAD : sta !G_PRESSED
    lda !G_PAD : sta !G_PREV_PAD

    ; 1. Frame & Timers
    inc !G_FRAME
    lda !G_INVULN     : beq + : dec !G_INVULN     : +
    lda !G_SHOT_CD    : beq + : dec !G_SHOT_CD    : +
    lda !G_SHLD_TMR   : beq + : dec !G_SHLD_TMR   : +
    lda !G_SHLD_CD    : beq + : dec !G_SHLD_CD    : +
    lda !G_HOP_CD     : beq + : dec !G_HOP_CD     : +
    lda !G_RULE_FLASH : beq + : dec !G_RULE_FLASH : +

    ; Cache twist*2 & current hero speed
    lda !CFG_TWIST : asl a : sta !G_TW_OFF
    lda !CFG_SPD : asl a : asl a : clc : adc !CFG_TWIST : asl a : tax
    lda HeroSpdTbl,x
    ldy !G_SHLD_TMR : beq + : clc : adc.w #$00C0 : +
    sta !G_SPD_CUR

    ; 2. Hero Movement (CFG_MOVE)
    lda !CFG_MOVE
    beq .mv_flap
    cmp.w #1 : bne + : jmp .mv_horiz : +
    cmp.w #2 : bne + : jmp .mv_free4 : +
    cmp.w #3 : bne + : jmp .mv_lane  : +
    jmp .mv_drift

.mv_flap:
    ; dx = ((spd>>1) if RIGHT) - ((spd>>1) if LEFT)
    lda !G_SPD_CUR : lsr a : sta !G_SCR0
    lda !G_PAD : bit.w #!BTN_RIGHT : beq +
    lda !G_PX : clc : adc !G_SCR0 : sta !G_PX
+   lda !G_PAD : bit.w #!BTN_LEFT : beq +
    lda !G_PX : sec : sbc !G_SCR0 : sta !G_PX
+   lda !G_PX
    cmp.w #$1000 : bcs + : lda.w #$1000 : +
    cmp.w #$E001 : bcc + : lda.w #$E000 : +
    sta !G_PX

    ldy !G_TW_OFF
    lda !G_PRESSED : bit.w #(!BTN_UP|!BTN_B) : beq .mf_grav
    lda FlapVelTbl,y : sta !G_PVY
.mf_grav:
    lda !G_PVY : clc : adc FlapGravTbl,y
    ; signed min(0x0480, p_vy): if negative keep, else cap at 0x0480
    bmi .mf_vyok
    cmp.w #$0481 : bcc .mf_vyok
    lda.w #$0480
.mf_vyok:
    sta !G_PVY
    clc : adc !G_PY : sta !G_PY
    cmp.w #!Y_MIN : bcc .mf_top
    cmp.w #$E000  : bcs .mf_top
    cmp.w #(!Y_MAX+1) : bcc .mf_done
    lda.w #!Y_MAX : sta !G_PY : stz !G_PVY : bra .mf_done
.mf_top:
    lda.w #!Y_MIN : sta !G_PY : stz !G_PVY
.mf_done:
    jmp .step3_tools

.mv_horiz:
    lda !G_PAD : bit.w #!BTN_RIGHT : beq +
    lda !G_PX : clc : adc !G_SPD_CUR : sta !G_PX
+   lda !G_PAD : bit.w #!BTN_LEFT : beq +
    lda !G_PX : sec : sbc !G_SPD_CUR : sta !G_PX
+   lda !G_PX
    cmp.w #!X_MIN : bcs + : lda.w #!X_MIN : +
    cmp.w #(!X_MAX+1) : bcc + : lda.w #!X_MAX : +
    sta !G_PX

    lda !G_SPD_CUR : lsr a : sta !G_SCR0
    lda !G_PAD : bit.w #!BTN_DOWN : beq +
    lda !G_PY : clc : adc !G_SCR0 : sta !G_PY
+   lda !G_PAD : bit.w #!BTN_UP : beq +
    lda !G_PY : sec : sbc !G_SCR0 : sta !G_PY
+   lda !G_PY
    cmp.w #$A800 : bcs + : lda.w #$A800 : +
    cmp.w #(!Y_MAX+1) : bcc + : lda.w #!Y_MAX : +
    sta !G_PY
    jmp .step3_tools

.mv_free4:
    lda !G_PAD : bit.w #!BTN_RIGHT : beq +
    lda !G_PX : clc : adc !G_SPD_CUR : sta !G_PX
+   lda !G_PAD : bit.w #!BTN_LEFT : beq +
    lda !G_PX : sec : sbc !G_SPD_CUR : sta !G_PX
+   lda !G_PX
    cmp.w #!X_MIN : bcs + : lda.w #!X_MIN : +
    cmp.w #(!X_MAX+1) : bcc + : lda.w #!X_MAX : +
    sta !G_PX

    lda !G_PAD : bit.w #!BTN_DOWN : beq +
    lda !G_PY : clc : adc !G_SPD_CUR : sta !G_PY
+   lda !G_PAD : bit.w #!BTN_UP : beq +
    lda !G_PY : sec : sbc !G_SPD_CUR : sta !G_PY
+   lda !G_PY
    cmp.w #!Y_MIN : bcs + : lda.w #!Y_MIN : +
    cmp.w #(!Y_MAX+1) : bcc + : lda.w #!Y_MAX : +
    sta !G_PY
    jmp .step3_tools

.mv_lane:
    lda !G_PAD : bit.w #!BTN_RIGHT : beq +
    lda !G_PX : clc : adc !G_SPD_CUR : sta !G_PX
+   lda !G_PAD : bit.w #!BTN_LEFT : beq +
    lda !G_PX : sec : sbc !G_SPD_CUR : sta !G_PX
+   lda !G_PX
    cmp.w #!X_MIN : bcs + : lda.w #!X_MIN : +
    cmp.w #(!X_MAX+1) : bcc + : lda.w #!X_MAX : +
    sta !G_PX

    lda !G_HOP_CD : bne .ml_cross
    lda !G_PAD : bit.w #!BTN_UP : beq .ml_chk_dn
    lda !G_PY : sec : sbc.w #$1800
    bcc .ml_top : cmp.w #!Y_MIN : bcs .ml_sety
.ml_top:
    lda.w #!Y_MIN
.ml_sety:
    sta !G_PY
    lda.w #10 : sta !G_HOP_CD
    bra .ml_cross
.ml_chk_dn:
    lda !G_PAD : bit.w #!BTN_DOWN : beq .ml_cross
    lda !G_PY : clc : adc.w #$1800
    cmp.w #(!Y_MAX+1) : bcc + : lda.w #!Y_MAX : +
    sta !G_PY
    lda.w #10 : sta !G_HOP_CD
.ml_cross:
    lda !CFG_WORLD : bit.w #$0004 : beq .ml_done
    lda !G_PY : cmp.w #$2801 : bcs .ml_chk_bot
    lda !G_FROG_X : bne .ml_done
    lda.w #$0001 : sta !G_FROG_X
    inc !G_SCORE : inc !G_SCORE
    lda.w #91 : jsr MarkRule
    bra .ml_done
.ml_chk_bot:
    cmp.w #$A800 : bcc .ml_done
    stz !G_FROG_X
.ml_done:
    jmp .step3_tools

.mv_drift:
    lda !CFG_TWIST : cmp.w #2 : beq + : lda.w #$0040 : bra ++ : + : lda.w #$0058 : ++
    sta !G_SCR0                      ; acc
    lda !G_PAD : bit.w #!BTN_RIGHT : beq +
    lda !G_PVX : clc : adc !G_SCR0 : sta !G_PVX
+   lda !G_PAD : bit.w #!BTN_LEFT : beq +
    lda !G_PVX : sec : sbc !G_SCR0 : sta !G_PVX
+   lda !G_PAD : bit.w #!BTN_DOWN : beq +
    lda !G_PVY : clc : adc !G_SCR0 : sta !G_PVY
+   lda !G_PAD : bit.w #!BTN_UP : beq +
    lda !G_PVY : sec : sbc !G_SCR0 : sta !G_PVY
+

    ; Arithmetic drag: p_vx -= p_vx >> sh (sh = 5 if twist==1 else 4)
    lda !CFG_TWIST : cmp.w #1 : beq + : ldx.w #4 : bra ++ : + : ldx.w #5 : ++
    stx !G_SCR1
    lda !G_PVX
.md_sx:
    cmp.w #$8000 : ror a : dex : bne .md_sx
    sta !G_SCR2
    lda !G_PVX : sec : sbc !G_SCR2 : sta !G_PVX

    ldx !G_SCR1
    lda !G_PVY
.md_sy:
    cmp.w #$8000 : ror a : dex : bne .md_sy
    sta !G_SCR2
    lda !G_PVY : sec : sbc !G_SCR2 : sta !G_PVY

    ; Clamp p_vx, p_vy to [-spd, +spd]
    lda.w #$0000 : sec : sbc !G_SPD_CUR : sta !G_SCR2 ; -spd
    lda !G_PVX : bmi .md_vxn
    cmp !G_SPD_CUR : bcc .md_vxok : lda !G_SPD_CUR : bra .md_vxok
.md_vxn:
    cmp !G_SCR2 : bcs .md_vxok : lda !G_SCR2
.md_vxok:
    sta !G_PVX

    lda !G_PVY : bmi .md_vyn
    cmp !G_SPD_CUR : bcc .md_vyok : lda !G_SPD_CUR : bra .md_vyok
.md_vyn:
    cmp !G_SCR2 : bcs .md_vyok : lda !G_SCR2
.md_vyok:
    sta !G_PVY

    ; Integrate & wrap
    lda !G_PX : clc : adc !G_PVX : sta !G_PX
    cmp.w #!X_MIN : bcc .md_wxmax
    cmp.w #$F800  : bcs .md_wxmax
    cmp.w #(!X_MAX+1) : bcc .md_wy
    lda.w #!X_MIN : sta !G_PX : bra .md_wy
.md_wxmax:
    lda.w #!X_MAX : sta !G_PX
.md_wy:
    lda !G_PY : clc : adc !G_PVY : sta !G_PY
    cmp.w #!Y_MIN : bcc .md_wymax
    cmp.w #$E800  : bcs .md_wymax
    cmp.w #(!Y_MAX+1) : bcc .step3_tools
    lda.w #!Y_MIN : sta !G_PY : bra .step3_tools
.md_wymax:
    lda.w #!Y_MAX : sta !G_PY

; ---- 3. Hero Active Tools ----
.step3_tools:
    ; fire_held -> !G_SCR0, fire_edge -> !G_SCR1
    lda.w #!BTN_Y
    ldy !CFG_MOVE : beq + : ora.w #!BTN_B : +
    sta !G_SCR2
    and !G_PAD     : sta !G_SCR0     ; fire_held != 0
    lda !G_SCR2
    and !G_PRESSED : sta !G_SCR1     ; fire_edge != 0

    ; Lasers (tools & 3)
    lda !CFG_TOOLS : bit.w #$0003 : bne + : jmp .s3_shield : +
    lda !G_SCR0 : bne + : jmp .s3_shield : +
    lda !G_SHOT_CD : beq + : jmp .s3_shield : +

    lda !CFG_TOOLS : bit.w #$0001 : beq .s3_lfwd
    lda !G_PX : clc : adc.w #$0400 : sta !G_PB_X
    lda !G_PY : sec : sbc.w #$0400 : sta !G_PB_Y
    stz !G_PB_VX
    lda.w #$FB80 : sta !G_PB_VY      ; -0x0480
    jsr SpawnPbul

.s3_lfwd:
    lda !CFG_TOOLS : bit.w #$0002 : bne + : jmp .s3_setcd : +
    lda !CFG_MOVE : bne .s3_laim
    lda !G_PX : clc : adc.w #$0C00 : sta !G_PB_X
    lda !G_PY : clc : adc.w #$0400 : sta !G_PB_Y
    lda.w #$0480 : sta !G_PB_VX
    stz !G_PB_VY
    jsr SpawnPbul
    jmp .s3_setcd

.s3_laim:
    ; Find lowest active enemy minimizing |ex - px| + |ey - py|
    lda.w #9999 : sta !G_SCR2        ; best_d
    lda.w #$FFFF : sta !G_SCR3       ; best_idx (word offset)
    lda !G_PX : xba : and.w #$00FF : sta !G_SCR4 ; px
    lda !G_PY : xba : and.w #$00FF : sta !G_SCR5 ; py
    ldx.w #$0000
.s3_aim_lp:
    lda !ENT_ACT,x : beq .s3_aim_nx
    lda !ENT_X,x : xba : and.w #$00FF : sec : sbc !G_SCR4
    bpl + : eor.w #$FFFF : inc a : +
    pha
    lda !ENT_Y,x : xba : and.w #$00FF : sec : sbc !G_SCR5
    bpl + : eor.w #$FFFF : inc a : +
    clc : adc $01,s
    ply
    cmp !G_SCR2 : bcs .s3_aim_nx
    sta !G_SCR2 : stx !G_SCR3
.s3_aim_nx:
    inx : inx : cpx.w #12 : bne .s3_aim_lp

    ldx !G_SCR3 : cpx.w #$FFFF : beq .s3_aim_def
    lda !ENT_X,x : xba : and.w #$00FF : sec : sbc !G_SCR4 : sta !G_OCT_DX
    lda !ENT_Y,x : xba : and.w #$00FF : sec : sbc !G_SCR5 : sta !G_OCT_DY
    lda.w #$0440 : sta !G_OCT_CARD
    lda.w #$0300 : sta !G_OCT_DIAG
    lda.w #$FBC0 : sta !G_OCT_DEFVY  ; -0x0440
    jsr OctantVel
    lda !G_OCT_VX : sta !G_PB_VX
    lda !G_OCT_VY : sta !G_PB_VY
    bra .s3_aim_sp
.s3_aim_def:
    stz !G_PB_VX
    lda.w #$FBC0 : sta !G_PB_VY
.s3_aim_sp:
    lda !G_PX : clc : adc.w #$0400 : sta !G_PB_X
    lda !G_PY : clc : adc.w #$0400 : sta !G_PB_Y
    jsr SpawnPbul

.s3_setcd:
    ldy !G_TW_OFF
    lda ShotCdTbl,y : sta !G_SHOT_CD

.s3_shield:
    lda !CFG_TOOLS : bit.w #$0010 : beq .s3_trail
    lda !G_SCR1 : beq .s3_trail      ; fire_edge
    lda !G_SHLD_CD : bne .s3_trail
    lda.w #24 : sta !G_SHLD_TMR
    lda.w #64 : sta !G_SHLD_CD

.s3_trail:
    lda !CFG_TOOLS : bit.w #$0008 : bne + : jmp .step4_world : +
    lda !CFG_MOVE : bne .s3_tr_cd
    ; MOVE_FLAP: shift active trail[0..trail_len-1] left by PIPE_SPD[tw]
    ldy !G_TW_OFF : lda PipeSpdTbl,y : sta !G_SCR0
    lda !G_TRAIL_LEN : beq .s3_tr_cd
    asl a : sta !G_SCR1
    ldx.w #$0000
.s3_tf_lp:
    lda !TRAIL_X,x : sec : sbc !G_SCR0
    cmp.w #!X_MIN : bcs + : lda.w #!X_MIN : +
    sta !TRAIL_X,x
    inx : inx : cpx !G_SCR1 : bne .s3_tf_lp
.s3_tr_cd:
    lda !G_TRAIL_CD : beq + : dec !G_TRAIL_CD : +
    lda !G_TRAIL_CD : bne .step4_world
    ; d_man = abs((p_x>>8) - (trail[0].x>>8)) + abs((p_y>>8) - (trail[0].y>>8))
    lda !CFG_MOVE : beq .s3_tr_push
    lda !G_PX : xba : and.w #$00FF : sta !G_SCR0
    lda !TRAIL_X+0 : xba : and.w #$00FF : sec : sbc !G_SCR0
    bpl + : eor.w #$FFFF : inc a : +
    sta !G_SCR2
    lda !G_PY : xba : and.w #$00FF : sta !G_SCR0
    lda !TRAIL_Y+0 : xba : and.w #$00FF : sec : sbc !G_SCR0
    bpl + : eor.w #$FFFF : inc a : +
    clc : adc !G_SCR2
    cmp.w #5 : bcc .step4_world
.s3_tr_push:
    ldx.w #14
.s3_tp_lp:
    lda !TRAIL_X-2,x : sta !TRAIL_X,x
    lda !TRAIL_Y-2,x : sta !TRAIL_Y,x
    dex : dex : bne .s3_tp_lp
    lda !G_PX : sta !TRAIL_X+0
    lda !G_PY : sta !TRAIL_Y+0
    lda.w #4 : sta !G_TRAIL_CD

; ---- 4. Update World Obstacles (Pipes & Traffic) ----
.step4_world:
    lda !CFG_WORLD : bit.w #$0001 : beq .s4_cars
    ldy !G_TW_OFF : lda PipeSpdTbl,y : sta !G_SCR0
    ldx.w #$0000
.s4_p_lp:
    lda !PIPE_X,x : sec : sbc !G_SCR0 : sta !PIPE_X,x
    cmp.w #$0400 : bcc .s4_pwrap
    cmp.w #$F000 : bcc .s4_pscore
.s4_pwrap:
    lda.w #$EE00 : sta !PIPE_X,x     ; 238 << 8
    phx : jsr NextRng : plx
    and.w #$003F : clc : adc.w #64 : sta !PIPE_GAPY,x
    stz !PIPE_SCORED,x
.s4_pscore:
    lda !PIPE_SCORED,x : bne .s4_pnx
    lda !PIPE_X,x : xba : and.w #$00FF : clc : adc.w #16 : sta !G_SCR1
    lda !G_PX : xba : and.w #$00FF
    cmp !G_SCR1 : beq .s4_pnx : bcc .s4_pnx
    lda.w #$0001 : sta !PIPE_SCORED,x
    inc !G_SCORE
    phx : lda.w #91 : jsr MarkRule : plx
.s4_pnx:
    inx : inx : cpx.w #4 : bne .s4_p_lp

.s4_cars:
    lda !CFG_WORLD : bit.w #$0004 : beq .step5_balls
    ldx.w #$0000
.s4_c_lp:
    lda !CAR_X,x : clc : adc !CAR_VX,x : sta !CAR_X,x
    lda !CAR_VX,x : bmi .s4_cneg
    lda !CAR_X,x : cmp.w #$F001 : bcc .s4_cnx
    lda.w #$0800 : sta !CAR_X,x : bra .s4_cnx
.s4_cneg:
    lda !CAR_X,x : cmp.w #$0800 : bcc .s4_cwr
    cmp.w #$F000 : bcc .s4_cnx
.s4_cwr:
    lda.w #$F000 : sta !CAR_X,x
.s4_cnx:
    inx : inx : cpx.w #12 : bne .s4_c_lp

; ---- 5. Update Bouncing Energy Balls ----
.step5_balls:
    lda !CFG_TOOLS : bit.w #$0004 : bne + : jmp .step6_spawners : +
    lda !G_PX : xba : and.w #$00FF : sta !G_SCR0 ; px
    lda !G_PY : xba : and.w #$00FF : sta !G_SCR1 ; py
    ldy !G_TW_OFF : lda BallSpdTbl,y : sta !G_SCR2 ; bs
    ldx.w #$0000
.s5_b_lp:
    lda !BALL_ACT,x : bne + : jmp .s5_bnx : +
    lda !BALL_X,x : clc : adc !BALL_VX,x : sta !BALL_X,x
    lda !BALL_Y,x : clc : adc !BALL_VY,x : sta !BALL_Y,x

    ; Left/Right walls
    lda !BALL_X,x : cmp.w #!X_MIN : bcc .s5_bl
    cmp.w #$F800 : bcs .s5_bl
    cmp.w #(!X_MAX+1) : bcc .s5_by
    lda.w #!X_MAX : sta !BALL_X,x
    lda !BALL_VX,x : bmi .s5_by : eor.w #$FFFF : inc a : sta !BALL_VX,x : bra .s5_by
.s5_bl:
    lda.w #!X_MIN : sta !BALL_X,x
    lda !BALL_VX,x : bpl .s5_by : eor.w #$FFFF : inc a : sta !BALL_VX,x
.s5_by:
    ; Top/Bottom walls
    lda !BALL_Y,x : cmp.w #!Y_MIN : bcc .s5_bt
    cmp.w #$E800 : bcs .s5_bt
    cmp.w #(!Y_MAX+1) : bcc .s5_bdef
    lda.w #!Y_MAX : sta !BALL_Y,x
    lda !BALL_VY,x : bmi .s5_bdef : eor.w #$FFFF : inc a : sta !BALL_VY,x : bra .s5_bdef
.s5_bt:
    lda.w #!Y_MIN : sta !BALL_Y,x
    lda !BALL_VY,x : bpl .s5_bdef : eor.w #$FFFF : inc a : sta !BALL_VY,x

.s5_bdef:
    ; Hero deflection: abs(bx-px)<16 and abs(by-py)<14 and ball.vy > 0
    lda !BALL_VY,x : bmi .s5_skip : beq .s5_skip
    lda !BALL_X,x : xba : and.w #$00FF : sec : sbc !G_SCR0 : sta !G_SCR3 ; bx - px (signed)
    bpl + : eor.w #$FFFF : inc a : +
    cmp.w #16 : bcs .s5_skip
    lda !BALL_Y,x : xba : and.w #$00FF : sec : sbc !G_SCR1
    bpl + : eor.w #$FFFF : inc a : +
    cmp.w #14 : bcc .s5_def_go
.s5_skip:
    jmp .s5_bnx
.s5_def_go:

    ; Deflect!
    lda.w #$0000 : sec : sbc !G_SCR2 : sta !BALL_VY,x ; -bs
    lda !G_SCR3 : asl a : asl a : asl a : asl a       ; (bx - px) << 4
    ; Clamp to [-0x0280, +0x0280]
    bmi .s5_nvxn
    cmp.w #$0281 : bcc .s5_nvxok : lda.w #$0280 : bra .s5_nvxok
.s5_nvxn:
    cmp.w #$FD80 : bcs .s5_nvxok : lda.w #$FD80
.s5_nvxok:
    bne .s5_nvxst
    lda !G_FRAME : bit.w #$0001 : beq +
    lda.w #$0000 : sec : sbc !G_SCR2 : bra .s5_nvxst
+   lda !G_SCR2
.s5_nvxst:
    sta !BALL_VX,x
    lda !G_PY : sec : sbc.w #$0C00
    bcc .s5_bymin : cmp.w #!Y_MIN : bcs .s5_byst
.s5_bymin:
    lda.w #!Y_MIN
.s5_byst:
    sta !BALL_Y,x
    ; Juggle score if no bricks and no enemies
    lda !CFG_WORLD : bit.w #$0002 : bne .s5_bnx
    lda !CFG_ENEMY : bne .s5_bnx
    inc !G_SCORE
    phx : lda.w #92 : jsr MarkRule : plx
.s5_bnx:
    inx : inx : cpx.w #4 : beq + : jmp .s5_b_lp : +

; ---- 6. Enemy & Drift Pickup Spawners ----
.step6_spawners:
    lda !CFG_ENEMY : bne + : jmp .s6_pickup : +
    dec !G_SPAWN_TMR
    beq + : jmp .s6_pickup : +
    lda !CFG_RATE : asl a : asl a : clc : adc !CFG_TWIST : asl a : tax
    lda RateIntTbl,x : sta !G_SPAWN_TMR

    ; Count active ents; if < 5 allocate lowest free 0..5
    ldy.w #$0000
    ldx.w #$0000
.s6_cnt:
    lda !ENT_ACT,x : beq + : iny : +
    inx : inx : cpx.w #12 : bne .s6_cnt
    cpy.w #5 : bcc + : jmp .s6_pickup : +

    ldx.w #$0000
.s6_fnd:
    lda !ENT_ACT,x : beq .s6_sp
    inx : inx : cpx.w #12 : bne .s6_fnd
    jmp .s6_pickup

.s6_sp:
    phx : jsr NextRng : sta !G_SCR0 : plx ; r
    lda !CFG_ENEMY
    cmp.w #1 : beq .s6_alien
    cmp.w #2 : bne + : jmp .s6_meteor : +
    ; 3: DRONES
    lda !CFG_MOVE : bne .s6_dr_top
    lda.w #$E800 : sta !ENT_X,x
    lda !G_SCR0 : jsr RandY128 : xba : and.w #$FF00 : sta !ENT_Y,x
    bra .s6_dr_v
.s6_dr_top:
    lda !G_SCR0 : jsr RandX192 : xba : and.w #$FF00 : sta !ENT_X,x
    lda.w #$1A00 : sta !ENT_Y,x
.s6_dr_v:
    stz !ENT_VX,x : stz !ENT_VY,x
    brl .s6_fin

.s6_alien:
    lda !CFG_MOVE : bne .s6_al_top
    lda.w #$E800 : sta !ENT_X,x
    lda !G_SCR0 : jsr RandY128 : xba : and.w #$FF00 : sta !ENT_Y,x
    ldy !G_TW_OFF : lda.w #$0000 : sec : sbc PipeSpdTbl,y : sta !ENT_VX,x
    stz !ENT_VY,x
    brl .s6_fin
.s6_al_top:
    lda !G_SCR0 : jsr RandX192 : xba : and.w #$FF00 : sta !ENT_X,x
    lda.w #$1A00 : sta !ENT_Y,x
    stz !ENT_VX,x
    lda !CFG_TWIST : cmp.w #2 : bcs + : lda.w #$0120 : bra ++ : + : lda.w #$0180 : ++
    sta !ENT_VY,x
    brl .s6_fin

.s6_meteor:
    lda !G_SCR0 : xba : and.w #$0003 ; side 0..3
    beq .s6_m0
    cmp.w #1 : beq .s6_m1
    cmp.w #2 : beq .s6_m2
    ; side 3: (230, rand_y)
    lda.w #$E600 : sta !ENT_X,x
    lda !G_SCR0 : jsr RandY128 : xba : and.w #$FF00 : sta !ENT_Y,x
    bra .s6_mv
.s6_m0:
    lda !G_SCR0 : jsr RandX192 : xba : and.w #$FF00 : sta !ENT_X,x
    lda.w #$1A00 : sta !ENT_Y,x : bra .s6_mv
.s6_m1:
    lda !G_SCR0 : jsr RandX192 : xba : and.w #$FF00 : sta !ENT_X,x
    lda.w #$BE00 : sta !ENT_Y,x : bra .s6_mv
.s6_m2:
    lda.w #$0A00 : sta !ENT_X,x
    lda !G_SCR0 : jsr RandY128 : xba : and.w #$FF00 : sta !ENT_Y,x
.s6_mv:
    lda !CFG_TWIST : cmp.w #2 : bcs + : lda.w #$0130 : bra ++ : + : lda.w #$01A0 : ++
    sta !G_SCR1                      ; ms
    lda !G_SCR0 : bit.w #$0400 : beq +
    lda.w #$0000 : sec : sbc !G_SCR1 : bra ++
+   lda !G_SCR1
++  sta !ENT_VX,x
    lda !G_SCR0 : bit.w #$0800 : beq +
    lda.w #$0000 : sec : sbc !G_SCR1 : bra ++
+   lda !G_SCR1
++  sta !ENT_VY,x

.s6_fin:
    lda.w #$0001 : sta !ENT_ACT,x
    stz !ENT_AGE,x
    lda !G_SCR0 : xba : and.w #$001F : clc : adc.w #36 : sta !ENT_FIRECD,x

.s6_pickup:
    lda !CFG_PICKUP : cmp.w #1 : bne .step7_upd
    dec !G_PICKUP_TMR : bne .step7_upd
    lda.w #76 : sta !G_PICKUP_TMR
    ldx.w #$0000
.s6_pkf:
    lda !PK_ACT,x : beq .s6_pksp
    inx : inx : cpx.w #4 : bne .s6_pkf
    bra .step7_upd
.s6_pksp:
    phx : jsr NextRng : sta !G_SCR0 : plx
    lda !CFG_MOVE : bne .s6_pk_top
    lda.w #$E800 : sta !PK_X,x
    lda !G_SCR0 : jsr RandY128 : xba : and.w #$FF00 : sta !PK_Y,x
    ldy !G_TW_OFF : lda.w #$0000 : sec : sbc PipeSpdTbl,y : sta !PK_VX,x
    stz !PK_VY,x
    bra .s6_pk_on
.s6_pk_top:
    lda !G_SCR0 : jsr RandX192 : xba : and.w #$FF00 : sta !PK_X,x
    lda.w #$1A00 : sta !PK_Y,x
    stz !PK_VX,x
    lda.w #$0100 : sta !PK_VY,x
.s6_pk_on:
    lda.w #$0001 : sta !PK_ACT,x

; ---- 7. Update Bullets, Pickups & Enemies ----
.step7_upd:
    ; pbul[0..5]
    ldx.w #$0000
.s7_pb:
    lda !PBUL_ACT,x : beq .s7_pbnx
    lda !PBUL_X,x : clc : adc !PBUL_VX,x : sta !PBUL_X,x
    lda !PBUL_Y,x : clc : adc !PBUL_VY,x : sta !PBUL_Y,x
    lda !PBUL_X,x : xba : and.w #$00FF
    cmp.w #6 : bcc .s7_pbkill : cmp.w #243 : bcs .s7_pbkill
    lda !PBUL_Y,x : xba : and.w #$00FF
    cmp.w #20 : bcc .s7_pbkill : cmp.w #205 : bcc .s7_pbnx
.s7_pbkill:
    stz !PBUL_ACT,x
.s7_pbnx:
    inx : inx : cpx.w #12 : bne .s7_pb

    ; ebul[0..7]
    ldx.w #$0000
.s7_eb:
    lda !EBUL_ACT,x : beq .s7_ebnx
    lda !EBUL_X,x : clc : adc !EBUL_VX,x : sta !EBUL_X,x
    lda !EBUL_Y,x : clc : adc !EBUL_VY,x : sta !EBUL_Y,x
    lda !EBUL_X,x : xba : and.w #$00FF
    cmp.w #6 : bcc .s7_ebkill : cmp.w #243 : bcs .s7_ebkill
    lda !EBUL_Y,x : xba : and.w #$00FF
    cmp.w #20 : bcc .s7_ebkill : cmp.w #205 : bcc .s7_ebnx
.s7_ebkill:
    stz !EBUL_ACT,x
.s7_ebnx:
    inx : inx : cpx.w #16 : bne .s7_eb

    ; pickups[0..1] if DRIFT
    lda !CFG_PICKUP : cmp.w #1 : bne .s7_ents
    ldx.w #$0000
.s7_pk:
    lda !PK_ACT,x : beq .s7_pknx
    lda !PK_X,x : clc : adc !PK_VX,x : sta !PK_X,x
    lda !PK_Y,x : clc : adc !PK_VY,x : sta !PK_Y,x
    lda !PK_X,x : xba : and.w #$00FF
    cmp.w #6 : bcc .s7_pkkill : cmp.w #243 : bcs .s7_pkkill
    lda !PK_Y,x : xba : and.w #$00FF
    cmp.w #20 : bcc .s7_pkkill : cmp.w #205 : bcc .s7_pknx
.s7_pkkill:
    stz !PK_ACT,x
.s7_pknx:
    inx : inx : cpx.w #4 : bne .s7_pk

.s7_ents:
    ; eff_efire -> !G_SCR3
    lda !CFG_EFIRE : bne .s7_efst
    lda !CFG_TWIST : cmp.w #3 : beq + : lda.w #$0000 : bra .s7_efst : + : lda.w #$0001
.s7_efst:
    sta !G_SCR3

    ldx.w #$0000
.s7_e_lp:
    lda !ENT_ACT,x : bne + : jmp .s7_enx : +
    inc !ENT_AGE,x
    lda !CFG_ENEMY
    cmp.w #1 : beq .s7_e_alien
    cmp.w #2 : bne + : jmp .s7_e_meteor : +
    jmp .s7_e_drone

.s7_e_alien:
    ; wave = SIN_LUT[(age << 2) & 0xFF] (signed int8 -> sign-ext 16-bit << 1)
    phx
    lda !ENT_AGE,x : asl a : asl a : and.w #$00FF : tax
    sep #$20 : lda !GMIX_SIN_LUT,x : rep #$20
    plx
    and.w #$00FF : cmp.w #$0080 : bcc + : ora.w #$FF00 : +
    asl a : sta !G_SCR0              ; wave << 1
    lda !CFG_MOVE : bne .s7_al_v
    lda !ENT_X,x : clc : adc !ENT_VX,x : sta !ENT_X,x
    lda !ENT_Y,x : clc : adc !G_SCR0
    cmp.w #!Y_MIN : bcs + : lda.w #!Y_MIN : +
    cmp.w #(!Y_MAX+1) : bcc + : lda.w #!Y_MAX : +
    sta !ENT_Y,x
    brl .s7_e_desp
.s7_al_v:
    lda !ENT_X,x : clc : adc !G_SCR0
    cmp.w #!X_MIN : bcs + : lda.w #!X_MIN : +
    cmp.w #(!X_MAX+1) : bcc + : lda.w #!X_MAX : +
    sta !ENT_X,x
    lda !ENT_Y,x : clc : adc !ENT_VY,x : sta !ENT_Y,x
    brl .s7_e_desp

.s7_e_meteor:
    lda !ENT_X,x : clc : adc !ENT_VX,x : sta !ENT_X,x
    lda !ENT_Y,x : clc : adc !ENT_VY,x : sta !ENT_Y,x
    lda !ENT_X,x : cmp.w #!X_MIN : bcc .s7_ml
    cmp.w #$F800 : bcs .s7_ml
    cmp.w #(!X_MAX+1) : bcc .s7_my
    lda.w #!X_MAX : sta !ENT_X,x
    lda !ENT_VX,x : bmi .s7_my : eor.w #$FFFF : inc a : sta !ENT_VX,x : bra .s7_my
.s7_ml:
    lda.w #!X_MIN : sta !ENT_X,x
    lda !ENT_VX,x : bpl .s7_my : eor.w #$FFFF : inc a : sta !ENT_VX,x
.s7_my:
    lda !ENT_Y,x : cmp.w #!Y_MIN : bcc .s7_mt
    cmp.w #$E800 : bcs .s7_mt
    cmp.w #(!Y_MAX+1) : bcc .s7_my_ok
    lda.w #!Y_MAX : sta !ENT_Y,x
    lda !ENT_VY,x : bmi .s7_my_ok : eor.w #$FFFF : inc a : sta !ENT_VY,x : bra .s7_my_ok
.s7_mt:
    lda.w #!Y_MIN : sta !ENT_Y,x
    lda !ENT_VY,x : bpl .s7_my_ok : eor.w #$FFFF : inc a : sta !ENT_VY,x
.s7_my_ok:
    jmp .s7_e_fire

.s7_e_drone:
    lda !CFG_TWIST : cmp.w #2 : bcs .s7_dr_fast
    lda.w #$00F0 : sta !G_OCT_CARD : sta !G_OCT_DEFVY
    lda.w #$00A8 : sta !G_OCT_DIAG : bra .s7_dr_go
.s7_dr_fast:
    lda.w #$0130 : sta !G_OCT_CARD : sta !G_OCT_DEFVY
    lda.w #$00D8 : sta !G_OCT_DIAG
.s7_dr_go:
    lda !G_PX : xba : and.w #$00FF : sta !G_SCR0
    lda !ENT_X,x : xba : and.w #$00FF : sta !G_SCR1
    lda !G_SCR0 : sec : sbc !G_SCR1 : sta !G_OCT_DX
    lda !G_PY : xba : and.w #$00FF : sta !G_SCR0
    lda !ENT_Y,x : xba : and.w #$00FF : sta !G_SCR1
    lda !G_SCR0 : sec : sbc !G_SCR1 : sta !G_OCT_DY
    phx : jsr OctantVel : plx
    lda !G_OCT_VX : sta !ENT_VX,x : clc : adc !ENT_X,x : sta !ENT_X,x
    lda !G_OCT_VY : sta !ENT_VY,x : clc : adc !ENT_Y,x : sta !ENT_Y,x

.s7_e_desp:
    ; Offscreen despawn for ALIENS / DRONES (not METEORS)
    lda !ENT_X,x : xba : and.w #$00FF
    cmp.w #6 : bcc .s7_ekill : cmp.w #241 : bcs .s7_ekill
    lda !ENT_Y,x : xba : and.w #$00FF
    cmp.w #18 : bcc .s7_ekill : cmp.w #201 : bcc .s7_e_fire
.s7_ekill:
    stz !ENT_ACT,x
    jmp .s7_enx

.s7_e_fire:
    lda !G_SCR3 : bne + : jmp .s7_enx : +
    lda !ENT_FIRECD,x : beq + : dec !ENT_FIRECD,x : +
    lda !ENT_FIRECD,x : beq + : jmp .s7_enx : +
    ldy !G_TW_OFF : lda EfireCdTbl,y : sta !ENT_FIRECD,x
    lda !ENT_X,x : clc : adc.w #$0400 : sta !G_PB_X
    lda !ENT_Y,x : clc : adc.w #$0400 : sta !G_PB_Y
    lda !G_SCR3 : cmp.w #1 : bne .s7_ef_aim
    lda !CFG_MOVE : bne .s7_ef_dn
    lda.w #$FDE0 : sta !G_PB_VX : stz !G_PB_VY : bra .s7_ef_go
.s7_ef_dn:
    stz !G_PB_VX : lda.w #$0220 : sta !G_PB_VY : bra .s7_ef_go
.s7_ef_aim:
    lda !G_PX : xba : and.w #$00FF : sta !G_SCR0
    lda !ENT_X,x : xba : and.w #$00FF : sta !G_SCR1
    lda !G_SCR0 : sec : sbc !G_SCR1 : sta !G_OCT_DX
    lda !G_PY : xba : and.w #$00FF : sta !G_SCR0
    lda !ENT_Y,x : xba : and.w #$00FF : sta !G_SCR1
    lda !G_SCR0 : sec : sbc !G_SCR1 : sta !G_OCT_DY
    lda.w #$0220 : sta !G_OCT_CARD : sta !G_OCT_DEFVY
    lda.w #$0180 : sta !G_OCT_DIAG
    phx : jsr OctantVel : plx
    lda !G_OCT_VX : sta !G_PB_VX
    lda !G_OCT_VY : sta !G_PB_VY
.s7_ef_go:
    phx : jsr SpawnEbul : plx

.s7_enx:
    inx : inx : cpx.w #12 : beq + : jmp .s7_e_lp : +

; ---- 8. Collisions (Exact Sequential Order 8a..8f) ----
; 8a. Player bullets vs bricks, ents, cars
.step8a:
    ldx.w #$0000
.s8a_pb:
    lda !PBUL_ACT,x : bne + : jmp .s8a_nx : +
    lda !PBUL_X,x : xba : and.w #$00FF : sta !G_SCR0 ; bx
    lda !PBUL_Y,x : xba : and.w #$00FF : sta !G_SCR1 ; by

    ; vs bricks
    lda !CFG_WORLD : bit.w #$0002 : beq .s8a_ents
    ldy.w #$0000
.s8a_bk:
    lda !BRICK_ACT,y : beq .s8a_bknx
    lda !G_SCR0 : sec : sbc BrickXTbl,y : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #12 : bcs .s8a_bknx
    lda !G_SCR1 : sec : sbc BrickYTbl,y : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #12 : bcs .s8a_bknx
    lda.w #$0000 : sta !BRICK_ACT,y
    stz !PBUL_ACT,x
    inc !G_SCORE
    phx : phy
    lda BrickXTbl,y : sta !G_SCR0 : lda BrickYTbl,y : sta !G_SCR1 : stz !G_SCR2
    jsr SpawnParticle
    lda.w #92 : jsr MarkRule
    ply : plx
    jmp .s8a_nx
.s8a_bknx:
    iny : iny : cpy.w #20 : bne .s8a_bk

.s8a_ents:
    ldy.w #$0000
.s8a_e:
    lda !ENT_ACT,y : beq .s8a_enx
    ; ex - 6 <= bx <= ex + 14 -> (bx + 6 - ex) <= 20 unsigned!
    lda !ENT_X,y : xba : and.w #$00FF : sta !G_SCR2
    lda !G_SCR0 : clc : adc.w #6 : sec : sbc !G_SCR2
    cmp.w #21 : bcs .s8a_enx
    lda !ENT_Y,y : xba : and.w #$00FF : sta !G_SCR3
    lda !G_SCR1 : clc : adc.w #6 : sec : sbc !G_SCR3
    cmp.w #21 : bcs .s8a_enx
    lda.w #$0000 : sta !ENT_ACT,y
    stz !PBUL_ACT,x
    inc !G_SCORE
    phx : phy
    lda !G_SCR2 : sta !G_SCR0 : lda !G_SCR3 : sta !G_SCR1 : lda.w #2 : sta !G_SCR2
    jsr SpawnParticle
    lda.w #90 : jsr MarkRule
    ply : plx
    jmp .s8a_nx
.s8a_enx:
    iny : iny : cpy.w #12 : bne .s8a_e

    ; vs cars
    lda !CFG_WORLD : bit.w #$0004 : beq .s8a_nx
    ldy.w #$0000
.s8a_c:
    lda !CAR_X,y : xba : and.w #$00FF : sta !G_SCR2
    lda !G_SCR0 : clc : adc.w #6 : sec : sbc !G_SCR2
    cmp.w #21 : bcs .s8a_cnx
    lda !G_SCR1 : clc : adc.w #6 : sec : sbc CarLaneYTbl,y
    cmp.w #21 : bcs .s8a_cnx
    lda !CAR_VX,y : bmi + : lda.w #$0800 : bra ++ : + : lda.w #$F000 : ++
    sta !CAR_X,y
    stz !PBUL_ACT,x
    inc !G_SCORE
    phx : phy
    lda !G_SCR2 : sta !G_SCR0 : lda CarLaneYTbl,y : sta !G_SCR1 : stz !G_SCR2
    jsr SpawnParticle
    lda.w #90 : jsr MarkRule
    ply : plx
    bra .s8a_nx
.s8a_cnx:
    iny : iny : cpy.w #12 : bne .s8a_c

.s8a_nx:
    inx : inx : cpx.w #12 : beq + : jmp .s8a_pb : +

; 8b. Balls vs bricks, ents, cars
.step8b:
    lda !CFG_TOOLS : bit.w #$0004 : bne + : jmp .step8c : +
    ldx.w #$0000
.s8b_bl:
    lda !BALL_ACT,x : bne + : jmp .s8b_nx : +
    lda !BALL_X,x : xba : and.w #$00FF : sta !G_SCR0
    lda !BALL_Y,x : xba : and.w #$00FF : sta !G_SCR1

    ; vs bricks
    lda !CFG_WORLD : bit.w #$0002 : beq .s8b_ents
    ldy.w #$0000
.s8b_bk:
    lda !BRICK_ACT,y : beq .s8b_bknx
    lda !G_SCR0 : sec : sbc BrickXTbl,y : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #14 : bcs .s8b_bknx
    lda !G_SCR1 : sec : sbc BrickYTbl,y : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #14 : bcs .s8b_bknx
    lda.w #$0000 : sta !BRICK_ACT,y
    lda.w #$0000 : sec : sbc !BALL_VY,x : sta !BALL_VY,x
    inc !G_SCORE
    phx : phy
    lda BrickXTbl,y : sta !G_SCR0 : lda BrickYTbl,y : sta !G_SCR1 : stz !G_SCR2
    jsr SpawnParticle
    lda.w #92 : jsr MarkRule
    ply : plx
    bra .s8b_ents
.s8b_bknx:
    iny : iny : cpy.w #20 : bne .s8b_bk

.s8b_ents:
    lda !BALL_X,x : xba : and.w #$00FF : sta !G_SCR0
    lda !BALL_Y,x : xba : and.w #$00FF : sta !G_SCR1
    ldy.w #$0000
.s8b_e:
    lda !ENT_ACT,y : beq .s8b_enx
    lda !ENT_X,y : xba : and.w #$00FF : sec : sbc !G_SCR0 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #14 : bcs .s8b_enx
    lda !ENT_Y,y : xba : and.w #$00FF : sec : sbc !G_SCR1 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #14 : bcs .s8b_enx
    lda.w #$0000 : sta !ENT_ACT,y
    lda.w #$0000 : sec : sbc !BALL_VY,x : sta !BALL_VY,x
    inc !G_SCORE
    phx : phy : lda.w #90 : jsr MarkRule : ply : plx
    bra .s8b_cars
.s8b_enx:
    iny : iny : cpy.w #12 : bne .s8b_e

.s8b_cars:
    lda !CFG_WORLD : bit.w #$0004 : beq .s8b_nx
    lda !BALL_X,x : xba : and.w #$00FF : sta !G_SCR0
    lda !BALL_Y,x : xba : and.w #$00FF : sta !G_SCR1
    ldy.w #$0000
.s8b_c:
    lda !CAR_X,y : xba : and.w #$00FF : sec : sbc !G_SCR0 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #14 : bcs .s8b_cnx
    lda CarLaneYTbl,y : sec : sbc !G_SCR1 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #14 : bcs .s8b_cnx
    lda !CAR_VX,y : bmi + : lda.w #$0800 : bra ++ : + : lda.w #$F000 : ++
    sta !CAR_X,y
    lda.w #$0000 : sec : sbc !BALL_VY,x : sta !BALL_VY,x
    inc !G_SCORE
    phx : phy : lda.w #90 : jsr MarkRule : ply : plx
    bra .s8b_nx
.s8b_cnx:
    iny : iny : cpy.w #12 : bne .s8b_c

.s8b_nx:
    inx : inx : cpx.w #4 : beq + : jmp .s8b_bl : +

; 8c. Neon Trail (k = 1..trail_len-1) vs ents & bricks
.step8c:
    lda !CFG_TOOLS : bit.w #$0008 : bne + : jmp .step8d : +
    lda !G_TRAIL_LEN : cmp.w #2 : bcs + : jmp .step8d : +
    asl a : sta !G_SCR4              ; limit byte offset
    ldx.w #2                         ; k = 1
.s8c_lp:
    lda !TRAIL_X,x : xba : and.w #$00FF : sta !G_SCR0
    lda !TRAIL_Y,x : xba : and.w #$00FF : sta !G_SCR1
    ldy.w #$0000
.s8c_e:
    lda !ENT_ACT,y : beq .s8c_enx
    lda !ENT_X,y : xba : and.w #$00FF : sec : sbc !G_SCR0 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #12 : bcs .s8c_enx
    lda !ENT_Y,y : xba : and.w #$00FF : sec : sbc !G_SCR1 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #12 : bcs .s8c_enx
    lda.w #$0000 : sta !ENT_ACT,y
    inc !G_SCORE
    phx : phy : lda.w #90 : jsr MarkRule : ply : plx
.s8c_enx:
    iny : iny : cpy.w #12 : bne .s8c_e

    lda !CFG_WORLD : bit.w #$0002 : beq .s8c_nx
    ldy.w #$0000
.s8c_bk:
    lda !BRICK_ACT,y : beq .s8c_bknx
    lda BrickXTbl,y : sec : sbc !G_SCR0 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #12 : bcs .s8c_bknx
    lda BrickYTbl,y : sec : sbc !G_SCR1 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #12 : bcs .s8c_bknx
    lda.w #$0000 : sta !BRICK_ACT,y
    inc !G_SCORE
    phx : phy : lda.w #92 : jsr MarkRule : ply : plx
.s8c_bknx:
    iny : iny : cpy.w #20 : bne .s8c_bk
.s8c_nx:
    inx : inx : cpx !G_SCR4 : beq + : jmp .s8c_lp : +

; 8d. Brick Wave Clear Respawn
.step8d:
    lda !CFG_WORLD : bit.w #$0002 : beq .step8e
    ldx.w #$0000
    lda.w #$0000
.s8d_chk:
    ora !BRICK_ACT,x : inx : inx : cpx.w #20 : bne .s8d_chk
    cmp.w #$0000 : bne .step8e
    ldx.w #$0000 : lda.w #$0001
.s8d_rst:
    sta !BRICK_ACT,x : inx : inx : cpx.w #20 : bne .s8d_rst
    lda !G_SCORE : clc : adc.w #3 : sta !G_SCORE
    lda.w #92 : jsr MarkRule

; 8e. Hero vs Pickups
.step8e:
    lda !G_PX : xba : and.w #$00FF : sta !G_SCR0 ; px
    lda !G_PY : xba : and.w #$00FF : sta !G_SCR1 ; py
    ldx.w #$0000
.s8e_pk:
    lda !PK_ACT,x : bne + : jmp .s8e_nx : +
    lda !PK_X,x : xba : and.w #$00FF : sec : sbc !G_SCR0 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #14 : bcc + : jmp .s8e_nx : +
    lda !PK_Y,x : xba : and.w #$00FF : sec : sbc !G_SCR1 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #14 : bcc + : jmp .s8e_nx : +

    inc !G_SCORE
    phx
    lda !PK_X,x : xba : and.w #$00FF : sta !G_SCR0
    lda !PK_Y,x : xba : and.w #$00FF : sta !G_SCR1
    lda.w #1 : sta !G_SCR2
    jsr SpawnParticle
    lda.w #93 : jsr MarkRule
    plx
    ; Restore px, py
    lda !G_PX : xba : and.w #$00FF : sta !G_SCR0
    lda !G_PY : xba : and.w #$00FF : sta !G_SCR1

    lda !CFG_TOOLS : bit.w #$0008 : beq .s8e_resp
    lda !G_TRAIL_LEN : cmp.w #8 : bcs .s8e_resp
    inc !G_TRAIL_LEN
.s8e_resp:
    lda !CFG_PICKUP : cmp.w #2 : bne .s8e_off
    phx
    jsr NextRng : jsr RandX192 : xba : and.w #$FF00 : sta !G_SCR2
    jsr NextRng : jsr RandY128 : xba : and.w #$FF00 : sta !G_SCR3
    plx
    lda !G_SCR2 : sta !PK_X,x
    lda !G_SCR3 : sta !PK_Y,x
    bra .s8e_nx
.s8e_off:
    stz !PK_ACT,x
.s8e_nx:
    inx : inx : cpx.w #4 : beq + : jmp .s8e_pk : +

; 8f. Hero vs Hazards (pipes, cars, ents, ebuls)
.step8f:
    lda !G_PX : xba : and.w #$00FF : sta !G_SCR0 ; px
    lda !G_PY : xba : and.w #$00FF : sta !G_SCR1 ; py

    ; vs pipes
    lda !CFG_WORLD : bit.w #$0001 : beq .s8f_cars
    ldy !G_TW_OFF : lda PipeGapHalfTbl,y : sta !G_SCR2 ; half_g
    ldx.w #$0000
.s8f_p:
    lda !PIPE_X,x : xba : and.w #$00FF : sec : sbc !G_SCR0 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #13 : bcs .s8f_pnx
    ; py < pipe.gap_y - half_g + 4
    lda !PIPE_GAPY,x : sec : sbc !G_SCR2 : clc : adc.w #4 : sta !G_SCR3
    lda !G_SCR1 : cmp !G_SCR3 : bcc .s8f_phit
    ; py + 14 > pipe.gap_y + half_g - 4
    lda !PIPE_GAPY,x : clc : adc !G_SCR2 : sec : sbc.w #4 : sta !G_SCR3
    lda !G_SCR1 : clc : adc.w #14
    cmp !G_SCR3 : beq .s8f_pnx : bcc .s8f_pnx
.s8f_phit:
    jsr HurtHero
.s8f_pnx:
    inx : inx : cpx.w #4 : bne .s8f_p

.s8f_cars:
    lda !CFG_WORLD : bit.w #$0004 : beq .s8f_ents
    ldx.w #$0000
.s8f_c:
    lda !CAR_X,x : xba : and.w #$00FF : sec : sbc !G_SCR0 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #13 : bcs .s8f_cnx
    lda CarLaneYTbl,x : sec : sbc !G_SCR1 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #12 : bcs .s8f_cnx
    lda !G_SHLD_TMR : beq .s8f_churt
    lda !CAR_VX,x : bmi + : lda.w #$0800 : bra ++ : + : lda.w #$F000 : ++
    sta !CAR_X,x
    inc !G_SCORE
    phx : lda.w #90 : jsr MarkRule : plx
    bra .s8f_cnx
.s8f_churt:
    jsr HurtHero
.s8f_cnx:
    inx : inx : cpx.w #12 : bne .s8f_c

.s8f_ents:
    ldx.w #$0000
.s8f_e:
    lda !ENT_ACT,x : beq .s8f_enx
    lda !ENT_X,x : xba : and.w #$00FF : sec : sbc !G_SCR0 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #13 : bcs .s8f_enx
    lda !ENT_Y,x : xba : and.w #$00FF : sec : sbc !G_SCR1 : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #13 : bcs .s8f_enx
    lda !G_SHLD_TMR : beq .s8f_ehurt
    stz !ENT_ACT,x
    inc !G_SCORE
    phx : lda.w #90 : jsr MarkRule : plx
    bra .s8f_enx
.s8f_ehurt:
    lda !G_INVULN : bne .s8f_enx
    jsr HurtHero
    stz !ENT_ACT,x
.s8f_enx:
    inx : inx : cpx.w #12 : bne .s8f_e

    ; vs enemy bullets
    ldx.w #$0000
.s8f_eb:
    lda !EBUL_ACT,x : beq .s8f_ebnx
    ; px - 5 <= bx <= px + 13 -> (bx + 5 - px) <= 18
    lda !EBUL_X,x : xba : and.w #$00FF : clc : adc.w #5 : sec : sbc !G_SCR0
    cmp.w #19 : bcs .s8f_ebnx
    lda !EBUL_Y,x : xba : and.w #$00FF : clc : adc.w #5 : sec : sbc !G_SCR1
    cmp.w #19 : bcs .s8f_ebnx
    stz !EBUL_ACT,x
    jsr HurtHero
.s8f_ebnx:
    inx : inx : cpx.w #16 : bne .s8f_eb

; ---- 9. Win / Lose Check ----
    lda !G_HP : bne .s9_win
    lda.w #$0002 : sta !G_STATUS
    bra .gt_particles
.s9_win:
    lda !G_SCORE : cmp !CFG_GOAL : bcc .gt_particles
    lda.w #$0001 : sta !G_STATUS

.gt_particles:
    ldx.w #$0000
.gt_pt_lp:
    lda !PART_TTL,x : beq + : dec !PART_TTL,x : +
    inx : inx : cpx.w #32 : bne .gt_pt_lp

    jsr BuildStateSnap
    rts

; ============================================================================
; BuildStateSnap: Writes exact 342-byte ref_mixer.MixerSim.state_bytes()
; into WRAM !SNAP_BUF ($1800..$1955) for bit-exact CRC-16 verification!
; ============================================================================
BuildStateSnap:
    rep #$30
    ; 26-byte header: <HHHBBHHhhBBBBBBBBBB
    lda !G_FRAME : sta !SNAP_BUF+0
    lda !G_RNG   : sta !SNAP_BUF+2
    lda !G_SCORE : sta !SNAP_BUF+4
    sep #$20
    lda !G_HP         : sta !SNAP_BUF+6
    lda !G_STATUS     : sta !SNAP_BUF+7
    rep #$20
    lda !G_PX    : sta !SNAP_BUF+8
    lda !G_PY    : sta !SNAP_BUF+10
    lda !G_PVX   : sta !SNAP_BUF+12
    lda !G_PVY   : sta !SNAP_BUF+14
    sep #$20
    lda !G_INVULN     : sta !SNAP_BUF+16
    lda !G_SHOT_CD    : sta !SNAP_BUF+17
    lda !G_SHLD_TMR   : sta !SNAP_BUF+18
    lda !G_SHLD_CD    : sta !SNAP_BUF+19
    lda !G_HOP_CD     : sta !SNAP_BUF+20
    lda !G_FROG_X     : sta !SNAP_BUF+21
    lda !G_LAST_RULE  : sta !SNAP_BUF+22
    lda !G_RULE_FLASH : sta !SNAP_BUF+23
    lda !G_TRAIL_LEN  : sta !SNAP_BUF+24
    lda !G_TRAIL_CD   : sta !SNAP_BUF+25
    rep #$20

    ldy.w #26                        ; Y = running write offset in !SNAP_BUF

    ; pipes[2]: <HBBB (5 B each = 10 B)
    ldx.w #$0000
.bs_p:
    lda !PIPE_X,x : sta !SNAP_BUF,y : iny : iny
    sep #$20
    lda !PIPE_GAPY,x   : sta !SNAP_BUF,y : iny
    lda !PIPE_SCORED,x : sta !SNAP_BUF,y : iny
    lda !PIPE_ACTIVE,x : sta !SNAP_BUF,y : iny
    rep #$20
    inx : inx : cpx.w #4 : bne .bs_p

    ; bricks[10]: 10 B
    ldx.w #$0000
    sep #$20
.bs_bk:
    lda !BRICK_ACT,x : sta !SNAP_BUF,y : iny
    inx : inx : cpx.w #20 : bne .bs_bk
    rep #$20

    ; cars[6]: <HhB (5 B each = 30 B)
    ldx.w #$0000
.bs_c:
    lda !CAR_X,x  : sta !SNAP_BUF,y : iny : iny
    lda !CAR_VX,x : sta !SNAP_BUF,y : iny : iny
    sep #$20
    lda !CAR_ACT,x : sta !SNAP_BUF,y : iny
    rep #$20
    inx : inx : cpx.w #12 : bne .bs_c

    ; balls[2]: <HHhhB (9 B each = 18 B)
    ldx.w #$0000
.bs_bl:
    lda !BALL_X,x  : sta !SNAP_BUF,y : iny : iny
    lda !BALL_Y,x  : sta !SNAP_BUF,y : iny : iny
    lda !BALL_VX,x : sta !SNAP_BUF,y : iny : iny
    lda !BALL_VY,x : sta !SNAP_BUF,y : iny : iny
    sep #$20
    lda !BALL_ACT,x : sta !SNAP_BUF,y : iny
    rep #$20
    inx : inx : cpx.w #4 : bne .bs_bl

    ; trail[8]: <HH (4 B each = 32 B)
    ldx.w #$0000
.bs_tr:
    lda !TRAIL_X,x : sta !SNAP_BUF,y : iny : iny
    lda !TRAIL_Y,x : sta !SNAP_BUF,y : iny : iny
    inx : inx : cpx.w #16 : bne .bs_tr

    ; ents[6]: <HHhhHBB (12 B each = 72 B)
    ldx.w #$0000
.bs_e:
    lda !ENT_X,x   : sta !SNAP_BUF,y : iny : iny
    lda !ENT_Y,x   : sta !SNAP_BUF,y : iny : iny
    lda !ENT_VX,x  : sta !SNAP_BUF,y : iny : iny
    lda !ENT_VY,x  : sta !SNAP_BUF,y : iny : iny
    lda !ENT_AGE,x : sta !SNAP_BUF,y : iny : iny
    sep #$20
    lda !ENT_FIRECD,x : sta !SNAP_BUF,y : iny
    lda !ENT_ACT,x    : sta !SNAP_BUF,y : iny
    rep #$20
    inx : inx : cpx.w #12 : bne .bs_e

    ; pickups[2]: <HHhhB (9 B each = 18 B)
    ldx.w #$0000
.bs_pk:
    lda !PK_X,x  : sta !SNAP_BUF,y : iny : iny
    lda !PK_Y,x  : sta !SNAP_BUF,y : iny : iny
    lda !PK_VX,x : sta !SNAP_BUF,y : iny : iny
    lda !PK_VY,x : sta !SNAP_BUF,y : iny : iny
    sep #$20
    lda !PK_ACT,x : sta !SNAP_BUF,y : iny
    rep #$20
    inx : inx : cpx.w #4 : bne .bs_pk

    ; pbuls[6]: <HHhhB (9 B each = 54 B)
    ldx.w #$0000
.bs_pb:
    lda !PBUL_X,x  : sta !SNAP_BUF,y : iny : iny
    lda !PBUL_Y,x  : sta !SNAP_BUF,y : iny : iny
    lda !PBUL_VX,x : sta !SNAP_BUF,y : iny : iny
    lda !PBUL_VY,x : sta !SNAP_BUF,y : iny : iny
    sep #$20
    lda !PBUL_ACT,x : sta !SNAP_BUF,y : iny
    rep #$20
    inx : inx : cpx.w #12 : bne .bs_pb

    ; ebuls[8]: <HHhhB (9 B each = 72 B)
    ldx.w #$0000
.bs_eb:
    lda !EBUL_X,x  : sta !SNAP_BUF,y : iny : iny
    lda !EBUL_Y,x  : sta !SNAP_BUF,y : iny : iny
    lda !EBUL_VX,x : sta !SNAP_BUF,y : iny : iny
    lda !EBUL_VY,x : sta !SNAP_BUF,y : iny : iny
    sep #$20
    lda !EBUL_ACT,x : sta !SNAP_BUF,y : iny
    rep #$20
    inx : inx : cpx.w #16 : bne .bs_eb
    rts
