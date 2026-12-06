; ============================================================================
; SNES SuperFX (GSU-2 @ 21.47 MHz) On-Cartridge Execution-Verified Mini-ARC
; Program Synthesizer (ARCS v1 — snes-ai-arc/ml/SPEC.md)
; ============================================================================
; Executes 100% natively on 1993 SuperFX GSU-2 in ONE ROM bank (ROMB = $41,
; 57,600 B = 0xE100, zero bank crossings!) and 64 KB Cart SRAM (RAMBR = $00):
;
;   V_CMD = 0: ENCODE      -> CTX0[96] = encode_pair(Ex1, Ex2), init LFSR
;   V_CMD = 1: TRY_ONE     -> REPL + 3-layer 1.58-bit MinGRU + Grid-DSL VM
;                             candidate search (greedy try=0, Top-8 try>=1,
;                             execution-guided early stop on 72/72!)
;   V_CMD = 2: RUN_VM      -> Execute VM_PROG[0..V_VM_LEN-1] on VM_IN_GRID
;                             -> VM_OUT_GRID (Test In->AI Out & X Step Mode!)
;   V_CMD = 3: LOAD_PUZZLE -> Copy 192 B built-in OOD puzzle V_PUZ_IDX (0..11)
;                             from Bank $41 ($D800 + idx*192) into $70:0100
; ============================================================================

; ---- Cart SRAM Mailbox & Scratch ($70:0000..$70:007F, RAMBR = $00) ----
!V_CMD        = $0000    ; uint16: 0=ENCODE, 1=TRY_ONE, 2=RUN_VM, 3=LOAD_PUZZLE
!V_PUZ_IDX    = $0002    ; uint16: puzzle index 0..11 (for V_CMD=3)
!V_SEED       = $0004    ; uint16: LFSR seed (for V_CMD=0)
!V_TRY_IDX    = $0006    ; uint16: candidate index 0..11 (for V_CMD=1)
!V_RNG        = $0008    ; uint16: Galois LFSR state (in/out)
!V_PROG_LEN   = $000A    ; uint16: emitted candidate prog_len (2..5)
!V_EX1_SCORE  = $000C    ; uint16: exact Ex1 cell matches (0..36)
!V_EX2_SCORE  = $000E    ; uint16: exact Ex2 cell matches (0..36)
!V_VM_LEN     = $0010    ; uint16: input prog length for V_CMD=2

!V_STEP       = $0012    ; uint16: REPL decode step (0..4)
!V_PREV_TOK   = $0014    ; uint16: previous input token (28=<BOS> at step 0)
!V_NEXT_TOK   = $0016    ; uint16: newly selected token (0..27)
!V_LAYER      = $0018    ; uint16: MinGRU layer index (0..2)
!V_LBASE      = $001A    ; uint16: layer ROM offset in Bank $41
!V_HL_PTR     = $001C    ; uint16: SRAM ptr to h[l][0]
!V_RET0       = $001E    ; uint16: saved return PC (depth 0)
!V_RET1       = $0020    ; uint16: saved return PC (depth 1)
!V_M_ROWS     = $0022    ; uint16: matvec M rows
!V_K_BYTES    = $0024    ; uint16: matvec K // 4 (88, 32, or 24)
!V_WPTR       = $0026    ; uint16: matvec ternary block ROM addr
!V_INPTR      = $0028    ; uint16: matvec input SRAM addr
!V_OUTPTR     = $002A    ; uint16: matvec output SRAM addr
!V_MODE       = $002C    ; uint16: matvec mode (0=plain, 1=res_add, 2=relu)
!V_ROW_LEFT   = $002E    ; uint16: matvec remaining rows
!V_BPTR       = $0030    ; uint16: matvec bias ROM ptr
!V_WCUR       = $0032    ; uint16: matvec current W_packed ROM ptr
!V_SRC_GRID   = $0034    ; uint16: Grid-DSL / feature cur grid SRAM ptr
!V_DST_GRID   = $0036    ; uint16: Grid-DSL / feature out grid SRAM ptr
!V_OP_ID      = $0038    ; uint16: Grid-DSL opcode (0..26)
!V_SCR0       = $003A
!V_SCR1       = $003C
!V_SCR2       = $003E
!V_SCR3       = $0040
!V_SCR4       = $0042
!V_SCR5       = $0044
!V_SCR6       = $0046
!V_SCR7       = $0048
!V_V_IDX      = $004A    ; sampler token loop index
!V_CTX_DST    = $004C    ; encode_pair destination SRAM ptr (CTX0_BUF or CTX_CUR)
!V_E1_CUR     = $004E    ; encode_pair cur1 grid SRAM ptr
!V_E2_CUR     = $0050    ; encode_pair cur2 grid SRAM ptr

; ---- Puzzle & Grid Buffers ($70:0100..$70:03FF) ----
!PUZ_EX1_IN   = $0100    ; 36 B ($0100..$0123)
!PUZ_EX1_OUT  = $0124    ; 36 B ($0124..$0147)
!PUZ_EX2_IN   = $0148    ; 36 B ($0148..$016B)
!PUZ_EX2_OUT  = $016C    ; 36 B ($016C..$018F)
!PUZ_TEST_IN  = $0190    ; 36 B ($0190..$01B3)
!PUZ_NAME     = $01B4    ; 10 B ($01B4..$01BD)
!PUZ_SEED_MEM = $01BE    ;  2 B ($01BE..$01BF)

!CUR1_GRID    = $01C0    ; 36 B ($01C0..$01E3)
!CUR2_GRID    = $01E4    ; 36 B ($01E4..$0207)
!TMP_GRID     = $0208    ; 36 B ($0208..$022B)
!VM_IN_GRID   = $022C    ; 36 B ($022C..$024F)
!VM_OUT_GRID  = $0250    ; 36 B ($0250..$0273)

!TRY_PROG     = $0280    ;  8 B ($0280..$0287): candidate bytecode (2..5 B)
!VM_PROG      = $0288    ;  8 B ($0288..$028F): input bytecode for RUN_VM
!BEST_PROG    = $0290    ;  8 B ($0290..$0297): best candidate (owned by 65C816)
!TRY_HIST     = $02A0    ; 96 B ($02A0..$02FF): 12 x 8 B history (owned by 65C816)

; ---- Engine A Neural Buffers ($70:0400..$70:0A1F) ----
!FEAT_BUF     = $0400    ; 352 B ($0400..$055F): int8[352]
!ENC_H        = $0560    ; 128 B ($0560..$05DF): int8[128]
!ENC_E1       = $05E0    ;  96 B ($05E0..$063F): int8[96]
!ENC_E2       = $0640    ;  96 B ($0640..$069F): int8[96]
!CTX0_BUF     = $06A0    ;  96 B ($06A0..$06FF): cached CTX0[96]
!CTX_CUR      = $0700    ;  96 B ($0700..$075F): live REPL ctx[96]
!LLM_H        = $0760    ; 288 B ($0760..$087F): h[3][96] int8
!LLM_X        = $0880    ;  96 B ($0880..$08DF): x[96] int8
!LLM_TMP      = $08E0    ;  96 B ($08E0..$093F): tmp[96] / z_pre[96] int8
!LLM_ZTMP     = $0940    ;  96 B ($0940..$099F): h_pre[96] int8
!LLM_LOGITS   = $09A0    ;  32 B ($09A0..$09BF): logits[28] int8
!TOP_IDX      = $09C0    ;  16 B ($09C0..$09CF): 8 x int16
!TOP_VAL      = $09D0    ;  16 B ($09D0..$09DF): 8 x int16
!TOP_W        = $09E0    ;  16 B ($09E0..$09EF): 8 x int16
!OP_CNT       = $0A00    ;  16 B ($0A00..$0A0F): scratch counts / color LUT

; ---- Bank $41 ARCS v1 Fixed Offsets (SPEC.md §6) ----
!ARCS_BANK    = $41
!OFF_SIGMOID  = $0100    ; 256 B uint8
!OFF_TANH     = $0200    ; 256 B int8
!OFF_EXP      = $0300    ; 256 B uint8
!OFF_W_ENC1   = $0400    ; 128 x 352 ternary block (11,394 B)
!OFF_W_ENC2   = $3082    ;  96 x 128 ternary block (3,170 B)
!OFF_EMB      = $3CE4    ; 29 x 96 int8 (2,784 B)
!OFF_LAYERS   = $47C4    ; 3 x 12,010 B (36,030 B)
!OFF_LM_HEAD  = $D482    ; 28 x 96 ternary block (702 B)
!OFF_PUZZLES  = $D800    ; 12 x 192 B built-in held-out puzzles (2,304 B)

!TOK_HALT     = 27
!TOK_BOS      = 28
!M_OUT        = 28
!MAX_OPS      = 4

macro gsu_call(target)
    iwt r11, #?ret
    iwt r15, #<target>
    nop
?ret:
endmacro

; ============================================================================
; BLOCK 0 ($01:8000): Entry Dispatch, LOAD_PUZZLE (3), ENCODE (0), RUN_VM (2)
; ============================================================================
org $018000
arch superfx

GsuBlock0Start:
GsuEntry:
    cache
    ibt r0, #$00
    ramb                     ; RAMBR = $00 (64 KB single-bank SRAM)
    ibt r0, #!ARCS_BANK
    romb                     ; ROMBR = $41 (entire ARCS v1 binary!)

    lms r0, (!V_CMD)
    moves r0, r0
    beq GsuCmdEncode
    dec r0
    beq .go_try
    dec r0
    beq GsuCmdRunVm
    nop
    bra GsuCmdLoadPuzzle
    nop
.go_try:
    iwt r15, #GsuTryOne
    nop

; ---- V_CMD = 3: Copy 192 B puzzle V_PUZ_IDX from Bank $41:$D800 -> $70:0100 ----
GsuCmdLoadPuzzle:
    lms r0, (!V_PUZ_IDX)
    iwt r6, #192
    lmult                    ; r4 = idx * 192
    iwt r1, #!OFF_PUZZLES
    from r4 : to r14 : add r1
    iwt r2, #!PUZ_EX1_IN
    iwt r12, #192
    move r13, r15
.lp_puz:
    getb
    inc r14
    stb (r2)
    loop
    inc r2
    stop
    nop

; ---- V_CMD = 0: Precompute CTX0[96] & init 16-bit Galois LFSR ----
GsuCmdEncode:
    iwt r0, #!PUZ_EX1_IN
    sms (!V_E1_CUR), r0
    iwt r0, #!PUZ_EX2_IN
    sms (!V_E2_CUR), r0
    iwt r0, #!CTX0_BUF
    sms (!V_CTX_DST), r0
    %gsu_call(GsuEncodePair)

    ; rng = seed & 0xFFFF; if 0 -> 0xACE1
    lms r0, (!V_SEED)
    moves r0, r0
    bne .rng_ok
    nop
    iwt r0, #$ACE1
.rng_ok:
    sms (!V_RNG), r0
    stop
    nop

; ---- V_CMD = 2: Execute VM_PROG[0..V_VM_LEN-1] on VM_IN_GRID -> VM_OUT_GRID ----
GsuCmdRunVm:
    ; Copy VM_IN_GRID -> VM_OUT_GRID (36 bytes = 18 words)
    iwt r1, #!VM_IN_GRID
    iwt r2, #!VM_OUT_GRID
    iwt r12, #18
    move r13, r15
.cp_vm:
    ldw (r1)
    stw (r2)
    inc r1 : inc r1
    inc r2
    loop
    inc r2

    sub r0
    sms (!V_STEP), r0
.vm_lp:
    lms r1, (!V_STEP)
    lms r2, (!V_VM_LEN)
    from r1 : cmp r2
    bge .vm_done
    nop
    iwt r3, #!VM_PROG
    from r3 : add r1
    ldb (r0)
    ibt r2, #!TOK_HALT
    cmp r2
    beq .vm_done
    nop
    sms (!V_OP_ID), r0
    iwt r0, #!VM_OUT_GRID
    sms (!V_SRC_GRID), r0
    %gsu_call(GsuApplyOpInPlace)

    lms r0, (!V_STEP)
    inc r0
    sms (!V_STEP), r0
    bra .vm_lp
    nop
.vm_done:
    stop
    nop
GsuBlock0End:

; ============================================================================
; BLOCK 1 ($01:8200): Shared Example-Pair Encoder (SPEC.md §5.2)
;   Inputs: V_E1_CUR, V_E2_CUR, V_CTX_DST; uses V_RET0
; ============================================================================
org $018200
GsuBlock1Start:
GsuEncodePair:
    cache
    sms (!V_RET0), r11

    ; ---- Example 1: (V_E1_CUR, PUZ_EX1_OUT) -> ENC_E1[96] ----
    lms r0, (!V_E1_CUR)
    sms (!V_SRC_GRID), r0
    iwt r0, #!PUZ_EX1_OUT
    sms (!V_DST_GRID), r0
    %gsu_call(GsuExtractFeatA)
    %gsu_call(GsuExtractFeatB)

    ; h1 = ReLU(W_enc1(f1))  (M=128, K_BYTES=88, mode=2)
    iwt r0, #128 : sms (!V_M_ROWS), r0
    ibt r0, #88  : sms (!V_K_BYTES), r0
    iwt r0, #!OFF_W_ENC1 : sms (!V_WPTR), r0
    iwt r0, #!FEAT_BUF   : sms (!V_INPTR), r0
    iwt r0, #!ENC_H      : sms (!V_OUTPTR), r0
    ibt r0, #2           : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; e1 = W_enc2(h1)  (M=96, K_BYTES=32, mode=0)
    iwt r0, #96  : sms (!V_M_ROWS), r0
    ibt r0, #32  : sms (!V_K_BYTES), r0
    iwt r0, #!OFF_W_ENC2 : sms (!V_WPTR), r0
    iwt r0, #!ENC_H      : sms (!V_INPTR), r0
    iwt r0, #!ENC_E1     : sms (!V_OUTPTR), r0
    sub r0       : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; ---- Example 2: (V_E2_CUR, PUZ_EX2_OUT) -> ENC_E2[96] ----
    lms r0, (!V_E2_CUR)
    sms (!V_SRC_GRID), r0
    iwt r0, #!PUZ_EX2_OUT
    sms (!V_DST_GRID), r0
    %gsu_call(GsuExtractFeatA)
    %gsu_call(GsuExtractFeatB)

    ; h2 = ReLU(W_enc1(f2))
    iwt r0, #128 : sms (!V_M_ROWS), r0
    ibt r0, #88  : sms (!V_K_BYTES), r0
    iwt r0, #!OFF_W_ENC1 : sms (!V_WPTR), r0
    iwt r0, #!FEAT_BUF   : sms (!V_INPTR), r0
    iwt r0, #!ENC_H      : sms (!V_OUTPTR), r0
    ibt r0, #2           : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; e2 = W_enc2(h2)
    iwt r0, #96  : sms (!V_M_ROWS), r0
    ibt r0, #32  : sms (!V_K_BYTES), r0
    iwt r0, #!OFF_W_ENC2 : sms (!V_WPTR), r0
    iwt r0, #!ENC_H      : sms (!V_INPTR), r0
    iwt r0, #!ENC_E2     : sms (!V_OUTPTR), r0
    sub r0       : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; ---- Symmetric Average: ctx[k] = (e1[k] + e2[k]) >> 1 (arithmetic) ----
    iwt r1, #!ENC_E1
    iwt r2, #!ENC_E2
    lms r3, (!V_CTX_DST)
    iwt r12, #96
    move r13, r15
.avg_lp:
    ldb (r1) : sex
    move r4, r0
    ldb (r2) : sex
    add r4
    asr                      ; floor((e1 + e2) / 2), guaranteed [-127, 127]
    stb (r3)
    inc r1 : inc r2
    loop
    inc r3

    lms r15, (!V_RET0)
    nop
GsuBlock1End:

; ============================================================================
; BLOCK 2 ($01:8400): Feature Extractor Part A (SPEC.md §5.1)
;   Zeroes FEAT_BUF[352], fills:
;     0..143   cur one-hot (*64)
;     144..287 out one-hot (*64)
;     288..291 cur_cnt[0..3] * 3
;     292..295 out_cnt[0..3] * 3
;     296..299 (out_cnt - cur_cnt) * 3
;     300..315 C[a][b] * 3
;     348      same_all * 3
;     349      same_nz * 3
; ============================================================================
org $018400
GsuBlock2Start:
GsuExtractFeatA:
    cache
    sms (!V_RET1), r11

    ; 1. Zero FEAT_BUF (352 B = 176 words)
    iwt r1, #!FEAT_BUF
    sub r0
    iwt r12, #176
    move r13, r15
.zf_lp:
    stw (r1)
    inc r1
    loop
    inc r1

    ; 2. Scan i = 0..35: one-hots, counts, confusion, same_all, same_nz
    lms r1, (!V_SRC_GRID)    ; r1 = &cur[i]
    lms r2, (!V_DST_GRID)    ; r2 = &out[i]
    iwt r3, #!FEAT_BUF       ; r3 = &feat[i*4]
    iwt r4, #(!FEAT_BUF+144) ; r4 = &feat[144 + i*4]
    sub r0
    move r8, r0              ; r8 = same_all * 3
    move r9, r0              ; r9 = same_nz * 3
    ibt r12, #36
    move r13, r15
.scan_lp:
    to r5 : ldb (r1)         ; r5 = a = cur[i] (0..3)
    to r6 : ldb (r2)         ; r6 = b = out[i] (0..3)

    ; cur one-hot: feat[i*4 + a] = 64
    from r3 : add r5
    move r7, r0
    ibt r0, #64
    stb (r7)

    ; out one-hot: feat[144 + i*4 + b] = 64
    from r4 : add r6
    move r7, r0
    ibt r0, #64
    stb (r7)

    ; cur_cnt[a] += 3 at FEAT_BUF + 288 + a
    iwt r7, #(!FEAT_BUF+288)
    from r7 : add r5
    move r7, r0
    ldb (r7)
    add #3
    stb (r7)

    ; out_cnt[b] += 3 at FEAT_BUF + 292 + b
    iwt r7, #(!FEAT_BUF+292)
    from r7 : add r6
    move r7, r0
    ldb (r7)
    add #3
    stb (r7)

    ; confusion C[a][b] += 3 at FEAT_BUF + 300 + a*4 + b
    from r5 : add r5
    add r0                   ; a*4
    add r6                   ; a*4 + b
    iwt r7, #(!FEAT_BUF+300)
    add r7
    move r7, r0
    ldb (r7)
    add #3
    stb (r7)

    ; same_all: if a == b -> r8 += 3
    from r5 : cmp r6
    bne .not_eq
    nop
    with r8 : add #3
.not_eq:
    ; same_nz: if a != 0 and b != 0 -> r9 += 3
    moves r5, r5
    beq .not_nz
    nop
    moves r6, r6
    beq .not_nz
    nop
    with r9 : add #3
.not_nz:
    inc r1 : inc r2
    with r3 : add #4
    with r4 : add #4
    loop
    nop

    ; Store same_all*3 (348) and same_nz*3 (349)
    iwt r7, #(!FEAT_BUF+348)
    from r8 : stb (r7)
    inc r7
    from r9 : stb (r7)

    ; Compute diff[c] = out_cnt[c]*3 - cur_cnt[c]*3 at 296..299 (already in [-108, 108]!)
    iwt r1, #(!FEAT_BUF+288)
    iwt r2, #(!FEAT_BUF+292)
    iwt r3, #(!FEAT_BUF+296)
    ibt r12, #4
    move r13, r15
.diff_lp:
    to r4 : ldb (r1)
    ldb (r2)
    sub r4
    stb (r3)
    inc r1 : inc r2
    loop
    inc r3

    lms r15, (!V_RET1)
    nop
GsuBlock2End:

; ============================================================================
; BLOCK 3 ($01:8600): Feature Extractor Part B (SPEC.md §5.1)
;   Fills:
;     316..319 cur bbox * 20 (-20 if empty)
;     320..323 out bbox * 20 (-20 if empty)
;     324..329 cur_row_nz[0..5] * 20
;     330..335 cur_col_nz[0..5] * 20
;     336..341 out_row_nz[0..5] * 20
;     342..347 out_col_nz[0..5] * 20
;     350      out_lr_sym * 6
;     351      out_tb_sym * 6
; ============================================================================
org $018600
GsuBlock3Start:
GsuExtractFeatB:
    cache
    sms (!V_RET1), r11

    ; Run helper twice: pass 0 = cur (bbox@316, row@324, col@330), pass 1 = out (bbox@320, row@336, col@342)
    lms r0, (!V_SRC_GRID) : sms (!V_SCR0), r0
    iwt r0, #(!FEAT_BUF+316) : sms (!V_SCR1), r0
    iwt r0, #(!FEAT_BUF+324) : sms (!V_SCR2), r0
    iwt r0, #(!FEAT_BUF+330) : sms (!V_SCR3), r0
    sub r0 : sms (!V_SCR4), r0  ; pass = 0

.pass_start:
    ; r4=min_x(6), r5=max_x(-1), r6=min_y(6), r7=max_y(-1)
    ibt r4, #6
    ibt r5, #-1
    ibt r6, #6
    ibt r7, #-1
    lms r1, (!V_SCR0)        ; grid ptr
    sub r0
    move r8, r0              ; y = 0..5
.y_lp:
    sub r0
    move r9, r0              ; x = 0..5
.x_lp:
    ldb (r1)
    inc r1
    moves r0, r0
    beq .cell_z
    nop
    ; Update bbox
    from r9 : cmp r4 : bge .nx1 : nop : move r4, r9
.nx1:
    from r5 : cmp r9 : bge .nx2 : nop : move r5, r9
.nx2:
    from r8 : cmp r6 : bge .ny1 : nop : move r6, r8
.ny1:
    from r7 : cmp r8 : bge .ny2 : nop : move r7, r8
.ny2:
    ; row_nz[y] += 20
    lms r2, (!V_SCR2)
    from r2 : add r8 : move r2, r0
    ibt r3, #20
    ldb (r2) : add r3 : stb (r2)
    ; col_nz[x] += 20
    lms r2, (!V_SCR3)
    from r2 : add r9 : move r2, r0
    ldb (r2) : add r3 : stb (r2)
.cell_z:
    inc r9
    ibt r0, #6
    from r9 : cmp r0
    bne .x_lp
    nop
    inc r8
    ibt r0, #6
    from r8 : cmp r0
    bne .y_lp
    nop

    ; Write bbox * 20 (or -20 if empty i.e. max_x < 0)
    lms r2, (!V_SCR1)
    moves r5, r5
    bpl .bb_nonempty
    nop
    ibt r0, #-20
    stb (r2) : inc r2
    stb (r2) : inc r2
    stb (r2) : inc r2
    stb (r2)
    bra .bb_done
    nop
.bb_nonempty:
    ibt r0, #20 : move r10, r0
    from r4 : umult r10 : stb (r2) : inc r2
    from r5 : umult r10 : stb (r2) : inc r2
    from r6 : umult r10 : stb (r2) : inc r2
    from r7 : umult r10 : stb (r2)
.bb_done:
    lms r0, (!V_SCR4)
    moves r0, r0
    bne .do_sym
    nop
    ; Switch to pass 1 (out grid)
    ibt r0, #1 : sms (!V_SCR4), r0
    lms r0, (!V_DST_GRID) : sms (!V_SCR0), r0
    iwt r0, #(!FEAT_BUF+320) : sms (!V_SCR1), r0
    iwt r0, #(!FEAT_BUF+336) : sms (!V_SCR2), r0
    iwt r0, #(!FEAT_BUF+342) : sms (!V_SCR3), r0
    iwt r15, #.pass_start
    nop

.do_sym:
    ; 350: out_lr_sym * 6 (y in 0..5, x in 0..2: out[y*6+x] == out[y*6+(5-x)])
    lms r1, (!V_DST_GRID)
    sub r0
    move r8, r0              ; lr_acc
    ibt r9, #6               ; row count
.lr_row:
    move r2, r1              ; left ptr = row + 0
    from r1 : add #5 : move r3, r0 ; right ptr = row + 5
    ibt r12, #3
    move r13, r15
.lr_col:
    to r4 : ldb (r2)
    ldb (r3)
    cmp r4
    bne .lr_ne
    nop
    with r8 : add #6
.lr_ne:
    inc r2
    loop
    dec r3
    with r1 : add #6
    dec r9
    bne .lr_row
    nop
    iwt r7, #(!FEAT_BUF+350)
    from r8 : stb (r7)

    ; 351: out_tb_sym * 6 (y in 0..2, x in 0..5: out[y*6+x] == out[(5-y)*6+x])
    lms r1, (!V_DST_GRID)    ; top row ptr (y=0,1,2)
    ibt r3, #30 : from r1 : add r3 : move r2, r0 ; bot row ptr (y=5,4,3)
    sub r0
    move r8, r0              ; tb_acc
    ibt r9, #3
.tb_row:
    move r3, r1
    move r4, r2
    ibt r12, #6
    move r13, r15
.tb_col:
    to r5 : ldb (r3)
    ldb (r4)
    cmp r5
    bne .tb_ne
    nop
    with r8 : add #6
.tb_ne:
    inc r3
    loop
    inc r4
    with r1 : add #6
    with r2 : sub #6
    dec r9
    bne .tb_row
    nop
    iwt r7, #(!FEAT_BUF+351)
    from r8 : stb (r7)

    lms r15, (!V_RET1)
    nop
GsuBlock3End:

; ============================================================================
; BLOCK 4 ($01:8800): V_CMD=1 TRY_ONE — REPL + MinGRU + Execution-Guided Stop
; ============================================================================
org $018800
GsuBlock4Start:
GsuTryOne:
    cache
    ; 1. Zero h[3][96] (288 B = 144 words at LLM_H)
    iwt r1, #!LLM_H
    sub r0
    iwt r12, #144
    move r13, r15
.clr_h:
    stw (r1)
    inc r1
    loop
    inc r1

    ; 2. Copy PUZ_EX1_IN -> CUR1_GRID and PUZ_EX2_IN -> CUR2_GRID (18 words each)
    iwt r1, #!PUZ_EX1_IN
    iwt r2, #!CUR1_GRID
    iwt r12, #18
    move r13, r15
.cp1:
    ldw (r1) : stw (r2)
    inc r1 : inc r1 : inc r2
    loop
    inc r2

    iwt r1, #!PUZ_EX2_IN
    iwt r2, #!CUR2_GRID
    iwt r12, #18
    move r13, r15
.cp2:
    ldw (r1) : stw (r2)
    inc r1 : inc r1 : inc r2
    loop
    inc r2

    ; 3. Init prev_tok = 28 (<BOS>), step = 0, prog_len = 0
    ibt r0, #!TOK_BOS : sms (!V_PREV_TOK), r0
    sub r0
    sms (!V_STEP), r0
    sms (!V_PROG_LEN), r0

.step_lp:
    ; If step == 4: append HALT (27) and finish (no forward / no RNG!)
    lms r0, (!V_STEP)
    ibt r1, #!MAX_OPS
    cmp r1
    bne .do_ctx
    nop
    iwt r2, #(!TRY_PROG+4)
    ibt r0, #!TOK_HALT
    stb (r2)
    ibt r0, #5
    sms (!V_PROG_LEN), r0
    iwt r15, #.score_and_stop
    nop

.do_ctx:
    ; If step == 0: use cached CTX0_BUF; else re-encode live REPL (cur1, cur2) -> CTX_CUR
    moves r0, r0
    beq .use_ctx0
    nop
    iwt r0, #!CUR1_GRID : sms (!V_E1_CUR), r0
    iwt r0, #!CUR2_GRID : sms (!V_E2_CUR), r0
    iwt r0, #!CTX_CUR   : sms (!V_CTX_DST), r0
    %gsu_call(GsuEncodePair)
    iwt r0, #!CTX_CUR   : sms (!V_SCR6), r0
    bra .run_gru
    nop
.use_ctx0:
    iwt r0, #!CTX0_BUF  : sms (!V_SCR6), r0

.run_gru:
    ; 4. 3-Layer MinGRU + LM Head -> LLM_LOGITS[28]
    %gsu_call(GsuMinGruStep)

    ; 5. Select next_tok (try==0 greedy, try>=1 Top-8 LFSR)
    %gsu_call(GsuSelectTok)

    ; 6. Append next_tok to TRY_PROG[step], prog_len = step + 1
    lms r1, (!V_STEP)
    iwt r2, #!TRY_PROG
    from r2 : add r1
    move r2, r0
    lms r4, (!V_NEXT_TOK)
    from r4 : stb (r2)
    inc r1
    sms (!V_PROG_LEN), r1

    ; If next_tok == HALT (27): break!
    ibt r3, #!TOK_HALT
    from r4 : cmp r3
    bne .not_halt
    nop
    iwt r15, #.score_and_stop
    nop
.not_halt:

    ; 7. Execute op immediately on CUR1_GRID and CUR2_GRID!
    sms (!V_OP_ID), r4
    iwt r0, #!CUR1_GRID : sms (!V_SRC_GRID), r0
    %gsu_call(GsuApplyOpInPlace)

    lms r4, (!V_NEXT_TOK)
    sms (!V_OP_ID), r4
    iwt r0, #!CUR2_GRID : sms (!V_SRC_GRID), r0
    %gsu_call(GsuApplyOpInPlace)

    ; 8. Execution-Guided Early Stop: check if BOTH examples hit 36/36!
    iwt r0, #!CUR1_GRID   : sms (!V_SRC_GRID), r0
    iwt r0, #!PUZ_EX1_OUT : sms (!V_DST_GRID), r0
    %gsu_call(GsuMatchGrid)
    sms (!V_EX1_SCORE), r0
    ibt r1, #36
    cmp r1
    bne .next_step
    nop

    iwt r0, #!CUR2_GRID   : sms (!V_SRC_GRID), r0
    iwt r0, #!PUZ_EX2_OUT : sms (!V_DST_GRID), r0
    %gsu_call(GsuMatchGrid)
    sms (!V_EX2_SCORE), r0
    ibt r1, #36
    cmp r1
    bne .next_step
    nop

    ; 72/72 EXACT PASS -> append HALT immediately and stop!
    lms r1, (!V_PROG_LEN)
    iwt r2, #!TRY_PROG
    from r2 : add r1
    move r2, r0
    ibt r0, #!TOK_HALT
    stb (r2)
    inc r1
    sms (!V_PROG_LEN), r1
    stop
    nop

.next_step:
    lms r0, (!V_NEXT_TOK) : sms (!V_PREV_TOK), r0
    lms r0, (!V_STEP) : inc r0 : sms (!V_STEP), r0
    iwt r15, #.step_lp
    nop

.score_and_stop:
    iwt r0, #!CUR1_GRID   : sms (!V_SRC_GRID), r0
    iwt r0, #!PUZ_EX1_OUT : sms (!V_DST_GRID), r0
    %gsu_call(GsuMatchGrid)
    sms (!V_EX1_SCORE), r0

    iwt r0, #!CUR2_GRID   : sms (!V_SRC_GRID), r0
    iwt r0, #!PUZ_EX2_OUT : sms (!V_DST_GRID), r0
    %gsu_call(GsuMatchGrid)
    sms (!V_EX2_SCORE), r0
    stop
    nop
GsuBlock4End:

; ============================================================================
; BLOCK 5 ($01:8A00): 3-Layer 1.58-Bit MinGRU + LM Head (SPEC.md §5.3)
;   Inputs: V_PREV_TOK, V_SCR6 (&ctx[96]); uses V_RET0
; ============================================================================
org $018A00
GsuBlock5Start:
GsuMinGruStep:
    cache
    sms (!V_RET0), r11

    ; 1. Input mixing: x[k] = clamp_i8(EMB[prev_tok, k] + ctx[k])
    lms r0, (!V_PREV_TOK)
    iwt r6, #96
    lmult                    ; r4 = prev_tok * 96
    iwt r1, #!OFF_EMB
    from r4 : to r14 : add r1
    lms r2, (!V_SCR6)        ; ctx ptr
    iwt r3, #!LLM_X
    iwt r5, #127
    iwt r6, #-127
    iwt r12, #96
    move r13, r15
.mix_lp:
    getbs                    ; signed int8 EMB[prev_tok, k]
    inc r14
    move r4, r0
    ldb (r2) : sex
    add r4
    cmp r5 : blt .m_lo : nop : move r0, r5
.m_lo:
    cmp r6 : bge .m_ok : nop : move r0, r6
.m_ok:
    stb (r3)
    inc r2
    loop
    inc r3

    ; 2. 3-layer loop (K_BYTES = 24 for all 96x96 and 28x96 blocks!)
    ibt r0, #24 : sms (!V_K_BYTES), r0
    sub r0 : sms (!V_LAYER), r0
    iwt r0, #!OFF_LAYERS : sms (!V_LBASE), r0
    iwt r0, #!LLM_H      : sms (!V_HL_PTR), r0

.layer_lp:
    iwt r0, #96 : sms (!V_M_ROWS), r0

    ; 2a. z_pre = W_z(x) -> LLM_TMP (mode=0)
    lms r0, (!V_LBASE) : sms (!V_WPTR), r0
    iwt r0, #!LLM_X    : sms (!V_INPTR), r0
    iwt r0, #!LLM_TMP  : sms (!V_OUTPTR), r0
    sub r0             : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2b. h_pre = W_h(x) -> LLM_ZTMP (mode=0)
    lms r0, (!V_LBASE) : iwt r1, #2402 : add r1 : sms (!V_WPTR), r0
    iwt r0, #!LLM_ZTMP : sms (!V_OUTPTR), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2c. MinGRU in-place update on h[l]
    %gsu_call(GsuMinGruCombine)

    ; 2d. x += W_o(h[l]) (mode=1 res_add)
    lms r0, (!V_LBASE)  : iwt r1, #4804 : add r1 : sms (!V_WPTR), r0
    lms r0, (!V_HL_PTR) : sms (!V_INPTR), r0
    iwt r0, #!LLM_X     : sms (!V_OUTPTR), r0
    ibt r0, #1          : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2e. tmp = ReLU(W_up(x)) (mode=2 relu)
    lms r0, (!V_LBASE) : iwt r1, #7206 : add r1 : sms (!V_WPTR), r0
    iwt r0, #!LLM_X    : sms (!V_INPTR), r0
    iwt r0, #!LLM_TMP  : sms (!V_OUTPTR), r0
    ibt r0, #2         : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; 2f. x += W_dn(tmp) (mode=1 res_add)
    lms r0, (!V_LBASE) : iwt r1, #9608 : add r1 : sms (!V_WPTR), r0
    iwt r0, #!LLM_TMP  : sms (!V_INPTR), r0
    iwt r0, #!LLM_X    : sms (!V_OUTPTR), r0
    ibt r0, #1         : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    ; Advance layer
    lms r0, (!V_LBASE)  : iwt r1, #12010 : add r1 : sms (!V_LBASE), r0
    lms r0, (!V_HL_PTR) : iwt r1, #96    : add r1 : sms (!V_HL_PTR), r0
    lms r0, (!V_LAYER)  : inc r0 : sms (!V_LAYER), r0
    ibt r1, #3
    cmp r1
    beq .do_lm
    nop
    iwt r15, #.layer_lp
    nop

.do_lm:
    ; 3. logits[0..27] = LM_HEAD(x) (M=28, K_BYTES=24, mode=0)
    ibt r0, #!M_OUT     : sms (!V_M_ROWS), r0
    iwt r0, #!OFF_LM_HEAD : sms (!V_WPTR), r0
    iwt r0, #!LLM_X     : sms (!V_INPTR), r0
    iwt r0, #!LLM_LOGITS : sms (!V_OUTPTR), r0
    sub r0              : sms (!V_MODE), r0
    %gsu_call(GsuTernaryMatVec)

    lms r15, (!V_RET0)
    nop
GsuBlock5End:

; ============================================================================
; BLOCK 6 ($01:8C00): Generalized 1.58-Bit Ternary MatVec (any M, K_BYTES)
;   Uses V_RET1; exact GSU-2 FMULT; ROL scaling
; ============================================================================
macro trit_fast()
    lsr                      ; CY = b0
    bcs ?b0_1
    lsr                      ; delay slot: CY = b1
    bcc ?done                ; 00 -> 0 (skip!)
    nop
    to r2 : ldb (r7)
    with r2 : sex
    with r4 : sub r2         ; 10 -> -1
    bra ?done
    nop
?b0_1:
    bcs ?done                ; 11 -> 0 (skip!)
    nop
    to r2 : ldb (r7)
    with r2 : sex
    with r4 : add r2         ; 01 -> +1
?done:
    inc r7
endmacro

org $018C00
GsuBlock6Start:
GsuTernaryMatVec:
    cache
    sms (!V_RET1), r11

    ; Compute bias_ptr = V_WPTR + M*K_BYTES, mult_ptr = bias_ptr + M
    lms r0, (!V_M_ROWS)
    sms (!V_ROW_LEFT), r0
    lms r6, (!V_K_BYTES)
    lmult                    ; r4 = M * K_BYTES (<= 11,264 < 65,536)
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
    lms r12, (!V_K_BYTES)    ; 88, 32, or 24 packed bytes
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
    cmp r1 : blt .c1_lo : nop : move r0, r1
.c1_lo:
    iwt r1, #-127
    cmp r1 : bge .c1_ok : nop : move r0, r1
.c1_ok:
    lms r5, (!V_MODE)
    moves r5, r5
    beq .store_out
    dec r5
    beq .do_res
    nop
    ; Mode 2: ReLU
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
    cmp r1 : blt .c2_lo : nop : move r0, r1
.c2_lo:
    iwt r1, #-127
    cmp r1 : bge .store_out : nop : move r0, r1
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
    lms r15, (!V_RET1)
    nop
GsuBlock6End:

; ============================================================================
; BLOCK 7 ($01:8E00): MinGRU In-Place State Update (h[l][0..95])
; ============================================================================
org $018E00
GsuBlock7Start:
GsuMinGruCombine:
    cache
    sms (!V_RET1), r11

    iwt r7, #!LLM_TMP
    iwt r8, #!LLM_ZTMP
    lms r9, (!V_HL_PTR)
    iwt r10, #128
    iwt r11, #255
    iwt r12, #96
    move r13, r15
.mg_lp:
    ldb (r7) : sex : add r10
    iwt r1, #!OFF_SIGMOID
    to r14 : add r1
    to r2 : getb             ; r2 = z_u8

    ldb (r8) : sex : add r10
    iwt r1, #!OFF_TANH
    to r14 : add r1
    to r3 : getbs            ; r3 = ht_i8

    ldb (r9) : sex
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
    cmp r1 : bge .mg_ok : nop : move r0, r1
.mg_ok:
    stb (r9)
    inc r7 : inc r8
    loop
    inc r9

    lms r15, (!V_RET1)
    nop
GsuBlock7End:

; ============================================================================
; BLOCK 8 ($01:9000): Token Selector (Greedy try==0, Top-8 LFSR try>=1)
; ============================================================================
org $019000
GsuBlock8Start:
GsuSelectTok:
    cache
    sms (!V_RET1), r11

    ; 1. Mask HALT (27) = -128 at step == 0
    lms r0, (!V_STEP)
    moves r0, r0
    bne .no_mask
    nop
    iwt r1, #(!LLM_LOGITS+!TOK_HALT)
    ibt r0, #$80
    stb (r1)
.no_mask:

    ; 2. Check try_idx == 0 (Greedy argmax, strict >, RNG unchanged!)
    lms r0, (!V_TRY_IDX)
    moves r0, r0
    bne .do_top8
    nop
    iwt r1, #!LLM_LOGITS
    sub r0 : move r2, r0     ; v = 0
    move r3, r0              ; best_v = 0
    iwt r4, #-129            ; best_val = -129
    ibt r12, #!M_OUT
    move r13, r15
.arg_lp:
    ldb (r1) : sex
    from r4 : cmp r0         ; best_val - lv; blt iff best_val < lv (strict >)
    bge .arg_skip
    nop
    move r4, r0
    move r3, r2
.arg_skip:
    inc r1
    loop
    inc r2
    sms (!V_NEXT_TOK), r3
    lms r15, (!V_RET1)
    nop

.do_top8:
    ; 3. Init TOP_IDX[0..7] = -1, TOP_VAL[0..7] = -129
    iwt r1, #!TOP_IDX
    iwt r2, #!TOP_VAL
    iwt r3, #-1
    iwt r4, #-129
    ibt r12, #8
    move r13, r15
.init_t:
    from r3 : stw (r1)
    from r4 : stw (r2)
    inc r1 : inc r1 : inc r2
    loop
    inc r2

    ; 4. Insert v = 0..27 into descending Top-8 (strict >)
    sub r0 : sms (!V_V_IDX), r0
.v_lp:
    lms r5, (!V_V_IDX)
    iwt r1, #!LLM_LOGITS
    from r1 : add r5
    ldb (r0) : sex
    move r4, r0              ; lv
    sub r0 : move r6, r0     ; p = 0
.p_lp:
    from r6 : add r6
    iwt r1, #!TOP_VAL : add r1
    ldw (r0)
    cmp r4                   ; top_val[p] < lv?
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
    from r7 : add r7 : move r8, r0
    iwt r1, #!TOP_IDX : add r1 : move r2, r0
    dec r0 : dec r0 : ldw (r0) : stw (r2)
    iwt r1, #!TOP_VAL : from r8 : add r1 : move r2, r0
    dec r0 : dec r0 : ldw (r0) : stw (r2)
    dec r7
    bra .sh_lp
    nop
.put_p:
    from r6 : add r6 : move r8, r0
    iwt r1, #!TOP_IDX : add r1 : from r5 : stw (r0)
    iwt r1, #!TOP_VAL : from r8 : add r1 : from r4 : stw (r0)
.next_v:
    lms r0, (!V_V_IDX) : inc r0 : sms (!V_V_IDX), r0
    ibt r1, #!M_OUT : cmp r1 : bne .v_lp : nop

    ; 5. EXP_LUT weights & sum_w
    iwt r1, #!TOP_VAL : ldw (r1) : move r4, r0 ; max_l
    iwt r2, #!TOP_W
    sub r0 : move r5, r0     ; sum_w
    iwt r9, #255
    ibt r12, #8
    move r13, r15
.w_lp:
    ldw (r1)
    from r4 : sub r0
    cmp r9 : blt .dok : nop : move r0, r9
.dok:
    iwt r3, #!OFF_EXP : to r14 : add r3
    getb
    stw (r2)
    with r5 : add r0
    inc r1 : inc r1 : inc r2
    loop
    inc r2

    ; 6. Galois LFSR (poly 0xB400) + thresh = ((rng & 0xFF) * sum_w) >> 8
    lms r0, (!V_RNG)
    lsr : bcc .nopoly : nop
    iwt r1, #$B400 : xor r1
.nopoly:
    sms (!V_RNG), r0
    lob : move r6, r5 : umult r6 : hib
    move r4, r0              ; thresh

    ; 7. Pick first i with (acc += w[i]) > thresh
    iwt r1, #!TOP_W
    iwt r2, #!TOP_IDX
    sub r0 : move r5, r0
    ibt r12, #8
    move r13, r15
.pick_lp:
    ldw (r1)
    with r5 : add r0
    from r4 : cmp r5
    blt .picked
    nop
    inc r1 : inc r1 : inc r2
    loop
    inc r2
    iwt r2, #!TOP_IDX
.picked:
    ldw (r2)
    sms (!V_NEXT_TOK), r0
    lms r15, (!V_RET1)
    nop
GsuBlock8End:

; ============================================================================
; BLOCK 9 ($01:9200): Grid-DSL VM Dispatch + Geom/Shift Ops (0..5, 10..11)
;                     + GsuMatchGrid + GsuOpFinishCopy
;   Input: V_OP_ID (0..26), V_SRC_GRID (in-place updated via TMP_GRID double-buf)
; ============================================================================
org $019200
GsuBlock9Start:
; ---- Match(V_SRC_GRID, V_DST_GRID) -> R0 (0..36) ----
GsuMatchGrid:
    cache
    lms r1, (!V_SRC_GRID)
    lms r2, (!V_DST_GRID)
    sub r0 : move r3, r0
    ibt r12, #36
    move r13, r15
.mg_lp:
    to r4 : ldb (r1)
    ldb (r2)
    cmp r4
    bne .mg_ne
    nop
    inc r3
.mg_ne:
    inc r1
    loop
    inc r2
    move r0, r3
    jmp r11
    nop

; ---- Apply V_OP_ID (0..26) in-place to V_SRC_GRID using TMP_GRID double-buf ----
GsuApplyOpInPlace:
    cache
    sms (!V_RET1), r11
    lms r0, (!V_OP_ID)

    ; Dispatch by op range
    ibt r1, #6  : cmp r1 : blt .do_geom : nop      ; 0..5 -> geom
    ibt r1, #10 : cmp r1 : blt .go_grav : nop      ; 6..9 -> Block 10
    ibt r1, #12 : cmp r1 : blt .go_shift : nop     ; 10..11 -> shift
    ibt r1, #15 : cmp r1 : blt .go_topo1 : nop     ; 12..14 -> Block 11
    ibt r1, #17 : cmp r1 : beq .go_topo1 : nop     ; 17 -> Block 11
    iwt r15, #GsuOpTopo2AndColor                   ; 15..16, 18..26 -> Block 12
    nop
.go_shift:
    iwt r15, #.do_shift
    nop
.go_grav:
    iwt r15, #GsuOpGravity
    nop
.go_topo1:
    iwt r15, #GsuOpTopo1
    nop

; ---- Geometric ops 0..5: affine (x,y) -> dst[dy*6 + dx] = src[y*6 + x] ----
.do_geom:
    lms r1, (!V_SRC_GRID)    ; src ptr
    sub r0 : move r8, r0     ; y = 0..5
.gy_lp:
    sub r0 : move r9, r0     ; x = 0..5
.gx_lp:
    lms r0, (!V_OP_ID)
    ; 0=ROT90: (dx=5-y, dy=x)
    moves r0, r0 : bne .g1 : nop
    ibt r2, #5 : from r2 : sub r8 : move r4, r0 : move r5, r9 : bra .g_put : nop
.g1: ; 1=ROT180: (dx=5-x, dy=5-y)
    dec r0 : bne .g2 : nop
    ibt r2, #5 : from r2 : sub r9 : move r4, r0 : from r2 : sub r8 : move r5, r0 : bra .g_put : nop
.g2: ; 2=ROT270: (dx=y, dy=5-x)
    dec r0 : bne .g3 : nop
    move r4, r8 : ibt r2, #5 : from r2 : sub r9 : move r5, r0 : bra .g_put : nop
.g3: ; 3=FLIP_H: (dx=5-x, dy=y)
    dec r0 : bne .g4 : nop
    ibt r2, #5 : from r2 : sub r9 : move r4, r0 : move r5, r8 : bra .g_put : nop
.g4: ; 4=FLIP_V: (dx=x, dy=5-y)
    dec r0 : bne .g5 : nop
    move r4, r9 : ibt r2, #5 : from r2 : sub r8 : move r5, r0 : bra .g_put : nop
.g5: ; 5=TRANSPOSE: (dx=y, dy=x)
    move r4, r8 : move r5, r9
.g_put:
    ; dst_idx = r5*6 + r4
    from r5 : add r5 : move r3, r0 ; 2*dy
    add r0 : add r3                ; 6*dy
    add r4
    iwt r2, #!TMP_GRID : add r2
    move r2, r0
    ldb (r1) : inc r1
    stb (r2)

    inc r9 : ibt r0, #6 : from r9 : cmp r0 : bne .gx_lp : nop
    inc r8 : ibt r0, #6 : from r8 : cmp r0 : bne .gy_lp : nop
    bra GsuOpFinishCopy
    nop

; ---- Shift ops 10=SHIFT_R, 11=SHIFT_D (zero-fill) ----
.do_shift:
    lms r1, (!V_SRC_GRID)
    iwt r2, #!TMP_GRID
    ibt r3, #10
    cmp r3
    bne .sh_down
    nop
    ; 10=SHIFT_R: for each row, dst[0]=0, dst[1..5]=src[0..4]
    ibt r8, #6
.sr_row:
    sub r0 : stb (r2) : inc r2
    ibt r12, #5 : move r13, r15
.sr_c:
    ldb (r1) : stb (r2) : inc r1 : loop : inc r2
    inc r1                   ; skip src[5]
    dec r8 : bne .sr_row : nop
    bra GsuOpFinishCopy
    nop
.sh_down:
    ; 11=SHIFT_D: dst[0..5]=0, dst[6..35]=src[0..29]
    sub r0 : ibt r12, #6 : move r13, r15
.sd_z:
    stb (r2) : loop : inc r2
    ibt r12, #30 : move r13, r15
.sd_c:
    ldb (r1) : stb (r2) : inc r1 : loop : inc r2

; ---- Common Tail: Copy TMP_GRID -> V_SRC_GRID (18 words) and return via V_RET1 ----
GsuOpFinishCopy:
    cache
    iwt r1, #!TMP_GRID
    lms r2, (!V_SRC_GRID)
    iwt r12, #18
    move r13, r15
.fc_lp:
    ldw (r1) : stw (r2)
    inc r1 : inc r1 : inc r2
    loop
    inc r2
    lms r15, (!V_RET1)
    nop
GsuBlock9End:

; ============================================================================
; BLOCK 10 ($01:9400): Gravity Ops (6=GRAV_D, 7=GRAV_U, 8=GRAV_L, 9=GRAV_R)
; ============================================================================
org $019400
GsuBlock10Start:
GsuOpGravity:
    cache
    ; Zero TMP_GRID (18 words)
    iwt r1, #!TMP_GRID
    sub r0
    iwt r12, #18
    move r13, r15
.gz_lp:
    stw (r1) : inc r1 : loop : inc r1

    lms r0, (!V_OP_ID)
    ibt r1, #6 : cmp r1 : beq .grav_d : nop
    ibt r1, #7 : cmp r1 : beq .grav_u : nop
    ibt r1, #8 : cmp r1 : beq .grav_l : nop
    iwt r15, #.grav_r
    nop

; 6=GRAV_D: for x=0..5, wy=5 down to 0
.grav_d:
    sub r0 : move r8, r0     ; x = 0..5
.gd_x:
    ibt r3, #30
    lms r1, (!V_SRC_GRID) : from r1 : add r8 : add r3 : move r1, r0 ; &src[5,x]
    iwt r2, #(!TMP_GRID+30) : from r2 : add r8 : move r2, r0         ; &dst[5,x]
    ibt r12, #6 : move r13, r15
.gd_y:
    ldb (r1)
    moves r0, r0 : beq .gd_z : nop
    stb (r2)
    with r2 : sub #6
.gd_z:
    with r1 : sub #6
    loop
    nop
    inc r8 : ibt r0, #6 : from r8 : cmp r0 : bne .gd_x : nop
    iwt r15, #GsuOpFinishCopy : nop

; 7=GRAV_U: for x=0..5, wy=0 up to 5
.grav_u:
    sub r0 : move r8, r0
.gu_x:
    lms r1, (!V_SRC_GRID) : from r1 : add r8 : move r1, r0           ; &src[0,x]
    iwt r2, #!TMP_GRID : from r2 : add r8 : move r2, r0              ; &dst[0,x]
    ibt r12, #6 : move r13, r15
.gu_y:
    ldb (r1)
    moves r0, r0 : beq .gu_z : nop
    stb (r2)
    with r2 : add #6
.gu_z:
    with r1 : add #6
    loop
    nop
    inc r8 : ibt r0, #6 : from r8 : cmp r0 : bne .gu_x : nop
    iwt r15, #GsuOpFinishCopy : nop

; 8=GRAV_L: for y=0..5, wx=0 up to 5
.grav_l:
    lms r1, (!V_SRC_GRID)
    iwt r2, #!TMP_GRID
    ibt r8, #6
.gl_y:
    move r3, r2              ; dst write ptr
    ibt r12, #6 : move r13, r15
.gl_x:
    ldb (r1)
    moves r0, r0 : beq .gl_z : nop
    stb (r3) : inc r3
.gl_z:
    loop
    inc r1
    with r2 : add #6
    dec r8 : bne .gl_y : nop
    iwt r15, #GsuOpFinishCopy : nop

; 9=GRAV_R: for y=0..5, wx=5 down to 0
.grav_r:
    lms r1, (!V_SRC_GRID) : with r1 : add #5 ; &src[0,5]
    iwt r2, #(!TMP_GRID+5)                   ; &dst[0,5]
    ibt r8, #6
.gr_y:
    move r3, r1              ; src read ptr
    move r4, r2              ; dst write ptr
    ibt r12, #6 : move r13, r15
.gr_x:
    ldb (r3)
    moves r0, r0 : beq .gr_z : nop
    stb (r4) : dec r4
.gr_z:
    loop
    dec r3
    with r1 : add #6
    with r2 : add #6
    dec r8 : bne .gr_y : nop
    iwt r15, #GsuOpFinishCopy : nop
GsuBlock10End:

; ============================================================================
; BLOCK 11 ($01:9600): Symmetry & Topology Part 1
;   12=MIRROR_L2R, 13=MIRROR_T2B, 14=FILL_BBOX, 17=TILE_2X2
; ============================================================================
org $019600
GsuBlock11Start:
GsuOpTopo1:
    cache
    lms r0, (!V_OP_ID)
    ibt r1, #12 : cmp r1 : beq .mir_lr : nop
    ibt r1, #13 : cmp r1 : beq .mir_tb : nop
    ibt r1, #14 : cmp r1 : beq .go_fb  : nop
    bra .tile_2x2
    nop
.go_fb:
    iwt r15, #.fill_bbox
    nop

; 12=MIRROR_L2R: for y=0..5, x=0..2: v=src[y,x]; dst[y,x]=v; dst[y,5-x]=v
.mir_lr:
    lms r1, (!V_SRC_GRID)
    iwt r2, #!TMP_GRID
    ibt r8, #6
.mlr_y:
    move r3, r1
    move r4, r2
    from r2 : add #5 : move r5, r0
    ibt r12, #3 : move r13, r15
.mlr_x:
    ldb (r3) : stb (r4) : stb (r5)
    inc r3 : inc r4
    loop
    dec r5
    with r1 : add #6
    with r2 : add #6
    dec r8 : bne .mlr_y : nop
    iwt r15, #GsuOpFinishCopy : nop

; 13=MIRROR_T2B: for y=0..2, x=0..5: v=src[y,x]; dst[y,x]=v; dst[5-y,x]=v
.mir_tb:
    lms r1, (!V_SRC_GRID)
    iwt r2, #!TMP_GRID
    iwt r3, #(!TMP_GRID+30)
    ibt r8, #3
.mtb_y:
    move r4, r2 : move r5, r3
    ibt r12, #6 : move r13, r15
.mtb_x:
    ldb (r1) : stb (r4) : stb (r5)
    inc r1 : inc r4
    loop
    inc r5
    with r2 : add #6
    with r3 : sub #6
    dec r8 : bne .mtb_y : nop
    iwt r15, #GsuOpFinishCopy : nop

; 17=TILE_2X2: dst[y,x] = src[(y%3)*6 + (x%3)]
.tile_2x2:
    iwt r2, #!TMP_GRID
    sub r0 : move r8, r0     ; y = 0..5
.t2_y:
    move r4, r8
    ibt r0, #3 : from r4 : cmp r0 : blt .t2_ry : nop : with r4 : sub #3
.t2_ry:
    ; r5 = &src[ry * 6]
    from r4 : add r4 : move r3, r0 : add r0 : add r3
    lms r1, (!V_SRC_GRID) : add r1 : move r5, r0
    ; Copy 3 cells twice (x=0..2 then x=3..5)!
    move r1, r5 : ldb (r1) : stb (r2) : inc r1 : inc r2
    ldb (r1) : stb (r2) : inc r1 : inc r2
    ldb (r1) : stb (r2) : inc r2
    move r1, r5 : ldb (r1) : stb (r2) : inc r1 : inc r2
    ldb (r1) : stb (r2) : inc r1 : inc r2
    ldb (r1) : stb (r2) : inc r2
    inc r8 : ibt r0, #6 : from r8 : cmp r0 : bne .t2_y : nop
    iwt r15, #GsuOpFinishCopy : nop

; 14=FILL_BBOX: exact bbox + majority color (ties -> lowest ID 1 < 2 < 3)
.fill_bbox:
    ; Zero OP_CNT[0..3]
    iwt r1, #!OP_CNT : sub r0 : stw (r1) : inc r1 : inc r1 : stw (r1)
    ibt r4, #6 : ibt r5, #-1 : ibt r6, #6 : ibt r7, #-1 ; minx,maxx,miny,maxy
    lms r1, (!V_SRC_GRID)
    sub r0 : move r8, r0     ; y
.fb_y1:
    sub r0 : move r9, r0     ; x
.fb_x1:
    ldb (r1) : inc r1
    moves r0, r0 : beq .fb_z1 : nop
    ; cnt[v]++
    iwt r2, #!OP_CNT : add r2 : move r2, r0
    ldb (r2) : inc r0 : stb (r2)
    ; update bbox
    from r9 : cmp r4 : bge .fb1 : nop : move r4, r9
.fb1:
    from r5 : cmp r9 : bge .fb2 : nop : move r5, r9
.fb2:
    from r8 : cmp r6 : bge .fb3 : nop : move r6, r8
.fb3:
    from r7 : cmp r8 : bge .fb_z1 : nop : move r7, r8
.fb_z1:
    inc r9 : ibt r0, #6 : from r9 : cmp r0 : bne .fb_x1 : nop
    inc r8 : ibt r0, #6 : from r8 : cmp r0 : bne .fb_y1 : nop

    ; Empty grid -> zero TMP_GRID
    moves r5, r5 : bpl .fb_pick : nop
    iwt r1, #!TMP_GRID : sub r0 : iwt r12, #18 : move r13, r15
.fb_clr:
    stw (r1) : inc r1 : loop : inc r1
    iwt r15, #GsuOpFinishCopy : nop

.fb_pick:
    ; c_fill = argmax_{c in 1..3} cnt[c] (strict > so 1 < 2 < 3 wins ties)
    iwt r1, #(!OP_CNT+1)
    to r2 : ldb (r1)         ; best_cnt = cnt[1]
    ibt r3, #1               ; best_c = 1
    inc r1 : ldb (r1)        ; cnt[2]
    from r2 : cmp r0 : bge .fb_c3 : nop
    move r2, r0 : ibt r3, #2
.fb_c3:
    inc r1 : ldb (r1)        ; cnt[3]
    from r2 : cmp r0 : bge .fb_fill : nop
    ibt r3, #3
.fb_fill:
    ; r3 = c_fill; fill pass
    lms r1, (!V_SRC_GRID)
    iwt r2, #!TMP_GRID
    sub r0 : move r8, r0     ; y
.fb_y2:
    sub r0 : move r9, r0     ; x
.fb_x2:
    ldb (r1) : inc r1
    moves r0, r0 : bne .fb_st : nop
    from r9 : cmp r4 : blt .fb_st0 : nop
    from r5 : cmp r9 : blt .fb_st0 : nop
    from r8 : cmp r6 : blt .fb_st0 : nop
    from r7 : cmp r8 : blt .fb_st0 : nop
    move r0, r3
    bra .fb_st : nop
.fb_st0:
    sub r0
.fb_st:
    stb (r2) : inc r2
    inc r9 : ibt r0, #6 : from r9 : cmp r0 : bne .fb_x2 : nop
    inc r8 : ibt r0, #6 : from r8 : cmp r0 : bne .fb_y2 : nop
    iwt r15, #GsuOpFinishCopy : nop
GsuBlock11End:

; ============================================================================
; BLOCK 12 ($01:9800): Topology Part 2 (15=OUTLINE, 16=HOLLOW_INNER)
;                      + All 9 Color LUT Ops (18..26)
; ============================================================================
org $019800
GsuBlock12Start:
GsuOpTopo2AndColor:
    cache
    lms r0, (!V_OP_ID)
    ibt r1, #15 : cmp r1 : beq .op_outline : nop
    ibt r1, #16 : cmp r1 : beq .go_hollow  : nop
    iwt r15, #.op_color
    nop
.go_hollow:
    iwt r15, #.op_hollow
    nop

; 15=OUTLINE: keep non-zero; else halo from max 4-neighbor m (0->0, 1->2, 2->3, 3->1)
.op_outline:
    lms r1, (!V_SRC_GRID)
    iwt r2, #!TMP_GRID
    sub r0 : move r8, r0     ; y = 0..5
.ol_y:
    sub r0 : move r9, r0     ; x = 0..5
.ol_x:
    ldb (r1)
    moves r0, r0 : bne .ol_st : nop
    sub r0 : move r4, r0     ; m = 0
    ; up (y > 0): *(r1 - 6)
    moves r8, r8 : beq .ol_dn : nop
    from r1 : sub #6 : ldb (r0)
    from r4 : cmp r0 : bge .ol_dn : nop : move r4, r0
.ol_dn:
    ibt r3, #5 : from r8 : cmp r3 : beq .ol_lt : nop
    from r1 : add #6 : ldb (r0)
    from r4 : cmp r0 : bge .ol_lt : nop : move r4, r0
.ol_lt:
    moves r9, r9 : beq .ol_rt : nop
    from r1 : sub #1 : ldb (r0)
    from r4 : cmp r0 : bge .ol_rt : nop : move r4, r0
.ol_rt:
    ibt r3, #5 : from r9 : cmp r3 : beq .ol_map : nop
    from r1 : add #1 : ldb (r0)
    from r4 : cmp r0 : bge .ol_map : nop : move r4, r0
.ol_map:
    moves r0, r4 : beq .ol_st : nop
    ibt r3, #3 : cmp r3 : bne .ol_inc : nop
    ibt r0, #1 : bra .ol_st : nop
.ol_inc:
    inc r0
.ol_st:
    stb (r2) : inc r1 : inc r2
    inc r9 : ibt r0, #6 : from r9 : cmp r0 : beq .ol_nx_y : nop : iwt r15, #.ol_x : nop
.ol_nx_y:
    inc r8 : ibt r0, #6 : from r8 : cmp r0 : beq .ol_fin : nop : iwt r15, #.ol_y : nop
.ol_fin:
    iwt r15, #GsuOpFinishCopy : nop

; 16=HOLLOW_INNER: zero src[y,x] if 1<=x,y<=4 and src!=0 and all 4 neighbors !=0
.op_hollow:
    lms r1, (!V_SRC_GRID)
    iwt r2, #!TMP_GRID
    sub r0 : move r8, r0     ; y = 0..5
.hl_y:
    sub r0 : move r9, r0     ; x = 0..5
.hl_x:
    ldb (r1) : move r4, r0   ; default dst = src[y,x]
    moves r4, r4 : beq .hl_st : nop
    moves r8, r8 : beq .hl_st : nop
    ibt r3, #5 : from r8 : cmp r3 : beq .hl_st : nop
    moves r9, r9 : beq .hl_st : nop
    from r9 : cmp r3 : beq .hl_st : nop
    ; Check all 4 neighbors non-zero
    from r1 : sub #6 : ldb (r0) : moves r0, r0 : beq .hl_st : nop
    from r1 : add #6 : ldb (r0) : moves r0, r0 : beq .hl_st : nop
    from r1 : sub #1 : ldb (r0) : moves r0, r0 : beq .hl_st : nop
    from r1 : add #1 : ldb (r0) : moves r0, r0 : beq .hl_st : nop
    sub r0 : move r4, r0
.hl_st:
    from r4 : stb (r2) : inc r1 : inc r2
    inc r9 : ibt r0, #6 : from r9 : cmp r0 : bne .hl_x : nop
    inc r8 : ibt r0, #6 : from r8 : cmp r0 : bne .hl_y : nop
    iwt r15, #GsuOpFinishCopy : nop

; 18..26: 9 Color LUT ops packed as 4 x 2-bit entries (m0 | m1<<2 | m2<<4 | m3<<6)
.op_color:
    ibt r1, #18 : sub r1     ; idx = 0..8
    moves r0, r0 : bne .c1 : nop : iwt r4, #$00D8 : bra .c_unp : nop ; 18 SWAP_1_2 [0,2,1,3]
.c1: dec r0 : bne .c2 : nop : iwt r4, #$00B4 : bra .c_unp : nop      ; 19 SWAP_2_3 [0,1,3,2]
.c2: dec r0 : bne .c3 : nop : iwt r4, #$006C : bra .c_unp : nop      ; 20 SWAP_1_3 [0,3,2,1]
.c3: dec r0 : bne .c4 : nop : iwt r4, #$00E8 : bra .c_unp : nop      ; 21 C1_TO_C2 [0,2,2,3]
.c4: dec r0 : bne .c5 : nop : iwt r4, #$00F4 : bra .c_unp : nop      ; 22 C2_TO_C3 [0,1,3,3]
.c5: dec r0 : bne .c6 : nop : iwt r4, #$0064 : bra .c_unp : nop      ; 23 C3_TO_C1 [0,1,2,1]
.c6: dec r0 : bne .c7 : nop : iwt r4, #$00E0 : bra .c_unp : nop      ; 24 DEL_C1   [0,0,2,3]
.c7: dec r0 : bne .c8 : nop : iwt r4, #$00C4 : bra .c_unp : nop      ; 25 DEL_C2   [0,1,0,3]
.c8: iwt r4, #$0001                                                  ; 26 INVERT_BG[1,0,0,0]

.c_unp:
    iwt r1, #!OP_CNT
    ibt r12, #4 : move r13, r15
.cu_lp:
    from r4 : and #3 : stb (r1)
    with r4 : lsr : with r4 : lsr
    loop
    inc r1

    lms r1, (!V_SRC_GRID)
    iwt r2, #!TMP_GRID
    iwt r3, #!OP_CNT
    ibt r12, #36 : move r13, r15
.cl_lp:
    ldb (r1) : add r3 : ldb (r0)
    stb (r2) : inc r1
    loop
    inc r2
    iwt r15, #GsuOpFinishCopy : nop
GsuBlock12End:
