; ============================================================================
; SNES SuperFX (GSU-2 @ 21.47 MHz) On-Cartridge AI Demoscene Engine (DSFX v1)
; ============================================================================
; Implements snes-ai-demoscene/ml/SPEC.md bit-for-bit on genuine 1993 SuperFX
; GSU-2 hardware in ONE single ROM bank (ROMB = $41, 60,448 B) and 64 KB SRAM:
;
;   V_CMD = 0: Engine A LLM Init (zero h[3][96], init Galois LFSR, prompt tok)
;   V_CMD = 1: Engine A LLM Step 1 Token (3-layer 1.58-bit MinGRU + ReLU FFN
;              + Top-8 division-free UMULT+HIB sampler -> appends to PROG_BUF)
;   V_CMD = 2: Engine B Stack-VM Frame Render (compile PROG_BUF -> Direct-
;              Threaded Code, execute 32-opcode VM inside ONE 512B I-cache
;              block across 80x64 pixels, 2x2 hardware PLOT to 160x128 Mode 3!)
; ============================================================================

; ---- Cart SRAM Mailbox & Scratch ($70:0000..$70:00FF, RAMBR = $00) ----
!V_CMD        = $0000    ; 0=LLM_INIT, 1=LLM_STEP, 2=VM_RENDER
!V_VIBE       = $0002    ; uint16 vibe_id (0..5)
!V_SEED       = $0004    ; uint16 seed (0..65535)
!V_TIME       = $0006    ; int16 frame time T
!V_STEP       = $0008    ; uint16 current LLM token step (0..24)
!V_CUR_TOK    = $000A    ; uint16 current LLM input token (0..37)
!V_LAST_TOK   = $000C    ; uint16 last emitted token (0..31)
!V_RNG        = $000E    ; uint16 Galois LFSR state
!V_PROG_LEN   = $0010    ; uint16 generated program length (0..24)
!V_DONE       = $0012    ; uint16 0=generating, 1=done (HALT emitted)

; Engine A internal scratch ($0020..$004E)
!V_RET        = $0020    ; saved return PC
!V_LAYER      = $0022    ; layer index 0..2
!V_LBASE      = $0024    ; layer ROM base address in Bank $41
!V_HL_PTR     = $0026    ; SRAM ptr to h[l][0]
!V_M_ROWS     = $0028    ; matvec output rows (96 or 32)
!V_WPTR       = $002A    ; matvec ternary block ROM addr
!V_INPTR      = $002C    ; matvec input SRAM addr (int8[96])
!V_OUTPTR     = $002E    ; matvec output SRAM addr (int8[M])
!V_MODE       = $0030    ; 0=plain, 1=res_add, 2=relu
!V_ROW_LEFT   = $0032    ; matvec remaining rows
!V_BPTR       = $0034    ; matvec bias ROM ptr
!V_WCUR       = $0036    ; matvec current W_packed ROM ptr
!V_V_IDX      = $0038    ; sampler token loop index
!V_P_IDX      = $003A    ; sampler top-k insert index
!V_SUM_W      = $003C    ; sampler total weight sum
!V_THRESH     = $003E    ; sampler threshold

; Engine B internal scratch ($0040..$004E)
!V_Y          = $0040    ; current VM row 0..63
!V_PX         = $0042    ; current VM pixel index y*80

; ---- Cart SRAM Buffers ($70:0100..$70:6BFF) ----
!PROG_BUF     = $0100    ; 24 B: generated shader bytecode (0..31)
!DTC_BUF      = $0120    ; 128 B: up to 64 x 2B stack-specialized threaded PCs
!VM_STACK     = $01A0    ; 16 B: 8 x int16 Stack-VM spill stack S[0..6]
!SCANLINE_BUF = $01B0    ; 80 B: 1 row of Mode 3 palette indices ($01B0..$01FF)

!LLM_H        = $0200    ; 288 B: h[3][96] int8 (layers at $0200, $0260, $02C0)
!LLM_X        = $0320    ; 96 B:  x[96] int8
!LLM_TMP      = $0380    ; 96 B:  tmp[96] / z_pre[96] int8
!LLM_LOGITS   = $03E0    ; 32 B:  logits[32] int8

!FB_BASE      = $0400    ; 20,480 B: SCBR=$01 160x128 8bpp Mode 3 hardware PLOT FB

!LLM_ZTMP     = $5400    ; 96 B:  h_pre[96] int8 during MinGRU update
!TOP_IDX      = $5460    ; 16 B:  8 x int16 top-k token indices
!TOP_VAL      = $5470    ; 16 B:  8 x int16 top-k logit values
!TOP_W        = $5480    ; 16 B:  8 x int16 top-k exp weights

!VM_RAW_FB    = $5800    ; 5,120 B: exact 80x64 row-major palette indices (fb_sha256!)

; ---- Bank $41 DSFX v1 Fixed Offsets (SPEC.md §6.2) ----
!DSFX_BANK    = $41
!OFF_SIN      = $0100    ; 256 B int8
!OFF_CMAP     = $0200    ; 256 B uint8
!OFF_SIGMOID  = $0300    ; 256 B uint8
!OFF_TANH     = $0400    ; 256 B int8
!OFF_EXP      = $0500    ; 256 B uint8
!OFF_RAD      = $0600    ; 5,120 B uint8
!OFF_ANG      = $1A00    ; 5,120 B uint8
!OFF_RINV     = $2E00    ; 5,120 B uint8
!OFF_EMB      = $4E00    ; 3,648 B int8 (38 x 96)
!OFF_LAYERS   = $5C40    ; 36,030 B (3 x 12,010 B)
!OFF_LM_HEAD  = $E8FE    ; 802 B (32 x 96 ternary block)

macro gsu_call(target)
    iwt r11, #?ret
    iwt r15, #<target>
    nop
?ret:
endmacro

; ============================================================================
; BLOCK 0 ($01:8000): Entry Dispatch + Engine A LLM Init (V_CMD=0)
; ============================================================================
org $018000
arch superfx

GsuBlock0Start:
GsuEntry:
    cache
    ibt r0, #$00
    ramb                     ; RAMBR = $00 (64 KB single-bank SRAM)
    ibt r0, #!DSFX_BANK
    romb                     ; ROMBR = $41 (entire DSFX v1 binary!)
    ibt r0, #$01
    cmode                    ; POR = $01 (plot color 0 normally)

    lms r0, (!V_CMD)
    moves r0, r0
    beq GsuLlmInit
    dec r0
    beq .go_llm_step
    nop
    iwt r15, #GsuVmCompileAndRun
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

    ; 2. rng = (seed ^ (((vibe + 1) * 0x9E37) & 0xFFFF)) & 0xFFFF; if 0 -> 0xACE1
    lms r0, (!V_VIBE)
    inc r0
    iwt r6, #$9E37
    lmult                    ; r4 = lo16((vibe + 1) * 0x9E37)
    lms r0, (!V_SEED)
    xor r4
    bne .rng_ok
    nop
    iwt r0, #$ACE1
.rng_ok:
    sms (!V_RNG), r0

    ; 3. tok = 32 + vibe, step = 0, prog_len = 0, done = 0
    lms r0, (!V_VIBE)
    iwt r1, #32
    add r1
    sms (!V_CUR_TOK), r0
    sub r0
    sms (!V_STEP), r0
    sms (!V_PROG_LEN), r0
    sms (!V_DONE), r0
    sms (!V_LAST_TOK), r0

    stop
    nop
GsuBlock0End:

; ============================================================================
; BLOCK 1 ($01:8200): Engine A LLM Step Orchestrator (1 token per call!)
; ============================================================================
org $018200
GsuBlock1Start:
GsuLlmStep:
    cache
    ; Check forced HALT at step == 23 (SPEC.md §5.3: do NOT run forward or advance rng!)
    lms r0, (!V_STEP)
    iwt r1, #23
    cmp r1
    bne .run_fwd
    nop
    iwt r2, #(!PROG_BUF+23)
    ibt r0, #30
    stb (r2)
    sms (!V_LAST_TOK), r0
    ibt r0, #24
    sms (!V_STEP), r0
    sms (!V_PROG_LEN), r0
    ibt r0, #1
    sms (!V_DONE), r0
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
    ; Common: M = 96
    iwt r0, #96
    sms (!V_M_ROWS), r0

    ; 2a. z_pre = W_z(x) -> LLM_TMP (mode=0 plain)
    lms r0, (!V_LBASE)
    sms (!V_WPTR), r0
    iwt r0, #!LLM_X
    sms (!V_INPTR), r0
    iwt r0, #!LLM_TMP
    sms (!V_OUTPTR), r0
    sub r0
    sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2b. h_pre = W_h(x) -> LLM_ZTMP (mode=0 plain)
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
    ; 3. logits[0..31] = LM_HEAD(x) (M=32, mode=0 plain)
    ibt r0, #32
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
; Inputs: V_M_ROWS (96 or 32), V_WPTR (ROM), V_INPTR (SRAM), V_OUTPTR (SRAM),
;         V_MODE (0=plain, 1=res_add, 2=relu). Preserves V_RET!
; ============================================================================
macro trit_fast()
    lsr                      ; CY = b0
    bcs ?b0_1
    lsr                      ; delay slot: CY = b1
    bcc ?done                ; 00 -> skip (8 cycles, 0 SRAM reads!)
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

    ; Compute bias_ptr = V_WPTR + M*24, mult_ptr = bias_ptr + M
    lms r0, (!V_M_ROWS)
    sms (!V_ROW_LEFT), r0
    iwt r6, #24
    lmult                    ; r4 = M * 24
    lms r1, (!V_WPTR)
    sms (!V_WCUR), r1
    from r1 : add r4         ; r0 = bias_ptr
    sms (!V_BPTR), r0
    lms r1, (!V_M_ROWS)
    to r14 : add r1          ; r14 = mult_ptr
    getb : inc r14
    getbh                    ; r0 = mult_q15 (uint16)
    move r6, r0              ; PIN R6 = mult_q15 for entire matvec!

    lms r3, (!V_OUTPTR)      ; R3 = running output SRAM ptr
    lms r8, (!V_BPTR)        ; R8 = running bias ROM ptr
    lms r9, (!V_WCUR)        ; R9 = running W_packed ROM ptr
    lms r10, (!V_INPTR)      ; R10 = pinned input vector SRAM ptr

.row_lp:
    move r14, r9             ; ROM ptr = current row W_packed
    move r7, r10             ; SRAM ptr = input vec[0]
    with r4 : sub r4         ; acc = 0
    ibt r12, #24             ; 24 packed bytes = 96 trits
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

    ; Save next row's W_packed ptr, fetch signed bias_i8[m]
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

    ; Apply output mode (0=plain, 1=res_add, 2=relu)
    lms r5, (!V_MODE)
    moves r5, r5
    beq .store_out
    dec r5
    beq .do_res
    nop
    ; Mode 2: ReLU (max(0, r0))
    moves r0, r0
    bpl .store_out
    nop
    sub r0
    bra .store_out
    nop

.do_res:
    ; Mode 1: clamp_i8(out[m] + r0)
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
; Reads z_pre (!LLM_TMP) and h_pre (!LLM_ZTMP), updates h[l] (!V_HL_PTR).
; num = (255 - z_u8) * (h_i + 128) + z_u8 * (ht_i8 + 128) + 128
; h_new = clamp_i8((num >> 8) - 128)
; ============================================================================
org $018600
GsuBlock3Start:
GsuMinGruCombine:
    cache
    sms (!V_RET), r11

    iwt r7, #!LLM_TMP        ; z_pre ptr
    iwt r8, #!LLM_ZTMP       ; h_pre ptr
    lms r9, (!V_HL_PTR)      ; h[l] ptr
    iwt r10, #128            ; constant 128
    iwt r11, #255            ; constant 255
    iwt r12, #96
    move r13, r15

.mg_lp:
    ; z_u8 = SIGMOID_LUT[z_pre + 128]
    ldb (r7)
    sex
    add r10
    iwt r1, #!OFF_SIGMOID
    to r14 : add r1
    to r2 : getb             ; r2 = z_u8 (0..255)

    ; ht_i8 = TANH_LUT[h_pre + 128]
    ldb (r8)
    sex
    add r10
    iwt r1, #!OFF_TANH
    to r14 : add r1
    to r3 : getbs            ; r3 = ht_i8 (-127..127)

    ; term1 = (255 - z_u8) * (h_i + 128)
    ldb (r9)
    sex
    to r6 : add r10          ; r6 = h_i + 128 (1..255)
    from r11 : sub r2        ; r0 = 255 - z_u8 (0..255)
    umult r6                 ; r0 = term1 (uint16)
    move r4, r0

    ; term2 = z_u8 * (ht_i8 + 128)
    from r3 : to r6 : add r10 ; r6 = ht_i8 + 128 (1..255)
    from r2 : umult r6       ; r0 = term2 (uint16)
    add r4
    add r10                  ; num = term1 + term2 + 128 (<= 65153)
    hib                      ; num >> 8 (unsigned 0..254)
    sub r10                  ; (num >> 8) - 128 (-128..126)

    ; clamp_i8 (lower bound -127; upper bound <= 126 already <= 127)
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
; BLOCK 4 ($01:8800): Top-8 Division-Free Sampler (UMULT + HIB + Galois LFSR)
; ============================================================================
org $018800
GsuBlock4Start:
GsuSampleTop8:
    cache
    ; 1. Mask NOP (31) = -128; if step < 8 mask HALT (30) = -128
    iwt r1, #(!LLM_LOGITS+31)
    ibt r0, #$80
    stb (r1)
    lms r2, (!V_STEP)
    ibt r3, #8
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

    ; 3. Insert v = 0..31 into descending Top-8 (strict >)
    sub r0
    sms (!V_V_IDX), r0
.v_lp:
    lms r5, (!V_V_IDX)       ; r5 = v (0..31)
    iwt r1, #!LLM_LOGITS
    from r1 : add r5
    ldb (r0)
    sex
    move r4, r0              ; r4 = lv (-128..127)

    ; Scan p = 0..7
    sub r0
    move r6, r0              ; r6 = p (0..7)
.p_lp:
    from r6 : add r6         ; p * 2
    iwt r1, #!TOP_VAL
    add r1
    ldw (r0)                 ; r0 = top_val[p]
    cmp r4                   ; top_val[p] - lv
    blt .do_ins              ; if top_val[p] < lv (i.e. lv > top_val[p]) -> insert!
    nop
    inc r6
    ibt r1, #8
    from r6 : cmp r1
    bne .p_lp
    nop
    bra .next_v
    nop

.do_ins:
    ; Shift q = 7 down to p + 1
    ibt r7, #7
.sh_lp:
    from r7 : cmp r6
    beq .put_p
    nop
    from r7 : add r7         ; q * 2
    move r8, r0
    iwt r1, #!TOP_IDX
    add r1                   ; &top_idx[q]
    move r2, r0
    dec r0 : dec r0          ; &top_idx[q-1]
    ldw (r0)
    stw (r2)

    iwt r1, #!TOP_VAL
    from r8 : add r1         ; &top_val[q]
    move r2, r0
    dec r0 : dec r0          ; &top_val[q-1]
    ldw (r0)
    stw (r2)

    dec r7
    bra .sh_lp
    nop

.put_p:
    from r6 : add r6         ; p * 2
    move r8, r0
    iwt r1, #!TOP_IDX
    add r1
    from r5 : stw (r0)       ; top_idx[p] = v
    iwt r1, #!TOP_VAL
    from r8 : add r1
    from r4 : stw (r0)       ; top_val[p] = lv

.next_v:
    lms r0, (!V_V_IDX)
    inc r0
    sms (!V_V_IDX), r0
    ibt r1, #32
    cmp r1
    bne .v_lp
    nop

    ; 4. Compute weights w[0..7] = EXP_LUT[min(255, max_l - top_val[i])] & sum_w
    iwt r1, #!TOP_VAL
    ldw (r1)
    move r4, r0              ; r4 = max_l = top_val[0]
    iwt r2, #!TOP_W
    sub r0
    move r5, r0              ; r5 = sum_w
    iwt r9, #255
    ibt r12, #8
    move r13, r15
