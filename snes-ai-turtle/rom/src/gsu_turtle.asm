; ============================================================================
; SNES SuperFX (GSU-2 @ 21.47 MHz) True Conceptual Fusion Turtle Engine (TRTL v3)
; ============================================================================
; Implements snes-ai-turtle/ml/SPEC.md bit-for-bit on genuine 1993 SuperFX
; GSU-2 hardware in ONE single ROM bank (ROMB = $41, 46,904 B) and 64 KB SRAM:
;
;   V_CMD = 0: Engine A LLM Init (zero h[3][96], Galois LFSR from prompt_idx,
;              start 4-token prefill: SUBJECT -> ELEMENT -> FORM -> ACCENT)
;   V_CMD = 1: Engine A LLM Step (prefill SUBJ/ELEM/FORM or generate 1 opcode
;              via 3-layer 1.58-bit MinGRU + ReLU FFN + Top-8 sampler, M_out=56)
;   V_CMD = 2: Engine B VM Init (clear 160x128 Mode 3 FB to color 7 via PLOT,
;              init Q10.6 turtle at (80,64) heading UP, mirror_x=0, stack/loop=0)
;   V_CMD = 3: Engine B VM Step (execute up to V_BUDGET ops or 1 draw primitive
;              of the 56-opcode Turtle/Vector ISA up to MAX_VM_STEPS = 640!)
; ============================================================================

; ---- Cart SRAM Mailbox ($70:0000..$70:001F, RAMBR = $00) ----
!V_CMD        = $0000    ; 0=LLM_INIT, 1=LLM_STEP, 2=VM_INIT, 3=VM_STEP
!V_PROMPT     = $0002    ; uint16 prompt_idx = (((subj*8+elem)*4+form)*4+acc) (0..1279)
!V_SEED       = $0004    ; uint16 seed (0..65535)
!V_BUDGET     = $0006    ; uint16 ops budget; bit 15 ($8000) = stop after 1 draw op
!V_STEP       = $0008    ; uint16 current LLM token step (0..64)
!V_CUR_TOK    = $000A    ; uint16 current LLM input token (0..81)
!V_LAST_TOK   = $000C    ; uint16 last emitted LLM token (0..55)
!V_RNG        = $000E    ; uint16 Galois LFSR state
!V_PROG_LEN   = $0010    ; uint16 generated program length (0..64)
!V_LLM_DONE   = $0012    ; uint16 0=generating, 1=HALT emitted
!V_VM_DONE    = $0014    ; uint16 0=drawing, 1=finished
!V_VM_PC      = $0016    ; uint16 current VM program counter (0..prog_len)
!V_VM_STEPS   = $0018    ; uint16 total VM ops executed (0..640)
!V_TURTLE_PX  = $001A    ; int16 current turtle pixel X (for OAM cursor)
!V_TURTLE_PY  = $001C    ; int16 current turtle pixel Y (for OAM cursor)
!V_TURTLE_ANG = $001E    ; uint16 current turtle angle 0..23 (for OAM cursor)

; ---- Engine A Internal Scratch ($0020..$003E) ----
!V_RET        = $0020
!V_LAYER      = $0022
!V_LBASE      = $0024
!V_HL_PTR     = $0026
!V_M_ROWS     = $0028
!V_WPTR       = $002A
!V_INPTR      = $002C
!V_OUTPTR     = $002E
!V_MODE       = $0030
!V_ROW_LEFT   = $0032
!V_BPTR       = $0034
!V_WCUR       = $0036
!V_V_IDX      = $0038
!V_P_IDX      = $003A
!V_SUM_W      = $003C
!V_THRESH     = $003E

; ---- Engine B Persistent State & Primitive Scratch ($0040..$0076) ----
!V_X_FP       = $0040    ; int16 Q10.6 turtle X (home = 5120)
!V_Y_FP       = $0042    ; int16 Q10.6 turtle Y (home = 4096)
!V_COL_IDX    = $0044    ; uint16 0..7 (plots CGRAM 8 + col_idx)
!V_SP         = $0046    ; uint16 0..4 (4-deep state stack)
!V_LOOP_ACT   = $0048    ; uint16 0 or 1
!V_LOOP_PC    = $004A    ; uint16 loop body start PC
!V_LOOP_REM   = $004C    ; uint16 remaining iterations
!V_LAST_OP    = $004E    ; uint16 last executed opcode (0..55) for HUD
!V_LAST_PC    = $0050    ; uint16 PC of last executed opcode for HUD highlight
!V_OPS_LEFT   = $0052    ; uint16 remaining ops in current VM_STEP call
!V_STOP_DRAW  = $0054    ; uint16 1 = stop after 1 visible draw op
!V_DREW_ANY   = $0056    ; uint16 1 if a visible draw primitive executed
!V_CUR_OP     = $0058    ; uint16 currently dispatched opcode
!V_TMP_A      = $005A    ; scratch x1 / cx / x0
!V_TMP_B      = $005C    ; scratch y1 / cy / x1
!V_TMP_C      = $005E    ; scratch r / h / row
!V_TMP_D      = $0060    ; scratch y / y_end
!V_VM_RET     = $0062    ; saved return PC
!V_SUBJ       = $0064    ; uint16 subj_id (0..9 -> tok 56..65)
!V_ELEM       = $0066    ; uint16 elem_id (0..7 -> tok 66..73)
!V_FORM       = $0068    ; uint16 form_id (0..3 -> tok 74..77)
!V_ACC        = $006A    ; uint16 acc_id  (0..3 -> tok 78..81)
!V_PHASE      = $006C    ; uint16 0=SUBJ, 1=ELEM, 2=FORM, 3=gen from ACC
!V_MIRROR_X   = $006E    ; uint16 0 or 1 (horizontal mirror around x=80: 160-x)
!V_TMP_E      = $0070    ; scratch mirror pass flag for hline
!V_HL_X0      = $0072    ; saved unclipped x0 for mirrored hline
!V_HL_X1      = $0074    ; saved unclipped x1 for mirrored hline

; ---- Cart SRAM Buffers ($70:0100..$70:54FF) ----
!PROG_BUF     = $0100    ; 64 B: generated turtle bytecode (0..55)
!VM_STACK     = $0140    ; 32 B: 4 x 8B (x_fp, y_fp, ang, col_idx)
!LLM_H        = $0200    ; 288 B: h[3][96] int8 ($0200, $0260, $02C0)
!LLM_X        = $0320    ; 96 B:  x[96] int8
!LLM_TMP      = $0380    ; 96 B:  tmp[96] / z_pre[96] int8

!FB_BASE      = $0400    ; 20,480 B: SCBR=$01 160x128 8bpp Mode 3 hardware PLOT FB

!LLM_ZTMP     = $5400    ; 96 B:  h_pre[96] int8 during MinGRU combine
!TOP_IDX      = $5460    ; 16 B:  8 x int16 top-k token indices
!TOP_VAL      = $5470    ; 16 B:  8 x int16 top-k logit values
!TOP_W        = $5480    ; 16 B:  8 x int16 top-k exp weights
!LLM_LOGITS   = $54C0    ; 56 B:  logits[56] int8

; ---- Bank $41 TRTL v3 Fixed Offsets (SPEC.md §6.2) ----
!TRTL_BANK    = $41
!OFF_SIGMOID  = $0100    ; 256 B uint8
!OFF_TANH     = $0200    ; 256 B int8
!OFF_EXP      = $0300    ; 256 B uint8
!OFF_DX_Q6    = $0400    ; 24 B int8
!OFF_DY_Q6    = $0418    ; 24 B int8
!OFF_PALETTES = $0430    ; 256 B (8 x 16 uint16 LE BGR555)
!OFF_OOD_MASK = $0530    ; 160 B (1,280-bit LSB-first OOD bitmap)
!OFF_OOD_SHOW = $05D0    ; 32 B (16 x uint16 LE showcase prompt_idx, $FFFF-term)
!OFF_OOD_SEED = $05F0    ; 16 B (uint8 recommended showcase seed)
!OFF_EMB      = $0600    ; 7,872 B int8 (82 x 96)
!OFF_LAYERS   = $2500    ; 36,030 B (3 x 12,010 B)
!OFF_LM_HEAD  = $B1BE    ; 1,402 B (56 x 96 ternary block)

macro gsu_call(target)
    iwt r11, #?ret
    iwt r15, #<target>
    nop
?ret:
endmacro

; ============================================================================
; BLOCK 0 ($01:8000): Entry Dispatch + LLM Init (V_CMD=0) + VM Init (V_CMD=2)
; ============================================================================
org $018000
arch superfx

GsuBlock0Start:
GsuEntry:
    cache
    ibt r0, #$00
    ramb                     ; RAMBR = $00 (64 KB single-bank SRAM)
    ibt r0, #!TRTL_BANK
    romb                     ; ROMBR = $41 (entire TRTL v3 binary!)
    ibt r0, #$01
    cmode                    ; POR = $01 (plot color 0 normally)

    lms r0, (!V_CMD)
    moves r0, r0
    beq GsuLlmInit
    dec r0
    beq .go_llm_step
    dec r0
    beq GsuVmInit
    nop
    iwt r15, #GsuVmStep
    nop
.go_llm_step:
    iwt r15, #GsuLlmStep
    nop

GsuLlmInit:
    ; 1. Zero h[3][96] (288 bytes = 144 words at !LLM_H)
    iwt r1, #!LLM_H
    sub r0
    iwt r12, #144
    move r13, r15
.clr_h:
    stw (r1)
    inc r1
    loop
    inc r1

    ; 2. rng = (seed ^ (((prompt + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF; if 0 -> 0xACE1
    lms r0, (!V_PROMPT)
    inc r0
    iwt r6, #$9E37
    lmult                    ; r4 = lo16((prompt + 1) * 0x9E37)
    lms r0, (!V_SEED)
    xor r4
    bne .rng_ok
    nop
    iwt r0, #$ACE1
.rng_ok:
    sms (!V_RNG), r0

    ; 3. Start 4-token prefill: phase=0, cur_tok = 56 + subj_id, step = 0
    lms r0, (!V_SUBJ)
    ibt r1, #56
    add r1
    sms (!V_CUR_TOK), r0
    sub r0
    sms (!V_PHASE), r0
    sms (!V_STEP), r0
    sms (!V_PROG_LEN), r0
    sms (!V_LLM_DONE), r0
    sms (!V_LAST_TOK), r0
    stop
    nop

GsuVmInit:
    ; 1. Clear 160x128 Mode 3 hardware PLOT framebuffer to palette index 7!
    ibt r0, #7
    color
    sub r0
    move r2, r0              ; y = 0..127
    iwt r3, #128
.clr_y:
    sub r0
    move r1, r0              ; x = 0..159
    iwt r12, #160
    move r13, r15
.clr_x:
    loop
    plot                     ; hardware PLOT auto-increments R1!
    inc r2
    from r2 : cmp r3
    bne .clr_y
    nop
    rpix                     ; flush final 8px plot cache!

    ; 2. Reset Turtle VM state to HOME (80<<6, 64<<6), ang=0, col=0, mirror_x=0
    iwt r0, #5120            ; 80 << 6
    sms (!V_X_FP), r0
    iwt r0, #4096            ; 64 << 6
    sms (!V_Y_FP), r0
    ibt r0, #80
    sms (!V_TURTLE_PX), r0
    ibt r0, #64
    sms (!V_TURTLE_PY), r0
    sub r0
    sms (!V_TURTLE_ANG), r0
    sms (!V_COL_IDX), r0
    sms (!V_MIRROR_X), r0
    sms (!V_SP), r0
    sms (!V_LOOP_ACT), r0
    sms (!V_LOOP_PC), r0
    sms (!V_LOOP_REM), r0
    sms (!V_VM_PC), r0
    sms (!V_VM_STEPS), r0
    sms (!V_VM_DONE), r0
    sms (!V_LAST_PC), r0
    ibt r0, #49              ; NOP sentinel before first step
    sms (!V_LAST_OP), r0
    stop
    nop
GsuBlock0End:

; ============================================================================
; BLOCK 1 ($01:8200): Engine A LLM Step Orchestrator (4-Slot Prefill + 1 Tok)
; ============================================================================
org $018200
GsuBlock1Start:
GsuLlmStep:
    cache
    ; Check forced HALT at phase == 3 and step == 63 (SPEC.md §5: no forward or rng!)
    lms r0, (!V_PHASE)
    ibt r1, #3
    cmp r1
    bne .run_fwd
    nop
    lms r0, (!V_STEP)
    iwt r1, #63
    cmp r1
    bne .run_fwd
    nop
    iwt r2, #(!PROG_BUF+63)
    ibt r0, #48
    stb (r2)
    sms (!V_LAST_TOK), r0
    ibt r0, #64
    sms (!V_STEP), r0
    sms (!V_PROG_LEN), r0
    ibt r0, #1
    sms (!V_LLM_DONE), r0
    stop
    nop

.run_fwd:
    ; 1. Embedding lookup: x[0..95] = EMB[cur_tok, 0..95]
    lms r0, (!V_CUR_TOK)
    iwt r6, #96
    lmult                    ; r4 = cur_tok * 96
    iwt r1, #!OFF_EMB
    from r4 : to r14 : add r1
    iwt r2, #!LLM_X
    iwt r12, #96
    move r13, r15
.emb_lp:
    getb
    inc r14
    stb (r2)
    loop
    inc r2

    ; 2. Layer loop: l = 0..2
    sub r0
    sms (!V_LAYER), r0
    iwt r0, #!OFF_LAYERS
    sms (!V_LBASE), r0
    iwt r0, #!LLM_H
    sms (!V_HL_PTR), r0

.layer_lp:
    iwt r0, #96
    sms (!V_M_ROWS), r0

    ; 2a. z_pre = W_z(x) -> LLM_TMP (mode=0)
    lms r0, (!V_LBASE)
    sms (!V_WPTR), r0
    iwt r0, #!LLM_X
    sms (!V_INPTR), r0
    iwt r0, #!LLM_TMP
    sms (!V_OUTPTR), r0
    sub r0
    sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2b. h_pre = W_h(x) -> LLM_ZTMP (mode=0)
    lms r0, (!V_LBASE)
    iwt r1, #2402
    add r1
    sms (!V_WPTR), r0
    iwt r0, #!LLM_ZTMP
    sms (!V_OUTPTR), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2c. MinGRU in-place update on h[l]
    %gsu_call(GsuMinGruCombine)

    ; 2d. x += W_o(h[l]) (mode=1 res_add)
    lms r0, (!V_LBASE)
    iwt r1, #4804
    add r1
    sms (!V_WPTR), r0
    lms r0, (!V_HL_PTR)
    sms (!V_INPTR), r0
    iwt r0, #!LLM_X
    sms (!V_OUTPTR), r0
    ibt r0, #1
    sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2e. tmp = ReLU(W_up(x)) (mode=2 relu)
    lms r0, (!V_LBASE)
    iwt r1, #7206
    add r1
    sms (!V_WPTR), r0
    iwt r0, #!LLM_X
    sms (!V_INPTR), r0
    iwt r0, #!LLM_TMP
    sms (!V_OUTPTR), r0
    ibt r0, #2
    sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2f. x += W_dn(tmp) (mode=1 res_add)
    lms r0, (!V_LBASE)
    iwt r1, #9608
    add r1
    sms (!V_WPTR), r0
    iwt r0, #!LLM_TMP
    sms (!V_INPTR), r0
    iwt r0, #!LLM_X
    sms (!V_OUTPTR), r0
    ibt r0, #1
    sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; Advance layer
    lms r0, (!V_LBASE)
    iwt r1, #12010
    add r1
    sms (!V_LBASE), r0
    lms r0, (!V_HL_PTR)
    iwt r1, #96
    add r1
    sms (!V_HL_PTR), r0
    lms r0, (!V_LAYER)
    inc r0
    sms (!V_LAYER), r0
    ibt r1, #3
    cmp r1
    beq .do_lm_head
    nop
    iwt r15, #.layer_lp
    nop

.do_lm_head:
    ; Check 4-token prompt prefill phase:
    ;   0 = SUBJ done -> load ELEM (66 + elem), phase = 1, stop
    ;   1 = ELEM done -> load FORM (74 + form), phase = 2, stop
    ;   2 = FORM done -> load ACC  (78 + acc),  phase = 3, stop
    ;   3 = generation step -> run LM_HEAD (M=56) + Top-8 sampler!
    lms r0, (!V_PHASE)
    moves r0, r0
    bne .chk_ph1
    nop
    ibt r0, #1
    sms (!V_PHASE), r0
    lms r0, (!V_ELEM)
    ibt r1, #66
    add r1
    sms (!V_CUR_TOK), r0
    stop
    nop
.chk_ph1:
    dec r0
    bne .chk_ph2
    nop
    ibt r0, #2
    sms (!V_PHASE), r0
    lms r0, (!V_FORM)
    ibt r1, #74
    add r1
    sms (!V_CUR_TOK), r0
    stop
    nop
.chk_ph2:
    dec r0
    bne .run_lm_head
    nop
    ibt r0, #3
    sms (!V_PHASE), r0
    lms r0, (!V_ACC)
    ibt r1, #78
    add r1
    sms (!V_CUR_TOK), r0
    stop
    nop

.run_lm_head:
    ; 3. logits[0..55] = LM_HEAD(x) (M=56, mode=0 plain)
    ibt r0, #56
    sms (!V_M_ROWS), r0
    iwt r0, #!OFF_LM_HEAD
    sms (!V_WPTR), r0
    iwt r0, #!LLM_X
    sms (!V_INPTR), r0
    iwt r0, #!LLM_LOGITS
    sms (!V_OUTPTR), r0
    sub r0
    sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; 4. Top-8 division-free sampler -> appends token & stops!
    iwt r15, #GsuSampleTop8
    nop
GsuBlock1End:

; ============================================================================
; BLOCK 2 ($01:8400): Uniform 1.58-Bit Ternary MatVec Kernel (K = 96)
; ============================================================================
macro trit_fast()
    lsr                      ; CY = b0
    bcs ?b0_1
    lsr                      ; delay slot: CY = b1
    bcc ?done                ; 00 -> skip (zero SRAM read!)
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

org $018400
GsuBlock2Start:
GsuTernaryMatVec:
    cache
    sms (!V_RET), r11

    ; bias_ptr = V_WPTR + M*24, mult_ptr = bias_ptr + M
    lms r0, (!V_M_ROWS)
    sms (!V_ROW_LEFT), r0
    iwt r6, #24
    lmult                    ; r4 = M * 24
    lms r1, (!V_WPTR)
    sms (!V_WCUR), r1
    from r1 : add r4
    sms (!V_BPTR), r0
    lms r1, (!V_M_ROWS)
    to r14 : add r1
    getb : inc r14
    getbh                    ; r0 = mult_q15 (uint16)
    move r6, r0              ; PIN R6 = mult_q15

    lms r3, (!V_OUTPTR)
    lms r8, (!V_BPTR)
    lms r9, (!V_WCUR)
    lms r10, (!V_INPTR)

.row_lp:
    move r14, r9
    move r7, r10
    with r4 : sub r4
    ibt r12, #24
    move r13, r15
.byte_lp:
    getb
    inc r14
    %trit_fast()
    %trit_fast()
    %trit_fast()
    %trit_fast()
    loop
    nop

    move r9, r14
    move r14, r8
    to r1 : getbs
    inc r14
    move r8, r14

    from r4 : fmult
    rol
    add r1

    iwt r1, #127
    cmp r1
    blt .c1_lo
    nop
    move r0, r1
.c1_lo:
    iwt r1, #-127
    cmp r1
    bge .c1_ok
    nop
    move r0, r1
.c1_ok:

    lms r5, (!V_MODE)
    moves r5, r5
    beq .store_out
    dec r5
    beq .do_res
    nop
    moves r0, r0
    bpl .store_out
    nop
    sub r0
    bra .store_out
    nop

.do_res:
    to r1 : ldb (r3)
    with r1 : sex
    add r1
    iwt r1, #127
    cmp r1
    blt .c2_lo
    nop
    move r0, r1
.c2_lo:
    iwt r1, #-127
    cmp r1
    bge .store_out
    nop
    move r0, r1

.store_out:
    stb (r3)
    inc r3

    lms r0, (!V_ROW_LEFT)
    dec r0
    sms (!V_ROW_LEFT), r0
    beq .mv_done
    nop
    iwt r15, #.row_lp
    nop

.mv_done:
    lms r15, (!V_RET)
    nop
GsuBlock2End:

; ============================================================================
; BLOCK 3 ($01:8600): MinGRU In-Place State Update (h[l][0..95])
; ============================================================================
org $018600
GsuBlock3Start:
GsuMinGruCombine:
    cache
    sms (!V_RET), r11

    iwt r7, #!LLM_TMP
    iwt r8, #!LLM_ZTMP
    lms r9, (!V_HL_PTR)
    iwt r10, #128
    iwt r11, #255
    iwt r12, #96
    move r13, r15

.mg_lp:
    ldb (r7)
    sex
    add r10
    iwt r1, #!OFF_SIGMOID
    to r14 : add r1
    to r2 : getb

    ldb (r8)
    sex
    add r10
    iwt r1, #!OFF_TANH
    to r14 : add r1
    to r3 : getbs

    ldb (r9)
    sex
    to r6 : add r10
    from r11 : sub r2
    umult r6
    move r4, r0

    from r3 : to r6 : add r10
    from r2 : umult r6
    add r4
    add r10
    hib
    sub r10

    iwt r1, #-127
    cmp r1
    bge .mg_ok
    nop
    move r0, r1
.mg_ok:
    stb (r9)
    inc r7
    inc r8
    loop
    inc r9

    lms r15, (!V_RET)
    nop
GsuBlock3End:

; ============================================================================
; BLOCK 4 ($01:8800): Top-8 Division-Free Sampler (M_out=56, min_len=16)
; ============================================================================
org $018800
GsuBlock4Start:
GsuSampleTop8:
    cache
    ; 1. Mask NOP (49) = -128; if step < 16 mask HALT (48) = -128
    iwt r1, #(!LLM_LOGITS+49)
    ibt r0, #$80
    stb (r1)
    lms r2, (!V_STEP)
    ibt r3, #16
    from r2 : cmp r3
    bge .no_mhalt
    nop
    dec r1
    stb (r1)
.no_mhalt:

    ; 2. Init TOP_IDX[0..7] = -1, TOP_VAL[0..7] = -129
    iwt r1, #!TOP_IDX
    iwt r2, #!TOP_VAL
    iwt r3, #-1
    iwt r4, #-129
    ibt r12, #8
    move r13, r15
.init_top:
    from r3 : stw (r1)
    from r4 : stw (r2)
    inc r1 : inc r1
    inc r2
    loop
    inc r2

    ; 3. Insert v = 0..55 into descending Top-8 (strict >)
    sub r0
    sms (!V_V_IDX), r0
.v_lp:
    lms r5, (!V_V_IDX)
    iwt r1, #!LLM_LOGITS
    from r1 : add r5
    ldb (r0)
    sex
    move r4, r0              ; r4 = lv (-128..127)

    sub r0
    move r6, r0              ; r6 = p (0..7)
.p_lp:
    from r6 : add r6
    iwt r1, #!TOP_VAL
    add r1
    ldw (r0)
    cmp r4
    blt .do_ins
    nop
    inc r6
    ibt r1, #8
    from r6 : cmp r1
    bne .p_lp
    nop
    bra .next_v
    nop

.do_ins:
    ibt r7, #7
.sh_lp:
    from r7 : cmp r6
    beq .put_p
    nop
    from r7 : add r7
    move r8, r0
    iwt r1, #!TOP_IDX
    add r1
    move r2, r0
    dec r0 : dec r0
    ldw (r0)
    stw (r2)

    iwt r1, #!TOP_VAL
    from r8 : add r1
    move r2, r0
    dec r0 : dec r0
    ldw (r0)
    stw (r2)

    dec r7
    bra .sh_lp
    nop

.put_p:
    from r6 : add r6
    move r8, r0
    iwt r1, #!TOP_IDX
    add r1
    from r5 : stw (r0)
    iwt r1, #!TOP_VAL
    from r8 : add r1
    from r4 : stw (r0)

.next_v:
    lms r0, (!V_V_IDX)
    inc r0
    sms (!V_V_IDX), r0
    ibt r1, #56              ; M_out = 56!
    cmp r1
    bne .v_lp
    nop

    ; 4. Weights w[0..7] = EXP_LUT[min(255, max_l - top_val[i])] & sum_w
    iwt r1, #!TOP_VAL
    ldw (r1)
    move r4, r0              ; max_l
    iwt r2, #!TOP_W
    sub r0
    move r5, r0              ; sum_w
    iwt r9, #255
    ibt r12, #8
    move r13, r15
.w_lp:
    ldw (r1)
    move r6, r0
    from r4 : sub r6         ; diff = max_l - top_val[i]
    cmp r9
    blt .d_ok
    nop
    move r0, r9
.d_ok:
    iwt r3, #!OFF_EXP
    to r14 : add r3
    getb
    stw (r2)
    with r5 : add r0
    inc r1 : inc r1
    inc r2
    loop
    inc r2

    ; 5. Advance 16-bit Galois LFSR once: poly $B400
    lms r0, (!V_RNG)
    lsr
    bcc .lfsr_ok
    nop
    iwt r1, #$B400
    xor r1
.lfsr_ok:
    sms (!V_RNG), r0

    ; 6. thresh = ((rng & 0xFF) * sum_w) >> 8 (UMULT + HIB)
    lob
    move r6, r5
    umult r6
    hib
    move r4, r0              ; r4 = thresh

    ; 7. Pick first i in 0..7 where acc + w[i] > thresh
    sub r0
    move r5, r0              ; acc = 0
    iwt r1, #!TOP_W
    iwt r2, #!TOP_IDX
    ibt r12, #8
.pick_lp:
    ldw (r1)
    with r5 : add r0
    from r4 : cmp r5         ; thresh - acc < 0 iff acc > thresh
    blt .picked
    nop
    inc r1 : inc r1
    inc r2 : inc r2
    dec r12
    bne .pick_lp
    nop
    dec r2 : dec r2
.picked:
    ldw (r2)                 ; r0 = next_tok (0..55)
    move r4, r0

    ; 8. Append next_tok to PROG_BUF[step], update step/prog_len/cur_tok/done
    lms r1, (!V_STEP)
    iwt r2, #!PROG_BUF
    with r2 : add r1
    from r4 : stb (r2)
    sms (!V_LAST_TOK), r4
    inc r1
    sms (!V_STEP), r1
    sms (!V_PROG_LEN), r1
    sms (!V_CUR_TOK), r4

    ibt r2, #48              ; HALT = 48
    from r4 : cmp r2
    bne .not_halt
    nop
    ibt r0, #1
    sms (!V_LLM_DONE), r0
.not_halt:
    stop
    nop
GsuBlock4End:

; ============================================================================
; BLOCK 5 ($01:8A00): Engine B Turtle VM Step Loop & 56-Opcode Dispatch
; ============================================================================
org $018A00
GsuBlock5Start:
GsuVmStep:
    cache
    ; Unpack V_BUDGET: bit 15 = stop-after-1-draw mode, bits 14..0 = max ops
    lms r0, (!V_BUDGET)
    iwt r1, #$7FFF
    from r0 : and r1
    sms (!V_OPS_LEFT), r0
    sub r0
    sms (!V_DREW_ANY), r0
    lms r0, (!V_BUDGET)
    moves r0, r0
    bpl .no_stop_dr
    nop
    ibt r0, #1
    bra .set_sd
    nop
.no_stop_dr:
    sub r0
.set_sd:
    sms (!V_STOP_DRAW), r0

GsuVmStepLoop:
    cache
    ; Check termination conditions
    lms r0, (!V_VM_DONE)
    moves r0, r0
    bne .go_exit
    nop
    lms r0, (!V_OPS_LEFT)
    moves r0, r0
    beq .go_exit
    nop
    lms r0, (!V_STOP_DRAW)
    moves r0, r0
    beq .chk_cap
    nop
    lms r0, (!V_DREW_ANY)
    moves r0, r0
    beq .chk_cap
    nop
.go_exit:
    iwt r15, #.vm_exit_go
    nop

.chk_cap:
    lms r0, (!V_VM_STEPS)
    iwt r1, #640
    cmp r1
    blt .cap_ok
    nop
    iwt r15, #.vm_set_done
    nop
.cap_ok:
    lms r2, (!V_VM_PC)
    lms r1, (!V_PROG_LEN)
    from r2 : cmp r1
    blt .pc_ok
    nop
    iwt r15, #.vm_set_done
    nop
.pc_ok:

    ; Fetch opcode = PROG_BUF[pc]
    sms (!V_LAST_PC), r2
    iwt r1, #!PROG_BUF
    from r1 : add r2
    ldb (r0)
    lob
    sms (!V_CUR_OP), r0
    sms (!V_LAST_OP), r0
    move r4, r0              ; r4 = opcode (0..55)

    ; Advance PC, VM_STEPS, decrement OPS_LEFT
    inc r2
    sms (!V_VM_PC), r2
    lms r0, (!V_VM_STEPS)
    inc r0
    sms (!V_VM_STEPS), r0
    lms r0, (!V_OPS_LEFT)
    dec r0
    sms (!V_OPS_LEFT), r0

    ; ---- Dispatch opcode r4 (0..55) ----
    ibt r1, #9
    from r4 : cmp r1
    blt .go_move             ; 0..8: FWD_4..32, JMP_4..24
    nop
    ibt r1, #24
    from r4 : cmp r1
    blt .go_ctrl             ; 9..23: TR, TL, HOME, PUSH, POP
    nop
    ibt r1, #27
    from r4 : cmp r1
    blt .go_circ             ; 24..26: CIRC_6, CIRC_12, CIRC_20
    nop
    ibt r1, #35
    from r4 : cmp r1
    blt .go_filled           ; 27..34: DISC, RECT, TRI
    nop
    ibt r1, #40
    from r4 : cmp r1
    blt .go_ctrl             ; 35..39: REP_4..12, END_REP
    nop
    ibt r1, #48
    from r4 : cmp r1
    blt .do_col              ; 40..47: COL_0..COL_7
    nop
    beq .vm_set_done         ; 48: HALT
    nop
    ibt r1, #49
    from r4 : cmp r1
    beq .go_loop             ; 49: NOP
    nop
    ibt r1, #54
    from r4 : cmp r1
    blt .go_newgeo           ; 50..53: DIAM_8, DIAM_14, STAR_8, INV_TRI_14
    nop
    beq .do_mirror           ; 54: MIRROR_X
    nop
    ; 55: RING_16 -> handled in GsuVmCirc (double-thick r=16 & r=15!)
.go_circ:
    iwt r15, #GsuVmCirc
    nop
.go_move:
    iwt r15, #GsuVmMove
    nop
.go_ctrl:
    iwt r15, #GsuVmCtrl
    nop
.go_filled:
    iwt r15, #GsuVmFilled
    nop
.go_newgeo:
    iwt r15, #GsuVmNewGeo
    nop

.do_mirror:
    lms r0, (!V_MIRROR_X)
    ibt r1, #1
    xor r1
    sms (!V_MIRROR_X), r0
.go_loop:
    iwt r15, #GsuVmStepLoop
    nop

.do_col:
    ibt r1, #40
    from r4 : sub r1
    sms (!V_COL_IDX), r0
    iwt r15, #GsuVmStepLoop
    nop

.vm_set_done:
    ibt r0, #1
    sms (!V_VM_DONE), r0
.vm_exit_go:
    ; Update rounded pixel coordinates for OAM glowing turtle cursor
    lms r0, (!V_X_FP)
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    sms (!V_TURTLE_PX), r0
    lms r0, (!V_Y_FP)
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    sms (!V_TURTLE_PY), r0
    rpix                     ; flush hardware PLOT cache!
    stop
    nop
GsuBlock5End:

; ============================================================================
; BLOCK 6 ($01:8C00): FWD_4..32 / JMP_4..24 + Clipped/Mirrored Bresenham Line
; ============================================================================
org $018C00
GsuBlock6Start:
GsuVmMove:
    cache
    ; r4 = op (0..4 = FWD, 5..8 = JMP)
    lms r4, (!V_CUR_OP)
    ibt r1, #5
    from r4 : cmp r1
    blt .mv_idx_ok
    nop
    from r4 : sub r1
    bra .mv_dist
    nop
.mv_idx_ok:
    move r0, r4
.mv_dist:
    ; idx=0 -> dist=4; else dist = idx << 3 (8, 16, 24, 32)
    moves r0, r0
    bne .mv_sh3
    nop
    ibt r6, #4
    bra .mv_have_d
    nop
.mv_sh3:
    add r0 : add r0 : add r0
    move r6, r0              ; r6 = dist (4, 8, 16, 24, 32)

.mv_have_d:
    ; Compute start pixel (x0, y0)
    lms r0, (!V_X_FP)
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    move r3, r0              ; r3 = x0
    lms r0, (!V_Y_FP)
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    move r5, r0              ; r5 = y0

    ; x_fp = to_i16(x_fp + dist * DX_Q6[ang])
    lms r2, (!V_TURTLE_ANG)
    iwt r1, #!OFF_DX_Q6
    from r1 : to r14 : add r2
    getbs                    ; r0 = DX_Q6[ang] (-64..+64)
    lmult                    ; r4 = lo16(DX_Q6 * dist)
    lms r0, (!V_X_FP)
    add r4
    sms (!V_X_FP), r0
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    sms (!V_TMP_A), r0       ; V_TMP_A = x1

    ; y_fp = to_i16(y_fp + dist * DY_Q6[ang])
    iwt r1, #!OFF_DY_Q6
    from r1 : to r14 : add r2
    getbs                    ; r0 = DY_Q6[ang] (-64..+64)
    lmult                    ; r4 = lo16(DY_Q6 * dist)
    lms r0, (!V_Y_FP)
    add r4
    sms (!V_Y_FP), r0
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    sms (!V_TMP_B), r0       ; V_TMP_B = y1

    ; If JMP (op >= 5), return without drawing!
    lms r0, (!V_CUR_OP)
    ibt r1, #5
    cmp r1
    blt .do_line
    nop
    iwt r15, #GsuVmStepLoop
    nop

.do_line:
    ibt r0, #1
    sms (!V_DREW_ANY), r0
    lms r0, (!V_COL_IDX)
    ibt r1, #8
    add r1
    color                    ; set hardware PLOT color = 8 + col_idx

    ; Setup Bresenham: R3 = x (x0), R4 = y (y0)
    move r4, r5              ; r4 = y0

    ; dx = abs(x1 - x0), sx = 1 if x0 < x1 else -1
    lms r0, (!V_TMP_A)
    sub r3                   ; x1 - x0
    beq .sx_neg
    nop
    bpl .sx_pos
    nop
.sx_neg:
    iwt r8, #-1
    not : inc r0
    move r6, r0              ; r6 = dx (>= 0)
    bra .calc_dy
    nop
.sx_pos:
    ibt r8, #1
    move r6, r0              ; r6 = dx (> 0)

.calc_dy:
    ; dy = -abs(y1 - y0), sy = 1 if y0 < y1 else -1
    lms r0, (!V_TMP_B)
    sub r4                   ; y1 - y0
    beq .sy_neg
    nop
    bpl .sy_pos
    nop
.sy_neg:
    iwt r9, #-1
    move r7, r0              ; r7 = dy (<= 0)
    bra .line_go
    nop
.sy_pos:
    ibt r9, #1
    not : inc r0
    move r7, r0              ; r7 = dy (< 0)

.line_go:
    from r6 : to r5 : add r7 ; r5 = err = dx + dy
    iwt r10, #160
    iwt r11, #128
    lms r12, (!V_MIRROR_X)   ; cache mirror_x in R12!

.ln_lp:
    ; Clipped hardware PLOT at (r3, r4) + optional MIRROR_X at (160 - r3, r4)
    from r4 : cmp r11
    bcs .ln_skip
    nop
    from r3 : cmp r10
    bcs .ln_mir
    nop
    move r1, r3
    move r2, r4
    plot
.ln_mir:
    moves r12, r12
    beq .ln_skip
    nop
    from r10 : sub r3        ; r0 = 160 - r3
    cmp r10
    bcs .ln_skip
    nop
    move r1, r0
    move r2, r4
    plot
.ln_skip:
    ; if x == x1 and y == y1: break
    lms r0, (!V_TMP_A)
    cmp r3
    bne .ln_step
    nop
    lms r0, (!V_TMP_B)
    cmp r4
    beq .ln_done
    nop

.ln_step:
    from r5 : to r1 : add r5 ; r1 = e2 = err << 1
    ; if e2 >= dy: err += dy; x += sx
    from r1 : cmp r7
    blt .ln_noy
    nop
    with r5 : add r7
    with r3 : add r8
.ln_noy:
    ; if e2 <= dx (iff dx >= e2): err += dx; y += sy
    from r6 : cmp r1
    blt .ln_lp
    nop
    with r5 : add r6
    with r4 : add r9
    bra .ln_lp
    nop

.ln_done:
    iwt r15, #GsuVmStepLoop
    nop
GsuBlock6End:

; ============================================================================
; BLOCK 7 ($01:8E00): CIRC_6, CIRC_12, CIRC_20 & RING_16 (r=16 + r=15)
; ============================================================================
macro call_cp()
    iwt r11, #?ret
    iwt r15, #.circ_plot
    nop
?ret:
endmacro

org $018E00
GsuBlock7Start:
GsuVmCirc:
    cache
    ibt r0, #1
    sms (!V_DREW_ANY), r0
    lms r0, (!V_COL_IDX)
    ibt r1, #8
    add r1
    color

    ; Dispatch CIRC_6 (24), CIRC_12 (25), CIRC_20 (26), RING_16 (55 -> r=16 then r=15!)
    sub r0
    move r12, r0             ; r12 = 0 (single circle pass)
    lms r0, (!V_CUR_OP)
    ibt r1, #55
    cmp r1
    bne .not_ring
    nop
    ibt r3, #16
    ibt r12, #1              ; r12 = 1 -> second pass with r=15!
    bra .cr_go
    nop
.not_ring:
    ibt r1, #24
    sub r1
    beq .cr6
    dec r0
    beq .cr12
    nop
    ibt r3, #20
    bra .cr_go
    nop
.cr6:
    ibt r3, #6
    bra .cr_go
    nop
.cr12:
    ibt r3, #12

.cr_go:
    ; cx -> r6, cy -> r7, mirror_x -> r8, 128 -> r9, 160 -> r10
    lms r0, (!V_X_FP)
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    move r6, r0
    lms r0, (!V_Y_FP)
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    move r7, r0
    lms r8, (!V_MIRROR_X)
    iwt r9, #128
    iwt r10, #160

.cr_pass:
    ; x = r (r3), y = 0 (r4), err = 1 - r (r5)
    sub r0 : move r4, r0
    ibt r0, #1
    to r5 : sub r3

.c_lp:
    from r3 : cmp r4         ; while x >= y
    bge .c_body
    nop
    iwt r15, #.c_pass_done
    nop
.c_body:
    ; 8 octants: (cx±x, cy±y), (cx±y, cy±x)
    from r6 : to r1 : add r3 : from r7 : to r2 : add r4 : %call_cp()
    from r6 : to r1 : sub r3 : from r7 : to r2 : add r4 : %call_cp()
    from r6 : to r1 : add r3 : from r7 : to r2 : sub r4 : %call_cp()
    from r6 : to r1 : sub r3 : from r7 : to r2 : sub r4 : %call_cp()
    from r6 : to r1 : add r4 : from r7 : to r2 : add r3 : %call_cp()
    from r6 : to r1 : sub r4 : from r7 : to r2 : add r3 : %call_cp()
    from r6 : to r1 : add r4 : from r7 : to r2 : sub r3 : %call_cp()
    from r6 : to r1 : sub r4 : from r7 : to r2 : sub r3 : %call_cp()

    ; y += 1; if err < 0: err += (y<<1)+1 else: x -= 1; err += ((y-x)<<1)+1
    inc r4
    moves r5, r5
    bpl .c_pos
    nop
    from r4 : add r4
    inc r0
    with r5 : add r0
    iwt r15, #.c_lp
    nop
.c_pos:
    dec r3
    from r4 : sub r3
    add r0
    inc r0
    with r5 : add r0
    iwt r15, #.c_lp
    nop

.c_pass_done:
    moves r12, r12
    beq .c_done
    nop
    sub r0 : move r12, r0
    ibt r3, #15
    iwt r15, #.cr_pass
    nop

.c_done:
    iwt r15, #GsuVmStepLoop
    nop

; Local clipped + mirrored pixel plot: inputs r1=x, r2=y; uses r0, r13; returns r11
.circ_plot:
    from r2 : cmp r9
    bcs .cp_ret
    nop
    move r13, r1             ; save original x before PLOT auto-increments r1!
    from r1 : cmp r10
    bcs .cp_mir
    nop
    plot
.cp_mir:
    moves r8, r8
    beq .cp_ret
    nop
    from r10 : sub r13       ; r0 = 160 - orig_x
    cmp r10
    bcs .cp_ret
    nop
    move r1, r0
    plot
.cp_ret:
    jmp r11
    nop
GsuBlock7End:

; ============================================================================
; BLOCK 8 ($01:9000): DISC_4/8/14, RECT_12/20/32, TRI_14/24 + Mirrored Hline
; ============================================================================
macro call_hl()
    iwt r11, #?ret
    iwt r15, #GsuHline
    nop
?ret:
endmacro

org $019000
GsuBlock8Start:
GsuVmFilled:
    cache
    ibt r0, #1
    sms (!V_DREW_ANY), r0
    lms r0, (!V_COL_IDX)
    ibt r1, #8
    add r1
    color

    ; cx -> r6, cy -> r7
    lms r0, (!V_X_FP)
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    move r6, r0
    lms r0, (!V_Y_FP)
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    move r7, r0

    iwt r8, #160             ; pinned constant 160 for GsuHline
    iwt r9, #128             ; pinned constant 128 for GsuHline

    ; Dispatch op in 27..34: 27..29=DISC, 30..32=RECT, 33..34=TRI
    lms r0, (!V_CUR_OP)
    ibt r1, #30
    cmp r1
    blt .do_disc
    nop
    ibt r1, #33
    cmp r1
    bge .go_tri
    nop
    iwt r15, #.do_rect
    nop
.go_tri:
    iwt r15, #.do_tri
    nop

; ---- DISC_4, DISC_8, DISC_14 ----
.do_disc:
    ibt r1, #27
    sub r1
    beq .dr4
    dec r0
    beq .dr8
    nop
    ibt r3, #14
    bra .dr_go
    nop
.dr4:
    ibt r3, #4
    bra .dr_go
    nop
.dr8:
    ibt r3, #8
.dr_go:
    sms (!V_TMP_A), r3
    sub r0 : sms (!V_TMP_B), r0
    ibt r0, #1 : sub r3 : sms (!V_TMP_C), r0

.d_lp:
    lms r5, (!V_TMP_A)       ; r5 = x
    lms r10, (!V_TMP_B)      ; r10 = y
    from r5 : cmp r10        ; while x >= y
    bge .d_body
    nop
    iwt r15, #.fill_done
    nop
.d_body:
    from r6 : to r3 : sub r5 : from r6 : to r4 : add r5
    from r7 : to r2 : add r10 : %call_hl()
    from r6 : to r3 : sub r5 : from r6 : to r4 : add r5
    from r7 : to r2 : sub r10 : %call_hl()
    from r6 : to r3 : sub r10 : from r6 : to r4 : add r10
    from r7 : to r2 : add r5 : %call_hl()
    from r6 : to r3 : sub r10 : from r6 : to r4 : add r10
    from r7 : to r2 : sub r5 : %call_hl()

    inc r10
    sms (!V_TMP_B), r10
    lms r0, (!V_TMP_C)
    moves r0, r0
    bpl .d_pos
    nop
    from r10 : add r10 : inc r0
    lms r1, (!V_TMP_C) : add r1
    sms (!V_TMP_C), r0
    iwt r15, #.d_lp
    nop
.d_pos:
    dec r5
    sms (!V_TMP_A), r5
    from r10 : sub r5 : add r0 : inc r0
    lms r1, (!V_TMP_C) : add r1
    sms (!V_TMP_C), r0
    iwt r15, #.d_lp
    nop

; ---- RECT_12 (12x12), RECT_20 (20x20), RECT_32 (32x24) ----
.do_rect:
    ibt r1, #30
    sub r1
    beq .r12
    dec r0
    beq .r20
    nop
    ibt r5, #32 : ibt r10, #24
    bra .r_go
    nop
.r12:
    ibt r5, #12 : ibt r10, #12
    bra .r_go
    nop
.r20:
    ibt r5, #20 : ibt r10, #20
.r_go:
    from r5 : asr
    move r1, r0
    from r6 : sub r1
    sms (!V_TMP_A), r0       ; x0
    add r5 : dec r0
    sms (!V_TMP_B), r0       ; x1
    from r10 : asr
    move r1, r0
    from r7 : to r2 : sub r1 ; r2 = y0
    sms (!V_TMP_C), r10      ; rows left
.r_lp:
    lms r3, (!V_TMP_A)
    lms r4, (!V_TMP_B)
    %call_hl()
    inc r2
    lms r0, (!V_TMP_C)
    dec r0
    sms (!V_TMP_C), r0
    bne .r_lp
    nop
    bra .fill_done
    nop

; ---- TRI_14 (h=8), TRI_24 (h=13) ----
.do_tri:
    ibt r1, #33
    cmp r1
    beq .t14
    nop
    ibt r10, #13             ; h = 13 (y0 = cy - 6)
    bra .t_go
    nop
.t14:
    ibt r10, #8              ; h = 8  (y0 = cy - 4)
.t_go:
    from r10 : asr
    move r1, r0
    from r7 : to r2 : sub r1 ; r2 = y0
    sub r0 : move r5, r0     ; r5 = row (0..h-1)
.t_lp:
    from r6 : to r3 : sub r5 ; cx - row
    from r6 : to r4 : add r5 ; cx + row
    %call_hl()
    inc r2
    inc r5
    from r5 : cmp r10
    bne .t_lp
    nop

.fill_done:
    iwt r15, #GsuVmStepLoop
    nop

; ---- GsuHline: clipped + mirrored horizontal span r3=x0..r4=x1 at r2=y ----
; Preserves r2, r5, r6, r7, r8 (=160), r9 (=128), r10! Returns via r11.
GsuHline:
    from r2 : cmp r9         ; (uint16)y >= 128?
    bcs .hl_ret
    nop
    from r4 : cmp r3         ; x1 < x0?
    blt .hl_ret
    nop
    lms r0, (!V_MIRROR_X)
    sms (!V_TMP_E), r0
    moves r0, r0
    beq .hl_raw
    nop
    sms (!V_HL_X0), r3
    sms (!V_HL_X1), r4
.hl_raw:
    moves r4, r4             ; x1 < 0?
    bmi .hl_after
    nop
    from r3 : cmp r8         ; x0 >= 160 (signed)?
    bge .hl_after
    nop
    moves r3, r3
    bpl .hl_xa_ok
    nop
    sub r0 : move r3, r0
.hl_xa_ok:
    iwt r0, #159
    cmp r4
    bge .hl_xb_ok
    nop
    move r4, r0
.hl_xb_ok:
    move r1, r3
    from r4 : sub r3
    inc r0
    move r12, r0
    move r13, r15
.hl_lp:
    loop
    plot
.hl_after:
    lms r0, (!V_TMP_E)
    moves r0, r0
    beq .hl_ret
    nop
    sub r0
    sms (!V_TMP_E), r0
    lms r1, (!V_HL_X1)
    from r8 : to r3 : sub r1 ; mirrored x0 = 160 - x1
    lms r1, (!V_HL_X0)
    from r8 : to r4 : sub r1 ; mirrored x1 = 160 - x0
    bra .hl_raw
    nop
.hl_ret:
    jmp r11
    nop
GsuBlock8End:

; ============================================================================
; BLOCK 9 ($01:9200): TR/TL, HOME, PUSH, POP, REP_4..12, END_REP
; ============================================================================
org $019200
GsuBlock9Start:
GsuVmCtrl:
    cache
    lms r4, (!V_CUR_OP)
    ibt r1, #21
    from r4 : cmp r1
    blt .do_turn             ; 9..20: TR, TL
    nop
    beq .do_home             ; 21: HOME
    nop
    ibt r1, #22
    from r4 : cmp r1
    bne .chk_pop
    nop
    iwt r15, #.do_push       ; 22: PUSH
    nop
.chk_pop:
    ibt r1, #23
    from r4 : cmp r1
    bne .chk_rep
    nop
    iwt r15, #.do_pop        ; 23: POP
    nop
.chk_rep:
    ibt r1, #39
    from r4 : cmp r1
    blt .go_rep              ; 35..38: REP_4..12
    nop
    iwt r15, #.do_end_rep    ; 39: END_REP
    nop
.go_rep:
    iwt r15, #.do_rep
    nop

.do_turn:
    ibt r1, #15
    from r4 : cmp r1
    blt .is_tr
    nop
    from r4 : sub r1
    move r5, r0
    ibt r2, #1
    bra .calc_d
    nop
.is_tr:
    ibt r1, #9
    from r4 : sub r1
    move r5, r0
    sub r0 : move r2, r0
.calc_d:
    ibt r1, #4
    from r5 : cmp r1
    blt .d_lin
    nop
    beq .d_six
    nop
    ibt r3, #8
    bra .apply_ang
    nop
.d_six:
    ibt r3, #6
    bra .apply_ang
    nop
.d_lin:
    move r3, r5
    inc r3
.apply_ang:
    lms r0, (!V_TURTLE_ANG)
    moves r2, r2
    bne .ang_left
    nop
    add r3
    ibt r1, #24
    cmp r1
    blt .ang_st
    nop
    sub r1
    bra .ang_st
    nop
.ang_left:
    sub r3
    bpl .ang_st
    nop
    ibt r1, #24
    add r1
.ang_st:
    sms (!V_TURTLE_ANG), r0
    iwt r15, #GsuVmStepLoop
    nop

.do_home:
    iwt r0, #5120
    sms (!V_X_FP), r0
    iwt r0, #4096
    sms (!V_Y_FP), r0
    sub r0
    sms (!V_TURTLE_ANG), r0
    iwt r15, #GsuVmStepLoop
    nop

.do_push:
    lms r1, (!V_SP)
    ibt r2, #4
    from r1 : cmp r2
    blt .push_ok
    nop
    iwt r15, #GsuVmStepLoop
    nop
.push_ok:
    from r1 : add r1 : add r0 : add r0
    iwt r2, #!VM_STACK
    add r2
    move r3, r0
    lms r0, (!V_X_FP) : stw (r3) : inc r3 : inc r3
    lms r0, (!V_Y_FP) : stw (r3) : inc r3 : inc r3
    lms r0, (!V_TURTLE_ANG) : stw (r3) : inc r3 : inc r3
    lms r0, (!V_COL_IDX) : stw (r3)
    inc r1
    sms (!V_SP), r1
    iwt r15, #GsuVmStepLoop
    nop

.do_pop:
    lms r1, (!V_SP)
    moves r1, r1
    bne .pop_ok
    nop
    iwt r15, #GsuVmStepLoop
    nop
.pop_ok:
    dec r1
    sms (!V_SP), r1
    from r1 : add r1 : add r0 : add r0
    iwt r2, #!VM_STACK
    add r2
    move r3, r0
    ldw (r3) : sms (!V_X_FP), r0 : inc r3 : inc r3
    ldw (r3) : sms (!V_Y_FP), r0 : inc r3 : inc r3
    ldw (r3) : sms (!V_TURTLE_ANG), r0 : inc r3 : inc r3
    ldw (r3) : sms (!V_COL_IDX), r0
    iwt r15, #GsuVmStepLoop
    nop

.do_rep:
    lms r0, (!V_LOOP_ACT)
    moves r0, r0
    bne .ctrl_ret
    nop
    ibt r0, #1
    sms (!V_LOOP_ACT), r0
    lms r0, (!V_VM_PC)
    sms (!V_LOOP_PC), r0
    ibt r1, #35
    from r4 : sub r1
    beq .rep4
    dec r0
    beq .rep6
    dec r0
    beq .rep8
    nop
    ibt r0, #12
    bra .rep_st
    nop
.rep4:
    ibt r0, #4
    bra .rep_st
    nop
.rep6:
    ibt r0, #6
    bra .rep_st
    nop
.rep8:
    ibt r0, #8
.rep_st:
    sms (!V_LOOP_REM), r0
    iwt r15, #GsuVmStepLoop
    nop

.do_end_rep:
    lms r0, (!V_LOOP_ACT)
    moves r0, r0
    beq .ctrl_ret
    nop
    lms r0, (!V_LOOP_REM)
    dec r0
    sms (!V_LOOP_REM), r0
    beq .rep_fin
    nop
    lms r0, (!V_LOOP_PC)
    sms (!V_VM_PC), r0
    iwt r15, #GsuVmStepLoop
    nop
.rep_fin:
    sub r0
    sms (!V_LOOP_ACT), r0
.ctrl_ret:
    iwt r15, #GsuVmStepLoop
    nop
GsuBlock9End:

; ============================================================================
; BLOCK 10 ($01:9400): New TRTL v3 Opcodes: DIAM_8, DIAM_14, STAR_8, INV_TRI_14
; ============================================================================
macro call_ng_hl()
    iwt r11, #?ret
    iwt r15, #.ng_hline
    nop
?ret:
endmacro

macro call_ng_pt()
    iwt r11, #?ret
    iwt r15, #.ng_plot
    nop
?ret:
endmacro

org $019400
GsuBlock10Start:
GsuVmNewGeo:
    cache
    ibt r0, #1
    sms (!V_DREW_ANY), r0
    lms r0, (!V_COL_IDX)
    ibt r1, #8
    add r1
    color

    ; cx -> r6, cy -> r7, 160 -> r8, 128 -> r9
    lms r0, (!V_X_FP)
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    move r6, r0
    lms r0, (!V_Y_FP)
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    move r7, r0
    iwt r8, #160
    iwt r9, #128

    ; Dispatch: 50=DIAM_8 (r=4), 51=DIAM_14 (r=7), 52=STAR_8, 53=INV_TRI_14
    lms r0, (!V_CUR_OP)
    ibt r1, #50
    sub r1
    beq .do_d8
    dec r0
    beq .do_d14
    dec r0
    beq .go_star8
    nop
    iwt r15, #.do_inv_tri
    nop
.go_star8:
    iwt r15, #.do_star8
    nop

; ---- DIAM_8 (r=4) & DIAM_14 (r=7): zero-mult horizontal spans ----
.do_d8:
    ibt r10, #4
    bra .diam_go
    nop
.do_d14:
    ibt r10, #7
.diam_go:
    ; Top + middle: y = cy - r .. cy, span = 0 .. r
    from r7 : to r2 : sub r10
    sub r0 : move r5, r0
.dm_up:
    from r6 : to r3 : sub r5
    from r6 : to r4 : add r5
    %call_ng_hl()
    inc r2
    inc r5
    from r10 : cmp r5        ; continue while r5 <= r10 (i.e. r10 >= r5)
    bge .dm_up
    nop
    ; Bottom: y = cy + 1 .. cy + r, span = r - 1 .. 0
    move r5, r10
    dec r5
.dm_dn:
    from r6 : to r3 : sub r5
    from r6 : to r4 : add r5
    %call_ng_hl()
    inc r2
    dec r5
    bpl .dm_dn
    nop
    iwt r15, #GsuVmStepLoop
    nop

; ---- INV_TRI_14 (h=8, y0=cy-4, span = 7..0) ----
.do_inv_tri:
    ibt r1, #4
    from r7 : to r2 : sub r1 ; y = cy - 4
    ibt r5, #7               ; span = 7 down to 0
.it_lp:
    from r6 : to r3 : sub r5
    from r6 : to r4 : add r5
    %call_ng_hl()
    inc r2
    dec r5
    bpl .it_lp
    nop
    iwt r15, #GsuVmStepLoop
    nop

; ---- STAR_8: hline(cx-4..cx+4, cy) + vert d=1..4 + diag d=1..2 ----
.do_star8:
    ibt r5, #4
    from r6 : to r3 : sub r5
    from r6 : to r4 : add r5
    move r2, r7
    %call_ng_hl()

    ; Vertical rays d = 1..4: (cx, cy-d), (cx, cy+d)
    ibt r5, #1
    ibt r10, #5
.st_v:
    move r1, r6 : from r7 : to r2 : sub r5 : %call_ng_pt()
    move r1, r6 : from r7 : to r2 : add r5 : %call_ng_pt()
    inc r5
    from r5 : cmp r10
    bne .st_v
    nop

    ; Diagonal rays d = 1..2: (cx±d, cy±d)
    ibt r5, #1
    ibt r10, #3
.st_d:
    from r6 : to r1 : sub r5 : from r7 : to r2 : sub r5 : %call_ng_pt()
    from r6 : to r1 : add r5 : from r7 : to r2 : sub r5 : %call_ng_pt()
    from r6 : to r1 : sub r5 : from r7 : to r2 : add r5 : %call_ng_pt()
    from r6 : to r1 : add r5 : from r7 : to r2 : add r5 : %call_ng_pt()
    inc r5
    from r5 : cmp r10
    bne .st_d
    nop
    iwt r15, #GsuVmStepLoop
    nop

; Local clipped + mirrored pixel plot (r1=x, r2=y; r8=160, r9=128; returns r11)
.ng_plot:
    from r2 : cmp r9
    bcs .np_ret
    nop
    move r13, r1
    from r1 : cmp r8
    bcs .np_mir
    nop
    plot
.np_mir:
    lms r0, (!V_MIRROR_X)
    moves r0, r0
    beq .np_ret
    nop
    from r8 : sub r13
    cmp r8
    bcs .np_ret
    nop
    move r1, r0
    plot
.np_ret:
    jmp r11
    nop

; Local clipped + mirrored horizontal span (r3=x0, r4=x1, r2=y; r8=160, r9=128; returns r11)
.ng_hline:
    from r2 : cmp r9
    bcs .nh_ret
    nop
    from r4 : cmp r3
    blt .nh_ret
    nop
    lms r0, (!V_MIRROR_X)
    sms (!V_TMP_E), r0
    moves r0, r0
    beq .nh_raw
    nop
    sms (!V_HL_X0), r3
    sms (!V_HL_X1), r4
.nh_raw:
    moves r4, r4
    bmi .nh_after
    nop
    from r3 : cmp r8
    bge .nh_after
    nop
    moves r3, r3
    bpl .nh_xa
    nop
    sub r0 : move r3, r0
.nh_xa:
    iwt r0, #159
    cmp r4
    bge .nh_xb
    nop
    move r4, r0
.nh_xb:
    move r1, r3
    from r4 : sub r3
    inc r0
    move r12, r0
    move r13, r15
.nh_lp:
    loop
    plot
.nh_after:
    lms r0, (!V_TMP_E)
    moves r0, r0
    beq .nh_ret
    nop
    sub r0
    sms (!V_TMP_E), r0
    lms r1, (!V_HL_X1)
    from r8 : to r3 : sub r1
    lms r1, (!V_HL_X0)
    from r8 : to r4 : sub r1
    bra .nh_raw
    nop
.nh_ret:
    jmp r11
    nop
GsuBlock10End:
