; ============================================================================
; WRONG DECADE — SuperFX GSU-2 Chiptune MinGRU Engine (CHIP v1, ml/SPEC.md v1.0)
; ============================================================================
; Implements 1-token-per-launch bit-exact 2-layer D=64 D_ff=32 1.58-bit Ternary
; MinGRU + ReLU FFN directly in Bank $01 ($01:A000..$01:A9FF, every block <= 512 B!):
;   Block 16 ($01:A000): GsuMlEntry        — M_CMD=0 (INIT), 1 (STEP_PREFIX), 2 (STEP_SAMPLE)
;   Block 17 ($01:A200): GsuMlForwardLayers— EMB + 2 x (W_z, W_h, MinGRU+res, W_up, W_dn)
;   Block 18 ($01:A400): GsuMlTernaryMatVec— K=64 or K=32 uniform 1.58-bit ternary MatVec
;   Block 19 ($01:A600): GsuMlCombine      — In-place MinGRU h[l] update + direct x += h[l]!
;   Block 20 ($01:A800): GsuMlSampleTop8   — Division-free Top-8 Galois-LFSR Sampler
; ============================================================================

macro ml_call(target)
    iwt r11, #?ret
    iwt r15, #<target>
    nop
?ret:
endmacro

; ============================================================================
; BLOCK 16 ($01:A000): GsuMlEntry — Dispatch M_CMD (0=INIT, 1=PREFIX, 2=SAMPLE)
; ============================================================================
org $01A000
arch superfx

GsuMlEntry:
    cache
    ibt r0, #!ML_BANK
    romb                     ; ROMBR = $42 (chiptune_weights.bin @ $42:0000!)

    ; Clear M_DONE ($F690) = 0
    iwt r1, #!M_DONE : sub r0 : stw (r1)

    ; Read M_CMD ($F680): 0=INIT, 1=STEP_PREFIX, 2=STEP_SAMPLE
    iwt r1, #!M_CMD : ldw (r1)
    moves r0, r0 : beq .do_init : nop
    dec r0 : beq .do_prefix : nop
    bra .do_sample : nop

.do_init:
    ; 1. Zero h[0][0..63] & h[1][0..63] (128 B = 64 words at !LLM_H0 = $F600)
    iwt r1, #!LLM_H0
    sub r0
    ibt r12, #64
    move r13, r15
.clr_h:
    stw (r1) : inc r1 : loop : inc r1

    ; 2. rng = (M_SEED ^ 0x9E37) & 0xFFFF; if 0 -> 0xACE1
    iwt r1, #!M_SEED : ldw (r1)
    iwt r2, #$9E37 : xor r2
    bne .rng_ok : nop
    iwt r0, #$ACE1
.rng_ok:
    iwt r1, #!M_RNG : stw (r1)

    ; 3. Zero M_STEP_CNT = 0, set M_DONE = 1, STOP!
    sub r0 : iwt r1, #!M_STEP_CNT : stw (r1)
    ibt r0, #1 : iwt r1, #!M_DONE : stw (r1)
    stop : nop

.do_prefix:
    ; Load M_TOK ($F686) -> MS_CUR_TOK, run 2 MinGRU+FFN layers, inc M_STEP_CNT, STOP!
    iwt r1, #!M_TOK : ldw (r1) : sms (!MS_CUR_TOK), r0
    %ml_call(GsuMlForwardLayers)
    iwt r1, #!M_STEP_CNT : ldw (r1) : inc r0 : stw (r1)
    ibt r0, #1 : iwt r1, #!M_DONE : stw (r1)
    stop : nop

.do_sample:
    ; 1. Forward 2 MinGRU+FFN layers on M_TOK
    iwt r1, #!M_TOK : ldw (r1) : sms (!MS_CUR_TOK), r0
    %ml_call(GsuMlForwardLayers)

    ; 2. Compute MS_EXP_BASE = $0300 + ((M_TEMP & 3) << 8)
    iwt r1, #!M_TEMP : ldw (r1) : and #3 : swap
    iwt r2, #!ML_OFF_EXP0 : add r2 : sms (!MS_EXP_BASE), r0

    ; 3. Load [M_LO, M_HI] -> MS_LO, MS_HI, MS_M_ROWS, MS_KLIM
    iwt r1, #!M_LO : to r2 : ldw (r1) : sms (!MS_LO), r2
    iwt r1, #!M_HI : to r3 : ldw (r1) : sms (!MS_HI), r3
    from r3 : sub r2 : inc r0 : sms (!MS_M_ROWS), r0
    ibt r1, #8 : cmp r1 : blt .kl_ok : nop : move r0, r1
.kl_ok:
    sms (!MS_KLIM), r0

    ; 4. Slot-sliced LM_HEAD on rows [lo..hi], K=64 (MS_K_BYTES=16)
    ibt r0, #16 : sms (!MS_K_BYTES), r0
    from r2 : add r2 : add r0 : add r0 : add r0 ; lo * 16
    iwt r1, #!ML_OFF_LM_W : add r1 : sms (!MS_WPTR), r0
    iwt r1, #!ML_OFF_LM_B : from r2 : add r1 : sms (!MS_BPTR), r0
    iwt r0, #!ML_OFF_LM_M : sms (!MS_MPTR), r0
    iwt r0, #!LLM_X : sms (!MS_INPTR), r0
    iwt r1, #!LLM_LOGITS : from r2 : add r1 : sms (!MS_OUTPTR), r0
    sub r0 : sms (!MS_MODE), r0
    %ml_call(GsuMlTernaryMatVec)

    ; 5. Sample Top-8 over [lo..hi] -> writes M_OUT_TOK & M_TOK, inc M_STEP_CNT, M_DONE=1, STOP!
    %ml_call(GsuMlSampleTop8)
    iwt r1, #!M_STEP_CNT : ldw (r1) : inc r0 : stw (r1)
    ibt r0, #1 : iwt r1, #!M_DONE : stw (r1)
    stop : nop

GsuMlBlock16End:
assert pc() <= $01A200, "GSU MinGRU Block 16 exceeded 512 bytes!"

; ============================================================================
; BLOCK 17 ($01:A200): GsuMlForwardLayers — EMB + 2 x (MinGRU + ReLU FFN 64->32->64)
; Exact ml/SPEC.md §2.2 & §6.1 offsets!
; ============================================================================
org $01A200

GsuMlForwardLayers:
    cache
    sms (!MS_RET2), r11

    ; 1. Embedding lookup: x[0..63] = EMB[tok][0..63] (stride 64 = << 6)
    lms r0, (!MS_CUR_TOK)
    add r0 : add r0 : add r0 : add r0 : add r0 : add r0
    iwt r1, #!ML_OFF_EMB : to r14 : add r1
    iwt r2, #!LLM_X
    ibt r12, #64
    move r13, r15
.emb_lp:
    getb : inc r14 : stb (r2) : loop : inc r2

    ; 2. Layer loop: l = 0..1 (stride = 3,304 B = $0CE8)
    sub r0 : sms (!MS_LAYER), r0
    iwt r0, #!ML_OFF_LAYERS : sms (!MS_LBASE), r0
    iwt r0, #!LLM_H0 : sms (!MS_HL_PTR), r0

.layer_lp:
    ; 2a. z_pre = W_z(x) [64 x 64, K_BYTES=16, +0, bias +1024, mult +1088] -> LLM_TMP
    ibt r0, #64 : sms (!MS_M_ROWS), r0
    ibt r0, #16 : sms (!MS_K_BYTES), r0
    lms r0, (!MS_LBASE) : sms (!MS_WPTR), r0
    iwt r1, #1024 : add r1 : sms (!MS_BPTR), r0
    ibt r1, #64   : add r1 : sms (!MS_MPTR), r0
    iwt r0, #!LLM_X   : sms (!MS_INPTR), r0
    iwt r0, #!LLM_TMP : sms (!MS_OUTPTR), r0
    sub r0 : sms (!MS_MODE), r0
    %ml_call(GsuMlTernaryMatVec)

    ; 2b. h_pre = W_h(x) [64 x 64, K_BYTES=16, +1090, bias +2114, mult +2178] -> LLM_ZTMP
    lms r0, (!MS_LBASE)
    iwt r1, #1090 : add r1 : sms (!MS_WPTR), r0
    iwt r1, #1024 : add r1 : sms (!MS_BPTR), r0
    ibt r1, #64   : add r1 : sms (!MS_MPTR), r0
    iwt r0, #!LLM_ZTMP : sms (!MS_OUTPTR), r0
    %ml_call(GsuMlTernaryMatVec)

    ; 2c. MinGRU in-place update on h[l][0..63] AND direct residual x[i] = clamp(x[i] + h[l][i])!
    %ml_call(GsuMlCombine)

    ; 2d. tmp = ReLU(W_up(x)) [32 x 64, K_BYTES=16, +2180, bias +2692, mult +2724] -> LLM_TMP
    ibt r0, #32 : sms (!MS_M_ROWS), r0
    ibt r0, #16 : sms (!MS_K_BYTES), r0
    lms r0, (!MS_LBASE)
    iwt r1, #2180 : add r1 : sms (!MS_WPTR), r0
    iwt r1, #512  : add r1 : sms (!MS_BPTR), r0
    ibt r1, #32   : add r1 : sms (!MS_MPTR), r0
    iwt r0, #!LLM_X   : sms (!MS_INPTR), r0
    iwt r0, #!LLM_TMP : sms (!MS_OUTPTR), r0
    ibt r0, #2 : sms (!MS_MODE), r0
    %ml_call(GsuMlTernaryMatVec)

    ; 2e. x += W_dn(tmp) [64 x 32, K_BYTES=8, +2726, bias +3238, mult +3302] -> LLM_X (mode=1 res_add!)
    ibt r0, #64 : sms (!MS_M_ROWS), r0
    ibt r0, #8  : sms (!MS_K_BYTES), r0
    lms r0, (!MS_LBASE)
    iwt r1, #2726 : add r1 : sms (!MS_WPTR), r0
    iwt r1, #512  : add r1 : sms (!MS_BPTR), r0
    ibt r1, #64   : add r1 : sms (!MS_MPTR), r0
    iwt r0, #!LLM_TMP : sms (!MS_INPTR), r0
    iwt r0, #!LLM_X   : sms (!MS_OUTPTR), r0
    ibt r0, #1 : sms (!MS_MODE), r0
    %ml_call(GsuMlTernaryMatVec)

    ; Advance layer (0 -> 1)
    lms r0, (!MS_LBASE) : iwt r1, #3304 : add r1 : sms (!MS_LBASE), r0
    lms r0, (!MS_HL_PTR) : ibt r1, #64 : add r1 : sms (!MS_HL_PTR), r0
    lms r0, (!MS_LAYER) : inc r0 : sms (!MS_LAYER), r0
    ibt r1, #2 : cmp r1 : beq .fwd_done : nop
    iwt r15, #.layer_lp : nop

.fwd_done:
    lms r15, (!MS_RET2) : nop

GsuMlBlock17End:
assert pc() <= $01A400, "GSU MinGRU Block 17 exceeded 512 bytes!"

; ============================================================================
; BLOCK 18 ($01:A400): GsuMlTernaryMatVec — K=64 or K=32 Uniform 1.58-Bit Ternary Kernel
; ============================================================================
macro ml_trit_fast()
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

org $01A400

GsuMlTernaryMatVec:
    cache
    sms (!MS_RET), r11

    lms r0, (!MS_M_ROWS) : sms (!MS_ROW_LEFT), r0
    lms r14, (!MS_MPTR) : getb : inc r14 : getbh : move r6, r0

    lms r3, (!MS_OUTPTR)
    lms r8, (!MS_BPTR)
    lms r9, (!MS_WPTR)
    lms r10, (!MS_INPTR)

.row_lp:
    move r14, r9
    move r7, r10
    with r4 : sub r4
    lms r12, (!MS_K_BYTES)   ; 16 for K=64, 8 for K=32!
    move r13, r15
.byte_lp:
    getb : inc r14
    %ml_trit_fast()
    %ml_trit_fast()
    %ml_trit_fast()
    %ml_trit_fast()
    loop : nop

    move r9, r14
    move r14, r8 : to r1 : getbs : inc r14 : move r8, r14

    from r4 : fmult : rol : add r1
    iwt r1, #127 : cmp r1 : blt .c1_lo : nop : move r0, r1
.c1_lo:
    iwt r1, #-127 : cmp r1 : bge .c1_ok : nop : move r0, r1
.c1_ok:

    lms r5, (!MS_MODE)
    moves r5, r5 : beq .store_out
    dec r5 : beq .do_res : nop
    ; mode == 2: ReLU
    moves r0, r0 : bpl .store_out : nop
    sub r0 : bra .store_out : nop

.do_res:
    to r1 : ldb (r3) : with r1 : sex : add r1
    iwt r1, #127 : cmp r1 : blt .c2_lo : nop : move r0, r1
.c2_lo:
    iwt r1, #-127 : cmp r1 : bge .store_out : nop : move r0, r1

.store_out:
    stb (r3) : inc r3
    lms r0, (!MS_ROW_LEFT) : dec r0 : sms (!MS_ROW_LEFT), r0
    beq .mv_done : nop
    iwt r15, #.row_lp : nop

.mv_done:
    lms r15, (!MS_RET) : nop

GsuMlBlock18End:
assert pc() <= $01A600, "GSU MinGRU Block 18 exceeded 512 bytes!"

; ============================================================================
; BLOCK 19 ($01:A600): GsuMlCombine — In-Place MinGRU h[l] + Direct Residual x += h[l]!
; Exact ml/SPEC.md §2.2:
;   h[l][i] = clamp_i8((((255-z)*(h[l][i]+128) + z*(ht+128) + 128) >> 8) - 128)
;   x[i]    = clamp_i8(x[i] + h[l][i])
; ============================================================================
org $01A600

GsuMlCombine:
    cache
    sms (!MS_RET), r11

    iwt r7, #!LLM_TMP
    iwt r8, #!LLM_ZTMP
    lms r9, (!MS_HL_PTR)
    iwt r5, #!LLM_X
    iwt r10, #128
    iwt r11, #255
    ibt r12, #64
    move r13, r15

.mg_lp:
    ldb (r7) : sex : add r10
    iwt r1, #!ML_OFF_SIG : to r14 : add r1 : to r2 : getb ; R2 = z_u8

    ldb (r8) : sex : add r10
    iwt r1, #!ML_OFF_TANH : to r14 : add r1 : to r3 : getbs ; R3 = ht_i8

    ldb (r9) : sex : to r6 : add r10
    from r11 : sub r2 : umult r6 : move r4, r0

    from r3 : to r6 : add r10
    from r2 : umult r6 : add r4 : add r10 : hib : sub r10
    iwt r1, #-127 : cmp r1 : bge .mg_h_ok : nop : move r0, r1
.mg_h_ok:
    stb (r9)                 ; h[l][i] updated!
    move r4, r0              ; R4 = new h[l][i]

    ; Direct residual: x[i] = clamp_i8(x[i] + h[l][i])
    ldb (r5) : sex : add r4
    iwt r1, #127 : cmp r1 : blt .mg_x_lo : nop : move r0, r1
.mg_x_lo:
    iwt r1, #-127 : cmp r1 : bge .mg_x_ok : nop : move r0, r1
.mg_x_ok:
    stb (r5) : inc r5

    inc r7 : inc r8 : inc r9
    loop : nop

    lms r15, (!MS_RET) : nop

GsuMlBlock19End:
assert pc() <= $01A800, "GSU MinGRU Block 19 exceeded 512 bytes!"

; ============================================================================
; BLOCK 20 ($01:A800): GsuMlSampleTop8 — Division-Free Top-8 Galois-LFSR Sampler
; Exact ml/SPEC.md §2.3! Writes M_OUT_TOK ($F68E) & M_TOK ($F686)!
; ============================================================================
org $01A800

GsuMlSampleTop8:
    cache
    sms (!MS_RET), r11

    ; 1. Init TOP_IDX[0..7] = -1, TOP_VAL[0..7] = -129
    iwt r1, #!TOP_IDX : iwt r2, #!TOP_VAL
    iwt r3, #-1 : iwt r4, #-129
    ibt r12, #8 : move r13, r15
.init_top:
    from r3 : stw (r1) : from r4 : stw (r2)
    inc r1 : inc r1 : inc r2 : loop : inc r2

    ; 2. Insert v = MS_LO..MS_HI into descending Top-8 (strict >, lower v wins ties)
    lms r0, (!MS_LO) : sms (!MS_V_IDX), r0
    lms r9, (!MS_KLIM)

.v_lp:
    lms r5, (!MS_V_IDX)
    iwt r1, #!LLM_LOGITS : from r1 : add r5
    ldb (r0) : sex : move r4, r0
    sub r0 : move r6, r0
.p_lp:
    from r6 : add r6 : iwt r1, #!TOP_VAL : add r1 : ldw (r0)
    cmp r4 : blt .do_ins : nop
    inc r6 : from r6 : cmp r9 : bne .p_lp : nop
    bra .next_v : nop

.do_ins:
    move r7, r9 : dec r7
.sh_lp:
    from r7 : cmp r6 : beq .put_p : nop
    from r7 : add r7 : move r8, r0
    iwt r1, #!TOP_IDX : add r1 : move r2, r0 : dec r0 : dec r0 : ldw (r0) : stw (r2)
    iwt r1, #!TOP_VAL : from r8 : add r1 : move r2, r0 : dec r0 : dec r0 : ldw (r0) : stw (r2)
    dec r7 : bra .sh_lp : nop

.put_p:
    from r6 : add r6 : move r8, r0
    iwt r1, #!TOP_IDX : add r1 : from r5 : stw (r0)
    iwt r1, #!TOP_VAL : from r8 : add r1 : from r4 : stw (r0)

.next_v:
    lms r0, (!MS_V_IDX) : lms r1, (!MS_HI) : cmp r1 : beq .do_weights : nop
    inc r0 : sms (!MS_V_IDX), r0 : iwt r15, #.v_lp : nop

.do_weights:
    iwt r1, #!TOP_VAL : ldw (r1) : move r4, r0 ; max_l
    iwt r2, #!TOP_W : sub r0 : move r5, r0     ; sum_w
    lms r3, (!MS_EXP_BASE) : iwt r9, #255 : lms r12, (!MS_KLIM)
    move r13, r15
.w_lp:
    ldw (r1) : move r6, r0 : from r4 : sub r6
    cmp r9 : blt .d_ok : nop : move r0, r9
.d_ok:
    to r14 : add r3 : getb : stw (r2) : with r5 : add r0
    inc r1 : inc r1 : inc r2 : loop : inc r2

    ; 4. Advance 16-bit Galois LFSR ($F684): poly $B400
    iwt r1, #!M_RNG : ldw (r1)
    lsr : bcc .lfsr_ok : nop
    iwt r2, #$B400 : xor r2
.lfsr_ok:
    stw (r1)

    ; 5. thresh = ((rng & 0xFF) * sum_w) >> 8   (sum_w is 16-bit 0..2040!)
    ; Exact identity: (r_lo * (256*s_hi + s_lo)) >> 8 = ((r_lo * s_lo) >> 8) + r_lo * s_hi
    lob : move r6, r0
    from r5 : lob : umult r6 : hib : move r4, r0
    from r5 : hib : umult r6 : with r4 : add r0

    ; 6. Pick first i in 0..k_lim-1 where acc + w[i] > thresh
    sub r0 : move r5, r0
    iwt r1, #!TOP_W : iwt r2, #!TOP_IDX : lms r12, (!MS_KLIM)
.pick_lp:
    ldw (r1) : with r5 : add r0
    from r4 : cmp r5 : blt .picked : nop
    inc r1 : inc r1 : inc r2 : inc r2
    dec r12 : bne .pick_lp : nop
    dec r2 : dec r2
.picked:
    ldw (r2) : move r4, r0

    ; 7. Store M_OUT_TOK ($F68E) = chosen, M_TOK ($F686) = chosen!
    iwt r1, #!M_OUT_TOK : from r4 : stw (r1)
    iwt r1, #!M_TOK     : from r4 : stw (r1)

    lms r15, (!MS_RET) : nop

GsuMlBlock20End:
assert pc() <= $01AA00, "GSU MinGRU Block 20 exceeded 512 bytes!"
