; ============================================================================
; AETHER FX v3 — SuperFX GSU-2 Live Destructible 3DGS Chunks & Fluid Jellyfish
; ============================================================================
;   - Block 0 ($01:8000): GsuMain (LUT copy, 184x128 8bpp dirty clear, buckets)
;   - Block 3 ($01:8600): GsuBuildRotMat (init check -> 3x3 R -> dispatch)
;   - Block 4 ($01:8800): GsuXformLive (704 SRAM splats: bell radial pulse + 3D S-wave tentacles
;                                       + free-flying detached 3DGS chunks + permanent craters!)
;   - Block 5 ($01:8A00): GsuXformMorph (Live 3D Morph & Reassembly AURELIA-9 -> SOLARIS SERAPH)
;   - Block 6 ($01:8C00): GsuPhysAndCarve (Live chunk carving + ballistic 3D fragment integration!)
;   - Block 7 ($01:8E00): GsuInitBossSram (Copy 704 splats ROM -> !BOSS_SRAM & zero !PHYS_SRAM)
;   - Blocks 2, 10, 11  : Proven 184x128 8bpp stamp rasterizer (gsu_raster_core.inc)
; ============================================================================

; ---- Cart SRAM Variables ($70:0000..$70:01FF) ----
!V_YAW        = $0000
!V_PITCH      = $0002
!V_CAMDIST    = $0004
!V_MORPH_T    = $0006
!V_HIT_CARVE  = $0008    ; 1 -> carve a 3D crater of ~24 splats at (V_HIT_X, V_HIT_Y) this frame!
!V_BOSS_INIT  = $000A    ; 0 -> copy active boss cloud ROM -> !BOSS_SRAM & reset !PHYS_SRAM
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
!V_BOSS_OX    = $0050
!V_BOSS_OY    = $0052
!V_BOSS_OZ    = $0054
!V_ROM_PTR    = $0056
!V_MORPH_Q15  = $0058
!V_BOSS_PTR   = $005A    ; running pointer into !BOSS_SRAM
!V_PHYS_PTR   = $005C    ; running pointer into !PHYS_SRAM
!V_CARVE_CAP  = $005E    ; max splats carved per laser impact (~24)
!V_DETACH_CNT = $0060    ; telemetry: total blasted/detached splats

; Fluid Jellyfish Swimming & Traveling 3D S-Wave Parameters ($70:0068..$70:007C)
!V_BELL_RAD   = $0068    ; signed Q0.15 radial bell contraction/expansion (-5500..+5500)
!V_CORE_DY    = $006A    ; signed pulsing inner core Y offset
!V_TENT_W1    = $006C    ; signed Q0.15 wave harmonic 1 (sin t)
!V_TENT_W2    = $006E    ; signed Q0.15 wave harmonic 2 (cos t, 90-deg lag for 3D S-curve!)
!V_HIT_X      = $0078    ; local 3D crater center X
!V_HIT_Y      = $007A    ; local 3D crater center Y
!V_SHAT_ALL   = $007C    ; 1 -> detach ALL remaining splats in a 3D supernova explosion!

; ---- Shared Dirty Bounds & Speedup State ($70:0090..$70:00C6) ----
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
!PROJ_BASE    = $6000    ; up to 1,280 x 8B ($6000..$87FF)
!BOSS_SRAM    = $8800    ; 704 x 12B = 8,448 B ($8800..$A8FF) live destructible boss splats!
!PHYS_SRAM    = $AA00    ; 704 x 8B  = 5,632 B ($AA00..$BFFF): [state, vx, vy, vz]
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

!BOSS_SPLATS  = 704
!CLOUD_B_OFF  = $2200

; ============================================================================
; BLOCK 0 ($01:8000): GsuMain — LUT Copy, 184x128 8bpp Dirty Clear, Buckets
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

    ; 2. Dirty 2D tile-box clear of 224x192 4bpp framebuffer ($0300 B/col, 32 B/tile)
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
    add r0 : add r0                 ; n_rows * 4 (each loop iteration clears 4 words = 8B -> 32B/tile!)
    move r7, r0
    from r5 : add r5 : add r0 : add r0 : add r0 : add r0 ; min_ty * 32
    move r5, r0
    from r1 : lob : swap : move r2, r0 : add r0 : add r2 ; min_tx * $0300 (768 B/col!)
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

    ; 4. Init per-frame projection state (bake V_BOSS_OZ into V_CAM_REL once per frame!)
    lms r0, (!V_CAMDIST)
    iwt r3, #8192
    sub r3
    lms r3, (!V_BOSS_OZ)
    add r3
    sms (!V_CAM_REL), r0

    ibt r0, #$00
    sms (!V_VISCNT), r0
    sms (!V_SOLID_W), r0
    ibt r0, #$04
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
; BLOCK 3 ($01:8600): GsuBuildRotMat — Init SRAM Boss, Build 3x3 R, Dispatch!
; ============================================================================
org $018600

GsuBuildRotMat:
    cache
    ; If V_BOSS_INIT == 0, copy active boss ROM -> !BOSS_SRAM & reset !PHYS_SRAM!
    lms r0, (!V_BOSS_INIT)
    moves r0, r0 : bne GsuBuildRotMatGo : nop
    iwt r15, #GsuInitBossSram : nop

GsuBuildRotMatGo:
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

    lms r0, (!V_MORPH_T) : lob : swap : lsr : sms (!V_MORPH_Q15), r0

    ; If 0 < MORPH_T < 255 -> Live 3D Morph & Full Reassembly (Block 5)
    lms r0, (!V_MORPH_T)
    moves r0, r0 : beq .go_live : nop
    iwt r1, #255 : cmp r1 : beq .go_live : nop
    iwt r0, #$0000 : sms (!V_ROM_PTR), r0
    iwt r15, #GsuXformMorph : nop
.go_live:
    ; Otherwise update flying chunks + carve any new hit craters (Block 6) -> GsuXformLive (Block 4)!
    iwt r15, #GsuPhysAndCarve : nop

assert pc() <= $018800, "Block 3 exceeded 512B!"


; ============================================================================
; BLOCK 4 ($01:8800): GsuXformLive — 100% In-Cache Fluid Jellyfish + Flying Chunks!
;   state == -1 ($FFFF): blasted-away crater -> skip immediately!
;   state >  0         : detached flying 3DGS chunk -> project ballistic SRAM pos directly!
;   state == 0         : attached living jellyfish -> radial bell pulse + 3D S-wave tentacles!
; ============================================================================
org $018800

GsuXformLive:
    cache
    iwt r0, #!BOSS_SRAM : sms (!V_BOSS_PTR), r0
    iwt r13, #!PHYS_SRAM            ; R13 = running !PHYS_SRAM ptr (saves SRAM traffic & bytes!)
    iwt r11, #!PROJ_BASE
    iwt r12, #!BOSS_SPLATS

.s_lp:
    ; Check physics state in !PHYS_SRAM (advance R13 by 8)
    move r3, r13
    ldw (r3) : move r1, r0          ; R1 = state (0=attached, >0=flying chunk, <0=blasted crater)
    ibt r4, #8 : with r13 : add r4

    ; Advance !BOSS_SRAM cursor by 12
    lms r3, (!V_BOSS_PTR)
    moves r1, r1 : bpl .s_alive : nop
    ; Blasted crater ($FFFF) -> skip immediately!
    ibt r4, #12 : with r3 : add r4 : sms (!V_BOSS_PTR), r3
    iwt r15, #.s_next : nop

.s_alive:
    to r7  : ldw (r3) : inc r3 : inc r3
    to r8  : ldw (r3) : inc r3 : inc r3
    to r9  : ldw (r3) : inc r3 : inc r3
    to r10 : ldw (r3) : inc r3 : inc r3
    ldw (r3) : inc r3 : inc r3 : sms (!V_COL_OP), r0
    ldw (r3) : inc r3 : inc r3 : sms (!V_SPLAT_IDX), r0
    sms (!V_BOSS_PTR), r3

    ; If detached flying chunk (state > 0), skip body wave (radius shrink handled in Block 6!)
    moves r1, r1 : bne .s_go_proj : nop

.s_attached:
    ; ---- FLUID LIVING JELLYFISH ANIMATION (ZERO seam tearing!) ----
    ;   part 0: Volume-preserving radial bell contraction/expansion!
    ;   part 1: Pulsing 4-petal bioluminescent heart!
    ;   part 2/3: Continuous double-harmonic 3D traveling S-wave tentacles!
    hib : and #3 : bne .s_not_bell : nop
    lms r6, (!V_BELL_RAD)
    from r7 : fmult : rol : with r7 : add r0
    from r9 : fmult : rol : with r9 : add r0
    from r8 : fmult : rol : with r8 : sub r0
    bra .s_go_proj : nop
.s_not_bell:
    dec r0 : bne .s_tent : nop
    lms r0, (!V_CORE_DY) : with r8 : add r0
    bra .s_go_proj : nop
.s_tent:
    move r2, r0                     ; 1 = part 2, 2 = part 3
    iwt r3, #1400 : from r3 : sub r8 : bmi .s_go_proj : nop
    move r1, r0                     ; R1 = L1 (0 at bell rim -> ~8200 at tips!)
    ; L2 = quadratic tip curl = fmult(L1<<1, L1)*2 (safe from 16-bit overflow!)
    add r0 : move r6, r1 : fmult : add r0 : move r4, r0
    ; Compute 2D orthogonal S-wave pair (R5 = waveA, R3 = waveB) with only 2 SRAM loads!
    lms r6, (!V_TENT_W1)
    from r1 : fmult : rol : move r5, r0
    from r4 : fmult : rol : add r0 : move r3, r0
    lms r6, (!V_TENT_W2)
    from r4 : fmult : rol : add r0 : with r5 : add r0
    from r1 : fmult : rol : to r3 : sub r3
    dec r2 : bne .s_t3 : nop
    with r7 : add r5 : with r9 : add r3
    bra .s_go_proj : nop
.s_t3:
    with r7 : sub r3 : with r9 : add r5

.s_go_proj:
    ; 3x3 Rotate + 184x128 Project (center = 92, 64)
    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL) : add r3
    bmi .s_skip_mid : nop
    add r0 : hib : sms (!V_ZIDX), r0
    add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)

    move r6, r4 : from r10 : fmult
    ibt r3, #1 : cmp r3 : bge .s_r1 : nop
    ibt r0, #1
.s_r1:
    ibt r3, #4 : cmp r3 : blt .s_r2 : nop
    ibt r0, #4
.s_r2:
    move r5, r0
    bra .s_proj_xy : nop
.s_skip_mid:
    iwt r15, #.s_next : nop
.s_proj_xy:

    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R01) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OX) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #112 : add r3
    to r3 : add r5 : bmi .s_skip_mid : nop
    to r3 : sub r5 : iwt r1, #224 : from r3 : cmp r1 : bge .s_skip_mid : nop
    move r2, r0

    lms r6, (!V_R11) : from r8 : to r3 : fmult
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OY) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #96 : from r3 : sub r0
    to r3 : add r5 : bmi .s_skip_mid : nop
    to r3 : sub r5 : iwt r1, #192 : from r3 : cmp r1 : bge .s_skip_mid : nop
    move r10, r0

    ibt r1, #16 : with r2 : add r1 : with r10 : add r1
    lms r4, (!V_X_MM)
    from r4 : lob : cmp r2 : bmi .s_nx0 : nop
    from r4 : hib : swap : to r4 : or r2
.s_nx0:
    from r4 : hib : cmp r2 : bpl .s_nx1 : nop
    from r2 : swap : move r1, r0 : with r4 : lob : with r4 : or r1
.s_nx1:
    sms (!V_X_MM), r4
    lms r4, (!V_Y_MM)
    from r4 : lob : cmp r10 : bmi .s_ny0 : nop
    from r4 : hib : swap : to r4 : or r10
.s_ny0:
    from r4 : hib : cmp r10 : bpl .s_ny1 : nop
    from r10 : swap : move r1, r0 : with r4 : lob : with r4 : or r1
.s_ny1:
    sms (!V_Y_MM), r4

    move r3, r11
    from r10 : swap : or r2 : stw (r3) : inc r3 : inc r3
    lms r0, (!V_COL_OP) : move r4, r0
    lob : swap : or r5 : stw (r3) : inc r3 : inc r3
    lms r0, (!V_SPLAT_IDX) : and #15 : swap
    to r1 : from r4 : hib : or r1 : stw (r3) : inc r3 : inc r3
    lms r0, (!V_ZIDX) : add r0
    iwt r1, #!BUCKET_HEAD : to r4 : add r1
    ldw (r4) : stw (r3) : inc r3 : inc r3
    from r11 : stw (r4)
    move r11, r3

.s_next:
    dec r12
    beq .s_done : nop
    iwt r15, #.s_lp : nop
.s_done:
    sms (!V_PROJ_PTR), r11
    ibt r0, #!LUT_BANK : romb
    iwt r15, #GsuFinalize : nop

assert pc() <= $018A00, "Block 4 exceeded 512B!"


; ============================================================================
; BLOCK 5 ($01:8A00): GsuXformMorph — 100% In-Cache Live 3D Morph & Reassembly
; ============================================================================
org $018A00

GsuXformMorph:
    cache
    ibt r0, #!ASSET_BANK : romb
    iwt r11, #!PROJ_BASE
    iwt r12, #!BOSS_SPLATS

.m_lp:
    lms r14, (!V_ROM_PTR)
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    getb : inc r14 : getbh : inc r14 : sms (!V_COL_OP), r0
    getb : inc r14 : getbh : inc r14 : sms (!V_SPLAT_IDX), r0
    sms (!V_ROM_PTR), r14

    iwt r3, #!CLOUD_B_OFF-12 : from r14 : to r14 : add r3
    lms r6, (!V_MORPH_Q15)
    getb : inc r14 : getbh : inc r14 : sub r7 : fmult : rol : with r7 : add r0
    getb : inc r14 : getbh : inc r14 : sub r8 : fmult : rol : with r8 : add r0
    getb : inc r14 : getbh : inc r14 : sub r9 : fmult : rol : with r9 : add r0

    lms r0, (!V_MORPH_T) : ibt r3, #127 : cmp r3 : blt .m_keepa : nop
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    getb : inc r14 : getbh : inc r14 : sms (!V_COL_OP), r0
.m_keepa:

    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL) : add r3
    bpl .m_zok : nop
    iwt r15, #.m_next : nop
.m_zok:
    add r0 : hib : sms (!V_ZIDX), r0
    add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)

    move r6, r4 : from r10 : fmult
    ibt r3, #1 : cmp r3 : bge .m_r1 : nop
    ibt r0, #1
.m_r1:
    ibt r3, #4 : cmp r3 : blt .m_r2 : nop
    ibt r0, #4
.m_r2:
    move r5, r0

    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R01) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OX) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #112 : add r3
    to r3 : add r5 : bpl .m_xlo : nop
    iwt r15, #.m_next : nop
.m_xlo:
    to r3 : sub r5 : iwt r1, #224 : from r3 : cmp r1 : blt .m_xhi : nop
    iwt r15, #.m_next : nop
.m_xhi:
    move r2, r0

    lms r6, (!V_R11) : from r8 : to r3 : fmult
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OY) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #96 : from r3 : sub r0
    to r3 : add r5 : bpl .m_ylo : nop
    iwt r15, #.m_next : nop
.m_ylo:
    to r3 : sub r5 : iwt r1, #192 : from r3 : cmp r1 : blt .m_yhi : nop
    iwt r15, #.m_next : nop
.m_yhi:
    move r10, r0

    ibt r1, #16 : with r2 : add r1 : with r10 : add r1
    lms r4, (!V_X_MM)
    from r4 : to r1 : lob : from r2 : cmp r1 : bge .m_nx0 : nop
    from r4 : hib : swap : to r4 : or r2 : sms (!V_X_MM), r4
.m_nx0:
    from r4 : to r1 : hib : from r2 : cmp r1 : blt .m_nx1 : nop
    from r2 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_X_MM), r4
.m_nx1:
    lms r4, (!V_Y_MM)
    from r4 : to r1 : lob : from r10 : cmp r1 : bge .m_ny0 : nop
    from r4 : hib : swap : to r4 : or r10 : sms (!V_Y_MM), r4
.m_ny0:
    from r4 : to r1 : hib : from r10 : cmp r1 : blt .m_ny1 : nop
    from r10 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_Y_MM), r4
.m_ny1:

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

.m_next:
    dec r12
    beq .m_done : nop
    iwt r15, #.m_lp : nop
.m_done:
    sms (!V_PROJ_PTR), r11
    ibt r0, #!LUT_BANK : romb
    iwt r15, #GsuFinalize : nop

assert pc() <= $018C00, "Block 5 exceeded 512B!"


; ============================================================================
; BLOCK 6 ($01:8C00): GsuPhysAndCarve — Live Destructible Chunk Carving + 3D Ballistics!
; ============================================================================
org $018C00

GsuPhysAndCarve:
    cache
    ibt r0, #20 : sms (!V_CARVE_CAP), r0  ; up to 20 splats blast off per laser hit (~35 chunks across boss!)
    iwt r8, #!BOSS_SRAM
    iwt r9, #!PHYS_SRAM
    iwt r12, #!BOSS_SPLATS

.p_lp:
    ldw (r9)                        ; R0 = state (0=attached, >0=flying timer, <0=blasted crater)
    moves r0, r0 : bmi .p_skip_near : nop
    beq .p_attached : nop

    ; ---- FLYING 3DGS CHUNK: integrate x+=vx, y+=vy, z+=vz, gentle gravity, fade timer! ----
    dec r0 : bne .p_fly : nop
    ibt r0, #$FF : stw (r9)         ; timer expired -> $FFFF (permanent crater!)
.p_skip_near:
    iwt r15, #.p_next : nop
.p_fly:
    stw (r9)
    ; Shrink ember radius smoothly once timer hits 9!
    ibt r2, #9 : cmp r2 : bne .p_noshr : nop
    ibt r2, #6 : from r8 : to r3 : add r2
    ldw (r3) : lsr : stw (r3)
.p_noshr:
    move r3, r9 : inc r3 : inc r3
    to r4 : ldw (r3) : inc r3 : inc r3 ; vx
    to r5 : ldw (r3) : move r1, r3 : inc r3 : inc r3 ; vy (R1 = &vy)
    to r6 : ldw (r3)                   ; vz
    ; Gentle downward drift (vy -= 36)
    ibt r2, #36 : from r5 : sub r2 : stw (r1)
    ; Update (x, y, z) right in !BOSS_SRAM
    move r3, r8
    ldw (r3) : add r4 : stw (r3) : inc r3 : inc r3
    ldw (r3) : add r5 : stw (r3) : inc r3 : inc r3
    ldw (r3) : add r6 : stw (r3)
    iwt r15, #.p_next : nop

.p_attached:
    ; Check if we need to carve a hit crater OR trigger full Death Supernova!
    lms r0, (!V_SHAT_ALL) : moves r0, r0 : bne .p_supernova : nop
    lms r0, (!V_HIT_CARVE) : moves r0, r0 : beq .p_skip_near : nop
    lms r0, (!V_CARVE_CAP) : moves r0, r0 : beq .p_skip_near : nop

    ; Test if splat (x, y) is inside the 3D laser blast crater (|x-HX|<2900 && |y-HY|<2900)
    move r3, r8
    to r4 : ldw (r3) : inc r3 : inc r3 ; x
    to r5 : ldw (r3)                   ; y
    iwt r2, #2900
    lms r1, (!V_HIT_X) : from r4 : sub r1 : move r6, r0 ; R6 = dx
    bpl .p_dxp : nop : not : inc r0
.p_dxp:
    cmp r2 : bge .p_next : nop
    lms r1, (!V_HIT_Y) : from r5 : sub r1 : move r7, r0 ; R7 = dy
    bpl .p_dyp : nop : not : inc r0
.p_dyp:
    cmp r2 : bge .p_next : nop

    ; --- DETACH COHESIVE TORN SHARD! Radially blasted outward + toward-camera 3D trajectory! ---
    lms r0, (!V_CARVE_CAP) : dec r0 : sms (!V_CARVE_CAP), r0
    lms r0, (!V_DETACH_CNT) : inc r0 : sms (!V_DETACH_CNT), r0
    ibt r0, #28 : stw (r9)          ; fly for 28 GSU frames (~2 seconds!)
    move r3, r9 : inc r3 : inc r3
    from r4 : asr : asr : asr : asr : move r1, r0
    from r6 : asr : asr : asr : add r1 : stw (r3) : inc r3 : inc r3 ; vx = x/16 + dx/8 (cohesive shard!)
    from r7 : asr : asr : asr : iwt r1, #260 : add r1 : stw (r3) : inc r3 : inc r3 ; vy = dy/8 + 260
    iwt r0, #-340 : stw (r3)        ; vz = flies boldly outward toward camera!
    bra .p_next : nop

.p_supernova:
    ; Detach ALL remaining splats outward in a massive 3D supernova!
    lms r0, (!V_DETACH_CNT) : inc r0 : sms (!V_DETACH_CNT), r0
    move r3, r8
    to r4 : ldw (r3) : inc r3 : inc r3
    to r5 : ldw (r3) : inc r3 : inc r3
    to r6 : ldw (r3)
    ibt r0, #34 : stw (r9)
    move r3, r9 : inc r3 : inc r3
    from r4 : asr : asr : asr : stw (r3) : inc r3 : inc r3
    from r5 : asr : asr : asr : iwt r1, #180 : add r1 : stw (r3) : inc r3 : inc r3
    from r6 : asr : asr : asr : stw (r3)

.p_next:
    ibt r0, #12 : with r8 : add r0
    ibt r0, #8  : with r9 : add r0
    dec r12 : beq .p_done : nop
    iwt r15, #.p_lp : nop
.p_done:
    ibt r0, #0
    sms (!V_HIT_CARVE), r0
    sms (!V_SHAT_ALL), r0
    iwt r15, #GsuXformLive : nop

assert pc() <= $018E00, "Block 6 exceeded 512B!"


; ============================================================================
; BLOCK 7 ($01:8E00): GsuInitBossSram — Copy 704 Splats ROM -> !BOSS_SRAM & Zero !PHYS_SRAM
; ============================================================================
org $018E00

GsuInitBossSram:
    cache
    ibt r0, #!ASSET_BANK : romb
    ; Select Cloud A ($0000) or Cloud B ($2200) based on V_MORPH_T == 255
    lms r0, (!V_MORPH_T)
    iwt r1, #255 : cmp r1 : beq .init_b : nop
    iwt r14, #$0000 : bra .do_cp : nop
.init_b:
    iwt r14, #!CLOUD_B_OFF
.do_cp:
    iwt r3, #!BOSS_SRAM
    iwt r12, #4224                  ; 704 x 6 words = 4,224 words (8,448 B)
    move r13, r15
.cp_sram:
    getb : inc r14 : getbh : inc r14
    stw (r3) : inc r3 : inc r3
    loop : nop

    ; Zero !PHYS_SRAM (704 x 4 words = 2,816 words -> all state=0 attached!)
    iwt r3, #!PHYS_SRAM
    iwt r12, #2816
    ibt r0, #$00
    move r13, r15
.clr_phys:
    stw (r3) : inc r3 : inc r3
    loop : nop

    ibt r0, #0 : sms (!V_DETACH_CNT), r0
    ibt r0, #1 : sms (!V_BOSS_INIT), r0
    ibt r0, #!LUT_BANK : romb
    iwt r15, #GsuBuildRotMatGo : nop

assert pc() <= $019000, "Block 7 exceeded 512B!"

incsrc "gsu_raster_core.inc"
