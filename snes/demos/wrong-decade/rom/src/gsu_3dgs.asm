; ============================================================================
; WRONG DECADE — SuperFX GSU-2 3D Gaussian Splatting + VFX Engine (Bank $01)
; ============================================================================
; Every cache block is strictly <= 512 bytes (100% SuperFX I-cache resident!):
;   Block 0  ($01:8000): GsuEntry       — CMD dispatch (3DGS vs MinGRU), LUT copy, Dirty Clear, Buckets, Cam R
;   Block 1  ($01:8200): GsuProjAnchors — Project 3D anchors (spout/ears) & MRI cut_y -> SRAM + VFX dispatch
;   Block 2  ($01:8400): GsuRasterize   — Stamp r=1..4 + 3-Zone SPAN_PACKED r=5..15 (160x128 & 128x96!)
;   Block 3  ($01:8600): GsuXformStd    — Fast Zero-ROMBR Transform + Fission RadScale/Breath + Kaleidoscope
;   Block 4  ($01:8800): GsuXformGBuf   — Trick B G-Buffer (base+norm_bin) + Back-Face Cull (1993 <-> 2026!)
;   Block 5  ($01:8A00): GsuVfxTwist    — 3D Helix Twist (live amplitude from lead pitch / bass ENVX)
;   Block 6  ($01:8C00): GsuVfxWobble   — 3D Jelly Wobble + Snare/Landing Squash
;   Block 7  ($01:8E00): GsuVfxShatter  — Dragon Shatter + Helical Particle Vortex + Fly-Through
;   Block 8  ($01:9000): GsuVfxInvSlice — Inverted MRI Slice (top-to-bottom reveal + laser cut edge)
;   Block 9  ($01:9200): GsuVfxMorph    — Dual-Palette 768<->768 Morph & Vortex->1993/2026 Assembly
;   Block 10 ($01:9400): GsuXformSram   — Project !VFX_BUF -> !PROJ_BASE (160x128 & 128x96 + RadScale)
;   Block 11 ($01:9600): GsuFinalize    — Tight Dirty Bounds Finalizer + Fast 2x2 Point Cloud Rasterizer
;   Block 12 ($01:9800): GsuRasterClip  — Clipped Edge-Splat Rasterizer (dynamic VIEW_W / VIEW_H)
;   Block 13 ($01:9A00): GsuVfxRelight  — Bunny Relight Setup & Fused Relight Transform
;   Block 14 ($01:9C00): GsuRelightXform— Fused Relight + Transform (ZERO VFX_BUF!)
;   Block 15 ($01:9E00): GsuVfxImplode  — Act 0 Single Pulsing Splat + Act V Implode-to-One-Splat
; ============================================================================

; ============================================================================
; BLOCK 0 ($01:8000): GsuEntry — CMD Dispatch, LUT Copy, Dirty Clear, Buckets, Cam R
; ============================================================================
org $018000
arch superfx

GsuEntry:
    cache
    ibt r0, #$00
    ramb                    ; RAMBR = $00 (64 KB Cart SRAM)
    cmode                   ; POR = $00 (color 0 transparent)

    ; Dispatch by V_GSU_CMD: 0=3DGS, 1=MinGRU (reads M_CMD at $F680!)
    lms r0, (!V_GSU_CMD)
    moves r0, r0 : beq .go_3dgs : nop
    iwt r15, #GsuMlEntry : nop

.go_3dgs:
    ibt r0, #!LUT_BANK : romb

    ; 1. One-time copy of INV_Z_LUT ($F400), SIN_LUT ($F000), & NORM_BIN_ROM ($EE00) -> SRAM
    lms r0, (!V_INVZ_RDY)
    moves r0, r0 : bne .invz_rdy : nop
    iwt r14, #!INV_Z_LUT : iwt r3, #!INV_Z_SRAM : iwt r12, #256 : move r13, r15
.cp_invz:
    getb : inc r14 : getbh : inc r14 : stw (r3) : inc r3 : inc r3 : loop : nop
    iwt r14, #!SIN_LUT : iwt r3, #!SIN_LUT_SRAM : iwt r12, #256 : move r13, r15
.cp_sin:
    getb : inc r14 : getbh : inc r14 : stw (r3) : inc r3 : inc r3 : loop : nop
    iwt r14, #!NORM_BIN_ROM : iwt r3, #!NORM_BIN_SRAM : iwt r12, #128 : move r13, r15
.cp_nbin:
    getb : inc r14 : getbh : inc r14 : stw (r3) : inc r3 : inc r3 : loop : nop
    ibt r0, #1 : sms (!V_INVZ_RDY), r0
.invz_rdy:

    ; 2. Dirty 2D tile-box clear of FB ($0400, $0400 B/col, 64 B/tile)
    lms r1, (!V_MIN_TX) : lms r2, (!V_MAX_TX)
    from r2 : sub r1 : bmi .clr_fb_done : nop
    inc r0 : move r4, r0
    lms r5, (!V_MIN_TY) : lms r6, (!V_MAX_TY)
    from r6 : sub r5 : bmi .clr_fb_done : nop
    inc r0 : add r0 : add r0 : add r0 : move r7, r0
    from r5 : add r5 : add r0 : add r0 : add r0 : add r0 : add r0 : move r5, r0
    from r1 : lob : swap : add r0 : add r0
    iwt r3, #!FB_BASE : add r3 : add r5 : move r8, r0
    iwt r9, #$0400 : ibt r0, #$00
.clr_col_lp:
    move r3, r8 : move r12, r7 : move r13, r15
.clr_fb:
    stw (r3) : inc r3 : inc r3 : stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3 : stw (r3) : inc r3 : inc r3
    loop : nop
    with r8 : add r9 : dec r4 : bne .clr_col_lp : nop
.clr_fb_done:

    ; 3. Clear BUCKET_HEAD[0..255] to $FFFF
    iwt r3, #!BUCKET_HEAD : ibt r12, #64 : ibt r0, #$FF : move r13, r15
.clr_bkt:
    stw (r3) : inc r3 : inc r3 : stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3 : stw (r3) : inc r3 : inc r3
    loop : nop

    ; 4. Build 3x3 Camera Rotation Matrix R(yaw, pitch) from !SIN_LUT_SRAM
    iwt r3, #$00FF : ibt r2, #64
    lms r1, (!V_YAW)
    from r1 : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4 : to r7 : ldw (r4) ; sy
    from r1 : add r2 : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4 : to r8 : ldw (r4) ; cy
    lms r1, (!V_PITCH)
    from r1 : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4 : to r9 : ldw (r4) ; sp
    from r1 : add r2 : and r3 : add r0 : iwt r4, #!SIN_LUT_SRAM : to r4 : add r4 : to r10 : ldw (r4) ; cp

    sms (!V_R00), r8
    ibt r0, #0 : sms (!V_R01), r0
    sms (!V_R02), r7
    sms (!V_R11), r10
    sms (!V_R21), r9
    move r6, r7 : from r9 : fmult : rol : sms (!V_R10), r0
    ibt r0, #0 : sub r10 : fmult : rol : sms (!V_R20), r0
    move r6, r8 : ibt r0, #0 : sub r9 : fmult : rol : sms (!V_R12), r0
    from r10 : fmult : rol : sms (!V_R22), r0

    ; v9 Optical Dolly Zoom: pre-scale projection Row 2 ONCE/frame by Q1.14 V_PERSP_K!
    ;   V_Z2i = fmult(V_R2i, V_PERSP_K) -> leaves V_R20..22 untouched for cull/slice/relight!
    lms r6, (!V_PERSP_K)
    lms r0, (!V_R20) : fmult : sms (!V_Z20), r0
    lms r0, (!V_R21) : fmult : sms (!V_Z21), r0
    lms r0, (!V_R22) : fmult : sms (!V_Z22), r0

    ; 5. Init per-frame projection state & viewport dims (160x128 vs Kaleidoscope 128x96)
    lms r0, (!V_CAMDIST) : iwt r3, #8192 : sub r3 : sms (!V_CAM_REL), r0
    ibt r0, #0 : sms (!V_VISCNT), r0 : sms (!V_SPLAT_IDX), r0 : sms (!V_SOLID_W), r0
    ibt r0, #1 : sms (!V_MAX_R), r0
    iwt r0, #$00FF : sms (!V_X_MM), r0 : sms (!V_Y_MM), r0 : sms (!V_Z_MM), r0
    iwt r0, #!PROJ_BASE : sms (!V_PROJ_PTR), r0
    iwt r0, #!VFX_BUF : sms (!V_VFX_PTR), r0
    lms r0, (!V_SPLOFF) : sms (!V_SPLCUR), r0

    iwt r15, #GsuProjAnchors : nop

GsuBlock0End:
assert pc() <= $018200, "GSU Block 0 exceeded 512 bytes!"

; ============================================================================
; BLOCK 1 ($01:8200): GsuProjAnchors — Set Viewport, Project Spout/Ears & MRI Cut Y, Dispatch
; ============================================================================
org $018200

GsuProjAnchors:
    cache
    ; Set viewport constants: normal 160x128 (cx=80,cy=64) vs Kaleidoscope 128x96 (cx=127,cy=95)
    lms r0, (!V_FLAGS) : and #4 : bne .vp_kal : nop
    iwt r0, #160 : sms (!V_VIEW_W), r0
    ibt r0, #127 : inc r0 : sms (!V_VIEW_H), r0 ; 128
    ibt r0, #80  : sms (!V_CX), r0
    ibt r0, #64  : sms (!V_CY), r0
    bra .vp_done : nop
.vp_kal:
    ibt r0, #127 : inc r0 : sms (!V_VIEW_W), r0 ; 128
    ibt r0, #96  : sms (!V_VIEW_H), r0
    lms r0, (!V_FLAGS) : ibt r3, #16 : and r3 : bne .vp_kal_c : nop
    ibt r0, #64  : sms (!V_CX), r0              ; Quadrant-centered (4-way lotus mandala!)
    ibt r0, #48  : sms (!V_CY), r0
    bra .vp_done : nop
.vp_kal_c:
    ibt r0, #127 : sms (!V_CX), r0              ; Screen-center corner (127,95) -> FULL-SCREEN 256x192 4D Portal!
    ibt r0, #95  : sms (!V_CY), r0
.vp_done:

    ; Project Anchor 0 (spout / L-ear) if V_ANCHOR_EN & 1
    lms r0, (!V_ANCHOR_EN) : and #1 : beq .no_a0 : nop
    lms r7, (!V_ANC0_X) : lms r8, (!V_ANC0_Y) : lms r9, (!V_ANC0_Z)
    lms r6, (!V_Z20) : from r7 : to r3 : fmult
    lms r6, (!V_Z21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_Z22) : from r9 : fmult : with r3 : add r0
    with r3 : add r3
    lms r0, (!V_CAM_REL) : add r3 : bmi .a0_bad : nop
    add r0 : hib : add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)
    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : lms r3, (!V_CX) : add r3 : sms (!V_ANC0_SX), r0
    lms r6, (!V_R10) : from r7 : to r3 : fmult
    lms r6, (!V_R11) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : lms r3, (!V_CY) : from r3 : sub r0 : sms (!V_ANC0_SY), r0
    bra .no_a0 : nop
.a0_bad:
    ibt r0, #$FF : sms (!V_ANC0_SX), r0
.no_a0:

    ; Project Anchor 1 (R-ear) if V_ANCHOR_EN & 2
    lms r0, (!V_ANCHOR_EN) : and #2 : beq .no_a1 : nop
    lms r7, (!V_ANC1_X) : lms r8, (!V_ANC1_Y) : lms r9, (!V_ANC1_Z)
    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL) : add r3 : bmi .a1_bad : nop
    add r0 : hib : add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)
    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : lms r3, (!V_CX) : add r3 : sms (!V_ANC1_SX), r0
    lms r6, (!V_R10) : from r7 : to r3 : fmult
    lms r6, (!V_R11) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : lms r3, (!V_CY) : from r3 : sub r0 : sms (!V_ANC1_SY), r0
    bra .no_a1 : nop
.a1_bad:
    ibt r0, #$FF : sms (!V_ANC1_SX), r0
.no_a1:

    ; Project MRI Slice plane (0, V_CUT_Y, 0) -> V_CUT_SY if V_ANCHOR_EN & 4
    lms r0, (!V_ANCHOR_EN) : and #4 : beq .no_cut : nop
    lms r8, (!V_CUT_Y)
    lms r6, (!V_R21) : from r8 : fmult : lms r3, (!V_CAM_REL) : add r3
    bpl .cut_z_ok : nop : ibt r0, #0
.cut_z_ok:
    add r0 : hib : add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)
    lms r6, (!V_R11) : from r8 : fmult : move r6, r4 : fmult
    lms r3, (!V_CY) : from r3 : sub r0 : sms (!V_CUT_SY), r0
.no_cut:

    ; Dispatch by V_VFX_MODE (0..7)
    lms r0, (!V_VFX_MODE)
    moves r0, r0 : bne .chk1 : nop
    ; Mode 0: Check G-buffer / Back-Face Cull flags (bits 0 or 1)
    lms r0, (!V_FLAGS) : and #3 : beq .go_std : nop
    iwt r15, #GsuXformGBuf : nop
.go_std:
    iwt r15, #GsuXformStd : nop
.chk1:
    dec r0 : bne .chk2 : nop : iwt r15, #GsuVfxRelight : nop
.chk2:
    dec r0 : bne .chk3 : nop : iwt r15, #GsuVfxTwist : nop
.chk3:
    dec r0 : bne .chk4 : nop : iwt r15, #GsuVfxWobble : nop
.chk4:
    dec r0 : bne .chk5 : nop : iwt r15, #GsuVfxShatter : nop
.chk5:
    dec r0 : bne .chk6 : nop : iwt r15, #GsuVfxInvSlice : nop
.chk6:
    dec r0 : bne .chk7 : nop : iwt r15, #GsuVfxMorph : nop
.chk7:
    dec r0 : bne .chk8 : nop : iwt r15, #GsuVfxImplode : nop
.chk8:
    iwt r15, #GsuVfxLsdMorph : nop  ; Modes 8, 9, 10: v6 Real-Model LSD Morph -> Vortex / Kelvin Sphere Invert!

GsuBlock1End:
assert pc() <= $018400, "GSU Block 1 exceeded 512 bytes!"

; ============================================================================
; BLOCK 2 ($01:8400): GsuRasterize — Stamp r=1..4 + 3-Zone SPAN_PACKED r=5..15
; Supports BOTH 160x128 AND 128x96 Kaleidoscope via V_VIEW_W / V_VIEW_H!
; ============================================================================
org $018400

GsuRasterize:
    cache
    lms r0, (!V_MAX_Z) : add r0 : bra GsuRasterBktEnt : nop

GsuRasterResume:
    cache
    iwt r15, #GsuRasterSplatDone : nop

.next_bkt:
    lms r0, (!V_BUCKET) : dec r0 : dec r0
    lms r3, (!V_END_BKT) : cmp r3 : bge GsuRasterBktEnt : nop
    rpix
    stop
    nop

GsuRasterBktEnt:
    sms (!V_BUCKET), r0
    iwt r3, #!BUCKET_HEAD
    to r3 : add r3
    ldw (r3)
    inc r0
    beq GsuRasterResume_next_bkt : dec r0

.node_loop:
    move r3, r0
    to r4 : ldw (r3) : inc r3 : inc r3
    to r5 : ldw (r3) : inc r3 : inc r3
    to r6 : ldw (r3) : inc r3 : inc r3
    ldw (r3)
    sms (!V_NEXT), r0

    from r5 : hib : color
    from r5 : to r8 : lob
    from r8 : to r9 : add r8 : inc r9

    ibt r3, #16
    from r4 : lob : sub r3 : move r10, r0
    sub r8 : bmi .go_clip : nop
    swap : to r9 : or r9
    from r10 : add r8 : lms r12, (!V_VIEW_W) : cmp r12 : bge .go_clip : nop
    from r4 : hib : sub r3 : move r10, r0
    sub r8 : bmi .go_clip : nop
    move r2, r0
    from r10 : add r8 : lms r12, (!V_VIEW_H) : cmp r12 : blt .unclip_ok : nop
.go_clip:
    iwt r15, #GsuRasterClip : nop

.unclip_ok:
    from r8 : sub #5 : bpl .big_splat : nop
if !ENABLE_ANISO
    iwt r15, #GsuRasterAniso : nop
else
    ; Fast bitmask stamp engine (r=1..4, circular isotropic)
    from r9 : to r10 : hib
    from r6 : hib : move r4, r0
    lsr : lsr : add r2 : and #3
    add r0 : add r0 : move r3, r0
    from r4 : add r10 : and #3
    to r5 : or r3

    ibt r3, #$6F : from r8 : add r3 : swap : move r3, r0
    from r6 : lob : add r0 : to r14 : add r3
    getb : inc r14 : getbh : move r4, r0

    from r9 : to r3 : lob
    from r8 : sub #4 : bne .st_1b : nop
    with r3 : add r3
.st_1b:
    from r5 : umult r3 : to r14 : add r4
    from r9 : to r12 : lob

.st_row:
    from r8 : sub #4 : beq .st_w16 : nop
    getb : inc r14 : swap : bra .st_go : nop
.st_w16:
    getb : inc r14 : getbh : inc r14
.st_go:
    moves r0, r0 : beq .st_nx : nop
    move r1, r10
.st_bit:
    add r0 : bcc .sb0 : inc r1 : dec r1 : plot
.sb0:
    add r0 : bcc .sb1 : inc r1 : dec r1 : plot
.sb1:
    moves r0, r0 : bne .st_bit : nop
.st_nx:
    inc r2
    dec r12 : bne .st_row : nop
    iwt r15, #GsuRasterSplatDone : nop
endif

.big_splat:
    from r6 : lob : swap : lsr : lsr : lsr
    iwt r3, #!THRESH_LUT : to r11 : add r3
    from r6 : hib : swap : move r7, r0
    from r9 : lob : to r7 : or r7

    from r8 : add r8 : add r0
    iwt r6, #!R_META_OFF : to r14 : add r6
    getb : inc r14 : getbh : inc r14 : move r10, r0
    getb : inc r14 : getbh : sms (!V_ROW_ID), r0

.row_loop:
    from r7 : hib : lsr : lsr : add r2 : and #3
    mult #8 : to r4 : add r11

    from r4 : to r14 : add #7 : getb
    swap : iwt r3, #!SPAN_PACKED : add r3
    lms r6, (!V_ROW_ID) : to r14 : add r6
    inc r6 : sms (!V_ROW_ID), r6
    from r9 : to r1 : hib
    getb
    moves r0, r0 : bne .has_span : nop

    from r9 : to r8 : lob
    ibt r6, #0
    bra .load_th : nop

.has_span:
    to r6 : and #15
    with r1 : add r6
    lsr : lsr : lsr : lsr
    bne .do_3zone : nop

    from r9 : lob : sub r6 : to r8 : sub r6
    bra .load_th : nop

.do_3zone:
    sms (!V_TH_ROW), r4
    move r3, r0
    add r0 : dec r0 : move r12, r0 : sms (!V_SOLID_W), r12
    from r9 : lob : lsr : inc r0 : sub r6 : to r8 : sub r3
    sms (!V_WL), r8
    beq .zone2_solid : nop

.load_th:
    from r7 : hib : add r1 : and #3
    to r14 : add r4
    to r3 : getb : inc r14
    to r4 : getb : inc r14
    to r5 : getb : inc r14
    getb
    from r10 : to r14 : add r6
    move r6, r0
    getb
.ds_lp:
    from r3 : cmp r0 : bge .q0 : inc r1 : dec r1 : plot
.q0: inc r14 : dec r8 : beq .ds_done : getb
    from r4 : cmp r0 : bge .q1 : inc r1 : dec r1 : plot
.q1: inc r14 : dec r8 : beq .ds_done : getb
    from r5 : cmp r0 : bge .q2 : inc r1 : dec r1 : plot
.q2: inc r14 : dec r8 : beq .ds_done : getb
    from r6 : cmp r0 : bge .q3 : inc r1 : dec r1 : plot
.q3: inc r14 : dec r8 : bne .ds_lp : getb

.ds_done:
    lms r12, (!V_SOLID_W) : moves r12, r12 : beq .row_next : nop

.zone2_solid:
    ibt r0, #0 : sms (!V_SOLID_W), r0
    move r13, r15
.solid_lp:
    loop
    plot
    lms r8, (!V_WL) : moves r8, r8 : beq .row_next : nop
    from r9 : hib : from r1 : to r6 : sub r0
    lms r4, (!V_TH_ROW)
    bra .load_th : nop

.row_next:
    from r9 : lob : with r10 : add r0
    inc r2
    dec r7 : from r7 : lob : beq GsuRasterSplatDone : nop
    iwt r15, #.row_loop : nop

GsuRasterSplatDone:
    lms r0, (!V_NEXT) : inc r0 : bne .next_node : dec r0
    iwt r15, #GsuRasterResume_next_bkt : nop
.next_node:
    iwt r15, #GsuRasterBktEnt_node_loop : nop

GsuBlock2End:
assert pc() <= $018600, "GSU Block 2 exceeded 512 bytes!"

; ============================================================================
; BLOCK 3 ($01:8600): GsuXformStd — Fast Zero-ROMBR Transform + Fission RadScale/Breath + Kaleidoscope
; ============================================================================
org $018600

GsuXformStd:
    cache
    lms r12, (!V_NSPLATS)
    moves r12, r12 : bne .go : nop
    iwt r15, #GsuFinalize : nop
.go:
    lms r0, (!V_SPLBANK) : romb
    lms r14, (!V_SPLOFF)
    iwt r11, #!PROJ_BASE
    ibt r13, #0

.lp:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14

    lms r6, (!V_Z20) : from r7 : to r3 : fmult
    lms r6, (!V_Z21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_Z22) : from r9 : fmult : with r3 : add r0
    with r3 : add r3
    lms r0, (!V_CAM_REL) : add r3
    bpl .zok : nop : iwt r15, #.cull : nop
.zok:
    add r0 : hib : move r6, r0
    swap : with r13 : and #15 : to r13 : or r13
    from r6 : add r6 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)

    ; r_px = fmult(rad, inv_z), optionally scaled by Q4.4 V_RAD_SCALE (bit3) & capped to r<=4 fast stamp (bit4)!
    move r6, r4 : from r10 : fmult
    move r5, r0
    lms r0, (!V_FLAGS) : and #8 : beq .no_rs : nop
    lms r6, (!V_RAD_SCALE) : from r5 : umult r6 : add #8 : lsr : lsr : lsr : lsr : move r5, r0
.no_rs:
    ibt r3, #1 : from r5 : cmp r3 : bge .rmin : nop : ibt r5, #1
.rmin:
    ibt r3, #15
    lms r0, (!V_FLAGS) : and #8 : beq .rm_chk : nop
    ; Fast-stamp cap: if V_RAD_SCALE high bit ($8000) set, cap r <= 4 (blazing 15 FPS stamp path!)
    lms r0, (!V_RAD_SCALE) : moves r0, r0 : bpl .rm_chk : nop : ibt r3, #4
.rm_chk:
    from r5 : cmp r3 : blt .rmax : nop : move r5, r3
.rmax:

    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : lms r3, (!V_CX) : add r3
    to r3 : add r5 : bpl .xlo : nop : iwt r15, #.cull : nop
.xlo:
    to r3 : sub r5 : lms r1, (!V_VIEW_W) : from r3 : cmp r1 : blt .xhi : nop : iwt r15, #.cull : nop
.xhi:
    move r2, r0

    lms r6, (!V_R10) : from r7 : to r3 : fmult
    lms r6, (!V_R11) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : lms r3, (!V_CY) : from r3 : sub r0
    to r3 : add r5 : bpl .ylo : nop : iwt r15, #.cull : nop
.ylo:
    to r3 : sub r5 : lms r1, (!V_VIEW_H) : from r3 : cmp r1 : blt .yhi : nop : iwt r15, #.cull : nop
.yhi:
    ibt r1, #16 : to r10 : add r1 : with r2 : add r1

    lms r4, (!V_X_MM)
    from r4 : to r1 : lob : from r2 : cmp r1 : bge .nx0 : nop
    from r4 : hib : swap : to r4 : or r2 : sms (!V_X_MM), r4
.nx0:
    from r4 : to r1 : hib : from r2 : cmp r1 : blt .nx1 : nop
    from r2 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_X_MM), r4
.nx1:
    lms r4, (!V_Y_MM)
    from r4 : to r1 : lob : from r10 : cmp r1 : bge .ny0 : nop
    from r4 : hib : swap : to r4 : or r10 : sms (!V_Y_MM), r4
.ny0:
    from r4 : to r1 : hib : from r10 : cmp r1 : blt .ny1 : nop
    from r10 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_Y_MM), r4
.ny1:
    lms r1, (!V_MAX_R) : from r5 : cmp r1 : blt .nr : nop : sms (!V_MAX_R), r5
.nr:

    move r3, r11
    from r10 : swap : or r2 : stw (r3) : inc r3 : inc r3
    getb : inc r14 : getbh : inc r14 : inc r14 : inc r14
    move r4, r0
    swap : iwt r1, #$FF00 : and r1 : or r5 : stw (r3) : inc r3 : inc r3
    from r13 : and #15 : swap : to r1 : from r4 : hib : or r1 : stw (r3) : inc r3 : inc r3
    from r13 : to r6 : hib : from r6 : add r6
    iwt r1, #!BUCKET_HEAD : to r4 : add r1
    ldw (r4) : stw (r3) : inc r3 : inc r3
    from r11 : stw (r4) : move r11, r3
    bra .next : nop

.cull:
    with r14 : add #4
.next:
    inc r13 : dec r12 : beq .done : nop
    iwt r15, #.lp : nop
.done:
    sms (!V_PROJ_PTR), r11
    iwt r15, #GsuFinalize : nop

GsuBlock3End:
assert pc() <= $018800, "GSU Block 3 exceeded 512 bytes!"

; ============================================================================
; BLOCK 4 ($01:8800): GsuXformGBuf — Trick B 8-Bit G-Buffer + Back-Face Cull!
; Exact ASSET_ABI.md §1.2 recipe:
;   nx_s = nx5<<11, ny_s = ny5<<11, nz_s = nz5<<11
;   sx = FMULT(nx_s, R00) + FMULT(nz_s, R02)
;   sy = FMULT(nx_s, R10) + FMULT(ny_s, R11) + FMULT(nz_s, R12)
;   sz = FMULT(nx_s, R20) + FMULT(ny_s, R21) + FMULT(nz_s, R22)
;   Back-face cull (V_FLAGS bit 1): draw iff sz < V_CULL_T (+1024)!
;   G-buffer bin (V_FLAGS bit 0): qx=clamp((sx>>11)+8,0,15), qy=clamp((sy>>11)+8,0,15),
;                                 bin=NORM_BIN_SRAM[qy*16+qx], col = col_idx + bin!
; ============================================================================
org $018800

GsuXformGBuf:
    cache
    lms r12, (!V_NSPLATS)
    ibt r0, #0 : sms (!V_VFX_NACT), r0
    moves r12, r12 : bne .go : nop
    iwt r15, #GsuXformSram : nop
.go:
    lms r0, (!V_SPLBANK) : romb
    lms r14, (!V_SPLOFF)
    iwt r11, #!VFX_BUF
    ibt r13, #0

.lp:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14 ; x
    to r8  : getb : inc r14 : with r8  : getbh : inc r14 ; y
    to r9  : getb : inc r14 : with r9  : getbh : inc r14 ; z
    to r10 : getb : inc r14 : with r10 : getbh : inc r14 ; rad
    getb : inc r14 : getbh : inc r14 : sms (!V_COL_OP), r0
    to r1  : getb : inc r14 : with r1  : getbh : inc r14 ; norm_555

    ; Unpack 5-5-5 normal into scaled int16 (n5 << 11) per ASSET_ABI.md §1.2:
    ;   R2 = nx5<<11, R3 = ny5<<11, R5 = nz5<<11 (exact -30720..+30720!)
    ibt r4, #31 : ibt r6, #15
    from r1 : and r4 : sub r6 : lob : swap : add r0 : add r0 : add r0 : move r2, r0
    from r1 : lsr : lsr : lsr : lsr : lsr : move r1, r0
    and r4 : sub r6 : lob : swap : add r0 : add r0 : add r0 : move r3, r0
    from r1 : lsr : lsr : lsr : lsr : lsr
    and r4 : sub r6 : lob : swap : add r0 : add r0 : add r0 : move r5, r0

    ; Back-Face Cull (V_FLAGS bit 1): draw iff sz < V_CULL_T (+1024)
    lms r0, (!V_FLAGS) : and #2 : beq .no_cull : nop
    lms r6, (!V_R20) : from r2 : to r4 : fmult
    lms r6, (!V_R21) : from r3 : fmult : with r4 : add r0
    lms r6, (!V_R22) : from r5 : fmult : add r4          ; R0 = sz
    lms r4, (!V_CULL_T) : cmp r4 : blt .no_cull : nop    ; keep iff sz < +1024!
    iwt r15, #.next : nop
.no_cull:

    ; Trick B G-Buffer normal_bin via NORM_BIN_SRAM (V_FLAGS bit 0)
    lms r0, (!V_FLAGS) : and #1 : beq .gb_vfx : nop
    lms r6, (!V_R00) : from r2 : to r4 : fmult
    lms r6, (!V_R02) : from r5 : fmult : add r4          ; sx
    hib : sex : asr : asr : asr : add #8 : and #15
    sms (!V_FX_P0), r0                                   ; qx (0..15)

    lms r6, (!V_R10) : from r2 : to r4 : fmult
    lms r6, (!V_R11) : from r3 : fmult : with r4 : add r0
    lms r6, (!V_R12) : from r5 : fmult : add r4          ; sy
    hib : sex : asr : asr : asr : add #8 : and #15
    add r0 : add r0 : add r0 : add r0                    ; qy * 16
    lms r4, (!V_FX_P0) : or r4                           ; qy*16 + qx
    iwt r4, #!NORM_BIN_SRAM : to r4 : add r4
    ldb (r4) : move r5, r0                               ; R5 = view-space normal bin (0..15)
    ; V_FLAGS bit 4 ($10): T-800 Mirror-Chrome Mode!
    ;   col_lo >= 184 -> preserve crimson eye splats (184..191) untouched!
    ;   col_lo <  104 -> dark gunmetal socket chrome (48 + bin)
    ;   col_lo >= 104 -> liquid mirror titanium chrome (32 + bin)!
    lms r0, (!V_FLAGS) : ibt r4, #16 : and r4 : beq .gb_std : nop
    lms r4, (!V_COL_OP) : from r4 : lob
    iwt r6, #184 : cmp r6 : bge .gb_vfx : nop            ; keep crimson eyes 184..191!
    ibt r6, #32                                          ; mirror silver base = 32
    iwt r1, #104 : cmp r1 : bge .gb_ec : nop
    ibt r6, #48                                          ; dark gunmetal crevice base = 48
.gb_ec:
    iwt r1, #$FF00 : from r4 : and r1 : or r6 : add r5 : sms (!V_COL_OP), r0
    bra .gb_vfx : nop
.gb_std:
    lms r4, (!V_COL_OP) : from r5 : add r4 : sms (!V_COL_OP), r0 ; col = base_col + bin!

    ; ---- v3 Dynamic 3D VFX directly inside GsuXformGBuf (zero extra SRAM pass!) ----
.gb_vfx:
    ; 1. V_VFX_AMP != 0: Radial Scatter-Pop (Act I snares, Act IV 1993/2026 flips) + Orbital Spiral Birth (Act 0 Fission when amp >= 12288)!
    lms r6, (!V_VFX_AMP) : moves r6, r6 : beq .gb_nopop : nop
    from r7 : fmult : with r7 : add r0
    from r8 : fmult : with r8 : add r0
    from r9 : fmult : with r9 : add r0
    from r6 : hib : ibt r4, #48 : cmp r4 : blt .gb_nopop : nop
    from r9 : fmult : add r7 : move r4, r0
    from r7 : fmult : from r9 : sub r0 : move r9, r0 : move r7, r4
.gb_nopop:
    ; 2. V_VFX_PHASE != 0: Left-to-Right 3D Sine Wave Ripple (Act IV liquid-mercury 1993 <-> 2026!)
    lms r4, (!V_VFX_PHASE) : moves r4, r4 : beq .gb_nowav : nop
    from r7 : hib : sex : add r0 : add r4 : lob : add r0
    iwt r6, #!SIN_LUT_SRAM : to r6 : add r6 : ldw (r6)
    iwt r6, #2200 : fmult : with r8 : add r0
.gb_nowav:

.emit:
    from r7  : stw (r11) : inc r11 : inc r11
    from r8  : stw (r11) : inc r11 : inc r11
    from r9  : stw (r11) : inc r11 : inc r11
    from r10 : stw (r11) : inc r11 : inc r11
    lms r0, (!V_COL_OP) : stw (r11) : inc r11 : inc r11
    from r13 : stw (r11) : inc r11 : inc r11
    lms r0, (!V_VFX_NACT) : inc r0 : sms (!V_VFX_NACT), r0

.next:
    inc r13 : dec r12 : beq .done : nop
    iwt r15, #.lp : nop
.done:
    iwt r15, #GsuXformSram : nop

GsuBlock4End:
assert pc() <= $018A00, "GSU Block 4 exceeded 512 bytes!"

; ============================================================================
; BLOCK 5 ($01:8A00): GsuVfxTwist — 3D Helix Twist (live V_VFX_AMP!)
; ============================================================================
org $018A00

GsuVfxTwist:
    cache
    ; If V_VFX_AMP != 0 use it directly (signed), else fmult(SIN[phase], 960)
    lms r0, (!V_VFX_AMP) : moves r0, r0 : bne .tw_amp : nop
    lms r0, (!V_VFX_PHASE) : lob : add r0
    iwt r3, #!SIN_LUT_SRAM : to r3 : add r3 : ldw (r3)
    iwt r6, #960 : fmult
.tw_amp:
    sms (!V_FX_P0), r0

    lms r12, (!V_NSPLATS) : sms (!V_VFX_NACT), r12
    moves r12, r12 : bne .tw_go : nop
    iwt r15, #GsuXformSram : nop

.tw_go:
    lms r0, (!V_SPLBANK) : romb
    lms r14, (!V_SPLOFF)
    iwt r2, #!VFX_BUF
    ibt r13, #0

.tw_loop:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    to r11 : getb : inc r14 : with r11 : getbh : inc r14
    to r1  : getb : inc r14 : with r1  : getbh : inc r14 ; norm_555 (preserved!)

    lms r6, (!V_FX_P0)
    from r8 : fmult : lob : move r3, r0
    iwt r5, #!SIN_LUT_SRAM
    from r3 : add r3 : to r4 : add r5 : to r4 : ldw (r4) ; R4 = st
    ibt r6, #64 : from r3 : add r6 : lob : add r0 : to r3 : add r5 : to r5 : ldw (r3) ; R5 = ct

    ; x_new = fmult_rol(x, ct) + fmult_rol(z, st) -> R3
    move r6, r5 : from r7 : fmult : rol : move r3, r0
    move r6, r4 : from r9 : fmult : rol : with r3 : add r0

    ; z_new = fmult_rol(z, ct) - fmult_rol(x, st) -> R9 (R7 still untouched!)
    move r6, r5 : from r9 : fmult : rol : sms (!V_FX_P1), r0
    move r6, r4 : from r7 : fmult : rol : move r4, r0
    lms r0, (!V_FX_P1) : sub r4 : move r9, r0
    move r7, r3

    ; If V_FLAGS & 1 (GBUF Teapot!), add view-space normal_bin (0..15) to col!
    ; Else (RAMP Bunny Bars 16-19!): 3D squash/stretch (V_POS_SCALE) + bright pearl lift (+5) + holographic sheen wave (V_VFX_PHASE)!
    lms r0, (!V_FLAGS) : and #1 : bne .tw_dobin : nop
    lms r6, (!V_POS_SCALE) : moves r6, r6 : beq .tw_nosq : nop
    from r8 : fmult : with r8 : add r0
.tw_nosq:
    ; v12.7: Both Teapot & Bunny now have 144-color baked 3D Crevice AO -> NO +5 pearl lift (preserves deep AO)!
    ; Vertical holographic cyan/white sheen wave sweeping up Bunny (V_VFX_PHASE != 0)!
    lms r3, (!V_VFX_PHASE) : moves r3, r3 : beq .tw_go_nb : nop
    iwt r4, #128 : from r3 : sub r4 : lob : swap : asr
    from r8 : sub r0 : bpl .tw_wa : nop : move r4, r0 : ibt r0, #0 : sub r4
.tw_wa:
    iwt r4, #2600 : cmp r4 : bge .tw_go_nb : nop
    iwt r3, #$FFF0 : from r11 : and r3 : or #15 : move r11, r0
    ibt r3, #96 : with r10 : add r3
.tw_go_nb:
    iwt r15, #.tw_nobin : nop
.tw_dobin:
    sms (!V_COL_OP), r11
    ibt r4, #31 : ibt r6, #15
    from r1 : and r4 : sub r6 : lob : swap : add r0 : add r0 : add r0 : sms (!V_FX_P2), r0 ; nx_s
    from r1 : lsr : lsr : lsr : lsr : lsr : move r1, r0
    and r4 : sub r6 : lob : swap : add r0 : add r0 : add r0 : sms (!V_FX_P3), r0 ; ny_s
    from r1 : lsr : lsr : lsr : lsr : lsr
    and r4 : sub r6 : lob : swap : add r0 : add r0 : add r0 : move r5, r0        ; nz_s
    lms r6, (!V_R00) : lms r0, (!V_FX_P2) : to r4 : fmult
    lms r6, (!V_R02) : from r5 : fmult : add r4
    hib : sex : asr : asr : asr : add #8 : and #15 : sms (!V_FX_P4), r0
    lms r6, (!V_R10) : lms r0, (!V_FX_P2) : to r4 : fmult
    lms r6, (!V_R11) : lms r0, (!V_FX_P3) : fmult : with r4 : add r0
    lms r6, (!V_R12) : from r5 : fmult : add r4
    hib : sex : asr : asr : asr : add #8 : and #15
    add r0 : add r0 : add r0 : add r0 : lms r4, (!V_FX_P4) : or r4
    iwt r4, #!NORM_BIN_SRAM : to r4 : add r4 : ldb (r4)
    lms r11, (!V_COL_OP) : with r11 : add r0
.tw_nobin:
    from r7  : stw (r2) : inc r2 : inc r2
    from r8  : stw (r2) : inc r2 : inc r2
    from r9  : stw (r2) : inc r2 : inc r2
    from r10 : stw (r2) : inc r2 : inc r2
    from r11 : stw (r2) : inc r2 : inc r2
    from r13 : stw (r2) : inc r2 : inc r2
    inc r13 : dec r12 : beq .tw_done : nop
    iwt r15, #.tw_loop : nop

.tw_done:
    iwt r15, #GsuXformSram : nop

GsuBlock5End:
assert pc() <= $018C00, "GSU Block 5 exceeded 512 bytes!"

; ============================================================================
; BLOCK 6 ($01:8C00): GsuVfxWobble — 3D Jelly Wave + Snare/Landing Squash
; ============================================================================
org $018C00

GsuVfxWobble:
    cache
    lms r0, (!V_VFX_PHASE) : lob : sms (!V_FX_P0), r0
    add r0 : lob : sms (!V_FX_P1), r0
    ; Live musical wave amplitude (V_VFX_AMP != 0 -> driven by Lead+Bass ENVX; else 5200!)
    lms r0, (!V_VFX_AMP) : moves r0, r0 : bne .wb_amp : nop
    iwt r0, #5200
.wb_amp:
    sms (!V_FX_P2), r0

    lms r12, (!V_NSPLATS) : sms (!V_VFX_NACT), r12
    moves r12, r12 : bne .wb_go : nop
    iwt r15, #GsuXformSram : nop

.wb_go:
    lms r0, (!V_SPLBANK) : romb
    lms r14, (!V_SPLOFF)
    iwt r2, #!VFX_BUF
    ibt r13, #0

.wb_loop:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    to r11 : getb : inc r14 : with r11 : getbh : inc r14
    to r1  : getb : inc r14 : with r1  : getbh : inc r14

    ; 1. 3D Sinusoidal Musical Jelly-Wave Liquify (x += sin(y)*amp, z += cos(y)*amp, y += sin(x)*amp/2!)
    iwt r5, #!SIN_LUT_SRAM
    lms r6, (!V_FX_P2)
    from r8 : add r8 : add r0 : hib : lms r3, (!V_FX_P0) : add r3 : lob : move r4, r0
    add r0 : to r3 : add r5 : ldw (r3) : fmult : with r7 : add r0          ; x += sin(y+ph)*amp
    ibt r3, #64 : from r4 : add r3 : lob : add r0 : to r3 : add r5
    ldw (r3) : fmult : with r9 : add r0                                    ; z += cos(y+ph)*amp
    from r7 : add r7 : add r0 : hib : lms r3, (!V_FX_P1) : add r3 : lob : add r0 : to r3 : add r5
    ldw (r3) : fmult : asr : with r8 : add r0                              ; y += sin(x+2ph)*amp/2

    ; If V_FLAGS & 1 (GBUF Teapot!), add view-space normal_bin (0..15) to col!
    ; Else (Bunny!): Vertical Kick-Shockwave Radial Bulge + Glowing Cyan/White Band (V_POS_SCALE = shock_y)!
    lms r0, (!V_FLAGS) : and #1 : bne .wb_dobin : nop
    lms r3, (!V_POS_SCALE) : moves r3, r3 : beq .wb_gok : nop
    from r8 : sub r3 : bpl .wb_sa : nop : move r4, r0 : ibt r0, #0 : sub r4
.wb_sa:
    iwt r4, #2800 : cmp r4 : bge .wb_gok : nop
    from r7 : asr : asr : asr : with r7 : add r0                           ; +12.5% radial bulge X!
    from r9 : asr : asr : asr : with r9 : add r0                           ; +12.5% radial bulge Z!
    ibt r3, #72 : with r10 : add r3                                        ; swell orb radius!
    iwt r3, #$FFF0 : from r11 : and r3 : or #15 : move r11, r0             ; bright glowing crest!
.wb_gok:
    iwt r15, #.wb_nobin : nop
.wb_dobin:
    sms (!V_COL_OP), r11
    ibt r4, #31 : ibt r6, #15
    from r1 : and r4 : sub r6 : lob : swap : add r0 : add r0 : add r0 : sms (!V_FX_P3), r0 ; nx_s
    from r1 : lsr : lsr : lsr : lsr : lsr : move r1, r0
    and r4 : sub r6 : lob : swap : add r0 : add r0 : add r0 : sms (!V_FX_P4), r0 ; ny_s
    from r1 : lsr : lsr : lsr : lsr : lsr
    and r4 : sub r6 : lob : swap : add r0 : add r0 : add r0 : move r5, r0        ; nz_s
    lms r6, (!V_R00) : lms r0, (!V_FX_P3) : to r4 : fmult
    lms r6, (!V_R02) : from r5 : fmult : add r4
    hib : sex : asr : asr : asr : add #8 : and #15 : move r3, r0
    lms r6, (!V_R10) : lms r0, (!V_FX_P3) : to r4 : fmult
    lms r6, (!V_R11) : lms r0, (!V_FX_P4) : fmult : with r4 : add r0
    lms r6, (!V_R12) : from r5 : fmult : add r4
    hib : sex : asr : asr : asr : add #8 : and #15
    add r0 : add r0 : add r0 : add r0 : or r3
    iwt r4, #!NORM_BIN_SRAM : to r4 : add r4 : ldb (r4)
    lms r11, (!V_COL_OP) : with r11 : add r0
.wb_nobin:
    from r7  : stw (r2) : inc r2 : inc r2
    from r8  : stw (r2) : inc r2 : inc r2
    from r9  : stw (r2) : inc r2 : inc r2
    from r10 : stw (r2) : inc r2 : inc r2
    from r11 : stw (r2) : inc r2 : inc r2
    from r13 : stw (r2) : inc r2 : inc r2
    inc r13 : dec r12 : beq .wb_done : nop
    iwt r15, #.wb_loop : nop

.wb_done:
    iwt r15, #GsuXformSram : nop

GsuBlock6End:
assert pc() <= $018E00, "GSU Block 6 exceeded 512 bytes!"

; ============================================================================
; BLOCK 7 ($01:8E00): GsuVfxShatter — Dragon Shatter + Helical Vortex + Fly-Through
; ============================================================================
org $018E00

GsuVfxShatter:
    cache
    ; env = (32767 - COS_LUT_SRAM[phase]) >> 1 (or V_VFX_AMP if non-zero!)
    lms r0, (!V_VFX_AMP) : moves r0, r0 : bne .sh_env : nop
    lms r0, (!V_VFX_PHASE) : ibt r3, #64 : add r3 : lob : add r0
    iwt r3, #!SIN_LUT_SRAM : to r3 : add r3 : ldw (r3) : move r3, r0
    iwt r0, #32767 : sub r3 : lsr
.sh_env:
    sms (!V_FX_P0), r0
    move r3, r0 : lsr : lsr : from r3 : sub r0 : sms (!V_FX_P1), r0

    lms r12, (!V_NSPLATS) : sms (!V_VFX_NACT), r12
    moves r12, r12 : bne .sh_go : nop
    iwt r15, #GsuXformSram : nop

.sh_go:
    lms r0, (!V_SPLBANK) : romb
    lms r14, (!V_SPLOFF)
    iwt r2, #!VFX_BUF
    ibt r1, #0

.sh_loop:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    to r11 : getb : inc r14 : with r11 : getbh : inc r14
    inc r14 : inc r14

    lms r6, (!V_FX_P1)
    from r7 : fmult : rol : add r7 : move r3, r0
    from r8 : fmult : rol : add r8 : move r4, r0
    from r9 : fmult : rol : add r9 : move r5, r0

    lms r6, (!V_FX_P0)
    from r9 : fmult : with r3 : add r0
    from r7 : fmult : from r5 : sub r0 : move r5, r0

    ; Full 3D radial scatter (X, Y, AND Z!) so shatter & kaleidoscope stay lush 3D edge-to-edge!
    ibt r13, #8
    from r1 : and #15 : sub r13 : lob : swap : add r0 : fmult : with r3 : add r0
    from r1 : lsr : lsr : lsr : lsr : and #15 : sub r13 : lob : swap : add r0 : fmult : with r4 : add r0
    from r1 : lsr : lsr : and #15 : sub r13 : lob : swap : add r0 : fmult : with r5 : add r0

    from r3  : stw (r2) : inc r2 : inc r2
    from r4  : stw (r2) : inc r2 : inc r2
    from r5  : stw (r2) : inc r2 : inc r2
    from r10 : stw (r2) : inc r2 : inc r2
    from r11 : stw (r2) : inc r2 : inc r2
    from r1  : and #15 : stw (r2) : inc r2 : inc r2
    inc r1 : dec r12 : beq .sh_done : nop
    iwt r15, #.sh_loop : nop

.sh_done:
    iwt r15, #GsuXformSram : nop

GsuBlock7End:
assert pc() <= $019000, "GSU Block 7 exceeded 512 bytes!"

; ============================================================================
; BLOCK 8 ($01:9000): GsuVfxInvSlice — Inverted Top-to-Bottom MRI Slice!
;   Keeps splats with y >= V_CUT_Y (so sweeping +12000 -> -12000 reveals TOP first!)
;   Laser cut edge: 0 <= y - cut_y < 1024 -> color 190 (white), < 2304 -> color 191 (gold)!
; ============================================================================
org $019000

GsuVfxInvSlice:
    cache
    lms r0, (!V_CUT_Y) : sms (!V_FX_P0), r0
    lms r12, (!V_NSPLATS)
    moves r12, r12 : bne .sl_go : nop
    iwt r15, #GsuFinalize : nop

.sl_go:
    lms r0, (!V_SPLBANK) : romb
    lms r14, (!V_SPLOFF)
    iwt r11, #!PROJ_BASE
    ibt r13, #0

.sl_loop:
    to r7 : getb : inc r14 : with r7 : getbh : inc r14
    to r8 : getb : inc r14 : with r8 : getbh : inc r14
    ; Inverted cull: diff = y - cut_y >= 0 -> KEEP (top revealed first!)
    lms r0, (!V_FX_P0) : from r8 : sub r0
    bpl .sl_keep : nop
    with r14 : add #8
    iwt r15, #.sl_next : nop

.sl_keep:
    sms (!V_FX_P1), r0
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14

    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL) : add r3
    bpl .sl_zok : nop : iwt r15, #.sl_cull : nop
.sl_zok:
    add r0 : hib : move r6, r0
    swap : with r13 : and #15 : to r13 : or r13
    from r6 : add r6 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)

    move r6, r4 : from r10 : fmult
    ibt r3, #1 : cmp r3 : bge .sl_rmin : nop : ibt r0, #1
.sl_rmin:
    ibt r3, #4 : cmp r3 : blt .sl_rmax : nop : ibt r0, #4
.sl_rmax:
    move r5, r0

    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #80 : add r3
    to r3 : add r5 : bpl .sl_xlo : nop : iwt r15, #.sl_cull : nop
.sl_xlo:
    to r3 : sub r5 : iwt r1, #160 : from r3 : cmp r1 : blt .sl_xhi : nop : iwt r15, #.sl_cull : nop
.sl_xhi:
    move r2, r0

    lms r6, (!V_R10) : from r7 : to r3 : fmult
    lms r6, (!V_R11) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #64 : from r3 : sub r0
    to r3 : add r5 : bpl .sl_ylo : nop : iwt r15, #.sl_cull : nop
.sl_ylo:
    to r3 : sub r5 : iwt r1, #128 : from r3 : cmp r1 : blt .sl_yhi : nop : iwt r15, #.sl_cull : nop
.sl_yhi:
    ibt r1, #16 : to r10 : add r1 : with r2 : add r1

    lms r4, (!V_X_MM)
    from r4 : to r1 : lob : from r2 : cmp r1 : bge .sl_nx0 : nop
    from r4 : hib : swap : to r4 : or r2 : sms (!V_X_MM), r4
.sl_nx0:
    from r4 : to r1 : hib : from r2 : cmp r1 : blt .sl_nx1 : nop
    from r2 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_X_MM), r4
.sl_nx1:
    lms r4, (!V_Y_MM)
    from r4 : to r1 : lob : from r10 : cmp r1 : bge .sl_ny0 : nop
    from r4 : hib : swap : to r4 : or r10 : sms (!V_Y_MM), r4
.sl_ny0:
    from r4 : to r1 : hib : from r10 : cmp r1 : blt .sl_ny1 : nop
    from r10 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_Y_MM), r4
.sl_ny1:
    from r13 : to r6 : hib
    lms r4, (!V_Z_MM)
    from r4 : to r1 : lob : from r6 : cmp r1 : bge .sl_nz0 : nop
    from r4 : hib : swap : to r4 : or r6 : sms (!V_Z_MM), r4
.sl_nz0:
    from r4 : to r1 : hib : from r6 : cmp r1 : blt .sl_nz1 : nop
    from r6 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_Z_MM), r4
.sl_nz1:
    lms r1, (!V_MAX_R) : from r5 : cmp r1 : blt .sl_nr : nop : sms (!V_MAX_R), r5
.sl_nr:

    getb : inc r14 : getbh : inc r14 : inc r14 : inc r14
    move r4, r0
    lms r0, (!V_FX_P1)
    iwt r3, #1024 : cmp r3 : blt .sl_w : nop
    iwt r3, #2304 : cmp r3 : bge .sl_emit : nop
    iwt r4, #$40BF : bra .sl_emit : nop  ; CGRAM 191 ($BF) = bright copper-gold cut edge!
.sl_w:
    iwt r4, #$40BE                       ; CGRAM 190 ($BE) = pure white laser cut edge (fast r<=4 stamp!)

.sl_emit:
    move r3, r11
    from r10 : swap : or r2 : stw (r3) : inc r3 : inc r3
    from r4 : swap : iwt r1, #$FF00 : and r1 : or r5 : stw (r3) : inc r3 : inc r3
    from r13 : and #15 : swap : to r1 : from r4 : hib : or r1 : stw (r3) : inc r3 : inc r3
    from r6 : add r6 : iwt r1, #!BUCKET_HEAD : to r4 : add r1
    ldw (r4) : stw (r3) : inc r3 : inc r3
    from r11 : stw (r4) : move r11, r3
    bra .sl_next : nop

.sl_cull:
    with r14 : add #4
.sl_next:
    inc r13 : dec r12 : beq .sl_done : nop
    iwt r15, #.sl_loop : nop
.sl_done:
    sms (!V_PROJ_PTR), r11
    iwt r15, #GsuFinalize : nop

GsuBlock8End:
assert pc() <= $019200, "GSU Block 8 exceeded 512 bytes!"

; ============================================================================
; BLOCK 9 ($01:9200): GsuVfxMorph — Dual-Palette 768<->768 Morph & Assembly!
;   Supports BOTH pre-partitioned CGRAM (32..111 + 112..191, V_MORPH_PRE=1)
;   AND SRAM remap tables (V_MORPH_PRE=0 -> MORPH_REMAP_A/B)!
; ============================================================================
org $019200

GsuVfxMorph:
    cache
    ; t_q15 = V_VFX_PHASE << 7 (0..32640, linear smooth or eased by 65C816!)
    lms r1, (!V_VFX_PHASE) : lob
    from r1 : swap : lsr : sms (!V_FX_P0), r0 ; t_q15

    ; sin_v = SIN_LUT_SRAM[phase >> 1] (half-sine arch 0 -> 1 -> 0 over phase 0..255!)
    from r1 : lsr : add r0 : iwt r4, #!SIN_LUT_SRAM : to r3 : add r4 : ldw (r3)
    move r3, r0 : move r6, r0 : sms (!V_FX_P2), r3       ; v3: full 2x 3D tornado vortex swirl!
    from r3 : fmult : rol : sms (!V_FX_P4), r0           ; shrink_k = sin_v^2
    sms (!V_FX_P3), r1                                   ; blend_u = phase (0..255) — store R1, NOT R0!
    ibt r0, #0 : sms (!V_FX_P1), r0                      ; staggered thresh

    ; Cache MORPH_REMAP_A/B only if V_MORPH_PRE == 0
    lms r0, (!V_MORPH_PRE) : moves r0, r0 : bne .m_cached : nop
    iwt r4, #$0601 : lms r0, (!V_REMAP_TAG) : cmp r4 : beq .m_cached : nop
    ibt r0, #!LUT_BANK : romb
    iwt r14, #!MORPH_REMAP_A : iwt r3, #!REMAP_SRAM : iwt r12, #256 : move r13, r15
.m_cp:
    getb : inc r14 : getbh : inc r14 : stw (r3) : inc r3 : inc r3 : loop : nop
    sms (!V_REMAP_TAG), r4
.m_cached:

    lms r0, (!V_NSPLATS) : lms r1, (!V_NSPLATS_B)
    sms (!V_CNTA), r0 : sms (!V_CNTB), r1
    cmp r1 : bge .m_na : nop : move r0, r1
.m_na:
    sms (!V_VFX_NACT), r0 : move r12, r0
    lms r0, (!V_SPLOFF_B) : sms (!V_SPLCUR_B), r0
    moves r12, r12 : bne .m_go : nop
    iwt r15, #GsuXformSram : nop

.m_go:
    lms r0, (!V_SPLBANK) : romb
    lms r1, (!V_SPLBANK_B) : sub r1 : sms (!V_MORPH_DIFF), r0
    iwt r2, #!VFX_BUF

.m_loop:
    lms r0, (!V_MORPH_DIFF) : moves r0, r0 : beq .ba_ok : nop
    lms r0, (!V_SPLBANK) : romb
.ba_ok:
    lms r14, (!V_SPLCUR)
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    to r11 : getb : inc r14 : with r11 : getbh : inc r14
    inc r14 : inc r14
    lms r0, (!V_CNTA) : dec r0 : bne .ca_ok : nop
    lms r0, (!V_NSPLATS) : lms r14, (!V_SPLOFF)
.ca_ok:
    sms (!V_CNTA), r0 : sms (!V_SPLCUR), r14

    lms r0, (!V_MORPH_DIFF) : moves r0, r0 : beq .bb_ok : nop
    lms r0, (!V_SPLBANK_B) : romb
.bb_ok:
    lms r14, (!V_SPLCUR_B)
    lms r6, (!V_FX_P0)
    getb : inc r14 : getbh : inc r14 : sub r7  : fmult : rol : with r7  : add r0
    getb : inc r14 : getbh : inc r14 : sub r8  : fmult : rol : with r8  : add r0
    getb : inc r14 : getbh : inc r14 : sub r9  : fmult : rol : with r9  : add r0
    getb : inc r14 : getbh : inc r14 : sub r10 : fmult : rol : with r10 : add r0
    to r4 : getb : inc r14 : with r4 : getbh : inc r14
    inc r14 : inc r14
    lms r0, (!V_CNTB) : dec r0 : bne .cb_ok : nop
    lms r0, (!V_NSPLATS_B) : lms r14, (!V_SPLOFF_B)
.cb_ok:
    sms (!V_CNTB), r0 : sms (!V_SPLCUR_B), r14

    ; v3: 3D Tornado vortex swirl + vertical funnel lift + gentle mid-flight tightening!
    lms r6, (!V_FX_P2)
    from r9 : fmult : add r7 : move r5, r0
    from r7 : fmult : from r9 : sub r0 : move r9, r0 : move r7, r5
    from r5 : fmult : asr : with r8 : add r0             ; tornado vertical funnel lift!
    lms r6, (!V_FX_P4)
    from r10 : fmult : lsr : lsr : from r10 : sub r0 : move r10, r0

    ; Staggered color handoff
    lms r0, (!V_FX_P1) : move r5, r0
    ibt r3, #73 : add r3 : lob : sms (!V_FX_P1), r0
    lms r3, (!V_FX_P3)
    from r5 : cmp r3 : blt .pick_b : nop
    iwt r1, #!REMAP_SRAM : bra .chk_pre : nop
.pick_b:
    move r11, r4
    iwt r1, #!REMAP_SRAM+$0100
.chk_pre:
    lms r0, (!V_MORPH_PRE) : moves r0, r0 : bne .store_m : nop
    from r11 : to r3 : lob : with r3 : add r1
    ldb (r3) : move r3, r0
    iwt r1, #$FF00 : from r11 : and r1 : or r3 : move r11, r0

.store_m:
    from r7  : stw (r2) : inc r2 : inc r2
    from r8  : stw (r2) : inc r2 : inc r2
    from r9  : stw (r2) : inc r2 : inc r2
    from r10 : stw (r2) : inc r2 : inc r2
    from r11 : stw (r2) : inc r2 : inc r2
    lms r0, (!V_SPLAT_IDX) : to r3 : and #15 : from r3 : stw (r2) : inc r2 : inc r2
    inc r0 : sms (!V_SPLAT_IDX), r0
    dec r12 : beq .m_done : nop
    iwt r15, #.m_loop : nop
.m_done:
    iwt r15, #GsuXformSram : nop

GsuBlock9End:
assert pc() <= $019400, "GSU Block 9 exceeded 512 bytes!"

; ============================================================================
; BLOCK 10 ($01:9400): GsuXformSram — Project !VFX_BUF -> !PROJ_BASE
; Supports BOTH 160x128 AND 128x96 Kaleidoscope + V_RAD_SCALE!
; ============================================================================
org $019400

GsuXformSram:
    cache
    iwt r0, #!VFX_BUF : sms (!V_VFX_PTR), r0
    lms r12, (!V_VFX_NACT)
    moves r12, r12 : bne .xs_chk_an : nop
    iwt r15, #GsuFinalize : nop
.xs_chk_an:
if !ENABLE_ANISO
    lms r0, (!V_ANISO_BANK) : moves r0, r0 : beq GsuXformSramAnisoRet : nop
    iwt r15, #GsuAnisoPass : nop
GsuXformSramAnisoRet:
    cache
    lms r12, (!V_VFX_NACT)
endif

.xs_go:
    iwt r11, #!PROJ_BASE

.xs_loop:
    lms r3, (!V_VFX_PTR)
    to r7  : ldw (r3) : inc r3 : inc r3
    to r8  : ldw (r3) : inc r3 : inc r3
    to r9  : ldw (r3) : inc r3 : inc r3
    to r10 : ldw (r3) : inc r3 : inc r3
    ldw (r3) : inc r3 : inc r3 : sms (!V_COL_OP), r0
    ldw (r3) : inc r3 : inc r3 : sms (!V_SPLAT_IDX), r0
    sms (!V_VFX_PTR), r3

    lms r6, (!V_Z20) : from r7 : to r3 : fmult
    lms r6, (!V_Z21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_Z22) : from r9 : fmult : with r3 : add r0
    with r3 : add r3
    lms r0, (!V_CAM_REL) : add r3
    bpl .xs_zok : nop : iwt r15, #.xs_next : nop
.xs_zok:
    add r0 : hib : sms (!V_ZIDX), r0
    add r0 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)

    move r6, r4 : from r10 : fmult : move r5, r0
    lms r0, (!V_FLAGS) : and #8 : beq .xs_nors : nop
    lms r6, (!V_RAD_SCALE) : from r5 : umult r6 : add #8 : lsr : lsr : lsr : lsr : move r5, r0
.xs_nors:
    ibt r3, #1 : from r5 : cmp r3 : bge .xs_rmin : nop : ibt r5, #1
.xs_rmin:
    ibt r3, #15
    lms r0, (!V_FLAGS) : and #8 : beq .xs_rm_chk : nop
    lms r0, (!V_RAD_SCALE) : moves r0, r0 : bpl .xs_rm_chk : nop : ibt r3, #4
.xs_rm_chk:
    from r5 : cmp r3 : blt .xs_rmax : nop : move r5, r3
.xs_rmax:

    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : lms r3, (!V_CX) : add r3
    to r3 : add r5 : bpl .xs_xlo : nop : iwt r15, #.xs_next : nop
.xs_xlo:
    to r3 : sub r5 : lms r1, (!V_VIEW_W) : from r3 : cmp r1 : blt .xs_xhi : nop : iwt r15, #.xs_next : nop
.xs_xhi:
    move r2, r0

    lms r6, (!V_R10) : from r7 : to r3 : fmult
    lms r6, (!V_R11) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : lms r3, (!V_CY) : from r3 : sub r0
    to r3 : add r5 : bpl .xs_ylo : nop : iwt r15, #.xs_next : nop
.xs_ylo:
    to r3 : sub r5 : lms r1, (!V_VIEW_H) : from r3 : cmp r1 : blt .xs_yhi : nop : iwt r15, #.xs_next : nop
.xs_yhi:
    ibt r1, #16 : to r10 : add r1 : with r2 : add r1

    lms r4, (!V_X_MM)
    from r4 : to r1 : lob : from r2 : cmp r1 : bge .xs_nx0 : nop
    from r4 : hib : swap : to r4 : or r2 : sms (!V_X_MM), r4
.xs_nx0:
    from r4 : to r1 : hib : from r2 : cmp r1 : blt .xs_nx1 : nop
    from r2 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_X_MM), r4
.xs_nx1:
    lms r4, (!V_Y_MM)
    from r4 : to r1 : lob : from r10 : cmp r1 : bge .xs_ny0 : nop
    from r4 : hib : swap : to r4 : or r10 : sms (!V_Y_MM), r4
.xs_ny0:
    from r4 : to r1 : hib : from r10 : cmp r1 : blt .xs_ny1 : nop
    from r10 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_Y_MM), r4
.xs_ny1:
    lms r1, (!V_MAX_R) : from r5 : cmp r1 : blt .xs_nr : nop : sms (!V_MAX_R), r5
.xs_nr:

    move r3, r11
    from r10 : swap : or r2 : stw (r3) : inc r3 : inc r3
    lms r4, (!V_COL_OP)
    from r4 : swap : iwt r1, #$FF00 : and r1 : or r5 : stw (r3) : inc r3 : inc r3
if !ENABLE_ANISO
    lms r0, (!V_SPLAT_IDX) : lob : swap
else
    lms r0, (!V_SPLAT_IDX) : and #15 : swap
endif
    to r1 : from r4 : hib : or r1 : stw (r3) : inc r3 : inc r3
    lms r6, (!V_ZIDX) : from r6 : add r6
    iwt r1, #!BUCKET_HEAD : to r4 : add r1
    ldw (r4) : stw (r3) : inc r3 : inc r3
    from r11 : stw (r4) : move r11, r3

.xs_next:
    dec r12 : beq .xs_done : nop
    iwt r15, #.xs_loop : nop
.xs_done:
    sms (!V_PROJ_PTR), r11
    iwt r15, #GsuFinalize : nop

GsuBlock10End:
assert pc() <= $019600, "GSU Block 10 exceeded 512 bytes!"

; ============================================================================
; BLOCK 11 ($01:9600): GsuFinalize — Tight Dirty Bounds + 2x2 Point Cloud Rasterizer
; ============================================================================
org $019600

GsuFinalize:
    cache
    lms r0, (!V_PROJ_PTR) : iwt r1, #!PROJ_BASE : sub r1 : lsr : lsr : lsr
    sms (!V_VISCNT), r0
    moves r0, r0 : bne .fin_vis : nop
    ibt r0, #20 : sms (!V_MIN_TX), r0
    ibt r0, #16 : sms (!V_MIN_TY), r0
    iwt r0, #255 : sms (!V_MIN_Z), r0
    ibt r0, #0 : sms (!V_MAX_Z), r0
    ibt r0, #$FF : sms (!V_MAX_TX), r0 : sms (!V_MAX_TY), r0
    rpix : stop : nop

.fin_vis:
    ibt r3, #16
    lms r5, (!V_MAX_R)
    lms r4, (!V_X_MM)
    from r4 : lob : sub r3 : sub r5 : bpl .ftx0 : nop : ibt r0, #0
.ftx0:
    lsr : lsr : lsr : sms (!V_MIN_TX), r0

    from r4 : hib : sub r3 : add r5
    lms r1, (!V_VIEW_W) : dec r1 : cmp r1 : blt .ftx1 : nop : move r0, r1
.ftx1:
    lsr : lsr : lsr : sms (!V_MAX_TX), r0

    lms r4, (!V_Y_MM)
    from r4 : lob : sub r3 : sub r5 : bpl .fty0 : nop : ibt r0, #0
.fty0:
    lsr : lsr : lsr : sms (!V_MIN_TY), r0

    from r4 : hib : sub r3 : add r5
    lms r1, (!V_VIEW_H) : dec r1 : cmp r1 : blt .fty1 : nop : move r0, r1
.fty1:
    lsr : lsr : lsr : sms (!V_MAX_TY), r0

    lms r4, (!V_Z_MM) : iwt r1, #$00FF : from r4 : cmp r1 : bne .fin_zmm : nop
    ibt r0, #0 : sms (!V_MIN_Z), r0 : sms (!V_END_BKT), r0
    iwt r0, #255 : sms (!V_MAX_Z), r0 : bra .fin_zdone : nop
.fin_zmm:
    from r4 : lob : sms (!V_MIN_Z), r0 : add r0 : sms (!V_END_BKT), r0
    from r4 : hib : sms (!V_MAX_Z), r0
.fin_zdone:
    ibt r0, #!LUT_BANK : romb

    lms r0, (!V_RMODE) : moves r0, r0 : bne GsuRasterPts : nop
    iwt r15, #GsuRasterize : nop

GsuRasterPts:
    lms r0, (!V_MAX_Z) : add r0 : sms (!V_BUCKET), r0

.pbkt_loop:
    lms r0, (!V_BUCKET)
    iwt r3, #!BUCKET_HEAD : to r3 : add r3 : ldw (r3)
    inc r0 : bne .phas_node : nop
    iwt r15, #.pnext_bkt : nop
.phas_node:
    dec r0

.pnode_loop:
    move r3, r0
    to r4 : ldw (r3) : inc r3 : inc r3
    to r5 : ldw (r3) : inc r3 : inc r3
    inc r3 : inc r3
    ldw (r3) : sms (!V_NEXT), r0

    from r5 : hib : color
    from r4 : lob : ibt r3, #16 : sub r3 : bmi .ppt_done : nop
    move r1, r0
    lms r3, (!V_VIEW_W) : dec r3 : from r1 : cmp r3 : bge .ppt_done : nop
    from r4 : hib : ibt r3, #16 : sub r3 : bmi .ppt_done : nop
    move r2, r0
    lms r3, (!V_VIEW_H) : dec r3 : from r2 : cmp r3 : bge .ppt_done : nop
    plot : plot
    dec r1 : dec r1 : inc r2
    plot : plot
.ppt_done:
    lms r0, (!V_NEXT) : inc r0 : beq .pnext_bkt : nop
    dec r0 : iwt r15, #.pnode_loop : nop

.pnext_bkt:
    lms r0, (!V_BUCKET) : dec r0 : dec r0 : sms (!V_BUCKET), r0
    lms r3, (!V_END_BKT) : cmp r3 : blt .pall_done : nop
    iwt r15, #.pbkt_loop : nop
.pall_done:
    rpix : stop : nop

GsuBlock11End:
assert pc() <= $019800, "GSU Block 11 exceeded 512 bytes!"

; ============================================================================
; BLOCK 12 ($01:9800): GsuRasterClip — Clipped Edge-Splat Rasterizer (Dynamic VIEW_W/H!)
; ============================================================================
org $019800

GsuRasterClip:
    cache
    from r6 : lob : swap : lsr : lsr : lsr
    iwt r3, #!THRESH_LUT : to r11 : add r3
    from r6 : hib : swap : move r7, r0
    from r9 : to r9 : lob

    ibt r3, #16
    from r4 : lob : sub r3 : move r10, r0
    ibt r5, #0 : sub r8 : bpl .cx0 : nop
    with r5 : sub r0 : ibt r0, #0
.cx0:
    move r6, r0 : swap : to r9 : or r9
    from r10 : add r8
    lms r12, (!V_VIEW_W) : cmp r12 : blt .cx1 : nop
    dec r12 : move r0, r12
.cx1:
    sub r6 : inc r0 : sms (!V_SPAN_W), r0

    from r4 : hib : sub r3 : move r10, r0
    ibt r3, #0 : sub r8 : bpl .cy0 : nop
    with r3 : sub r0 : ibt r0, #0
.cy0:
    move r2, r0
    from r10 : add r8
    lms r6, (!V_VIEW_H) : dec r6 : cmp r6 : blt .cy1 : nop
    move r0, r6
.cy1:
    sub r2 : inc r0 : to r7 : or r7

    from r8 : add r8 : add r0
    iwt r6, #!R_META_OFF : to r14 : add r6
    getb : inc r14 : getbh : add r5 : move r10, r0
    from r3 : umult r9 : with r10 : add r0

.crow:
    from r7 : hib : lsr : lsr : add r2 : and #3
    mult #8 : to r4 : add r11
    from r9 : to r1 : hib
    lms r8, (!V_SPAN_W)
    from r7 : hib : add r1 : and #3
    to r14 : add r4
    to r3 : getb : inc r14
    to r4 : getb : inc r14
    to r5 : getb : inc r14
    getb
    move r14, r10
    move r6, r0
    getb : inc r14
    from r8 : to r12 : lsr
    with r12 : lsr : beq .crem : nop
    move r13, r15
.cquad:
    from r3 : cmp r0 : blt .cq0 : getb : inc r14 : bra .ce0 : inc r1
.cq0: inc r14 : plot
.ce0:
    from r4 : cmp r0 : blt .cq1 : getb : inc r14 : bra .ce1 : inc r1
.cq1: inc r14 : plot
.ce1:
    from r5 : cmp r0 : blt .cq2 : getb : inc r14 : bra .ce2 : inc r1
.cq2: inc r14 : plot
.ce2:
    from r6 : cmp r0 : blt .cq3 : getb : inc r14 : bra .ce3 : inc r1
.cq3: inc r14 : plot
.ce3:
    loop : nop

.crem:
    from r8 : to r12 : and #3 : beq .cdone : nop
    from r3 : cmp r0 : bge .cf0 : inc r1 : dec r1 : plot
.cf0: dec r12 : beq .cdone : nop
    getb : inc r14
    from r4 : cmp r0 : bge .cf1 : inc r1 : dec r1 : plot
.cf1: dec r12 : beq .cdone : nop
    getb : inc r14
    from r5 : cmp r0 : bge .cdone : inc r1 : dec r1 : plot

.cdone:
    from r9 : lob : with r10 : add r0
    inc r2
    dec r7 : from r7 : lob : beq .cexit : nop
    iwt r15, #.crow : nop
.cexit:
    iwt r15, #GsuRasterResume : nop

GsuBlock12End:
assert pc() <= $019A00, "GSU Block 12 exceeded 512 bytes!"

; ============================================================================
; BLOCK 13 ($01:9A00): GsuVfxRelight — Orbiting 3D Light Setup for RAMP Materials!
; Computes L=(Lx, Ly, Lz) in [-116..+116] from V_VFX_PHASE -> GsuRelightXform!
; ============================================================================
org $019A00

GsuVfxRelight:
    cache
    lms r1, (!V_VFX_PHASE)
    from r1 : lob : add r0 : iwt r3, #!SIN_LUT_SRAM : to r3 : add r3 : ldw (r3)
    ibt r6, #116 : fmult : sms (!V_FX_P0), r0
    ibt r0, #44 : sms (!V_FX_P1), r0
    ibt r4, #64 : from r1 : add r4 : lob : add r0
    iwt r3, #!SIN_LUT_SRAM : to r3 : add r3 : ldw (r3)
    fmult : move r4, r0 : ibt r0, #0 : sub r4 : sms (!V_FX_P2), r0

    ; v3: ZERO-COST 3D Volume-Preserving Squash-and-Stretch via Camera Rotation Matrix R!
    ; V_POS_SCALE = signed delta (-12000..+12000): Y scaled by (1 + delta/32768), X/Z scaled by (1 - delta/65536)!
    lms r6, (!V_POS_SCALE) : moves r6, r6 : beq .rl_nosq : nop
    lms r1, (!V_R11) : from r1 : fmult : rol : add r1 : sms (!V_R11), r0
    lms r1, (!V_R21) : from r1 : fmult : rol : add r1 : sms (!V_R21), r0
    ibt r0, #0 : sub r6 : move r6, r0 ; -delta -> fmult gives -delta/65536 = half opposite scale!
    lms r1, (!V_R00) : from r1 : fmult : add r1 : sms (!V_R00), r0
    lms r1, (!V_R02) : from r1 : fmult : add r1 : sms (!V_R02), r0
    lms r1, (!V_R20) : from r1 : fmult : add r1 : sms (!V_R20), r0
    lms r1, (!V_R22) : from r1 : fmult : add r1 : sms (!V_R22), r0
.rl_nosq:
    ; v12: Route to GsuRelightToVfx whenever Aniso OR Back-Face Cull (V_FLAGS bit 1) is enabled!
if !ENABLE_ANISO
    lms r0, (!V_ANISO_BANK) : moves r0, r0 : bne .rl_vfx : nop
endif
    lms r0, (!V_FLAGS) : and #2 : bne .rl_vfx : nop
    iwt r15, #GsuRelightXform : nop
.rl_vfx:
    iwt r15, #GsuRelightToVfx : nop

GsuBlock13End:
assert pc() <= $019C00, "GSU Block 13 exceeded 512 bytes!"

; ============================================================================
; BLOCK 14 ($01:9C00): GsuRelightXform — Native 16-Level RAMP Relight (ASSET_ABI §1.1!)
; Replaces low nibble of color_idx (col & $F0) with 16-step N·L shade (0..15)
; blended gently with original lum — 100% on-material, ZERO LUT traffic!
; ============================================================================
org $019C00

GsuRelightXform:
    cache
    lms r12, (!V_NSPLATS)
    moves r12, r12 : bne .rx_go : nop
    iwt r15, #GsuFinalize : nop
.rx_go:
    lms r0, (!V_SPLBANK) : romb
    lms r14, (!V_SPLOFF)
    iwt r11, #!PROJ_BASE
    ibt r13, #0

.rx_loop:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14

    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL) : add r3
    bpl .rx_zok : nop : iwt r15, #.rx_cull : nop
.rx_zok:
    add r0 : hib : move r6, r0
    swap : with r13 : and #15 : to r13 : or r13
    from r6 : add r6 : iwt r4, #!INV_Z_SRAM : to r4 : add r4 : to r4 : ldw (r4)

    move r6, r4 : from r10 : fmult : move r5, r0
    lms r0, (!V_FLAGS) : and #8 : beq .rx_nors : nop
    lms r6, (!V_RAD_SCALE) : from r5 : umult r6 : add #8 : lsr : lsr : lsr : lsr : move r5, r0
.rx_nors:
    ibt r3, #1 : from r5 : cmp r3 : bge .rx_rmin : nop : ibt r5, #1
.rx_rmin:
    ibt r3, #4 : from r5 : cmp r3 : blt .rx_rmax : nop : ibt r5, #4
.rx_rmax:

    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #80 : add r3
    to r3 : add r5 : bpl .rx_xlo : nop : iwt r15, #.rx_cull : nop
.rx_xlo:
    to r3 : sub r5 : iwt r1, #160 : from r3 : cmp r1 : blt .rx_xhi : nop : iwt r15, #.rx_cull : nop
.rx_xhi:
    move r2, r0

    lms r6, (!V_R10) : from r7 : to r3 : fmult
    lms r6, (!V_R11) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult : ibt r3, #64 : from r3 : sub r0
    to r3 : add r5 : bpl .rx_ylo : nop : iwt r15, #.rx_cull : nop
.rx_ylo:
    to r3 : sub r5 : iwt r1, #128 : from r3 : cmp r1 : blt .rx_yhi : nop : iwt r15, #.rx_cull : nop
.rx_yhi:
    ibt r1, #16 : to r10 : add r1 : with r2 : add r1

    lms r4, (!V_X_MM)
    from r4 : to r1 : lob : from r2 : cmp r1 : bge .rx_nx0 : nop
    from r4 : hib : swap : to r4 : or r2 : sms (!V_X_MM), r4
.rx_nx0:
    from r4 : to r1 : hib : from r2 : cmp r1 : blt .rx_nx1 : nop
    from r2 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_X_MM), r4
.rx_nx1:
    lms r4, (!V_Y_MM)
    from r4 : to r1 : lob : from r10 : cmp r1 : bge .rx_ny0 : nop
    from r4 : hib : swap : to r4 : or r10 : sms (!V_Y_MM), r4
.rx_ny0:
    from r4 : to r1 : hib : from r10 : cmp r1 : blt .rx_ny1 : nop
    from r10 : swap : move r1, r0 : from r4 : lob : to r4 : or r1 : sms (!V_Y_MM), r4
.rx_ny1:
    lms r1, (!V_MAX_R) : from r5 : cmp r1 : blt .rx_nr : nop : sms (!V_MAX_R), r5
.rx_nr:

    ; Unpack col_op (R7) & 5-5-5 normal (R1); compute 16-level RAMP shade = clamp(orig_lum + (dot>>8), 0..15)
    to r7 : getb : inc r14 : with r7 : getbh : inc r14
    to r1 : getb : inc r14 : with r1 : getbh : inc r14
    ibt r3, #31 : ibt r4, #15
    from r1 : and r3 : sub r4 : lms r6, (!V_FX_P0) : mult r6 : move r9, r0
    from r1 : lsr : lsr : lsr : lsr : lsr : move r1, r0
    and r3 : sub r4 : lms r6, (!V_FX_P1) : mult r6 : with r9 : add r0
    from r1 : lsr : lsr : lsr : lsr : lsr
    and r3 : sub r4 : lms r6, (!V_FX_P2) : mult r6 : add r9 ; dot in -1800..+1800
    hib : sex : asr                                        ; gentle signed delta in -3..+3
    move r3, r0                                            ; save delta BEFORE reading r7!
    from r7 : and #15 : add r3                             ; new_lum = orig_lum + delta
    bpl .rx_l0 : nop : ibt r0, #0
.rx_l0:
    ibt r3, #15 : cmp r3 : blt .rx_l15 : nop : move r0, r3
.rx_l15:
    move r3, r0
    iwt r1, #$FFF0 : from r7 : and r1 : or r3 : move r7, r0

.rx_emit:
    move r3, r11
    from r10 : swap : or r2 : stw (r3) : inc r3 : inc r3
    from r7 : swap : iwt r1, #$FF00 : and r1 : or r5 : stw (r3) : inc r3 : inc r3
    from r13 : and #15 : swap : to r1 : from r7 : hib : or r1 : stw (r3) : inc r3 : inc r3
    from r13 : to r6 : hib : from r6 : add r6
    iwt r1, #!BUCKET_HEAD : to r4 : add r1
    ldw (r4) : stw (r3) : inc r3 : inc r3
    from r11 : stw (r4) : move r11, r3
    bra .rx_next : nop

.rx_cull:
    with r14 : add #4
.rx_next:
    inc r13 : dec r12 : beq .rx_done : nop
    iwt r15, #.rx_loop : nop
.rx_done:
    sms (!V_PROJ_PTR), r11
    iwt r15, #GsuFinalize : nop

GsuBlock14End:
assert pc() <= $019E00, "GSU Block 14 exceeded 512 bytes!"

; ============================================================================
; BLOCK 15 ($01:9E00): GsuVfxImplode — Single Pulsing Splat (Act 0/Tail) & Act V Implode!
;   If V_NSPLATS == 1: emits ONE centered Gaussian splat of radius V_SINGLE_R, color V_SINGLE_COL!
;   Else: scales all splat positions by V_POS_SCALE (Q0.15) -> !VFX_BUF -> GsuXformSram!
; ============================================================================
org $019E00

GsuVfxImplode:
    cache
    lms r12, (!V_NSPLATS)
    ibt r1, #1 : from r12 : cmp r1 : bne .do_imp : nop

    ; Single centered white Gaussian at (sx=80, sy=64), radius = V_SINGLE_R (1..15), op = 64!
    iwt r3, #!PROJ_BASE
    iwt r0, #$5060                  ; ((64+16)<<8) | (80+16) = (80<<8) | 96 = $5060!
    stw (r3) : inc r3 : inc r3
    lms r5, (!V_SINGLE_R)
    ibt r1, #1 : from r5 : cmp r1 : bge .sr_lo : nop : ibt r0, #1
.sr_lo:
    ibt r1, #15 : cmp r1 : blt .sr_hi : nop : ibt r0, #15
.sr_hi:
    move r5, r0 : sms (!V_MAX_R), r5
    lms r0, (!V_SINGLE_COL) : lob : swap : or r5
    stw (r3) : inc r3 : inc r3
    ibt r0, #64                     ; opacity = 64 (solid center, soft Bayer halo!), orig15 = 0
    stw (r3) : inc r3 : inc r3
    ibt r0, #$FF : stw (r3) : inc r3 : inc r3
    sms (!V_PROJ_PTR), r3
    iwt r1, #!BUCKET_HEAD+128       ; bucket 64
    iwt r0, #!PROJ_BASE : stw (r1)
    iwt r0, #$6060 : sms (!V_X_MM), r0
    iwt r0, #$5050 : sms (!V_Y_MM), r0
    iwt r0, #$4040 : sms (!V_Z_MM), r0
    iwt r15, #GsuFinalize : nop

.do_imp:
    ; v3 Dual Mode:
    ;   V_POS_SCALE == $7FFF -> Act V Solar-System Independent 3-Object Bob & Beat Pop!
    ;   V_POS_SCALE <  $7FFF -> Bar 37 Vortex-Singularity Implosion (helical whirl + shrink)!
    sms (!V_VFX_NACT), r12
    lms r0, (!V_SPLBANK) : romb
    lms r14, (!V_SPLOFF)
    iwt r2, #!VFX_BUF
    ibt r13, #0

    lms r1, (!V_POS_SCALE) : iwt r3, #$7FFF : from r1 : cmp r3 : beq .do_solar : nop
    ; ---- Bar 37: Vortex-Singularity Implosion (swirl = $7FFF - pos_scale!) ----
    from r3 : sub r1 : sms (!V_FX_P0), r0 ; swirl factor (0 -> 32767)
.imp_lp:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    to r11 : getb : inc r14 : with r11 : getbh : inc r14
    inc r14 : inc r14

    lms r6, (!V_POS_SCALE)
    from r7 : fmult : rol : move r3, r0
    from r8 : fmult : rol : move r4, r0
    from r9 : fmult : rol : move r5, r0
    ; Helical vortex whirl: x' = x + fmult(z, swirl), z' = z - fmult(x, swirl)!
    lms r6, (!V_FX_P0)
    from r5 : fmult : add r3 : move r7, r0
    from r3 : fmult : from r5 : sub r0 : move r5, r0
    from r7  : stw (r2) : inc r2 : inc r2
    from r4  : stw (r2) : inc r2 : inc r2
    from r5  : stw (r2) : inc r2 : inc r2
    from r10 : stw (r2) : inc r2 : inc r2
    from r11 : stw (r2) : inc r2 : inc r2
    from r13 : and #15 : stw (r2) : inc r2 : inc r2
    inc r13 : dec r12 : bne .imp_lp : nop
    iwt r15, #GsuXformSram : nop

.do_solar:
    ; ---- Act V: Solar-System Independent 3-Object Bob (120-deg phase offset!) ----
    iwt r6, #2400
    lms r1, (!V_VFX_PHASE)
    from r1 : lob : add r0 : iwt r3, #!SIN_LUT_SRAM : to r3 : add r3 : ldw (r3) : fmult : sms (!V_FX_P0), r0
    iwt r4, #85 : from r1 : add r4 : lob : add r0 : iwt r3, #!SIN_LUT_SRAM : to r3 : add r3 : ldw (r3) : fmult : sms (!V_FX_P1), r0
    iwt r4, #170 : from r1 : add r4 : lob : add r0 : iwt r3, #!SIN_LUT_SRAM : to r3 : add r3 : ldw (r3) : fmult : sms (!V_FX_P2), r0
    ibt r5, #0 ; mod-3 counter (0=Dragon, 1=Teapot, 2=Bunny!)
.sol_lp:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    to r11 : getb : inc r14 : with r11 : getbh : inc r14
    inc r14 : inc r14
    from r5 : add r5 : iwt r3, #!V_FX_P0 : to r3 : add r3 : ldw (r3) : with r8 : add r0
    inc r5 : ibt r3, #3 : from r5 : cmp r3 : bne .sol_m : nop : ibt r5, #0
.sol_m:
    from r7  : stw (r2) : inc r2 : inc r2
    from r8  : stw (r2) : inc r2 : inc r2
    from r9  : stw (r2) : inc r2 : inc r2
    from r10 : stw (r2) : inc r2 : inc r2
    from r11 : stw (r2) : inc r2 : inc r2
    from r13 : and #15 : stw (r2) : inc r2 : inc r2
    inc r13 : dec r12 : beq .imp_done : nop
    iwt r15, #.sol_lp : nop
.imp_done:
    iwt r15, #GsuXformSram : nop

GsuBlock15End:
assert pc() <= $01A000, "GSU Block 15 exceeded 512 bytes!"

; ============================================================================
; BLOCK 21 ($01:AA00): GsuVfxLsdMorph — v6 Real-Model LSD Morph Stage 1 (Modes 8, 9, 10)
; Smoothly interpolates N real 3DGS prefix splats between Scene A and Scene B:
;   Mode 8  (b24): T-800 -> Utah Teapot (keeps real T-800 chrome/red eyes -> smooth oil-slick rainbow!)
;   Mode 9  (b25): Utah Teapot -> Stanford Bunny (smooth oil-slick topographic rainbow -> Kelvin Invert!)
;   Mode 10 (b26-27): Stanford Bunny -> T-800 (oil-slick rainbow -> Kelvin Invert + 4-Way DMT Kaleido!)
; ============================================================================
org $01AA00

GsuVfxLsdMorph:
    cache
    ; t_q15 = (V_VFX_PHASE & 255) << 7 (0..32640)
    lms r1, (!V_VFX_PHASE) : lob
    from r1 : swap : lsr : sms (!V_FX_P0), r0       ; V_FX_P0 = morph t_q15
    from r1 : lsr : sms (!V_FX_P4), r0              ; V_FX_P4 = color_ph (0..127)

    ; Color blend threshold V_FX_P3: Mode 8 starts 0 (real OH SHIT chrome!) for Bar 30, ramps 0..255;
    ; Modes 9/10 OR V_FLAGS bit 6 ($40, ALL of b31..b34!) force V_FX_P3 = 256 (100% ethereal Bayer plasma -> ZERO solid-blob pops!)
    lms r0, (!V_VFX_MODE) : ibt r3, #8 : cmp r3 : bne .lm_all_oil : nop
    lms r0, (!V_FLAGS) : iwt r3, #64 : and r3 : bne .lm_all_oil : nop
    iwt r3, #8 : from r1 : sub r3 : bpl .lm_cpos : nop
    ibt r0, #0 : bra .lm_cst : nop
.lm_cpos:
    add r0 : add r0 : iwt r3, #255 : cmp r3 : blt .lm_cst : nop : move r0, r3
    bra .lm_cst : nop
.lm_all_oil:
    iwt r0, #256
.lm_cst:
    sms (!V_FX_P3), r0
    ibt r0, #0 : sms (!V_FX_P1), r0                 ; staggered hash (0..255)

    lms r12, (!V_NSPLATS) : sms (!V_VFX_NACT), r12
    lms r0, (!V_SPLOFF)   : sms (!V_SPLCUR), r0
    lms r0, (!V_SPLOFF_B) : sms (!V_SPLCUR_B), r0
    lms r0, (!V_SPLBANK)  : lms r1, (!V_SPLBANK_B) : sub r1 : sms (!V_MORPH_DIFF), r0
    lms r0, (!V_SPLBANK)  : romb
    iwt r2, #!VFX_BUF
    ibt r13, #0

.lm_lp:
    lms r0, (!V_MORPH_DIFF) : moves r0, r0 : beq .lm_ba : nop
    lms r0, (!V_SPLBANK) : romb
.lm_ba:
    lms r14, (!V_SPLCUR)
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    to r11 : getb : inc r14 : with r11 : getbh : inc r14
    inc r14 : inc r14
    sms (!V_SPLCUR), r14

    lms r0, (!V_MORPH_DIFF) : moves r0, r0 : beq .lm_bb : nop
    lms r0, (!V_SPLBANK_B) : romb
.lm_bb:
    lms r14, (!V_SPLCUR_B)
    lms r6, (!V_FX_P0)
    getb : inc r14 : getbh : inc r14 : sub r7  : fmult : rol : with r7  : add r0
    getb : inc r14 : getbh : inc r14 : sub r8  : fmult : rol : with r8  : add r0
    getb : inc r14 : getbh : inc r14 : sub r9  : fmult : rol : with r9  : add r0
    getb : inc r14 : getbh : inc r14 : sub r10 : fmult : rol : with r10 : add r0
    inc r14 : inc r14 : inc r14 : inc r14
    sms (!V_SPLCUR_B), r14

    ; Staggered handoff: keep real colA (T-800 chrome/red eyes) vs smooth oil-slick topographic band!
    lms r0, (!V_FX_P1) : move r5, r0
    ibt r3, #73 : add r3 : lob : sms (!V_FX_P1), r0
    lms r3, (!V_FX_P3) : from r5 : cmp r3 : bge .lm_store : nop

    ; Smooth oil-slick color: 32 + (((|x|+|y|+|z|)>>7 + (y>>8) + color_ph) & 127)
    moves r0, r7 : bpl .lm_ax : nop : ibt r0, #0 : sub r7
.lm_ax: move r4, r0
    moves r0, r8 : bpl .lm_ay : nop : ibt r0, #0 : sub r8
.lm_ay: with r4 : add r0
    moves r0, r9 : bpl .lm_az : nop : ibt r0, #0 : sub r9
.lm_az: add r4
    lsr : lsr : lsr : lsr : lsr : lsr : lsr : move r4, r0 ; r_approx >> 7
    from r8 : hib : sex : add r4                          ; + (y >> 8)
    lms r3, (!V_FX_P4) : add r3                           ; + color_ph
    ; v12.2 Hybrid Opacity: op = 30 ($1E -> op_bin 7 < 10) -> ethereal translucent 4x4 Bayer plasma bokeh on Act IV LSD/Kaleido!
    iwt r3, #127 : and r3 : iwt r3, #$1E20 : add r3 : move r11, r0

.lm_store:
    from r7  : stw (r2) : inc r2 : inc r2
    from r8  : stw (r2) : inc r2 : inc r2
    from r9  : stw (r2) : inc r2 : inc r2
    from r10 : stw (r2) : inc r2 : inc r2
    from r11 : stw (r2) : inc r2 : inc r2
    from r13 : stw (r2) : inc r2 : inc r2
    inc r13 : dec r12 : beq .lm_done : nop
    iwt r15, #.lm_lp : nop

.lm_done:
    lms r0, (!V_VFX_MODE) : ibt r3, #8 : cmp r3 : bne .lm_go_inv : nop
    iwt r15, #GsuVfxLsdVortex : nop
.lm_go_inv:
    iwt r15, #GsuVfxLsdInvert : nop

GsuBlock21End:
assert pc() <= $01AC00, "GSU Block 21 exceeded 512 bytes!"

; ============================================================================
; BLOCK 22 ($01:AC00): GsuVfxLsdVortex — v6 b24 Gravitational Vortex + 3D Liquid Melt!
; In-place warp of !VFX_BUF:
;   V_VFX_AMP   = swirl_amp (0 at b24.0 = 100% crisp T-800 -> 192 wild wormhole swirl!)
;   V_POS_SCALE = melt_ph (0..255 continuous liquid oscillation)
; ============================================================================
org $01AC00

GsuVfxLsdVortex:
    cache
    lms r0, (!V_VFX_AMP) : moves r0, r0 : bne .lv_go : nop
    iwt r15, #GsuXformSram : nop                    ; 0 warp at b24.0 -> 100% pure T-800!

.lv_go:
    ; melt_scale = swirl_amp << 4 (0..3072) -> V_FX_P0
    add r0 : add r0 : add r0 : add r0 : sms (!V_FX_P0), r0
    lms r12, (!V_VFX_NACT)
    iwt r2, #!VFX_BUF

.lv_lp:
    move r3, r2
    to r7 : ldw (r3) : inc r3 : inc r3
    to r8 : ldw (r3) : inc r3 : inc r3
    to r9 : ldw (r3)

    ; r_xy = (|x| + |y|) >> 8 (0..90)
    moves r0, r7 : bpl .lv_ax : nop : ibt r0, #0 : sub r7
.lv_ax: move r1, r0
    moves r0, r8 : bpl .lv_ay : nop : ibt r0, #0 : sub r8
.lv_ay: add r1 : hib : move r1, r0

    ; ang = ((r_xy * swirl_amp) >> 6) & 255 -> R4
    lms r6, (!V_VFX_AMP) : from r1 : umult r6
    lsr : lsr : lsr : lsr : lsr : lsr : lob : move r4, r0

    ; sa = SIN[ang] -> R10, ca = COS[ang] -> R11
    iwt r5, #!SIN_LUT_SRAM
    from r4 : add r4 : to r3 : add r5 : to r10 : ldw (r3)
    ibt r3, #64 : from r4 : add r3 : lob : add r0 : to r3 : add r5 : to r11 : ldw (r3)

    ; Gravitational Vortex Rotation in XY:
    ;   x1 = fmult_rol(x, ca) - fmult_rol(y, sa)
    ;   y1 = fmult_rol(x, sa) + fmult_rol(y, ca)
    move r6, r11 : from r7 : fmult : rol : move r1, r0
    move r6, r10 : from r8 : fmult : rol : from r1 : sub r0 : move r4, r0 ; R4 = x1
    move r6, r10 : from r7 : fmult : rol : move r1, r0
    move r6, r11 : from r8 : fmult : rol : add r1 : move r8, r0           ; R8 = y1
    move r7, r4                                                           ; R7 = x1

    ; 3D Sinusoidal Liquid Melt (driven by V_POS_SCALE = melt_ph, V_FX_P0 = melt_scale)!
    lms r6, (!V_FX_P0) : lms r1, (!V_POS_SCALE) : iwt r5, #!SIN_LUT_SRAM
    from r8 : add r8 : hib : add r1 : lob : add r0 : to r3 : add r5 : ldw (r3)
    fmult : rol : with r7 : add r0                                        ; x2 = x1 + sin(y1/128+ph)*amp
    from r7 : add r7 : hib : add r1 : ibt r3, #64 : add r3 : lob : add r0 : to r3 : add r5 : ldw (r3)
    fmult : rol : with r8 : add r0                                        ; y2 = y1 + cos(x1/128+ph)*amp
    from r7 : add r8 : hib : add r1 : lob : add r0 : to r3 : add r5 : ldw (r3)
    fmult : rol : with r9 : add r0                                        ; z2 = z  + sin((x1+y1)/256+ph)*amp

    move r3, r2
    from r7 : stw (r3) : inc r3 : inc r3
    from r8 : stw (r3) : inc r3 : inc r3
    from r9 : stw (r3)
    ibt r3, #12 : with r2 : add r3
    dec r12 : beq .lv_done : nop
    iwt r15, #.lv_lp : nop
.lv_done:
    iwt r15, #GsuXformSram : nop

GsuBlock22End:
assert pc() <= $01AE00, "GSU Block 22 exceeded 512 bytes!"

; ============================================================================
; BLOCK 23 ($01:AE00): GsuVfxLsdInvert — v6 b25-27 True 3D Kelvin Sphere Inversion
; + 3D Psychedelic Wave-Folding + Optional b27.8-15 Warp Collapse!
;   V_VFX_AMP   = invert_k (0..32767 Q0.15: 0=original, 32767=full inside-out Kelvin invert!)
;   V_POS_SCALE = (collapse_q7 << 8) | wave_ph  (collapse_q7: 128=1.0x, 20=collapse!)
; ============================================================================
org $01AE00

GsuVfxLsdInvert:
    cache
    lms r0, (!V_POS_SCALE)
    lob : sms (!V_FX_P0), r0                        ; V_FX_P0 = wave_ph (0..255)
    lms r0, (!V_POS_SCALE) : hib : sms (!V_FX_P1), r0 ; V_FX_P1 = collapse_q7 (16..128)
    ; wave_amp = collapse_q7 * 18 (~2304 full, shrinks cleanly during b27 collapse!)
    ibt r6, #18 : umult r6 : sms (!V_FX_P2), r0     ; V_FX_P2 = wave_amp
    lms r12, (!V_VFX_NACT)
    iwt r2, #!VFX_BUF

.li_lp:
    move r3, r2
    to r7 : ldw (r3) : inc r3 : inc r3
    to r8 : ldw (r3) : inc r3 : inc r3
    to r9 : ldw (r3)

    ; 1. 3D Psychedelic Wave-Folding (ripples real Teapot/Bunny/T-800 surfaces!)
    lms r6, (!V_FX_P2) : lms r1, (!V_FX_P0) : iwt r5, #!SIN_LUT_SRAM
    from r8 : add r8 : hib : add r1 : lob : add r0 : to r3 : add r5 : ldw (r3)
    fmult : rol : with r7 : add r0
    from r9 : add r9 : hib : add r1 : ibt r3, #64 : add r3 : lob : add r0 : to r3 : add r5 : ldw (r3)
    fmult : rol : with r8 : add r0
    from r7 : add r7 : hib : add r1 : iwt r3, #128 : add r3 : lob : add r0 : to r3 : add r5 : ldw (r3)
    fmult : rol : with r9 : add r0

    ; 2. True 3D Kelvin Sphere Inversion: p_inv = p * R^4 / (r^2 + eps)^2 via INV_Z_SRAM!
    ;    r2 = fmult(x,x) + fmult(y,y) + fmult(z,z); idx = clamp(r2 >> 4, 0, 250)
    move r6, r7 : from r7 : fmult : move r1, r0
    move r6, r8 : from r8 : fmult : with r1 : add r0
    move r6, r9 : from r9 : fmult : add r1
    lsr : lsr : lsr : lsr
    iwt r3, #250 : cmp r3 : blt .li_iok : nop : move r0, r3
.li_iok:
    add r0 : iwt r3, #!INV_Z_SRAM : to r3 : add r3 : ldw (r3)
    add r0 : add r0 : add r0 : add r0 : add r0      ; s1 = INV_Z[idx] << 5 (6656..32512)
    move r6, r0 : fmult : rol                       ; s2 = s1^2 >> 15 (1350..32250 -> 25:1 inversion!)
    add r0                                          ; s_target = s2 * 2: outer tips fold IN (0.7x), inner core BLASTS OUT (3.7x)!
    bpl .li_sok : nop : iwt r0, #32700              ; clamp unsigned overflow cleanly to +32700!
.li_sok:
    ; s_blend = 8192 + fmult_rol(s_target - 8192, invert_k) [Q2.13: 8192 = exact 1.0x identity!]
    iwt r3, #8192 : sub r3
    lms r6, (!V_VFX_AMP) : fmult : rol
    iwt r3, #8192 : add r3 : move r6, r0            ; R6 = s_blend (Q2.13)

    ; p' = (p * s_blend) >> 13 = fmult(p, s_blend) << 3 (mathematically bounded <= 18000, ZERO overflow!)
    from r7 : fmult : add r0 : add r0 : add r0 : move r7, r0
    from r8 : fmult : add r0 : add r0 : add r0 : move r8, r0
    from r9 : fmult : add r0 : add r0 : add r0 : move r9, r0

    ; 3. Optional Warp Collapse (b27.8..15 when collapse_q7 < 128 -> sucks inward to stardust!)
    lms r0, (!V_FX_P1) : iwt r3, #128 : cmp r3 : bge .li_st : nop
    swap : move r6, r0                              ; c_q15 = collapse_q7 << 8
    from r7 : fmult : rol : move r7, r0
    from r8 : fmult : rol : move r8, r0
    from r9 : fmult : rol : move r9, r0

.li_st:
    move r3, r2
    from r7 : stw (r3) : inc r3 : inc r3
    from r8 : stw (r3) : inc r3 : inc r3
    from r9 : stw (r3)
    ibt r3, #12 : with r2 : add r3
    dec r12 : beq .li_done : nop
    iwt r15, #.li_lp : nop
.li_done:
    iwt r15, #GsuXformSram : nop

GsuBlock23End:
assert pc() <= $01B000, "GSU Block 23 exceeded 512 bytes!"

if !ENABLE_ANISO
; ============================================================================
; BLOCK 24 ($01:B000): GsuAnisoPass — v10 Fast 2D Tangent Projection -> 4-Angle Shape!
;   Reads 2 B/splat sidecar from Bank $46 (!V_ANISO_OFF), projects 3D tangent (tx,ty,tz)
;   through camera (R0, R1) -> 2D (dx, dy_scr) -> shape 0..4 packed in VFX_BUF[+10] bits 6..4!
; ============================================================================
org $01B000

GsuAnisoPass:
    cache
    lms r0, (!V_ANISO_BANK) : romb
    lms r12, (!V_VFX_NACT)
    iwt r11, #!VFX_BUF+10

.an_lp:
    to r2 : ldw (r11)                          ; full orig_idx (0..1023)
    from r2 : add r2 : lms r3, (!V_ANISO_OFF) : to r14 : add r3
    getb : inc r14 : getbh : move r1, r0       ; t555 u16 (bit15 = aniso_en!)
    moves r1, r1 : bmi .an_ell : nop
    ; Circular splat (bit15 == 0): store idx & 15 -> shape 0!
    from r2 : and #15 : stw (r11)
    iwt r15, #.an_nx : nop

.an_ell:
    ; Unpack 5-5-5 unit tangent (tx, ty, tz) -> r7, r8, r9 (Q0.15 << 11)
    ibt r4, #31 : ibt r6, #15
    from r1 : and r4 : sub r6 : lob : swap : add r0 : add r0 : add r0 : move r7, r0
    from r1 : lsr : lsr : lsr : lsr : lsr : move r1, r0
    and r4 : sub r6 : lob : swap : add r0 : add r0 : add r0 : move r8, r0
    from r1 : lsr : lsr : lsr : lsr : lsr
    and r4 : sub r6 : lob : swap : add r0 : add r0 : add r0 : move r9, r0

    ; Project tangent -> 2D screen (dx = r5, dy_scr = -dy_world = r4)
    lms r6, (!V_R00) : from r7 : to r5 : fmult
    lms r6, (!V_R02) : from r9 : fmult : with r5 : add r0
    lms r6, (!V_R10) : from r7 : to r3 : fmult
    lms r6, (!V_R11) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R12) : from r9 : fmult : add r3
    move r4, r0 : ibt r0, #0 : sub r4 : move r4, r0 ; r4 = dy_scr

    ; ax = |r5| -> r7, ay = |r4| -> r8
    moves r0, r5 : bpl .ax_p : nop : ibt r0, #0 : sub r5
.ax_p: move r7, r0
    moves r0, r4 : bpl .ay_p : nop : ibt r0, #0 : sub r4
.ay_p: move r8, r0

    ; Foreshortened end-on tangent (ax + ay < 4096) -> circular shape 0!
    from r7 : add r8 : iwt r3, #4096 : cmp r3 : blt .sh_0 : nop
    ; Octant 4-way angle bin: 1=0deg(H), 2=45deg(/), 3=90deg(V), 4=135deg(\)
    from r8 : add r8 : from r7 : cmp r0 : bge .sh_1 : nop
    from r7 : add r7 : from r8 : cmp r0 : bge .sh_3 : nop
    from r5 : xor r4 : bmi .sh_2 : nop
    ibt r3, #$40 : bra .sh_st : nop            ; shape 4 = 135 deg (\)
.sh_0: ibt r3, #$00 : bra .sh_st : nop         ; shape 0 = circular
.sh_1: ibt r3, #$10 : bra .sh_st : nop         ; shape 1 = 0 deg (horiz)
.sh_2: ibt r3, #$20 : bra .sh_st : nop         ; shape 2 = 45 deg (/)
.sh_3: ibt r3, #$30                            ; shape 3 = 90 deg (vert)
.sh_st:
    from r2 : and #15 : or r3 : stw (r11)

.an_nx:
    ibt r3, #12 : with r11 : add r3
    dec r12 : beq .an_done : nop
    iwt r15, #.an_lp : nop
.an_done:
    iwt r15, #GsuXformSramAnisoRet : nop

GsuBlock24End:
assert pc() <= $01B200, "GSU Block 24 exceeded 512 bytes!"

; ============================================================================
; BLOCK 25 ($01:B200): GsuRasterAniso — Fast r=1..4 Iso (Bank $41) + Aniso (Bank $46) Stamps!
; ============================================================================
org $01B200

GsuRasterAniso:
    cache
    ; Bayer phase r5 (0..15) using idx & 15 (masking out shape bits 6..4!)
    from r9 : to r10 : hib
    from r6 : hib : and #15 : move r4, r0
    lsr : lsr : add r2 : and #3
    add r0 : add r0 : move r3, r0
    from r4 : add r10 : and #3
    to r5 : or r3

    ; Check if r8 >= 2 AND shape (r6_hi >> 4) != 0 -> Bank $46 elliptical stamp!
    from r8 : sub #1 : beq .ra_iso : nop
    from r6 : hib : lsr : lsr : lsr : lsr : and #7
    moves r0, r0 : beq .ra_iso : nop
    dec r0 : add r0 : add r0 : add r0 : add r0 : add r0 : move r3, r0 ; (shape-1) << 5
    from r8 : sub #1 : swap : lsr : to r3 : or r3                     ; | ((r-1) << 7)
    ibt r0, #!ANISO_STAMP_BANK : romb                                 ; Switch ROMBR=$46 BEFORE writing r14!
    from r6 : lob : beq .ra_op0 : nop : dec r0                        ; (op-1)>>2 maps 1..64 -> 0..15!
.ra_op0:
    lsr : lsr : add r0 : to r14 : or r3                               ; prefetch ptr_off from Bank $46!
    getb : inc r14 : getbh : move r4, r0
    bra .ra_plot : nop

.ra_iso:
    ibt r3, #$6F : from r8 : add r3 : swap : move r3, r0
    from r6 : lob : add r0 : to r14 : add r3
    getb : inc r14 : getbh : move r4, r0

.ra_plot:
    from r9 : to r3 : lob
    from r8 : sub #4 : bne .ra_1b : nop
    with r3 : add r3
.ra_1b:
    from r5 : umult r3 : to r14 : add r4
    from r9 : to r12 : lob

.ra_row:
    from r8 : sub #4 : beq .ra_w16 : nop
    getb : inc r14 : swap : bra .ra_go : nop
.ra_w16:
    getb : inc r14 : getbh : inc r14
.ra_go:
    moves r0, r0 : beq .ra_nx : nop
    move r1, r10
.ra_bit:
    add r0 : bcc .rb0 : inc r1 : dec r1 : plot
.rb0:
    add r0 : bcc .rb1 : inc r1 : dec r1 : plot
.rb1:
    moves r0, r0 : bne .ra_bit : nop
.ra_nx:
    inc r2
    dec r12 : bne .ra_row : nop
    ibt r0, #!LUT_BANK : romb
    iwt r15, #GsuRasterSplatDone : nop

GsuBlock25End:
assert pc() <= $01B400, "GSU Block 25 exceeded 512 bytes!"
endif

; ============================================================================
; BLOCK 26 ($01:B400): GsuRelightToVfx — Relight T-800 + Back-Face Cull -> !VFX_BUF!
;   v12: Supports full 1,024-splat forgiving back-face culling (V_FLAGS bit 1: sz < V_CULL_T),
;        ALWAYS preserving crimson eye splats (col_lo >= 184), for BOTH WD_ANISO=1 and WD_ANISO=0!
; ============================================================================
org $01B400

GsuRelightToVfx:
    cache
    ibt r0, #0 : sms (!V_VFX_NACT), r0
    lms r12, (!V_NSPLATS)
    moves r12, r12 : bne .rv_go : nop
    iwt r15, #GsuXformSram : nop
.rv_go:
    lms r0, (!V_SPLBANK) : romb
    lms r14, (!V_SPLOFF)
    iwt r2, #!VFX_BUF
    ibt r13, #0

.rv_lp:
    to r7  : getb : inc r14 : with r7  : getbh : inc r14
    to r8  : getb : inc r14 : with r8  : getbh : inc r14
    to r9  : getb : inc r14 : with r9  : getbh : inc r14
    to r10 : getb : inc r14 : with r10 : getbh : inc r14
    to r11 : getb : inc r14 : with r11 : getbh : inc r14
    to r1  : getb : inc r14 : with r1  : getbh : inc r14

    ; Unpack 5-5-5 outward normal -> R3=nx5, R4=ny5, R5=nz5 (-15..+15)
    ibt r6, #31
    from r1 : and r6 : sub #15 : move r3, r0
    from r1 : lsr : lsr : lsr : lsr : lsr : move r1, r0
    and r6 : sub #15 : move r4, r0
    from r1 : lsr : lsr : lsr : lsr : lsr
    and r6 : sub #15 : move r5, r0

    ; Back-Face Cull (V_FLAGS bit 1): skip back-facing splats (sz >= V_CULL_T), NEVER cull crimson eyes (>=176)!
    lms r0, (!V_FLAGS) : and #2 : beq .rv_lit : nop
    from r11 : lob : iwt r6, #176 : cmp r6 : bge .rv_lit : nop
    from r3 : lob : swap : add r0 : add r0 : add r0 : lms r6, (!V_R20) : fmult : sms (!V_COL_OP), r0
    from r4 : lob : swap : add r0 : add r0 : add r0 : lms r6, (!V_R21) : fmult : lms r6, (!V_COL_OP) : add r6 : sms (!V_COL_OP), r0
    from r5 : lob : swap : add r0 : add r0 : add r0 : lms r6, (!V_R22) : fmult : lms r6, (!V_COL_OP) : add r6
    lms r6, (!V_CULL_T) : cmp r6 : blt .rv_lit : nop
    iwt r15, #.rv_next : nop

.rv_lit:
    ; Preserve emissive crimson Terminator eyes (col_lo >= 176) untouched by directional relight!
    from r11 : lob : iwt r6, #176 : cmp r6 : bge .rv_emit : nop
    lms r6, (!V_FX_P0) : from r3 : mult r6 : sms (!V_COL_OP), r0
    lms r6, (!V_FX_P1) : from r4 : mult r6 : lms r3, (!V_COL_OP) : add r3 : sms (!V_COL_OP), r0
    lms r6, (!V_FX_P2) : from r5 : mult r6 : lms r3, (!V_COL_OP) : add r3
    hib : sex : asr                                        ; gentle signed delta in -3..+3!
    move r3, r0                                            ; save delta BEFORE reading r11!
    from r11 : and #15 : add r3                            ; new_lum = orig_lum + delta!
    bpl .rv_l0 : nop : ibt r0, #0
.rv_l0:
    ibt r3, #15 : cmp r3 : blt .rv_l15 : nop : move r0, r3
.rv_l15:
    move r3, r0
    iwt r1, #$FFF0 : from r11 : and r1 : or r3 : move r11, r0

.rv_emit:
    ; v12.5: 3D Volumetric Cryo-Laser Quench (V_FLAGS bit 5 = $20):
    ;   Maps non-eye col [32..175] -> k=(col-32)>>1 [0..71]:
    ;     |r8 - V_CUT_Y| < 450  -> col=183 (white-hot 3D plasma core!) + rad puff
    ;     |r8 - V_CUT_Y| < 1050 -> col=178 (electric-cyan 3D plasma halo!) + rad puff
    ;     r8 > V_CUT_Y          -> col=32+k  (T2 Mirror Chrome ABOVE cut!)
    ;     r8 < V_CUT_Y          -> col=104+k (Fiery Molten Magma BELOW cut!)
    lms r0, (!V_FLAGS) : iwt r6, #$0020 : and r6 : beq .rv_store : nop
    from r11 : lob : iwt r6, #184 : cmp r6 : bge .rv_store : nop
    iwt r6, #32 : sub r6 : lsr : move r3, r0
    lms r6, (!V_CUT_Y) : from r8 : sub r6 : move r1, r0
    bpl .rv_dyp : nop
    ibt r0, #0 : sub r1
.rv_dyp:
    move r4, r0
    iwt r6, #450 : cmp r6 : bge .rv_chk_halo : nop
    iwt r3, #183 : ibt r6, #64 : with r10 : add r6 : bra .rv_setc : nop
.rv_chk_halo:
    iwt r6, #1050 : cmp r6 : bge .rv_chk_side : nop
    iwt r3, #178 : ibt r6, #36 : with r10 : add r6 : bra .rv_setc : nop
.rv_chk_side:
    moves r1, r1 : bpl .rv_above : nop
    iwt r6, #104 : from r3 : add r6 : move r3, r0 : bra .rv_setc : nop
.rv_above:
    iwt r6, #32 : from r3 : add r6 : move r3, r0
.rv_setc:
    iwt r1, #$FF00 : from r11 : and r1 : or r3 : move r11, r0

.rv_store:
    from r7  : stw (r2) : inc r2 : inc r2
    from r8  : stw (r2) : inc r2 : inc r2
    from r9  : stw (r2) : inc r2 : inc r2
    from r10 : stw (r2) : inc r2 : inc r2
    from r11 : stw (r2) : inc r2 : inc r2
    from r13 : stw (r2) : inc r2 : inc r2
    lms r0, (!V_VFX_NACT) : inc r0 : sms (!V_VFX_NACT), r0
.rv_next:
    inc r13 : dec r12 : beq .rv_done : nop
    iwt r15, #.rv_lp : nop
.rv_done:
    iwt r15, #GsuXformSram : nop

GsuBlock26End:
assert pc() <= $01B600, "GSU Block 26 exceeded 512 bytes!"
