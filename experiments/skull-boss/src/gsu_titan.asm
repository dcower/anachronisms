; ============================================================================
; PHANTOM TITAN — SuperFX GSU-2 Mode 3 208-Color 3DGS Skull Boss + Twin Hands
;   - 420-Splat Sculpted Biomechanical Skull + Articulated 3D Lower Jaw (Block 4)
;   - 160-Splat Twin Independent 3D Clawed Gauntlet Hands in SAME Z-Buffer (Block 5)
;   - Real-Time Sculpted Chiaroscuro + Live 3D Moving Point Light (Open Mouth / Plasma Beam!) (Block 12)
; ============================================================================

; ---- Cart SRAM Variables ($70:0000..$70:01FF) ----
!V_YAW        = $0000
!V_PITCH      = $0002
!V_CAMDIST    = $0004
!V_LIGHT_X    = $0006    ; signed -96..+96: 3D chiaroscuro key light X
!V_LIGHT_Z    = $0008    ; signed -96..+96: 3D chiaroscuro key light Z
!V_JAW_DY     = $000A    ; signed downward jaw drop (0 .. -2400)
!V_VISCNT     = $000C
!V_R00        = $000E
!V_R01        = $0010
!V_R02        = $0012
!V_R10        = $0014
!V_R11        = $0016
!V_R12        = $0018
!V_R20        = $001A
!V_R21        = $001C
!V_R22        = $001E
!V_CAM_REL    = $0020
!V_COL_OP     = $0024
!V_SPLAT_IDX  = $0026
!V_PROJ_PTR   = $0028
!V_ZIDX       = $002A
!V_BUCKET     = $0032
!V_NEXT       = $0034
!V_SPAN_W     = $003C
!V_RMODE      = $0048
!V_BOSS_OY    = $0052
!V_BOSS_OZ    = $0054
!V_JAW_DZ     = $0056    ; signed forward jaw swing when roaring (0 .. -900)
!V_Z_MID      = $0058    ; center z_idx of titan head for directional lighting

; Articulated Twin 3D Hands & Real-Time Lighting Controls ($70:00C8..$70:00EF)
!V_HAND_POS   = $00C8    ; 6 words (12B): Left Hand (HX0,HY0,HZ0) + Right Hand (HX1,HY1,HZ1)
!V_HAND_STATE = $00DA    ; 2 words (4B): 0=intact, 1..18<<10=3D shatter, $FFFF=destroyed!
!V_HIT_FLASH  = $00E0    ; 0..6: real-time 3D impact flash boost on front hemisphere
!V_DEATH_TMR  = $00E4    ; 0=alive, else 3D explosion outward strength
!V_PLIGHT_X   = $00E6    ; moving 3D point light X (sx+16: 16..200)
!V_PLIGHT_Y   = $00E8    ; moving 3D point light Y (sy+16: 16..144)
!V_PLIGHT_Z   = $00EA    ; moving 3D point light Z (z_idx)
!V_PLIGHT_P   = $00EC    ; moving 3D point light power (0=off, 16..88)

; ---- Shared Dirty Bounds & Rasterizer State ($70:0090..$70:00BE) ----
!V_INVZ_RDY   = $0090
!V_MIN_Z      = $0092
!V_MAX_Z      = $0094
!V_MIN_TX     = $0096
!V_MAX_TX     = $0098
!V_MIN_TY     = $009A
!V_MAX_TY     = $009C
!V_X_MM       = $009E
!V_Y_MM       = $00A0
!V_Z_MM       = $00A2
!V_TH_ROW     = $00AE
!V_ROW_ID     = $00B0
!V_WL         = $00B2
!V_SOLID_W    = $00BA
!V_MAX_R      = $00BC
!V_END_BKT    = $00BE

!BUCKET_HEAD  = $0200
!FB_BASE      = $0400    ; 184x128 8bpp = $5C00 B ($0400..$5FFF)
!PROJ_BASE    = $6000    ; 640 x 8 B = $1400 B ($6000..$73FF)
!SHAPE_SRAM   = $F300    ; 256 B per-frame 3D->2D ellipse shape LUT!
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


; ============================================================================
; BLOCK 0 ($01:8000): GsuMain — Init LUTs, Dirty Clear, Clear 176 Buckets
; ============================================================================
org $018000
arch superfx

GsuMain:
    cache
    ibt r0, #!LUT_BANK : romb
    ibt r0, #$00 : ramb
    ibt r0, #$00 : cmode

    lms r0, (!V_INVZ_RDY)
    moves r0, r0
    bne .invz_ready : nop

    iwt r14, #!INV_Z_LUT
    iwt r1, #!INV_Z_SRAM
    iwt r12, #256
    iwt r13, #.copy_invz
.copy_invz:
    getb : inc r14 : getbh : inc r14
    stw (r1) : inc r1 : inc r1
    loop : nop

    iwt r14, #!SIN_LUT
    iwt r1, #!SIN_LUT_SRAM
    iwt r12, #256
    iwt r13, #.copy_sin
.copy_sin:
    getb : inc r14 : getbh : inc r14
    stw (r1) : inc r1 : inc r1
    loop : nop

    ibt r0, #$01 : sms (!V_INVZ_RDY), r0

.invz_ready:
    ; Tight 2D dirty tile-box clear of previous 184x128 8bpp framebuffer ($0400 B/col, 64 B/tile)
    lms r1, (!V_MIN_TX)
    lms r2, (!V_MAX_TX)
    from r2 : sub r1 : bmi .clr_fb_done : nop
    inc r0 : move r4, r0
    lms r5, (!V_MIN_TY)
    lms r6, (!V_MAX_TY)
    from r6 : sub r5 : bmi .clr_fb_done : nop
    inc r0 : add r0 : add r0 : add r0 : move r7, r0
    from r5 : add r5 : add r0 : add r0 : add r0 : add r0 : add r0 : move r5, r0
    from r1 : lob : swap : add r0 : add r0
    iwt r3, #!FB_BASE : add r3 : add r5 : move r8, r0
    iwt r9, #$0400 : ibt r0, #$00
.clr_col_lp:
    move r3, r8 : move r12, r7 : move r13, r15
.clr_fb:
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    loop : nop
    with r8 : add r9
    dec r4 : bne .clr_col_lp : nop
.clr_fb_done:

    ; Clear 256 Z-buckets ($FFFF = empty)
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

    ; Compute live V_CAM_REL = (V_CAMDIST - 8192) + V_BOSS_OZ & V_Z_MID!
    lms r0, (!V_CAMDIST)
    iwt r3, #8192
    sub r3
    lms r3, (!V_BOSS_OZ)
    add r3
    sms (!V_CAM_REL), r0
    add r0 : hib : sms (!V_Z_MID), r0

    ibt r0, #$00
    sms (!V_VISCNT), r0
    sms (!V_SOLID_W), r0
    ibt r0, #7
    sms (!V_MAX_R), r0
    iwt r0, #$00FF
    sms (!V_X_MM), r0
    sms (!V_Y_MM), r0
    sms (!V_Z_MM), r0
    iwt r0, #!PROJ_BASE
    sms (!V_PROJ_PTR), r0

    iwt r15, #GsuBuildRotMat : nop

assert pc() <= $018200, "Block 0 exceeded 512B!"


; ============================================================================
; BLOCK 3 ($01:8600): GsuBuildRotMat — Exact 3x3 View Rotation Matrix R
; ============================================================================
org $018600

GsuBuildRotMat:
    cache
    iwt r3, #$00FF
    iwt r2, #64

    lms r1, (!V_YAW)
    from r1 : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4
    to r7 : ldw (r4)
    from r1 : add r2 : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4
    to r8 : ldw (r4)

    lms r1, (!V_PITCH)
    from r1 : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4
    to r9 : ldw (r4)
    from r1 : add r2 : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4
    to r10 : ldw (r4)

    sms (!V_R00), r8
    move r6, r7 : from r9  : fmult : rol : sms (!V_R01), r0
    move r6, r7 : from r10 : fmult : rol : sms (!V_R02), r0

    ibt r0, #0 : sms (!V_R10), r0
    sms (!V_R11), r10
    ibt r0, #0 : sub r9 : sms (!V_R12), r0

    ibt r0, #0 : sub r7 : sms (!V_R20), r0
    move r6, r8 : from r9  : fmult : rol : sms (!V_R21), r0
    move r6, r8 : from r10 : fmult : rol : sms (!V_R22), r0

    iwt r15, #GsuXformHead : nop

assert pc() <= $018800, "Block 3 exceeded 512B!"


; ============================================================================
; BLOCK 4 ($01:8800): GsuXformHead — 340 Skull + 80 Articulated 3D Lower Jaw!
; ============================================================================
org $018800

GsuXformHead:
    cache
    ibt r0, #!ASSET_BANK : romb
    iwt r14, #$0000
    iwt r11, #!PROJ_BASE
    iwt r12, #640

.h_lp:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    getb : inc r14 : getbh : inc r14 : sms (!V_COL_OP), r0
    getb : inc r14 : getbh : inc r14 : sms (!V_SPLAT_IDX), r0

.h_chk_d:
    ; Dramatic 3D outward shatter on boss defeat!
    lms r6, (!V_DEATH_TMR) : moves r6, r6 : beq .h_proj : nop
    from r7 : fmult : add r0 : with r7 : add r0
    from r8 : fmult : add r0 : with r8 : add r0
    from r9 : fmult : add r0 : with r9 : add r0

.h_proj:
    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL) : add r3 : bmi .h_skip_mid : nop
    add r0 : hib : sms (!V_ZIDX), r0
    add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)

    move r6, r4 : from r10 : fmult
    ibt r3, #1 : cmp r3 : bge .h_r1 : nop : ibt r0, #1
.h_r1:
    ibt r3, #7 : cmp r3 : blt .h_r2 : nop : ibt r0, #7
.h_r2:
    move r5, r0 : bra .h_pxy : nop
.h_skip_mid:
    iwt r15, #.h_next : nop
.h_pxy:
    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R01) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    ; Strict unclipped bounds check so 100% of ellipses use the blazing-fast unclipped bitmask loop!
    move r6, r4 : from r3 : fmult : ibt r3, #92 : add r3
    to r3 : sub r5 : bmi .h_skip_mid : nop
    to r3 : add r5 : iwt r1, #184 : from r3 : cmp r1 : bge .h_skip_mid : nop
    move r2, r0

    lms r6, (!V_R11) : from r8 : to r3 : fmult
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OY) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #64 : from r3 : sub r0
    to r3 : sub r5 : bmi .h_skip_mid : nop
    to r3 : add r5 : iwt r1, #128 : from r3 : cmp r1 : bge .h_skip_mid : nop
    move r10, r0

    ibt r1, #16 : with r2 : add r1 : with r10 : add r1
    lms r4, (!V_X_MM)
    from r4 : lob : cmp r2 : bmi .h_nx0 : nop
    from r4 : hib : swap : to r4 : or r2 : sms (!V_X_MM), r4
.h_nx0:
    from r4 : hib : cmp r2 : bpl .h_nx1 : nop
    from r2 : swap : move r1, r0 : with r4 : lob : with r4 : or r1 : sms (!V_X_MM), r4
.h_nx1:
    lms r4, (!V_Y_MM)
    from r4 : lob : cmp r10 : bmi .h_ny0 : nop
    from r4 : hib : swap : to r4 : or r10 : sms (!V_Y_MM), r4
.h_ny0:
    from r4 : hib : cmp r10 : bpl .h_ny1 : nop
    from r10 : swap : move r1, r0 : with r4 : lob : with r4 : or r1 : sms (!V_Y_MM), r4
.h_ny1:

    ; Pack 3D-projected anisotropic ellipse shape (0..24) via 2-instruction !SHAPE_SRAM lookup!
    move r3, r11
    from r10 : swap : or r2 : stw (r3) : inc r3 : inc r3
    lms r0, (!V_COL_OP) : lob : swap : or r5 : stw (r3) : inc r3 : inc r3
    lms r0, (!V_SPLAT_IDX) : lob : iwt r4, #!SHAPE_SRAM : to r4 : add r4
    ldb (r4) : stw (r3) : inc r3 : inc r3
    lms r0, (!V_ZIDX) : add r0
    iwt r1, #!BUCKET_HEAD : to r4 : add r1
    ldw (r4) : stw (r3) : inc r3 : inc r3
    from r11 : stw (r4) : move r11, r3

.h_next:
    dec r12 : beq .h_done : nop
    iwt r15, #.h_lp : nop
.h_done:
    sms (!V_PROJ_PTR), r11
    iwt r15, #GsuTitanLightBuckets : nop

assert pc() <= $018A00, "Block 4 exceeded 512B!"


; ============================================================================
; BLOCK 5 ($01:8A00): GsuXformHands — Twin Independent 3D Clawed Gauntlet Hands!
; ============================================================================
org $018A00

GsuXformHands:
    cache
    iwt r12, #160                   ; 2 x 80 hand splats (420..579); R14 & R11 positioned!

.f_lp:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    getb : inc r14 : getbh : inc r14 : sms (!V_COL_OP), r0
    getb : inc r14 : getbh : inc r14 : sms (!V_SPLAT_IDX), r0

    ; Per-hand 3D state (intact / radial 3D shatter / destroyed) + live independent 3D (HX,HY,HZ)!
    hib : lsr : lsr : and #3 : beq .f_proj : nop
    dec r0 : add r0 : move r2, r0       ; r2 = 0 (left hand) or 2 (right hand)
    iwt r3, #!V_HAND_STATE : from r3 : to r3 : add r2 : ldw (r3)
    moves r6, r0 : bmi .f_skip_mid : nop ; $FFFF = shattered & gone!
    beq .f_intact : nop
    from r7 : fmult : add r0 : add r0 : with r7 : add r0
    from r8 : fmult : add r0 : add r0 : with r8 : add r0
    from r9 : fmult : add r0 : add r0 : with r9 : add r0
.f_intact:
    from r2 : add r2 : add r2           ; (sat-1)*6 -> !V_HAND_POS
    iwt r3, #!V_HAND_POS : to r3 : add r3
    ldw (r3) : with r7 : add r0 : inc r3 : inc r3
    ldw (r3) : with r8 : add r0 : inc r3 : inc r3
    ldw (r3) : with r9 : add r0

.f_proj:
    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL) : add r3 : bmi .f_skip_mid : nop
    add r0 : hib : sms (!V_ZIDX), r0
    add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)

    move r6, r4 : from r10 : fmult
    ibt r3, #1 : cmp r3 : bge .f_r1 : nop : ibt r0, #1
.f_r1:
    ibt r3, #3 : cmp r3 : blt .f_r2 : nop : ibt r0, #3
.f_r2:
    move r5, r0 : bra .f_pxy : nop
.f_skip_mid:
    iwt r15, #.f_next : nop
.f_pxy:
    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R01) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #92 : add r3
    to r3 : add r5 : bmi .f_skip_mid : nop
    to r3 : sub r5 : iwt r1, #184 : from r3 : cmp r1 : bge .f_skip_mid : nop
    move r2, r0

    lms r6, (!V_R11) : from r8 : to r3 : fmult
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OY) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #64 : from r3 : sub r0
    to r3 : add r5 : bmi .f_skip_mid : nop
    to r3 : sub r5 : iwt r1, #128 : from r3 : cmp r1 : bge .f_skip_mid : nop
    move r10, r0

    ibt r1, #16 : with r2 : add r1 : with r10 : add r1
    lms r4, (!V_X_MM)
    from r4 : lob : cmp r2 : bmi .f_nx0 : nop
    from r4 : hib : swap : to r4 : or r2 : sms (!V_X_MM), r4
.f_nx0:
    from r4 : hib : cmp r2 : bpl .f_nx1 : nop
    from r2 : swap : move r1, r0 : with r4 : lob : with r4 : or r1 : sms (!V_X_MM), r4
.f_nx1:
    lms r4, (!V_Y_MM)
    from r4 : lob : cmp r10 : bmi .f_ny0 : nop
    from r4 : hib : swap : to r4 : or r10 : sms (!V_Y_MM), r4
.f_ny0:
    from r4 : hib : cmp r10 : bpl .f_ny1 : nop
    from r10 : swap : move r1, r0 : with r4 : lob : with r4 : or r1 : sms (!V_Y_MM), r4
.f_ny1:

    move r3, r11
    from r10 : swap : or r2 : stw (r3) : inc r3 : inc r3
    lms r0, (!V_COL_OP) : move r4, r0
    lob : swap : or r5 : stw (r3) : inc r3 : inc r3
    lms r0, (!V_SPLAT_IDX) : iwt r1, #$003F : and r1 : swap
    to r1 : from r4 : hib : or r1 : stw (r3) : inc r3 : inc r3
    lms r0, (!V_ZIDX) : add r0
    iwt r1, #!BUCKET_HEAD : to r4 : add r1
    ldw (r4) : stw (r3) : inc r3 : inc r3
    from r11 : stw (r4) : move r11, r3

.f_next:
    dec r12 : beq .f_done : nop
    iwt r15, #.f_lp : nop
.f_done:
    sms (!V_PROJ_PTR), r11
    iwt r15, #GsuTitanLightBuckets : nop

assert pc() <= $018C00, "Block 5 exceeded 512B!"

incsrc "gsu_raster_core.inc"


; ============================================================================
; BLOCK 12 ($01:9800): GsuTitanLightBuckets — Baked Sculpted AO + Chiaroscuro + Live 3D Point Light!
; ============================================================================
org $019800

GsuTitanLightBuckets:
    cache
    iwt r2, #!BUCKET_HEAD
    ibt r1, #0                      ; R1 = z_idx (0..175)
    iwt r13, #$00FF                 ; R13 = (max_z << 8) | min_z
    iwt r12, #256

.dl_bkt:
    ldw (r2) : inc r0 : beq .dl_nxt_bkt : nop
    from r13 : lob : inc r0 : hib : beq .dl_has_min : nop
    from r1 : swap : or r1 : move r13, r0 : bra .dl_nxt_bkt : nop
.dl_has_min:
    from r13 : lob : move r4, r0 : from r1 : swap : to r13 : or r4

.dl_nxt_bkt:
    inc r2 : inc r2
    inc r1
    dec r12 : bne .dl_bkt : nop
.dl_done:
    sms (!V_Z_MM), r13
    ibt r0, #!LUT_BANK : romb
    iwt r15, #GsuFinalize : nop

assert pc() <= $019A00, "Block 12 exceeded 512B!"
