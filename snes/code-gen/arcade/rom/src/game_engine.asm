; ============================================================================
; 65C816 Engine B: Bit-Exact Bytecode Compiler & 60 FPS Micro-Game Runtime
; ============================================================================
; Implements snes-ai-arcade/ml/SPEC.md Sections 3 & 4 BIT-FOR-BIT on the
; 3.58 MHz Ricoh 5A22 (65C816) with zero division and zero multiplication!
; ============================================================================

; ---- Compiled GameConfig in WRAM ($7E:1000..$7E:103F) ----
!CFG_BG         = $1000  ; 0..5
!CFG_PAL        = $1002  ; 0..5
!CFG_GRAV       = $1004  ; 0..3
!CFG_BOUNDS     = $1006  ; 0..1
!CFG_CTRL       = $1008  ; 0..3
!CFG_SPD        = $100A  ; 0..2
!CFG_ACT        = $100C  ; 0..5
!CFG_PLAYER_SPR = $100E  ; 0..3
!CFG_GOAL       = $1010  ; 0..3
!CFG_HP_MAX     = $1012  ; 1, 3, 5

; EntityClassConfig[0] at $1020..$1030, EntityClassConfig[1] at $1030..$1040 (stride 16 B)
; Indexed by class offset Y = 0 (ENT_A) or 16 (ENT_B)
!EC_ENABLED     = $1020
!EC_SPR         = $1022
!EC_SPAWN       = $1024
!EC_RATE        = $1026
!EC_AI          = $1028
!EC_FIRE        = $102A
!EC_ON_SHOT     = $102C
!EC_ON_TOUCH    = $102E
!EC_ON_MISS     = $1030
; Class 1 mirrors at +$12 stride (18 bytes): $1020..$1031 (cls 0), $1032..$1043 (cls 1)
!EC_STRIDE      = 18

; ---- Live Game State in WRAM ($7E:1100..$7E:17FF) ----
!G_FRAME        = $1100  ; uint16
!G_SCORE        = $1102  ; uint16
!G_PX           = $1104  ; uint16 Q8.8
!G_PY           = $1106  ; uint16 Q8.8
!G_RNG          = $1108  ; uint16 Galois LFSR
!G_HP           = $110A  ; uint16 (0..5)
!G_STATUS       = $110C  ; uint16 (0=PLAY, 1=WIN, 2=LOSE)
!G_INVULN       = $110E  ; uint16
!G_ACT_CD       = $1110  ; uint16
!G_DASH_TMR     = $1112  ; uint16
!G_SHLD_TMR     = $1114  ; uint16
!G_PANG         = $1116  ; uint16 (0..255)
!G_ONGROUND     = $1118  ; uint16 (0..1)
!G_PVY          = $111A  ; int16 Q8.8
!G_SPAWN_T0     = $111C  ; uint16
!G_SPAWN_T1     = $111E  ; uint16
!G_PREV_PAD     = $1120  ; uint16
!G_LAST_RULE    = $1122  ; uint16 (0..79 or $00FF)
!G_RULE_FLASH   = $1124  ; uint16
!G_PAD          = $1126  ; uint16 current pad
!G_PRESSED      = $1128  ; uint16 new edges
!G_HAS_STATIC   = $112A  ; uint16 helper flag
!G_CLS_OFF      = $112C  ; uint16 0 or 18
!G_CLS_ID       = $112E  ; uint16 0 or 1
!G_SCR0         = $1130
!G_SCR1         = $1132
!G_SCR2         = $1134
!G_SCR3         = $1136
!G_SCR4         = $1138
!G_SCR5         = $113A
!G_SCR6         = $113C
!G_SCR7         = $113E
!G_OCT_DX       = $1140
!G_OCT_DY       = $1142
!G_OCT_CARD     = $1144
!G_OCT_DIAG     = $1146
!G_OCT_DEFVY    = $1148
!G_OCT_VX       = $114A
!G_OCT_VY       = $114C
!G_PB_X         = $114E
!G_PB_Y         = $1150
!G_PB_VX        = $1152
!G_PB_VY        = $1154

; Triggered rule history (80 bytes: 1 if opcode op fired in current run!)
!G_RULE_SEEN    = $1160  ; 80 bytes ($1160..$11AF)

; Entities SoA (16 slots x 2 bytes = 32 bytes per field, indexed by slot*2)
!ENT_ACTIVE     = $1200  ; 16 x uint16
!ENT_CLS        = $1220  ; 16 x uint16 (0 or 1)
!ENT_X          = $1240  ; 16 x uint16 Q8.8
!ENT_Y          = $1260  ; 16 x uint16 Q8.8
!ENT_VX         = $1280  ; 16 x int16 Q8.8
!ENT_VY         = $12A0  ; 16 x int16 Q8.8
!ENT_AGE        = $12C0  ; 16 x uint16
!ENT_FIRECD     = $12E0  ; 16 x uint16

; Player Bullets SoA (8 slots x 2 bytes = 16 bytes per field)
!PBUL_ACTIVE    = $1300
!PBUL_X         = $1310
!PBUL_Y         = $1320
!PBUL_VX        = $1330
!PBUL_VY        = $1340

; Enemy Bullets SoA (12 slots x 2 bytes = 24 bytes per field)
!EBUL_ACTIVE    = $1360
!EBUL_X         = $1378
!EBUL_Y         = $1390
!EBUL_VX        = $13A8
!EBUL_VY        = $13C0

; Canonical 412-byte packed state snapshot (exact match to ref_arcade.py snapshot_bytes!)
!SNAP_BUF       = $1800  ; $1800..$199B (412 bytes)

; Cosmetic VFX Particle System (16 slots, NEVER touches game_rng or sim state!)
!PART_TTL       = $1A00  ; 16 x uint16 (0 = inactive)
!PART_X         = $1A20  ; 16 x uint16 pixel X
!PART_Y         = $1A40  ; 16 x uint16 pixel Y
!PART_VX        = $1A60  ; 16 x int16 pixel/frame
!PART_VY        = $1A80  ; 16 x int16 pixel/frame
!PART_KIND      = $1AA0  ; 16 x uint16 (0=exp, 1=spark, 2=big_exp)

; Playfield Q8.8 constants (SPEC.md Section 2)
!X_MIN          = $0800
!X_MAX          = $E800
!Y_MIN          = $1800
!Y_MAX          = $C000

; Joypad bitmasks
!BTN_R          = $0010
!BTN_L          = $0020
!BTN_X          = $0040
!BTN_A          = $0080
!BTN_RIGHT      = $0100
!BTN_LEFT       = $0200
!BTN_DOWN       = $0400
!BTN_UP         = $0800
!BTN_START      = $1000
!BTN_SELECT     = $2000
!BTN_Y          = $4000
!BTN_B          = $8000

; SIN_LUT in Bank $41 ($0400) -> 65C816 direct LoROM address $02:8400!
!SIN_LUT_ROM    = $028400

; ============================================================================
; Tables
; ============================================================================
PlayerSpdTbl:
    dw $0180, $0240, $0320
GravAccTbl:
    dw $0000, $0028, $0048, $0070
JumpVelTbl:
    dw $FAE0, $FBE0, $FAE0, $F9C0   ; -0x0520, -0x0420, -0x0520, -0x0640
RateIntTbl:
    dw 68, 44, 28
HpMaxTbl:
    dw 1, 3, 5
; ((genre_id + 1) * 0x5A3D) ^ 0xA55A
GenreRngXorTbl:
    dw $FF67, $1120, $ABED, $CDAE, $666B, $B834

; ============================================================================
; CompileGame: Compile $70:0100.. (prog_len bytes) into WRAM GameConfig
; ============================================================================
CompileGame:
    rep #$30
    ; Defaults (SPEC.md §3.3)
    stz !CFG_BG
    stz !CFG_PAL
    stz !CFG_GRAV
    stz !CFG_BOUNDS
    stz !CFG_CTRL
    lda.w #$0001 : sta !CFG_SPD
    stz !CFG_ACT
    stz !CFG_PLAYER_SPR
    stz !CFG_GOAL
    lda.w #$0003 : sta !CFG_HP_MAX

    ; ent[0] defaults
    stz !EC_ENABLED
    stz !EC_SPR
    stz !EC_SPAWN
    lda.w #$0001 : sta !EC_RATE
    stz !EC_AI
    stz !EC_FIRE
    stz !EC_ON_SHOT
    lda.w #$0002 : sta !EC_ON_TOUCH
    stz !EC_ON_MISS

    ; ent[1] defaults (offset +18)
    ldy.w #!EC_STRIDE
    lda.w #$0000 : sta !EC_ENABLED,y
    lda.w #$0004 : sta !EC_SPR,y
    lda.w #$0000 : sta !EC_SPAWN,y
    sta !EC_RATE,y
    sta !EC_AI,y
    sta !EC_FIRE,y
    sta !EC_ON_SHOT,y
    lda.w #$0001 : sta !EC_ON_TOUCH,y
    lda.w #$0000 : sta !EC_ON_MISS,y

    ldy.w #$0000               ; Y = cur_cls offset (0 or 18)
    ldx.w #$0000               ; X = bytecode index 0..TEL_PROGLEN-1
.cg_lp:
    cpx !TEL_PROGLEN
    bcc .cg_has
    jmp .cg_done
.cg_has:
    lda $700100,x
    and.w #$00FF
    cmp.w #78                  ; HALT?
    bne .cg_not_halt
    jmp .cg_done
.cg_not_halt:
    ; 0..5: BG
    cmp.w #6 : bcs .cg_6
    sta !CFG_BG : jmp .cg_next
.cg_6:
    ; 6..11: PAL
    cmp.w #12 : bcs .cg_12
    sec : sbc.w #6 : sta !CFG_PAL : jmp .cg_next
.cg_12:
    ; 12..15: GRAV
    cmp.w #16 : bcs .cg_16
    sec : sbc.w #12 : sta !CFG_GRAV : jmp .cg_next
.cg_16:
    ; 16..17: BOUNDS
    cmp.w #18 : bcs .cg_18
    sec : sbc.w #16 : sta !CFG_BOUNDS : jmp .cg_next
