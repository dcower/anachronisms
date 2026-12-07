; ============================================================================
; SNES SuperFX (GSU-2 @ 21.47 MHz) 1.58-Bit MinGRU Infinite Music Engine (SMUS v1)
; ============================================================================
; Implements snes-ai-music/ml/SPEC.md on genuine 1993 SuperFX GSU-2 hardware
; in ONE single linear ROM bank (ROMB = $41, 20,198 B = 0x4EE6) and 64 KB SRAM:
;
;   M_CMD = 0: INIT_SESSION (zero persistent h[2][64], init Galois LFSR from M_SEED)
;   M_CMD = 1: GEN_BAR (style prefix + 24 slot-sliced autoregressive tokens +
;              LEAD_7 tail state commit -> writes M_BAR_OUT[24] in ~0.92 s!)
;
; Every code block is strictly <= 512 B (100% SuperFX I-cache resident!).
; ============================================================================

; ---- Cart SRAM Mailbox ($70:0000..$70:003F, RAMBR = $00) ----
!M_CMD        = $0000    ; uint16: 0 = INIT_SESSION, 1 = GEN_BAR
!M_STYLE      = $0002    ; uint16: 0..7 style_id
!M_PHRASE     = $0004    ; uint16: 0..3 phrase_pos (bar_index & 3)
!M_TEMP       = $0006    ; uint16: 0..3 temperature index (PURE/BAL/CRE/WLD)
!M_SEED       = $0008    ; uint16: initial session seed
!M_RNG        = $000A    ; uint16: persistent 16-bit Galois LFSR state
!M_BAR_CNT    = $000C    ; uint16: total bars generated in session
!M_DONE       = $000E    ; uint16: set to 1 on completion
!M_BAR_OUT    = $0020    ; 24 B ($0020..$0037): generated bar tokens [0..23]

; ---- Engine A Internal Scratch ($0040..$007F) ----
!V_RET        = $0040    ; leaf subroutine return PC (MatVec / MinGru / Sample)
!V_RET2       = $0042    ; mid-level return PC (ForwardLayers)
!V_LAYER      = $0044    ; layer index 0..1
!V_LBASE      = $0046    ; layer ROM offset in Bank $41 ($1F00, $344A)
!V_HL_PTR     = $0048    ; h[l] SRAM ptr ($0200, $0240)
!V_M_ROWS     = $004A    ; rows for TernaryMatVec
!V_WPTR       = $004C    ; weight ROM offset
!V_BPTR       = $004E    ; bias ROM offset
!V_MPTR       = $0050    ; mult_q15 ROM offset
!V_INPTR      = $0052    ; input vector SRAM ptr (64 B)
!V_OUTPTR     = $0054    ; output vector SRAM ptr
!V_MODE       = $0056    ; 0=plain, 1=res_add, 2=relu
!V_ROW_LEFT   = $0058    ; remaining rows counter
!V_POS        = $005A    ; current bar slot 0..23
!V_CUR_TOK    = $005C    ; current input token 0..91
!V_LO         = $005E    ; slot lo token bound
!V_HI         = $0060    ; slot hi token bound
!V_KLIM       = $0062    ; min(8, hi - lo + 1)
!V_EXP_BASE   = $0064    ; $0300 + (temp & 3) * 256
!V_V_IDX      = $0066    ; loop index in Top-K sampler

; ---- Persistent Hidden State & Working Buffers ($70:0200..$70:03FF) ----
!LLM_H        = $0200    ; 128 B: persistent h[2][64] int8 ($0200, $0240)
!LLM_X        = $0280    ; 64 B:  x[64] int8
!LLM_TMP      = $02C0    ; 64 B:  tmp[64] / z_pre[64] int8
!LLM_ZTMP     = $0300    ; 64 B:  h_pre[64] int8
!LLM_LOGITS   = $0340    ; 80 B:  logits[80] int8 ($0340..$038F)
!TOP_IDX      = $03A0    ; 16 B:  8 x int16 top-k token IDs
!TOP_VAL      = $03B0    ; 16 B:  8 x int16 top-k logit values
!TOP_W        = $03C0    ; 16 B:  8 x int16 top-k exp weights

; ---- Bank $41 SMUS v1 Fixed Offsets (SPEC.md §6.2) ----
!SMUS_BANK    = $41
!OFF_SLOTS    = $00C0    ; 48 B: SLOT_BOUNDS[24][2] (lo, hi)
!OFF_SIGMOID  = $0100    ; 256 B uint8
!OFF_TANH     = $0200    ; 256 B int8
!OFF_EXP0     = $0300    ; 1,024 B: EXP_LUTS[4][256]
!OFF_EMB      = $0800    ; 5,888 B: EMB[92][64] int8
!OFF_LAYERS   = $1F00    ; 10,900 B: 2 x 5,450 B (5 x 1,090 B)
!OFF_LM_W     = $4994    ; 1,280 B: LM_HEAD weights (80 x 16 B)
!OFF_LM_B     = $4E94    ; 80 B:    LM_HEAD bias_i8
!OFF_LM_M     = $4EE4    ; 2 B:     LM_HEAD mult_q15

macro gsu_call(target)
    iwt r11, #?ret
    iwt r15, #<target>
    nop
?ret:
endmacro

; ============================================================================
; BLOCK 0 ($01:8000): Entry Dispatch + INIT_SESSION (M_CMD=0)
; ============================================================================
org $018000
arch superfx

GsuBlock0Start:
GsuEntry:
    cache
    ibt r0, #$00
    ramb                     ; RAMBR = $00 (64 KB SRAM)
    ibt r0, #!SMUS_BANK
    romb                     ; ROMBR = $41 (entire SMUS v1 binary!)

    sub r0
    sms (!M_DONE), r0

    lms r0, (!M_CMD)
    moves r0, r0
    beq GsuInitSession
    nop
    iwt r15, #GsuGenBar
    nop

GsuInitSession:
    ; 1. Zero persistent hidden state h[2][64] (128 bytes = 64 words at !LLM_H)
    iwt r1, #!LLM_H
    sub r0
    ibt r12, #64
    move r13, r15
.clr_h:
    stw (r1)
    inc r1
    loop
    inc r1

    ; 2. rng = (seed ^ 0x9E37) & 0xFFFF; if 0 -> 0xACE1
    lms r0, (!M_SEED)
    iwt r1, #$9E37
    xor r1
    bne .rng_ok
    nop
    iwt r0, #$ACE1
.rng_ok:
    sms (!M_RNG), r0

    sub r0
    sms (!M_BAR_CNT), r0
    ibt r0, #1
    sms (!M_DONE), r0
    stop
    nop
GsuBlock0End:

; ============================================================================
; BLOCK 1 ($01:8200): GEN_BAR Orchestrator (Prefix + 24 Slots + Tail Commit)
; ============================================================================
org $018200
GsuBlock1Start:
GsuGenBar:
    cache
    ; 1. Compute V_EXP_BASE = $0300 + ((M_TEMP & 3) << 8)
    lms r0, (!M_TEMP)
    ibt r1, #3
    and r1
    swap                     ; << 8
    iwt r1, #!OFF_EXP0
    add r1
    sms (!V_EXP_BASE), r0

    ; 2. Step 0: Bar Conditioning Prefix (<STYLE_id>, layers only, no LFSR!)
    lms r0, (!M_STYLE)
    ibt r1, #7
    and r1
    ibt r1, #80
    add r1
    sms (!V_CUR_TOK), r0
    %gsu_call(GsuForwardLayers)

    ; 3. Initialize token = 88 + (M_PHRASE & 3), pos = 0
    lms r0, (!M_PHRASE)
    ibt r1, #3
    and r1
    ibt r1, #88
    add r1
    sms (!V_CUR_TOK), r0
    sub r0
    sms (!V_POS), r0

.slot_lp:
    ; 3a. Forward 2 MinGRU + FFN layers -> LLM_X[64]
    %gsu_call(GsuForwardLayers)

    ; 3b. Load (lo, hi) = SLOT_BOUNDS[pos] from Bank $41:$00C0
    lms r0, (!V_POS)
    add r0                   ; pos * 2
    iwt r1, #!OFF_SLOTS
    to r14 : add r1
    to r2 : getb             ; r2 = lo
    inc r14
    to r3 : getb             ; r3 = hi
    sms (!V_LO), r2
    sms (!V_HI), r3

    ; cnt = hi - lo + 1 -> V_M_ROWS; V_KLIM = min(8, cnt)
    from r3 : sub r2
    inc r0
    sms (!V_M_ROWS), r0
    ibt r1, #8
    cmp r1
    blt .klim_ok
    nop
    move r0, r1
.klim_ok:
    sms (!V_KLIM), r0

    ; 3c. Slot-sliced LM_HEAD on rows [lo..hi]:
    ;     WPTR = $4994 + lo*16, BPTR = $4E94 + lo, MPTR = $4EE4, OUTPTR = LLM_LOGITS + lo
    from r2 : add r2         ; lo * 2
    add r0                   ; lo * 4
    add r0                   ; lo * 8
    add r0                   ; lo * 16
    iwt r1, #!OFF_LM_W
    add r1
    sms (!V_WPTR), r0

    iwt r1, #!OFF_LM_B
    from r2 : add r1
    sms (!V_BPTR), r0

    iwt r0, #!OFF_LM_M
    sms (!V_MPTR), r0

    iwt r0, #!LLM_X
    sms (!V_INPTR), r0

    iwt r1, #!LLM_LOGITS
    from r2 : add r1
    sms (!V_OUTPTR), r0

    sub r0
    sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; 3d. Top-K sampler over [lo..hi] -> stores M_BAR_OUT[pos] & sets V_CUR_TOK
    %gsu_call(GsuSampleTop8)

    ; Advance slot pos = 0..23
    lms r0, (!V_POS)
    inc r0
    sms (!V_POS), r0
    ibt r1, #24
    cmp r1
    beq .tail_commit
    nop
    iwt r15, #.slot_lp
    nop

.tail_commit:
    ; 4. Step 25: Commit final LEAD_7 (already in V_CUR_TOK) into persistent h[2][64]!
    %gsu_call(GsuForwardLayers)

    ; Increment M_BAR_CNT, signal M_DONE = 1, STOP!
    lms r0, (!M_BAR_CNT)
    inc r0
    sms (!M_BAR_CNT), r0
    ibt r0, #1
    sms (!M_DONE), r0
    stop
    nop
GsuBlock1End:

; ============================================================================
; BLOCK 2 ($01:8400): ForwardLayers (EMB + 2 x MinGRU + ReLU FFN, D = 64)
; ============================================================================
org $018400
GsuBlock2Start:
GsuForwardLayers:
    cache
    sms (!V_RET2), r11

    ; 1. Embedding lookup: x[0..63] = EMB[V_CUR_TOK, 0..63] (stride = 64 = << 6)
    lms r0, (!V_CUR_TOK)
    add r0 : add r0 : add r0 : add r0 : add r0 : add r0
    iwt r1, #!OFF_EMB
    to r14 : add r1
    iwt r2, #!LLM_X
    ibt r12, #64
    move r13, r15
.emb_lp:
    getb
    inc r14
    stb (r2)
    loop
    inc r2

    ; 2. Layer loop: l = 0..1
    sub r0
    sms (!V_LAYER), r0
    iwt r0, #!OFF_LAYERS
    sms (!V_LBASE), r0
    iwt r0, #!LLM_H
    sms (!V_HL_PTR), r0

.layer_lp:
    ibt r0, #64
    sms (!V_M_ROWS), r0

    ; 2a. z_pre = W_z(x) -> LLM_TMP (mode=0, offset +0)
    lms r0, (!V_LBASE)
    sms (!V_WPTR), r0
    iwt r1, #1024 : add r1 : sms (!V_BPTR), r0
    ibt r1, #64   : add r1 : sms (!V_MPTR), r0
    iwt r0, #!LLM_X   : sms (!V_INPTR), r0
    iwt r0, #!LLM_TMP : sms (!V_OUTPTR), r0
    sub r0 : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2b. h_pre = W_h(x) -> LLM_ZTMP (mode=0, offset +1090)
    lms r0, (!V_LBASE)
    iwt r1, #1090 : add r1 : sms (!V_WPTR), r0
    iwt r1, #1024 : add r1 : sms (!V_BPTR), r0
    ibt r1, #64   : add r1 : sms (!V_MPTR), r0
    iwt r0, #!LLM_ZTMP : sms (!V_OUTPTR), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2c. MinGRU in-place update on h[l][0..63]
    %gsu_call(GsuMinGruCombine)

    ; 2d. x += W_o(h[l]) (mode=1 res_add, offset +2180)
    lms r0, (!V_LBASE)
    iwt r1, #2180 : add r1 : sms (!V_WPTR), r0
    iwt r1, #1024 : add r1 : sms (!V_BPTR), r0
    ibt r1, #64   : add r1 : sms (!V_MPTR), r0
    lms r0, (!V_HL_PTR) : sms (!V_INPTR), r0
    iwt r0, #!LLM_X     : sms (!V_OUTPTR), r0
    ibt r0, #1 : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2e. tmp = ReLU(W_up(x)) (mode=2 relu, offset +3270)
    lms r0, (!V_LBASE)
    iwt r1, #3270 : add r1 : sms (!V_WPTR), r0
    iwt r1, #1024 : add r1 : sms (!V_BPTR), r0
    ibt r1, #64   : add r1 : sms (!V_MPTR), r0
    iwt r0, #!LLM_X   : sms (!V_INPTR), r0
    iwt r0, #!LLM_TMP : sms (!V_OUTPTR), r0
    ibt r0, #2 : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2f. x += W_dn(tmp) (mode=1 res_add, offset +4360)
    lms r0, (!V_LBASE)
    iwt r1, #4360 : add r1 : sms (!V_WPTR), r0
    iwt r1, #1024 : add r1 : sms (!V_BPTR), r0
    ibt r1, #64   : add r1 : sms (!V_MPTR), r0
    iwt r0, #!LLM_TMP : sms (!V_INPTR), r0
    iwt r0, #!LLM_X   : sms (!V_OUTPTR), r0
    ibt r0, #1 : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; Advance layer (0 -> 1)
    lms r0, (!V_LBASE)
    iwt r1, #5450
    add r1
    sms (!V_LBASE), r0
    lms r0, (!V_HL_PTR)
    ibt r1, #64
    add r1
    sms (!V_HL_PTR), r0
    lms r0, (!V_LAYER)
    inc r0
    sms (!V_LAYER), r0
    ibt r1, #2
    cmp r1
    beq .fwd_done
    nop
    iwt r15, #.layer_lp
    nop

.fwd_done:
    lms r15, (!V_RET2)
    nop
GsuBlock2End:

; ============================================================================
; BLOCK 3 ($01:8600): Uniform 1.58-Bit Ternary MatVec Kernel (K = 64)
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

org $018600
GsuBlock3Start:
GsuTernaryMatVec:
    cache
    sms (!V_RET), r11

    lms r0, (!V_M_ROWS)
    sms (!V_ROW_LEFT), r0

    ; Load mult_q15 from Bank $41:V_MPTR -> pin in R6!
    lms r14, (!V_MPTR)
    getb : inc r14
    getbh
    move r6, r0

    lms r3, (!V_OUTPTR)
    lms r8, (!V_BPTR)
    lms r9, (!V_WPTR)
    lms r10, (!V_INPTR)

.row_lp:
    move r14, r9
    move r7, r10
    with r4 : sub r4
    ibt r12, #16             ; K = 64 = 16 packed bytes (4 trits/byte)!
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
    ; mode == 2: ReLU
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
GsuBlock3End:

; ============================================================================
; BLOCK 4 ($01:8800): MinGRU In-Place State Update (h[l][0..63])
; ============================================================================
org $018800
GsuBlock4Start:
GsuMinGruCombine:
    cache
    sms (!V_RET), r11

    iwt r7, #!LLM_TMP
    iwt r8, #!LLM_ZTMP
    lms r9, (!V_HL_PTR)
    iwt r10, #128
    iwt r11, #255
    ibt r12, #64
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
GsuBlock4End:

; ============================================================================
; BLOCK 5 ($01:8A00): Top-K Division-Free Sampler over Slot [V_LO..V_HI]
; ============================================================================
org $018A00
GsuBlock5Start:
GsuSampleTop8:
    cache
    sms (!V_RET), r11

    ; 1. Init TOP_IDX[0..7] = -1, TOP_VAL[0..7] = -129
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

    ; 2. Insert v = V_LO .. V_HI into descending Top-K (strict >, lower v wins ties)
    lms r0, (!V_LO)
    sms (!V_V_IDX), r0
    lms r9, (!V_KLIM)        ; r9 = k_lim (4 or 8)

.v_lp:
    lms r5, (!V_V_IDX)
    iwt r1, #!LLM_LOGITS
    from r1 : add r5
    ldb (r0)
    sex
    move r4, r0              ; r4 = lv (-128..127)

    sub r0
    move r6, r0              ; r6 = p (0..k_lim-1)
.p_lp:
    from r6 : add r6
    iwt r1, #!TOP_VAL
    add r1
    ldw (r0)
    cmp r4                   ; TOP_VAL[p] - lv < 0 iff lv > TOP_VAL[p]
    blt .do_ins
    nop
    inc r6
    from r6 : cmp r9
    bne .p_lp
    nop
    bra .next_v
    nop

.do_ins:
    move r7, r9
    dec r7                   ; r7 = k_lim - 1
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
    lms r1, (!V_HI)
    cmp r1
    beq .do_weights
    nop
    inc r0
    sms (!V_V_IDX), r0
    iwt r15, #.v_lp
    nop

.do_weights:
    ; 3. Weights w[0..k_lim-1] = EXP_LUT[min(255, max_l - top_val[i])] & sum_w
    iwt r1, #!TOP_VAL
    ldw (r1)
    move r4, r0              ; max_l
    iwt r2, #!TOP_W
    sub r0
    move r5, r0              ; sum_w
    lms r3, (!V_EXP_BASE)
    iwt r9, #255
    lms r12, (!V_KLIM)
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
    to r14 : add r3
    getb
    stw (r2)
    with r5 : add r0
    inc r1 : inc r1
    inc r2
    loop
    inc r2

    ; 4. Advance 16-bit Galois LFSR once: poly $B400
    lms r0, (!M_RNG)
    lsr
    bcc .lfsr_ok
    nop
    iwt r1, #$B400
    xor r1
.lfsr_ok:
    sms (!M_RNG), r0

    ; 5. thresh = ((rng & 0xFF) * sum_w) >> 8
    lob
    move r6, r5
    umult r6
    hib
    move r4, r0              ; thresh

    ; 6. Pick first i in 0..k_lim-1 where acc + w[i] > thresh
    sub r0
    move r5, r0              ; acc = 0
    iwt r1, #!TOP_W
    iwt r2, #!TOP_IDX
    lms r12, (!V_KLIM)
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
    ldw (r2)                 ; r0 = chosen token
    move r4, r0

    ; 7. Store M_BAR_OUT[V_POS] = chosen, V_CUR_TOK = chosen
    lms r1, (!V_POS)
    iwt r2, #!M_BAR_OUT
    with r2 : add r1
    from r4 : stb (r2)
    sms (!V_CUR_TOK), r4

    lms r15, (!V_RET)
    nop
GsuBlock5End:
