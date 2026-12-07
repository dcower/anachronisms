; ============================================================================
; SNES SuperFX (GSU-2 @ 21.47 MHz) SMUS v2 ("SNES AI Symphony") Engine
; ============================================================================
; Implements BOTH engines of snes-ai-music/ml/SPEC.md natively on 1993 GSU-2
; hardware in ONE single linear ROM bank (ROMB = $41, 22,006 B = 0x55F6):
;
;   M_CMD = 0: INIT_SESSION (zero persistent h[2][64], init Galois LFSR)
;   M_CMD = 1: GEN_BAR (3-token macro-arc prefix [STYLE, SECTION, PHRASE] +
;              30 slot-sliced tokens + tail state commit + live Engine B
;              72-byte Sony BRR vocal formant/FM patch synthesis!)
;   M_CMD = 2: SYNTH_BRR_ONLY (direct Engine B unit-test entry for any
;              M_BRR_TIMBRE 0..7 and M_BRR_BARIDX)
;
; Every code block is strictly <= 512 B (100% SuperFX I-cache resident!).
; ============================================================================

; ---- Cart SRAM Mailbox ($70:0000..$70:008F, RAMBR = $00) ----
!M_CMD        = $0000    ; uint16: 0=INIT_SESSION, 1=GEN_BAR, 2=SYNTH_BRR_ONLY
!M_STYLE      = $0002    ; uint16: 0..7 style_id
!M_SECTION    = $0004    ; uint16: 0..3 section_id (INTRO/VERSE/CHORUS/BRIDGE)
!M_PHRASE     = $0006    ; uint16: 0..3 phrase_pos (A/A'/B/FILL)
!M_TEMP       = $0008    ; uint16: 0..3 temperature index (PURE/BAL/CRE/WLD)
!M_SEED       = $000A    ; uint16: initial session seed
!M_RNG        = $000C    ; uint16: persistent 16-bit Galois LFSR state
!M_BAR_CNT    = $000E    ; uint16: total bars generated in session
!M_DONE       = $0010    ; uint16: set to 1 on completion
!M_BRR_TIMBRE = $0012    ; uint16: 0..7 AI_TIMBRE_VOWEL for Engine B
!M_BRR_BARIDX = $0014    ; uint16: bar_idx for Engine B BREATH_LFO
!M_BAR_OUT    = $0020    ; 30 B ($0020..$003D): generated bar_tokens[0..29]
!M_BRR_OUT    = $0040    ; 72 B ($0040..$0087): live 8-block Sony BRR patch!

; ---- Internal Scratch ($00A0..$00FF) ----
!V_RET        = $00A0    ; leaf subroutine return PC
!V_RET2       = $00A2    ; mid-level return PC (ForwardLayers)
!V_LAYER      = $00A4    ; layer index 0..1
!V_LBASE      = $00A6    ; layer ROM offset in Bank $41 ($2500, $3A4A)
!V_HL_PTR     = $00A8    ; h[l] SRAM ptr ($0200, $0240)
!V_M_ROWS     = $00AA    ; rows for TernaryMatVec
!V_WPTR       = $00AC    ; weight ROM offset
!V_BPTR       = $00AE    ; bias ROM offset
!V_MPTR       = $00B0    ; mult_q15 ROM offset
!V_INPTR      = $00B2    ; input vector SRAM ptr (64 B)
!V_OUTPTR     = $00B4    ; output vector SRAM ptr
!V_MODE       = $00B6    ; 0=plain, 1=res_add, 2=relu
!V_ROW_LEFT   = $00B8    ; remaining rows counter
!V_POS        = $00BA    ; current bar slot 0..29
!V_CUR_TOK    = $00BC    ; current input token 0..111
!V_LO         = $00BE    ; slot lo token bound
!V_HI         = $00C0    ; slot hi token bound
!V_KLIM       = $00C2    ; min(8, hi - lo + 1)
!V_EXP_BASE   = $00C4    ; $0400 + (temp & 3) * 256
!V_V_IDX      = $00C6    ; loop index in Top-K sampler

; Engine B BRR Encoder Scratch ($00C8..$00EF)
!V_PREV_OLD1  = $00C8    ; int16 prev_block_old1
!V_BRR_BLK    = $00CA    ; current block index 1..7
!V_BEST_ERR   = $00CC    ; int16 best L1 error
!V_BEST_SH    = $00CE    ; uint16 best shift 4..12
!V_BEST_OLD1  = $00D0    ; int16 best ending old1
!V_CUR_SH     = $00D2    ; uint16 candidate shift 4..12
!V_HALF       = $00D4    ; uint16 1 << (shift - 2)
!V_RSH        = $00D6    ; uint16 shift - 1
!V_PCM_PTR    = $00D8    ; SRAM ptr to current block's 16 int16 samples
!V_DST_PTR    = $00DA    ; SRAM ptr into M_BRR_OUT
!V_BRR_OK     = $00DC    ; 1 if candidate stayed in [-16384, 16383]
!V_CUR_ERR    = $00DE    ; int16 candidate error accumulator

; ---- Persistent Hidden State & Working Buffers ($70:0200..$70:05FF) ----
!LLM_H        = $0200    ; 128 B: persistent h[2][64] int8 ($0200, $0240)
!LLM_X        = $0280    ; 64 B:  x[64] int8
!LLM_TMP      = $02C0    ; 64 B:  tmp[64] / z_pre[64] int8
!LLM_ZTMP     = $0300    ; 64 B:  h_pre[64] int8
!LLM_LOGITS   = $0340    ; 96 B:  logits[96] int8 ($0340..$039F)
!TOP_IDX      = $03A0    ; 16 B:  8 x int16 top-k token IDs
!TOP_VAL      = $03B0    ; 16 B:  8 x int16 top-k logit values
!TOP_W        = $03C0    ; 16 B:  8 x int16 top-k exp weights
!BRR_W        = $03E0    ; 16 B:  8 x int16 breathing harmonic weights w[0..7]
!BRR_PCM      = $0400    ; 256 B: 128 x int16 synthesized formant waveform
!BRR_BEST_NIB = $0500    ; 16 B:  16 x uint8 best quantized nibbles (0..15)
!BRR_CAND_NIB = $0510    ; 16 B:  16 x uint8 candidate nibbles (0..15)

; ---- Bank $41 SMUS v2 Fixed Offsets (SPEC.md §7.2) ----
!SMUS_BANK    = $41
!OFF_SLOTS    = $00C0    ; 60 B:   SLOT_BOUNDS[30][2] (lo, hi)
!OFF_FORMANT  = $0100    ; 64 B:   AI_FORMANT_HARM[8][8] int8
!OFF_BREATH   = $0140    ; 8 B:    BREATH_LFO[8] int8
!OFF_SIN128   = $0180    ; 128 B:  SIN128[128] int8
!OFF_SIGMOID  = $0200    ; 256 B:  SIGMOID_LUT[256] uint8
!OFF_TANH     = $0300    ; 256 B:  TANH_LUT[256] int8
!OFF_EXP0     = $0400    ; 1,024 B: EXP_LUTS[4][256]
!OFF_EMB      = $0900    ; 7,168 B: EMB[112][64] int8
!OFF_LAYERS   = $2500    ; 10,900 B: 2 x 5,450 B (5 x 1,090 B)
!OFF_LM_W     = $4F94    ; 1,536 B: LM_HEAD weights (96 x 16 B)
!OFF_LM_B     = $5594    ; 96 B:    LM_HEAD bias_i8
!OFF_LM_M     = $55F4    ; 2 B:     LM_HEAD mult_q15

macro gsu_call(target)
    iwt r11, #?ret
    iwt r15, #<target>
    nop
?ret:
endmacro

; ============================================================================
; BLOCK 0 ($01:8000): Entry Dispatch + INIT_SESSION + SYNTH_BRR_ONLY
; ============================================================================
org $018000
arch superfx

GsuBlock0Start:
GsuEntry:
    cache
    ibt r0, #$00
    ramb                     ; RAMBR = $00 (64 KB SRAM)
    ibt r0, #!SMUS_BANK
    romb                     ; ROMBR = $41 (entire SMUS v2 binary!)

    sub r0
    sms (!M_DONE), r0

    lms r0, (!M_CMD)
    moves r0, r0
    beq GsuInitSession
    dec r0
    beq .go_gen_bar
    nop
    ; M_CMD == 2: Direct Engine B BRR synth unit-test path
    %gsu_call(GsuSynthBrrPcm)
    %gsu_call(GsuEncodeBrrBlk0)
    %gsu_call(GsuEncodeBrrBlk17)
    ibt r0, #1
    sms (!M_DONE), r0
    stop
    nop

.go_gen_bar:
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
; BLOCK 1 ($01:8200): GEN_BAR Orchestrator (3-Token Prefix + 30 Slots + Engine B)
; ============================================================================
org $018200
GsuBlock1Start:
GsuGenBar:
    cache
    ; 1. Compute V_EXP_BASE = $0400 + ((M_TEMP & 3) << 8)
    lms r0, (!M_TEMP)
    ibt r1, #3
    and r1
    swap                     ; << 8
    iwt r1, #!OFF_EXP0
    add r1
    sms (!V_EXP_BASE), r0

    ; 2. Step 0: Bar Conditioning Prefix 0 (<STYLE_id> = 96 + (M_STYLE & 7))
    lms r0, (!M_STYLE)
    ibt r1, #7
    and r1
    ibt r1, #96
    add r1
    sms (!V_CUR_TOK), r0
    %gsu_call(GsuForwardLayers)

    ; 3. Step 1: Bar Conditioning Prefix 1 (<SECTION_id> = 104 + (M_SECTION & 3))
    lms r0, (!M_SECTION)
    ibt r1, #3
    and r1
    ibt r1, #104
    add r1
    sms (!V_CUR_TOK), r0
    %gsu_call(GsuForwardLayers)

    ; 4. Initialize token = 108 + (M_PHRASE & 3), pos = 0
    lms r0, (!M_PHRASE)
    ibt r1, #3
    and r1
    ibt r1, #108
    add r1
    sms (!V_CUR_TOK), r0
    sub r0
    sms (!V_POS), r0

.slot_lp:
    ; 4a. Forward 2 MinGRU + FFN layers -> LLM_X[64]
    %gsu_call(GsuForwardLayers)

    ; 4b. Load (lo, hi) = SLOT_BOUNDS[pos] from Bank $41:$00C0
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

    ; 4c. Slot-sliced LM_HEAD on rows [lo..hi]:
    ;     WPTR = $4F94 + lo*16, BPTR = $5594 + lo, MPTR = $55F4, OUTPTR = LLM_LOGITS + lo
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

    ; 4d. Top-K sampler over [lo..hi] -> stores M_BAR_OUT[pos] & sets V_CUR_TOK
    %gsu_call(GsuSampleTop8)

    ; Advance slot pos = 0..29
    lms r0, (!V_POS)
    inc r0
    sms (!V_POS), r0
    ibt r1, #30
    cmp r1
    beq .tail_commit
    nop
    iwt r15, #.slot_lp
    nop

.tail_commit:
    ; 5. Commit final LEAD_EXPR_B3 (already in V_CUR_TOK) into persistent h[2][64]!
    %gsu_call(GsuForwardLayers)

    ; 6. Engine B: Synthesize live 72-byte Sony BRR patch for bar[4] (AI_TIMBRE_VOWEL - 28)!
    iwt r1, #(!M_BAR_OUT+4)
    ldb (r1)
    ibt r1, #28
    sub r1
    ibt r1, #7
    and r1
    sms (!M_BRR_TIMBRE), r0
    lms r0, (!M_BAR_CNT)
    sms (!M_BRR_BARIDX), r0

    %gsu_call(GsuSynthBrrPcm)
    %gsu_call(GsuEncodeBrrBlk0)
    %gsu_call(GsuEncodeBrrBlk17)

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
    lms r9, (!V_KLIM)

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
    dec r7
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
    ldw (r2)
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

; ============================================================================
; BLOCK 6 ($01:8C00): Engine B Part 1 — Formant/FM 128-Sample Wave Synthesizer
; ============================================================================
; Computes exact 128-sample signed int16 PCM in !BRR_PCM ($0400..$04FF):
;   w[0] = AI_FORMANT_HARM[tid][0]
;   w[j] = clamp_i8(bw + BREATH_LFO[(bar_idx + j) & 7]) if bw != 0 else 0
;   s[i] = clamp([-14336, 14336], (sum_{j=0..7} w[j] * SIN128[((j+1)*i)&127]) >> 1)
; Uses exact identity: (sum p_j) >> 1 == sum(p_j >> 1) + (sum(p_j & 1) >> 1)
; so intermediate sums stay strictly inside signed 16-bit [-17269, +17265]!
; ============================================================================
org $018C00
GsuBlock6Start:
GsuSynthBrrPcm:
    cache
    sms (!V_RET), r11

    ; 1. Build breathing harmonic weights BRR_W[0..7] (int16)
    lms r0, (!M_BRR_TIMBRE)
    ibt r1, #7
    and r1
    add r0 : add r0 : add r0 ; tid * 8
    iwt r1, #!OFF_FORMANT
    add r1
    move r7, r0              ; r7 = ROM ptr to AI_FORMANT_HARM[tid][0]

    lms r8, (!M_BRR_BARIDX)  ; r8 = bar_idx
    iwt r9, #!BRR_W          ; r9 = SRAM dest ptr

    ; j = 0: w[0] = AI_FORMANT_HARM[tid][0] (unmodulated fundamental)
    move r14, r7
    getbs
    stw (r9)
    inc r7
    inc r9 : inc r9

    ; j = 1..7
    ibt r5, #1               ; r5 = j
.w_lp:
    move r14, r7
    to r2 : getbs            ; r2 = bw (signed int8)
    inc r7
    moves r2, r2
    beq .w_store_zero
    nop
    ; lfo = BREATH_LFO[(bar_idx + j) & 7]
    from r8 : add r5
    ibt r1, #7
    and r1
    iwt r1, #!OFF_BREATH
    to r14 : add r1
    getbs                    ; r0 = lfo (-4..+4)
    add r2                   ; r0 = bw + lfo
    ; clamp_i8([-127, 127])
    iwt r1, #127
    cmp r1
    blt .w_lo
    nop
    move r0, r1
.w_lo:
    iwt r1, #-127
    cmp r1
    bge .w_store
    nop
    move r0, r1
    bra .w_store
    nop
.w_store_zero:
    sub r0
.w_store:
    stw (r9)
    inc r9 : inc r9
    inc r5
    ibt r1, #8
    from r5 : cmp r1
    bne .w_lp
    nop

    ; 2. Synthesize 128 samples -> !BRR_PCM[0..127]
    sub r0
    move r7, r0              ; r7 = i (0..127)
    iwt r9, #!BRR_PCM        ; r9 = SRAM dest ptr
    iwt r10, #!OFF_SIN128    ; r10 = $0180

.samp_lp:
    sub r0
    move r4, r0              ; r4 = sum(p_j >> 1)
    move r8, r0              ; r8 = sum(p_j & 1)
    move r5, r0              ; r5 = phase = 0 (will become (j+1)*i & 127)
    iwt r3, #!BRR_W          ; r3 = &BRR_W[0]
    ibt r12, #8
    move r13, r15
.harm_lp:
    ; phase = (phase + i) & 127
    from r5 : add r7
    iwt r1, #127
    and r1
    move r5, r0
    to r14 : add r10         ; R14 = OFF_SIN128 + phase
    to r6 : getbs            ; r6 = SIN128[phase] (-127..127)
    ldw (r3)                 ; r0 = w[j] (-127..127)
    inc r3 : inc r3
    mult r6                  ; r0 = signed 8x8 -> int16 product p_j
    to r2 : asr              ; r2 = p_j >> 1, CY = p_j & 1
    bcc .p_even
    nop
    inc r8
.p_even:
    with r4 : add r2         ; r4 += p_j >> 1
    loop
    nop

    ; s = r4 + (r8 >> 1), clamp to [-14336, +14336]
    from r8 : lsr
    add r4
    iwt r1, #14336
    cmp r1
    blt .s_lo
    nop
    move r0, r1
.s_lo:
    iwt r1, #-14336
    cmp r1
    bge .s_ok
    nop
    move r0, r1
.s_ok:
    stw (r9)
    inc r9 : inc r9
    inc r7
    iwt r1, #128
    from r7 : cmp r1
    bne .samp_lp
    nop

    lms r15, (!V_RET)
    nop
GsuBlock6End:

; ============================================================================
; BLOCK 7 ($01:8E00): Engine B Part 2 — BRR Block 0 (Filter 0, Click-Free Loop!)
; ============================================================================
org $018E00
GsuBlock7Start:
GsuEncodeBrrBlk0:
    cache
    sms (!V_RET), r11

    ; 1. peak = max(abs(pcm[0..15]))
    iwt r3, #!BRR_PCM
    sub r0
    move r4, r0              ; r4 = peak
    ibt r12, #16
    move r13, r15
.pk_lp:
    ldw (r3)
    moves r0, r0
    bpl .pk_pos
    nop
    move r1, r0
    sub r0 : sub r1          ; abs(x)
.pk_pos:
    cmp r4
    blt .pk_nxt
    nop
    move r4, r0
.pk_nxt:
    inc r3
    loop
    inc r3

    ; 2. Smallest shift in 0..12 with ((7 << shift) >> 1) >= peak
    sub r0
    move r5, r0              ; r5 = shift (0..12)
    ibt r6, #7               ; r6 = 7 << shift (starts at 7)
.sh0_lp:
    ibt r1, #12
    from r5 : cmp r1
    beq .sh0_found
    nop
    from r6 : lsr            ; (7 << shift) >> 1
    cmp r4                   ; cap - peak < 0 iff cap < peak
    bge .sh0_found
    nop
    with r6 : add r6         ; r6 <<= 1
    inc r5
    bra .sh0_lp
    nop
.sh0_found:
    ; Header byte: (shift << 4) | $02 (filter=0, loop=1, end=0)
    from r5 : add r5 : add r0 : add r0 : add r0
    ibt r1, #$02
    or r1
    iwt r2, #!M_BRR_OUT
    stb (r2)

    ; Precompute half = 1 << (shift - 2) if shift >= 2
    sub r0
    move r6, r0              ; r6 = half
    ibt r1, #2
    from r5 : cmp r1
    blt .b0_qstart
    nop
    ibt r6, #1
    from r5 : sub r1         ; shift - 2
    beq .b0_qstart
    nop
    move r12, r0
    move r13, r15
.mk_h0:
    with r6 : add r6
    loop
    nop

.b0_qstart:
    ; 3. Quantize samples 0..15 -> !BRR_BEST_NIB[0..15], tracking old1 in r8
    iwt r3, #!BRR_PCM
    iwt r9, #!BRR_BEST_NIB
    sub r0
    move r8, r0              ; r8 = old1
    ibt r7, #16              ; sample counter
.q0_lp:
    ldw (r3)                 ; r0 = x
    inc r3 : inc r3
    moves r5, r5
    bne .q0_nz
    nop
    add r0                   ; shift == 0: q = x << 1
    bra .q0_clamp
    nop
.q0_nz:
    ibt r1, #1
    from r5 : cmp r1
    beq .q0_clamp            ; shift == 1: q = x
    nop
    ; shift >= 2: q = (x + half) >> (shift - 1)
    to r2 : add r6           ; r2 = x + half
    ibt r1, #1
    from r5 : sub r1         ; r0 = shift - 1
    move r12, r0
    move r13, r15
.asr0_lp:
    with r2 : asr
    loop
    nop
    move r0, r2

.q0_clamp:
    ibt r1, #7
    cmp r1
    blt .q0_lo
    nop
    move r0, r1
.q0_lo:
    ibt r1, #-8
    cmp r1
    bge .q0_ok
    nop
    move r0, r1
.q0_ok:
    ; Store nibble q & $0F
    move r2, r0              ; save signed q
    ibt r1, #$0F
    and r1
    stb (r9)
    inc r9

    ; old1 = (q << shift) >> 1
    moves r5, r5
    bne .o1_nz
    nop
    from r2 : asr            ; shift == 0: q >> 1
    bra .o1_st
    nop
.o1_nz:
    ; shift >= 1: q << (shift - 1)
    ibt r1, #1
    from r5 : sub r1         ; r0 = shift - 1
    beq .o1_sh0
    nop
    move r12, r0
    move r13, r15
.shl0_lp:
    with r2 : add r2
    loop
    nop
.o1_sh0:
    move r0, r2
.o1_st:
    move r8, r0              ; old1 = r0
    dec r7
    bne .q0_lp
    nop

    sms (!V_PREV_OLD1), r8

    ; 4. Pack 16 nibbles from !BRR_BEST_NIB -> !M_BRR_OUT+1..8
    iwt r3, #!BRR_BEST_NIB
    iwt r4, #(!M_BRR_OUT+1)
    ibt r12, #8
    move r13, r15
.pk0_lp:
    ldb (r3) : inc r3
    add r0 : add r0 : add r0 : add r0
    to r1 : ldb (r3) : inc r3
    or r1
    stb (r4)
    loop
    inc r4

    lms r15, (!V_RET)
    nop
GsuBlock7End:

; ============================================================================
; BLOCK 8 ($01:9000): Engine B Part 3 — BRR Blocks 1..7 (Filter 1 L1 Search)
; ============================================================================
org $019000
GsuBlock8Start:
GsuEncodeBrrBlk17:
    cache
    sms (!V_RET), r11

    ibt r0, #1 : sms (!V_BRR_BLK), r0
    iwt r0, #(!BRR_PCM+32)   : sms (!V_PCM_PTR), r0
    iwt r0, #(!M_BRR_OUT+9)  : sms (!V_DST_PTR), r0

.blk_lp:
    iwt r0, #$7FFF : sms (!V_BEST_ERR), r0
    ibt r0, #12    : sms (!V_BEST_SH), r0
    lms r0, (!V_PREV_OLD1) : sms (!V_BEST_OLD1), r0

    ibt r0, #4 : sms (!V_CUR_SH), r0
    ibt r0, #4 : sms (!V_HALF), r0   ; 1 << (4 - 2) = 4
    ibt r0, #3 : sms (!V_RSH), r0    ; 4 - 1 = 3

.sh_lp:
    ; Evaluate candidate shift in V_CUR_SH over 16 samples
    lms r4, (!V_PREV_OLD1)   ; r4 = cur_old1
    lms r3, (!V_PCM_PTR)     ; r3 = &pcm[16*b]
    iwt r9, #!BRR_CAND_NIB   ; r9 = &cand_nibs[0]
    sub r0
    sms (!V_CUR_ERR), r0
    ibt r0, #1 : sms (!V_BRR_OK), r0
    ibt r10, #16             ; r10 = sample countdown

.m_lp:
    ; pred = cur_old1 + ((-cur_old1) >> 4) -> r5
    sub r0 : sub r4
    asr : asr : asr : asr
    add r4
    move r5, r0              ; r5 = pred

    ; x = *r3++; diff = x - pred -> r6 = x, r2 = (diff + half) >> rsh
    to r6 : ldw (r3)
    inc r3 : inc r3
    from r6 : sub r5         ; r0 = x - pred
    lms r1, (!V_HALF)
    to r2 : add r1           ; r2 = diff + half
    lms r12, (!V_RSH)        ; shift - 1 (>= 3)
    move r13, r15
.asr_lp:
    with r2 : asr
    loop
    nop

    ; clamp q in [-8, 7]
    move r0, r2
    ibt r1, #7
    cmp r1
    blt .q_lo
    nop
    move r0, r1
.q_lo:
    ibt r1, #-8
    cmp r1
    bge .q_ok
    nop
    move r0, r1
.q_ok:
    move r2, r0              ; r2 = clamped signed q
    ibt r1, #$0F
    and r1
    stb (r9)
    inc r9

    ; delta = q << (shift - 1)  (identical to (q << shift) >> 1 for shift >= 1!)
    lms r12, (!V_RSH)
    move r13, r15
.shl_lp:
    with r2 : add r2
    loop
    nop

    ; dec = pred + delta -> r4
    from r5 : add r2
    move r4, r0

    ; Range check: -16384 <= dec <= 16383
    iwt r1, #-16384
    cmp r1
    blt .cand_fail
    nop
    iwt r1, #16384
    cmp r1
    bge .cand_fail
    nop

    ; err = min(0x7FFF, err + (abs(x - dec) >> 2))
    from r6 : sub r4
    moves r0, r0
    bpl .e_pos
    nop
    move r1, r0
    sub r0 : sub r1
.e_pos:
    lsr : lsr
    lms r1, (!V_CUR_ERR)
    add r1
    bpl .e_ok                ; bit15 == 0 iff sum <= 0x7FFF!
    nop
    iwt r0, #$7FFF
.e_ok:
    sms (!V_CUR_ERR), r0

    dec r10
    beq .cand_done
    nop
    iwt r15, #.m_lp
    nop

.cand_fail:
    sub r0 : sms (!V_BRR_OK), r0

.cand_done:
    ; If ok && cur_err < best_err -> accept candidate!
    lms r0, (!V_BRR_OK)
    moves r0, r0
    beq .next_sh
    nop
    lms r0, (!V_CUR_ERR)
    lms r1, (!V_BEST_ERR)
    cmp r1
    bge .next_sh             ; strict < required!
    nop
    sms (!V_BEST_ERR), r0
    lms r0, (!V_CUR_SH) : sms (!V_BEST_SH), r0
    sms (!V_BEST_OLD1), r4   ; ending cur_old1

    ; Copy 16 nibbles CAND -> BEST (8 words)
    iwt r1, #!BRR_CAND_NIB
    iwt r2, #!BRR_BEST_NIB
    ibt r12, #8
    move r13, r15
.cp_nib:
    ldw (r1) : stw (r2)
    inc r1 : inc r1
    inc r2
    loop
    inc r2

.next_sh:
    lms r0, (!V_CUR_SH)
    inc r0
    sms (!V_CUR_SH), r0
    lms r1, (!V_RSH) : inc r1 : sms (!V_RSH), r1
    lms r1, (!V_HALF) : with r1 : add r1 : sms (!V_HALF), r1
    ibt r1, #13
    cmp r1
    beq .pack_blk
    nop
    iwt r15, #.sh_lp
    nop

.pack_blk:
    ; Delegate packing & advancing block to GsuBlock9 (keeps Block 8 strictly <= 512 B!)
    %gsu_call(GsuPackBrrBlk)

    lms r0, (!V_BRR_BLK)
    ibt r1, #8
    cmp r1
    beq .b17_done
    nop
    iwt r15, #.blk_lp
    nop

.b17_done:
    lms r15, (!V_RET)
    nop
GsuBlock8End:

; ============================================================================
; BLOCK 9 ($01:9200): Engine B Part 4 — Pack Filter-1 Block & Advance Pointers
; ============================================================================
org $019200
GsuBlock9Start:
GsuPackBrrBlk:
    cache
    ; Header = (best_shift << 4) | $06 | ($01 if blk == 7 else 0)
    lms r0, (!V_BEST_SH)
    add r0 : add r0 : add r0 : add r0
    ibt r1, #$06             ; filter=1, loop=1
    or r1
    lms r2, (!V_BRR_BLK)
    ibt r1, #7
    from r2 : cmp r1
    bne .not_end
    nop
    ibt r1, #$01             ; END=1 on Block 7!
    or r1
.not_end:
    lms r4, (!V_DST_PTR)
    stb (r4)
    inc r4

    ; Pack 16 nibbles from !BRR_BEST_NIB -> (r4)
    iwt r3, #!BRR_BEST_NIB
    ibt r12, #8
    move r13, r15
.pk_lp:
    ldb (r3) : inc r3
    add r0 : add r0 : add r0 : add r0
    to r1 : ldb (r3) : inc r3
    or r1
    stb (r4)
    loop
    inc r4

    sms (!V_DST_PTR), r4
    lms r0, (!V_BEST_OLD1) : sms (!V_PREV_OLD1), r0
    lms r0, (!V_PCM_PTR) : iwt r1, #32 : add r1 : sms (!V_PCM_PTR), r0
    lms r0, (!V_BRR_BLK) : inc r0 : sms (!V_BRR_BLK), r0

    jmp r11
    nop
GsuBlock9End:
