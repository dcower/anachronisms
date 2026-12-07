; ============================================================================
; SNES SuperFX (GSU-2 @ 21.47 MHz) Residual Error-Guided Sketch Coder (SKTC v1)
; ============================================================================
; Implements snes-ai-sketch/ml/SPEC.md bit-for-bit in ONE 64 KB Bank $41
; (62,896 B = 0xF5B0, zero bank crossings) and 64 KB Cart SRAM:
;
;   V_CMD = 0 : SKETCH_INIT  (clear RENDERED & PROG_BUF, compute initial union)
;   V_CMD = 1 : SKETCH_STEP  (1 closed-loop SmartBeam step: 576-dim residual ->
;                             5-layer 1.58-bit Visual Encoder -> 4-step AR
;                             decoder -> execution-verified uint16 IoU check!)
;   V_CMD = 2 : REPLAY_UPTO  (clear RENDERED, run PROG_BUF[0..V_ARG0-1], IoU)
;   V_CMD = 3 : PLOT_CANVAS  (hardware 4bpp SCMR=$19 96x96 beveled CAD PLOT!)
;   V_CMD = 4 : LOAD_PRESET  (unpack embedded OOD preset V_ARG0 from Bank $41)
;   V_CMD = 5 : RASTER_ONE   (unit-test hook: rasterize 1 instr on RENDERED)
; ============================================================================

; ---- Cart SRAM Mailbox ($70:0000..$70:001E, RAMBR = $00) ----
!V_CMD          = $0000
!V_ARG0         = $0002
!V_STEP         = $0004
!V_DONE         = $0006
!V_INTER        = $0008
!V_UNION        = $000A
!V_IOU_PCT      = $000C
!V_PROG_LEN     = $000E
!V_NCANDS       = $0010
!V_UNIT_XY      = $0012    ; lo=x, hi=y (for CMD=5 unit tests)
!V_UNIT_PRM     = $0014    ; param byte (for CMD=5 unit tests)

; ---- MatVec & Helper Scratch ($0020..$003E) ----
!M_WPTR         = $0020
!M_INPTR        = $0022
!M_OUTPTR       = $0024
!M_ROWS         = $0026    ; rows to compute
!M_TOTAL        = $0028    ; total rows in block (for bias/mult offset)
!M_KBYTES       = $002A    ; K / 4 bytes per row (144 or 32)
!M_MODE         = $002C    ; 0=plain, 1=res_add, 2=relu
!M_BPTR         = $002E
!M_ROW_LEFT     = $0030
!M_WCUR         = $0032
!M_RET          = $0034    ; leaf helper return PC
!M_RET2         = $0036    ; mid-level helper return PC
!M_RET3         = $0038    ; outer helper return PC

; ---- Plotter & Rasterizer Scratch ($0040..$005E) ----
!G_CY           = $0040
!G_CX           = $0042
!G_Y0           = $0044
!G_X0           = $0046
!G_IDX          = $0048
!G_GR           = $004A
!G_MODE         = $004C

!R_CANV         = $0050
!R_OP           = $0052
!R_X            = $0054
!R_Y            = $0056
!R_P1           = $0058
!R_P2           = $005A
!R_VAL          = $005C
!R_TMP          = $005E

; ---- SmartBeam & Top-K Scratch ($0060..$00CE) ----
!SB_BEST_I      = $0060
!SB_BEST_U      = $0062
!SB_FOUND       = $0064
!SB_BEST_OP     = $0066
!SB_BEST_X      = $0068
!SB_BEST_Y      = $006A
!SB_BEST_PRM    = $006C
!SB_CUR_I       = $006E
!SB_CUR_U       = $0070

!SB_OI          = $0072
!SB_XI          = $0074
!SB_YI          = $0076
!SB_PI          = $0078
!SB_P2I         = $007A
!SB_KX          = $007C
!SB_KY          = $007E
!SB_KP1         = $0080
!SB_KP2         = $0082
!SB_OP          = $0084
!SB_X           = $0086
!SB_Y           = $0088
!SB_P1          = $008A
!SB_P2          = $008C
!SB_NCANDS      = $008E

!TK_N           = $0090
!TK_K           = $0092
!TK_OUT         = $0094
!AR_SIN         = $0096
!AR_EMB         = $0098
!AR_W           = $009A
!AR_SOUT        = $009C
!IOU_TMP        = $009E

; Top-K outputs (even word arrays!)
!TOP_OP         = $00A0    ; 3 x uint16
!TOP_X          = $00A8    ; 2 x uint16
!TOP_Y          = $00AE    ; 2 x uint16
!TOP_P1         = $00B4    ; 2 x uint16
!TOP_P2         = $00BA    ; 2 x uint16
!TK_VAL         = $00C0    ; 4 x int16

; ---- Cart SRAM Buffers ($70:0100..$70:0CFF) ----
!G_PROG_BUF     = $0100    ; 32 B: 8 x 4-byte instructions
!G_LOGITS       = $0120    ; 16 B: current head logits[0..15] int8
!G_TARGET       = $0200    ; 256 B: 16x16 binary target sketch
!G_RENDERED     = $0300    ; 256 B: 16x16 binary AI reconstruction
!G_CAND_BUF     = $0400    ; 256 B: 16x16 scratch candidate canvas
!G_BEST_CANV    = $0500    ; 256 B: 16x16 best candidate canvas
!G_STEP_IOUS    = $0600    ; 16 B: 8 x uint16 IoU % history
!G_PRESET_NAME  = $0620    ; 8 B: space-padded ASCII preset name
!G_V_IN         = $0700    ; 576 B: 576-dim int8 residual features ($0700..$093F)
!G_H            = $0980    ; 128 B: visual encoder output h[128] int8
!G_S1           = $0A00    ; 128 B: AR state s1[128]
!G_S2           = $0A80    ; 128 B: AR state s2[128]
!G_S3           = $0B00    ; 128 B: AR state s3[128]
!G_S4           = $0B80    ; 128 B: AR state s4[128]
!G_TMP          = $0C00    ; 128 B: temp vector[128]
!G_LOGITS_OP    = $0C80    ; 16 B: saved logits_op[0..9] for parity audit

; ---- Bank $41 SKTC v1 Fixed Offsets (SPEC.md §6.2) ----
!SKTC_BANK      = $41
!OFF_R2_LUT     = $0040    ; 16 B uint8
!OFF_SQ_LUT     = $0050    ; 16 B uint8
!OFF_P2_MAX     = $0060    ; 10 B uint8
!OFF_PRESETS    = $0080    ; 384 B (12 x 32 B uint16-LE bitmaps)
!OFF_PNAMES     = $0200    ; 96 B (12 x 8 B ASCII names)
!OFF_EMB_OP     = $0280    ; 10 x 128 B int8
!OFF_EMB_X      = $0780    ; 16 x 128 B int8
!OFF_EMB_Y      = $0F80    ; 16 x 128 B int8
!OFF_EMB_P1     = $1780    ; 16 x 128 B int8
!OFF_W_ENC1     = $1F80    ; 128 x 576 ternary block (18,562 B)
!OFF_W_ENC2     = $6802    ; 128 x 128 ternary block (4,226 B)
!OFF_W_ENC3     = $7884    ; 128 x 128
!OFF_W_ENC4     = $8906    ; 128 x 128
!OFF_W_ENC5     = $9988    ; 128 x 128
!OFF_W_AR0      = $AA0A    ; 128 x 128
!OFF_W_AR1      = $BA8C    ; 128 x 128
!OFF_W_AR2      = $CB0E    ; 128 x 128
!OFF_W_AR3      = $DB90    ; 128 x 128
!OFF_W_HOP      = $EC12    ; 10 x 128
!OFF_W_HX       = $ED5E    ; 16 x 128
!OFF_W_HY       = $EF70    ; 16 x 128
!OFF_W_HP1      = $F182    ; 16 x 128
!OFF_W_HP2      = $F394    ; 16 x 128

macro gsu_call(target)
    iwt r11, #?ret
    iwt r15, #<target>
    nop
?ret:
endmacro

; ============================================================================
; BLOCK 0 ($01:8000): Entry Dispatch + INIT + REPLAY + LOAD_PRESET + RASTER_ONE
; ============================================================================
org $018000
arch superfx

GsuBlock0Start:
GsuEntry:
    cache
    ibt r0, #$00
    ramb                     ; RAMBR = $00 (64 KB SRAM)
    ibt r0, #!SKTC_BANK
    romb                     ; ROMBR = $41 (entire SKTC v1 binary!)

    lms r1, (!V_CMD)
    moves r1, r1 : beq .cmd_init : nop
    from r1 : sub #1 : bne + : nop : iwt r15, #GsuSketchStep : nop : +
    from r1 : sub #2 : beq .cmd_replay : nop
    from r1 : sub #3 : bne + : nop : iwt r15, #GsuPlotCanvas : nop : +
    from r1 : sub #4 : bne + : nop : iwt r15, #GsuCmdPreset : nop : +
    from r1 : sub #5 : bne + : nop : iwt r15, #GsuCmdRasterOne : nop : +
    stop : nop

; ---- CMD 0: SKETCH_INIT ----
.cmd_init:
    iwt r1, #!G_RENDERED : sub r0 : iwt r12, #128 : move r13, r15
.ci_r: stw (r1) : inc r1 : loop : inc r1
    iwt r1, #!G_PROG_BUF : sub r0 : iwt r12, #16 : move r13, r15
.ci_p: stw (r1) : inc r1 : loop : inc r1
    iwt r1, #!G_RENDERED
    %gsu_call(GsuCalcIoU)    ; r4=inter(0), r5=union, r0=iou_pct(0)
    sms (!V_INTER), r4
    sms (!V_UNION), r5
    sms (!V_IOU_PCT), r0
    sub r0
    sms (!V_STEP), r0
    sms (!V_PROG_LEN), r0
    sms (!V_NCANDS), r0
    moves r5, r5 : bne .ci_ok : nop
    ibt r0, #1               ; blank target -> done=1 immediately!
.ci_ok:
    sms (!V_DONE), r0
    stop : nop

; ---- CMD 2: REPLAY_UPTO (V_ARG0 steps) ----
.cmd_replay:
    iwt r1, #!G_RENDERED : sub r0 : iwt r12, #128 : move r13, r15
.cr_z: stw (r1) : inc r1 : loop : inc r1
    sub r0 : sms (!SB_OI), r0
.cr_lp:
    lms r1, (!SB_OI)
    lms r2, (!V_ARG0)
    from r1 : cmp r2 : bge .cr_done : nop
    from r1 : add r1 : add r0 : iwt r2, #!G_PROG_BUF : add r2 : move r3, r0
    ldb (r3) : sms (!R_OP), r0 : inc r3
    sub #9 : beq .cr_done : nop ; stop on HALT
    ldb (r3) : sms (!R_X), r0 : inc r3
    ldb (r3) : sms (!R_Y), r0 : inc r3
    ldb (r3) : move r2, r0
    and #15 : sms (!R_P2), r0
    from r2 : lsr : lsr : lsr : lsr : sms (!R_P1), r0
    iwt r0, #!G_RENDERED : sms (!R_CANV), r0
    %gsu_call(GsuRasterize)
    lms r1, (!SB_OI) : inc r1 : sms (!SB_OI), r1
    bra .cr_lp : nop
.cr_done:
    iwt r1, #!G_RENDERED
    %gsu_call(GsuCalcIoU)
    sms (!V_INTER), r4
    sms (!V_UNION), r5
    sms (!V_IOU_PCT), r0
    stop : nop

; ---- CMD 4: LOAD_PRESET (unpack Bank $41 preset V_ARG0 -> TARGET + NAME) ----
GsuCmdPreset:
    lms r1, (!V_ARG0)        ; preset_id 0..11
    ; Copy 8-byte name from OFF_PNAMES + id*8 -> G_PRESET_NAME
    from r1 : add r1 : add r0 : add r0 ; *8
    iwt r2, #!OFF_PNAMES : to r14 : add r2
    iwt r3, #!G_PRESET_NAME
    ibt r12, #8 : move r13, r15
.cp_nm: getb : inc r14 : stb (r3) : loop : inc r3

    ; Unpack 32-byte bitmap from OFF_PRESETS + id*32 -> G_TARGET[256] (16 x uint16 LE)
    lms r1, (!V_ARG0)
    ibt r6, #32 : from r1 : umult r6
    iwt r2, #!OFF_PRESETS : to r14 : add r2
    iwt r3, #!G_TARGET
    ibt r4, #16              ; 16 rows
.cp_row:
    getb : inc r14 : getbh : inc r14 ; r0 = 16-bit row mask (bit 0 = x=0)
    move r2, r0
    ibt r12, #16 : move r13, r15
.cp_bit:
    from r2 : and #1 : stb (r3) : inc r3
    with r2 : lsr
    loop : nop
    dec r4 : bne .cp_row : nop
    stop : nop

; ---- CMD 5: RASTER_ONE (unit test hook on RENDERED) ----
GsuCmdRasterOne:
    lms r0, (!V_ARG0) : sms (!R_OP), r0
    lms r2, (!V_UNIT_XY)
    from r2 : and #15 : sms (!R_X), r0
    from r2 : hib : and #15 : sms (!R_Y), r0
    lms r2, (!V_UNIT_PRM)
    from r2 : and #15 : sms (!R_P2), r0
    from r2 : lsr : lsr : lsr : lsr : and #15 : sms (!R_P1), r0
    iwt r0, #!G_RENDERED : sms (!R_CANV), r0
    %gsu_call(GsuRasterize)
    stop : nop
GsuBlock0End:

; ============================================================================
; BLOCK 1 ($01:8200): Hardware 4bpp 96x96 Beveled Canvas Plotter (SCMR=$19)
; ============================================================================
org $018200
GsuBlock1Start:
GsuPlotCanvas:
    cache
    ibt r0, #$01
    cmode                    ; POR bit 0 = 1 (plot color 0, no transparency)

    lms r0, (!V_ARG0)
    sms (!G_MODE), r0

    sub r0
    sms (!G_CY), r0
    sms (!G_Y0), r0
    sms (!G_IDX), r0

.row_lp:
    lms r4, (!G_CY)
    ibt r11, #2
    from r4 : sub #15 : beq .gr_ok : nop
    from r4 : and #3 : sub #3 : bne .gr_ok : nop
    ibt r11, #3
.gr_ok:
    sms (!G_GR), r11
    sub r0
    sms (!G_CX), r0
    sms (!G_X0), r0

.col_lp:
    lms r5, (!G_IDX)
    iwt r6, #!G_TARGET : from r5 : add r6 : to r6 : ldb (r0)
    lms r4, (!G_MODE)
    moves r4, r4 : bne .mode_right : nop
    moves r6, r6 : bne .st_left : nop
    bra .st_empty : nop

.mode_right:
    iwt r0, #!G_RENDERED : add r5 : to r3 : ldb (r0)
    from r4 : sub #1 : bne .mode_diff : nop
    moves r3, r3 : bne .st_ai : nop
    bra .st_empty : nop

.mode_diff:
    moves r6, r6 : beq .diff_t0 : nop
    moves r3, r3 : bne .st_match : nop
    bra .st_miss : nop
.diff_t0:
    moves r3, r3 : bne .st_over : nop

.st_empty:
    ibt r7, #1 : ibt r8, #1 : ibt r9, #1 : bra .col_ready : nop
.st_left:
    ibt r7, #5 : ibt r8, #4 : ibt r9, #6 : bra .col_ready : nop
.st_ai:
    ibt r7, #8 : ibt r8, #7 : ibt r9, #9 : bra .col_ready : nop
.st_match:
    ibt r7, #11 : ibt r8, #10 : ibt r9, #6 : bra .col_ready : nop
.st_miss:
    ibt r7, #13 : ibt r8, #12 : ibt r9, #1 : bra .col_ready : nop
.st_over:
    ibt r7, #15 : ibt r8, #14 : ibt r9, #1

.col_ready:
    lms r4, (!G_CX)
    ibt r10, #2
    from r4 : sub #15 : beq .gc_ok : nop
    from r4 : and #3 : sub #3 : bne .gc_ok : nop
    ibt r10, #3
.gc_ok:
    lms r3, (!G_X0)
    lms r2, (!G_Y0)
    lms r11, (!G_GR)

    ; Row 0: hi x4, mid x1, grid_c x1
    move r1, r3
    from r7 : color : plot : plot : plot : plot
    from r8 : color : plot
    from r10 : color : plot
    inc r2

    ; Rows 1..3: hi x1, mid x3, sh x1, grid_c x1
    ibt r12, #3 : move r13, r15
.mid_lp:
    move r1, r3
    from r7 : color : plot
    from r8 : color : plot : plot : plot
    from r9 : color : plot
    from r10 : color : plot
    loop : inc r2

    ; Row 4: mid x1, sh x4, grid_c x1
    move r1, r3
    from r8 : color : plot
    from r9 : color : plot : plot : plot : plot
    from r10 : color : plot
    inc r2

    ; Row 5: grid_r x6
    move r1, r3
    from r11 : color : plot : plot : plot : plot : plot : plot

    lms r5, (!G_IDX) : inc r5 : sms (!G_IDX), r5
    from r3 : add #6 : sms (!G_X0), r0
    lms r4, (!G_CX) : inc r4 : sms (!G_CX), r4
    ibt r6, #16 : from r4 : cmp r6 : beq .next_row : nop
    iwt r15, #.col_lp : nop

.next_row:
    lms r2, (!G_Y0) : from r2 : add #6 : sms (!G_Y0), r0
    lms r4, (!G_CY) : inc r4 : sms (!G_CY), r4
    ibt r6, #16 : from r4 : cmp r6 : beq .plot_done : nop
    iwt r15, #.row_lp : nop

.plot_done:
    rpix
    stop : nop
GsuBlock1End:

; ============================================================================
; BLOCK 2 ($01:8400): Exact 10-Opcode 16x16 CSG Rasterizer (SPEC.md §3.2)
; ============================================================================
org $018400
GsuBlock2Start:
GsuRasterize:
    cache
    sms (!M_RET), r11

    lms r1, (!R_OP)
    ; Op 9 = HALT -> immediate return
    from r1 : sub #9 : bne + : nop : lms r15, (!M_RET) : nop : +
    ; Dispatch: 0,1,4,5 -> box fill; 2,3 -> circle; 6,7 -> diag; 8 -> tri
    moves r1, r1 : beq .op_radd : nop
    from r1 : sub #1 : beq .op_rsub : nop
    from r1 : sub #2 : bne + : nop : iwt r15, #GsuOpCadd : nop : +
    from r1 : sub #3 : bne + : nop : iwt r15, #GsuOpCsub : nop : +
    from r1 : sub #4 : beq .op_hlin : nop
    from r1 : sub #5 : beq .op_vlin : nop
    from r1 : sub #6 : bne + : nop : iwt r15, #GsuOpDgr : nop : +
    from r1 : sub #7 : bne + : nop : iwt r15, #GsuOpDgl : nop : +
    iwt r15, #GsuRasTri : nop

; ---- Box primitives (RECT_ADD=0, RECT_SUB=1, HLINE=4, VLINE=5) ----
.op_radd:
    ibt r9, #1 : lms r4, (!R_P1) : lms r5, (!R_P2) : bra .box_fill : nop
.op_rsub:
    ibt r9, #0 : lms r4, (!R_P1) : lms r5, (!R_P2) : bra .box_fill : nop
.op_hlin:
    ibt r9, #1 : lms r4, (!R_P1) : lms r0, (!R_P2) : and #1 : move r5, r0 : bra .box_fill : nop
.op_vlin:
    ibt r9, #1 : lms r0, (!R_P2) : and #1 : move r4, r0 : lms r5, (!R_P1)

; Shared Box Fill: x..min(15, x+r4), y..min(15, y+r5), write r9 (0/1)
.box_fill:
    lms r1, (!R_X) : from r1 : add r4 : ibt r6, #15 : cmp r6 : blt .bx_ok : nop : ibt r0, #15
.bx_ok:
    sub r1 : inc r0 : move r7, r0 ; r7 = x_count (1..16)
    lms r2, (!R_Y) : from r2 : add r5 : ibt r6, #15 : cmp r6 : blt .by_ok : nop : ibt r0, #15
.by_ok:
    sub r2 : inc r0 : move r8, r0 ; r8 = y_count (1..16)
    ; ptr = R_CANV + y*16 + x
    from r2 : add r2 : add r0 : add r0 : add r0 : add r1
    lms r3, (!R_CANV) : add r3 : move r3, r0
    ibt r10, #16 : from r10 : sub r7 : move r10, r0 ; row stride = 16 - x_count
.box_y:
    move r12, r7 : move r13, r15
.box_x:
    from r9 : stb (r3) : loop : inc r3
    from r3 : add r10 : move r3, r0
    dec r8 : bne .box_y : nop
.ras_ret:
    lms r15, (!M_RET) : nop

; ---- Circle primitives (CIRC_ADD=2, CIRC_SUB=3) ----
GsuOpCadd:
    ibt r9, #1 : bra GsuCircGo : nop
GsuOpCsub:
    ibt r9, #0
GsuCircGo:
    lms r1, (!R_P1) : iwt r2, #!OFF_R2_LUT : from r1 : to r14 : add r2
    getb : move r7, r0       ; r7 = r2 (0..64)
    lms r8, (!R_CANV)        ; r8 = running row ptr (py*16)
    ibt r2, #0               ; py = 0..15
    lms r4, (!R_Y)
    lms r5, (!R_X)
.cy_lp:
    from r2 : sub r4 : bpl .dy_pos : nop
    not : inc r0             ; abs(py - y)
.dy_pos:
    iwt r6, #!OFF_SQ_LUT : to r14 : add r6
    getb : move r10, r0      ; r10 = dy2
    from r7 : cmp r10 : blt .cy_next : nop ; if r2 < dy2 -> skip row!
    ; Inner px = 0..15
    move r3, r8              ; r3 = canv + py*16
    ibt r1, #0               ; px = 0..15
.cx_lp:
    from r1 : sub r5 : bpl .dx_pos : nop
    not : inc r0             ; abs(px - x)
.dx_pos:
    iwt r6, #!OFF_SQ_LUT : to r14 : add r6
    getb : add r10           ; r0 = dy2 + dx2
    from r7 : cmp r0 : blt .cx_skip : nop ; if r2 < dy2+dx2 -> skip
    from r9 : stb (r3)
.cx_skip:
    inc r3 : inc r1
    ibt r6, #16 : from r1 : cmp r6 : bne .cx_lp : nop
.cy_next:
    iwt r6, #16 : from r8 : add r6 : move r8, r0
    inc r2
    from r2 : cmp r6 : bne .cy_lp : nop
    lms r15, (!M_RET) : nop

; ---- Diagonal primitives (DIAG_R=6, DIAG_L=7) ----
GsuOpDgr:
    ibt r9, #1 : bra GsuDiagGo : nop
GsuOpDgl:
    ibt r9, #-1
GsuDiagGo:
    lms r0, (!R_P2) : and #3 : inc r0 : move r7, r0 ; r7 = thick (1..4)
    lms r8, (!R_P1) : inc r8 ; r8 = i_count (1..16)
    ibt r2, #0               ; i = 0..p1
.dg_i:
    lms r3, (!R_Y) : from r3 : add r2 ; py = y + i
    ibt r6, #16 : cmp r6 : bge .dg_done : nop
    ; row_base = R_CANV + py*16
    add r0 : add r0 : add r0 : add r0 : lms r4, (!R_CANV) : add r4 : move r4, r0
    ; px_start = x + r9 * i
    lms r5, (!R_X)
    moves r9, r9 : bpl .dg_pos : nop
    from r5 : sub r2 : move r5, r0 : bra .dg_t_init : nop
.dg_pos:
    from r5 : add r2 : move r5, r0
.dg_t_init:
    move r12, r7 : move r13, r15 ; loop thick times
.dg_t:
    moves r5, r5 : bmi .dg_skip : nop
    ibt r6, #16 : from r5 : cmp r6 : bge .dg_skip : nop
    from r4 : add r5 : move r1, r0
    ibt r0, #1 : stb (r1)
.dg_skip:
    from r5 : add r9 : move r5, r0
    loop : nop
    inc r2
    from r2 : cmp r8 : bne .dg_i : nop
.dg_done:
    lms r15, (!M_RET) : nop
GsuBlock2End:

; ============================================================================
; BLOCK 3 ($01:8600): TRI_ADD + GsuComputeIoU + GsuBuildFeatures (576-dim)
; ============================================================================
org $018600
GsuBlock3Start:
GsuRasTri:
    cache
    lms r0, (!R_P2) : and #1 : move r9, r0 ; d = p2 & 1 (0=down/upright, 1=up/inverted)
    lms r8, (!R_P1) : inc r8               ; dy_count = p1 + 1
    ibt r2, #0                             ; dy = 0..p1
.tri_lp:
    lms r3, (!R_Y)
    moves r9, r9 : beq .tri_add : nop
    from r3 : sub r2 : bra .tri_chk : nop
.tri_add:
    from r3 : add r2
.tri_chk:
    moves r3, r0 : bmi .tri_next : nop
    ibt r6, #16 : from r3 : cmp r6 : bge .tri_next : nop
    ; x0 = max(0, x - dy), x1 = min(15, x + dy)
    lms r4, (!R_X) : from r4 : sub r2 : bpl .tx0_ok : nop : sub r0
.tx0_ok:
    move r5, r0              ; r5 = x0
    from r4 : add r2 : ibt r6, #15 : cmp r6 : blt .tx1_ok : nop : ibt r0, #15
.tx1_ok:
    sub r5 : inc r0 : move r12, r0 ; count = x1 - x0 + 1
    ; ptr = R_CANV + py*16 + x0
    from r3 : add r3 : add r0 : add r0 : add r0 : add r5
    lms r1, (!R_CANV) : add r1 : move r1, r0
    ibt r0, #1 : move r13, r15
.tri_fill:
    stb (r1) : loop : inc r1
.tri_next:
    inc r2
    from r2 : cmp r8 : bne .tri_lp : nop
    lms r15, (!M_RET) : nop

; ---- GsuCalcIoU: r1=canv_ptr -> returns r4=inter, r5=union, r0=iou_pct ----
GsuCalcIoU:
    cache
    sms (!M_RET), r11
    iwt r2, #!G_TARGET
    sub r0 : move r7, r0 : move r5, r0
    iwt r12, #256 : move r13, r15
.ci_lp:
    to r3 : ldb (r1) : inc r1
    to r6 : ldb (r2) : inc r2
    from r3 : and r6 : beq .ci_ni : nop : inc r7
.ci_ni:
    from r3 : or r6 : beq .ci_nu : nop : inc r5
.ci_nu:
    loop : nop
    ; Now r7 = inter (0..256), r5 = union (0..256)
    moves r5, r5 : beq .ci_z : nop
    ; Compute (r7 * 100) // r5 via repeated subtract (at most 100 iterations, < 0.03 ms!)
    ibt r6, #100 : from r7 : lmult ; r4 = inter * 100 (0..25600 <= 32767!)
    move r2, r4              ; r2 = rem = inter * 100
    sub r0 : move r3, r0     ; r3 = quot = 0
.ci_sub:
    from r2 : cmp r5 : blt .ci_done : nop
    from r2 : sub r5 : move r2, r0
    inc r3
    bra .ci_sub : nop
.ci_done:
    move r4, r7              ; r4 = inter
    move r0, r3              ; r0 = iou_pct
    lms r15, (!M_RET) : nop
.ci_z:
    move r4, r7 : sub r0
    lms r15, (!M_RET) : nop

; ---- GsuBuildFeatures: builds 576-dim int8 vector at !G_V_IN (SPEC.md §4.2) ----
GsuBuildFeatures:
    cache
    sms (!M_RET), r11
    ; Zero row/col summaries v_in[512..575] (32 words)
    iwt r1, #(!G_V_IN+512) : sub r0 : iwt r12, #32 : move r13, r15
.bf_z: stw (r1) : inc r1 : loop : inc r1

    iwt r1, #!G_TARGET
    iwt r2, #!G_RENDERED
    iwt r3, #!G_V_IN
    iwt r4, #(!G_V_IN+256)
    ibt r7, #0               ; y = 0..15
.bf_y:
    ibt r8, #0               ; x = 0..15
.bf_x:
    to r5 : ldb (r1) : inc r1 ; t
    to r6 : ldb (r2) : inc r2 ; r
    ; v_in[256+idx] = +48 if t else -48
    moves r5, r5 : beq .bf_t0 : nop
    ibt r0, #48 : bra .bf_st : nop
.bf_t0:
    ibt r0, #-48
.bf_st:
    stb (r4) : inc r4
    ; d = t - r (-1, 0, +1)
    from r5 : sub r6
    beq .bf_d0 : nop
    bmi .bf_dm : nop
    ; d == +1 (missing): v_in[idx]=+48, miss_row[y]+=3, miss_col[x]+=3
    ibt r0, #48 : stb (r3) : inc r3
    iwt r9, #(!G_V_IN+512) : from r9 : add r7 : move r9, r0
    ldb (r9) : add #3 : stb (r9)
    iwt r9, #(!G_V_IN+528) : from r9 : add r8 : move r9, r0
    ldb (r9) : add #3 : stb (r9)
    bra .bf_nx : nop
.bf_dm:
    ; d == -1 (overdrawn): v_in[idx]=-48, over_row[y]+=3, over_col[x]+=3
    ibt r0, #-48 : stb (r3) : inc r3
    iwt r9, #(!G_V_IN+544) : from r9 : add r7 : move r9, r0
    ldb (r9) : add #3 : stb (r9)
    iwt r9, #(!G_V_IN+560) : from r9 : add r8 : move r9, r0
    ldb (r9) : add #3 : stb (r9)
    bra .bf_nx : nop
.bf_d0:
    sub r0 : stb (r3) : inc r3
.bf_nx:
    inc r8 : ibt r6, #16 : from r8 : cmp r6 : bne .bf_x : nop
    inc r7 : from r7 : cmp r6 : bne .bf_y : nop
    lms r15, (!M_RET) : nop
GsuBlock3End:

; ============================================================================
; BLOCK 4 ($01:8800): Uniform 1.58-Bit Ternary MatVec Kernel (K=576 or K=128!)
; ============================================================================
macro trit_fast()
    lsr                      ; CY = b0
    bcs ?b0_1
    lsr                      ; delay slot: CY = b1
    bcc ?done                ; 00 -> skip (0 SRAM reads!)
    nop
    to r2 : ldb (r7)
    with r2 : sex
    with r4 : sub r2
    bra ?done
    nop
?b0_1:
    bcs ?done                ; 11 -> skip
    nop
    to r2 : ldb (r7)
    with r2 : sex
    with r4 : add r2
?done:
    inc r7
endmacro

org $018800
GsuBlock4Start:
GsuTernaryMatVec:
    cache
    sms (!M_RET), r11

    ; bias_ptr = M_WPTR + M_TOTAL * M_KBYTES; mult_ptr = bias_ptr + M_TOTAL
    lms r0, (!M_ROWS)
    sms (!M_ROW_LEFT), r0
    lms r0, (!M_TOTAL)
    lms r6, (!M_KBYTES)
    lmult                    ; r4 = M_TOTAL * M_KBYTES (max 128*144 = 18432!)
    lms r1, (!M_WPTR)
    sms (!M_WCUR), r1
    from r1 : add r4         ; r0 = bias_ptr
    sms (!M_BPTR), r0
    lms r1, (!M_TOTAL)
    to r14 : add r1          ; r14 = mult_ptr
    getb : inc r14
    getbh                    ; r0 = mult_q15 (uint16)
    move r6, r0              ; PIN R6 = mult_q15 for entire matvec!

    lms r3, (!M_OUTPTR)      ; R3 = running output SRAM ptr
    lms r8, (!M_BPTR)        ; R8 = running bias ROM ptr
    lms r9, (!M_WCUR)        ; R9 = running W_packed ROM ptr
    lms r10, (!M_INPTR)      ; R10 = pinned input vector SRAM ptr

.mv_row:
    move r14, r9
    move r7, r10
    with r4 : sub r4         ; acc = 0
    lms r12, (!M_KBYTES)     ; 144 (K=576) or 32 (K=128)
    move r13, r15
.mv_byte:
    getb
    inc r14
    %trit_fast()
    %trit_fast()
    %trit_fast()
    %trit_fast()
    loop
    nop

    ; Save next row W_packed ptr, fetch signed bias_i8[m]
    move r9, r14
    move r14, r8
    to r1 : getbs
    inc r14
    move r8, r14

    ; Exact GSU-2 FMULT; ROL: val = (acc * mult_q15) >> 15
    from r4 : fmult
    rol
    add r1                   ; val + bias_i8[m]

    ; Clamp to [-127, +127]
    iwt r1, #127 : cmp r1 : blt .c1_lo : nop : move r0, r1
.c1_lo:
    iwt r1, #-127 : cmp r1 : bge .c1_ok : nop : move r0, r1
.c1_ok:

    ; Apply output mode (0=plain, 1=res_add, 2=relu) — MUST preserve r0!
    lms r5, (!M_MODE)
    moves r5, r5 : beq .mv_store : nop
    dec r5 : beq .mv_res : nop
    ; Mode 2: ReLU (max(0, r0))
    moves r0, r0 : bpl .mv_store : nop
    sub r0 : bra .mv_store : nop

.mv_res:
    ; Mode 1: res_add -> out[i] = clamp_i8(out[i] + r0)
    to r1 : ldb (r3)
    with r1 : sex
    add r1
    iwt r1, #127 : cmp r1 : blt .c2_lo : nop : move r0, r1
.c2_lo:
    iwt r1, #-127 : cmp r1 : bge .mv_store : nop : move r0, r1

.mv_store:
    stb (r3) : inc r3
    lms r1, (!M_ROW_LEFT) : dec r1 : sms (!M_ROW_LEFT), r1
    beq .mv_done : nop
    iwt r15, #.mv_row : nop

.mv_done:
    lms r15, (!M_RET) : nop
GsuBlock4End:

; ============================================================================
; BLOCK 5 ($01:8A00): GsuEncode + GsuArStep + GsuTopK (SPEC.md §4.3-4.5)
; ============================================================================
org $018A00
GsuBlock5Start:
; ---- GsuEncode: v_in[576] -> h[128] (5 ternary layers!) ----
GsuEncode:
    cache
    sms (!M_RET2), r11

    ; Layer 1: h = relu(W_enc1(v_in)) (128 x 576, KBYTES=144, mode=2 relu)
    iwt r0, #128 : sms (!M_ROWS), r0 : sms (!M_TOTAL), r0
    iwt r0, #144 : sms (!M_KBYTES), r0
    iwt r0, #!OFF_W_ENC1 : sms (!M_WPTR), r0
    iwt r0, #!G_V_IN : sms (!M_INPTR), r0
    iwt r0, #!G_H : sms (!M_OUTPTR), r0
    ibt r0, #2 : sms (!M_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; Remaining 4 encoder layers all have M=128, KBYTES=32!
    ibt r0, #32 : sms (!M_KBYTES), r0

    ; ResFFN1a: tmp = relu(W_enc2(h))
    iwt r0, #!OFF_W_ENC2 : sms (!M_WPTR), r0
    iwt r0, #!G_H : sms (!M_INPTR), r0
    iwt r0, #!G_TMP : sms (!M_OUTPTR), r0
    ibt r0, #2 : sms (!M_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; ResFFN1b: h = clamp_i8(h + W_enc3(tmp)) (mode=1 res_add)
    iwt r0, #!OFF_W_ENC3 : sms (!M_WPTR), r0
    iwt r0, #!G_TMP : sms (!M_INPTR), r0
    iwt r0, #!G_H : sms (!M_OUTPTR), r0
    ibt r0, #1 : sms (!M_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; ResFFN2a: tmp = relu(W_enc4(h))
    iwt r0, #!OFF_W_ENC4 : sms (!M_WPTR), r0
    iwt r0, #!G_H : sms (!M_INPTR), r0
    iwt r0, #!G_TMP : sms (!M_OUTPTR), r0
    ibt r0, #2 : sms (!M_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; ResFFN2b: h = clamp_i8(h + W_enc5(tmp)) (mode=1 res_add)
    iwt r0, #!OFF_W_ENC5 : sms (!M_WPTR), r0
    iwt r0, #!G_TMP : sms (!M_INPTR), r0
    iwt r0, #!G_H : sms (!M_OUTPTR), r0
    ibt r0, #1 : sms (!M_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    lms r15, (!M_RET2) : nop

; ---- GsuArStep: (!AR_SIN, !AR_EMB, !AR_W, !AR_SOUT) -> s_out[128] ----
GsuArStep:
    cache
    sms (!M_RET2), r11
    lms r1, (!AR_SIN)        ; s_in
    lms r2, (!AR_SOUT)       ; s_out (copy s_in -> s_out so res_add adds to s_in!)
    iwt r3, #!G_TMP          ; tmp[i] = relu(clamp_i8(s_in[i] + emb[i]))
    lms r14, (!AR_EMB)       ; ROM ptr to emb_row[0]
    iwt r12, #128 : move r13, r15
.ar_pre:
    to r4 : ldb (r1) : inc r1
    from r4 : stb (r2) : inc r2 ; s_out[i] = s_in[i]
    with r4 : sex
    to r5 : getbs : inc r14
    from r4 : add r5
    bpl .ar_pos : nop
    sub r0 : bra .ar_st : nop ; relu(x <= 0) -> 0
.ar_pos:
    iwt r6, #127 : cmp r6 : blt .ar_st : nop : move r0, r6
.ar_st:
    stb (r3) : loop : inc r3

    ; s_out = clamp_i8(s_out + W_ar(tmp))
    iwt r0, #128 : sms (!M_ROWS), r0 : sms (!M_TOTAL), r0
    ibt r0, #32 : sms (!M_KBYTES), r0
    lms r0, (!AR_W) : sms (!M_WPTR), r0
    iwt r0, #!G_TMP : sms (!M_INPTR), r0
    lms r0, (!AR_SOUT) : sms (!M_OUTPTR), r0
    ibt r0, #1 : sms (!M_MODE), r0
    %gsu_call(GsuTernaryMatVec)
    lms r15, (!M_RET2) : nop

; ---- GsuTopK: deterministic top-K (lower ID wins ties!) over !G_LOGITS[0..TK_N-1] ----
GsuTopK:
    cache
    sms (!M_RET2), r11
    lms r7, (!TK_K)          ; K (1..3)
    lms r8, (!TK_OUT)        ; word array out[0..K-1]
    iwt r9, #!TK_VAL         ; word array val[0..K-1]
    ; Init out[p] = -1, val[p] = -129
    move r1, r8 : move r2, r9 : move r12, r7 : move r13, r15
.tk_init:
    iwt r0, #-1 : stw (r1) : inc r1 : inc r1
    iwt r0, #-129 : stw (r2) : inc r2 : inc r2
    loop : nop

    ; Loop v = 0 .. TK_N - 1
    ibt r3, #0               ; v
    lms r10, (!TK_N)
.tk_v:
    iwt r1, #!G_LOGITS : from r1 : add r3 : move r1, r0
    to r4 : ldb (r1) : with r4 : sex ; r4 = lv (int16)
    ibt r5, #0               ; p = 0..K-1
.tk_p:
    from r5 : cmp r7 : bge .tk_nextv : nop
    from r5 : add r5 : move r6, r0 ; p*2
    from r9 : add r6 : to r1 : ldw (r0) ; r1 = val[p]
    ; Strict > : lv > val[p] iff val[p] < lv (cmp: r1 - r4 < 0 -> blt!)
    from r1 : cmp r4 : bge .tk_nextp : nop
    ; Shift q = K-1 down to p+1
    from r7 : sub #1 : move r2, r0 ; q = K - 1
.tk_sh:
    from r2 : cmp r5 : beq .tk_ins : nop
    from r2 : add r2 : move r6, r0 ; q*2
    from r6 : sub #2 : move r1, r0 ; (q-1)*2
    ; out[q] = out[q-1]
    from r8 : add r1 : ldw (r0)
    move r11, r0 : from r8 : add r6 : from r11 : stw (r0)
    ; val[q] = val[q-1]
    from r9 : add r1 : ldw (r0) : move r11, r0
    from r9 : add r6 : from r11 : stw (r0)
    dec r2 : bra .tk_sh : nop
.tk_ins:
    from r5 : add r5 : move r6, r0
    from r8 : add r6 : from r3 : stw (r0)
    from r9 : add r6 : from r4 : stw (r0)
    bra .tk_nextv : nop
.tk_nextp:
    inc r5 : bra .tk_p : nop
.tk_nextv:
    inc r3 : from r3 : cmp r10 : bne .tk_v : nop
    lms r15, (!M_RET2) : nop
GsuBlock5End:

; ============================================================================
; BLOCK 6 ($01:8C00): GsuSketchStep (CMD=1) — SmartBeam Outer Loops
; ============================================================================
org $018C00
GsuBlock6Start:
GsuSketchStep:
    cache
    ; Guard: if V_DONE != 0 or V_STEP >= 8 -> stop immediately
    lms r0, (!V_DONE) : moves r0, r0 : bne .ss_stop : nop
    lms r1, (!V_STEP) : ibt r6, #8 : from r1 : cmp r6 : bge .ss_stop : nop

    ; 1. Compute current (cur_inter, cur_union, cur_iou_pct)
    iwt r1, #!G_RENDERED
    %gsu_call(GsuCalcIoU)    ; r4=inter, r5=union, r0=iou_pct
    sms (!SB_CUR_I), r4 : sms (!SB_CUR_U), r5
    sms (!V_INTER), r4 : sms (!V_UNION), r5 : sms (!V_IOU_PCT), r0

    ; Early termination: union == 0 OR inter == union
    moves r5, r5 : beq .ss_early : nop
    from r4 : cmp r5 : bne .ss_run : nop
.ss_early:
    ; Write HALT (9,0,0,0) to PROG_BUF[step], step++, done=1
    iwt r15, #GsuCommitHalt : nop

.ss_stop:
    stop : nop

.ss_run:
    ; Init best = current, found = 0, n_cands = 0
    sms (!SB_BEST_I), r4 : sms (!SB_BEST_U), r5
    sub r0 : sms (!SB_FOUND), r0 : sms (!SB_NCANDS), r0

    ; 2. Build 576-dim spatial residual & run 5-layer Visual Encoder -> G_H[128]
    %gsu_call(GsuBuildFeatures)
    %gsu_call(GsuEncode)

    ; 3. Head OP: logits_op[0..9] = W_head_op(h)
    ibt r0, #10 : sms (!M_ROWS), r0 : sms (!M_TOTAL), r0
    ibt r0, #32 : sms (!M_KBYTES), r0
    iwt r0, #!OFF_W_HOP : sms (!M_WPTR), r0
    iwt r0, #!G_H : sms (!M_INPTR), r0
    iwt r0, #!G_LOGITS : sms (!M_OUTPTR), r0
    sub r0 : sms (!M_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; Copy logits_op[0..9] -> G_LOGITS_OP for parity verification!
    iwt r1, #!G_LOGITS : iwt r2, #!G_LOGITS_OP : ibt r12, #5 : move r13, r15
.cp_lop: ldw (r1) : stw (r2) : inc r1 : inc r1 : inc r2 : loop : inc r2

    ; top_ops = topk(logits_op[0..8], K=3) (exclude HALT=9!)
    ibt r0, #9 : sms (!TK_N), r0
    ibt r0, #3 : sms (!TK_K), r0
    iwt r0, #!TOP_OP : sms (!TK_OUT), r0
    %gsu_call(GsuTopK)

    ; ---- Loop oi = 0..2 ----
    sub r0 : sms (!SB_OI), r0
GsuLpOi:
    lms r1, (!SB_OI) : from r1 : add r1 : iwt r2, #!TOP_OP : add r2 : ldw (r0)
    sms (!SB_OP), r0
    ; s1 = ar_step(h, EMB_OP[op], W_ar0)
    iwt r6, #128 : lmult : iwt r2, #!OFF_EMB_OP : from r4 : add r2 : sms (!AR_EMB), r0
    iwt r0, #!G_H : sms (!AR_SIN), r0
    iwt r0, #!OFF_W_AR0 : sms (!AR_W), r0
    iwt r0, #!G_S1 : sms (!AR_SOUT), r0
    %gsu_call(GsuArStep)

    ; logits_x[0..15] = W_head_x(s1)
    ibt r0, #16 : sms (!M_ROWS), r0 : sms (!M_TOTAL), r0
    ibt r0, #32 : sms (!M_KBYTES), r0
    iwt r0, #!OFF_W_HX : sms (!M_WPTR), r0
    iwt r0, #!G_S1 : sms (!M_INPTR), r0
    iwt r0, #!G_LOGITS : sms (!M_OUTPTR), r0
    sub r0 : sms (!M_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; kx = 2 if oi < 2 else 1
    lms r1, (!SB_OI) : from r1 : sub #2 : bmi .kx_two : nop
    ibt r2, #1 : bra .kx_ok : nop
.kx_two:
    ibt r2, #2
.kx_ok:
    sms (!SB_KX), r2 : sms (!TK_K), r2
    ibt r0, #16 : sms (!TK_N), r0
    iwt r0, #!TOP_X : sms (!TK_OUT), r0
    %gsu_call(GsuTopK)

    ; Jump into Block 7 for inner xi/yi/pi/p2 + candidate rollout!
    iwt r15, #GsuSmartBeamInner : nop

GsuNextOi:
    cache
    lms r1, (!SB_OI) : inc r1 : sms (!SB_OI), r1
    from r1 : sub #3 : beq .sb_finish : nop
    iwt r15, #GsuLpOi : nop

.sb_finish:
    iwt r15, #GsuCommitStep : nop
GsuBlock6End:

; ============================================================================
; BLOCK 7 ($01:8E00): SmartBeam Inner Loops (xi/yi/pi/p2) + IoU Rollout + Commit
; ============================================================================
org $018E00
GsuBlock7Start:
GsuSmartBeamInner:
    cache
    sub r0 : sms (!SB_XI), r0
.lp_xi:
    lms r1, (!SB_XI) : from r1 : add r1 : iwt r2, #!TOP_X : add r2 : ldw (r0)
    sms (!SB_X), r0
    ; s2 = ar_step(s1, EMB_X[x], W_ar1)
    iwt r6, #128 : lmult : iwt r2, #!OFF_EMB_X : from r4 : add r2 : sms (!AR_EMB), r0
    iwt r0, #!G_S1 : sms (!AR_SIN), r0
    iwt r0, #!OFF_W_AR1 : sms (!AR_W), r0
    iwt r0, #!G_S2 : sms (!AR_SOUT), r0
    %gsu_call(GsuArStep)

    ; logits_y[0..15] = W_head_y(s2)
    ibt r0, #16 : sms (!M_ROWS), r0 : sms (!M_TOTAL), r0
    ibt r0, #32 : sms (!M_KBYTES), r0
    iwt r0, #!OFF_W_HY : sms (!M_WPTR), r0
    iwt r0, #!G_S2 : sms (!M_INPTR), r0
    iwt r0, #!G_LOGITS : sms (!M_OUTPTR), r0
    sub r0 : sms (!M_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; ky = 2 if oi == 0 else 1
    lms r1, (!SB_OI) : moves r1, r1 : beq .ky_two : nop
    ibt r2, #1 : bra .ky_ok : nop
.ky_two:
    ibt r2, #2
.ky_ok:
    sms (!SB_KY), r2 : sms (!TK_K), r2
    ibt r0, #16 : sms (!TK_N), r0
    iwt r0, #!TOP_Y : sms (!TK_OUT), r0
    %gsu_call(GsuTopK)

    sub r0 : sms (!SB_YI), r0
.lp_yi:
    lms r1, (!SB_YI) : from r1 : add r1 : iwt r2, #!TOP_Y : add r2 : ldw (r0)
    sms (!SB_Y), r0
    ; s3 = ar_step(s2, EMB_Y[y], W_ar2)
    iwt r6, #128 : lmult : iwt r2, #!OFF_EMB_Y : from r4 : add r2 : sms (!AR_EMB), r0
    iwt r0, #!G_S2 : sms (!AR_SIN), r0
    iwt r0, #!OFF_W_AR2 : sms (!AR_W), r0
    iwt r0, #!G_S3 : sms (!AR_SOUT), r0
    %gsu_call(GsuArStep)

    ; logits_p1[0..15] = W_head_p1(s3)
    ibt r0, #16 : sms (!M_ROWS), r0 : sms (!M_TOTAL), r0
    ibt r0, #32 : sms (!M_KBYTES), r0
    iwt r0, #!OFF_W_HP1 : sms (!M_WPTR), r0
    iwt r0, #!G_S3 : sms (!M_INPTR), r0
    iwt r0, #!G_LOGITS : sms (!M_OUTPTR), r0
    sub r0 : sms (!M_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; kp1 = 2 if (oi==0 and xi==0 and yi==0) else 1
    lms r1, (!SB_OI) : lms r2, (!SB_XI) : from r1 : or r2
    lms r2, (!SB_YI) : or r2 : beq .kp1_two : nop
    ibt r1, #1 : bra .kp1_ok : nop
.kp1_two:
    ibt r1, #2
.kp1_ok:
    sms (!SB_KP1), r1 : sms (!TK_K), r1
    ibt r0, #16 : sms (!TK_N), r0
    iwt r0, #!TOP_P1 : sms (!TK_OUT), r0
    %gsu_call(GsuTopK)

    sub r0 : sms (!SB_PI), r0
.lp_pi:
    lms r1, (!SB_PI) : from r1 : add r1 : iwt r2, #!TOP_P1 : add r2 : ldw (r0)
    sms (!SB_P1), r0
    %gsu_call(GsuEvalP1AndP2)

    ; Advance pi, yi, xi
    lms r1, (!SB_PI) : inc r1 : sms (!SB_PI), r1
    lms r2, (!SB_KP1) : from r1 : cmp r2 : bge .nx_yi : nop
    iwt r15, #.lp_pi : nop
.nx_yi:
    lms r1, (!SB_YI) : inc r1 : sms (!SB_YI), r1
    lms r2, (!SB_KY) : from r1 : cmp r2 : bge .nx_xi : nop
    iwt r15, #.lp_yi : nop
.nx_xi:
    lms r1, (!SB_XI) : inc r1 : sms (!SB_XI), r1
    lms r2, (!SB_KX) : from r1 : cmp r2 : bge .nx_oi : nop
    iwt r15, #.lp_xi : nop
.nx_oi:
    iwt r15, #GsuNextOi : nop
GsuBlock7End:

; ============================================================================
; BLOCK 8 ($01:9000): P2 AR Head + Candidate Rollout & uint16-Safe IoU Verifier
; ============================================================================
org $019000
GsuBlock8Start:
GsuEvalP1AndP2:
    cache
    sms (!M_RET3), r11

    ; Check P2_MAX[op]: if 0 -> top_p2s = [0], kp2 = 1!
    lms r1, (!SB_OP) : iwt r2, #!OFF_P2_MAX : from r1 : to r14 : add r2
    getb : move r5, r0
    moves r5, r5 : bne .p2_run : nop
    sub r0 : sms (!TOP_P2), r0
    ibt r0, #1 : sms (!SB_KP2), r0
    bra .p2_loop_start : nop

.p2_run:
    ; s4 = ar_step(s3, EMB_P1[p1], W_ar3)
    lms r0, (!SB_P1) : iwt r6, #128 : lmult : iwt r2, #!OFF_EMB_P1 : from r4 : add r2 : sms (!AR_EMB), r0
    iwt r0, #!G_S3 : sms (!AR_SIN), r0
    iwt r0, #!OFF_W_AR3 : sms (!AR_W), r0
    iwt r0, #!G_S4 : sms (!AR_SOUT), r0
    %gsu_call(GsuArStep)

    ; logits_p2[0..P2_MAX[op]] = W_head_p2(s4, rows=P2_MAX[op]+1, total=16!)
    lms r1, (!SB_OP) : iwt r2, #!OFF_P2_MAX : from r1 : to r14 : add r2
    getb : inc r0 : sms (!M_ROWS), r0 : sms (!TK_N), r0
    ibt r0, #16 : sms (!M_TOTAL), r0
    ibt r0, #32 : sms (!M_KBYTES), r0
    iwt r0, #!OFF_W_HP2 : sms (!M_WPTR), r0
    iwt r0, #!G_S4 : sms (!M_INPTR), r0
    iwt r0, #!G_LOGITS : sms (!M_OUTPTR), r0
    sub r0 : sms (!M_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ibt r0, #2 : sms (!SB_KP2), r0 : sms (!TK_K), r0
    iwt r0, #!TOP_P2 : sms (!TK_OUT), r0
    %gsu_call(GsuTopK)

.p2_loop_start:
    sub r0 : sms (!SB_P2I), r0
.p2_lp:
    lms r1, (!SB_P2I) : from r1 : add r1 : iwt r2, #!TOP_P2 : add r2 : ldw (r0)
    sms (!SB_P2), r0

    ; Copy RENDERED[256] -> CAND_BUF[256]
    iwt r1, #!G_RENDERED : iwt r2, #!G_CAND_BUF : iwt r12, #128 : move r13, r15
.cp_rc: ldw (r1) : stw (r2) : inc r1 : inc r1 : inc r2 : loop : inc r2

    ; Rasterize (op, x, y, p1, p2) onto CAND_BUF
    iwt r0, #!G_CAND_BUF : sms (!R_CANV), r0
    lms r0, (!SB_OP) : sms (!R_OP), r0
    lms r0, (!SB_X)  : sms (!R_X), r0
    lms r0, (!SB_Y)  : sms (!R_Y), r0
    lms r0, (!SB_P1) : sms (!R_P1), r0
    lms r0, (!SB_P2) : sms (!R_P2), r0
    %gsu_call(GsuRasterize)

    ; Compute (inter, union) of (CAND_BUF, TARGET) fast (no division!)
    iwt r1, #!G_CAND_BUF : iwt r2, #!G_TARGET
    sub r0 : move r7, r0 : move r5, r0
    iwt r12, #256 : move r13, r15
.ev_iou:
    to r3 : ldb (r1) : inc r1
    to r6 : ldb (r2) : inc r2
    from r3 : and r6 : beq .ev_ni : nop : inc r7
.ev_ni:
    from r3 : or r6 : beq .ev_nu : nop : inc r5
.ev_nu:
    loop : nop

    ; n_cands++
    lms r1, (!SB_NCANDS) : inc r1 : sms (!SB_NCANDS), r1

    ; Exact uint16-safe improvement check (SPEC.md §4.6):
    ; if union > 0 and best_inter < best_union:
    ;     if (inter == union) or (inter * best_union > best_inter * union):
    moves r5, r5 : beq .ev_next : nop
    lms r8, (!SB_BEST_I) : lms r9, (!SB_BEST_U)
    from r8 : cmp r9 : bge .ev_next : nop ; already 100% matched!
    from r7 : cmp r5 : beq .ev_win : nop  ; candidate is 100% match!

    ; Unsigned 16-bit cross-multiplication via LMULT (max 255*256 = 65,280!)
    move r6, r9 : from r7 : lmult : move r10, r4 ; r10 = lhs = inter * best_union
    move r6, r5 : from r8 : lmult : move r11, r4 ; r11 = rhs = best_inter * union
    ; Unsigned lhs > rhs iff rhs < lhs (CMP Carry=0 -> bcc!)
    from r11 : cmp r10 : bcs .ev_next : nop

.ev_win:
    sms (!SB_BEST_I), r7 : sms (!SB_BEST_U), r5
    ibt r0, #1 : sms (!SB_FOUND), r0
    lms r0, (!SB_OP) : sms (!SB_BEST_OP), r0
    lms r0, (!SB_X)  : sms (!SB_BEST_X), r0
    lms r0, (!SB_Y)  : sms (!SB_BEST_Y), r0
    lms r1, (!SB_P1) : from r1 : add r1 : add r0 : add r0 : add r0
    lms r2, (!SB_P2) : or r2 : sms (!SB_BEST_PRM), r0
    ; Copy CAND_BUF[256] -> BEST_CANV[256]
    iwt r1, #!G_CAND_BUF : iwt r2, #!G_BEST_CANV : iwt r12, #128 : move r13, r15
.cp_cb: ldw (r1) : stw (r2) : inc r1 : inc r1 : inc r2 : loop : inc r2

.ev_next:
    lms r1, (!SB_P2I) : inc r1 : sms (!SB_P2I), r1
    lms r2, (!SB_KP2) : from r1 : cmp r2 : bge .ev_ret : nop
    iwt r15, #.p2_lp : nop
.ev_ret:
    lms r15, (!M_RET3) : nop
GsuBlock8End:

; ============================================================================
; BLOCK 9 ($01:9200): Commit Winning Primitive OR HALT
; ============================================================================
org $019200
GsuBlock9Start:
; ---- GsuCommitStep: commit winning primitive OR HALT if no improvement ----
GsuCommitStep:
    cache
    lms r0, (!SB_NCANDS) : sms (!V_NCANDS), r0
    lms r0, (!SB_FOUND) : moves r0, r0 : beq GsuCommitHalt : nop

    ; Write best_cmd to PROG_BUF[step]
    lms r1, (!V_STEP)
    from r1 : add r1 : add r0 : iwt r2, #!G_PROG_BUF : add r2 : move r3, r0
    lms r0, (!SB_BEST_OP)  : stb (r3) : inc r3
    lms r0, (!SB_BEST_X)   : stb (r3) : inc r3
    lms r0, (!SB_BEST_Y)   : stb (r3) : inc r3
    lms r0, (!SB_BEST_PRM) : stb (r3)

    ; Copy BEST_CANV[256] -> RENDERED[256]
    iwt r1, #!G_BEST_CANV : iwt r2, #!G_RENDERED : iwt r12, #128 : move r13, r15
.cp_br: ldw (r1) : stw (r2) : inc r1 : inc r1 : inc r2 : loop : inc r2

    ; Recompute exact (inter, union, iou_pct) & save history
    iwt r1, #!G_RENDERED
    %gsu_call(GsuCalcIoU)    ; r4=inter, r5=union, r0=iou_pct
    sms (!V_INTER), r4 : sms (!V_UNION), r5 : sms (!V_IOU_PCT), r0
    lms r1, (!V_STEP) : from r1 : add r1 : iwt r2, #!G_STEP_IOUS : add r2 : move r3, r0
    lms r0, (!V_IOU_PCT) : stw (r3)

    ; step_count++, prog_len = step_count; done = 1 if step==8 or inter==union
    lms r1, (!V_STEP) : inc r1 : sms (!V_STEP), r1 : sms (!V_PROG_LEN), r1
    ibt r6, #8 : from r1 : cmp r6 : beq .set_done : nop
    from r4 : cmp r5 : beq .set_done : nop
    stop : nop
.set_done:
    ibt r0, #1 : sms (!V_DONE), r0
    stop : nop

GsuCommitHalt:
    cache
    lms r1, (!V_STEP)
    ibt r6, #8 : from r1 : cmp r6 : bge .ch_done : nop
    from r1 : add r1 : add r0 : iwt r2, #!G_PROG_BUF : add r2 : move r3, r0
    ibt r0, #9 : stb (r3) : inc r3
    sub r0 : stb (r3) : inc r3 : stb (r3) : inc r3 : stb (r3)
    inc r1 : sms (!V_STEP), r1 : sms (!V_PROG_LEN), r1
.ch_done:
    ibt r0, #1 : sms (!V_DONE), r0
    stop : nop
GsuBlock9End:
