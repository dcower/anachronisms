; Auto-extracted proven GSU-2 Blocks 2, 9 (+R01), 10, 11 from snes-superfx-3dgs

org $018400

GsuRasterize:
    cache
    lms r0, (!V_MAX_Z) : add r0 : bra GsuRasterBktEnt : nop

GsuRasterResume:
    cache                           ; $8408 & $FFF0 == $8400 -> same CBR!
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
    from r5 : to r8 : lob           ; R8 = r_px (1..15)
    from r8 : to r9 : add r8 : inc r9 ; R9_lo = stride = 2*r_px + 1

    ; Fast unclipped viewport test (keeps R4, R6, R8, R9_lo intact for GsuRasterClip!)
    ibt r3, #16
    from r4 : lob : sub r3 : move r10, r0 ; R10 = sx
    sub r8 : bmi .go_clip : nop
    swap : to r9 : or r9            ; R9 = (x0 << 8) | stride
    from r10 : add r8 : iwt r12, #224 : cmp r12 : bge .go_clip : nop
    from r4 : hib : sub r3 : move r10, r0 ; R10 = sy
    sub r8 : bmi .go_clip : nop
    move r2, r0                     ; R2 = y0
    from r10 : add r8 : iwt r12, #192 : cmp r12 : blt .unclip_ok : nop
.go_clip:
    iwt r15, #GsuRasterClip : nop

.unclip_ok:
    from r8 : sub #5 : bpl .big_splat : nop
    ; ---- FAST BITMASK STAMP ENGINE (Unclipped r = 1..4) ----
    from r9 : to r10 : hib          ; R10 = x0
    from r6 : hib : move r4, r0     ; R4 = orig15 = (oy<<2)|ox
    lsr : lsr : add r2 : and #3
    add r0 : add r0 : move r3, r0   ; R3 = ((y0 + oy) & 3) << 2
    from r4 : add r10 : and #3
    to r5 : or r3                   ; R5 = phase (0..15)

    ibt r3, #$6F : from r8 : add r3 : swap : move r3, r0 ; $7000 + ((r-1)<<8)
    from r6 : lob : add r0 : to r14 : add r3             ; &STAMP_OP_OFF[r-1][op]
    getb : inc r14 : getbh : move r4, r0                 ; R4 = base_addr[r][op]

    from r9 : to r3 : lob           ; R3 = 3, 5, 7, 9
    from r8 : sub #4 : bne .st_1b : nop
    with r3 : add r3                ; R3 = 18 bytes/phase for r=4!
.st_1b:
    from r5 : umult r3 : to r14 : add r4 ; R14 = &STAMP[r][op][phase][0]
    from r9 : to r12 : lob          ; R12 = n_rows (3, 5, 7, 9)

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

    ; ---- UNCLIPPED BIG SPLAT ENGINE (r = 5..15, 3-Zone Solid Core + SPAN_PACKED) ----
.big_splat:
    from r6 : lob : swap : lsr : lsr : lsr
    iwt r3, #!THRESH_LUT : to r11 : add r3 ; R11 = THRESH_LUT + (op<<5)
    from r6 : hib : swap : move r7, r0
    from r9 : lob : to r7 : or r7   ; R7 = (orig15<<8) | stride

    from r8 : add r8 : add r0
    iwt r6, #!R_META_OFF : to r14 : add r6
    getb : inc r14 : getbh : inc r14 : move r10, r0 ; R10 = gauss_off
    getb : inc r14 : getbh : sms (!V_ROW_ID), r0

.row_loop:
    from r7 : hib : lsr : lsr : add r2 : and #3
    mult #8 : to r4 : add r11

    from r4 : to r14 : add #7 : getb
    swap : iwt r3, #!SPAN_PACKED : add r3
    lms r6, (!V_ROW_ID) : to r14 : add r6
    inc r6 : sms (!V_ROW_ID), r6
    from r9 : to r1 : hib           ; R1 = x0 (hides SPAN_PACKED ROM fetch!)
    getb
    moves r0, r0 : bne .has_span : nop

    from r9 : to r8 : lob
    ibt r6, #0
    bra .load_th : nop

.has_span:
    to r6 : and #15                 ; R6 = nz_pad
    with r1 : add r6                ; R1 = x0 + nz_pad (R0 untouched!)
    lsr : lsr : lsr : lsr           ; R0 = k (0 or 3..15)
    bne .do_3zone : nop

    from r9 : lob : sub r6 : to r8 : sub r6
    bra .load_th : nop

.do_3zone:
    sms (!V_TH_ROW), r4
    move r3, r0
    add r0 : dec r0 : move r12, r0 : sms (!V_SOLID_W), r12
    from r9 : lob : lsr : inc r0 : sub r6 : to r8 : sub r3 ; wL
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
assert pc() <= $018600, "GSU Cache Block 2 exceeded 512 bytes!"


org $019200

GsuXformSram:
    cache
    iwt r0, #!VFX_BUF
    sms (!V_VFX_PTR), r0

    lms r12, (!V_VFX_NACT)
    moves r12, r12
    bne .xs_go : nop
    iwt r15, #GsuFinalize : nop

.xs_go:
    iwt r11, #!PROJ_BASE    ; R11 = proj_ptr (LIVE across entire loop!)

.xs_loop:
    lms r3, (!V_VFX_PTR)
    to r7  : ldw (r3) : inc r3 : inc r3  ; x
    to r8  : ldw (r3) : inc r3 : inc r3  ; y
    to r9  : ldw (r3) : inc r3 : inc r3  ; z
    to r10 : ldw (r3) : inc r3 : inc r3  ; rad
    ldw (r3) : inc r3 : inc r3 : sms (!V_COL_OP), r0
    ldw (r3) : inc r3 : inc r3 : sms (!V_SPLAT_IDX), r0
    sms (!V_VFX_PTR), r3

    ; vz_rel = fmult(x,R20) + fmult(y,R21) + fmult(z,R22) + (cam_dist-8192)
    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL) : add r3
    bpl .xs_z_ok : nop
    iwt r15, #.xs_next : nop
.xs_z_ok:
    add r0 : hib
    sms (!V_ZIDX), r0

    ; inv_z = INV_Z_SRAM[z_idx] (from Cart SRAM!)
    add r0
    iwt r4, #!INV_Z_SRAM
    to r4 : add r4
    to r4 : ldw (r4)

    ; r_px = clamp(fmult(radius_q13, inv_z), 1, 15) -> R5
    move r6, r4
    from r10 : fmult
    ibt r3, #1 : cmp r3 : bge .xs_rmin : nop
    ibt r0, #1
.xs_rmin:
    ibt r3, #15 : cmp r3 : blt .xs_rmax : nop
    ibt r0, #15
.xs_rmax:
    move r5, r0

    ; vx = fmult(x,R00) + fmult(z,R02); sx = 112 + fmult(vx, inv_z)
    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R01) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult
    ibt r3, #112 : add r3
    to r3 : add r5 : bpl .xs_xlo : nop
    iwt r15, #.xs_next : nop
.xs_xlo:
    to r3 : sub r5 : iwt r1, #224 : from r3 : cmp r1 : blt .xs_xhi : nop
    iwt r15, #.xs_next : nop
.xs_xhi:
    move r2, r0             ; R2 = sx

    ; vy = fmult(x,R10) + fmult(y,R11) + fmult(z,R12); sy = 96 - fmult(vy, inv_z)
    lms r6, (!V_R10) : from r7 : to r3 : fmult
    lms r6, (!V_R11) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    move r6, r4 : from r3 : fmult
    ibt r3, #96 : from r3 : sub r0
    to r3 : add r5 : bpl .xs_ylo : nop
    iwt r15, #.xs_next : nop
.xs_ylo:
    to r3 : sub r5 : iwt r1, #192 : from r3 : cmp r1 : blt .xs_yhi : nop
    iwt r15, #.xs_next : nop
.xs_yhi:
    move r10, r0            ; R10 = sy

    ; Tight sx+16 / sy+16 bounds + V_MAX_R (drops V_Z_MM!)
    ibt r1, #16
    with r2 : add r1                ; R2 = sx + 16
    with r10 : add r1               ; R10 = sy + 16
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
    lms r1, (!V_MAX_R) : from r5 : cmp r1 : blt .xs_nr1 : nop
    sms (!V_MAX_R), r5
.xs_nr1:

    ; Emit 8B projected splat record at R11 & push LIFO onto BUCKET_HEAD[z_idx]
    move r3, r11
    from r10 : swap : or r2
    stw (r3) : inc r3 : inc r3

    lms r0, (!V_COL_OP) : move r4, r0
    swap : iwt r1, #$FF00 : and r1 : or r5
    stw (r3) : inc r3 : inc r3

    lms r0, (!V_SPLAT_IDX) : and #15 : swap
    to r1 : from r4 : hib : or r1
    stw (r3) : inc r3 : inc r3

    lms r6, (!V_ZIDX)
    from r6 : add r6
    iwt r1, #!BUCKET_HEAD : to r4 : add r1
    ldw (r4)
    stw (r3) : inc r3 : inc r3
    from r11 : stw (r4)
    move r11, r3

.xs_next:
    dec r12
    beq .xs_done : nop
    iwt r15, #.xs_loop : nop

.xs_done:
    sms (!V_PROJ_PTR), r11
    iwt r15, #GsuXformWorldPickups : nop

GsuBlock9End:
assert pc() <= $019400, "GSU Cache Block 9 exceeded 512 bytes!"


org $019400

GsuFinalize:
    cache
    ; Compute V_VISCNT = (V_PROJ_PTR - !PROJ_BASE) >> 3 ONCE!
    lms r0, (!V_PROJ_PTR)
    iwt r1, #!PROJ_BASE : sub r1
    lsr : lsr : lsr
    sms (!V_VISCNT), r0
    moves r0, r0
    bne .fin_vis : nop
    ; 0 visible splats: mark dirty bounds empty and exit cleanly!
    ibt r0, #28 : sms (!V_MIN_TX), r0
    ibt r0, #24 : sms (!V_MIN_TY), r0
    iwt r0, #255 : sms (!V_MIN_Z), r0
    ibt r0, #0 : sms (!V_MAX_Z), r0
    ibt r0, #$FF
    sms (!V_MAX_TX), r0
    sms (!V_MAX_TY), r0
    rpix : stop : nop

.fin_vis:
    ; Unpack packed V_X_MM / V_Y_MM (biased +16) padded by ±V_MAX_R -> clamped tile coords!
    ibt r3, #16
    lms r5, (!V_MAX_R)
    lms r4, (!V_X_MM)
    from r4 : lob : sub r3 : sub r5
    bpl .ftx0_lo : nop
    ibt r0, #0
.ftx0_lo:
    lsr : lsr : lsr : sms (!V_MIN_TX), r0

    from r4 : hib : sub r3 : add r5
    iwt r1, #223 : cmp r1 : blt .ftx1_hi : nop
    move r0, r1
.ftx1_hi:
    lsr : lsr : lsr : sms (!V_MAX_TX), r0

    lms r4, (!V_Y_MM)
    from r4 : lob : sub r3 : sub r5
    bpl .fty0_lo : nop
    ibt r0, #0
.fty0_lo:
    lsr : lsr : lsr : sms (!V_MIN_TY), r0

    from r4 : hib : sub r3 : add r5
    iwt r1, #191 : cmp r1 : blt .fty1_hi : nop
    move r0, r1
.fty1_hi:
    lsr : lsr : lsr : sms (!V_MAX_TY), r0

    ; Use exact V_Z_MM if updated (e.g. Slice), else full 0..255!
    lms r4, (!V_Z_MM)
    iwt r1, #$00FF : from r4 : cmp r1 : bne .fin_zmm : nop
    ibt r0, #0 : sms (!V_MIN_Z), r0 : sms (!V_END_BKT), r0
    iwt r0, #255 : sms (!V_MAX_Z), r0
    bra .fin_zdone : nop
.fin_zmm:
    from r4 : lob : sms (!V_MIN_Z), r0 : add r0 : sms (!V_END_BKT), r0
    from r4 : hib : sms (!V_MAX_Z), r0
.fin_zdone:
    ibt r0, #!LUT_BANK : romb

    ; Dispatch: V_RMODE == 0 -> GsuRasterize (Block 2), else Point Cloud (here!)
    lms r0, (!V_RMODE)
    moves r0, r0
    bne GsuRasterPts : nop
    iwt r15, #GsuRasterize : nop

GsuRasterPts:
    lms r0, (!V_MAX_Z) : add r0 : sms (!V_BUCKET), r0

.pbkt_loop:
    lms r0, (!V_BUCKET)
    iwt r3, #!BUCKET_HEAD
    to r3 : add r3
    ldw (r3)
    inc r0
    bne .phas_node : nop
    iwt r15, #.pnext_bkt : nop
.phas_node:
    dec r0

.pnode_loop:
    move r3, r0
    to r4 : ldw (r3) : inc r3 : inc r3
    to r5 : ldw (r3) : inc r3 : inc r3
    inc r3 : inc r3
    ldw (r3)
    sms (!V_NEXT), r0

    from r5 : hib : color
    from r4 : lob : ibt r3, #16 : sub r3
    bmi .ppt_done : nop
    move r1, r0
    iwt r3, #223 : from r1 : cmp r3 : bge .ppt_done : nop
    from r4 : hib : ibt r3, #16 : sub r3
    bmi .ppt_done : nop
    move r2, r0
    iwt r3, #191 : from r2 : cmp r3 : bge .ppt_done : nop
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
    rpix
    stop
    nop

GsuBlock10End:
assert pc() <= $019600, "GSU Cache Block 10 exceeded 512 bytes!"


org $019600

GsuRasterClip:
    cache
    from r6 : lob : swap : lsr : lsr : lsr
    iwt r3, #!THRESH_LUT : to r11 : add r3 ; R11 = THRESH_LUT + (op<<5)
    from r6 : hib : swap : move r7, r0     ; R7_hi = orig15
    from r9 : to r9 : lob                  ; clear R9_hi, keep stride in R9_lo

    ; Clip X bounds -> R9 = (x0<<8)|stride, R5 = dx_skip, V_SPAN_W
    ibt r3, #16
    from r4 : lob : sub r3 : move r10, r0
    ibt r5, #0 : sub r8 : bpl .cx0 : nop
    with r5 : sub r0 : ibt r0, #0
.cx0:
    move r6, r0
    swap : to r9 : or r9
    from r10 : add r8
    iwt r12, #224 : cmp r12 : blt .cx1 : nop
    dec r12 : move r0, r12
.cx1:
    sub r6 : inc r0 : sms (!V_SPAN_W), r0

    ; Clip Y bounds -> R2 = py, R7 |= span_h, R3 = dy_skip
    from r4 : hib : sub r3 : move r10, r0
    ibt r3, #0 : sub r8 : bpl .cy0 : nop
    with r3 : sub r0 : ibt r0, #0
.cy0:
    move r2, r0
    from r10 : add r8
    iwt r6, #191 : cmp r6 : blt .cy1 : nop
    move r0, r6
.cy1:
    sub r2 : inc r0 : to r7 : or r7

    ; R10 = GAUSS_OFF[r] + dy_skip * stride + dx_skip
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
    from r8 : to r12 : and #3
    beq .cdone : nop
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

GsuBlock11End:
assert pc() <= $019800, "GSU Cache Block 11 exceeded 512 bytes!"