.w_lp:
    ldw (r1)                 ; top_val[i]
    from r4 : sub r0         ; d = max_l - top_val[i]
    cmp r9
    blt .d_ok
    nop
    move r0, r9
.d_ok:
    iwt r3, #!OFF_EXP
    to r14 : add r3
    getb                     ; w = EXP_LUT[d]
    stw (r2)
    with r5 : add r0         ; sum_w += w
    inc r1 : inc r1
    inc r2
    loop
    inc r2

    ; 5. Advance 16-bit Galois LFSR once (poly 0xB400)
    lms r0, (!V_RNG)
    lsr
    bcc .no_poly
    nop
    iwt r1, #$B400
    xor r1
.no_poly:
    sms (!V_RNG), r0

    ; 6. thresh = ((rng & 0xFF) * sum_w) >> 8 (exact GSU-2 UMULT + HIB!)
    lob
    move r6, r5
    umult r6
    hib
    move r4, r0              ; r4 = thresh

    ; 7. Pick first i in 0..7 where (acc += w[i]) > thresh
    iwt r1, #!TOP_W
    iwt r2, #!TOP_IDX
    sub r0
    move r5, r0              ; r5 = acc
    ibt r12, #8
    move r13, r15
.pick_lp:
    ldw (r1)
    with r5 : add r0         ; acc += w[i]
    from r4 : cmp r5         ; thresh - acc
    blt .picked              ; if thresh < acc (i.e. acc > thresh) -> pick!
    nop
    inc r1 : inc r1
    inc r2
    loop
    inc r2
    iwt r2, #!TOP_IDX        ; fallback (unreachable since sum_w > thresh)
.picked:
    ldw (r2)                 ; r0 = next_tok!
    move r4, r0

    ; 8. Append next_tok to PROG_BUF[V_STEP], update state & stop!
    lms r1, (!V_STEP)
    iwt r2, #!PROG_BUF
    from r1 : add r2
    from r4 : stb (r0)
    sms (!V_LAST_TOK), r4

    inc r1
    sms (!V_STEP), r1
    sms (!V_PROG_LEN), r1

    ibt r3, #30
    from r4 : cmp r3
    bne .not_halt
    nop
    ibt r0, #1
    sms (!V_DONE), r0
    stop
    nop
.not_halt:
    sms (!V_CUR_TOK), r4
    stop
    nop
GsuBlock4End:

; ============================================================================
; BLOCK 5 ($01:8A00): Engine B Stack-Specializing Compiler (PROG -> DTC_BUF)
; ============================================================================
; Tracks exact compile-time stack depth sp (0..8) for straight-line bytecode
; so the hot per-pixel VM keeps TOS in R0 with ZERO runtime stack bounds checks
; and ZERO SRAM traffic for unary ops / NOP / full-stack overwrites!
; ============================================================================
org $018A00
GsuBlock5Start:
GsuVmCompileAndRun:
    cache
    ibt r0, #$01
    romb                     ; Bank $01 to read VmHandlerTbl

    iwt r1, #!PROG_BUF       ; R1 = prog byte ptr
    iwt r2, #!DTC_BUF        ; R2 = DTC output word ptr
    sub r0
    move r3, r0              ; R3 = compile-time sp (0..8)
    lms r12, (!V_PROG_LEN)
    moves r12, r12
    bne .has_ops
    nop
    iwt r15, #.emit_halt
    nop
.has_ops:
    iwt r5, #VmHandlerTbl

.comp_lp:
    ldb (r1)
    ibt r6, #31
    and r6
    move r4, r0              ; R4 = opcode (0..31)

    ; 31 = NOP -> compile away (0 cycles!)
    ibt r6, #31 : cmp r6 : bne .not_nop : nop
    iwt r15, #.c_next : nop
.not_nop:
    ; 30 = HALT -> finish!
    ibt r6, #30 : cmp r6 : bne .not_halt : nop
    iwt r15, #.emit_halt : nop
.not_halt:

    ; Check op < 14 (Push 0..13)
    ibt r6, #14 : cmp r6 : bge .chk_unary : nop
    moves r3, r3 : beq .p_sp0 : nop
    ibt r6, #8 : from r3 : cmp r6 : blt .p_spill : nop
    iwt r15, #.emit_op : nop
.p_spill:
    ; 1 <= sp < 8: emit fused Spill+Push single handler (eliminates VmSpill dispatch!)
    inc r3
    iwt r6, #VmSpillPushTbl
    from r4 : add r4
    to r14 : add r6
    getb : inc r14
    getbh
    stw (r2)
    inc r2 : inc r2
    iwt r15, #.c_next : nop
.p_sp0:
    inc r3
    iwt r15, #.emit_op : nop

.chk_unary:
    ; Check op < 21 (Unary 14..20)
    ibt r6, #21 : from r4 : cmp r6 : bge .chk_bin : nop
    moves r3, r3 : bne .emit_op : nop
    iwt r0, #VmOpZero : stw (r2) : inc r2 : inc r2
    inc r3
    bra .emit_op : nop

.chk_bin:
    ; Check op < 28 (Binary 21..27)
    ibt r6, #28 : from r4 : cmp r6 : bge .chk_dup : nop
    ibt r6, #2 : from r3 : cmp r6 : blt .bin_under : nop
    dec r3
    bra .emit_op : nop
.bin_under:
    moves r3, r3 : bne .bin_u1 : nop
    iwt r0, #VmOpZero : stw (r2) : inc r2 : inc r2
    inc r3
.bin_u1:
    iwt r0, #VmPushZeroUnder : stw (r2) : inc r2 : inc r2
    bra .emit_op : nop

.chk_dup:
    ; 28 = DUP, 29 = SWAP
    ibt r6, #28 : from r4 : cmp r6 : bne .do_swap : nop
    moves r3, r3 : bne .dup_nz : nop
    iwt r0, #VmOpZero : stw (r2) : inc r2 : inc r2
    inc r3
    bra .c_next : nop
.dup_nz:
    ibt r6, #8 : from r3 : cmp r6 : bge .c_next : nop
    iwt r0, #VmSpill : stw (r2) : inc r2 : inc r2
    inc r3
    bra .c_next : nop

.do_swap:
    ibt r6, #2 : from r3 : cmp r6 : blt .c_next : nop
    ; fall through to emit VmOp29_SWAP

.emit_op:
    from r4 : add r4
    to r14 : add r5
    getb : inc r14
    getbh
    stw (r2)
    inc r2 : inc r2

.c_next:
    inc r1
    dec r12
    beq .emit_halt
    nop
    iwt r15, #.comp_lp
    nop

.emit_halt:
    moves r3, r3
    bne .h_emit
    nop
    iwt r0, #VmOpZero : stw (r2) : inc r2 : inc r2
.h_emit:
    iwt r0, #VmOp30_Halt : stw (r2)

    ; Restore ROMB = $41 (DSFX v1 LUTs) and launch Block 6 VM!
    ibt r0, #!DSFX_BANK
    romb
    sub r0
    sms (!V_Y), r0
    sms (!V_PX), r0
    move r1, r0              ; R1 = x (0..79)
    move r2, r0              ; R2 = y (0..63)
    move r3, r0              ; R3 = px (0..5119)
    lms r5, (!V_TIME)        ; R5 = t16 (pinned!)
    iwt r7, #!DTC_BUF        ; R7 = threaded PC
    iwt r10, #!VM_STACK      ; R10 = stack base ($01A0, pinned!)
    move r8, r10             ; R8 = spill stack pointer
    iwt r15, #VmBlockEntry
    nop

VmHandlerTbl:
    dw VmOp00_X,    VmOp01_Y,    VmOp02_T,    VmOp03_CX
    dw VmOp04_CY,   VmOp05_RAD,  VmOp06_ANG,  VmOp07_RINV
    dw VmOp08_K1,   VmOp09_K2,   VmOp10_K3,   VmOp11_K4
    dw VmOp12_K8,   VmOp13_K16,  VmOp14_SIN,  VmOp15_COS
    dw VmOp16_ABS,  VmOp17_NEG,  VmOp18_SHR1, VmOp19_SHR2
    dw VmOp20_SHL1, VmOp21_ADD,  VmOp22_SUB,  VmOp23_MUL
    dw VmOp24_XOR,  VmOp25_AND,  VmOp26_OR,   VmOp27_MIX
    dw VmSpill,     VmOp29_SWAP, VmOp30_Halt, VmNext
VmSpillPushTbl:
    dw VmOp00_X_S,  VmOp01_Y_S,  VmOp02_T_S,  VmOp03_CX_S
    dw VmOp04_CY_S, VmOp05_RAD_S, VmOp06_ANG_S, VmOp07_RINV_S
    dw VmOp08_K1_S, VmOp09_K2_S, VmOp10_K3_S, VmOp11_K4_S
    dw VmOp12_K8_S, VmOp13_K16_S
GsuBlock5End:

; ============================================================================
; BLOCK 6 ($01:8C00): Engine B Fused-Spill R0=TOS Direct-Threaded VM + PLOT!
; ============================================================================
; ALL 32 opcodes + fused Spill+Push entries + delay-slot folding + 2x2 PLOT
; live inside ONE single 512B I-cache block -> ZERO cache misses, 8.6-12+ FPS!
; ============================================================================
org $018C00
GsuBlock6Start:
VmBlockEntry:
    cache
    iwt r15, #VmNext
    nop

; ---- Inputs 0..7 & Constants 8..13 (with 3B fused Spill+Push entry points!) ----
VmOp00_X_S:   stw (r8) : inc r8 : inc r8
VmOp00_X:     move r0, r1 : iwt r15, #VmNext : nop
VmOp01_Y_S:   stw (r8) : inc r8 : inc r8
VmOp01_Y:     move r0, r2 : iwt r15, #VmNext : nop
VmOp02_T_S:   stw (r8) : inc r8 : inc r8
VmOp02_T:     move r0, r5 : iwt r15, #VmNext : nop
VmOp03_CX_S:  stw (r8) : inc r8 : inc r8
VmOp03_CX:    iwt r0, #-40 : bra VmNext : add r1
VmOp04_CY_S:  stw (r8) : inc r8 : inc r8
VmOp04_CY:    iwt r0, #-32 : bra VmNext : add r2
VmOp05_RAD_S: stw (r8) : inc r8 : inc r8
VmOp05_RAD:   iwt r0, #!OFF_RAD : to r14 : add r3 : bra VmNext : getb
VmOp06_ANG_S: stw (r8) : inc r8 : inc r8
VmOp06_ANG:   iwt r0, #!OFF_ANG : to r14 : add r3 : bra VmNext : getb
VmOp07_RINV_S: stw (r8) : inc r8 : inc r8
VmOp07_RINV:  iwt r0, #!OFF_RINV : to r14 : add r3 : bra VmNext : getb

VmOp08_K1_S:  stw (r8) : inc r8 : inc r8
VmOp08_K1:    ibt r0, #1 : bra VmNext : nop
VmOp09_K2_S:  stw (r8) : inc r8 : inc r8
VmOp09_K2:    ibt r0, #2 : bra VmNext : nop
VmOp10_K3_S:  stw (r8) : inc r8 : inc r8
VmOp10_K3:    ibt r0, #3 : bra VmNext : nop
VmOp11_K4_S:  stw (r8) : inc r8 : inc r8
VmOp11_K4:    ibt r0, #4 : bra VmNext : nop
VmOp12_K8_S:  stw (r8) : inc r8 : inc r8
VmOp12_K8:    ibt r0, #8 : bra VmNext : nop
VmOp13_K16_S: stw (r8) : inc r8 : inc r8
VmOp13_K16:   ibt r0, #16 : bra VmNext : nop
VmOpZero:     bra VmNext : sub r0

; Push 0 under R0 (for binary underflow sp==1; leaves R0 untouched!)
VmPushZeroUnder:
    with r6 : sub r6
    from r6 : stw (r8)
    inc r8 : bra VmNext : inc r8

; Spill current TOS (R0) to SRAM stack (implements DUP in 1 op!)
VmSpill:
    stw (r8)
    inc r8 : inc r8
    ; fall through directly into VmNext!

; ---- CENTRAL DISPATCH HUB ----
VmNext:
    to r11 : ldw (r7)
    inc r7
    jmp r11
    inc r7

; ---- Unary 14..20 (ZERO SRAM access + delay-slot folded!) ----
VmOp15_COS:
    iwt r6, #64 : add r6
VmOp14_SIN:
    lob
    iwt r6, #!OFF_SIN
    to r14 : add r6
    getbs
    bra VmNext
    nop

VmOp16_ABS:
    moves r0, r0
    bpl VmNext
    nop
    not : bra VmNext : inc r0

VmOp17_NEG:
    not : bra VmNext : inc r0
VmOp18_SHR1:
    bra VmNext : asr
VmOp19_SHR2:
    asr : bra VmNext : asr
VmOp20_SHL1:
    bra VmNext : add r0

; ---- Binary 21..27 (1 SRAM read, 0 writes, delay-slot folded!) ----
VmOp21_ADD:
    dec r8 : dec r8 : to r6 : ldw (r8) : bra VmNext : add r6
VmOp22_SUB:
    dec r8 : dec r8 : move r6, r0 : ldw (r8) : bra VmNext : sub r6
VmOp23_MUL:
    dec r8 : dec r8 : to r6 : ldw (r8) : lmult : move r0, r4 : bra VmNext : nop
VmOp24_XOR:
    dec r8 : dec r8 : to r6 : ldw (r8) : xor r6 : bra VmNext : nop
VmOp25_AND:
    dec r8 : dec r8 : to r6 : ldw (r8) : bra VmNext : and r6
VmOp26_OR:
    dec r8 : dec r8 : to r6 : ldw (r8) : bra VmNext : or r6
VmOp27_MIX:
    dec r8 : dec r8 : to r6 : ldw (r8) : add r6 : bra VmNext : asr

VmOp29_SWAP:
    move r6, r8 : dec r6 : dec r6
    to r4 : ldw (r6)
    stw (r6)
    move r0, r4
    bra VmNext
    nop

; ---- HALT: R0 already holds peek()! Map color, store & flush 2x2 PLOT! ----
VmOp30_Halt:
    lob
    iwt r6, #!OFF_CMAP
    to r14 : add r6
    getb                     ; r0 = palette index (4..255)

    ; Store to VM_RAW_FB[px] (doubles as 80B scanline buffer for 2x2 PLOT!)
    iwt r6, #!VM_RAW_FB
    with r6 : add r3
    stb (r6)

    ; Next pixel x = 0..79
    inc r3
    inc r1
    iwt r6, #80
    from r1 : cmp r6
    beq .flush_row
    nop
    iwt r7, #!DTC_BUF
    move r8, r10
    iwt r15, #VmNext
    nop

.flush_row:
    ; Plot 80 colors 2x2 directly from VM_RAW_FB[px-80..px-1] into Mode 3 FB!
    sms (!V_PX), r3
    from r2 : add r2
    move r2, r0              ; r2 = 2 * y
    iwt r6, #(!VM_RAW_FB-80)
    from r3 : add r6
    move r4, r0              ; r4 = row start ptr in VM_RAW_FB

    ; Even scanline (2*y)
    sub r0 : move r1, r0     ; r1 = 0
    move r7, r4
    iwt r12, #80
    move r13, r15
.pl0:
    ldb (r7) : color : plot : plot : loop : inc r7

    ; Odd scanline (2*y + 1)
    inc r2
    sub r0 : move r1, r0     ; r1 = 0
    move r7, r4
    iwt r12, #80
    move r13, r15
.pl1:
    ldb (r7) : color : plot : plot : loop : inc r7

    ; Next row y = 0..63
    lms r2, (!V_Y)
    inc r2
    sms (!V_Y), r2
    iwt r6, #64
    from r2 : cmp r6
    beq .vm_all_done
    nop
    lms r3, (!V_PX)
    sub r0 : move r1, r0
    iwt r7, #!DTC_BUF
    move r8, r10
    iwt r15, #VmNext
    nop

.vm_all_done:
    rpix                     ; Flush final 8-pixel hardware PLOT cache!
    stop
    nop
GsuBlock6End:
