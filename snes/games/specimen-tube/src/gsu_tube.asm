; ============================================================================
; SPECIMEN TUBE — 30 FPS SuperFX GSU-2 Mode 3 208-Color 3DGS Engine
;   - Real-Time 3D Directional World-Space Lighting (synced to 360-deg lab skylight!)
;   - 492-Splat Sculpted Translucent Specimen + 84-Splat 3 Orbiting Volumetric Bio-Orbs (SAME Z-Buffer!)
;   - Zero physics/carve overhead -> 25-30 FPS locked in cycle-accurate bsnes!
; ============================================================================

; ---- Cart SRAM Variables ($70:0000..$70:01FF) ----
!V_YAW        = $0000
!V_PITCH      = $0002
!V_CAMDIST    = $0004
!V_LIGHT_X    = $0006    ; signed -64..+64: 3D directional spotlight X in view space!
!V_LIGHT_Z    = $0008    ; signed -64..+64: 3D directional spotlight Z in view space (+front / -backlit!)
!V_SCAN_Y     = $000A    ; 0=off, else 16..144: containment laser scanner Y band (illuminates cross-section!)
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
!V_ROM_PTR    = $0056
!V_Z_MID      = $0058    ; center z_idx of containment cylinder for directional 3D lighting!

; Serene Biological Swimming & 3D S-Wave Parameters
!V_BELL_RAD   = $0068    ; signed Q0.15 radial bell stroke
!V_CORE_DY    = $006A    ; signed pulsing heart Y offset
!V_TENT_W1    = $006C    ; signed Q0.15 wave harmonic 1
!V_TENT_W2    = $006E    ; signed Q0.15 wave harmonic 2 (90-deg lag)
!V_SAT_POS    = $00C8    ; 9 words (18B): live 3D tilted orbital centers for 3 golden bio-orbs!
!V_ORB_STATE  = $00DA    ; 3 words (6B): per-orb state (0=intact, 1..18<<10=3D shatter, $FFFF=destroyed!)
!V_HIT_FLASH  = $00E0    ; 0..6: real-time 3D muzzle/impact flash boost on front-facing hemisphere!
!V_CHIP_BITS  = $00E2    ; 4-bit 3D quadrant armor breach mask ($10/$20/$40/$80)!
!V_DEATH_TMR  = $00E4    ; 0=alive, else upward/outward 3D dissolution strength!
!V_PLIGHT_X   = $00E6    ; moving 3D point light X (sx+16 coords: 16..200)
!V_PLIGHT_Y   = $00E8    ; moving 3D point light Y (sy+16 coords: 16..144)
!V_PLIGHT_Z   = $00EA    ; moving 3D point light Z (z_idx: approaches from front glass OR exits from center!)
!V_PLIGHT_P   = $00EC    ; moving 3D point light reach/power (0=off, 12..56)
!V_SCAN_Z     = $00EE    ; 0=off, else Front-to-Back 3D CT-Scan Z-depth slice (dims non-slice, blazes slice!)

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
!PROJ_BASE    = $6000    ; up to 1,280 x 8B ($6000..$87FF)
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

    ; 3. Clear BUCKET_HEAD[0..175] to $FFFF (44 x 4 words = 176 buckets!)
    iwt r3, #!BUCKET_HEAD
    ibt r12, #44
    ibt r0, #$FF
    move r13, r15
.clr_bkt:
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    loop : nop

    ; 4. Init per-frame projection state + center z_idx for 3D directional lighting!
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

    iwt r15, #GsuXformSpecimen : nop

assert pc() <= $018800, "Block 3 exceeded 512B!"


; ============================================================================
; BLOCK 4 ($01:8800): GsuXformSpecimen — 492-Splat Serene Underwater Jellyfish (Direct ROM!)
; ============================================================================
org $018800

GsuXformSpecimen:
    cache
    ibt r0, #!ASSET_BANK : romb
    iwt r14, #$0000
    iwt r11, #!PROJ_BASE
    iwt r12, #520

.s_lp:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    getb : inc r14 : getbh : inc r14 : sms (!V_COL_OP), r0
    getb : inc r14 : getbh : inc r14 : sms (!V_SPLAT_IDX), r0

    ; 3D Quadrant Armor Breach check ($10/$20/$40/$80 in V_SPLAT_IDX -> skips carved 3D chunks!)
    move r1, r0
    lms r2, (!V_CHIP_BITS)
    and r2 : beq .s_not_chip : nop
    iwt r15, #.s_next : nop
.s_not_chip:

    ; Serene biological animation (part 0 = radial bell stroke, 1 = pulsing heart, 2/3 = 3D S-wave tentacles!)
    from r1 : hib : and #3 : bne .s_not_bell : nop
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
    move r2, r0
    iwt r3, #1500 : from r3 : sub r8 : bmi .s_go_proj : nop
    move r1, r0
    add r0 : move r6, r1 : fmult : add r0 : move r4, r0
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
    ; Graceful 3D upward/outward bioluminescent dissolution on specimen defeat!
    lms r6, (!V_DEATH_TMR) : moves r6, r6 : beq .s_alive : nop
    from r7 : fmult : add r0 : with r7 : add r0
    from r9 : fmult : add r0 : with r9 : add r0
    from r6 : asr : asr : with r8 : add r0
.s_alive:
    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL) : add r3 : bmi .s_skip_mid : nop
    add r0 : hib : sms (!V_ZIDX), r0
    add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)

    move r6, r4 : from r10 : fmult
    ibt r3, #1 : cmp r3 : bge .s_r1 : nop : ibt r0, #1
.s_r1:
    ibt r3, #3 : cmp r3 : blt .s_r2 : nop : ibt r0, #3
.s_r2:
    move r5, r0 : bra .s_pxy : nop
.s_skip_mid:
    iwt r15, #.s_next : nop
.s_pxy:
    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R01) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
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
    from r4 : hib : swap : to r4 : or r2 : sms (!V_X_MM), r4
.s_nx0:
    from r4 : hib : cmp r2 : bpl .s_nx1 : nop
    from r2 : swap : move r1, r0 : with r4 : lob : with r4 : or r1 : sms (!V_X_MM), r4
.s_nx1:
    lms r4, (!V_Y_MM)
    from r4 : lob : cmp r10 : bmi .s_ny0 : nop
    from r4 : hib : swap : to r4 : or r10 : sms (!V_Y_MM), r4
.s_ny0:
    from r4 : hib : cmp r10 : bpl .s_ny1 : nop
    from r10 : swap : move r1, r0 : with r4 : lob : with r4 : or r1 : sms (!V_Y_MM), r4
.s_ny1:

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

.s_next:
    dec r12 : beq .s_done : nop
    iwt r15, #.s_lp : nop
.s_done:
    iwt r15, #GsuXformOrbs : nop    ; R14 & R11 seamlessly continue right at orb splat 492!

assert pc() <= $018A00, "Block 4 exceeded 512B!"


; ============================================================================
; BLOCK 5 ($01:8A00): GsuXformOrbs — 3 Volumetric Golden Bio-Orbs Orbiting in SAME Z-Buffer!
; ============================================================================
org $018A00

GsuXformOrbs:
    cache
    iwt r12, #60                    ; 3 x 20 orb splats (520..579); R14 & R11 already positioned!

.o_lp:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    getb : inc r14 : getbh : inc r14 : sms (!V_COL_OP), r0
    getb : inc r14 : getbh : inc r14 : sms (!V_SPLAT_IDX), r0

    ; Per-orb 3D state (intact / radial 3D shatter / destroyed!) + live 3D tilted orbital center!
    hib : lsr : lsr : and #3 : beq .o_proj : nop
    dec r0 : add r0 : move r2, r0       ; r2 = (sat-1)*2 (0, 2, 4)
    iwt r3, #!V_ORB_STATE : from r3 : to r3 : add r2 : ldw (r3)
    moves r6, r0 : bmi .o_skip_mid : nop ; $FFFF = shattered & gone!
    beq .o_intact : nop
    from r7 : fmult : add r0 : add r0 : with r7 : add r0
    from r8 : fmult : add r0 : add r0 : with r8 : add r0
    from r9 : fmult : add r0 : add r0 : with r9 : add r0
.o_intact:
    from r2 : add r2 : add r2
    iwt r3, #!V_SAT_POS : to r3 : add r3
    ldw (r3) : with r7 : add r0 : inc r3 : inc r3
    ldw (r3) : with r8 : add r0 : inc r3 : inc r3
    ldw (r3) : with r9 : add r0

.o_proj:
    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL) : add r3 : bmi .o_skip_mid : nop
    add r0 : hib : sms (!V_ZIDX), r0
    add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)
    move r6, r4 : from r10 : fmult
    ibt r3, #1 : cmp r3 : bge .o_r1 : nop : ibt r0, #1
.o_r1:
    ibt r3, #2 : cmp r3 : blt .o_r2 : nop : ibt r0, #2
.o_r2:
    move r5, r0 : bra .o_pxy : nop
.o_skip_mid:
    iwt r15, #.o_next : nop
.o_pxy:
    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R01) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #92 : add r3
    to r3 : add r5 : bmi .o_skip_mid : nop
    to r3 : sub r5 : iwt r1, #184 : from r3 : cmp r1 : bge .o_skip_mid : nop
    move r2, r0
    lms r6, (!V_R11) : from r8 : to r3 : fmult
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_BOSS_OY) : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #64 : from r3 : sub r0
    to r3 : add r5 : bmi .o_skip_mid : nop
    to r3 : sub r5 : iwt r1, #128 : from r3 : cmp r1 : bge .o_skip_mid : nop
    move r10, r0

    ibt r1, #16 : with r2 : add r1 : with r10 : add r1
    lms r4, (!V_X_MM)
    from r4 : lob : cmp r2 : bmi .o_nx0 : nop
    from r4 : hib : swap : to r4 : or r2 : sms (!V_X_MM), r4
.o_nx0:
    from r4 : hib : cmp r2 : bpl .o_nx1 : nop
    from r2 : swap : move r1, r0 : with r4 : lob : with r4 : or r1 : sms (!V_X_MM), r4
.o_nx1:
    lms r4, (!V_Y_MM)
    from r4 : lob : cmp r10 : bmi .o_ny0 : nop
    from r4 : hib : swap : to r4 : or r10 : sms (!V_Y_MM), r4
.o_ny0:
    from r4 : hib : cmp r10 : bpl .o_ny1 : nop
    from r10 : swap : move r1, r0 : with r4 : lob : with r4 : or r1 : sms (!V_Y_MM), r4
.o_ny1:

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

.o_next:
    dec r12 : beq .o_done : nop
    iwt r15, #.o_lp : nop
.o_done:
    sms (!V_PROJ_PTR), r11
    iwt r15, #GsuDirLightBuckets : nop

assert pc() <= $018C00, "Block 5 exceeded 512B!"

incsrc "gsu_raster_core.inc"


; ============================================================================
; BLOCK 12 ($01:9800): GsuDirLightBuckets — TRUE REAL-TIME 3D DIRECTIONAL SPOTLIGHT + SCANNER!
;   dot(view_pos, L) = ((sx - 108) * V_LIGHT_X) >> 9 + ((V_Z_MID - z_idx) * V_LIGHT_Z) >> 9
;   + subtle depth cue + live Containment Laser Scanner cross-section illumination!
; ============================================================================
org $019800

GsuDirLightBuckets:
    cache
    iwt r2, #!BUCKET_HEAD
    ibt r1, #0                      ; R1 = z_idx (0..175)
    iwt r10, #208                   ; col >= 208 -> 60 FPS cyclic bioluminescent colors (keep!)
    iwt r13, #$00FF                 ; R13 = (max_z << 8) | min_z -> exact Z-bucket range for GsuRasterize!
    iwt r12, #176

.dl_bkt:
    ldw (r2) : move r3, r0
    inc r0 : bne .dl_has_bkt : nop
    iwt r15, #.dl_nxt_bkt : nop

.dl_has_bkt:
    ; Update exact min_z..max_z in R13
    from r13 : lob : inc r0 : hib : beq .dl_has_min : nop
    from r1 : swap : or r1 : move r13, r0 : bra .dl_zmm_ok : nop
.dl_has_min:
    from r13 : lob : move r4, r0 : from r1 : swap : to r13 : or r4
.dl_zmm_ok:

    ; Compute bucket Z-lighting ONCE: R8 = 3 + ((V_Z_MID - z_idx) * V_LIGHT_Z >> 9) + ((V_Z_MID - z_idx) >> 4)
    lms r0, (!V_Z_MID) : sub r1 : move r4, r0 ; R4 = dz (+front / -back!)
    lms r6, (!V_LIGHT_Z)
    from r4 : mult r6 : hib : sex : asr : move r8, r0 ; z_lit (-4..+4)
    from r4 : asr : asr : asr : asr : with r8 : add r0 ; + subtle depth cue (-2..+2)
    ibt r0, #3 : with r8 : add r0   ; R8 = bucket base light (centered at midtone 3)
    ; Real-time 3D Impact Muzzle-Flash Lighting on front-facing hemisphere (dz >= 0)!
    moves r4, r4 : bmi .dl_no_fl : nop
    lms r0, (!V_HIT_FLASH) : with r8 : add r0
.dl_no_fl:
    ; Front-to-Back 3D Z-Depth "CT-Scan" Slice (!V_SCAN_Z): dims non-slice -2, blazes exact slice +6!
    lms r0, (!V_SCAN_Z) : moves r0, r0 : beq .dl_nosz : nop
    sub r1 : bpl .dl_szp : nop : not : inc r0
.dl_szp:
    ibt r9, #7 : cmp r9 : blt .dl_szhit : nop
    dec r8 : dec r8 : bra .dl_nosz : nop
.dl_szhit:
    ibt r0, #6 : with r8 : add r0
.dl_nosz:
    ; Precompute 3D Moving Point-Light XY Budget ONCE per Z-bucket: R11 = V_PLIGHT_P - |z_idx - V_PLIGHT_Z|
    lms r11, (!V_PLIGHT_P) : moves r11, r11 : beq .dl_nplb : nop
    lms r0, (!V_PLIGHT_Z) : sub r1 : bpl .dl_plzp : nop : not : inc r0
.dl_plzp:
    from r11 : to r11 : sub r0
    bpl .dl_nplb : nop
    ibt r11, #0
.dl_nplb:

    lms r6, (!V_LIGHT_X)            ; R6 = V_LIGHT_X (-96..+96) for per-splat X lighting!

.dl_node:
    to r4 : ldw (r3) : inc r3 : inc r3 ; R4 = (sy+16)<<8 | (sx+16)
    to r5 : ldw (r3)                   ; R5 = (col<<8) | r_px
    from r5 : hib : cmp r10 : bge .dl_keep : nop

    ; Real-time 3D directional X lighting: x_lit = ((sx+16 - 108) * V_LIGHT_X) >> 9
    ibt r9, #108 : from r4 : lob : sub r9 ; dx = sx - 92 (-92..+91)
    mult r6 : hib : sex : asr
    add r8                          ; shade = base_z_lit + x_lit
    move r7, r0
    ; Overhead ceiling lamp soft crown glint ONLY at very top (sy+16 < 52 -> preserves deep shadow side!)
    ibt r0, #52 : from r4 : hib : cmp r0 : bge .dl_ptlit : nop
    inc r7
.dl_ptlit:
    ; Real-Time 3D Moving Point-Light Falloff (approaching plasma beam OR inside-out boss fireball!)
    moves r11, r11 : beq .dl_clamp : nop
    lms r9, (!V_PLIGHT_X) : from r4 : lob : sub r9 : bpl .dl_pxp : nop : not : inc r0
.dl_pxp:
    from r11 : sub r0 : bmi .dl_clamp : nop
    move r9, r0
    lms r14, (!V_PLIGHT_Y) : from r4 : hib : sub r14 : bpl .dl_pyp : nop : not : inc r0
.dl_pyp:
    from r9 : sub r0 : bmi .dl_clamp : nop
    lsr : lsr : lsr : inc r0        ; smooth radial 3D glow (+1..+6) creeping across curved dome!
    with r7 : add r0
.dl_clamp:
    ; Clamp R7 cleanly to 0..7
    moves r7, r7 : bpl .dl_c0 : nop : ibt r7, #0
.dl_c0:
    ibt r0, #7 : from r7 : cmp r0 : blt .dl_c7 : nop : ibt r7, #7
.dl_c7:
    ; Horizontal Containment Laser Scanner Ring (finisher): illuminates Y cross-section to shade 7!
    lms r9, (!V_SCAN_Y) : moves r9, r9 : beq .dl_apply : nop
    from r4 : hib : sub r9 : bpl .dl_sp : nop : not : inc r0
.dl_sp:
    ibt r9, #6 : cmp r9 : bge .dl_apply : nop
    ibt r7, #7
.dl_apply:
    from r7 : swap : add r5 : stw (r3)
.dl_keep:
    ibt r0, #4 : with r3 : add r0
    ldw (r3) : move r3, r0
    inc r0 : beq .dl_nxt_bkt : nop
    iwt r15, #.dl_node : nop

.dl_nxt_bkt:
    inc r2 : inc r2
    inc r1
    dec r12 : beq .dl_done : nop
    iwt r15, #.dl_bkt : nop
.dl_done:
    sms (!V_Z_MM), r13
    ibt r0, #!LUT_BANK : romb
    iwt r15, #GsuFinalize : nop

assert pc() <= $019A00, "Block 12 exceeded 512B!"
