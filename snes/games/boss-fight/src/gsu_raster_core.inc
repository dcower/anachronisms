; Proven 184x128 Mode 3 8bpp SuperFX GSU-2 Stamp Rasterizer (Blocks 2, 10, 11)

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
    from r10 : add r8 : iwt r12, #224 : cmp r12 : bge .go_clip : nop
    from r4 : hib : sub r3 : move r10, r0
    sub r8 : bmi .go_clip : nop
    move r2, r0
    from r10 : add r8 : iwt r12, #192 : cmp r12 : blt .unclip_ok : nop
.go_clip:
    iwt r15, #GsuRasterClip : nop

.unclip_ok:
    from r8 : sub #5 : bpl .big_splat : nop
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

assert pc() <= $018600, "GSU Cache Block 2 exceeded 512 bytes!"


org $019400

GsuFinalize:
    cache
    lms r0, (!V_PROJ_PTR)
    iwt r1, #!PROJ_BASE : sub r1
    lsr : lsr : lsr
    sms (!V_VISCNT), r0
    moves r0, r0
    bne .fin_vis : nop
    ibt r0, #28 : sms (!V_MIN_TX), r0
    ibt r0, #24 : sms (!V_MIN_TY), r0
    iwt r0, #255 : sms (!V_MIN_Z), r0
    ibt r0, #0 : sms (!V_MAX_Z), r0
    ibt r0, #$FF
    sms (!V_MAX_TX), r0
    sms (!V_MAX_TY), r0
    rpix : stop : nop

.fin_vis:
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

assert pc() <= $019600, "GSU Cache Block 10 exceeded 512 bytes!"


org $019600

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
    move r6, r0
    swap : to r9 : or r9
    from r10 : add r8
    iwt r12, #224 : cmp r12 : blt .cx1 : nop
    dec r12 : move r0, r12
.cx1:
    sub r6 : inc r0 : sms (!V_SPAN_W), r0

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

assert pc() <= $019800, "GSU Cache Block 11 exceeded 512 bytes!"
