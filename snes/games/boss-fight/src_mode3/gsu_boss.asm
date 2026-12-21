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
!V_CARVE_CAP  = $005E    ; max splats carved per laser impact (~20)
!V_DETACH_CNT = $0060    ; telemetry: total blasted/detached splats
!V_FLY_CNT    = $0062    ; active in-flight chunks (0 -> skip Block 6 completely for +18% FPS!)

; Fluid Jellyfish Swimming & Traveling 3D S-Wave Parameters ($70:0068..$70:007C)
!V_BELL_RAD   = $0068    ; signed Q0.15 radial bell contraction/expansion (-5500..+5500)
!V_CORE_DY    = $006A    ; signed pulsing inner core Y offset
!V_TENT_W1    = $006C    ; signed Q0.15 wave harmonic 1 (sin t)
!V_TENT_W2    = $006E    ; signed Q0.15 wave harmonic 2 (cos t, 90-deg lag for 3D S-curve!)
!V_HIT_X      = $0078    ; local 3D crater center X
!V_HIT_Y      = $007A    ; local 3D crater center Y
!V_SHAT_ALL   = $007C    ; 1 -> detach ALL remaining splats in a 3D supernova explosion!
!V_VORTEX     = $007E    ; 0..255 -> 3D galaxy vortex nebula condensation / ambush dispersion!
!V_Z_NEAR     = $0080    ; dynamic near-plane z_idx for real-time 3D view-space depth shading!
!V_SAT_POS    = $00C8    ; 9 words (18B): live 3D Saturn-ring centers (sx1,sy1,sz1 .. sx3,sy3,sz3)!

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
!BOSS_SRAM    = $8800    ; 768 x 12B = 9,216 B ($8800..$ABFF) live destructible boss splats!
!PHYS_SRAM    = $AE00    ; 768 x 8B  = 6,144 B ($AE00..$C5FF): [state, vx, vy, vz]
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

!BOSS_SPLATS  = 576
!CLOUD_B_OFF  = $1C00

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

    ; 2. Dirty 2D tile-box clear of 184x128 8bpp framebuffer ($0400 B/col, 64 B/tile)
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
    add r0 : add r0 : add r0
    move r7, r0
    from r5 : add r5 : add r0 : add r0 : add r0 : add r0 : add r0
    move r5, r0
    from r1 : lob : swap : add r0 : add r0
    iwt r3, #!FB_BASE
    add r3 : add r5
    move r8, r0
    iwt r9, #$0400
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

    ; 4. Init per-frame projection state (bake V_BOSS_OZ into V_CAM_REL + compute dynamic V_Z_NEAR!)
    lms r0, (!V_CAMDIST)
    iwt r3, #8192
    sub r3
    lms r3, (!V_BOSS_OZ)
    add r3
    sms (!V_CAM_REL), r0
    iwt r3, #4400 : sub r3 : bpl .zn_ok : nop
    ibt r0, #0
.zn_ok:
    add r0 : hib : sms (!V_Z_NEAR), r0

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
    moves r0, r0 : beq .chk_vort : nop
    iwt r1, #255 : cmp r1 : beq .chk_vort : nop
    iwt r0, #$0000 : sms (!V_ROM_PTR), r0
    iwt r15, #GsuXformMorph : nop
.chk_vort:
    ; If V_VORTEX > 0 -> 3D Nebula Condensation / Swirling Vortex Ambush (Block 8)!
    lms r0, (!V_VORTEX)
    moves r0, r0 : beq .go_live : nop
    iwt r15, #GsuXformVortex : nop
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
    iwt r12, #492                   ; Main jellyfish (0..491); satellites (492..575) run next in Block 9!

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
    move r6, r4 : from r3 : fmult : ibt r3, #92 : add r3
    to r3 : add r5 : bmi .s_skip_mid : nop
    to r3 : sub r5 : iwt r1, #184 : from r3 : cmp r1 : bge .s_skip_mid : nop
    move r2, r0

    lms r6, (!V_R11) : from r8 : to r3 : fmult
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OY) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #64 : from r3 : sub r0
    to r3 : add r5 : bmi .s_skip_mid : nop
    to r3 : sub r5 : iwt r1, #128 : from r3 : cmp r1 : bge .s_skip_mid : nop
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
    iwt r15, #GsuXformSats : nop    ; Continue seamlessly to 3 orbiting 3D volumetric satellite pods!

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
    move r6, r4 : from r3 : fmult : ibt r3, #92 : add r3
    to r3 : add r5 : bpl .m_xlo : nop
    iwt r15, #.m_next : nop
.m_xlo:
    to r3 : sub r5 : iwt r1, #184 : from r3 : cmp r1 : blt .m_xhi : nop
    iwt r15, #.m_next : nop
.m_xhi:
    move r2, r0

    lms r6, (!V_R11) : from r8 : to r3 : fmult
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OY) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #64 : from r3 : sub r0
    to r3 : add r5 : bpl .m_ylo : nop
    iwt r15, #.m_next : nop
.m_ylo:
    to r3 : sub r5 : iwt r1, #128 : from r3 : cmp r1 : blt .m_yhi : nop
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
    iwt r15, #GsuShadeBuckets : nop

assert pc() <= $018C00, "Block 5 exceeded 512B!"


; ============================================================================
; BLOCK 6 ($01:8C00): GsuPhysAndCarve — Live Destructible Chunk Carving + 3D Ballistics!
; ============================================================================
org $018C00

GsuPhysAndCarve:
    cache
    ; Fast-skip ALL 768 physics iterations when nothing is flying and no hit/supernova queued!
    lms r0, (!V_FLY_CNT)
    lms r1, (!V_HIT_CARVE) : or r1
    lms r1, (!V_SHAT_ALL)  : or r1
    moves r0, r0 : bne .p_run : nop
    iwt r15, #GsuXformLive : nop
.p_run:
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
    lms r0, (!V_FLY_CNT) : dec r0 : sms (!V_FLY_CNT), r0
.p_skip_near:
    iwt r15, #.p_next : nop
.p_fly:
    stw (r9)
    ; Shrink ember radius smoothly once timer hits 6!
    ibt r2, #6 : cmp r2 : bne .p_noshr : nop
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
    lms r0, (!V_SHAT_ALL) : moves r0, r0 : beq .p_no_sn : nop
    iwt r15, #.p_supernova : nop
.p_no_sn:
    lms r0, (!V_HIT_CARVE) : moves r0, r0 : beq .p_skip_near : nop
    lms r0, (!V_CARVE_CAP) : moves r0, r0 : beq .p_skip_near : nop

    ; Load (x, y, z) and add live 3D orbit offset if this is an orbiting satellite splat (sat_id > 0)!
    move r3, r8
    to r4 : ldw (r3) : inc r3 : inc r3 ; x
    to r5 : ldw (r3) : inc r3 : inc r3 ; y
    to r6 : ldw (r3)                   ; z
    ibt r1, #10 : from r8 : to r3 : add r1
    ldw (r3) : hib : lsr : lsr : and #3 : beq .p_nosat : nop
    dec r0 : add r0 : move r1, r0 : add r0 : add r1 ; (sat_id - 1) * 6
    iwt r3, #!V_SAT_POS : to r3 : add r3
    ldw (r3) : with r4 : add r0 : inc r3 : inc r3
    ldw (r3) : with r5 : add r0 : inc r3 : inc r3
    ldw (r3) : with r6 : add r0
.p_nosat:
    iwt r2, #2900
    lms r1, (!V_HIT_X) : from r4 : sub r1 : move r10, r0 ; R10 = dx
    bpl .p_dxp : nop : not : inc r0
.p_dxp:
    cmp r2 : bge .p_skip_mid : nop
    lms r1, (!V_HIT_Y) : from r5 : sub r1 : move r7, r0  ; R7 = dy
    bpl .p_dyp : nop : not : inc r0
.p_dyp:
    cmp r2 : blt .p_do_carve : nop
.p_skip_mid:
    iwt r15, #.p_next : nop
.p_do_carve:

    ; --- DETACH COHESIVE TORN SHARD! Bake world pos (for satellites!) & launch fast at windshield! ---
    move r3, r8
    from r4 : stw (r3) : inc r3 : inc r3
    from r5 : stw (r3) : inc r3 : inc r3
    from r6 : stw (r3)
    lms r0, (!V_CARVE_CAP) : dec r0 : sms (!V_CARVE_CAP), r0
    lms r0, (!V_DETACH_CNT) : inc r0 : sms (!V_DETACH_CNT), r0
    lms r0, (!V_FLY_CNT) : inc r0 : sms (!V_FLY_CNT), r0
    ibt r0, #16 : stw (r9)          ; crisp 16-frame (~0.8s @ 20-30fps) ballistic flight -> keeps dirty rect tight!
    move r3, r9 : inc r3 : inc r3
    from r4 : asr : asr : asr : asr : asr : move r1, r0
    from r10 : asr : asr : asr : asr : add r1 : stw (r3) : inc r3 : inc r3 ; sleek tight radial spray (vx)
    from r7 : asr : asr : asr : asr : iwt r1, #220 : add r1 : stw (r3) : inc r3 : inc r3 ; arc upward (vy)
    iwt r0, #-480 : stw (r3)        ; vz = hurtles fast straight at your windshield!
    bra .p_next : nop

.p_supernova:
    ; Detach ALL remaining splats outward in a massive 3D supernova!
    lms r0, (!V_DETACH_CNT) : inc r0 : sms (!V_DETACH_CNT), r0
    lms r0, (!V_FLY_CNT) : inc r0 : sms (!V_FLY_CNT), r0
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
    iwt r12, #3456                  ; 576 x 6 words = 3,456 words (6,912 B)
    move r13, r15
.cp_sram:
    getb : inc r14 : getbh : inc r14
    stw (r3) : inc r3 : inc r3
    loop : nop

    ; Zero !PHYS_SRAM (576 x 4 words = 2,304 words -> all state=0 attached!)
    iwt r3, #!PHYS_SRAM
    iwt r12, #2304
    ibt r0, #$00
    move r13, r15
.clr_phys:
    stw (r3) : inc r3 : inc r3
    loop : nop

    ibt r0, #0 : sms (!V_DETACH_CNT), r0 : sms (!V_FLY_CNT), r0
    ibt r0, #1 : sms (!V_BOSS_INIT), r0
    ibt r0, #!LUT_BANK : romb
    iwt r15, #GsuBuildRotMatGo : nop

assert pc() <= $019000, "Block 7 exceeded 512B!"


; ============================================================================
; BLOCK 8 ($01:9000): GsuXformVortex — 3D Nebula Condensation & Swirling Vortex Ambush!
; ============================================================================
org $019000

GsuXformVortex:
    cache
    iwt r0, #!BOSS_SRAM : sms (!V_BOSS_PTR), r0
    iwt r13, #!PHYS_SRAM
    iwt r11, #!PROJ_BASE
    iwt r12, #!BOSS_SPLATS

.v_lp:
    move r3, r13 : ldw (r3) : move r1, r0
    ibt r4, #8 : with r13 : add r4
    lms r3, (!V_BOSS_PTR)
    moves r1, r1 : bpl .v_alive : nop
    ibt r4, #12 : with r3 : add r4 : sms (!V_BOSS_PTR), r3
    iwt r15, #.v_next : nop

.v_alive:
    to r7  : ldw (r3) : inc r3 : inc r3
    to r8  : ldw (r3) : inc r3 : inc r3
    to r9  : ldw (r3) : inc r3 : inc r3
    to r10 : ldw (r3) : inc r3 : inc r3
    ldw (r3) : inc r3 : inc r3 : sms (!V_COL_OP), r0
    ldw (r3) : inc r3 : inc r3 : sms (!V_SPLAT_IDX), r0
    sms (!V_BOSS_PTR), r3

    ; If orbiting satellite splat (sat_id > 0), add its live 3D Saturn center so it condenses seamlessly!
    hib : lsr : lsr : and #3 : beq .v_nosat : nop
    dec r0 : add r0 : move r2, r0 : add r0 : add r2
    iwt r3, #!V_SAT_POS : to r3 : add r3
    ldw (r3) : with r7 : add r0 : inc r3 : inc r3
    ldw (r3) : with r8 : add r0 : inc r3 : inc r3
    ldw (r3) : with r9 : add r0
.v_nosat:
    ; 3D Galaxy Spiral Vortex Dispersion: twist angle = (V_VORTEX + (r12&63)*4) & 255!
    lms r1, (!V_VORTEX)
    from r1 : add r0 : add r0 : add r0 : add r0 : add r0 : move r6, r0 ; R6 = v * 32 (spiral radius!)
    ibt r2, #63 : from r12 : and r2 : add r0 : add r0 : add r1
    iwt r3, #$00FF : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4
    ldw (r4) : fmult : rol : with r9 : add r0 ; z += r_vort * sin(ang)
    ibt r2, #63 : from r12 : and r2 : add r0 : add r0 : add r1 : ibt r2, #64 : add r2
    and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4
    ldw (r4) : fmult : rol : with r7 : add r0 ; x += r_vort * cos(ang)
    ; Vertical nebula cloud spread: y += ((r12 & 31) - 16) * (v >> 1) * 4
    from r1 : lsr : move r6, r0
    ibt r2, #31 : from r12 : and r2 : ibt r2, #16 : sub r2
    mult r6 : add r0 : add r0 : with r8 : add r0

    ; 3x3 Rotate + Project (center = 92, 64)
    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL) : add r3 : bmi .v_skip_mid : nop
    add r0 : hib : sms (!V_ZIDX), r0
    add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)
    move r6, r4 : from r10 : fmult
    ibt r3, #1 : cmp r3 : bge .v_r1 : nop : ibt r0, #1
.v_r1:
    ibt r3, #4 : cmp r3 : blt .v_r2 : nop : ibt r0, #4
.v_r2:
    move r5, r0 : bra .v_pxy : nop
.v_skip_mid:
    iwt r15, #.v_next : nop
.v_pxy:
    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R01) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OX) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #92 : add r3
    to r3 : add r5 : bmi .v_skip_mid : nop
    to r3 : sub r5 : iwt r1, #184 : from r3 : cmp r1 : bge .v_skip_mid : nop
    move r2, r0
    lms r6, (!V_R11) : from r8 : to r3 : fmult
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OY) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #64 : from r3 : sub r0
    to r3 : add r5 : bmi .v_skip_mid : nop
    to r3 : sub r5 : iwt r1, #128 : from r3 : cmp r1 : bge .v_skip_mid : nop
    move r10, r0

    ibt r1, #16 : with r2 : add r1 : with r10 : add r1
    lms r4, (!V_X_MM)
    from r4 : lob : cmp r2 : bmi .v_nx0 : nop
    from r4 : hib : swap : to r4 : or r2
.v_nx0:
    from r4 : hib : cmp r2 : bpl .v_nx1 : nop
    from r2 : swap : move r1, r0 : with r4 : lob : with r4 : or r1
.v_nx1:
    sms (!V_X_MM), r4
    lms r4, (!V_Y_MM)
    from r4 : lob : cmp r10 : bmi .v_ny0 : nop
    from r4 : hib : swap : to r4 : or r10
.v_ny0:
    from r4 : hib : cmp r10 : bpl .v_ny1 : nop
    from r10 : swap : move r1, r0 : with r4 : lob : with r4 : or r1
.v_ny1:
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
    from r11 : stw (r4) : move r11, r3

.v_next:
    dec r12 : beq .v_done : nop
    iwt r15, #.v_lp : nop
.v_done:
    sms (!V_PROJ_PTR), r11
    iwt r15, #GsuShadeBuckets : nop

assert pc() <= $019200, "Block 8 exceeded 512B!"


; ============================================================================
; BLOCK 9 ($01:9200): GsuXformSats — 3 Orbiting 3D Volumetric Shield-Pods (SAME Z-Buffer!)
; ============================================================================
org $019200

GsuXformSats:
    cache
    iwt r12, #84                    ; 3 x 28 satellite splats (492..575); R11, R13, V_BOSS_PTR ready!

.t_lp:
    move r3, r13 : ldw (r3) : move r1, r0
    ibt r4, #8 : with r13 : add r4
    lms r3, (!V_BOSS_PTR)
    moves r1, r1 : bpl .t_alive : nop
    ibt r4, #12 : with r3 : add r4 : sms (!V_BOSS_PTR), r3
    iwt r15, #.t_next : nop

.t_alive:
    to r7  : ldw (r3) : inc r3 : inc r3
    to r8  : ldw (r3) : inc r3 : inc r3
    to r9  : ldw (r3) : inc r3 : inc r3
    to r10 : ldw (r3) : inc r3 : inc r3
    ldw (r3) : inc r3 : inc r3 : sms (!V_COL_OP), r0
    ldw (r3) : inc r3 : inc r3 : sms (!V_SPLAT_IDX), r0
    sms (!V_BOSS_PTR), r3

    ; If attached (state == 0), add live 3D tilted Saturn-ring pod center from !V_SAT_POS!
    moves r1, r1 : bne .t_proj : nop
    hib : lsr : lsr : and #3 : beq .t_proj : nop
    dec r0 : add r0 : move r2, r0 : add r0 : add r2 ; (sat_id - 1) * 6
    iwt r3, #!V_SAT_POS : to r3 : add r3
    ldw (r3) : with r7 : add r0 : inc r3 : inc r3
    ldw (r3) : with r8 : add r0 : inc r3 : inc r3
    ldw (r3) : with r9 : add r0

.t_proj:
    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL) : add r3 : bmi .t_skip_mid : nop
    add r0 : hib : sms (!V_ZIDX), r0
    add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)
    move r6, r4 : from r10 : fmult
    ibt r3, #1 : cmp r3 : bge .t_r1 : nop : ibt r0, #1
.t_r1:
    ibt r3, #4 : cmp r3 : blt .t_r2 : nop : ibt r0, #4
.t_r2:
    move r5, r0 : bra .t_pxy : nop
.t_skip_mid:
    iwt r15, #.t_next : nop
.t_pxy:
    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R01) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OX) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #92 : add r3
    to r3 : add r5 : bmi .t_skip_mid : nop
    to r3 : sub r5 : iwt r1, #184 : from r3 : cmp r1 : bge .t_skip_mid : nop
    move r2, r0
    lms r6, (!V_R11) : from r8 : to r3 : fmult
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OY) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #64 : from r3 : sub r0
    to r3 : add r5 : bmi .t_skip_mid : nop
    to r3 : sub r5 : iwt r1, #128 : from r3 : cmp r1 : bge .t_skip_mid : nop
    move r10, r0

    ibt r1, #16 : with r2 : add r1 : with r10 : add r1
    lms r4, (!V_X_MM)
    from r4 : lob : cmp r2 : bmi .t_nx0 : nop
    from r4 : hib : swap : to r4 : or r2
.t_nx0:
    from r4 : hib : cmp r2 : bpl .t_nx1 : nop
    from r2 : swap : move r1, r0 : with r4 : lob : with r4 : or r1
.t_nx1:
    sms (!V_X_MM), r4
    lms r4, (!V_Y_MM)
    from r4 : lob : cmp r10 : bmi .t_ny0 : nop
    from r4 : hib : swap : to r4 : or r10
.t_ny0:
    from r4 : hib : cmp r10 : bpl .t_ny1 : nop
    from r10 : swap : move r1, r0 : with r4 : lob : with r4 : or r1
.t_ny1:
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
    from r11 : stw (r4) : move r11, r3

.t_next:
    dec r12 : beq .t_done : nop
    iwt r15, #.t_lp : nop
.t_done:
    sms (!V_PROJ_PTR), r11
    iwt r15, #GsuShadeBuckets : nop

assert pc() <= $019400, "Block 9 exceeded 512B!"

incsrc "gsu_raster_core.inc"


; ============================================================================
; BLOCK 12 ($01:9800): GsuShadeBuckets — Real-Time View-Space 3D Depth + Overhead Key-Light Shading!
;   Walks BUCKET_HEAD[0..255] ONCE/frame -> computes shade = clamp(7 - ((z_idx - V_Z_NEAR) >> 3), 0, 7)
;   per bucket + overhead key light (+1 if sy < 74) -> highlights physically glide across curved glass!
; ============================================================================
org $019800

GsuShadeBuckets:
    cache
    iwt r2, #!BUCKET_HEAD
    ibt r1, #0                      ; R1 = z_idx (0..255)
    lms r8, (!V_Z_NEAR)
    iwt r10, #208                   ; col >= 208 -> 60 FPS cyclic bioluminescent rings (keep untouched!)
    iwt r13, #$00FF                 ; R13 = (max_z << 8) | min_z -> prunes ~190 empty buckets in GsuRasterize!
    iwt r12, #176                   ; z_idx never exceeds ~160 at camdist<=19800 -> skip 80 empty tail buckets!

.sb_bkt:
    ldw (r2) : move r3, r0
    inc r0 : beq .sb_nxt_bkt : nop

    ; Update exact V_Z_MM (min_z = first non-empty bucket, max_z = last non-empty bucket!)
    from r13 : lob : inc r0 : hib : beq .sb_has_min : nop ; $FF + 1 = $0100 -> hib == 1!
    from r1 : swap : or r1 : move r13, r0 : bra .sb_zmm_ok : nop
.sb_has_min:
    from r13 : lob : move r4, r0 : from r1 : swap : to r13 : or r4
.sb_zmm_ok:

    ; Compute bucket view-space depth shade R6 = clamp(7 - ((z_idx - V_Z_NEAR) >> 3), 0, 7)
    from r1 : sub r8 : bpl .sb_dz0 : nop
    ibt r0, #0
.sb_dz0:
    lsr : lsr : lsr
    ibt r9, #7 : from r9 : sub r0 : bpl .sb_sh0 : nop
    ibt r0, #0
.sb_sh0:
    move r6, r0                     ; R6 = base depth shade (0=deep back shadow .. 7=blazing front!)

.sb_node:
    to r4 : ldw (r3) : inc r3 : inc r3 ; R4 = (sy+16)<<8 | (sx+16)
    to r5 : ldw (r3)                   ; R5 = (col<<8) | r_px
    from r5 : hib : cmp r10 : bge .sb_keep : nop ; keep 60 FPS cyclic colors (208..255) untouched!
    ; Overhead 3D key light: upper hemisphere (sy+16 < 74) gets +1 specular boost (clamped <= 7)!
    move r7, r6
    ibt r0, #74 : from r4 : hib : cmp r0 : bge .sb_ap : nop
    from r7 : cmp r9 : bge .sb_ap : nop
    inc r7
.sb_ap:
    from r7 : swap : add r5 : stw (r3)
.sb_keep:
    ibt r0, #4 : with r3 : add r0
    ldw (r3) : move r3, r0
    inc r0 : bne .sb_node : nop

.sb_nxt_bkt:
    inc r2 : inc r2
    inc r1
    dec r12 : bne .sb_bkt : nop

    sms (!V_Z_MM), r13              ; Hand exact min_z..max_z to GsuFinalize -> GsuRasterize skips ~190 empty buckets!
    ibt r0, #!LUT_BANK : romb
    iwt r15, #GsuFinalize : nop

assert pc() <= $019A00, "Block 12 exceeded 512B!"