.cg_18:
    ; 18..21: CTRL
    cmp.w #22 : bcs .cg_22
    sec : sbc.w #18 : sta !CFG_CTRL : jmp .cg_next
.cg_22:
    ; 22..24: SPD
    cmp.w #25 : bcs .cg_25
    sec : sbc.w #22 : sta !CFG_SPD : jmp .cg_next
.cg_25:
    ; 25..30: ACT
    cmp.w #31 : bcs .cg_31
    sec : sbc.w #25 : sta !CFG_ACT : jmp .cg_next
.cg_31:
    ; 31..34: PLAYER_SPR
    cmp.w #35 : bcs .cg_35
    sec : sbc.w #31 : sta !CFG_PLAYER_SPR : jmp .cg_next
.cg_35:
    ; 35: ENT_A
    bne .cg_36
    ldy.w #$0000
    lda.w #$0001 : sta !EC_ENABLED,y
    lda.w #$0000
    sta !EC_ON_SHOT,y : sta !EC_ON_TOUCH,y : sta !EC_ON_MISS,y
    jmp .cg_next
.cg_36:
    ; 36: ENT_B
    cmp.w #36 : bne .cg_37
    ldy.w #!EC_STRIDE
    lda.w #$0001 : sta !EC_ENABLED,y
    lda.w #$0000
    sta !EC_ON_SHOT,y : sta !EC_ON_TOUCH,y : sta !EC_ON_MISS,y
    jmp .cg_next
.cg_37:
    ; 37..43: SPR
    cmp.w #44 : bcs .cg_44
    sec : sbc.w #37 : sta !EC_SPR,y : jmp .cg_next
.cg_44:
    ; 44..48: SPAWN
    cmp.w #49 : bcs .cg_49
    sec : sbc.w #44 : sta !EC_SPAWN,y : jmp .cg_next
.cg_49:
    ; 49..51: RATE
    cmp.w #52 : bcs .cg_52
    sec : sbc.w #49 : sta !EC_RATE,y : jmp .cg_next
.cg_52:
    ; 52..58: AI
    cmp.w #59 : bcs .cg_59
    sec : sbc.w #52 : sta !EC_AI,y : jmp .cg_next
.cg_59:
    ; 59..63: FIRE
    cmp.w #64 : bcs .cg_64
    sec : sbc.w #59 : sta !EC_FIRE,y : jmp .cg_next
.cg_64:
    cmp.w #64 : bne .cg_65
    lda.w #$0001 : sta !EC_ON_SHOT,y : jmp .cg_next
.cg_65:
    cmp.w #65 : bne .cg_66
    lda.w #$0002 : sta !EC_ON_SHOT,y : jmp .cg_next
.cg_66:
    cmp.w #66 : bne .cg_67
    lda.w #$0001 : sta !EC_ON_TOUCH,y : jmp .cg_next
.cg_67:
    cmp.w #67 : bne .cg_68
    lda.w #$0002 : sta !EC_ON_TOUCH,y : jmp .cg_next
.cg_68:
    cmp.w #68 : bne .cg_69
    lda.w #$0003 : sta !EC_ON_TOUCH,y : jmp .cg_next
.cg_69:
    cmp.w #69 : bne .cg_70
    lda.w #$0001 : sta !EC_ON_MISS,y : jmp .cg_next
.cg_70:
    cmp.w #74 : bcs .cg_74
    sec : sbc.w #70 : sta !CFG_GOAL : jmp .cg_next
.cg_74:
    cmp.w #77 : bcs .cg_77
    sec : sbc.w #74 : asl
    phx : tax : lda HpMaxTbl,x : sta !CFG_HP_MAX : plx
    jmp .cg_next
.cg_77:
    cmp.w #77 : bne .cg_next
    lda.w #$0002 : sta !EC_ON_MISS,y
.cg_next:
    inx
    jmp .cg_lp

.cg_done:
    lda !EC_ENABLED
    bne .cg_ok
    lda.w #$0001
    sta !EC_ENABLED
.cg_ok:
    rts

; ============================================================================
; ResetGame: Initialize exact deterministic Engine B state (SPEC.md §4.3)
; ============================================================================
ResetGame:
    rep #$30
    ; game_rng = seed ^ GenreRngXorTbl[genre_id]; if 0 -> $BEEF
    lda !TEL_GENRE
    asl : tax
    lda GenreRngXorTbl,x
    eor !TEL_SEED
    beq + : jmp .rg_rng_ok : +
    lda.w #$BEEF
.rg_rng_ok:
    sta !G_RNG

    stz !G_FRAME
    stz !G_SCORE
    lda !CFG_HP_MAX : sta !G_HP
    stz !G_STATUS
    stz !G_INVULN
    stz !G_ACT_CD
    stz !G_DASH_TMR
    stz !G_SHLD_TMR
    stz !G_PREV_PAD
    lda.w #$00FF : sta !G_LAST_RULE
    stz !G_RULE_FLASH
    stz !G_PVY
    stz !G_PANG
    stz !G_ONGROUND

    ; Clear rule seen history (80 bytes = 40 words)
    ldx.w #$0000
.rg_clr_seen:
    stz !G_RULE_SEEN,x
    inx : inx
    cpx.w #80
    beq + : jmp .rg_clr_seen : +

    ; Initial player pos by CFG_CTRL
    lda !CFG_CTRL
    beq + : jmp .rg_c1 : +
    ; CTRL_FREE4
    lda.w #$7800 : sta !G_PX   ; 120 << 8
    lda.w #$9400 : sta !G_PY   ; 148 << 8
    brl .rg_clr_arrays
.rg_c1:
    cmp.w #$0001 : beq + : jmp .rg_c2 : +
    ; CTRL_HORIZ
    lda.w #$7800 : sta !G_PX   ; 120 << 8
    lda.w #$BC00 : sta !G_PY   ; 188 << 8
    brl .rg_clr_arrays
.rg_c2:
    cmp.w #$0002 : beq + : jmp .rg_c3 : +
    ; CTRL_JUMP
    lda.w #$2800 : sta !G_PX   ; 40 << 8
    lda.w #$C000 : sta !G_PY   ; 192 << 8
    lda.w #$0001 : sta !G_ONGROUND
    brl .rg_clr_arrays
.rg_c3:
    ; CTRL_ORBIT
    stz !G_PANG
    jsr ComputeOrbitPos

.rg_clr_arrays:
    ; Clear entities, pbuls, ebuls, particles
    ldx.w #$0000
.rg_ce:
    stz !ENT_ACTIVE,x : stz !ENT_CLS,x : stz !ENT_X,x : stz !ENT_Y,x
    stz !ENT_VX,x : stz !ENT_VY,x : stz !ENT_AGE,x : stz !ENT_FIRECD,x
    stz !PART_TTL,x
    inx : inx
    cpx.w #32
    beq + : jmp .rg_ce : +

    ldx.w #$0000
.rg_cp:
    stz !PBUL_ACTIVE,x : stz !PBUL_X,x : stz !PBUL_Y,x : stz !PBUL_VX,x : stz !PBUL_VY,x
    inx : inx
    cpx.w #16
    beq + : jmp .rg_cp : +

    ldx.w #$0000
.rg_ceb:
    stz !EBUL_ACTIVE,x : stz !EBUL_X,x : stz !EBUL_Y,x : stz !EBUL_VX,x : stz !EBUL_VY,x
    inx : inx
    cpx.w #24
    beq + : jmp .rg_ceb : +

    ; Init spawners c = 0, then c = 1
    stz !G_CLS_ID
    stz !G_CLS_OFF
.rg_sp_lp:
    ldy !G_CLS_OFF
    lda !EC_ENABLED,y
    beq + : jmp .rg_sp_en : +
    lda.w #$FFFF
    brl .rg_set_stmr
.rg_sp_en:
    lda !EC_SPAWN,y
    cmp.w #$0003               ; SPAWN_GRID?
    beq + : jmp .rg_sp_norm : +
    ; Spawn 2 rows x 6 cols
    stz !G_SCR0              ; row = 0..1
.rg_gr_row:
    stz !G_SCR1              ; col = 0..5
.rg_gr_col:
    jsr AllocEnt             ; X = slot*2, or $FFFF if full
    cpx.w #$FFFF
    bne + : jmp .rg_gr_next : +
    lda.w #$0001 : sta !ENT_ACTIVE,x
    lda !G_CLS_ID : sta !ENT_CLS,x
    ; x = (28 + col*36) << 8
    lda !G_SCR1 : asl : asl : sta !G_SCR2      ; col*4
    asl : asl : asl : clc : adc !G_SCR2        ; col*36
    clc : adc.w #28
    xba : and.w #$FF00 : sta !ENT_X,x
    ; y = (38 + row*24) << 8
    lda !G_SCR0 : bne + : jmp .rg_gr_y0 : +
    lda.w #$3E00               ; (38 + 24) << 8 = 62 << 8
    brl .rg_gr_sy
.rg_gr_y0:
    lda.w #$2600               ; 38 << 8
.rg_gr_sy:
    sta !ENT_Y,x
    stz !ENT_VX,x
    stz !ENT_VY,x
    stz !ENT_AGE,x
    ; fire_cd = 40 + ((row*6 + col) << 2)
    lda !G_SCR0 : bne + : jmp .rg_gr_f0 : +
    lda.w #$0006
    brl .rg_gr_fa
.rg_gr_f0:
    lda.w #$0000
.rg_gr_fa:
    clc : adc !G_SCR1
    asl : asl
    clc : adc.w #40
    sta !ENT_FIRECD,x
.rg_gr_next:
    inc !G_SCR1
    lda !G_SCR1 : cmp.w #6 : beq + : jmp .rg_gr_col : +
    inc !G_SCR0
    lda !G_SCR0 : cmp.w #2 : beq + : jmp .rg_gr_row : +
    lda.w #$FFFF
    brl .rg_set_stmr

.rg_sp_norm:
    lda !G_CLS_ID
    beq + : jmp .rg_st1 : +
    lda.w #15
    brl .rg_set_stmr
.rg_st1:
    lda.w #35
.rg_set_stmr:
    ldx !G_CLS_ID
    beq + : jmp .rg_wr_t1 : +
    sta !G_SPAWN_T0
    inc !G_CLS_ID
    lda.w #!EC_STRIDE : sta !G_CLS_OFF
    jmp .rg_sp_lp
.rg_wr_t1:
    sta !G_SPAWN_T1

    jsr PackSnapshot
    rts

; ============================================================================
; Helpers: NextRng, RandX208, RandY160, ComputeOrbitPos, OctantVel, Alloc
; ============================================================================
NextRng:
    ; Advances !G_RNG (16-bit Galois LFSR 0xB400), returns new rng in A (16-bit)
    lda !G_RNG
    lsr a
    bcc .nr_ok
    eor.w #$B400
.nr_ok:
    sta !G_RNG
    rts

RandX208:
    ; Input: A = rng, Output: A = (16 + v) << 8
    and.w #$00FF
    cmp.w #208
    bcc .rx_ok
    sec : sbc.w #208
.rx_ok:
    clc : adc.w #16
    xba : and.w #$FF00
    rts

RandY160:
    ; Input: A = rng, Output: A = (32 + v) << 8
    and.w #$00FF
    cmp.w #160
    bcc .ry_ok
    sec : sbc.w #160
.ry_ok:
    clc : adc.w #32
    xba : and.w #$FF00
    rts

ComputeOrbitPos:
    ; Computes (!G_PX, !G_PY) from !G_PANG using !SIN_LUT_ROM
    rep #$30
    lda !G_PANG : and.w #$00FF : tax
    sep #$20
    lda !SIN_LUT_ROM,x
    rep #$20
    and.w #$00FF : bit.w #$0080 : beq .op_sx_p : ora.w #$FF00
.op_sx_p:
    sta !G_SCR0
    asl a : clc : adc !G_SCR0          ; 3 * sx
    cmp.w #$8000 : ror a
    cmp.w #$8000 : ror a
    cmp.w #$8000 : ror a                 ; >> 3 (arithmetic)
    clc : adc.w #120
    xba : and.w #$FF00
    sta !G_PX

    lda !G_PANG : clc : adc.w #64 : and.w #$00FF : tax
    sep #$20
    lda !SIN_LUT_ROM,x
    rep #$20
    and.w #$00FF : bit.w #$0080 : beq .op_cy_p : ora.w #$FF00
.op_cy_p:
    sta !G_SCR0
    asl a : clc : adc !G_SCR0          ; 3 * cy
    cmp.w #$8000 : ror a
    cmp.w #$8000 : ror a
    cmp.w #$8000 : ror a
    sta !G_SCR0
    lda.w #108 : sec : sbc !G_SCR0
    xba : and.w #$FF00
    sta !G_PY
    rts

OctantVel:
    ; Inputs: !G_OCT_DX, !G_OCT_DY, !G_OCT_CARD, !G_OCT_DIAG, !G_OCT_DEFVY
    ; Outputs: !G_OCT_VX, !G_OCT_VY
    rep #$30
    lda !G_OCT_DX
    bpl .ov_adx
    eor.w #$FFFF : inc a
.ov_adx:
    sta !G_SCR0              ; adx
    lda !G_OCT_DY
    bpl .ov_ady
    eor.w #$FFFF : inc a
.ov_ady:
    sta !G_SCR1              ; ady

    ora !G_SCR0
    bne .ov_nz
    stz !G_OCT_VX
    lda !G_OCT_DEFVY : sta !G_OCT_VY
    rts

.ov_nz:
    ; if adx > (ady << 1) -> horizontal cardinal
    lda !G_SCR1 : asl a
    cmp !G_SCR0              ; (ady<<1) - adx: C=0 means (ady<<1) < adx!
    bcs .ov_chk_y
    stz !G_OCT_VY
    lda !G_OCT_DX : bmi .ov_nx
    lda !G_OCT_CARD : sta !G_OCT_VX : rts
.ov_nx:
    lda.w #$0000 : sec : sbc !G_OCT_CARD : sta !G_OCT_VX : rts

.ov_chk_y:
    ; if ady > (adx << 1) -> vertical cardinal
    lda !G_SCR0 : asl a
    cmp !G_SCR1              ; (adx<<1) < ady?
    bcs .ov_diag
    stz !G_OCT_VX
    lda !G_OCT_DY : bmi .ov_ny
    lda !G_OCT_CARD : sta !G_OCT_VY : rts
.ov_ny:
    lda.w #$0000 : sec : sbc !G_OCT_CARD : sta !G_OCT_VY : rts

.ov_diag:
    lda !G_OCT_DX : bmi .ov_dnx
    lda !G_OCT_DIAG : brl .ov_sdx
.ov_dnx:
    lda.w #$0000 : sec : sbc !G_OCT_DIAG
.ov_sdx:
    sta !G_OCT_VX
    lda !G_OCT_DY : bmi .ov_dny
    lda !G_OCT_DIAG : brl .ov_sdy
.ov_dny:
    lda.w #$0000 : sec : sbc !G_OCT_DIAG
.ov_sdy:
    sta !G_OCT_VY
    rts

AllocEnt:
    ; Returns lowest free slot*2 in X (0..30), or $FFFF if full
    ldx.w #$0000
.ae_lp:
    lda !ENT_ACTIVE,x
    beq .ae_found
    inx : inx
    cpx.w #32
    bne .ae_lp
    ldx.w #$FFFF
.ae_found:
    rts

SpawnPbul:
    ; Inputs: !G_PB_X, !G_PB_Y, !G_PB_VX, !G_PB_VY
    phx
    ldx.w #$0000
.spb_lp:
    lda !PBUL_ACTIVE,x
    beq .spb_put
    inx : inx
    cpx.w #16
    bne .spb_lp
    plx : rts
.spb_put:
    lda.w #$0001 : sta !PBUL_ACTIVE,x
    lda !G_PB_X  : sta !PBUL_X,x
    lda !G_PB_Y  : sta !PBUL_Y,x
    lda !G_PB_VX : sta !PBUL_VX,x
    lda !G_PB_VY : sta !PBUL_VY,x
    plx : rts

SpawnEbul:
    ; Inputs: !G_PB_X, !G_PB_Y, !G_PB_VX, !G_PB_VY
    phx
    ldx.w #$0000
.seb_lp:
    lda !EBUL_ACTIVE,x
    beq .seb_put
    inx : inx
    cpx.w #24
    bne .seb_lp
    plx : rts
.seb_put:
    lda.w #$0001 : sta !EBUL_ACTIVE,x
    lda !G_PB_X  : sta !EBUL_X,x
    lda !G_PB_Y  : sta !EBUL_Y,x
    lda !G_PB_VX : sta !EBUL_VX,x
    lda !G_PB_VY : sta !EBUL_VY,x
    plx : rts

; Cosmetic burst spawner (does NOT touch game_rng!)
; Input: A = pixel X, Y = pixel Y, !G_SCR7 = kind (0=exp, 1=spark, 2=big)
SpawnVfxBurst:
    phx : phy
    sta !G_SCR5              ; px
    sty !G_SCR6              ; py
    ldx.w #$0000
.sv_lp:
    lda !PART_TTL,x
    beq .sv_put
    inx : inx
    cpx.w #32
    bne .sv_lp
    ply : plx : rts
.sv_put:
    lda.w #12 : sta !PART_TTL,x
    lda !G_SCR5 : sta !PART_X,x
    lda !G_SCR6 : sta !PART_Y,x
    lda !G_SCR7 : sta !PART_KIND,x
    stz !PART_VX,x
    lda.w #$FFFF : sta !PART_VY,x
    ply : plx : rts

RecordRuleHit:
    ; Input: A = opcode id (0..79)
    sta !G_LAST_RULE
    phx
    tax
    sep #$20
    lda.b #$01
    sta !G_RULE_SEEN,x
    rep #$20
    lda.w #20
    sta !G_RULE_FLASH
    plx
    rts

; ============================================================================
; GameTick: Advance Engine B by exactly 1 60Hz frame (SPEC.md §4.4)
; Input: A = 16-bit SNES joypad bitmask (pad)
; ============================================================================
GameTick:
    rep #$30
    sta !G_PAD
    lda !G_STATUS
    bne + : jmp .gt_active : +
    lda !G_PAD : sta !G_PREV_PAD
    rts

.gt_active:
    ; 1. Frame & Timers
    inc !G_FRAME
    lda !G_PREV_PAD : eor.w #$FFFF : and !G_PAD : sta !G_PRESSED
    lda !G_PAD : sta !G_PREV_PAD

    lda !G_INVULN     : beq + : dec !G_INVULN     : +
    lda !G_ACT_CD     : beq + : dec !G_ACT_CD     : +
    lda !G_DASH_TMR   : beq + : dec !G_DASH_TMR   : +
    lda !G_SHLD_TMR   : beq + : dec !G_SHLD_TMR   : +
    lda !G_RULE_FLASH : beq + : dec !G_RULE_FLASH : +

    ; Update cosmetic particles (purely visual)
    ldx.w #$0000
.gt_pt_lp:
    lda !PART_TTL,x : bne + : jmp .gt_pt_nx : +
    dec a : sta !PART_TTL,x
    lda !PART_Y,x : clc : adc !PART_VY,x : sta !PART_Y,x
.gt_pt_nx:
    inx : inx : cpx.w #32 : beq + : jmp .gt_pt_lp : +

    ; 2. Player Movement & Bounds
    lda !CFG_SPD : asl : tax
    lda PlayerSpdTbl,x
    ldy !G_DASH_TMR : bne + : jmp .gt_nodash : +
    asl a
.gt_nodash:
    sta !G_SCR0              ; spd

    lda !CFG_CTRL
    bne + : jmp .gt_ctrl_free4 : +
    cmp.w #$0001 : bne + : jmp .gt_ctrl_horiz : +
    cmp.w #$0002 : beq + : jmp .gt_go_orbit : +
    jmp .gt_ctrl_jump
.gt_go_orbit:
    jmp .gt_ctrl_orbit

    ; ---- CTRL_FREE4 (0) ----
