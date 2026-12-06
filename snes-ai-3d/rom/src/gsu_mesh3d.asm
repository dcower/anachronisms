; ============================================================================
; SNES SuperFX (GSU-2 @ 21.47 MHz) AI 3D Star-Fox Mesh Coder (M3D1 v1)
; ============================================================================
; Implements snes-ai-3d/ml/SPEC.md bit-for-bit on genuine 1993 SuperFX GSU-2
; hardware in ONE single ROM bank (ROMB = $41, 47,508 B) and 64 KB SRAM:
;
;   V_CMD = 0: Engine A LLM Init (zero h[3][96], Galois LFSR, prompt 52..57)
;   V_CMD = 1: Engine A LLM Step 1 Token (3-layer 1.58-bit MinGRU + ReLU FFN
;              + Top-8 UMULT+HIB sampler -> appends to PROG_BUF)
;   V_CMD = 2: Engine B Mesh Compile (executes 52-opcode 3D CSG bytecode in
;              PROG_BUF -> compiles up to 160 Q2.14 verts & 160 flat-shaded
;              triangles with outward unit normals into Cart SRAM!)
;   V_CMD = 3: Engine C 3D Render (STW zero-clear FB, FMULT camera matrix
;              R(yaw,pitch), object-space Lambertian light L_model, INV_Z_LUT
;              projection, 32-bit backface cull, 256-bucket painter sort,
;              division-free Q10.6 FMULT;ROL scanline triangle fill or
;              Bresenham wireframe via hardware PLOT + RPIX!)
;   V_CMD = 4: Clear Mode 3 FB to 0 (fast STW zero-clear)
; ============================================================================

; ---- Cart SRAM Mailbox ($70:0000..$70:003E, RAMBR = $00) ----
!V_CMD        = $0000    ; 0=LLM_INIT, 1=LLM_STEP, 2=COMPILE, 3=RENDER, 4=CLR_FB
!V_PROMPT     = $0002    ; uint16 prompt_id (0..5)
!V_SEED       = $0004    ; uint16 seed (0..65535)
!V_YAW        = $0006    ; uint16 yaw_idx (0..255)
!V_PITCH      = $0008    ; uint16 pitch_idx (0..255)
!V_CAMDIST    = $000A    ; uint16 cam_dist Q3.13 (default 20480)
!V_WIREFRAME  = $000C    ; uint16 0=solid Lambertian, 1=wireframe
!V_STEP       = $000E    ; uint16 current LLM token step (0..48)
!V_CUR_TOK    = $0010    ; uint16 current LLM input token (0..57)
!V_LAST_TOK   = $0012    ; uint16 last emitted LLM token (0..51)
!V_RNG        = $0014    ; uint16 Galois LFSR state
!V_PROG_LEN   = $0016    ; uint16 generated program length (0..48)
!V_LLM_DONE   = $0018    ; uint16 0=generating, 1=HALT emitted
!V_NVERTS     = $001A    ; uint16 compiled vertex count (0..160)
!V_NTRIS      = $001C    ; uint16 compiled triangle count (0..160)
!V_VM_STEPS   = $001E    ; uint16 executed compiler VM steps (0..256)
!V_VIS_TRIS   = $0020    ; uint16 visible front-facing triangles this frame

; ---- Engine A Internal Scratch ($0022..$0040) ----
!V_RET        = $0022
!V_LAYER      = $0024
!V_LBASE      = $0026
!V_HL_PTR     = $0028
!V_M_ROWS     = $002A
!V_WPTR       = $002C
!V_INPTR      = $002E
!V_OUTPTR     = $0030
!V_MODE       = $0032
!V_ROW_LEFT   = $0034
!V_BPTR       = $0036
!V_WCUR       = $0038
!V_V_IDX      = $003A
!V_RET2       = $003C

; ---- Engine B Compiler State & Scratch ($0040..$007E) ----
!V_PX         = $0040    ; int16 cursor px (-96..96)
!V_PY         = $0042    ; int16 cursor py (-96..96)
!V_PZ         = $0044    ; int16 cursor pz (-96..96)
!V_SX         = $0046    ; int16 cursor sx (2..48)
!V_SY         = $0048    ; int16 cursor sy (2..48)
!V_SZ         = $004A    ; int16 cursor sz (2..48)
!V_ROTY       = $004C    ; uint16 rot_y (0..23)
!V_MIRX       = $004E    ; uint16 mirror_x (0..1)
!V_MATID      = $0050    ; uint16 mat_id (0..5)
!V_SP         = $0052    ; uint16 stack pointer (0..4)
!V_LOOP_ACT   = $0054    ; uint16 loop_active (0..1)
!V_LOOP_PC    = $0056    ; uint16 loop_start_pc
!V_LOOP_REM   = $0058    ; uint16 loop_rem
!V_PC         = $005A    ; uint16 compiler pc
!V_CUR_OP     = $005C    ; uint16 current opcode
!V_MIR_PASS   = $005E    ; uint16 0=normal, 1=mirrored
!V_RC         = $0060    ; int16 RY_COS[rot_y]
!V_RS         = $0062    ; int16 RY_SIN[rot_y]
!V_BASE_V     = $0064    ; uint16 base_v
!V_PRIM_NV    = $0066    ; uint16 nv
!V_PRIM_NT    = $0068    ; uint16 nt
!V_V_PTR      = $006A    ; uint16 write ptr into MESH_VERTS
!V_T_PTR      = $006C    ; uint16 write ptr into MESH_TRIS
!V_DX         = $006E    ; int16 scratch dx
!V_DY         = $0070    ; int16 scratch dy
!V_DZ         = $0072    ; int16 scratch dz
!V_PRIM_ID    = $0074    ; uint16 active prim_id (0..6)

; ---- Engine C 3D Renderer Scratch ($0080..$00DC) ----
!V_R00        = $0080
!V_R02        = $0082
!V_R10        = $0084
!V_R11        = $0086
!V_R12        = $0088
!V_R20        = $008A
!V_R21        = $008C
!V_R22        = $008E
!V_LX         = $0090    ; int16 object-space light L_model (-127..127)
!V_LY         = $0092
!V_LZ         = $0094
!V_CAM_REL    = $0096    ; cam_dist - 8192
!V_TRI_IDX    = $0098
!V_TRI_PTR    = $009A
!V_SX0        = $009C
!V_SY0        = $009E
!V_SZ0        = $00A0
!V_SX1        = $00A2
!V_SY1        = $00A4
!V_SZ1        = $00A6
!V_SX2        = $00A8
!V_SY2        = $00AA
!V_SZ2        = $00AC
!V_BUCKET     = $00AE
!V_CUR_T      = $00B0
!V_XA_Q6      = $00B2
!V_DA_Q6      = $00B4
!V_XB_Q6      = $00B6
!V_DB_Q6      = $00B8
!V_Y_CUR      = $00BA
!V_Y_END      = $00BC
!V_W_X0       = $00BE
!V_W_Y0       = $00C0
!V_W_X1       = $00C2
!V_W_Y1       = $00C4
!V_W_DX       = $00C6
!V_W_DY       = $00C8
!V_W_SX       = $00CA
!V_W_SY       = $00CC
!V_W_ERR      = $00CE

; ---- Cart SRAM Buffers ($70:0100..$70:68FF, < 27 KB of 64 KB SRAM!) ----
!PROG_BUF     = $0100    ; 48 B: generated 3D bytecode (0..51)
!COMP_STACK   = $0140    ; 72 B: 4 x 18 B (px,py,pz,sx,sy,sz,rot_y,mirror_x,mat_id)
!BUCKET_HEAD  = $0200    ; 512 B: 256 x int16 (-1 = empty)
!FB_BASE      = $0400    ; 20,480 B: SCBR=$01 160x128 8bpp Mode 3 hardware PLOT FB

!LLM_H        = $5400    ; 288 B: h[3][96] int8
!LLM_X        = $5520    ; 96 B:  x[96] int8
!LLM_TMP      = $5580    ; 96 B:  tmp[96] / z_pre[96] int8
!LLM_ZTMP     = $55E0    ; 96 B:  h_pre[96] int8
!TOP_IDX      = $5640    ; 16 B:  8 x int16
!TOP_VAL      = $5650    ; 16 B:  8 x int16
!TOP_W        = $5660    ; 16 B:  8 x int16
!LLM_LOGITS   = $5680    ; 52 B:  logits[52] int8

!MESH_VERTS   = $5800    ; 960 B:  160 x 6 B (int16 x, y, z Q2.14)
!MESH_TRIS    = $5C00    ; 1,280 B: 160 x 8 B (u8 v0,v1,v2,mat; i8 nx,ny,nz; u8 0)
!PROJ_VERTS   = $6100    ; 1,280 B: 160 x 8 B (int16 sx, sy, sz, pad)
!TRI_COL      = $6600    ; 160 B:  uint8 tri_col[160]
!TRI_NEXT     = $6700    ; 320 B:  int16 tri_next[160]

; ---- Bank $41 M3D1 v1 Fixed Offsets (SPEC.md §7.2) ----
!M3D1_BANK    = $41
!OFF_SIGMOID  = $0100    ; 256 B uint8
!OFF_TANH     = $0200    ; 256 B int8
!OFF_EXP      = $0300    ; 256 B uint8
!OFF_SIN_LUT  = $0400    ; 512 B int16
!OFF_INV_Z    = $0600    ; 512 B int16
!OFF_INV_DY   = $0800    ; 512 B int16
!OFF_RY_COS   = $0A00    ; 24 B int8
!OFF_RY_SIN   = $0A18    ; 24 B int8
!OFF_PRIMS    = $0A30    ; 14 B uint16 offsets + 566 B prim data
!OFF_EMB      = $1200    ; 5,568 B int8 (58 x 96)
!OFF_LAYERS   = $27C0    ; 36,030 B (3 x 12,010 B)
!OFF_LM_HEAD  = $B47E    ; 1,302 B (52 x 96 ternary block)

macro gsu_call(target)
    iwt r11, #?ret
    iwt r15, #<target>
    nop
?ret:
endmacro

; ============================================================================
; BLOCK 0 ($01:8000): Entry Dispatch + LLM Init (CMD=0) + Clear FB (CMD=4)
; ============================================================================
org $018000
arch superfx

GsuBlock0Start:
GsuEntry:
    cache
    ibt r0, #$00
    ramb                     ; RAMBR = $00 (64 KB single-bank SRAM)
    ibt r0, #!M3D1_BANK
    romb                     ; ROMBR = $41 (entire M3D1 v1 binary!)
    ibt r0, #$01
    cmode                    ; POR = $01 (normal solid plot)

    lms r0, (!V_CMD)
    moves r0, r0
    beq GsuLlmInit
    dec r0
    beq .go_llm_step
    dec r0
    beq .go_compile
    dec r0
    beq .go_render
    nop
    ; V_CMD == 4: Fast STW zero-clear 20,480 B Mode 3 framebuffer -> STOP
    ibt r0, #$00
    iwt r3, #!FB_BASE
    iwt r12, #2560
    move r13, r15
.clr_fb4:
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    loop
    nop
    stop
    nop

.go_llm_step:
    iwt r15, #GsuLlmStep
    nop
.go_compile:
    iwt r15, #GsuCompileMesh
    nop
.go_render:
    iwt r15, #GsuRender3D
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

    ; 3. tok = 52 + prompt, step = 0, prog_len = 0, llm_done = 0
    lms r0, (!V_PROMPT)
    iwt r1, #52
    add r1
    sms (!V_CUR_TOK), r0
    sub r0
    sms (!V_STEP), r0
    sms (!V_PROG_LEN), r0
    sms (!V_LLM_DONE), r0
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
    ; Check forced HALT at step == 47 (SPEC.md §6: do NOT run forward or advance rng!)
    lms r0, (!V_STEP)
    iwt r1, #47
    cmp r1
    bne .run_fwd
    nop
    iwt r2, #(!PROG_BUF+47)
    ibt r0, #51              ; HALT = 51
    stb (r2)
    sms (!V_LAST_TOK), r0
    ibt r0, #48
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
    ; 3. logits[0..51] = LM_HEAD(x) (M=52, mode=0 plain)
    ibt r0, #52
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
    getbh                    ; r0 = mult_q15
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
; BLOCK 4 ($01:8800): Top-8 Division-Free Sampler (M_out=52, min_len=16, HALT=51)
; ============================================================================
org $018800
GsuBlock4Start:
GsuSampleTop8:
    cache
    ; 1. If step < 16 mask HALT (51) = -128
    lms r2, (!V_STEP)
    ibt r3, #16
    from r2 : cmp r3
    bge .no_mhalt
    nop
    iwt r1, #(!LLM_LOGITS+51)
    ibt r0, #$80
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

    ; 3. Insert v = 0..51 into descending Top-8 (strict >)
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
    cmp r4                   ; TOP_VAL[p] < lv?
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
    ibt r1, #52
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
    from r4 : cmp r5         ; thresh < acc?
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
    move r4, r0              ; r4 = next_tok (0..51)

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

    ibt r2, #51              ; HALT = 51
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
; BLOCK 5 ($01:8A00): Engine B 3D Mesh Compiler Init + Main Opcode Dispatch
; ============================================================================
org $018A00
GsuBlock5Start:
GsuCompileMesh:
    cache
    ; Reset compiler cursor, stack, loop, and mesh buffer counters
    sub r0
    sms (!V_PX), r0
    sms (!V_PY), r0
    sms (!V_PZ), r0
    sms (!V_ROTY), r0
    sms (!V_MIRX), r0
    sms (!V_MATID), r0
    sms (!V_SP), r0
    sms (!V_LOOP_ACT), r0
    sms (!V_LOOP_PC), r0
    sms (!V_LOOP_REM), r0
    sms (!V_PC), r0
    sms (!V_VM_STEPS), r0
    sms (!V_NVERTS), r0
    sms (!V_NTRIS), r0
    ibt r0, #12
    sms (!V_SX), r0
    sms (!V_SY), r0
    sms (!V_SZ), r0
    iwt r0, #!MESH_VERTS
    sms (!V_V_PTR), r0
    iwt r0, #!MESH_TRIS
    sms (!V_T_PTR), r0

GsuCompLoop:
    cache
    ; Check pc < prog_len and vm_steps < 256
    lms r1, (!V_PC)
    lms r2, (!V_PROG_LEN)
    from r1 : cmp r2
    bge .comp_halt
    nop
    lms r0, (!V_VM_STEPS)
    iwt r2, #256
    cmp r2
    bge .comp_halt
    nop
    inc r0
    sms (!V_VM_STEPS), r0

    ; Fetch op = PROG_BUF[pc]
    iwt r2, #!PROG_BUF
    from r2 : add r1
    ldb (r0)
    lob
    sms (!V_CUR_OP), r0

    ; 0..6: 3D Primitives!
    ibt r1, #7
    cmp r1
    blt .do_prim
    nop
    ; 7..24: Translate X/Y/Z
    ibt r1, #25
    cmp r1
    bge .not_trans
    nop
    iwt r15, #.do_trans
    nop
.not_trans:
    ; 25..33: Scale ops
    ibt r1, #34
    cmp r1
    blt .go_scale
    nop
    ; 34: MIRROR_ON
    beq .do_miron
    nop
    ; 35: MIRROR_OFF
    ibt r1, #35
    cmp r1
    beq .do_miroff
    nop
    ; 36..43: ROT_Y / REP / PUSH / POP -> Block 6
    ibt r1, #44
    cmp r1
    blt .go_blk6
    nop
    ; 44: HOME
    beq .do_home
    nop
    ; 45..50: MAT_0..MAT_5
    ibt r1, #51
    cmp r1
    blt .do_mat
    nop
    ; 51: HALT (or invalid)
    beq .comp_halt
    nop
    iwt r15, #GsuCompNextPc
    nop

.comp_halt:
    stop
    nop

.go_scale:
    iwt r15, #GsuCompScale
    nop
.go_blk6:
    iwt r15, #GsuCompRotLoopStack
    nop

.do_miron:
    ibt r0, #1
    sms (!V_MIRX), r0
    iwt r15, #GsuCompNextPc
    nop
.do_miroff:
    sub r0
    sms (!V_MIRX), r0
    iwt r15, #GsuCompNextPc
    nop

.do_home:
    sub r0
    sms (!V_PX), r0
    sms (!V_PY), r0
    sms (!V_PZ), r0
    sms (!V_ROTY), r0
    sms (!V_MIRX), r0
    ibt r0, #12
    sms (!V_SX), r0
    sms (!V_SY), r0
    sms (!V_SZ), r0
    iwt r15, #GsuCompNextPc
    nop

.do_mat:
    iwt r1, #45
    sub r1
    sms (!V_MATID), r0
    iwt r15, #GsuCompNextPc
    nop

.do_prim:
    sms (!V_PRIM_ID), r0
    sub r0
    sms (!V_MIR_PASS), r0
    %gsu_call(GsuEmitPrimCopy)
    lms r0, (!V_MIRX)
    moves r0, r0
    beq .prim_done
    nop
    ibt r0, #1
    sms (!V_MIR_PASS), r0
    %gsu_call(GsuEmitPrimCopy)
.prim_done:
    iwt r15, #GsuCompNextPc
    nop

.do_trans:
    ; op in 7..24: axis = (op - 7) / 6 (0=X,1=Y,2=Z), idx = (op - 7) % 6
    sub #7
    ibt r2, #!V_PX
    ibt r1, #6
    cmp r1
    blt .tr_have
    nop
    sub #6
    inc r2 : inc r2          ; !V_PY
    cmp r1
    blt .tr_have
    nop
    sub #6
    inc r2 : inc r2          ; !V_PZ
.tr_have:
    ; r0 = idx (0..5): 0:+4, 1:+12, 2:+24, 3:-4, 4:-12, 5:-24
    ibt r3, #4
    moves r0, r0
    beq .tr_apply
    dec r0
    bne .tr_n1
    nop
    ibt r3, #12
    bra .tr_apply
    nop
.tr_n1:
    dec r0
    bne .tr_n2
    nop
    ibt r3, #24
    bra .tr_apply
    nop
.tr_n2:
    dec r0
    bne .tr_n3
    nop
    ibt r3, #-4
    bra .tr_apply
    nop
.tr_n3:
    dec r0
    bne .tr_n4
    nop
    ibt r3, #-12
    bra .tr_apply
    nop
.tr_n4:
    ibt r3, #-24
.tr_apply:
    ldw (r2)
    add r3
    ; Clamp to [-96, +96]
    ibt r1, #96
    cmp r1
    blt .tr_lo
    nop
    move r0, r1
.tr_lo:
    ibt r1, #-96
    cmp r1
    bge .tr_st
    nop
    move r0, r1
.tr_st:
    stw (r2)

GsuCompNextPc:
    lms r0, (!V_PC)
    inc r0
    sms (!V_PC), r0
    iwt r15, #GsuCompLoop
    nop
GsuBlock5End:

; ============================================================================
; BLOCK 6 ($01:8C00): Engine B Scale, Orbit ROT_Y, REP_4/6, END_REP, PUSH/POP
; ============================================================================
org $018C00
GsuBlock6Start:
GsuCompScale:
    cache
    lms r0, (!V_CUR_OP)
    iwt r1, #25
    sub r1                   ; 0..8
    beq .sc_wide
    dec r0 : beq .sc_narrow
    dec r0 : beq .sc_tall
    dec r0 : beq .sc_flat
    dec r0 : beq .sc_long
    dec r0 : beq .sc_short
    dec r0 : beq .sc_big
    dec r0 : beq .sc_small
    nop
    ; 33: SC_RESET
    ibt r0, #12
    sms (!V_SX), r0 : sms (!V_SY), r0 : sms (!V_SZ), r0
    iwt r15, #GsuCompNextPc
    nop

.sc_wide:
    ibt r2, #!V_SX : bra .sc_add8 : nop
.sc_tall:
    ibt r2, #!V_SY : bra .sc_add8 : nop
.sc_long:
    ibt r2, #!V_SZ
.sc_add8:
    ldw (r2) : add #8
    ibt r1, #48 : cmp r1 : blt .sc_st : nop : move r0, r1
.sc_st:
    stw (r2) : iwt r15, #GsuCompNextPc : nop

.sc_narrow:
    ibt r2, #!V_SX : bra .sc_half : nop
.sc_flat:
    ibt r2, #!V_SY : bra .sc_half : nop
.sc_short:
    ibt r2, #!V_SZ
.sc_half:
    ldw (r2) : lsr
    ibt r1, #2 : cmp r1 : bge .sc_st : nop : move r0, r1
    bra .sc_st : nop

.sc_big:
    ibt r2, #!V_SX : ibt r3, #6 : bra .sc_all : nop
.sc_small:
    ibt r2, #!V_SX : ibt r3, #-4
.sc_all:
    ibt r12, #3
    move r13, r15
.sc_all_lp:
    ldw (r2) : add r3
    ibt r1, #48 : cmp r1 : blt .sa_lo : nop : move r0, r1
.sa_lo:
    ibt r1, #2 : cmp r1 : bge .sa_st : nop : move r0, r1
.sa_st:
    stw (r2) : inc r2
    loop
    inc r2
    iwt r15, #GsuCompNextPc
    nop

GsuCompRotLoopStack:
    cache
    lms r0, (!V_CUR_OP)
    iwt r1, #36
    sub r1                   ; 0=ROT45,1=ROT60,2=ROT90,3=REP4,4=REP6,5=ENDR,6=PUSH,7=POP
    beq .rot45
    dec r0 : beq .rot60
    dec r0 : beq .go_rot90
    dec r0 : beq .go_rep4
    dec r0 : beq .go_rep6
    dec r0 : beq .go_endrep
    dec r0 : beq .do_push
    nop
    ; POP
    lms r0, (!V_SP)
    moves r0, r0
    beq .b6_ret
    nop
    dec r0
    sms (!V_SP), r0
    ibt r6, #18 : mult r6
    iwt r1, #!COMP_STACK : to r2 : add r1
    ibt r3, #!V_PX
    ibt r12, #9 : move r13, r15
.pop_lp:
    ldw (r2) : stw (r3)
    inc r2 : inc r2 : inc r3
    loop
    inc r3
.b6_ret:
    iwt r15, #GsuCompNextPc
    nop

.go_rot90:  iwt r15, #.rot90 : nop
.go_rep4:   iwt r15, #.rep4 : nop
.go_rep6:   iwt r15, #.rep6 : nop
.go_endrep: iwt r15, #.endrep : nop

.do_push:
    lms r0, (!V_SP)
    ibt r1, #4 : cmp r1 : bge .b6_ret
    nop
    move r4, r0
    inc r0 : sms (!V_SP), r0
    ibt r6, #18 : from r4 : mult r6
    iwt r1, #!COMP_STACK : to r2 : add r1
    ibt r3, #!V_PX
    ibt r12, #9 : move r13, r15
.psh_lp:
    ldw (r3) : stw (r2)
    inc r3 : inc r3 : inc r2
    loop
    inc r2
    iwt r15, #GsuCompNextPc
    nop

.rot45:
    ibt r4, #45 : ibt r5, #45 : ibt r7, #3 : bra .rot_gen : nop
.rot60:
    ibt r4, #32 : ibt r5, #55 : ibt r7, #4
.rot_gen:
    lms r8, (!V_PX)
    lms r9, (!V_PZ)
    from r8 : mult r4 : move r1, r0
    from r9 : mult r5 : add r1
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    ibt r1, #96 : cmp r1 : blt .rx_lo : nop : move r0, r1
.rx_lo:
    ibt r1, #-96 : cmp r1 : bge .rx_ok : nop : move r0, r1
.rx_ok:
    move r10, r0
    from r9 : mult r4 : move r1, r0
    from r8 : mult r5 : from r1 : sub r0
    iwt r1, #32 : add r1
    asr : asr : asr : asr : asr : asr
    ibt r1, #96 : cmp r1 : blt .rz_lo : nop : move r0, r1
.rz_lo:
    ibt r1, #-96 : cmp r1 : bge .rz_ok : nop : move r0, r1
.rz_ok:
    sms (!V_PZ), r0
    sms (!V_PX), r10
    bra .add_roty
    nop

.rot90:
    lms r1, (!V_PX)
    lms r2, (!V_PZ)
    sms (!V_PX), r2
    sub r0 : sub r1
    sms (!V_PZ), r0
    ibt r7, #6
.add_roty:
    lms r0, (!V_ROTY)
    add r7
    ibt r1, #24 : cmp r1 : blt .ry_ok : nop : sub r1
.ry_ok:
    sms (!V_ROTY), r0
    iwt r15, #GsuCompNextPc
    nop

.rep4:
    ibt r3, #4 : bra .do_rep : nop
.rep6:
    ibt r3, #6
.do_rep:
    lms r0, (!V_LOOP_ACT)
    moves r0, r0 : bne .b6_ret2 : nop
    ibt r0, #1 : sms (!V_LOOP_ACT), r0
    lms r0, (!V_PC) : inc r0 : sms (!V_LOOP_PC), r0
    sms (!V_LOOP_REM), r3
.b6_ret2:
    iwt r15, #GsuCompNextPc
    nop

.endrep:
    lms r0, (!V_LOOP_ACT)
    moves r0, r0 : beq .b6_ret2 : nop
    lms r0, (!V_LOOP_REM) : dec r0
    sms (!V_LOOP_REM), r0
    beq .endrep_done
    nop
    lms r0, (!V_LOOP_PC)
    sms (!V_PC), r0
    iwt r15, #GsuCompLoop
    nop
.endrep_done:
    sub r0 : sms (!V_LOOP_ACT), r0
    iwt r15, #GsuCompNextPc
    nop
GsuBlock6End:

; ============================================================================
; BLOCK 7 ($01:8E00): Engine B EmitPrimCopy (Table-Driven Verts & Tris)
; ============================================================================
org $018E00
GsuBlock7Start:
GsuEmitPrimCopy:
    cache
    sms (!V_RET), r11

    ; Fetch prim_ptr = uint16 at OFF_PRIMS + prim_id * 2
    lms r0, (!V_PRIM_ID)
    add r0
    iwt r1, #!OFF_PRIMS
    to r14 : add r1
    getb : inc r14
    getbh
    move r14, r0             ; r14 -> [nv, nt, verts..., tris...]

    to r1 : getb : inc r14   ; r1 = nv
    to r2 : getb : inc r14   ; r2 = nt
    sms (!V_PRIM_NV), r1
    sms (!V_PRIM_NT), r2

    ; Capacity guard: n_verts + nv <= 160 and n_tris + nt <= 160
    lms r3, (!V_NVERTS)
    sms (!V_BASE_V), r3
    from r3 : add r1
    iwt r4, #161
    cmp r4
    blt .cap_v_ok
    nop
    lms r15, (!V_RET)
    nop
.cap_v_ok:
    lms r3, (!V_NTRIS)
    from r3 : add r2
    cmp r4
    blt .cap_t_ok
    nop
    lms r15, (!V_RET)
    nop
.cap_t_ok:

    ; Save ROM stream pointer r14 in r10, fetch rc=RY_COS[rot_y], rs=RY_SIN[rot_y]
    move r10, r14
    lms r1, (!V_ROTY)
    iwt r2, #!OFF_RY_COS
    from r2 : to r14 : add r1
    getbs
    sms (!V_RC), r0
    iwt r2, #!OFF_RY_SIN
    from r2 : to r14 : add r1
    getbs
    sms (!V_RS), r0
    move r14, r10

    ; ---- Emit nv vertices ----
    lms r9, (!V_V_PTR)
    lms r12, (!V_PRIM_NV)
.v_emit_lp:
    ; dx = clamp_i8((lx * sx) >> 4)  [lx in -16..16, sx in 2..48 -> fits -48..48]
    getbs : inc r14
    lms r1, (!V_SX) : mult r1
    asr : asr : asr : asr
    move r7, r0              ; r7 = dx

    getbs : inc r14
    lms r1, (!V_SY) : mult r1
    asr : asr : asr : asr
    sms (!V_DY), r0

    getbs : inc r14
    lms r1, (!V_SZ) : mult r1
    asr : asr : asr : asr
    move r8, r0              ; r8 = dz

    ; rx = (dx * rc + dz * rs) >> 6
    lms r5, (!V_RC)
    lms r6, (!V_RS)
    from r7 : mult r5 : move r1, r0
    from r8 : mult r6 : add r1
    asr : asr : asr : asr : asr : asr
    lms r1, (!V_PX) : add r1
    iwt r2, #127 : cmp r2 : blt .wx_lo : nop : move r0, r2
.wx_lo:
    iwt r2, #-127 : cmp r2 : bge .wx_ok : nop : move r0, r2
.wx_ok:
    lms r1, (!V_MIR_PASS)
    moves r1, r1 : beq .wx_nomir : nop
    move r1, r0 : sub r0 : sub r1      ; wx = -wx
.wx_nomir:
    lob : swap : asr                   ; exact signed wx << 7 (Q2.14)!
    stw (r9) : inc r9 : inc r9

    ; wy = clamp_i8(py + dy) << 7
    lms r0, (!V_DY)
    lms r1, (!V_PY) : add r1
    iwt r2, #127 : cmp r2 : blt .wy_lo : nop : move r0, r2
.wy_lo:
    iwt r2, #-127 : cmp r2 : bge .wy_ok : nop : move r0, r2
.wy_ok:
    lob : swap : asr
    stw (r9) : inc r9 : inc r9

    ; rz = (-dx * rs + dz * rc) >> 6; wz = clamp_i8(pz + rz) << 7
    from r8 : mult r5 : move r1, r0    ; dz * rc
    from r7 : mult r6 : from r1 : sub r0 ; dz*rc - dx*rs
    asr : asr : asr : asr : asr : asr
    lms r1, (!V_PZ) : add r1
    iwt r2, #127 : cmp r2 : blt .wz_lo : nop : move r0, r2
.wz_lo:
    iwt r2, #-127 : cmp r2 : bge .wz_ok : nop : move r0, r2
.wz_ok:
    lob : swap : asr
    stw (r9) : inc r9 : inc r9

    dec r12
    beq .v_emit_done
    nop
    iwt r15, #.v_emit_lp
    nop

.v_emit_done:
    sms (!V_V_PTR), r9
    lms r0, (!V_NVERTS)
    lms r1, (!V_PRIM_NV)
    add r1
    sms (!V_NVERTS), r0

    ; ---- Emit nt triangles ----
    lms r9, (!V_T_PTR)
    lms r10, (!V_BASE_V)
    lms r5, (!V_RC)
    lms r6, (!V_RS)
    lms r12, (!V_PRIM_NT)
.t_emit_lp:
    to r1 : getb : inc r14             ; i0
    to r2 : getb : inc r14             ; i1
    to r3 : getb : inc r14             ; i2
    to r7 : getbs : inc r14            ; tnx
    to r8 : getbs : inc r14            ; tny
    to r4 : getbs : inc r14            ; tnz

    ; Store v0, v1, v2 (swapped v1<->v2 if mirrored!), mat_id
    from r1 : add r10 : stb (r9) : inc r9
    lms r0, (!V_MIR_PASS)
    moves r0, r0 : bne .t_mir_idx : nop
    from r2 : add r10 : stb (r9) : inc r9
    from r3 : add r10 : stb (r9) : inc r9
    bra .t_mat
    nop
.t_mir_idx:
    from r3 : add r10 : stb (r9) : inc r9
    from r2 : add r10 : stb (r9) : inc r9
.t_mat:
    lms r0, (!V_MATID) : stb (r9) : inc r9

    ; nx = clamp_i8((tnx * rc + tnz * rs) >> 6), negate if mirrored
    from r7 : mult r5 : move r1, r0
    from r4 : mult r6 : add r1
    asr : asr : asr : asr : asr : asr
    iwt r2, #127 : cmp r2 : blt .nx_lo : nop : move r0, r2
.nx_lo:
    iwt r2, #-127 : cmp r2 : bge .nx_ok : nop : move r0, r2
.nx_ok:
    lms r1, (!V_MIR_PASS)
    moves r1, r1 : beq .nx_st : nop
    move r1, r0 : sub r0 : sub r1
.nx_st:
    stb (r9) : inc r9

    ; ny = tny
    from r8 : stb (r9) : inc r9

    ; nz = clamp_i8((-tnx * rs + tnz * rc) >> 6)
    from r4 : mult r5 : move r1, r0
    from r7 : mult r6 : from r1 : sub r0
    asr : asr : asr : asr : asr : asr
    iwt r2, #127 : cmp r2 : blt .nz_lo : nop : move r0, r2
.nz_lo:
    iwt r2, #-127 : cmp r2 : bge .nz_ok : nop : move r0, r2
.nz_ok:
    stb (r9) : inc r9
    sub r0 : stb (r9) : inc r9         ; pad = 0

    dec r12
    beq .t_emit_done
    nop
    iwt r15, #.t_emit_lp
    nop

.t_emit_done:
    sms (!V_T_PTR), r9
    lms r0, (!V_NTRIS)
    lms r1, (!V_PRIM_NT)
    add r1
    sms (!V_NTRIS), r0

.ep_ret:
    lms r15, (!V_RET)
    nop
GsuBlock7End:

; ============================================================================
; BLOCK 8 ($01:9000): Engine C Clear FB/Buckets + Camera R + Light L_model
; ============================================================================
org $019000
GsuBlock8Start:
GsuRender3D:
    cache
    ; 1. Fast STW zero-clear 20,480 B FB ($0400..$53FF)
    ibt r0, #$00
    iwt r3, #!FB_BASE
    iwt r12, #2560
    move r13, r15
.clr_fb:
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    stw (r3) : inc r3 : inc r3
    loop
    nop

    ; 2. Clear BUCKET_HEAD[256] ($0200..$03FF) to $FFFF (-1)
    ibt r0, #$FF
    iwt r3, #!BUCKET_HEAD
    iwt r12, #256
    move r13, r15
.clr_bkt:
    stw (r3)
    inc r3
    loop
    inc r3

    ; 3. Compute camera matrix R(yaw, pitch) from SIN_LUT ($41:0400)
    ;    R7=sy, R8=cy, R9=sp, R10=cp
    iwt r3, #$00FF
    iwt r4, #64
    iwt r5, #!OFF_SIN_LUT

    lms r1, (!V_YAW)
    from r1 : and r3 : add r0 : to r14 : add r5
    to r7 : getb : inc r14 : with r7 : getbh        ; sy
    from r1 : add r4 : and r3 : add r0 : to r14 : add r5
    to r8 : getb : inc r14 : with r8 : getbh        ; cy

    lms r1, (!V_PITCH)
    from r1 : and r3 : add r0 : to r14 : add r5
    to r9 : getb : inc r14 : with r9 : getbh        ; sp
    from r1 : add r4 : and r3 : add r0 : to r14 : add r5
    to r10 : getb : inc r14 : with r10 : getbh      ; cp

    sms (!V_R00), r8
    sms (!V_R02), r7
    sms (!V_R11), r10
    sms (!V_R21), r9

    move r6, r7                      ; R6 = sy
    from r9 : fmult : rol            ; R10 = fmult_rol(sp, sy)
    sms (!V_R10), r0
    sub r0 : sub r10                 ; -cp
    fmult : rol                      ; R20 = fmult_rol(-cp, sy)
    sms (!V_R20), r0

    move r6, r8                      ; R6 = cy
    sub r0 : sub r9                  ; -sp
    fmult : rol                      ; R12 = fmult_rol(-sp, cy)
    sms (!V_R12), r0
    from r10 : fmult : rol           ; R22 = fmult_rol(cp, cy)
    sms (!V_R22), r0

    ; 4. Compute Object-Space Key Light L_model = R^T @ (-56, +80, -81)
    ;    lx = clamp_i8(fmult_rol(-56, R00) + fmult_rol(80, R10) + fmult_rol(-81, R20))
    ibt r1, #-56
    ibt r2, #80
    ibt r3, #-81

    lms r6, (!V_R00) : from r1 : fmult : rol : move r4, r0
    lms r6, (!V_R10) : from r2 : fmult : rol : with r4 : add r0
    lms r6, (!V_R20) : from r3 : fmult : rol : add r4
    iwt r5, #127 : cmp r5 : blt .lx_lo : nop : move r0, r5
.lx_lo:
    iwt r5, #-127 : cmp r5 : bge .lx_ok : nop : move r0, r5
.lx_ok:
    sms (!V_LX), r0

    ;    ly = clamp_i8(fmult_rol(80, R11) + fmult_rol(-81, R21))
    lms r6, (!V_R11) : from r2 : fmult : rol : move r4, r0
    lms r6, (!V_R21) : from r3 : fmult : rol : add r4
    iwt r5, #127 : cmp r5 : blt .ly_lo : nop : move r0, r5
.ly_lo:
    iwt r5, #-127 : cmp r5 : bge .ly_ok : nop : move r0, r5
.ly_ok:
    sms (!V_LY), r0

    ;    lz = clamp_i8(fmult_rol(-56, R02) + fmult_rol(80, R12) + fmult_rol(-81, R22))
    lms r6, (!V_R02) : from r1 : fmult : rol : move r4, r0
    lms r6, (!V_R12) : from r2 : fmult : rol : with r4 : add r0
    lms r6, (!V_R22) : from r3 : fmult : rol : add r4
    iwt r5, #127 : cmp r5 : blt .lz_lo : nop : move r0, r5
.lz_lo:
    iwt r5, #-127 : cmp r5 : bge .lz_ok : nop : move r0, r5
.lz_ok:
    sms (!V_LZ), r0

    ; 5. Init cam_rel = cam_dist - 8192, vis_tris = 0 -> jump to Block 9!
    lms r0, (!V_CAMDIST)
    iwt r1, #8192
    sub r1
    sms (!V_CAM_REL), r0
    sub r0
    sms (!V_VIS_TRIS), r0
    iwt r15, #GsuProjectVerts
    nop
GsuBlock8End:

; ============================================================================
; BLOCK 9 ($01:9200): Engine C Vertex Transform & Perspective Projection
; ============================================================================
org $019200
GsuBlock9Start:
GsuProjectVerts:
    cache
    lms r12, (!V_NVERTS)
    moves r12, r12
    bne .pv_go
    nop
    iwt r15, #GsuCullShadeTris
    nop
.pv_go:
    iwt r10, #!MESH_VERTS
    iwt r11, #!PROJ_VERTS

.pv_lp:
    to r7 : ldw (r10) : inc r10 : inc r10    ; x_q14
    to r8 : ldw (r10) : inc r10 : inc r10    ; y_q14
    to r9 : ldw (r10) : inc r10 : inc r10    ; z_q14

    ; vz_rel = fmult(x,R20) + fmult(y,R21) + fmult(z,R22) + (cam_dist - 8192)
    ; If vz < 8192 OR z_idx > 255 -> signed 16-bit vz_rel < 0 -> proj_z = -1!
    lms r6, (!V_R20) : from r7 : to r3 : fmult
    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0
    lms r0, (!V_CAM_REL)
    add r3
    bmi .pv_cull
    nop

    ; z_idx = (vz - 8192) >> 7 = (vz_rel << 1) >> 8
    add r0
    hib
    move r5, r0                      ; r5 = z_idx (0..255)

    ; inv_z = INV_Z_LUT[z_idx]
    add r0
    iwt r1, #!OFF_INV_Z
    to r14 : add r1
    to r4 : getb : inc r14
    with r4 : getbh                  ; r4 = inv_z

    ; vx = fmult(x, R00) + fmult(z, R02); sx = 80 + fmult(vx, inv_z)
    lms r6, (!V_R00) : from r7 : to r3 : fmult
    lms r6, (!V_R02) : from r9 : fmult : with r3 : add r0
    move r6, r4
    from r3 : fmult
    ibt r1, #80 : add r1
    stw (r11) : inc r11 : inc r11    ; proj_x

    ; vy = fmult(x, R10) + fmult(y, R11) + fmult(z, R12); sy = 64 - fmult(vy, inv_z)
    lms r6, (!V_R10) : from r7 : to r3 : fmult
    lms r6, (!V_R11) : from r8 : fmult : with r3 : add r0
    lms r6, (!V_R12) : from r9 : fmult : with r3 : add r0
    move r6, r4
    from r3 : fmult
    ibt r1, #64 : from r1 : sub r0
    stw (r11) : inc r11 : inc r11    ; proj_y

    from r5 : stw (r11)              ; proj_z = z_idx
    inc r11 : inc r11 : inc r11 : inc r11
    bra .pv_next
    nop

.pv_cull:
    inc r11 : inc r11 : inc r11 : inc r11
    ibt r0, #$FF                     ; -1
    stw (r11)
    inc r11 : inc r11 : inc r11 : inc r11

.pv_next:
    dec r12
    beq .pv_done
    nop
    iwt r15, #.pv_lp
    nop

.pv_done:
    iwt r15, #GsuCullShadeTris
    nop
GsuBlock9End:

; ============================================================================
; BLOCK 10 ($01:9400): Engine C Triangle Fetch, Guard/AABB & 32-bit Backface Cull
; ============================================================================
org $019400
GsuBlock10Start:
GsuCullShadeTris:
    cache
    lms r0, (!V_NTRIS)
    moves r0, r0
    bne .cs_go
    nop
    iwt r15, #GsuRasterBuckets
    nop
.cs_go:
    sub r0
    sms (!V_TRI_IDX), r0
    iwt r0, #!MESH_TRIS
    sms (!V_TRI_PTR), r0

GsuTriLoop:
    cache
    lms r9, (!V_TRI_PTR)
    ; Fetch v0, v1, v2 -> PROJ_VERTS[v] (8 B each: v << 3)
    to r1 : ldb (r9) : inc r9
    with r1 : lob
    from r1 : add r1 : add r0 : add r0
    iwt r2, #!PROJ_VERTS : add r2
    to r3 : ldw (r0) : inc r0 : inc r0 : sms (!V_SX0), r3
    to r3 : ldw (r0) : inc r0 : inc r0 : sms (!V_SY0), r3
    ldw (r0) : moves r0, r0 : bmi .skip_top : nop : sms (!V_SZ0), r0

    to r1 : ldb (r9) : inc r9
    with r1 : lob
    from r1 : add r1 : add r0 : add r0
    iwt r2, #!PROJ_VERTS : add r2
    to r3 : ldw (r0) : inc r0 : inc r0 : sms (!V_SX1), r3
    to r3 : ldw (r0) : inc r0 : inc r0 : sms (!V_SY1), r3
    ldw (r0) : moves r0, r0 : bmi .skip_top : nop : sms (!V_SZ1), r0

    to r1 : ldb (r9) : inc r9
    with r1 : lob
    from r1 : add r1 : add r0 : add r0
    iwt r2, #!PROJ_VERTS : add r2
    to r3 : ldw (r0) : inc r0 : inc r0 : sms (!V_SX2), r3
    to r3 : ldw (r0) : inc r0 : inc r0 : sms (!V_SY2), r3
    ldw (r0) : moves r0, r0 : bpl .v_z_ok : nop
.skip_top:
    iwt r15, #GsuTriNextIt
    nop
.v_z_ok:
    sms (!V_SZ2), r0

    ; ---- Guard bounds: sx in [-40, 199] (<=> (sx+40) <u 240), sy in [-32, 160] (<=> (sy+32) <u 193) ----
    ibt r1, #40 : iwt r2, #240
    lms r0, (!V_SX0) : add r1 : cmp r2 : bcs .skip_top : nop
    lms r0, (!V_SX1) : add r1 : cmp r2 : bcs .skip_top : nop
    lms r0, (!V_SX2) : add r1 : cmp r2 : bcs .skip_top : nop
    ibt r1, #32 : iwt r2, #193
    lms r0, (!V_SY0) : add r1 : cmp r2 : bcs .skip_mid : nop
    lms r0, (!V_SY1) : add r1 : cmp r2 : bcs .skip_mid : nop
    lms r0, (!V_SY2) : add r1 : cmp r2 : bcs .skip_mid : nop

    ; ---- Viewport AABB Cull ----
    lms r3, (!V_SX0) : lms r4, (!V_SX1) : lms r5, (!V_SX2)
    from r3 : and r4 : and r5 : bmi .skip_mid : nop
    iwt r2, #160
    from r3 : cmp r2 : blt .x_vis : nop
    from r4 : cmp r2 : blt .x_vis : nop
    from r5 : cmp r2 : blt .x_vis : nop
.skip_mid:
    iwt r15, #GsuTriNextIt
    nop
.x_vis:
    lms r3, (!V_SY0) : lms r4, (!V_SY1) : lms r5, (!V_SY2)
    from r3 : and r4 : and r5 : bmi .skip_mid : nop
    iwt r2, #128
    from r3 : cmp r2 : blt .y_vis : nop
    from r4 : cmp r2 : blt .y_vis : nop
    from r5 : cmp r2 : bge .tri_skip : nop
.y_vis:

    ; ---- Exact 32-bit Signed Area Backface Cull (keep iff P1 < P2) ----
    lms r1, (!V_SX0) : lms r0, (!V_SX1) : sub r1 : move r6, r0
    lms r1, (!V_SY0) : lms r0, (!V_SY2) : sub r1
    lmult
    move r7, r0                      ; hi1
    move r8, r4                      ; lo1
    lms r1, (!V_SY0) : lms r0, (!V_SY1) : sub r1 : move r6, r0
    lms r1, (!V_SX0) : lms r0, (!V_SX2) : sub r1
    lmult                            ; r0 = hi2, r4 = lo2
    from r7 : cmp r0
    blt .go_shade
    nop
    bne .tri_skip
    nop
    from r8 : cmp r4
    bcc .go_shade
    nop

.tri_skip:
    iwt r15, #GsuTriNextIt
    nop

.go_shade:
    ; R9 points to MESH_TRIS[t] + 3 (mat_id, nx, ny, nz)
    iwt r15, #GsuShadePushTri
    nop

GsuTriNextIt:
    lms r0, (!V_TRI_PTR)
    add #8
    sms (!V_TRI_PTR), r0
    lms r0, (!V_TRI_IDX)
    inc r0
    sms (!V_TRI_IDX), r0
    lms r1, (!V_NTRIS)
    cmp r1
    beq .cs_done
    nop
    iwt r15, #GsuTriLoop
    nop
.cs_done:
    iwt r15, #GsuRasterBuckets
    nop
GsuBlock10End:

; ============================================================================
; BLOCK 11 ($01:9600): Engine C Lambertian Flat Shading & 256-Bucket Push
; ============================================================================
org $019600
GsuBlock11Start:
GsuShadePushTri:
    cache
    ; R9 -> mat_id, nx, ny, nz
    to r10 : ldb (r9) : inc r9 : with r10 : lob   ; mat_id (0..5)
    ldb (r9) : inc r9 : lms r1, (!V_LX) : mult r1 : move r4, r0
    ldb (r9) : inc r9 : lms r1, (!V_LY) : mult r1 : with r4 : add r0
    ldb (r9) : lms r1, (!V_LZ) : mult r1 : add r4
    asr : asr : asr : asr : asr : asr : asr
    iwt r1, #127 : cmp r1 : blt .dt_lo : nop : move r0, r1
.dt_lo:
    iwt r1, #-128 : cmp r1 : bge .dt_ok : nop : move r0, r1
.dt_ok:
    iwt r1, #128 : add r1
    lsr : lsr : lsr : lsr            ; r0 = shade (0..15)
    move r2, r0
    from r10 : add r10 : add r0 : add r0 : add r0 ; mat_id << 4
    iwt r1, #32 : add r1 : add r2    ; col = 32 + (mat_id << 4) + shade

    ; Store TRI_COL[tri_idx] = col
    move r5, r0
    lms r3, (!V_TRI_IDX)
    iwt r1, #!TRI_COL : from r1 : to r1 : add r3
    from r5 : stb (r1)

    ; tri_z = min(255, (z0 + z1 + z2) >> 1)
    lms r0, (!V_SZ0)
    lms r1, (!V_SZ1) : add r1
    lms r1, (!V_SZ2) : add r1
    lsr
    iwt r1, #255 : cmp r1 : blt .tz_ok : nop : move r0, r1
.tz_ok:
    ; BUCKET_HEAD[tri_z] LIFO push: tri_next[t] = head; head = t
    add r0
    iwt r1, #!BUCKET_HEAD : to r4 : add r1   ; r4 = &BUCKET_HEAD[tri_z]
    to r5 : ldw (r4)                          ; r5 = old head
    from r3 : add r3 : iwt r1, #!TRI_NEXT : to r2 : add r1
    from r5 : stw (r2)                        ; TRI_NEXT[t] = old head
    from r3 : stw (r4)                        ; BUCKET_HEAD[tri_z] = t

    lms r0, (!V_VIS_TRIS) : inc r0 : sms (!V_VIS_TRIS), r0
    iwt r15, #GsuTriNextIt
    nop
GsuBlock11End:

; ============================================================================
; BLOCK 12 ($01:9800): Engine C Painter Traversal, Y-Sort & Triangle Dispatch
; ============================================================================
org $019800
GsuBlock12Start:
GsuRasterBuckets:
    cache
    iwt r0, #510                     ; bucket_off = 255 * 2 down to 0
    sms (!V_BUCKET), r0

GsuBktLoop:
    cache
    lms r0, (!V_BUCKET)
    iwt r1, #!BUCKET_HEAD : to r1 : add r1
    ldw (r1)                         ; r0 = t (-1 = empty)
    moves r0, r0
    bpl GsuTriDrawLoop
    nop
    iwt r15, #GsuNextBkt
    nop

GsuTriDrawLoop:
    sms (!V_CUR_T), r0
    ; Load (x0,y0), (x1,y1), (x2,y2) from MESH_TRIS[t] -> PROJ_VERTS[v]
    add r0 : add r0 : add r0         ; t * 8
    iwt r1, #!MESH_TRIS : to r9 : add r1

    to r1 : ldb (r9) : inc r9 : with r1 : lob
    from r1 : add r1 : add r0 : add r0 : iwt r2, #!PROJ_VERTS : add r2
    to r3 : ldw (r0) : inc r0 : inc r0 : sms (!V_SX0), r3
    to r3 : ldw (r0) : sms (!V_SY0), r3

    to r1 : ldb (r9) : inc r9 : with r1 : lob
    from r1 : add r1 : add r0 : add r0 : iwt r2, #!PROJ_VERTS : add r2
    to r3 : ldw (r0) : inc r0 : inc r0 : sms (!V_SX1), r3
    to r3 : ldw (r0) : sms (!V_SY1), r3

    to r1 : ldb (r9) : with r1 : lob
    from r1 : add r1 : add r0 : add r0 : iwt r2, #!PROJ_VERTS : add r2
    to r3 : ldw (r0) : inc r0 : inc r0 : sms (!V_SX2), r3
    to r3 : ldw (r0) : sms (!V_SY2), r3

    ; Wireframe mode check!
    lms r0, (!V_WIREFRAME)
    moves r0, r0
    beq .do_solid
    nop
    %gsu_call(GsuDrawWireTri)
    iwt r15, #.tri_adv
    nop

.do_solid:
    ; Set hardware PLOT color = TRI_COL[t]
    lms r1, (!V_CUR_T)
    iwt r2, #!TRI_COL : from r2 : add r1
    ldb (r0)
    color

    ; Exact 3-step vertex sort by y ascending (SPEC.md §4.3)
    ; 1. if y0 > y1: swap (0, 1)  <=>  y1 < y0
    lms r3, (!V_SX0) : lms r4, (!V_SY0)
    lms r5, (!V_SX1) : lms r6, (!V_SY1)
    from r6 : cmp r4 : bge .s1_ok : nop
    move r0, r3 : move r3, r5 : move r5, r0
    move r0, r4 : move r4, r6 : move r6, r0
.s1_ok:
    ; 2. if y1 > y2: swap (1, 2)  <=>  y2 < y1
    lms r7, (!V_SX2) : lms r8, (!V_SY2)
    from r8 : cmp r6 : bge .s2_ok : nop
    move r0, r5 : move r5, r7 : move r7, r0
    move r0, r6 : move r6, r8 : move r8, r0
.s2_ok:
    ; 3. if y0 > y1: swap (0, 1)  <=>  y1 < y0
    from r6 : cmp r4 : bge .s3_ok : nop
    move r0, r3 : move r3, r5 : move r5, r0
    move r0, r4 : move r4, r6 : move r6, r0
.s3_ok:
    ; Store sorted coords & skip degenerate y0 == y2
    from r4 : cmp r8 : beq .tri_adv : nop
    sms (!V_SX0), r3 : sms (!V_SY0), r4
    sms (!V_SX1), r5 : sms (!V_SY1), r6
    sms (!V_SX2), r7 : sms (!V_SY2), r8

    ; Compute long edge xa_q6 = ((x0 + 48) << 6) + 32, da_q6 = step_q6(x2-x0, y2-y0)
    ibt r1, #48 : from r3 : add r1
    iwt r6, #64 : lmult : iwt r1, #32 : from r4 : add r1
    sms (!V_XA_Q6), r0

    from r7 : sub r3                 ; dx = x2 - x0
    iwt r6, #128 : lmult             ; r4 = dx << 7
    lms r0, (!V_SY2) : lms r1, (!V_SY0) : sub r1 ; dy = y2 - y0
    add r0 : iwt r1, #!OFF_INV_DY : to r14 : add r1
    to r6 : getb : inc r14 : with r6 : getbh
    from r4 : fmult : rol
    sms (!V_DA_Q6), r0

    %gsu_call(GsuFillTriHalves)

.tri_adv:
    lms r0, (!V_CUR_T)
    add r0 : iwt r1, #!TRI_NEXT : add r1
    ldw (r0)
    moves r0, r0
    bmi GsuNextBkt
    nop
    iwt r15, #GsuTriDrawLoop
    nop

GsuNextBkt:
    lms r0, (!V_BUCKET)
    dec r0 : dec r0
    bmi .rast_done
    nop
    sms (!V_BUCKET), r0
    iwt r15, #GsuBktLoop
    nop

.rast_done:
    rpix                             ; flush final 8px hardware PLOT cache!
    stop
    nop
GsuBlock12End:

; ============================================================================
; BLOCK 13 ($01:9A00): Engine C Two-Half Scanline Triangle Fill (Hardware PLOT!)
; ============================================================================
org $019A00
GsuBlock13Start:
GsuFillTriHalves:
    cache
    sms (!V_RET), r11

    ; ---- Upper half: if y0 < y1 ----
    lms r1, (!V_SY0) : lms r2, (!V_SY1)
    from r1 : cmp r2
    bge .do_lower
    nop
    lms r0, (!V_XA_Q6)
    sms (!V_XB_Q6), r0               ; xb_q6 = ((x0 + 48) << 6) + 32

    lms r0, (!V_SX1) : lms r3, (!V_SX0) : sub r3
    iwt r6, #128 : lmult             ; r4 = (x1 - x0) << 7
    from r2 : sub r1                 ; dy = y1 - y0
    add r0 : iwt r3, #!OFF_INV_DY : to r14 : add r3
    to r6 : getb : inc r14 : with r6 : getbh
    from r4 : fmult : rol
    sms (!V_DB_Q6), r0
    sms (!V_Y_CUR), r1
    sms (!V_Y_END), r2
    iwt r11, #.do_lower
    bra .fill_span_lp
    nop

.do_lower:
    ; ---- Lower half: if y1 < y2 ----
    lms r1, (!V_SY1) : lms r2, (!V_SY2)
    from r1 : cmp r2
    blt .lower_go
    nop
    lms r15, (!V_RET)
    nop
.lower_go:
    lms r0, (!V_SX1) : ibt r3, #48 : add r3
    iwt r6, #64 : lmult : iwt r3, #32 : from r4 : add r3
    sms (!V_XB_Q6), r0

    lms r0, (!V_SX2) : lms r3, (!V_SX1) : sub r3
    iwt r6, #128 : lmult             ; r4 = (x2 - x1) << 7
    from r2 : sub r1                 ; dy = y2 - y1
    add r0 : iwt r3, #!OFF_INV_DY : to r14 : add r3
    to r6 : getb : inc r14 : with r6 : getbh
    from r4 : fmult : rol
    sms (!V_DB_Q6), r0
    sms (!V_Y_CUR), r1
    sms (!V_Y_END), r2
    iwt r11, #.halves_done

.fill_span_lp:
    ; Registers pinned for ultra-fast scanline loop:
    ;   R2 = y, R3 = y_end, R4 = xa_q6, R5 = da_q6, R6 = xb_q6, R7 = db_q6
    ;   R8 = 48, R9 = 128, R10 = 159
    lms r2, (!V_Y_CUR)
    lms r3, (!V_Y_END)
    lms r4, (!V_XA_Q6)
    lms r5, (!V_DA_Q6)
    lms r6, (!V_XB_Q6)
    lms r7, (!V_DB_Q6)
    ibt r8, #48
    iwt r9, #128
    iwt r10, #159

.sl_lp:
    ; Check 0 <= y < 128 (unsigned compare: y <u 128!)
    from r2 : cmp r9
    bcs .sl_step
    nop

    ; lx = ((xa_q6 << 2) >> 8) - 48; rx = ((xb_q6 << 2) >> 8) - 48
    from r4 : add r4 : add r0 : hib : sub r8
    move r1, r0                      ; r1 = lx
    from r6 : add r6 : add r0 : hib : sub r8
    ; if lx > rx (i.e. rx < lx): swap r1 <-> r0
    cmp r1
    bge .lr_ok
    nop
    move r12, r1 : move r1, r0 : move r0, r12
.lr_ok:
    ; Clip [r1..r0] to [0..159]
    moves r0, r0 : bmi .sl_step : nop
    from r1 : cmp r10
    blt .lx_hi_ok : nop
    bne .sl_step : nop               ; lx > 159 -> skip
.lx_hi_ok:
    moves r1, r1 : bpl .lx_lo_ok : nop
    with r1 : sub r1                 ; lx = 0
.lx_lo_ok:
    cmp r10 : blt .rx_ok : nop
    move r0, r10                     ; rx = 159
.rx_ok:
    sub r1                           ; r0 = rx - lx (>= 0)
    inc r0                           ; span length = rx - lx + 1
    move r12, r0
    move r13, r15
.px_lp:
    loop
    plot                             ; hardware PLOT auto-increments R1!

.sl_step:
    with r4 : add r5                 ; xa_q6 += da_q6
    with r6 : add r7                 ; xb_q6 += db_q6
    inc r2
    from r2 : cmp r3
    bne .sl_lp
    nop

    sms (!V_XA_Q6), r4
    jmp r11
    nop

.halves_done:
    lms r15, (!V_RET)
    nop
GsuBlock13End:

; ============================================================================
; BLOCK 14 ($01:9C00): Engine C Wireframe Clipped Bresenham Line Rasterizer
; ============================================================================
org $019C00
GsuBlock14Start:
GsuDrawWireTri:
    cache
    sms (!V_RET), r11
    ibt r0, #47                      ; bright highlight color 32 + 15
    color

    ; Edge 0: (x0,y0) -> (x1,y1)
    lms r0, (!V_SX0) : sms (!V_W_X0), r0
    lms r0, (!V_SY0) : sms (!V_W_Y0), r0
    lms r0, (!V_SX1) : sms (!V_W_X1), r0
    lms r0, (!V_SY1) : sms (!V_W_Y1), r0
    iwt r11, #.edge1 : bra .bline : nop

.edge1:
    ; Edge 1: (x1,y1) -> (x2,y2)
    lms r0, (!V_SX1) : sms (!V_W_X0), r0
    lms r0, (!V_SY1) : sms (!V_W_Y0), r0
    lms r0, (!V_SX2) : sms (!V_W_X1), r0
    lms r0, (!V_SY2) : sms (!V_W_Y1), r0
    iwt r11, #.edge2 : bra .bline : nop

.edge2:
    ; Edge 2: (x2,y2) -> (x0,y0)
    lms r0, (!V_SX2) : sms (!V_W_X0), r0
    lms r0, (!V_SY2) : sms (!V_W_Y0), r0
    lms r0, (!V_SX0) : sms (!V_W_X1), r0
    lms r0, (!V_SY0) : sms (!V_W_Y1), r0
    iwt r11, #.wire_done

.bline:
    lms r1, (!V_W_X0) : lms r3, (!V_W_X1)
    from r3 : sub r1
    bpl .dx_pos : nop
    move r4, r0 : sub r0 : sub r4
    ibt r5, #-1 : bra .dx_st : nop
.dx_pos:
    ibt r5, #1
.dx_st:
    sms (!V_W_DX), r0                ; dx = abs(x1 - x0)
    sms (!V_W_SX), r5

    lms r2, (!V_W_Y0) : lms r3, (!V_W_Y1)
    from r3 : sub r2
    bpl .dy_pos : nop
    ibt r5, #-1 : bra .dy_st : nop   ; r0 already -abs(y1 - y0)!
.dy_pos:
    move r4, r0 : sub r0 : sub r4    ; r0 = -abs(y1 - y0)
    ibt r5, #1
.dy_st:
    sms (!V_W_DY), r0                ; dy = -abs(y1 - y0)
    sms (!V_W_SY), r5

    lms r4, (!V_W_DX) : add r4
    sms (!V_W_ERR), r0               ; err = dx + dy

    lms r1, (!V_W_X0)
    lms r2, (!V_W_Y0)
    iwt r8, #160
    iwt r9, #128

.bl_lp:
    from r1 : cmp r8 : bcs .bl_noplot : nop
    from r2 : cmp r9 : bcs .bl_noplot : nop
    plot
    dec r1                           ; restore R1 after PLOT auto-increment!
.bl_noplot:
    lms r3, (!V_W_X1) : from r1 : cmp r3 : bne .bl_step : nop
    lms r3, (!V_W_Y1) : from r2 : cmp r3 : beq .bl_done : nop
.bl_step:
    lms r4, (!V_W_ERR)
    from r4 : add r4
    move r5, r0                      ; r5 = e2 = err << 1
    lms r6, (!V_W_DY)
    from r5 : cmp r6 : blt .no_sx : nop
    with r4 : add r6
    lms r3, (!V_W_SX) : with r1 : add r3
.no_sx:
    lms r6, (!V_W_DX)
    from r6 : cmp r5 : blt .no_sy : nop  ; skip if dx < e2 (i.e. e2 > dx)
    with r4 : add r6
    lms r3, (!V_W_SY) : with r2 : add r3
.no_sy:
    sms (!V_W_ERR), r4
    bra .bl_lp
    nop

.bl_done:
    jmp r11
    nop

.wire_done:
    lms r15, (!V_RET)
    nop
GsuBlock14End:

