; ============================================================================
; SPLATAMARI — SuperFX GSU-2 (21.47 MHz) Dynamic 3DGS Rolling & Absorption Core
; ============================================================================
; Reuses proven Stage 5 Stamp Rasterizer (Blocks 2, 9+R01, 10, 11) and adds:
;   - Block 0 ($01:8000): GsuMain (LUT copy, dirty clear, bucket clear, init)
;   - Block 3 ($01:8600): GsuBallUpdate (init 224-splat core + 3D rolling R + orthonormalize)
;   - Block 4 ($01:8800): GsuBallAbsorb (R^T transform + append 48-splat junk cluster into SRAM)
; ============================================================================

; ---- Cart SRAM Variables ($70:0000..$70:01FF, RAMBR = $00) ----
!V_DPITCH    = $0000    ; signed delta pitch angle (0..255 mod) from 65816 dz
!V_DROLL     = $0002    ; signed delta roll angle (0..255 mod) from 65816 dx
!V_CAMDIST   = $0004    ; camera distance (grows slightly as ball grows)
!V_BALL_CNT  = $0006    ; active splat count in !VFX_BUF (224..900)
!V_BALL_WR   = $0008    ; circular write index in !VFX_BUF (0..899)
!V_BALL_INIT = $000A    ; 0 -> init core ball + identity R, 1 -> running
!V_VISCNT    = $000C
!V_R00       = $000E
!V_R01       = $0010
!V_R02       = $0012
!V_R10       = $0014
!V_R11       = $0016
!V_R12       = $0018
!V_R20       = $001A
!V_R21       = $001C
!V_R22       = $001E
!V_CAM_REL   = $0020
!V_SPLAT_RAD = $0022
!V_COL_OP    = $0024
!V_SPLAT_IDX = $0026
!V_PROJ_PTR  = $0028
!V_ZIDX      = $002A
!V_SX_BIAS   = $002C
!V_RPX       = $002E
!V_SPLCUR    = $0030
!V_BUCKET    = $0032
!V_NEXT      = $0034
!V_OX        = $0036
!V_OY        = $0038
!V_X0        = $003A
!V_SPAN_W    = $003C
!V_SPAN_H    = $003E
!V_GSTEP     = $0040
!V_BX_OFF    = $0042
!V_QUAD_CNT  = $0044
!V_REM       = $0046
!V_RMODE     = $0048    ; 0 = Full Gaussian, 1 = Point Cloud (X toggle)
!V_BAYER_DUP = $0050

; ---- Splatamari Absorption Parameters ($70:0070..$70:008E) ----
!V_ABSORB_EN  = $0070   ; 1 iff 65816 queued a pickup absorption this frame
!V_ABSORB_PTR = $0072   ; ROM offset in Bank $42 ($0C00 + type*576)
!V_ABSORB_CNT = $0074   ; splats to append (48)
!V_ABSORB_CX  = $0076   ; world-space contact offset X (Q1.14)
!V_ABSORB_CY  = $0078   ; world-space contact offset Y (Q1.14)
!V_ABSORB_CZ  = $007A   ; world-space contact offset Z (Q1.14)
!V_VFX_NACT   = $007C   ; active splat count for GsuXformSram
!V_VFX_PTR    = $007E   ; cursor in !VFX_BUF
!V_NORM_CNT   = $0080   ; frame counter for periodic orthonormalization

; ---- Shared Dirty Bounds & Speedup State ($70:0090..$70:00C6) ----
!V_INVZ_RDY  = $0090
!V_MIN_Z     = $0092
!V_MAX_Z     = $0094
!V_MIN_TX    = $0096
!V_MAX_TX    = $0098
!V_MIN_TY    = $009A
!V_MAX_TY    = $009C
!V_X_MM      = $009E
!V_Y_MM      = $00A0
!V_Z_MM      = $00A2
!V_TH_BX     = $00A6
!V_SPAN_EN   = $00A8
!V_TH_OP     = $00AA
!V_SX        = $00AC
!V_TH_ROW    = $00AE
!V_ROW_ID    = $00B0
!V_WL        = $00B2
!V_G_RIGHT   = $00B4
!V_SOLID_W   = $00BA
!V_MAX_R     = $00BC
!V_END_BKT   = $00BE

!BUCKET_HEAD  = $0200
!FB_BASE      = $0400
!PROJ_BASE    = $5800
!VFX_BUF      = $9400   ; up to 900 x 12B = 10,800B ($9400..$BE2F)
!INV_Z_SRAM   = $F400
!SIN_LUT_SRAM = $F800

!LUT_BANK     = $41
!ASSET_BANK   = $42
!SIN_LUT      = $0000
!INV_Z_LUT    = $0200
!GAUSS_OFF    = $0400
!THRESH_LUT   = $3000
!R_META_OFF   = $3820
!SPAN_PACKED  = $4000
!STAMP_OP_OFF = $7000

!MAX_BALL_SPLATS = 768
!CORE_BALL_SPLATS = 192
!PICKUP_SPLATS    = 96
!V_WPK_CNT        = $00CE   ; 0..4 visible world-space 3DGS pickups this frame
!V_WPK_TAB        = $00D0   ; 4 x 8B: (rom_off, cam_ox, cam_oy, cam_oz)
!V_WPK_CUR        = $00F0   ; table cursor
!V_WPK_OX         = $00F2
!V_WPK_OY         = $00F4
!V_WPK_OZ         = $00F6   ; cam_oz + V_CAM_REL
!V_WPK_REM        = $00F8

; ============================================================================
; BLOCK 0 ($01:8000): GsuMain — One-time LUT copy, Dirty Clear, Bucket Clear
; ============================================================================
org $018000
arch superfx

GsuMain:
    cache
    ibt r0, #$00
    ramb
    cmode
    ibt r0, #!LUT_BANK
    romb

    ; 1. One-time copy of INV_Z_LUT ($F400) & SIN_LUT ($F800) -> SRAM
    lms r0, (!V_INVZ_RDY)
    moves r0, r0
    bne .invz_ready : nop
    iwt r14, #!INV_Z_LUT
    iwt r3, #!INV_Z_SRAM
    iwt r12, #256
    move r13, r15
.copy_invz:
    getb : inc r14 : getbh : inc r14
    stw (r3) : inc r3 : inc r3
    loop : nop
    iwt r14, #!SIN_LUT
    iwt r3, #!SIN_LUT_SRAM
    iwt r12, #256
    move r13, r15
.copy_sin:
    getb : inc r14 : getbh : inc r14
    stw (r3) : inc r3 : inc r3
    loop : nop
    ibt r0, #1
    sms (!V_INVZ_RDY), r0
.invz_ready:

    ; 2. Dirty 2D tile-box clear of 224x192 4bpp framebuffer (24 tiles/col = $0300 B/col, 32 B/tile)
    lms r1, (!V_MIN_TX)
    lms r2, (!V_MAX_TX)
    from r2 : sub r1
    bmi .clr_fb_done : nop
    inc r0
    move r4, r0
    lms r5, (!V_MIN_TY)
    lms r6, (!V_MAX_TY)
    from r6 : sub r5
    bmi .clr_fb_done : nop
    inc r0
    add r0 : add r0
    move r7, r0
    from r5 : add r5 : add r0 : add r0 : add r0 : add r0
    move r5, r0
    from r1 : lob : swap : move r3, r0 : add r3 : add r3
    iwt r3, #!FB_BASE
    add r3 : add r5
    move r8, r0
    iwt r9, #$0300
    ibt r0, #$00
.clr_col_lp:
    move r3, r8
    move r12, r7
    move r13, r15
.clr_fb:
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    loop : nop
    with r8 : add r9
    dec r4
    bne .clr_col_lp : nop
.clr_fb_done:

    ; 3. Clear BUCKET_HEAD[0..255] to $FFFF
    iwt r3, #!BUCKET_HEAD
    ibt r12, #64
    ibt r0, #$FF
    move r13, r15
.clr_bkt:
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    loop : nop

    ; 4. Init per-frame projection state
    lms r0, (!V_CAMDIST)
    iwt r3, #8192
    sub r3
    sms (!V_CAM_REL), r0

    ibt r0, #$00
    sms (!V_VISCNT), r0
    sms (!V_SPLAT_IDX), r0
    sms (!V_SOLID_W), r0
    ibt r0, #$01
    sms (!V_MAX_R), r0
    iwt r0, #$00FF
    sms (!V_X_MM), r0
    sms (!V_Y_MM), r0
    sms (!V_Z_MM), r0
    iwt r0, #!PROJ_BASE
    sms (!V_PROJ_PTR), r0
    iwt r0, #!VFX_BUF
    sms (!V_VFX_PTR), r0

    iwt r15, #GsuBallUpdate : nop

assert pc() <= $018200, "Block 0 exceeded 512B!"

; ============================================================================
; BLOCK 3 ($01:8600): GsuBallUpdate — Init Core Ball + Incremental 3D Rolling R
; ============================================================================
org $018600

GsuBallUpdate:
    cache
    lms r0, (!V_BALL_INIT)
    moves r0, r0
    bne .ball_ready : nop

    ; Copy 224-splat Core Ball (1,344 words) from Bank $42:$0000 -> SRAM !VFX_BUF
    ibt r0, #!ASSET_BANK : romb
    iwt r14, #$0000
    iwt r3, #!VFX_BUF
    iwt r12, #1152
    move r13, r15
.cp_core:
    getb : inc r14 : getbh : inc r14
    stw (r3) : inc r3 : inc r3
    loop : nop
    ibt r0, #!LUT_BANK : romb

    iwt r0, #!CORE_BALL_SPLATS
    sms (!V_BALL_CNT), r0
    sms (!V_BALL_WR), r0

    ; Identity 3x3 rotation matrix R in Q0.15 ($7FFF = +1.0)
    iwt r1, #$7FFF
    ibt r0, #$00
    sms (!V_R00), r1 : sms (!V_R01), r0 : sms (!V_R02), r0
    sms (!V_R10), r0 : sms (!V_R11), r1 : sms (!V_R12), r0
    sms (!V_R20), r0 : sms (!V_R21), r0 : sms (!V_R22), r1
    ibt r0, #1
    sms (!V_BALL_INIT), r0

.ball_ready:
    ; --- A. Apply incremental pitch (Rx around X-axis: updates rows 1 & 2 of R) ---
    lms r1, (!V_DPITCH)
    moves r1, r1
    beq .no_pitch : nop
    iwt r3, #$00FF
    from r1 : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4
    to r7 : ldw (r4)        ; R7 = s = sin(dpitch)
    iwt r2, #64
    from r1 : add r2 : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4
    to r8 : ldw (r4)        ; R8 = c = cos(dpitch)

    ; For col j = 0,1,2: r1j' = c*r1j - s*r2j, r2j' = s*r1j + c*r2j
    iwt r3, #!V_R10
    iwt r4, #!V_R20
    ibt r12, #3
    move r13, r15
.lp_rx:
    to r9  : ldw (r3)       ; r1j
    to r10 : ldw (r4)       ; r2j
    move r6, r8 : from r9  : fmult : rol : move r1, r0
    move r6, r7 : from r10 : fmult : rol : from r1 : sub r0 : stw (r3)
    move r6, r7 : from r9  : fmult : rol : move r1, r0
    move r6, r8 : from r10 : fmult : rol : from r1 : add r0 : stw (r4)
    inc r3 : inc r3 : inc r4 : inc r4
    loop : nop
.no_pitch:

    ; --- B. Apply incremental roll (Rz around Z-axis: updates rows 0 & 1 of R) ---
    lms r1, (!V_DROLL)
    moves r1, r1
    beq .no_roll : nop
    iwt r3, #$00FF
    from r1 : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4
    to r7 : ldw (r4)        ; R7 = s = sin(droll)
    iwt r2, #64
    from r1 : add r2 : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4
    to r8 : ldw (r4)        ; R8 = c = cos(droll)

    ; Clockwise Z-roll when moving right (+droll): r0j' = c*r0j + s*r1j, r1j' = -s*r0j + c*r1j
    iwt r3, #!V_R00
    iwt r4, #!V_R10
    ibt r12, #3
    move r13, r15
.lp_rz:
    to r9  : ldw (r3)       ; r0j
    to r10 : ldw (r4)       ; r1j
    move r6, r8 : from r9  : fmult : rol : move r1, r0
    move r6, r7 : from r10 : fmult : rol : from r1 : add r0 : stw (r3)
    move r6, r8 : from r10 : fmult : rol : move r1, r0
    move r6, r7 : from r9  : fmult : rol : from r1 : sub r0 : stw (r4)
    inc r3 : inc r3 : inc r4 : inc r4
    loop : nop
.no_roll:

    ; Jump to Block 5 (Orthonormalize R) or Block 4 (Absorb)
    iwt r15, #GsuOrthonorm : nop

assert pc() <= $018800, "Block 3 exceeded 512B!"

; ============================================================================
; BLOCK 4 ($01:8800): GsuBallAbsorb — Transform 48-splat junk by R^T -> SRAM
; ============================================================================
org $018800

GsuBallAbsorb:
    cache
    lms r0, (!V_ABSORB_EN)
    moves r0, r0
    bne .do_absorb : nop
    lms r0, (!V_BALL_CNT)
    sms (!V_VFX_NACT), r0
    iwt r15, #GsuXformSram : nop

.do_absorb:
    ibt r0, #$00
    sms (!V_ABSORB_EN), r0
    ibt r0, #!ASSET_BANK : romb
    lms r14, (!V_ABSORB_PTR)
    lms r12, (!V_ABSORB_CNT)

.abs_lp:
    ; Compute SRAM dest ptr R11 = !VFX_BUF + V_BALL_WR * 12
    lms r1, (!V_BALL_WR)
    from r1 : add r1 : add r0          ; *4
    move r2, r0
    add r2 : add r2                    ; *12
    iwt r3, #!VFX_BUF : to r11 : add r3

    ; Read px, py, pz from Bank $42 and add world contact offset (CX, CY, CZ)
    to r7 : getb : inc r14 : with r7 : getbh : inc r14
    lms r0, (!V_ABSORB_CX) : with r7 : add r0
    to r8 : getb : inc r14 : with r8 : getbh : inc r14
    lms r0, (!V_ABSORB_CY) : with r8 : add r0
    to r9 : getb : inc r14 : with r9 : getbh : inc r14
    lms r0, (!V_ABSORB_CZ) : with r9 : add r0

    ; lx = fmult_rol(wx,R00) + fmult_rol(wy,R10) + fmult_rol(wz,R20)
    lms r6, (!V_R00) : from r7 : fmult : rol : move r3, r0
    lms r6, (!V_R10) : from r8 : fmult : rol : with r3 : add r0
    lms r6, (!V_R20) : from r9 : fmult : rol : with r3 : add r0
    from r3 : stw (r11) : inc r11 : inc r11

    ; ly = fmult_rol(wx,R01) + fmult_rol(wy,R11) + fmult_rol(wz,R21)
    lms r6, (!V_R01) : from r7 : fmult : rol : move r3, r0
    lms r6, (!V_R11) : from r8 : fmult : rol : with r3 : add r0
    lms r6, (!V_R21) : from r9 : fmult : rol : with r3 : add r0
    from r3 : stw (r11) : inc r11 : inc r11

    ; lz = fmult_rol(wx,R02) + fmult_rol(wy,R12) + fmult_rol(wz,R22)
    lms r6, (!V_R02) : from r7 : fmult : rol : move r3, r0
    lms r6, (!V_R12) : from r8 : fmult : rol : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : rol : with r3 : add r0
    from r3 : stw (r11) : inc r11 : inc r11

    ; Copy rad, col_op, splat_idx verbatim (3 words)
    getb : inc r14 : getbh : inc r14 : stw (r11) : inc r11 : inc r11
    getb : inc r14 : getbh : inc r14 : stw (r11) : inc r11 : inc r11
    getb : inc r14 : getbh : inc r14 : stw (r11) : inc r11 : inc r11

    ; Advance V_BALL_WR (wrap at MAX_BALL_SPLATS) & grow V_BALL_CNT up to MAX_BALL_SPLATS
    lms r0, (!V_BALL_WR) : inc r0
    iwt r1, #!MAX_BALL_SPLATS : cmp r1 : blt .wr_ok : nop
    ibt r0, #$00
.wr_ok:
    sms (!V_BALL_WR), r0

    lms r0, (!V_BALL_CNT)
    cmp r1 : bge .cnt_cap : nop
    inc r0 : sms (!V_BALL_CNT), r0
.cnt_cap:
    dec r12
    beq .abs_done : nop
    iwt r15, #.abs_lp : nop

.abs_done:
    ibt r0, #!LUT_BANK : romb
    lms r0, (!V_BALL_CNT)
    sms (!V_VFX_NACT), r0
    iwt r15, #GsuXformSram : nop

assert pc() <= $018A00, "Block 4 exceeded 512B!"

; ============================================================================
; BLOCK 5 ($01:8A00): GsuOrthonorm — 1-step Newton-Raphson R re-orthonormalize
; Runs every 8th frame so Q0.15 rounding never stretches or shrinks the ball!
; ============================================================================
org $018A00

GsuOrthonorm:
    cache
    lms r0, (!V_NORM_CNT) : inc r0 : sms (!V_NORM_CNT), r0
    and #7 : beq .do_norm : nop
    iwt r15, #GsuBallAbsorb : nop

.do_norm:
    ; Normalize Row 0: dot = r00^2 + r01^2 + r02^2; sc = 32767 + ((32767 - dot) >> 1)
    lms r7, (!V_R00) : lms r8, (!V_R01) : lms r9, (!V_R02)
    move r6, r7 : from r7 : fmult : rol : move r3, r0
    move r6, r8 : from r8 : fmult : rol : with r3 : add r0
    move r6, r9 : from r9 : fmult : rol : with r3 : add r0
    iwt r1, #$7FFF : from r1 : sub r3 : asr : add r1 : move r6, r0
    from r7 : fmult : rol : move r7, r0 : sms (!V_R00), r0
    from r8 : fmult : rol : move r8, r0 : sms (!V_R01), r0
    from r9 : fmult : rol : move r9, r0 : sms (!V_R02), r0

    ; Orthogonalize Row 1 against Row 0: d = dot(r0, r1); r1 -= d*r0
    lms r10, (!V_R10) : lms r11, (!V_R11) : lms r12, (!V_R12)
    move r6, r7 : from r10 : fmult : rol : move r3, r0
    move r6, r8 : from r11 : fmult : rol : with r3 : add r0
    move r6, r9 : from r12 : fmult : rol : with r3 : add r0
    move r6, r3
    from r7 : fmult : rol : from r10 : sub r0 : move r10, r0
    from r8 : fmult : rol : from r11 : sub r0 : move r11, r0
    from r9 : fmult : rol : from r12 : sub r0 : move r12, r0

    ; Normalize Row 1
    move r6, r10 : from r10 : fmult : rol : move r3, r0
    move r6, r11 : from r11 : fmult : rol : with r3 : add r0
    move r6, r12 : from r12 : fmult : rol : with r3 : add r0
    iwt r1, #$7FFF : from r1 : sub r3 : asr : add r1 : move r6, r0
    from r10 : fmult : rol : move r10, r0 : sms (!V_R10), r0
    from r11 : fmult : rol : move r11, r0 : sms (!V_R11), r0
    from r12 : fmult : rol : move r12, r0 : sms (!V_R12), r0

    ; Row 2 = cross(Row 0, Row 1)
    ; r20 = r01*r12 - r02*r11
    move r6, r8  : from r12 : fmult : rol : move r3, r0
    move r6, r9  : from r11 : fmult : rol : from r3 : sub r0 : sms (!V_R20), r0
    ; r21 = r02*r10 - r00*r12
    move r6, r9  : from r10 : fmult : rol : move r3, r0
    move r6, r7  : from r12 : fmult : rol : from r3 : sub r0 : sms (!V_R21), r0
    ; r22 = r00*r11 - r01*r10
    move r6, r7  : from r11 : fmult : rol : move r3, r0
    move r6, r8  : from r10 : fmult : rol : from r3 : sub r0 : sms (!V_R22), r0

    iwt r15, #GsuBallAbsorb : nop

assert pc() <= $018C00, "Block 5 exceeded 512B!"

; ============================================================================
; BLOCK 6 ($01:8C00): GsuXformWorldPickups — Project up to 4 real 3DGS floor
; pickups directly into the shared !PROJ_BASE & !BUCKET_HEAD depth buckets!
; Zero 3x3 multiplies (upright floor relics: vx=(px>>1)+ox, vy=(py>>1)+oy)!
; ============================================================================
org $018C00

GsuXformWorldPickups:
    cache
    lms r0, (!V_WPK_CNT)
    moves r0, r0
    bne .wpk_go : nop
    iwt r15, #GsuFinalize : nop

.wpk_go:
    sms (!V_WPK_REM), r0
    iwt r0, #!V_WPK_TAB
    sms (!V_WPK_CUR), r0
    lms r11, (!V_PROJ_PTR)
    ibt r0, #!ASSET_BANK : romb

.wpk_item_lp:
    lms r3, (!V_WPK_CUR)
    to r14 : ldw (r3) : inc r3 : inc r3 ; R14 = ROM offset in Bank $42
    ldw (r3) : inc r3 : inc r3 : sms (!V_WPK_OX), r0
    ldw (r3) : inc r3 : inc r3 : sms (!V_WPK_OY), r0
    ldw (r3) : inc r3 : inc r3
    lms r1, (!V_CAM_REL) : add r1 : sms (!V_WPK_OZ), r0
    sms (!V_WPK_CUR), r3
    iwt r12, #!PICKUP_SPLATS

.wpk_spl_lp:
    ; Read 12B splat from ROM Bank $42: px, py, pz, rad, col_op, sidx
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    getb : inc r14 : getbh : inc r14 : sms (!V_COL_OP), r0
    getb : inc r14 : getbh : inc r14 : sms (!V_SPLAT_IDX), r0

    ; vz_rel = (pz >> 1) + cam_oz + cam_rel (matches GsuXformSram Q0.15 >>1 scale!)
    from r9 : asr : lms r3, (!V_WPK_OZ) : add r3
    bpl .wpk_zok : nop
    iwt r15, #.wpk_next : nop
.wpk_zok:
    add r0 : hib : sms (!V_ZIDX), r0
    add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)

    ; r_px = clamp(fmult(rad, inv_z), 1, 15) -> R5
    move r6, r4 : from r10 : fmult
    ibt r3, #1 : cmp r3 : bge .wpk_r1 : nop
    ibt r0, #1
.wpk_r1:
    ibt r3, #15 : cmp r3 : blt .wpk_r2 : nop
    ibt r0, #15
.wpk_r2:
    move r5, r0

    ; sx = 112 + fmult((px >> 1) + ox, inv_z)
    from r7 : asr : lms r3, (!V_WPK_OX) : add r3
    move r6, r4 : fmult : ibt r3, #112 : add r3
    to r3 : add r5 : bpl .wpk_xlo : nop
    iwt r15, #.wpk_next : nop
.wpk_xlo:
    to r3 : sub r5 : iwt r1, #224 : from r3 : cmp r1 : blt .wpk_xhi : nop
    iwt r15, #.wpk_next : nop
.wpk_xhi:
    move r2, r0

    ; sy = 96 - fmult((py >> 1) + oy, inv_z)
    from r8 : asr : lms r3, (!V_WPK_OY) : add r3
    move r6, r4 : fmult : ibt r3, #96 : from r3 : sub r0
    to r3 : add r5 : bpl .wpk_ylo : nop
    iwt r15, #.wpk_next : nop
.wpk_ylo:
    to r3 : sub r5 : iwt r1, #192 : from r3 : cmp r1 : blt .wpk_yhi : nop
    iwt r15, #.wpk_next : nop
.wpk_yhi:
    move r10, r0

    ; Update dirty bounds + V_MAX_R
    ibt r1, #16 : with r2 : add r1 : with r10 : add r1
    lms r4, (!V_X_MM)
    from r4 : to r1 : lob : from r2 : cmp r1 : bge .wpk_nx0 : nop
    from r4 : hib : swap : to r4 : or r2 : sms (!V_X_MM), r4
.wpk_nx0:
    from r4 : to r1 : hib : from r2 : cmp r1 : blt .wpk_nx1 : nop
    from r2 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_X_MM), r4
.wpk_nx1:
    lms r4, (!V_Y_MM)
    from r4 : to r1 : lob : from r10 : cmp r1 : bge .wpk_ny0 : nop
    from r4 : hib : swap : to r4 : or r10 : sms (!V_Y_MM), r4
.wpk_ny0:
    from r4 : to r1 : hib : from r10 : cmp r1 : blt .wpk_ny1 : nop
    from r10 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_Y_MM), r4
.wpk_ny1:
    lms r1, (!V_MAX_R) : from r5 : cmp r1 : blt .wpk_nr1 : nop
    sms (!V_MAX_R), r5
.wpk_nr1:

    ; Emit 8B projected splat into shared !PROJ_BASE & !BUCKET_HEAD[z_idx]
    move r3, r11
    from r10 : swap : or r2 : stw (r3) : inc r3 : inc r3
    lms r0, (!V_COL_OP) : move r4, r0
    swap : iwt r1, #$FF00 : and r1 : or r5 : stw (r3) : inc r3 : inc r3
    lms r0, (!V_SPLAT_IDX) : and #15 : swap
    to r1 : from r4 : hib : or r1 : stw (r3) : inc r3 : inc r3
    lms r6, (!V_ZIDX) : from r6 : add r6
    iwt r1, #!BUCKET_HEAD : to r4 : add r1
    ldw (r4) : stw (r3) : inc r3 : inc r3
    from r11 : stw (r4)
    move r11, r3

.wpk_next:
    dec r12
    beq .wpk_item_done : nop
    iwt r15, #.wpk_spl_lp : nop

.wpk_item_done:
    lms r0, (!V_WPK_REM) : dec r0 : sms (!V_WPK_REM), r0
    beq .wpk_all_done : nop
    iwt r15, #.wpk_item_lp : nop

.wpk_all_done:
    sms (!V_PROJ_PTR), r11
    ibt r0, #!LUT_BANK : romb
    iwt r15, #GsuFinalize : nop

assert pc() <= $018E00, "Block 6 exceeded 512B!"

; Include proven Stage 5 Blocks 2, 9 (+R01), 10, 11
incsrc "gsu_raster_core.inc"