.gt_ctrl_free4:
    lda.w #$0000
    ldx !G_PAD
    txa : bit.w #!BTN_RIGHT : beq + : lda !G_SCR0 : brl ++ : + : lda.w #$0000 : ++
    sta !G_SCR1              ; dx
    lda !G_PAD : bit.w #!BTN_LEFT : beq + : lda !G_SCR1 : sec : sbc !G_SCR0 : sta !G_SCR1 : +
    lda !G_PX : clc : adc !G_SCR1 : sta !G_PX

    lda !G_PAD : bit.w #!BTN_DOWN : beq + : lda !G_SCR0 : brl ++ : + : lda.w #$0000 : ++
    sta !G_SCR2              ; dy
    lda !G_PAD : bit.w #!BTN_UP : beq + : lda !G_SCR2 : sec : sbc !G_SCR0 : sta !G_SCR2 : +

    lda !CFG_GRAV
    beq + : jmp .gt_f4_grav : +
    lda !G_PY : clc : adc !G_SCR2 : sta !G_PY
    jmp .gt_apply_bounds

.gt_f4_grav:
    asl : tax
    lda !G_SCR2              ; dy >> 2 (arithmetic)
    cmp.w #$8000 : ror a
    cmp.w #$8000 : ror a
    clc : adc GravAccTbl,x
    clc : adc !G_PVY
    ; clamp signed to [-$0400, +$0400]
    eor.w #$8000
    cmp.w #$8400 : bcc + : lda.w #$8400 : +
    cmp.w #$7C00 : bcs + : lda.w #$7C00 : +
    eor.w #$8000
    sta !G_PVY
    clc : adc !G_PY : sta !G_PY
    jmp .gt_apply_bounds

    ; ---- CTRL_HORIZ (1) ----
.gt_ctrl_horiz:
    lda !G_PAD : bit.w #!BTN_RIGHT : beq + : lda !G_SCR0 : brl ++ : + : lda.w #$0000 : ++
    sta !G_SCR1
    lda !G_PAD : bit.w #!BTN_LEFT : beq + : lda !G_SCR1 : sec : sbc !G_SCR0 : sta !G_SCR1 : +
    lda !G_PX : clc : adc !G_SCR1 : sta !G_PX
    lda.w #$BC00 : sta !G_PY   ; 188 << 8
    jmp .gt_apply_bounds

    ; ---- CTRL_JUMP (2) ----
.gt_ctrl_jump:
    lda !G_SCR0 : lsr a : sta !G_SCR1  ; spd >> 1
    lda !G_PAD : bit.w #!BTN_RIGHT : beq + : lda !G_SCR1 : brl ++ : + : lda.w #$0000 : ++
    sta !G_SCR2
    lda !G_PAD : bit.w #!BTN_LEFT : beq + : lda !G_SCR2 : sec : sbc !G_SCR1 : sta !G_SCR2 : +
    lda !G_PX : clc : adc !G_SCR2
    cmp.w #$1000 : bcs + : lda.w #$1000 : +
    cmp.w #$E000 : bcc + : lda.w #$E000 : +
    sta !G_PX

    lda !CFG_GRAV : asl : tax
    lda GravAccTbl,x : bne + : lda.w #$0048 : +
    sta !G_SCR3              ; g_acc
    lda JumpVelTbl,x : sta !G_SCR4  ; j_vel

    lda !G_ONGROUND : cmp.w #$0001 : beq + : jmp .gt_j_nojump : +
    lda !G_PRESSED : bit.w #(!BTN_UP|!BTN_B|!BTN_Y) : bne + : jmp .gt_j_nojump : +
    lda !G_SCR4 : sta !G_PVY
    stz !G_ONGROUND
.gt_j_nojump:
    lda !G_PVY : clc : adc !G_SCR3
    ; signed min with +$0500
    eor.w #$8000 : cmp.w #$8500 : bcc + : lda.w #$8500 : + : eor.w #$8000
    sta !G_PVY
    clc : adc !G_PY : sta !G_PY
    cmp.w #!Y_MAX : bcs + : jmp .gt_j_chkmin : +
    lda.w #!Y_MAX : sta !G_PY
    stz !G_PVY
    lda.w #$0001 : sta !G_ONGROUND
    jmp .gt_step3
.gt_j_chkmin:
    cmp.w #!Y_MIN : bcc + : jmp .gt_j_done : +
    lda.w #!Y_MIN : sta !G_PY
    stz !G_PVY
.gt_j_done:
    jmp .gt_step3

    ; ---- CTRL_ORBIT (3) ----
.gt_ctrl_orbit:
    lda !CFG_SPD : clc : adc.w #$0002
    ldy !G_DASH_TMR : beq + : asl a : +
    sta !G_SCR1              ; ang_step
    lda !G_PAD : bit.w #(!BTN_RIGHT|!BTN_DOWN) : beq +
    lda !G_PANG : clc : adc !G_SCR1 : and.w #$00FF : sta !G_PANG : +
    lda !G_PAD : bit.w #(!BTN_LEFT|!BTN_UP) : beq +
    lda !G_PANG : sec : sbc !G_SCR1 : and.w #$00FF : sta !G_PANG : +
    jsr ComputeOrbitPos
    jmp .gt_step3

    ; ---- Bounds (CTRL_FREE4 and CTRL_HORIZ only) ----
.gt_apply_bounds:
    lda !CFG_BOUNDS
    beq + : jmp .gt_b_wrap : +
    ; BOUNDS_CLAMP
    lda !G_PX
    cmp.w #!X_MIN : bcs + : lda.w #!X_MIN : +
    cmp.w #!X_MAX : bcc + : lda.w #!X_MAX : +
    sta !G_PX
    lda !G_PY
    cmp.w #!Y_MIN : bcs + : lda.w #!Y_MIN : +
    cmp.w #!Y_MAX : bcc + : lda.w #!Y_MAX : +
    sta !G_PY
    lda !CFG_GRAV : bne + : jmp .gt_step3 : +
    lda !G_PY
    cmp.w #!Y_MIN : bne + : jmp .gt_zero_vy : +
    cmp.w #!Y_MAX : beq + : jmp .gt_step3 : +
.gt_zero_vy:
    stz !G_PVY
    brl .gt_step3

.gt_b_wrap:
    lda !G_PX
    cmp.w #!X_MIN : bcc + : jmp .gt_bw_xhi : +
    lda.w #!X_MAX : sta !G_PX : brl .gt_bw_y
.gt_bw_xhi:
    cmp.w #(!X_MAX+1) : bcs + : jmp .gt_bw_y : +
    lda.w #!X_MIN : sta !G_PX
.gt_bw_y:
    lda !G_PY
    cmp.w #!Y_MIN : bcc + : jmp .gt_bw_yhi : +
    lda.w #!Y_MAX : sta !G_PY : brl .gt_step3
.gt_bw_yhi:
    cmp.w #(!Y_MAX+1) : bcs + : jmp .gt_step3 : +
    lda.w #!Y_MIN : sta !G_PY

    ; ---- 3. Player Action (cfg.act) ----
.gt_step3:
    lda !G_ACT_CD
    bne + : jmp .gt_act_ok : +
    jmp .gt_step4
.gt_act_ok:
    lda !CFG_ACT
    beq + : jmp .gt_act1 : +
    ; ACT_SHOOT_UP (0)
    lda !G_PAD : bit.w #(!BTN_B|!BTN_Y) : bne + : jmp .gt_act_done : +
    lda !G_PX : clc : adc.w #$0400 : sta !G_PB_X
    lda !G_PY : sec : sbc.w #$0400 : sta !G_PB_Y
    stz !G_PB_VX
    lda.w #$FB80 : sta !G_PB_VY  ; -0x0480
    jsr SpawnPbul
    lda.w #10 : sta !G_ACT_CD
    brl .gt_act_done
.gt_act1:
    cmp.w #$0001 : beq + : jmp .gt_act2 : +
    ; ACT_SHOOT_RIGHT (1)
    lda !G_PAD : bit.w #(!BTN_B|!BTN_Y) : bne + : jmp .gt_act_done : +
    lda !G_PX : clc : adc.w #$0C00 : sta !G_PB_X
    lda !G_PY : clc : adc.w #$0400 : sta !G_PB_Y
    lda.w #$0480 : sta !G_PB_VX
    stz !G_PB_VY
    jsr SpawnPbul
    lda.w #10 : sta !G_ACT_CD
    brl .gt_act_done
.gt_act2:
    cmp.w #$0002 : beq + : jmp .gt_act3 : +
    ; ACT_SHOOT_AIM (2)
    lda !G_PAD : bit.w #(!BTN_B|!BTN_Y) : bne + : jmp .gt_act_done : +
    lda !G_PX : xba : and.w #$00FF : sta !G_SCR0  ; px
    lda !G_PY : xba : and.w #$00FF : sta !G_SCR1  ; py
    lda.w #9999 : sta !G_SCR2                     ; best_d
    stz !G_SCR3                                 ; found = 0
    ldx.w #$0000
.gt_aim_lp:
    lda !ENT_ACTIVE,x : bne + : jmp .gt_aim_nx : +
    lda !ENT_X,x : xba : and.w #$00FF : sec : sbc !G_SCR0 : sta !G_SCR4  ; edx
    bpl + : eor.w #$FFFF : inc a : +
    sta !G_SCR6
    lda !ENT_Y,x : xba : and.w #$00FF : sec : sbc !G_SCR1 : sta !G_SCR5  ; edy
    bpl + : eor.w #$FFFF : inc a : +
    clc : adc !G_SCR6                           ; d = |edx| + |edy|
    cmp !G_SCR2 : bcc + : jmp .gt_aim_nx : +
    sta !G_SCR2
    lda !G_SCR4 : sta !G_OCT_DX
    lda !G_SCR5 : sta !G_OCT_DY
    lda.w #$0001 : sta !G_SCR3
.gt_aim_nx:
    inx : inx : cpx.w #32 : beq + : jmp .gt_aim_lp : +
    lda !G_SCR3 : bne + : jmp .gt_aim_def : +
    lda.w #$0400 : sta !G_OCT_CARD
    lda.w #$02D0 : sta !G_OCT_DIAG
    lda.w #$FC00 : sta !G_OCT_DEFVY  ; -0x0400
    jsr OctantVel
    lda !G_OCT_VX : sta !G_PB_VX
    lda !G_OCT_VY : sta !G_PB_VY
    brl .gt_aim_fire
.gt_aim_def:
    stz !G_PB_VX
    lda.w #$FC00 : sta !G_PB_VY
.gt_aim_fire:
    lda !G_PX : clc : adc.w #$0400 : sta !G_PB_X
    lda !G_PY : clc : adc.w #$0400 : sta !G_PB_Y
    jsr SpawnPbul
    lda.w #11 : sta !G_ACT_CD
    brl .gt_act_done
.gt_act3:
    cmp.w #$0003 : beq + : jmp .gt_act4 : +
    ; ACT_DASH (3)
    lda !G_PRESSED : bit.w #(!BTN_B|!BTN_Y) : bne + : jmp .gt_act_done : +
    lda.w #10 : sta !G_DASH_TMR
    lda.w #32 : sta !G_ACT_CD
    brl .gt_act_done
.gt_act4:
    cmp.w #$0004 : beq + : jmp .gt_act_done : +
    ; ACT_SHIELD (4)
    lda !G_PRESSED : bit.w #(!BTN_B|!BTN_Y) : bne + : jmp .gt_act_done : +
    lda.w #24 : sta !G_SHLD_TMR
    lda.w #75 : sta !G_ACT_CD
.gt_act_done:

    ; ---- 4. Entity Spawners (c = 0, then c = 1) ----
.gt_step4:
    stz !G_CLS_ID
    stz !G_CLS_OFF
.gt_sp_lp:
    ldy !G_CLS_OFF
    lda !EC_ENABLED,y : bne + : jmp .gt_sp_next : +
    lda !EC_SPAWN,y : cmp.w #$0003 : bne + : jmp .gt_sp_next : +

    ; Decrement spawn_timer[c]
    lda !G_CLS_ID : beq + : jmp .gt_dec_t1 : +
    dec !G_SPAWN_T0
    bne + : jmp .gt_do_sp : +
    jmp .gt_sp_next
.gt_dec_t1:
    dec !G_SPAWN_T1
    bne + : jmp .gt_do_sp : +
    jmp .gt_sp_next

.gt_do_sp:
    ; Reset timer = RATE_INT[ec.rate]
    lda !EC_RATE,y : asl : tax
    lda RateIntTbl,x
    ldx !G_CLS_ID : bne + : sta !G_SPAWN_T0 : brl ++ : + : sta !G_SPAWN_T1 : ++

    ; Determine cap
    lda !EC_AI,y : cmp.w #$0003 : beq + : jmp .gt_cap7 : +
    lda !EC_ON_TOUCH,y : cmp.w #$0003 : beq + : jmp .gt_cap7 : +
    lda !EC_RATE,y : cmp.w #$0002 : beq + : jmp .gt_cap1 : +
    lda.w #$0002 : brl .gt_have_cap
.gt_cap1:
    lda.w #$0001 : brl .gt_have_cap
.gt_cap7:
    lda.w #$0007
.gt_have_cap:
    sta !G_SCR0              ; cap

    ; Count active entities with cls == c
    stz !G_SCR1
    ldx.w #$0000
.gt_cnt_lp:
    lda !ENT_ACTIVE,x : bne + : jmp .gt_cnt_nx : +
    lda !ENT_CLS,x : cmp !G_CLS_ID : beq + : jmp .gt_cnt_nx : +
    inc !G_SCR1
.gt_cnt_nx:
    inx : inx : cpx.w #32 : beq + : jmp .gt_cnt_lp : +
    lda !G_SCR1 : cmp !G_SCR0 : bcc + : jmp .gt_sp_next : +

    jsr AllocEnt             ; X = slot*2
    cpx.w #$FFFF : bne + : jmp .gt_sp_next : +
    stx !G_SCR2              ; save slot*2

    jsr NextRng : sta !G_SCR3 ; r = next_rng()
    ldy !G_CLS_OFF
    ldx !G_SCR2

    ; Special Breaker Ball spawn (ai == 3 and on_touch == 3)
    lda !EC_AI,y : cmp.w #$0003 : beq + : jmp .gt_sp_std : +
    lda !EC_ON_TOUCH,y : cmp.w #$0003 : beq + : jmp .gt_sp_std : +
    lda !G_SCR3 : and.w #$003F : clc : adc.w #96 : xba : and.w #$FF00 : sta !ENT_X,x
    lda.w #$5C00 : sta !ENT_Y,x  ; 92 << 8
    lda !G_SCR3 : bit.w #$0100 : beq + : jmp .gt_bb_neg : +
    lda.w #$0180 : brl .gt_bb_svx
.gt_bb_neg:
    lda.w #$FE80
.gt_bb_svx:
    sta !ENT_VX,x
    lda.w #$01C0 : sta !ENT_VY,x
    jmp .gt_sp_finish

.gt_sp_std:
    ; Position from ec.spawn
    lda !EC_SPAWN,y
    bne + : jmp .gt_sp_top : +
    cmp.w #$0004 : bne + : jmp .gt_sp_top : +
    cmp.w #$0001 : bne + : jmp .gt_sp_right : +
    ; SPAWN_EDGE (2): side = (r >> 8) & 3
    lda !G_SCR3 : xba : and.w #$0003
    bne + : jmp .gt_sp_top : +
    cmp.w #$0001 : bne + : jmp .gt_sp_e1 : +
    cmp.w #$0002 : bne + : jmp .gt_sp_e2 : +
    ; side 3: (232<<8, rand_y_160(r))
    lda.w #$E800 : sta !ENT_X,x
    lda !G_SCR3 : jsr RandY160 : sta !ENT_Y,x
    brl .gt_sp_vel
.gt_sp_e1:
    lda !G_SCR3 : jsr RandX208 : sta !ENT_X,x
    lda.w #$C000 : sta !ENT_Y,x
    brl .gt_sp_vel
.gt_sp_e2:
    lda.w #$0800 : sta !ENT_X,x
    lda !G_SCR3 : jsr RandY160 : sta !ENT_Y,x
    brl .gt_sp_vel
.gt_sp_top:
    lda !G_SCR3 : jsr RandX208 : sta !ENT_X,x
    lda.w #$1800 : sta !ENT_Y,x
    brl .gt_sp_vel
.gt_sp_right:
    lda.w #$E800 : sta !ENT_X,x
    lda !CFG_CTRL : cmp.w #$0002 : beq + : jmp .gt_sp_ry : +
    lda !EC_AI,y : cmp.w #$0005 : beq + : jmp .gt_sp_ry : +
    lda !G_SCR3 : and.w #$0003 : bne + : jmp .gt_sp_rhi : +
    lda.w #$C000 : brl .gt_sp_rsy
.gt_sp_rhi:
    lda.w #$9C00               ; 156 << 8
.gt_sp_rsy:
    sta !ENT_Y,x
    brl .gt_sp_vel
.gt_sp_ry:
    lda !G_SCR3 : jsr RandY160 : sta !ENT_Y,x

.gt_sp_vel:
    ; Initial (vx, vy) from ec.ai
    lda !EC_AI,y
    beq + : jmp .gt_sv1 : +
    ; AI_FALL (0)
    stz !ENT_VX,x
    lda !EC_SPAWN,y : cmp.w #$0004 : beq + : lda.w #$0150 : brl ++ : + : lda.w #$01E0 : ++
    sta !ENT_VY,x
    brl .gt_sp_finish
.gt_sv1:
    cmp.w #$0001 : beq + : jmp .gt_sv2 : +
    ; AI_SINE (1)
    lda !EC_SPAWN,y : cmp.w #$0001 : beq + : jmp .gt_sv1_dn : +
    lda.w #$FEB0 : sta !ENT_VX,x  ; -0x0150
    stz !ENT_VY,x
    brl .gt_sp_finish
.gt_sv1_dn:
    stz !ENT_VX,x
    lda.w #$0100 : sta !ENT_VY,x
    brl .gt_sp_finish
.gt_sv2:
    cmp.w #$0002 : beq + : jmp .gt_sv3 : +
    ; AI_CHASE (2)
    stz !ENT_VX,x : stz !ENT_VY,x
    brl .gt_sp_finish
.gt_sv3:
    cmp.w #$0003 : beq + : jmp .gt_sv4 : +
    ; AI_BOUNCE (3)
    lda !G_SCR3 : bit.w #$0100 : bne + : lda.w #$0180 : brl ++ : + : lda.w #$FE80 : ++
    sta !ENT_VX,x
    lda !G_SCR3 : bit.w #$0200 : bne + : lda.w #$0180 : brl ++ : + : lda.w #$FE80 : ++
    sta !ENT_VY,x
    brl .gt_sp_finish
.gt_sv4:
    cmp.w #$0004 : beq + : jmp .gt_sv5 : +
    ; AI_SWOOP (4)
    stz !ENT_VX,x
    lda.w #$0180 : sta !ENT_VY,x
    brl .gt_sp_finish
.gt_sv5:
    cmp.w #$0005 : beq + : jmp .gt_sv6 : +
    ; AI_SCROLL_L (5)
    lda.w #$FDC0 : sta !ENT_VX,x  ; -0x0240
    stz !ENT_VY,x
    brl .gt_sp_finish
.gt_sv6:
    ; AI_STATIC (6)
    stz !ENT_VX,x : stz !ENT_VY,x

.gt_sp_finish:
    lda.w #$0001 : sta !ENT_ACTIVE,x
    lda !G_CLS_ID : sta !ENT_CLS,x
    stz !ENT_AGE,x
    lda !G_SCR3 : xba : and.w #$001F : clc : adc.w #40 : sta !ENT_FIRECD,x

.gt_sp_next:
    lda !G_CLS_ID : beq + : jmp .gt_step5 : +
    inc !G_CLS_ID
    lda.w #!EC_STRIDE : sta !G_CLS_OFF
    jmp .gt_sp_lp

    ; ---- 5. Update Player Bullets (0..7) ----
.gt_step5:
    ldx.w #$0000
.gt_pb_lp:
    lda !PBUL_ACTIVE,x : bne + : jmp .gt_pb_nx : +
    lda !PBUL_X,x : clc : adc !PBUL_VX,x : sta !PBUL_X,x
    lda !PBUL_Y,x : clc : adc !PBUL_VY,x : sta !PBUL_Y,x
    lda !PBUL_X,x : xba : and.w #$00FF
    cmp.w #6 : bcs + : jmp .gt_pb_kill : +
    cmp.w #243 : bcc + : jmp .gt_pb_kill : +
    lda !PBUL_Y,x : xba : and.w #$00FF
    cmp.w #20 : bcs + : jmp .gt_pb_kill : +
    cmp.w #205 : bcs + : jmp .gt_pb_nx : +
.gt_pb_kill:
    stz !PBUL_ACTIVE,x
.gt_pb_nx:
    inx : inx : cpx.w #16 : beq + : jmp .gt_pb_lp : +

    ; ---- 6. Update Enemy Bullets (0..11) ----
.gt_step6:
    ldx.w #$0000
.gt_eb_lp:
    lda !EBUL_ACTIVE,x : bne + : jmp .gt_eb_nx : +
    lda !EBUL_X,x : clc : adc !EBUL_VX,x : sta !EBUL_X,x
    lda !EBUL_Y,x : clc : adc !EBUL_VY,x : sta !EBUL_Y,x
    lda !EBUL_X,x : xba : and.w #$00FF
    cmp.w #6 : bcs + : jmp .gt_eb_kill : +
    cmp.w #243 : bcc + : jmp .gt_eb_kill : +
    lda !EBUL_Y,x : xba : and.w #$00FF
    cmp.w #20 : bcs + : jmp .gt_eb_kill : +
    cmp.w #205 : bcs + : jmp .gt_eb_nx : +
.gt_eb_kill:
    stz !EBUL_ACTIVE,x
.gt_eb_nx:
    inx : inx : cpx.w #24 : beq + : jmp .gt_eb_lp : +

    ; ---- 7. Update Entities (0..15) ----
.gt_step7:
    ldx.w #$0000
.gt_ent_lp:
    stx !G_SCR7              ; save entity slot*2 BEFORE skipping inactive!
    lda !ENT_ACTIVE,x : bne + : jmp .gt_ent_nx : +
    lda !ENT_CLS,x : beq + : ldy.w #!EC_STRIDE : brl ++ : + : ldy.w #$0000 : ++
    sty !G_CLS_OFF
    inc !ENT_AGE,x

    lda !EC_AI,y
    beq + : jmp .gt_ai1 : +
    ; AI_FALL (0)
    lda !ENT_Y,x : clc : adc !ENT_VY,x : sta !ENT_Y,x
    jmp .gt_ent_miss

.gt_ai1:
    cmp.w #$0001 : beq + : jmp .gt_ai2 : +
    ; AI_SINE (1)
    lda !ENT_AGE,x : asl : asl : and.w #$00FF
    phx : tax
    sep #$20
    lda !SIN_LUT_ROM,x
    rep #$20
    plx
    and.w #$00FF : bit.w #$0080 : beq + : ora.w #$FF00 : +
    asl a : sta !G_SCR0      ; wave << 1
    lda !EC_SPAWN,y : cmp.w #$0001 : beq + : jmp .gt_ai1_dn : +
    ; SPAWN_RIGHT: x += vx; y = clamp(y + (wave<<1), Y_MIN, Y_MAX)
    lda !ENT_X,x : clc : adc !ENT_VX,x : sta !ENT_X,x
    lda !ENT_Y,x : clc : adc !G_SCR0
    cmp.w #!Y_MIN : bcs + : lda.w #!Y_MIN : +
    cmp.w #!Y_MAX : bcc + : lda.w #!Y_MAX : +
    sta !ENT_Y,x
    jmp .gt_ent_miss
.gt_ai1_dn:
    lda !ENT_X,x : clc : adc !G_SCR0
    cmp.w #!X_MIN : bcs + : lda.w #!X_MIN : +
    cmp.w #!X_MAX : bcc + : lda.w #!X_MAX : +
    sta !ENT_X,x
    lda !ENT_Y,x : clc : adc !ENT_VY,x : sta !ENT_Y,x
    jmp .gt_ent_miss

.gt_ai2:
    cmp.w #$0002 : beq + : jmp .gt_ai3 : +
    ; AI_CHASE (2)
    lda !G_PX : xba : and.w #$00FF : sta !G_SCR0
    lda !ENT_X,x : xba : and.w #$00FF : sta !G_SCR1
    lda !G_SCR0 : sec : sbc !G_SCR1 : sta !G_OCT_DX
    lda !G_PY : xba : and.w #$00FF : sta !G_SCR0
    lda !ENT_Y,x : xba : and.w #$00FF : sta !G_SCR1
    lda !G_SCR0 : sec : sbc !G_SCR1 : sta !G_OCT_DY
    lda.w #$0110 : sta !G_OCT_CARD
    lda.w #$00C0 : sta !G_OCT_DIAG
    lda.w #$0110 : sta !G_OCT_DEFVY
    jsr OctantVel
    ldx !G_SCR7 : ldy !G_CLS_OFF
    lda !G_OCT_VX : sta !ENT_VX,x : clc : adc !ENT_X,x : sta !ENT_X,x
    lda !G_OCT_VY : sta !ENT_VY,x : clc : adc !ENT_Y,x : sta !ENT_Y,x
    jmp .gt_ent_miss

.gt_ai3:
    cmp.w #$0003 : beq + : jmp .gt_ai4 : +
    ; AI_BOUNCE (3)
    lda !ENT_X,x : clc : adc !ENT_VX,x : sta !ENT_X,x
    lda !ENT_Y,x : clc : adc !ENT_VY,x : sta !ENT_Y,x
    lda !ENT_X,x : cmp.w #!X_MIN : bcc + : jmp .gt_b_xhi : +
    lda.w #!X_MIN : sta !ENT_X,x
    lda !ENT_VX,x : bmi + : jmp .gt_b_y : +
    eor.w #$FFFF : inc a : sta !ENT_VX,x : brl .gt_b_y
.gt_b_xhi:
    cmp.w #(!X_MAX+1) : bcs + : jmp .gt_b_y : +
    lda.w #!X_MAX : sta !ENT_X,x
    lda !ENT_VX,x : bpl + : jmp .gt_b_y : +
    eor.w #$FFFF : inc a : sta !ENT_VX,x
.gt_b_y:
    lda !ENT_Y,x : cmp.w #!Y_MIN : bcc + : jmp .gt_b_yhi : +
    lda.w #!Y_MIN : sta !ENT_Y,x
    lda !ENT_VY,x : bmi + : jmp .gt_ent_miss : +
    eor.w #$FFFF : inc a : sta !ENT_VY,x : brl .gt_ent_miss
.gt_b_yhi:
    lda !EC_ON_TOUCH,y : cmp.w #$0003 : bne + : jmp .gt_ent_miss : +
    lda !ENT_Y,x : cmp.w #(!Y_MAX+1) : bcs + : jmp .gt_ent_miss : +
    lda.w #!Y_MAX : sta !ENT_Y,x
    lda !ENT_VY,x : bpl + : jmp .gt_ent_miss : +
    eor.w #$FFFF : inc a : sta !ENT_VY,x
    brl .gt_ent_miss

.gt_ai4:
    cmp.w #$0004 : beq + : jmp .gt_ai5 : +
    ; AI_SWOOP (4)
    lda !ENT_AGE,x : cmp.w #36 : beq + : jmp .gt_sw_mv : +
    lda !G_PX : xba : and.w #$00FF : sta !G_SCR0
    lda !ENT_X,x : xba : and.w #$00FF
    cmp !G_SCR0              ; ex - px: if ex <= px (px >= ex), +$0200 else -$0200
    bne + : jmp .gt_sw_pos : +
    bcs + : jmp .gt_sw_pos : +
    lda.w #$FE00 : brl .gt_sw_sv
.gt_sw_pos:
    lda.w #$0200
.gt_sw_sv:
    sta !ENT_VX,x
    lda.w #$00C0 : sta !ENT_VY,x
.gt_sw_mv:
    lda !ENT_X,x : clc : adc !ENT_VX,x : sta !ENT_X,x
    lda !ENT_Y,x : clc : adc !ENT_VY,x : sta !ENT_Y,x
    brl .gt_ent_miss

.gt_ai5:
    cmp.w #$0005 : beq + : jmp .gt_ent_miss : +
    ; AI_SCROLL_L (5)
    lda !ENT_X,x : clc : adc !ENT_VX,x : sta !ENT_X,x

.gt_ent_miss:
    ; Off-screen / Miss check (for ai != 6)
    lda !EC_AI,y : cmp.w #$0006 : bne + : jmp .gt_ent_fire : +
    lda !ENT_X,x : xba : and.w #$00FF
    cmp.w #6 : bcs + : jmp .gt_do_miss : +
    cmp.w #241 : bcc + : jmp .gt_do_miss : +
    lda !ENT_Y,x : xba : and.w #$00FF
    cmp.w #18 : bcs + : jmp .gt_do_miss : +
    cmp.w #201 : bcs + : jmp .gt_ent_fire : +
.gt_do_miss:
    stz !ENT_ACTIVE,x
    lda !EC_ON_MISS,y
    cmp.w #$0001 : beq + : jmp .gt_miss2 : +
    ; ON_MISS_HURT (69)
    lda !G_HP : beq + : dec !G_HP : +
    lda.w #69 : jsr RecordRuleHit
    jmp .gt_ent_nx
.gt_miss2:
    cmp.w #$0002 : beq + : jmp .gt_miss_done : +
    ; ON_MISS_SCORE (77)
    inc !G_SCORE
    lda.w #77 : jsr RecordRuleHit
.gt_miss_done:
    jmp .gt_ent_nx

.gt_ent_fire:
    lda !EC_FIRE,y : bne + : jmp .gt_ent_nx : +
    lda !ENT_FIRECD,x : beq + : dec a : sta !ENT_FIRECD,x : +
    lda !ENT_FIRECD,x : beq + : jmp .gt_ent_nx : +
    lda !EC_RATE,y : cmp.w #$0002 : beq + : lda.w #72 : brl ++ : + : lda.w #54 : ++
    sta !ENT_FIRECD,x

    lda !ENT_X,x : clc : adc.w #$0400 : sta !G_PB_X
    lda !ENT_Y,x : clc : adc.w #$0400 : sta !G_PB_Y
    lda !EC_FIRE,y
    cmp.w #$0001 : beq + : jmp .gt_f2 : +
    ; FIRE_DOWN
    stz !G_PB_VX : lda.w #$0240 : sta !G_PB_VY
    jsr SpawnEbul
    jmp .gt_ent_nx
.gt_f2:
    cmp.w #$0002 : beq + : jmp .gt_f3 : +
    ; FIRE_AIM
    lda !G_PX : xba : and.w #$00FF : sta !G_SCR0
    lda !ENT_X,x : xba : and.w #$00FF : sta !G_SCR1
    lda !G_SCR0 : sec : sbc !G_SCR1 : sta !G_OCT_DX
    lda !G_PY : xba : and.w #$00FF : sta !G_SCR0
    lda !ENT_Y,x : xba : and.w #$00FF : sta !G_SCR1
    lda !G_SCR0 : sec : sbc !G_SCR1 : sta !G_OCT_DY
    lda.w #$0220 : sta !G_OCT_CARD
    lda.w #$0180 : sta !G_OCT_DIAG
    lda.w #$0220 : sta !G_OCT_DEFVY
    jsr OctantVel
    lda !G_OCT_VX : sta !G_PB_VX
    lda !G_OCT_VY : sta !G_PB_VY
    jsr SpawnEbul
    jmp .gt_ent_nx
.gt_f3:
    cmp.w #$0003 : beq + : jmp .gt_f4 : +
    ; FIRE_RING
    lda !ENT_AGE,x : bit.w #$0001 : beq + : jmp .gt_f3_diag : +
    lda.w #$0200 : sta !G_PB_VX : stz !G_PB_VY : jsr SpawnEbul
    lda.w #$FE00 : sta !G_PB_VX : stz !G_PB_VY : jsr SpawnEbul
    stz !G_PB_VX : lda.w #$0200 : sta !G_PB_VY : jsr SpawnEbul
    stz !G_PB_VX : lda.w #$FE00 : sta !G_PB_VY : jsr SpawnEbul
    jmp .gt_ent_nx
.gt_f3_diag:
    lda.w #$0170 : sta !G_PB_VX : lda.w #$0170 : sta !G_PB_VY : jsr SpawnEbul
    lda.w #$FE90 : sta !G_PB_VX : lda.w #$0170 : sta !G_PB_VY : jsr SpawnEbul
    lda.w #$0170 : sta !G_PB_VX : lda.w #$FE90 : sta !G_PB_VY : jsr SpawnEbul
    lda.w #$FE90 : sta !G_PB_VX : lda.w #$FE90 : sta !G_PB_VY : jsr SpawnEbul
    jmp .gt_ent_nx
.gt_f4:
    ; FIRE_SPREAD
    lda.w #$FF00 : sta !G_PB_VX : lda.w #$0200 : sta !G_PB_VY : jsr SpawnEbul
    stz !G_PB_VX : lda.w #$0240 : sta !G_PB_VY : jsr SpawnEbul
    lda.w #$0100 : sta !G_PB_VX : lda.w #$0200 : sta !G_PB_VY : jsr SpawnEbul

.gt_ent_nx:
    ldx !G_SCR7
    inx : inx : cpx.w #32 : beq + : jmp .gt_ent_lp : +

    ; ---- 8a. Player Bullets vs Entities ----
    ldx.w #$0000
.gt_8a_b:
    lda !PBUL_ACTIVE,x : bne + : jmp .gt_8a_bnx : +
    lda !PBUL_X,x : xba : and.w #$00FF : sta !G_SCR0  ; bx
    lda !PBUL_Y,x : xba : and.w #$00FF : sta !G_SCR1  ; by
    stx !G_SCR2                                     ; save b*2
    ldx.w #$0000
.gt_8a_e:
    lda !ENT_ACTIVE,x : bne + : jmp .gt_8a_enx : +
    ; Check (bx - ex + 6) <=u 20 and (by - ey + 6) <=u 20
    lda !ENT_X,x : xba : and.w #$00FF : sta !G_SCR3
    lda !G_SCR0 : sec : sbc !G_SCR3 : clc : adc.w #6 : cmp.w #21 : bcc + : jmp .gt_8a_enx : +
    lda !ENT_Y,x : xba : and.w #$00FF : sta !G_SCR4
    lda !G_SCR1 : sec : sbc !G_SCR4 : clc : adc.w #6 : cmp.w #21 : bcc + : jmp .gt_8a_enx : +

    lda !ENT_CLS,x : beq + : ldy.w #!EC_STRIDE : brl ++ : + : ldy.w #$0000 : ++
    lda !EC_ON_SHOT,y
    cmp.w #$0001 : beq + : jmp .gt_8a_os2 : +
    ; ON_SHOT_KILL (64)
    ldy !G_SCR2 : lda.w #$0000 : sta !PBUL_ACTIVE,y
    stz !ENT_ACTIVE,x
    inc !G_SCORE
    lda.w #64 : jsr RecordRuleHit
    stz !G_SCR7 : lda !G_SCR3 : ldy !G_SCR4 : jsr SpawnVfxBurst
    brl .gt_8a_bdone
.gt_8a_os2:
    cmp.w #$0002 : beq + : jmp .gt_8a_enx : +
    ; ON_SHOT_BOUNCE (65)
    ldy !G_SCR2 : lda.w #$0000 : sta !PBUL_ACTIVE,y
    lda.w #$FDC0 : sta !ENT_VY,x  ; -0x0240
    inc !G_SCORE
    lda.w #65 : jsr RecordRuleHit
    lda.w #$0001 : sta !G_SCR7 : lda !G_SCR3 : ldy !G_SCR4 : jsr SpawnVfxBurst
    brl .gt_8a_bdone
.gt_8a_enx:
    inx : inx : cpx.w #32 : beq + : jmp .gt_8a_e : +
.gt_8a_bdone:
    ldx !G_SCR2
.gt_8a_bnx:
    inx : inx : cpx.w #16 : beq + : jmp .gt_8a_b : +

    ; ---- 8b. AI_BOUNCE vs AI_STATIC ----
    ldx.w #$0000
.gt_8b_i:
    lda !ENT_ACTIVE,x : bne + : jmp .gt_8b_inx : +
    lda !ENT_CLS,x : beq + : ldy.w #!EC_STRIDE : brl ++ : + : ldy.w #$0000 : ++
    lda !EC_AI,y : cmp.w #$0003 : beq + : jmp .gt_8b_inx : +
    stx !G_SCR2
    lda !ENT_X,x : xba : and.w #$00FF : sta !G_SCR0  ; ex
    lda !ENT_Y,x : xba : and.w #$00FF : sta !G_SCR1  ; ey
    ldx.w #$0000
.gt_8b_j:
    cpx !G_SCR2 : bne + : jmp .gt_8b_jnx : +
    lda !ENT_ACTIVE,x : bne + : jmp .gt_8b_jnx : +
    lda !ENT_CLS,x : beq + : ldy.w #!EC_STRIDE : brl ++ : + : ldy.w #$0000 : ++
    lda !EC_AI,y : cmp.w #$0006 : beq + : jmp .gt_8b_jnx : +
    ; Check |ex - jx| < 14 -> (ex - jx + 13) <=u 26
    lda !ENT_X,x : xba : and.w #$00FF : sta !G_SCR3
    lda !G_SCR0 : sec : sbc !G_SCR3 : clc : adc.w #13 : cmp.w #27 : bcc + : jmp .gt_8b_jnx : +
    lda !ENT_Y,x : xba : and.w #$00FF : sta !G_SCR4
    lda !G_SCR1 : sec : sbc !G_SCR4 : clc : adc.w #13 : cmp.w #27 : bcc + : jmp .gt_8b_jnx : +
    ; Brick shattered!
    stz !ENT_ACTIVE,x
    ldy !G_SCR2
    lda !ENT_VY,y : eor.w #$FFFF : inc a : sta !ENT_VY,y
    inc !G_SCORE
    lda.w #68 : jsr RecordRuleHit
    stz !G_SCR7 : lda !G_SCR3 : ldy !G_SCR4 : jsr SpawnVfxBurst
    brl .gt_8b_idone
.gt_8b_jnx:
    inx : inx : cpx.w #32 : beq + : jmp .gt_8b_j : +
.gt_8b_idone:
    ldx !G_SCR2
.gt_8b_inx:
    inx : inx : cpx.w #32 : beq + : jmp .gt_8b_i : +

    ; ---- 8c. Player vs Entities ----
    ; Precompute has_static_cls
    stz !G_HAS_STATIC
    lda !EC_ENABLED : beq + : lda !EC_AI : cmp.w #$0006 : bne + : lda.w #$0001 : sta !G_HAS_STATIC : +
    ldy.w #!EC_STRIDE
    lda !EC_ENABLED,y : beq + : lda !EC_AI,y : cmp.w #$0006 : bne + : lda.w #$0001 : sta !G_HAS_STATIC : +

    lda !G_PX : xba : and.w #$00FF : sta !G_SCR0  ; px
    lda !G_PY : xba : and.w #$00FF : sta !G_SCR1  ; py
    ldx.w #$0000
.gt_8c_lp:
    lda !ENT_ACTIVE,x : bne + : jmp .gt_8c_nx : +
    lda !ENT_X,x : xba : and.w #$00FF : sta !G_SCR3  ; ex
    lda !G_SCR0 : sec : sbc !G_SCR3 : clc : adc.w #12 : cmp.w #25 : bcc + : jmp .gt_8c_nx : +
    lda !ENT_Y,x : xba : and.w #$00FF : sta !G_SCR4  ; ey
    lda !G_SCR1 : sec : sbc !G_SCR4 : clc : adc.w #12 : cmp.w #25 : bcc + : jmp .gt_8c_nx : +

    lda !ENT_CLS,x : beq + : ldy.w #!EC_STRIDE : brl ++ : + : ldy.w #$0000 : ++
    lda !EC_ON_TOUCH,y
    cmp.w #$0001 : beq + : jmp .gt_8c_t3 : +
    ; ON_TOUCH_SCORE (66)
    stz !ENT_ACTIVE,x
    inc !G_SCORE
    lda.w #66 : jsr RecordRuleHit
    lda.w #$0001 : sta !G_SCR7 : lda !G_SCR3 : ldy !G_SCR4 : jsr SpawnVfxBurst
    brl .gt_8c_nx
.gt_8c_t3:
    cmp.w #$0003 : beq + : jmp .gt_8c_t2 : +
    ; ON_TOUCH_BOUNCE (68)
    lda !ENT_VY,x : bpl + : eor.w #$FFFF : inc a : +
    cmp.w #$0200 : bcs + : lda.w #$0200 : +
    eor.w #$FFFF : inc a : sta !ENT_VY,x          ; -max(|vy|, 0x0200)
    lda !G_SCR3 : sec : sbc !G_SCR0             ; ex - px (signed)
    asl : asl : asl : asl                       ; << 4
    eor.w #$8000
    cmp.w #$8280 : bcc + : lda.w #$8280 : +
    cmp.w #$7D80 : bcs + : lda.w #$7D80 : +
    eor.w #$8000 : sta !ENT_VX,x
    lda !G_PY : sec : sbc.w #$0E00
    cmp.w #!Y_MIN : bcs + : lda.w #!Y_MIN : +
    sta !ENT_Y,x
    lda.w #68 : jsr RecordRuleHit
    lda !G_HAS_STATIC : beq + : jmp .gt_8c_nx : +
    inc !G_SCORE
    brl .gt_8c_nx
.gt_8c_t2:
    cmp.w #$0002 : beq + : jmp .gt_8c_nx : +
    ; ON_TOUCH_HURT (67) / Shield (29)
    lda !G_SHLD_TMR : bne + : jmp .gt_8c_hurt : +
    stz !ENT_ACTIVE,x
    inc !G_SCORE
    lda.w #29 : jsr RecordRuleHit
    lda.w #$0001 : sta !G_SCR7 : lda !G_SCR3 : ldy !G_SCR4 : jsr SpawnVfxBurst
    brl .gt_8c_nx
.gt_8c_hurt:
    lda !G_INVULN : ora !G_DASH_TMR : beq + : jmp .gt_8c_nx : +
    lda !G_HP : beq + : dec !G_HP : +
    lda.w #45 : sta !G_INVULN
    lda.w #67 : jsr RecordRuleHit
    phy
    lda.w #$0002 : sta !G_SCR7 : lda !G_SCR0 : ldy !G_SCR1 : jsr SpawnVfxBurst
    ply
    lda !EC_AI,y : cmp.w #$0006 : bne + : jmp .gt_8c_nx : +
    stz !ENT_ACTIVE,x
.gt_8c_nx:
    inx : inx : cpx.w #32 : beq + : jmp .gt_8c_lp : +

    ; ---- 8d. Player vs Enemy Bullets ----
    ldx.w #$0000
.gt_8d_lp:
    lda !EBUL_ACTIVE,x : bne + : jmp .gt_8d_nx : +
    lda !EBUL_X,x : xba : and.w #$00FF : sec : sbc !G_SCR0 : clc : adc.w #5 : cmp.w #19 : bcc + : jmp .gt_8d_nx : +
    lda !EBUL_Y,x : xba : and.w #$00FF : sec : sbc !G_SCR1 : clc : adc.w #5 : cmp.w #19 : bcc + : jmp .gt_8d_nx : +
    stz !EBUL_ACTIVE,x
    lda !G_SHLD_TMR : ora !G_INVULN : ora !G_DASH_TMR : beq + : jmp .gt_8d_nx : +
    lda !G_HP : beq + : dec !G_HP : +
    lda.w #45 : sta !G_INVULN
    lda.w #67 : jsr RecordRuleHit
    lda.w #$0002 : sta !G_SCR7 : lda !G_SCR0 : ldy !G_SCR1 : jsr SpawnVfxBurst
.gt_8d_nx:
    inx : inx : cpx.w #24 : beq + : jmp .gt_8d_lp : +

    ; ---- 9. Win / Lose Goal Check ----
    lda !G_HP : beq + : jmp .gt_chk_win : +
    lda.w #$0002 : sta !G_STATUS
    brl .gt_finish
.gt_chk_win:
    lda !CFG_GOAL
    beq + : jmp .gt_g1 : +
    lda !G_SCORE : cmp.w #10 : bcs + : jmp .gt_finish : +
    lda.w #$0001 : sta !G_STATUS : brl .gt_finish
.gt_g1:
    cmp.w #$0001 : beq + : jmp .gt_g2 : +
    lda !G_SCORE : cmp.w #20 : bcs + : jmp .gt_finish : +
    lda.w #$0001 : sta !G_STATUS : brl .gt_finish
.gt_g2:
    cmp.w #$0002 : beq + : jmp .gt_g3 : +
    lda !G_FRAME : cmp.w #900 : bcs + : jmp .gt_finish : +
    lda.w #$0001 : sta !G_STATUS : brl .gt_finish
.gt_g3:
    ; GOAL_CLEAR_ALL
    stz !G_SCR0              ; has_grid
    lda !EC_ENABLED : beq + : lda !EC_SPAWN : cmp.w #$0003 : bne + : lda.w #$0001 : sta !G_SCR0 : +
    ldy.w #!EC_STRIDE
    lda !EC_ENABLED,y : beq + : lda !EC_SPAWN,y : cmp.w #$0003 : bne + : lda.w #$0001 : sta !G_SCR0 : +
    lda !G_SCR0 : bne + : jmp .gt_g3_sc : +
    ldx.w #$0000
.gt_g3_lp:
    lda !ENT_ACTIVE,x : bne + : jmp .gt_g3_nx : +
    lda !ENT_CLS,x : beq + : ldy.w #!EC_STRIDE : brl ++ : + : ldy.w #$0000 : ++
    lda !EC_SPAWN,y : cmp.w #$0003 : bne + : jmp .gt_finish : +  ; still has active grid ent!
.gt_g3_nx:
    inx : inx : cpx.w #32 : beq + : jmp .gt_g3_lp : +
    lda.w #$0001 : sta !G_STATUS : brl .gt_finish
.gt_g3_sc:
    lda !G_SCORE : cmp.w #10 : bcs + : jmp .gt_finish : +
    lda.w #$0001 : sta !G_STATUS

.gt_finish:
    jsr PackSnapshot
    rts

; ============================================================================
; PackSnapshot: Write exact 412-byte ref_arcade.py snapshot_bytes() to $7E:1800
; ============================================================================
PackSnapshot:
    rep #$30
    lda !G_FRAME    : sta !SNAP_BUF+0
    lda !G_SCORE    : sta !SNAP_BUF+2
    lda !G_PX       : sta !SNAP_BUF+4
    lda !G_PY       : sta !SNAP_BUF+6
    lda !G_RNG      : sta !SNAP_BUF+8
    sep #$20
    lda !G_HP       : sta !SNAP_BUF+10
    lda !G_STATUS   : sta !SNAP_BUF+11
    lda !G_INVULN   : sta !SNAP_BUF+12
    lda !G_ACT_CD   : sta !SNAP_BUF+13
    lda !G_DASH_TMR : sta !SNAP_BUF+14
    lda !G_SHLD_TMR : sta !SNAP_BUF+15
    lda !G_PANG     : sta !SNAP_BUF+16
    lda !G_ONGROUND : sta !SNAP_BUF+17
    rep #$20
    lda !G_PVY      : sta !SNAP_BUF+18
    lda !G_SPAWN_T0 : sta !SNAP_BUF+20
    lda !G_SPAWN_T1 : sta !SNAP_BUF+22

    ; 16 entities x 13 bytes (<BBHHhhHB) -> $1818..$18E7
    ldx.w #$0000               ; slot*2
    ldy.w #24                  ; byte offset into !SNAP_BUF
.ps_e:
    sep #$20
    lda !ENT_ACTIVE,x : sta !SNAP_BUF+0,y
    lda !ENT_CLS,x    : sta !SNAP_BUF+1,y
    rep #$20
    lda !ENT_X,x      : sta !SNAP_BUF+2,y
    lda !ENT_Y,x      : sta !SNAP_BUF+4,y
    lda !ENT_VX,x     : sta !SNAP_BUF+6,y
    lda !ENT_VY,x     : sta !SNAP_BUF+8,y
    lda !ENT_AGE,x    : sta !SNAP_BUF+10,y
    sep #$20
    lda !ENT_FIRECD,x : sta !SNAP_BUF+12,y
    rep #$20
    tya : clc : adc.w #13 : tay
    inx : inx : cpx.w #32 : bne .ps_e

    ; 8 player bullets x 9 bytes (<BHHhh) -> $18E8..$192F
    ldx.w #$0000
.ps_pb:
    sep #$20
    lda !PBUL_ACTIVE,x : sta !SNAP_BUF+0,y
    rep #$20
    lda !PBUL_X,x      : sta !SNAP_BUF+1,y
    lda !PBUL_Y,x      : sta !SNAP_BUF+3,y
    lda !PBUL_VX,x     : sta !SNAP_BUF+5,y
    lda !PBUL_VY,x     : sta !SNAP_BUF+7,y
    tya : clc : adc.w #9 : tay
    inx : inx : cpx.w #16 : bne .ps_pb

    ; 12 enemy bullets x 9 bytes (<BHHhh) -> $1930..$199B
    ldx.w #$0000
.ps_eb:
    sep #$20
    lda !EBUL_ACTIVE,x : sta !SNAP_BUF+0,y
    rep #$20
    lda !EBUL_X,x      : sta !SNAP_BUF+1,y
    lda !EBUL_Y,x      : sta !SNAP_BUF+3,y
    lda !EBUL_VX,x     : sta !SNAP_BUF+5,y
    lda !EBUL_VY,x     : sta !SNAP_BUF+7,y
    tya : clc : adc.w #9 : tay
    inx : inx : cpx.w #24 : bne .ps_eb
    rts
