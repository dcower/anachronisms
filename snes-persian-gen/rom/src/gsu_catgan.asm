; ============================================================================
; SNES SuperFX (GSU-2 @ 21.47 MHz) Single-Pass StyleConvNeXt-R3GAN Engine
; ============================================================================
; Implements snes-persian-gen/ml/SPEC.md (PCFX v1) bit-for-bit on genuine
; 1993 SuperFX GSU-2 hardware in 64 KB single-bank SRAM (RAMBR = $00):
;   - V_CMD = 0: Clear 16KB FB + PRNG -> Mapping MLP -> Truncation -> Fused Style
;                -> Stages 0 (4x4), 1 (8x8), 2 (16x16) -> up_proj[3] (8KB res16)
;   - V_CMD = 1: 32-Slice Sliding-Window Strip V_STRIP (0..31, 2 rows/slice,
;                ZERO halo recomputation!): Stage 3 (32x32) -> Stage 4 (64x64)
;                -> out_norm -> SiLU -> to_rgb -> 4x4 Bayer -> 32KB RGB555 LUT
;                -> 2x2 Hardware PLOT into 128x128 Mode 3 FB ($70:0400..$43FF)
; ============================================================================

; ---- Cart SRAM Direct Variables ($70:0000..$70:01FE, even, RAMBR=$00) ----
!V_CMD        = $0000    ; 0 = global stages 0..2, 1 = 2-row slice V_STRIP
!V_SEED       = $0002    ; uint16 seed (0..65535)
!V_COAT       = $0004    ; uint16 coat_id (0..5)
!V_STRIP      = $0006    ; uint16 slice index (0..31)
!V_RET        = $0008    ; return PC (level 1)
!V_RET2       = $000A    ; return PC (level 2)
!V_REC_ID     = $000C    ; record index 0..51 in Bank $41:$8940 table
!V_WBANK      = $000E    ; record ROM bank ($42..$5F)
!V_WADDR      = $0010    ; record ROM offset
!V_CIN        = $0012    ; PW c_in / DW c
!V_COUT       = $0014    ; PW c_out / DW k(9)
!V_PRESHIFT   = $0016    ; signed int16 (-4..+8)
!V_OUTMODE    = $0018    ; 0=int8+128, 1=uint8
!V_BIASPTR    = $001A    ; ROM addr of bias_folded[0]
!V_MULTPTR    = $001C    ; ROM addr of mult_q15[0]
!V_WPTR       = $001E    ; ROM addr of weights[0]
!V_INPTR      = $0020    ; SRAM src ptr
!V_OUTPTR     = $0022    ; SRAM dst ptr
!V_NPIX       = $0024    ; number of pixels
!V_CUR_IN     = $0026    ; running pixel in ptr
!V_CUR_OUT    = $0028    ; running pixel out ptr
!V_SA_LO      = $002A    ; (sum_a << 7) lo16
!V_SA_HI      = $002C    ; (sum_a << 7) hi16
!V_CO_IDX     = $002E    ; output channel index
!V_WCUR       = $0030    ; running weight ROM ptr
!V_ACC0_LO    = $0032
!V_ACC0_HI    = $0034
!V_ACC1_LO    = $0036
!V_ACC1_HI    = $0038
!V_ACC2_LO    = $003A
!V_ACC2_HI    = $003C
!V_ACC3_LO    = $003E
!V_ACC3_HI    = $0040
!V_STYLE_PTR  = $0042    ; SRAM ptr to (gain_q12, shift_q5) pairs
!V_C          = $0044    ; channel count
!V_W_FULL     = $0046    ; full image width
!V_H_FULL     = $0048    ; full image height
!V_Y_IN_LO    = $004A    ; global y of row 0 in V_INPTR
!V_Y_OUT_LO   = $004C    ; first global output row
!V_Y_OUT_HI   = $004E    ; last global output row (inclusive)
!V_ROW_STRIDE = $0050    ; W_FULL * C
!V_GY         = $0052    ; current global y
!V_GX         = $0054    ; current global x
!V_PIX_LEFT   = $0056    ; remaining pixels
!V_TAP0       = $0058    ; 9 tap SRAM base ptrs ($0058..$0068, 0 = OOB pad 128)
!V_TAP1       = $005A
!V_TAP2       = $005C
!V_TAP3       = $005E
!V_TAP4       = $0060
!V_TAP5       = $0062
!V_TAP6       = $0064
!V_TAP7       = $0066
!V_TAP8       = $0068
!V_SRC_W      = $006A    ; bilinear src width
!V_SRC_H      = $006C    ; bilinear src full height
!V_SRC_Y0     = $006E    ; bilinear src row 0 global y
!V_SRC_STRIDE = $0070    ; bilinear src row stride (SRC_W * C)
!V_BLK_ID     = $0072    ; block index 0..7
!V_RES_PTR    = $0074    ; residual source ptr (x_crop)
!V_MID_BUF    = $0076    ; scratch buffer for pw1 output
!V_TMP0       = $0078    ; saved block V_OUTPTR
!V_TMP1       = $007A
!V_TMP2       = $007C
!V_TMP3       = $007E
!V_Y64_LO     = $0080
!V_Y64_HI     = $0082
!V_Y64_IN_LO  = $0084
!V_Y64_IN_HI  = $0086
!V_Y32_OUT_LO = $0088
!V_Y32_OUT_HI = $008A
!V_Y32_IN_LO  = $008C
!V_Y32_IN_HI  = $008E
!V_BLK_REC    = $0090    ; base record ID (10 + bi*5)
!V_NBYTES     = $0094    ; byte count for SiLU / ResAdd
!V_TRUNC_PSI  = $0096    ; trunc_psi_q15 loaded from $41:8900
!V_DST_W      = $00A0    ; bilinear dst width (2 * SRC_W)
!V_BLK_RET    = $00A2    ; return PC for GsuRunBlock / GsuMapAndStyle
!V_PLOT_ROW   = $00A4    ; row 0..7 inside GsuPlotStrip
!V_PLOT_COL   = $00A6    ; col 0..63 inside GsuPlotStrip
!V_PLOT_SRC   = $00A8    ; ptr into to_rgb buffer
!V_PLOT_IDX   = $00AA    ; ptr into STRIP_IDX buffer

; ---- Fixed SRAM Buffer Addresses (64 KB Single-Bank $70:0000..$FFFF) ----
!VEC_Z        = $02C0    ; 64 B (z_u8 / w_u8)
!VEC_W2       = $0300    ; 64 B (mapping ping-pong)
!ADA_TMP      = $0340    ; 192 B (ada_proj output, max 2*96)
!FB_BASE      = $0400    ; 16 KB (SCBR=$01: 128x128 8bpp Mode 3 PLOT FB)
!RES16_BUF    = $4400    ; 8 KB (resident 16x16x32 post up_proj[3])
!STYLE_BUF    = $6400    ; 1,856 B (8 blocks x ch x 4B: gain_q12, shift_q5)
!STYLE_B0     = $6400    ; 96*4 = 384B
!STYLE_B1     = $6580    ; 96*4 = 384B
!STYLE_B2     = $6700    ; 64*4 = 256B
!STYLE_B3     = $6800    ; 64*4 = 256B
!STYLE_B4     = $6900    ; 48*4 = 192B
!STYLE_B5     = $69C0    ; 48*4 = 192B
!STYLE_B6     = $6A80    ; 32*4 = 128B
!STYLE_B7     = $6B00    ; 16*4 = 64B
!OUT_STYLE    = $6B40    ; 64 B (out_norm_gamma_q12[16] + 0 shifts)
!STRIP_IDX    = $6C00    ; 512 B (8x64 raw Mode 3 palette indices for strip)
!BAYER_SRAM   = $6E00    ; 32 B (BAYER4_D3 duplicated)

; Global Phase Arena ($7000..$FFFF = 36 KB)
!BUF_A        = $7000    ; 12 KB ($7000..$9FFF)
!BUF_B        = $A000    ; 12 KB ($A000..$CFFF)
!BUF_C        = $D000    ; 12 KB ($D000..$FFFF)

; Strip Phase Arena ($7000..$AFFF = 16 KB used of 36 KB, ZERO overlap!)
; Rolling persistent windows across slices k = 0..31 (ZERO halo recomputation!):
!S32_IN       = $7000    ; 3 KB ($7000..$7BFF): 3 rows x 32 x 32 (persistent)
!S32_PROJ     = $7C00    ; 1 KB ($7C00..$7FFF): 2 rows x 32 x 16 (persistent)
!S64_IN       = $8000    ; 4 KB ($8000..$8FFF): 4 rows x 64 x 16 (persistent)
; Per-slice scratch buffers:
!S32_OUT      = $9000    ; 2 KB ($9000..$97FF): <=2 rows x 32 x 32 (Stage 3 out)
!S32_MID      = $9800    ; 2 KB ($9800..$9FFF): <=2 rows x 32 x 32 (Stage 3 pw1)
!S64_OUT      = $A000    ; 2 KB ($A000..$A7FF): 2 rows x 64 x 16 (Stage 4 out)
!S64_MID      = $A800    ; 2 KB ($A800..$AFFF): 2 rows x 64 x 16 (Stage 4 pw1 & to_rgb)

; ---- Bank $41 ROM Table Offsets ----
!LUT_BANK     = $41
!RGB555_LUT   = $0000    ; 32,768 B
!SILU_LUT     = $8200    ; 256 B
!GAUSS_LUT    = $8300    ; 256 B
!INVSQRT_LO   = $8400    ; 512 B
!INVSQRT_HI   = $8600    ; 512 B
!BAYER_ROM    = $8800    ; 32 B
!MODEL_CFG    = $8900    ; global config words (trunc_psi_q15 at +0)
!REC_TABLE    = $8940    ; 52 x (bank: u16, addr: u16)

macro gsu_call(target)
    iwt r11, #?ret
    iwt r15, #<target>
    nop
?ret:
endmacro

; ============================================================================
; BLOCK 0 ($01:8000): Entry Dispatch + LoadRecPtr + LoadLayerHdr
; ============================================================================
org $018000
arch superfx

GsuBlock0Start:
GsuEntry:
    cache
    ibt r0, #$00
    ramb                     ; RAMBR = $00 (single-bank 64 KB SRAM!)
    ibt r0, #$01
    cmode                    ; POR = $01 (plot color 0 normally)
    lms r0, (!V_CMD)
    moves r0, r0
    beq .go_g0 : nop
    ibt r1, #1 : cmp r1
    beq .go_strip : nop
    ibt r1, #2 : cmp r1
    beq .go_g2 : nop
    iwt r15, #GsuGlobalOrch3
    nop
.go_g0:
    iwt r15, #GsuGlobalOrch
    nop
.go_strip:
    iwt r15, #GsuStripOrch
    nop
.go_g2:
    iwt r15, #GsuGlobalOrch2
    nop

; LoadRecPtr: reads (!V_REC_ID) from $41:$8940 -> !V_WBANK, !V_WADDR, sets ROMBR
; Preserves R11!
LoadRecPtr:
    ibt r0, #!LUT_BANK
    romb
    lms r0, (!V_REC_ID)
    add r0 : add r0          ; rec_id * 4
    iwt r1, #!REC_TABLE
    to r14 : add r1
    getb : inc r14
    getbh : inc r14
    sms (!V_WBANK), r0
    to r2 : getb : inc r14
    with r2 : getbh
    sms (!V_WADDR), r2
    romb                     ; ROMBR = V_WBANK (still in R0!)
    jmp r11
    nop

; LoadLayerHdr: loads PWLayer or DWLayer 8B header -> V_CIN, V_COUT, V_PRESHIFT,
; V_OUTMODE, V_BIASPTR, V_MULTPTR, V_WPTR! (Preserves R11 via V_RET2!)
LoadLayerHdr:
    sms (!V_RET2), r11
    %gsu_call(LoadRecPtr)
    lms r14, (!V_WADDR)
    getb : inc r14 : getbh : inc r14
    sms (!V_CIN), r0
    getb : inc r14 : getbh : inc r14
    sms (!V_COUT), r0
    move r3, r0
    getbs : inc r14
    sms (!V_PRESHIFT), r0
    getb : inc r14
    sms (!V_OUTMODE), r0
    inc r14 : inc r14        ; skip reserved u16 -> R14 = bias_folded[0]
    sms (!V_BIASPTR), r14
    from r3 : add r3 : add r0 ; c_out * 4
    add r14
    sms (!V_MULTPTR), r0
    move r1, r0
    from r3 : add r3          ; c_out * 2
    add r1
    sms (!V_WPTR), r0
    lms r15, (!V_RET2)
    nop

GsuBlock0End:
assert pc() <= $018200, "GsuBlock0 exceeded 512 bytes!"

; ============================================================================
; BLOCK 1 ($01:8200): GsuRunPW Wrapper (loads layer header, enters Block 2)
; ============================================================================
org $018200

GsuBlock1Start:
GsuRunPW:
    sms (!V_RET), r11
    %gsu_call(LoadLayerHdr)
    iwt r15, #GsuRunPWBody
    nop

GsuBlock1End:
assert pc() <= $018400, "GsuBlock1 exceeded 512 bytes!"

; ============================================================================
; BLOCK 2 ($01:8400): GsuRunPWBody — 4-Out-Ch Unrolled UMULT + Inline Requant!
; Strictly <= 512B so ZERO I-cache misses occur across all pixels & channels!
; ============================================================================
org $018400

GsuBlock2Start:
GsuRunPWBody:
    cache
    lms r0, (!V_INPTR)  : sms (!V_CUR_IN), r0
    lms r0, (!V_OUTPTR) : sms (!V_CUR_OUT), r0
    lms r0, (!V_NPIX)   : sms (!V_PIX_LEFT), r0
    lms r0, (!V_WBANK)  : romb

.pix_loop:
    ; 1. sum_a = sum(a_u8[0..C_in-1]) -> (V_SA_LO, V_SA_HI) = sum_a << 7
    lms r1, (!V_CUR_IN)
    lms r12, (!V_CIN)
    ibt r2, #0
    move r13, r15
.sa_lp:
    ldb (r1)
    inc r1
    with r2 : add r0
    loop
    nop
    from r2 : to r1 : swap
    from r1 : to r3 : lob
    iwt r4, #$FF00
    from r1 : and r4
    with r3 : lsr
    ror
    sms (!V_SA_LO), r0
    sms (!V_SA_HI), r3

    ibt r0, #0 : sms (!V_CO_IDX), r0
    lms r0, (!V_WPTR) : sms (!V_WCUR), r0

.co_grp_loop:
    ; 2. 4-output-channel unrolled UMULT loop (37 cycles / 4 MACs = 9.25 c/MAC!)
    lms r1, (!V_CUR_IN)
    lms r14, (!V_WCUR)
    lms r12, (!V_CIN)
    ibt r2, #0 : ibt r3, #0
    ibt r4, #0 : ibt r5, #0
    ibt r7, #0 : ibt r8, #0
    ibt r9, #0
    ibt r10, #0 : ibt r11, #0
    move r13, r15
.mac4_lp:
    to r6 : ldb (r1)
    getb : inc r14 : umult r6 : with r2 : add r0 : with r3 : adc r9
    getb : inc r14 : umult r6 : with r4 : add r0 : with r5 : adc r9
    getb : inc r14 : umult r6 : with r7 : add r0 : with r8 : adc r9
    getb : inc r14 : umult r6 : with r10 : add r0 : with r11 : adc r9
    loop
    inc r1

    sms (!V_WCUR), r14
    sms (!V_ACC0_LO), r2  : sms (!V_ACC0_HI), r3
    sms (!V_ACC1_LO), r4  : sms (!V_ACC1_HI), r5
    sms (!V_ACC2_LO), r7  : sms (!V_ACC2_HI), r8
    sms (!V_ACC3_LO), r10 : sms (!V_ACC3_HI), r11

    ; 3. Inline requantize all 4 channels (R9 remains 0 throughout!)
    ibt r10, #!V_ACC0_LO
    ibt r11, #4
.req4_lp:
    to r2 : ldw (r10) : inc r10 : inc r10
    to r3 : ldw (r10) : inc r10 : inc r10

    lms r0, (!V_SA_LO) : with r2 : sub r0
    lms r0, (!V_SA_HI) : with r3 : sbc r0

    lms r0, (!V_CO_IDX)
    add r0 : add r0
    lms r1, (!V_BIASPTR) : to r14 : add r1
    getb : inc r14 : getbh : inc r14
    with r2 : add r0
    getb : inc r14 : getbh
    with r3 : adc r0

    lms r12, (!V_PRESHIFT)
    moves r12, r12
    beq .sh_done : nop
    bmi .sh_left : nop
.sh_right:
    with r3 : asr
    with r2 : ror
    dec r12
    bne .sh_right : nop
    bra .sh_done : nop
.sh_left:
    from r9 : sub r12 : move r12, r0
.shl_lp:
    with r2 : add r2
    with r3 : rol
    dec r12
    bne .shl_lp : nop
.sh_done:

    moves r1, r2
    bmi .lo_neg : nop
    moves r3, r3
    beq .i16_ok : nop
    bra .clamp16 : nop
.lo_neg:
    from r3 : add #1
    beq .i16_ok : nop
.clamp16:
    moves r3, r3
    bmi .min16 : nop
    iwt r1, #$7FFF
    bra .i16_ok : nop
.min16:
    iwt r1, #$8000
.i16_ok:

    lms r0, (!V_CO_IDX) : add r0
    lms r4, (!V_MULTPTR) : to r14 : add r4
    to r6 : getb : inc r14
    with r6 : getbh
    from r1 : fmult
    adc r9

    lms r1, (!V_OUTMODE)
    moves r1, r1
    bne .no_bias128 : nop
    iwt r1, #128
    add r1
.no_bias128:
    moves r0, r0
    bpl .ge0 : nop
    ibt r0, #0
.ge0:
    iwt r1, #255
    cmp r1
    blt .le255 : nop
    move r0, r1
.le255:
    lms r1, (!V_CUR_OUT)
    stb (r1) : inc r1
    sms (!V_CUR_OUT), r1

    lms r0, (!V_CO_IDX) : inc r0 : sms (!V_CO_IDX), r0
    dec r11
    beq .req4_done : nop
    iwt r15, #.req4_lp
    nop
.req4_done:

    lms r0, (!V_CO_IDX)
    lms r1, (!V_COUT)
    cmp r1
    beq .pix_next : nop
    iwt r15, #.co_grp_loop
    nop

.pix_next:
    lms r0, (!V_CUR_IN)
    lms r1, (!V_CIN)
    add r1
    sms (!V_CUR_IN), r0
    lms r0, (!V_PIX_LEFT) : dec r0 : sms (!V_PIX_LEFT), r0
    beq .pw_done : nop
    iwt r15, #.pix_loop
    nop

.pw_done:
    lms r15, (!V_RET)
    nop

GsuBlock2End:
assert pc() <= $018600, "GsuBlock2 (GsuRunPWBody) exceeded 512 bytes!"

; ============================================================================
; BLOCK 3 ($01:8600): GsuRunDW — Depthwise 3x3 Pixel & 9-Tap Pointer Setup
; ============================================================================
org $018600

GsuBlock3Start:
GsuRunDW:
    cache
    sms (!V_RET), r11
    %gsu_call(LoadLayerHdr)
    cache
    ; Fix DWLayer multptr & wptr (uses V_CIN = c instead of V_COUT = 9!)
    lms r2, (!V_CIN)
    sms (!V_C), r2
    lms r1, (!V_BIASPTR)
    from r2 : add r2 : add r0 : add r1
    sms (!V_MULTPTR), r0
    move r1, r0
    from r2 : add r2 : add r1
    sms (!V_WPTR), r0

    lms r6, (!V_C)
    lms r0, (!V_W_FULL)
    lmult
    sms (!V_ROW_STRIDE), r4

    lms r0, (!V_OUTPTR) : sms (!V_CUR_OUT), r0
    lms r0, (!V_Y_OUT_LO) : sms (!V_GY), r0

.dw_y_lp:
    ibt r0, #0 : sms (!V_GX), r0
.dw_x_lp:
    ibt r7, #!V_TAP0
    ibt r8, #-1
.dy_lp:
    lms r0, (!V_GY) : add r8
    bmi .row_oob : nop
    lms r1, (!V_H_FULL) : cmp r1
    bge .row_oob : nop
    lms r1, (!V_Y_IN_LO) : sub r1
    lms r6, (!V_ROW_STRIDE)
    lmult
    lms r0, (!V_INPTR) : to r9 : add r4

    ibt r10, #-1
.dx_lp:
    lms r0, (!V_GX) : add r10
    bmi .tap_zero : nop
    lms r1, (!V_W_FULL) : cmp r1
    bge .tap_zero : nop
    lms r6, (!V_C)
    lmult
    from r9 : add r4
    bra .tap_st : nop
.tap_zero:
    ibt r0, #0
.tap_st:
    stw (r7) : inc r7 : inc r7
    inc r10
    ibt r0, #2 : from r10 : cmp r0
    bne .dx_lp : nop
    bra .dy_next : nop

.row_oob:
    ibt r0, #0
    stw (r7) : inc r7 : inc r7
    stw (r7) : inc r7 : inc r7
    stw (r7) : inc r7 : inc r7

.dy_next:
    inc r8
    ibt r0, #2 : from r8 : cmp r0
    bne .dy_lp : nop

    %gsu_call(GsuRunDWChan)
    cache

    lms r0, (!V_GX) : inc r0 : sms (!V_GX), r0
    lms r1, (!V_W_FULL) : cmp r1
    beq .dw_y_next : nop
    iwt r15, #.dw_x_lp
    nop
.dw_y_next:
    lms r0, (!V_GY) : inc r0 : sms (!V_GY), r0
    lms r1, (!V_Y_OUT_HI) : inc r1 : cmp r1
    beq .dw_done : nop
    iwt r15, #.dw_y_lp
    nop
.dw_done:
    lms r15, (!V_RET)
    nop

GsuBlock3End:
assert pc() <= $018800, "GsuBlock3 (GsuRunDW) exceeded 512 bytes!"

; ============================================================================
; BLOCK 4 ($01:8800): GsuRunDWChan — All C Channels x 9 Taps + Inline Requant!
; ============================================================================
org $018800

GsuBlock4Start:
GsuRunDWChan:
    cache
    sms (!V_RET2), r11
    lms r0, (!V_WBANK) : romb
    lms r0, (!V_WPTR)  : sms (!V_WCUR), r0
    ibt r0, #0         : sms (!V_CO_IDX), r0
    ibt r9, #0

.dwc_lp:
    lms r14, (!V_WCUR)
    lms r8, (!V_CO_IDX)
    ibt r2, #0 : ibt r3, #0
    ibt r7, #0
    ibt r10, #!V_TAP0
    ibt r12, #9
    move r13, r15
.tap9_lp:
    ldw (r10) : inc r10 : inc r10
    moves r0, r0
    beq .t_pad128 : nop
    to r1 : add r8
    to r6 : ldb (r1)
    bra .t_mac : nop
.t_pad128:
    iwt r6, #128
.t_mac:
    getb : inc r14
    umult r6
    with r2 : add r0
    with r3 : adc r9
    with r7 : add r6
    loop
    nop

    sms (!V_WCUR), r14

    from r7 : to r1 : swap
    from r1 : to r4 : lob
    iwt r5, #$FF00
    from r1 : and r5
    with r4 : lsr
    ror
    with r2 : sub r0
    with r3 : sbc r4

    from r8 : add r8 : add r0
    lms r1, (!V_BIASPTR) : to r14 : add r1
    getb : inc r14 : getbh : inc r14
    with r2 : add r0
    getb : inc r14 : getbh
    with r3 : adc r0

    lms r12, (!V_PRESHIFT)
    moves r12, r12
    beq .dw_sh_ok : nop
    bmi .dw_sh_l : nop
.dw_sh_r:
    with r3 : asr
    with r2 : ror
    dec r12
    bne .dw_sh_r : nop
    bra .dw_sh_ok : nop
.dw_sh_l:
    from r9 : sub r12 : move r12, r0
.dw_shl_lp:
    with r2 : add r2
    with r3 : rol
    dec r12
    bne .dw_shl_lp : nop
.dw_sh_ok:

    moves r1, r2
    bmi .dw_ln : nop
    moves r3, r3
    beq .dw_i16 : nop
    bra .dw_c16 : nop
.dw_ln:
    from r3 : add #1
    beq .dw_i16 : nop
.dw_c16:
    moves r3, r3
    bmi .dw_m16 : nop
    iwt r1, #$7FFF
    bra .dw_i16 : nop
.dw_m16:
    iwt r1, #$8000
.dw_i16:

    from r8 : add r8
    lms r4, (!V_MULTPTR) : to r14 : add r4
    to r6 : getb : inc r14
    with r6 : getbh
    from r1 : fmult
    adc r9
    iwt r1, #128
    add r1
    bpl .dw_ge0 : nop
    ibt r0, #0
.dw_ge0:
    iwt r1, #255
    cmp r1
    blt .dw_le255 : nop
    move r0, r1
.dw_le255:
    lms r1, (!V_CUR_OUT)
    stb (r1) : inc r1
    sms (!V_CUR_OUT), r1

    from r8 : add #1 : sms (!V_CO_IDX), r0
    lms r1, (!V_C) : cmp r1
    beq .dwc_done : nop
    iwt r15, #.dwc_lp
    nop
.dwc_done:
    lms r15, (!V_RET2)
    nop

GsuBlock4End:
assert pc() <= $018A00, "GsuBlock4 (GsuRunDWChan) exceeded 512 bytes!"

; ============================================================================
; BLOCK 5 ($01:8A00): GsuRmsNormAda — Per-Pixel Channel RMSNorm + Fused Style
; ============================================================================
org $018A00

GsuBlock5Start:
GsuRmsNormAda:
    cache
    sms (!V_RET), r11
    ibt r0, #!LUT_BANK : romb
    lms r0, (!V_INPTR) : sms (!V_CUR_IN), r0
    lms r0, (!V_NPIX)  : sms (!V_PIX_LEFT), r0
    ibt r9, #0

.rn_pix_lp:
    lms r1, (!V_CUR_IN)
    lms r12, (!V_C)
    ibt r2, #0 : ibt r3, #0
    iwt r5, #128
    move r13, r15
.sq_lp:
    ldb (r1) : inc r1
    sub r5
    mult r0
    with r2 : add r0
    with r3 : adc r9
    loop
    nop

    ibt r12, #4
.ms4:
    with r3 : lsr : with r2 : ror
    dec r12 : bne .ms4 : nop
    lms r0, (!V_C)
    ibt r1, #16 : cmp r1 : beq .have_ms : nop
    with r3 : lsr : with r2 : ror
    ibt r1, #32 : cmp r1 : beq .have_ms : nop
    ibt r1, #48 : cmp r1 : beq .ms_mul3 : nop
    with r3 : lsr : with r2 : ror
    ibt r1, #64 : cmp r1 : beq .have_ms : nop
.ms_mul3:
    iwt r6, #21845
    from r2 : fmult : rol
    move r2, r0
.have_ms:
    iwt r1, #256
    from r2 : cmp r1
    bge .use_hi : nop
    from r2 : add r2
    iwt r1, #!INVSQRT_LO
    bra .do_lut : nop
.use_hi:
    ibt r12, #6
.ms_s6:
    with r2 : lsr : dec r12 : bne .ms_s6 : nop
    iwt r1, #255 : from r2 : cmp r1
    blt .hi_ok : nop
    move r2, r1
.hi_ok:
    from r2 : add r2
    iwt r1, #!INVSQRT_HI
.do_lut:
    to r14 : add r1
    to r7 : getb : inc r14
    with r7 : getbh

    lms r1, (!V_CUR_IN)
    lms r4, (!V_STYLE_PTR)
    lms r12, (!V_C)
    iwt r5, #128
    move r13, r15
.rn_ch_lp:
    ldb (r1)
    sub r5
    lob : swap
    move r6, r7
    fmult
    to r6 : ldw (r4) : inc r4 : inc r4
    fmult : rol
    to r2 : ldw (r4) : inc r4 : inc r4
    add r2
    add r5
    bpl .rn_ge0 : nop
    ibt r0, #0
.rn_ge0:
    iwt r2, #255 : cmp r2 : blt .rn_le : nop
    move r0, r2
.rn_le:
    stb (r1) : inc r1
    loop
    nop

    sms (!V_CUR_IN), r1
    lms r0, (!V_PIX_LEFT) : dec r0 : sms (!V_PIX_LEFT), r0
    beq .rn_done : nop
    iwt r15, #.rn_pix_lp
    nop
.rn_done:
    lms r15, (!V_RET)
    nop

GsuBlock5End:
assert pc() <= $018C00, "GsuBlock5 (GsuRmsNormAda) exceeded 512 bytes!"

; ============================================================================
; BLOCK 6 ($01:8C00): GsuBilinear2x — Exact Integer Bilinear 2x Upsample
; ============================================================================
org $018C00

GsuBlock6Start:
GsuBilinear2x:
    cache
    sms (!V_RET), r11
    lms r6, (!V_C)
    lms r0, (!V_SRC_W)
    add r0 : sms (!V_DST_W), r0
    lms r0, (!V_SRC_W)
    lmult
    sms (!V_SRC_STRIDE), r4
    lms r0, (!V_OUTPTR) : sms (!V_CUR_OUT), r0
    lms r0, (!V_Y_OUT_LO) : sms (!V_GY), r0

.bi_y_lp:
    lms r0, (!V_GY)
    to r2 : lsr
    ibt r1, #1 : and r1
    bne .y_odd : nop
    from r2 : sub #1
    bpl .y1_ok : nop
    ibt r0, #0
    bra .y1_ok : nop
.y_odd:
    from r2 : add #1
    lms r1, (!V_SRC_H) : dec r1 : cmp r1
    blt .y1_ok : nop
    move r0, r1
.y1_ok:
    move r3, r0
    lms r6, (!V_SRC_STRIDE)
    lms r1, (!V_SRC_Y0)
    from r2 : sub r1 : lmult
    lms r0, (!V_INPTR) : to r8 : add r4
    from r3 : sub r1 : lmult
    lms r0, (!V_INPTR) : to r9 : add r4

    ibt r0, #0 : sms (!V_GX), r0
.bi_x_lp:
    lms r0, (!V_GX)
    to r2 : lsr
    ibt r1, #1 : and r1
    bne .x_odd : nop
    from r2 : sub #1
    bpl .x1_ok : nop
    ibt r0, #0
    bra .x1_ok : nop
.x_odd:
    from r2 : add #1
    lms r1, (!V_SRC_W) : dec r1 : cmp r1
    blt .x1_ok : nop
    move r0, r1
.x1_ok:
    move r3, r0
    lms r6, (!V_C)
    from r2 : lmult : move r2, r4
    from r3 : lmult : move r3, r4

    from r8 : to r1 : add r2
    from r8 : to r4 : add r3
    from r9 : to r5 : add r2
    from r9 : to r7 : add r3
    lms r10, (!V_CUR_OUT)
    lms r12, (!V_C)
    move r13, r15
.bi_c_lp:
    to r6 : ldb (r1) : inc r1
    ibt r0, #9 : umult r6
    move r11, r0
    to r2 : ldb (r4) : inc r4
    to r3 : ldb (r5) : inc r5
    from r2 : to r6 : add r3
    from r6 : add r6 : add r6
    with r11 : add r0
    ldb (r7) : inc r7
    with r11 : add r0
    from r11 : add #8
    lsr : lsr : lsr : lsr
    stb (r10) : inc r10
    loop
    nop

    sms (!V_CUR_OUT), r10
    lms r0, (!V_GX) : inc r0 : sms (!V_GX), r0
    lms r1, (!V_DST_W) : cmp r1
    beq .bi_y_next : nop
    iwt r15, #.bi_x_lp
    nop
.bi_y_next:
    lms r0, (!V_GY) : inc r0 : sms (!V_GY), r0
    lms r1, (!V_Y_OUT_HI) : inc r1 : cmp r1
    beq .bi_done : nop
    iwt r15, #.bi_y_lp
    nop
.bi_done:
    lms r15, (!V_RET)
    nop

GsuBlock6End:
assert pc() <= $018E00, "GsuBlock6 (GsuBilinear2x) exceeded 512 bytes!"

; ============================================================================
; BLOCK 7 ($01:8E00): GsuSiluInPlace + GsuResAdd + GsuCopyRom
; ============================================================================
org $018E00

GsuBlock7Start:
GsuSiluInPlace:
    cache
    ibt r0, #!LUT_BANK : romb
    lms r1, (!V_INPTR)
    lms r12, (!V_NBYTES)
    iwt r2, #!SILU_LUT
    move r13, r15
.silu_lp:
    ldb (r1)
    to r14 : add r2
    getb
    stb (r1)
    loop
    inc r1
    jmp r11
    nop

GsuResAdd:
    cache
    lms r1, (!V_RES_PTR)
    lms r2, (!V_INPTR)
    lms r3, (!V_OUTPTR)
    lms r12, (!V_NBYTES)
    iwt r4, #128
    iwt r5, #255
    move r13, r15
.res_lp:
    ldb (r1) : inc r1
    to r6 : ldb (r2) : inc r2
    add r6
    sub r4
    bpl .ra_ge0 : nop
    ibt r0, #0
.ra_ge0:
    cmp r5 : blt .ra_le : nop
    move r0, r5
.ra_le:
    stb (r3)
    loop
    inc r3
    jmp r11
    nop

GsuCopyRom:
    sms (!V_RET), r11
    %gsu_call(LoadRecPtr)
    cache
    lms r14, (!V_WADDR)
    lms r1, (!V_OUTPTR)
    lms r12, (!V_NBYTES)
    move r13, r15
.cp_lp:
    getb : inc r14
    stb (r1)
    loop
    inc r1
    lms r15, (!V_RET)
    nop

; Zero V_NBYTES (even) starting at V_OUTPTR (16-bit word stores)
GsuZeroMem:
    cache
    lms r1, (!V_OUTPTR)
    lms r0, (!V_NBYTES) : lsr : move r12, r0
    ibt r0, #0
    move r13, r15
.zm_lp:
    stw (r1) : inc r1
    loop
    inc r1
    jmp r11
    nop

; Copy V_NBYTES (even) from V_INPTR -> V_OUTPTR (forward 16-bit word copy)
GsuCopyMem:
    cache
    lms r1, (!V_INPTR)
    lms r2, (!V_OUTPTR)
    lms r0, (!V_NBYTES) : lsr : move r12, r0
    move r13, r15
.cm_lp:
    ldw (r1) : inc r1 : inc r1
    stw (r2) : inc r2
    loop
    inc r2
    jmp r11
    nop

GsuBlock7End:
assert pc() <= $019000, "GsuBlock7 (Misc) exceeded 512 bytes!"

; ============================================================================
; BLOCK 8 ($01:9000): GsuMapAndStyle — PRNG, Mapping MLP, Class Emb
; ============================================================================
org $019000

GsuBlock8Start:
GsuMapAndStyle:
    cache
    sms (!V_BLK_RET), r11

    ibt r0, #!LUT_BANK : romb
    iwt r14, #!MODEL_CFG
    getb : inc r14 : getbh
    sms (!V_TRUNC_PSI), r0

    iwt r14, #!BAYER_ROM
    iwt r1, #!BAYER_SRAM
    ibt r12, #32
    move r13, r15
.cp_bay:
    getb : inc r14
    stb (r1)
    loop
    inc r1

    ; PRNG: state = (V_SEED ^ 0xACE1); state = (state * 25173 + 13849) & 0xFFFF
    lms r0, (!V_SEED)
    iwt r1, #$ACE1
    xor r1
    move r2, r0
    iwt r1, #!VEC_Z
    iwt r3, #!GAUSS_LUT
    iwt r6, #25173
    iwt r7, #13849
    ibt r12, #32
    move r13, r15
.prng_lp:
    from r2 : lmult
    from r4 : to r2 : add r7
    from r2 : hib
    to r14 : add r3
    getb
    stb (r1)
    loop
    inc r1

    ; map_fc[0] (rec 2): VEC_Z (32) -> VEC_W2 (64)
    ibt r0, #2 : sms (!V_REC_ID), r0
    iwt r0, #!VEC_Z  : sms (!V_INPTR), r0
    iwt r0, #!VEC_W2 : sms (!V_OUTPTR), r0
    ibt r0, #1 : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; Add class_emb_i8[V_COAT] (rec 0) to VEC_W2[0..63]
    ibt r0, #0 : sms (!V_REC_ID), r0
    %gsu_call(LoadRecPtr)
    cache
    lms r0, (!V_COAT)
    add r0 : add r0 : add r0 : add r0 : add r0 : add r0
    lms r1, (!V_WADDR) : to r14 : add r1
    iwt r1, #!VEC_W2
    iwt r5, #255
    ibt r12, #64
    move r13, r15
.cemb_lp:
    ldb (r1)
    to r2 : getbs : inc r14
    add r2
    bpl .ce_ge0 : nop
    ibt r0, #0
.ce_ge0:
    cmp r5 : blt .ce_le : nop
    move r0, r5
.ce_le:
    stb (r1)
    loop
    inc r1

    ; SiLU -> map_fc[1] (rec 3) -> SiLU -> map_fc[2] (rec 4)
    iwt r0, #!VEC_W2 : sms (!V_INPTR), r0
    ibt r0, #64 : sms (!V_NBYTES), r0
    %gsu_call(GsuSiluInPlace)
    ibt r0, #3 : sms (!V_REC_ID), r0
    iwt r0, #!VEC_Z : sms (!V_OUTPTR), r0
    %gsu_call(GsuRunPW)

    iwt r0, #!VEC_Z : sms (!V_INPTR), r0
    %gsu_call(GsuSiluInPlace)
    ibt r0, #4 : sms (!V_REC_ID), r0
    iwt r0, #!VEC_W2 : sms (!V_OUTPTR), r0
    %gsu_call(GsuRunPW)

    iwt r15, #GsuTruncAndStyles
    nop

GsuBlock8End:
assert pc() <= $019200, "GsuBlock8 (GsuMapAndStyle) exceeded 512 bytes!"

; ============================================================================
; BLOCK 9 ($01:9200): GsuTruncAndStyles — Truncation + 8x Fused Style Precomp
; ============================================================================
org $019200

GsuBlock9Start:
GsuTruncAndStyles:
    ibt r0, #1 : sms (!V_REC_ID), r0
    %gsu_call(LoadRecPtr)
    cache
    lms r14, (!V_WADDR)
    iwt r1, #!VEC_W2
    iwt r2, #!VEC_Z
    lms r6, (!V_TRUNC_PSI)
    iwt r4, #128
    iwt r5, #255
    ibt r12, #64
    move r13, r15
.trunc_lp:
    ldb (r1) : inc r1
    sub r4
    to r3 : getbs : inc r14
    sub r3
    fmult : rol
    add r3
    add r4
    bpl .tr_ge0 : nop
    ibt r0, #0
.tr_ge0:
    cmp r5 : blt .tr_le : nop
    move r0, r5
.tr_le:
    stb (r2)
    loop
    inc r2

    iwt r0, #!VEC_Z : sms (!V_INPTR), r0
    ibt r0, #64 : sms (!V_NBYTES), r0
    %gsu_call(GsuSiluInPlace)

    iwt r0, #!STYLE_BUF : sms (!V_STYLE_PTR), r0
    ibt r0, #0 : sms (!V_BLK_ID), r0

.st_blk_lp:
    lms r0, (!V_BLK_ID)
    move r1, r0 : add r0 : add r0 : add r1
    add #10
    sms (!V_BLK_REC), r0
    add #2
    sms (!V_REC_ID), r0
    iwt r0, #!VEC_Z   : sms (!V_INPTR), r0
    iwt r0, #!ADA_TMP : sms (!V_OUTPTR), r0
    ibt r0, #1        : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    lms r0, (!V_BLK_REC) : inc r0 : sms (!V_REC_ID), r0
    %gsu_call(LoadRecPtr)
    cache
    lms r14, (!V_WADDR)
    lms r0, (!V_COUT) : lsr
    move r12, r0
    iwt r1, #!ADA_TMP
    to r2 : add r1
    lms r7, (!V_STYLE_PTR)
    iwt r5, #128
.st_ch_lp:
    ldb (r2) : inc r2
    iwt r8, #96 : sub r8     ; 32 + (scale_u8 - 128) = scale_u8 - 96!
    move r6, r0
    getb : inc r14 : getbh : inc r14
    to r3 : lmult
    ibt r8, #5
.st_asr5:
    with r3 : asr : with r4 : ror
    dec r8 : bne .st_asr5 : nop
    moves r0, r4
    bmi .sg_ln : nop
    moves r3, r3 : beq .sg_ok : nop
    bra .sg_c16 : nop
.sg_ln:
    from r3 : add #1 : bne .sg_c16 : nop
    move r0, r4 : bra .sg_ok : nop
.sg_c16:
    moves r3, r3 : bmi .sg_m16 : nop
    iwt r0, #$7FFF : bra .sg_ok : nop
.sg_m16:
    iwt r0, #$8000
.sg_ok:
    stw (r7) : inc r7 : inc r7
    ldb (r1) : inc r1
    sub r5
    stw (r7) : inc r7 : inc r7
    dec r12
    beq .st_blk_next : nop
    iwt r15, #.st_ch_lp
    nop

.st_blk_next:
    sms (!V_STYLE_PTR), r7
    lms r0, (!V_BLK_ID) : inc r0 : sms (!V_BLK_ID), r0
    ibt r1, #8 : cmp r1
    beq .st_out_norm : nop
    iwt r15, #.st_blk_lp
    nop

.st_out_norm:
    ibt r0, #50 : sms (!V_REC_ID), r0
    %gsu_call(LoadRecPtr)
    cache
    lms r14, (!V_WADDR)
    iwt r1, #!OUT_STYLE
    ibt r2, #0
    ibt r12, #16
    move r13, r15
.on_lp:
    getb : inc r14 : getbh : inc r14
    stw (r1) : inc r1 : inc r1
    from r2 : stw (r1) : inc r1 : inc r1
    loop
    nop
    lms r15, (!V_BLK_RET)
    nop

GsuBlock9End:
assert pc() <= $019400, "GsuBlock9 (GsuTruncAndStyles) exceeded 512 bytes!"

; ============================================================================
; BLOCK 10 ($01:9400): GsuRunBlock — Shared StyleConvNeXtBlock Runner!
; Inputs: V_BLK_ID, V_INPTR (x_in), V_OUTPTR (h_out), V_MID_BUF (pw1 scratch),
;         V_RES_PTR (x_crop), V_STYLE_PTR, V_C, V_W_FULL, V_H_FULL,
;         V_Y_IN_LO, V_Y_OUT_LO, V_Y_OUT_HI.
; Writes final block output (x_crop + h) into V_OUTPTR (saved in V_TMP0)!
; ============================================================================
org $019400

GsuBlock10Start:
GsuRunBlock:
    cache
    sms (!V_BLK_RET), r11
    lms r0, (!V_OUTPTR) : sms (!V_TMP0), r0

    ; base_rec = 10 + V_BLK_ID * 5
    lms r0, (!V_BLK_ID)
    move r1, r0 : add r0 : add r0 : add r1 : add #10
    sms (!V_BLK_REC), r0

    ; 1. dw_conv3x3 (base_rec + 0): V_INPTR -> V_OUTPTR (V_TMP0)
    sms (!V_REC_ID), r0
    %gsu_call(GsuRunDW)

    ; V_NPIX = (V_Y_OUT_HI - V_Y_OUT_LO + 1) * V_W_FULL
    lms r0, (!V_Y_OUT_HI)
    lms r1, (!V_Y_OUT_LO) : sub r1 : inc r0
    lms r6, (!V_W_FULL) : lmult
    sms (!V_NPIX), r4
    sms (!V_TMP1), r4        ; save total NPIX!

    ; 2. RMSNorm + Fused StyleMod (in-place on V_TMP0)
    lms r0, (!V_TMP0) : sms (!V_INPTR), r0
    %gsu_call(GsuRmsNormAda)

    ; 3. pw1 -> SiLU -> pw2 (split into two 128-pix halves if Stage 2 NPIX == 256!)
    lms r0, (!V_TMP1)
    iwt r1, #256 : cmp r1
    beq .blk_split : nop

    ; Single-chunk pw1 -> SiLU -> pw2
    lms r0, (!V_BLK_REC) : add #3 : sms (!V_REC_ID), r0
    lms r0, (!V_TMP0)    : sms (!V_INPTR), r0
    lms r0, (!V_MID_BUF) : sms (!V_OUTPTR), r0
    %gsu_call(GsuRunPW)
    lms r6, (!V_COUT) : lms r0, (!V_TMP1) : lmult : sms (!V_NBYTES), r4
    lms r0, (!V_MID_BUF) : sms (!V_INPTR), r0
    %gsu_call(GsuSiluInPlace)
    lms r0, (!V_BLK_REC) : add #4 : sms (!V_REC_ID), r0
    lms r0, (!V_MID_BUF) : sms (!V_INPTR), r0
    lms r0, (!V_TMP0)    : sms (!V_OUTPTR), r0
    %gsu_call(GsuRunPW)
    iwt r15, #.blk_resadd
    nop

.blk_split:
    ; Stage 2 (16x16x48 -> mid=72): 2 chunks of 128 pixels (9216B <= 12KB BUF_C!)
    iwt r0, #128 : sms (!V_NPIX), r0
    ; Chunk 0 (offset 0)
    lms r0, (!V_BLK_REC) : add #3 : sms (!V_REC_ID), r0
    lms r0, (!V_TMP0)    : sms (!V_INPTR), r0
    lms r0, (!V_MID_BUF) : sms (!V_OUTPTR), r0
    %gsu_call(GsuRunPW)
    iwt r0, #9216 : sms (!V_NBYTES), r0
    lms r0, (!V_MID_BUF) : sms (!V_INPTR), r0
    %gsu_call(GsuSiluInPlace)
    lms r0, (!V_BLK_REC) : add #4 : sms (!V_REC_ID), r0
    lms r0, (!V_MID_BUF) : sms (!V_INPTR), r0
    lms r0, (!V_TMP0)    : sms (!V_OUTPTR), r0
    %gsu_call(GsuRunPW)
    ; Chunk 1 (offset 128 * 48 = 6144)
    lms r0, (!V_TMP0) : iwt r1, #6144 : add r1 : sms (!V_TMP2), r0
    lms r0, (!V_BLK_REC) : add #3 : sms (!V_REC_ID), r0
    lms r0, (!V_TMP2)    : sms (!V_INPTR), r0
    lms r0, (!V_MID_BUF) : sms (!V_OUTPTR), r0
    %gsu_call(GsuRunPW)
    iwt r0, #9216 : sms (!V_NBYTES), r0
    lms r0, (!V_MID_BUF) : sms (!V_INPTR), r0
    %gsu_call(GsuSiluInPlace)
    lms r0, (!V_BLK_REC) : add #4 : sms (!V_REC_ID), r0
    lms r0, (!V_MID_BUF) : sms (!V_INPTR), r0
    lms r0, (!V_TMP2)    : sms (!V_OUTPTR), r0
    %gsu_call(GsuRunPW)

.blk_resadd:
    ; 4. Residual add: V_TMP0 = clamp_i8((V_RES_PTR-128) + (V_TMP0-128)) + 128
    lms r6, (!V_C) : lms r0, (!V_TMP1) : lmult : sms (!V_NBYTES), r4
    lms r0, (!V_TMP0) : sms (!V_INPTR), r0 : sms (!V_OUTPTR), r0
    %gsu_call(GsuResAdd)
    lms r15, (!V_BLK_RET)
    nop

GsuBlock10End:
assert pc() <= $019600, "GsuBlock10 (GsuRunBlock) exceeded 512 bytes!"

; ============================================================================
; BLOCK 11 ($01:9600): GsuPlotStrip — Bayer4 -> BGR555 -> 32KB LUT -> 2x2 PLOT!
; Reads 8x64x4 RGB bytes from !S64_MID ($7000), writes 512B Mode 3 indices to
; !STRIP_IDX ($6C00), and plots crisp 2x2 pixels into 128x128 FB ($0400..$43FF)!
; ============================================================================
org $019600

GsuBlock11Start:
GsuPlotStrip:
    cache
    ibt r0, #!LUT_BANK : romb
    iwt r0, #!S64_MID   : sms (!V_PLOT_SRC), r0
    iwt r0, #!STRIP_IDX : sms (!V_PLOT_IDX), r0
    ibt r0, #0          : sms (!V_PLOT_ROW), r0

.pl_row_lp:
    ibt r0, #0 : sms (!V_PLOT_COL), r0
    lms r0, (!V_Y64_LO)
    lms r1, (!V_PLOT_ROW) : add r1
    sms (!V_GY), r0          ; gy = y64_lo + row

.pl_col_lp:
    ; d = BAYER_SRAM[(gy & 3)*4 + (col & 3)] -> R3
    lms r0, (!V_GY) : and #3 : add r0 : add r0 : move r2, r0
    lms r0, (!V_PLOT_COL) : and #3 : add r2
    iwt r1, #!BAYER_SRAM : to r4 : add r1
    to r3 : ldb (r4)         ; R3 = d (0..7)

    lms r4, (!V_PLOT_SRC)
    iwt r5, #31
    ; r5 = min(31, (r8 + d) >> 3) -> R7
    ldb (r4) : inc r4
    add r3 : lsr : lsr : lsr
    cmp r5 : blt .r5_ok : nop : move r0, r5
.r5_ok:
    move r7, r0

    ; g5 = min(31, (g8 + d) >> 3) -> R8 (shifted << 5)
    ldb (r4) : inc r4
    add r3 : lsr : lsr : lsr
    cmp r5 : blt .g5_ok : nop : move r0, r5
.g5_ok:
    add r0 : add r0 : add r0 : add r0 : add r0
    or r7 : move r7, r0      ; R7 = (g5 << 5) | r5

    ; b5 = min(31, (b8 + d) >> 3) -> shifted << 10 = (b5 << 2) << 8 via swap!
    ldb (r4) : inc r4 : inc r4 ; skip pad byte 3!
    sms (!V_PLOT_SRC), r4
    add r3 : lsr : lsr : lsr
    cmp r5 : blt .b5_ok : nop : move r0, r5
.b5_ok:
    add r0 : add r0 : swap   ; b5 << 10!
    or r7                    ; R0 = bgr555 (0..32767)

    ; 1 single GETB from 32KB RGB555_LUT at $41:0000!
    move r14, r0
    getb                     ; R0 = mode3_idx (4..255)!

    ; Save raw index to STRIP_IDX
    lms r4, (!V_PLOT_IDX)
    stb (r4) : inc r4
    sms (!V_PLOT_IDX), r4

    ; Hardware COLOR + 2x2 PLOT into 128x128 Mode 3 FB!
    color
    lms r0, (!V_PLOT_COL) : to r1 : add r0 ; R1 = col * 2
    lms r0, (!V_GY)       : to r2 : add r0 ; R2 = gy * 2
    plot
    plot
    dec r1 : dec r1 : inc r2
    plot
    plot

    lms r0, (!V_PLOT_COL) : inc r0 : sms (!V_PLOT_COL), r0
    ibt r1, #64 : cmp r1
    beq .pl_row_next : nop
    iwt r15, #.pl_col_lp
    nop

.pl_row_next:
    lms r0, (!V_PLOT_ROW) : inc r0 : sms (!V_PLOT_ROW), r0
    ibt r1, #2 : cmp r1
    beq .pl_done : nop
    iwt r15, #.pl_row_lp
    nop

.pl_done:
    rpix                     ; Flush GSU-2 hardware PLOT pixel cache to SRAM!
    stop
    nop

GsuBlock11End:
assert pc() <= $019800, "GsuBlock11 (GsuPlotStrip) exceeded 512 bytes!"

; ============================================================================
; BLOCK 12 ($01:9800): GsuGlobalOrch — Clear FB + Mapping + Stages 0, 1, 2
; ============================================================================
org $019800

GsuBlock12Start:
GsuGlobalOrch:
    ; 0. Clear 16 KB Mode 3 PLOT FB ($0400..$43FF) so half-tile DMAs stay spotless!
    iwt r0, #!FB_BASE : sms (!V_OUTPTR), r0
    iwt r0, #16384    : sms (!V_NBYTES), r0
    %gsu_call(GsuZeroMem)

    ; 1. PRNG + Mapping MLP + Truncation + Precompute all 8 block styles
    %gsu_call(GsuMapAndStyle)

    ; 2. Copy const_4x4_u8 (rec 5, 1536B) -> BUF_A ($7000)
    ibt r0, #5 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_A : sms (!V_OUTPTR), r0
    iwt r0, #1536   : sms (!V_NBYTES), r0
    %gsu_call(GsuCopyRom)

    ; ---- STAGE 0 (4x4, C=96, 2 blocks: bi=0,1) ----
    ibt r0, #4 : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    ibt r0, #0 : sms (!V_Y_IN_LO), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #3 : sms (!V_Y_OUT_HI), r0
    iwt r0, #96 : sms (!V_C), r0
    iwt r0, #!BUF_C : sms (!V_MID_BUF), r0

    ; s0b0: BUF_A -> BUF_B
    ibt r0, #0 : sms (!V_BLK_ID), r0
    iwt r0, #!BUF_A    : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!BUF_B    : sms (!V_OUTPTR), r0
    iwt r0, #!STYLE_B0 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunBlock)

    ; s0b1: BUF_B -> BUF_A
    ibt r0, #1 : sms (!V_BLK_ID), r0
    iwt r0, #!BUF_B    : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!BUF_A    : sms (!V_OUTPTR), r0
    iwt r0, #!STYLE_B1 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunBlock)

    ; up_proj[1] (rec 6, 4x4: 96->64): BUF_A -> BUF_B
    ibt r0, #6 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_A : sms (!V_INPTR), r0
    iwt r0, #!BUF_B : sms (!V_OUTPTR), r0
    ibt r0, #16     : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; bilinear 4x4 -> 8x8 (C=64): BUF_B -> BUF_A
    iwt r0, #64 : sms (!V_C), r0
    ibt r0, #4  : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #0  : sms (!V_SRC_Y0), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #7  : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_B : sms (!V_INPTR), r0
    iwt r0, #!BUF_A : sms (!V_OUTPTR), r0
    %gsu_call(GsuBilinear2x)

    ; ---- STAGE 1 (8x8, C=64, 2 blocks: bi=2,3) ----
    ibt r0, #8 : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    ibt r0, #0 : sms (!V_Y_IN_LO), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #7 : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_C : sms (!V_MID_BUF), r0

    ; s1b0: BUF_A -> BUF_B
    ibt r0, #2 : sms (!V_BLK_ID), r0
    iwt r0, #!BUF_A    : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!BUF_B    : sms (!V_OUTPTR), r0
    iwt r0, #!STYLE_B2 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunBlock)

    ; s1b1: BUF_B -> BUF_A
    ibt r0, #3 : sms (!V_BLK_ID), r0
    iwt r0, #!BUF_B    : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!BUF_A    : sms (!V_OUTPTR), r0
    iwt r0, #!STYLE_B3 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunBlock)

    stop
    nop

GsuBlock12End:
assert pc() <= $019A00, "GsuBlock12 (GsuGlobalOrch) exceeded 512 bytes!"

; ============================================================================
; BLOCK 13 ($01:9A00): GsuGlobalOrch2 (8->16 + s2b0) & GsuGlobalOrch3 (s2b1 + up3)
; ============================================================================
org $019A00

GsuBlock13Start:
GsuGlobalOrch2:
    ; up_proj[2] (rec 7, 8x8: 64->48): BUF_A -> BUF_B
    ibt r0, #7 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_A : sms (!V_INPTR), r0
    iwt r0, #!BUF_B : sms (!V_OUTPTR), r0
    ibt r0, #64     : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; bilinear 8x8 -> 16x16 (C=48): BUF_B -> BUF_A
    ibt r0, #48 : sms (!V_C), r0
    ibt r0, #8  : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #0  : sms (!V_SRC_Y0), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #15 : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_B : sms (!V_INPTR), r0
    iwt r0, #!BUF_A : sms (!V_OUTPTR), r0
    %gsu_call(GsuBilinear2x)

    ; ---- STAGE 2 (16x16, C=48, 2 blocks: bi=4,5) ----
    ibt r0, #16 : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    ibt r0, #0  : sms (!V_Y_IN_LO), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #15 : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_C : sms (!V_MID_BUF), r0

    ; s2b0: BUF_A -> BUF_B
    ibt r0, #4 : sms (!V_BLK_ID), r0
    iwt r0, #!BUF_A    : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!BUF_B    : sms (!V_OUTPTR), r0
    iwt r0, #!STYLE_B4 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunBlock)

    stop
    nop

GsuGlobalOrch3:
    ; s2b1: BUF_B -> BUF_A (Stage 2 V_W_FULL..V_MID_BUF persist in SRAM!)
    ibt r0, #5 : sms (!V_BLK_ID), r0
    iwt r0, #!BUF_B    : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!BUF_A    : sms (!V_OUTPTR), r0
    iwt r0, #!STYLE_B5 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunBlock)

    ; up_proj[3] (rec 8, 16x16: 48->32): BUF_A -> RES16_BUF ($4400, 8KB resident!)
    ibt r0, #8 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_A     : sms (!V_INPTR), r0
    iwt r0, #!RES16_BUF : sms (!V_OUTPTR), r0
    iwt r0, #256        : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    stop
    nop

GsuBlock13End:
assert pc() <= $019C00, "GsuBlock13 (GsuGlobalOrch2) exceeded 512 bytes!"

; ============================================================================
; BLOCK 14 ($01:9C00): GsuStripOrch — 32-Slice Sliding-Window Stage 3!
; V_STRIP = k (0..31), output rows y64 = 2k, 2k+1 (ZERO halo recomputation!)
; ============================================================================
org $019C00

GsuBlock14Start:
GsuStripOrch:
    cache
    lms r0, (!V_STRIP)
    add r0                   ; y64_lo = k * 2
    sms (!V_Y64_LO), r0
    inc r0                   ; y64_hi = k * 2 + 1
    sms (!V_Y64_HI), r0

    lms r0, (!V_STRIP)
    moves r0, r0
    beq .k_zero : nop
    ibt r1, #31 : cmp r1
    beq .go_o2 : nop
    iwt r15, #.k_mid
    nop
.go_o2:
    iwt r15, #GsuStripOrch2  ; k == 31: Stage 3 already complete!
    nop

; ---- k == 0: S32_IN[0..2] -> Stage 3[0..1] -> up_proj4[0..1] ----
.k_zero:
    ibt r0, #32 : sms (!V_C), r0
    ibt r0, #16 : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #0  : sms (!V_SRC_Y0), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #2  : sms (!V_Y_OUT_HI), r0
    iwt r0, #!RES16_BUF : sms (!V_INPTR), r0
    iwt r0, #!S32_IN    : sms (!V_OUTPTR), r0
    %gsu_call(GsuBilinear2x)

    ibt r0, #6  : sms (!V_BLK_ID), r0
    ibt r0, #32 : sms (!V_C), r0 : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    ibt r0, #0  : sms (!V_Y_IN_LO), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #1  : sms (!V_Y_OUT_HI), r0
    iwt r0, #!S32_IN   : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!S32_OUT  : sms (!V_OUTPTR), r0
    iwt r0, #!S32_MID  : sms (!V_MID_BUF), r0
    iwt r0, #!STYLE_B6 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunBlock)

    ibt r0, #64 : sms (!V_NPIX), r0
    ibt r0, #9  : sms (!V_REC_ID), r0
    iwt r0, #!S32_OUT  : sms (!V_INPTR), r0
    iwt r0, #!S32_PROJ : sms (!V_OUTPTR), r0
    %gsu_call(GsuRunPW)

    iwt r15, #GsuStripOrch2
    nop

; ---- 1 <= k <= 30: <=1 new S32_IN row, 1 Stage 3 row, 1 up_proj4 row ----
.k_mid:
    lms r0, (!V_STRIP)
    ibt r1, #30 : cmp r1
    bge .skip_b32 : nop
    add #2 : sms (!V_Y_OUT_LO), r0 : sms (!V_Y_OUT_HI), r0
    ibt r0, #32 : sms (!V_C), r0
    ibt r0, #16 : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #0  : sms (!V_SRC_Y0), r0
    iwt r0, #!RES16_BUF     : sms (!V_INPTR), r0
    iwt r0, #(!S32_IN+2048) : sms (!V_OUTPTR), r0
    %gsu_call(GsuBilinear2x)

.skip_b32:
    ibt r0, #6  : sms (!V_BLK_ID), r0
    ibt r0, #32 : sms (!V_C), r0 : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    lms r0, (!V_STRIP) : sms (!V_Y_IN_LO), r0
    inc r0 : sms (!V_Y_OUT_LO), r0 : sms (!V_Y_OUT_HI), r0
    iwt r0, #!S32_IN        : sms (!V_INPTR), r0
    iwt r0, #(!S32_IN+1024) : sms (!V_RES_PTR), r0
    iwt r0, #!S32_OUT       : sms (!V_OUTPTR), r0
    iwt r0, #!S32_MID       : sms (!V_MID_BUF), r0
    iwt r0, #!STYLE_B6      : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunBlock)

    ibt r0, #32 : sms (!V_NPIX), r0
    ibt r0, #9  : sms (!V_REC_ID), r0
    iwt r0, #!S32_OUT        : sms (!V_INPTR), r0
    iwt r0, #(!S32_PROJ+512) : sms (!V_OUTPTR), r0
    %gsu_call(GsuRunPW)

    iwt r15, #GsuStripOrch2
    nop

GsuBlock14End:
assert pc() <= $019E00, "GsuBlock14 (GsuStripOrch) exceeded 512 bytes!"

; ============================================================================
; BLOCK 15 ($01:9E00): GsuStripOrch2 — Bilinear 32->64 + Stage 4 + Head + Shift!
; ============================================================================
org $019E00

GsuBlock15Start:
GsuStripOrch2:
    cache
    ; 4. Bilinear 32->64 (C=16): S32_PROJ -> S64_IN
    ibt r0, #16 : sms (!V_C), r0
    ibt r0, #32 : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    iwt r0, #!S32_PROJ : sms (!V_INPTR), r0
    lms r0, (!V_STRIP)
    sms (!V_SRC_Y0), r0
    moves r0, r0
    beq .b64_k0 : nop
    ibt r1, #31 : cmp r1
    beq .b64_k31 : nop

    ; 1 <= k <= 30: rows [2k+1 .. 2k+2] -> S64_IN + 2048
    lms r0, (!V_Y64_LO) : inc r0 : sms (!V_Y_OUT_LO), r0
    inc r0 : sms (!V_Y_OUT_HI), r0
    iwt r0, #(!S64_IN+2048) : sms (!V_OUTPTR), r0
    bra .do_b64 : nop

.b64_k0:
    ; k == 0: rows [0..2] -> S64_IN + 1024 (places [1,2] at +2048,+3072!)
    ibt r0, #0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #2 : sms (!V_Y_OUT_HI), r0
    iwt r0, #(!S64_IN+1024) : sms (!V_OUTPTR), r0
    bra .do_b64 : nop

.b64_k31:
    ; k == 31: row [63..63] -> S64_IN + 2048
    ibt r0, #63 : sms (!V_Y_OUT_LO), r0 : sms (!V_Y_OUT_HI), r0
    iwt r0, #(!S64_IN+2048) : sms (!V_OUTPTR), r0

.do_b64:
    %gsu_call(GsuBilinear2x)

    ; 5. Stage 4 Block (bi=7, 64x64, C=16): 2 rows [y64_lo..y64_hi] -> S64_OUT
    ibt r0, #7  : sms (!V_BLK_ID), r0
    ibt r0, #16 : sms (!V_C), r0
    ibt r0, #64 : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    lms r0, (!V_Y64_LO) : sms (!V_Y_OUT_LO), r0
    lms r0, (!V_Y64_HI) : sms (!V_Y_OUT_HI), r0
    lms r0, (!V_STRIP)
    moves r0, r0
    beq .s4_k0 : nop
    lms r0, (!V_Y64_LO) : dec r0 : sms (!V_Y_IN_LO), r0
    iwt r0, #!S64_IN : sms (!V_INPTR), r0
    bra .do_s4 : nop
.s4_k0:
    ibt r0, #0 : sms (!V_Y_IN_LO), r0
    iwt r0, #(!S64_IN+1024) : sms (!V_INPTR), r0
.do_s4:
    iwt r0, #(!S64_IN+1024) : sms (!V_RES_PTR), r0
    iwt r0, #!S64_OUT  : sms (!V_OUTPTR), r0
    iwt r0, #!S64_MID  : sms (!V_MID_BUF), r0
    iwt r0, #!STYLE_B7 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunBlock)

    ; 6. Output Head: out_norm -> SiLU -> to_rgb (128 pixels = 2 rows!)
    ibt r0, #16  : sms (!V_C), r0
    iwt r0, #128 : sms (!V_NPIX), r0
    iwt r0, #!S64_OUT   : sms (!V_INPTR), r0
    iwt r0, #!OUT_STYLE : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRmsNormAda)

    iwt r0, #2048 : sms (!V_NBYTES), r0
    iwt r0, #!S64_OUT : sms (!V_INPTR), r0
    %gsu_call(GsuSiluInPlace)

    ibt r0, #51  : sms (!V_REC_ID), r0
    iwt r0, #!S64_OUT : sms (!V_INPTR), r0
    iwt r0, #!S64_MID : sms (!V_OUTPTR), r0
    iwt r0, #128      : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; 7. Shift rolling windows for slice k+1 (if k < 31)!
    lms r0, (!V_STRIP)
    ibt r1, #31 : cmp r1
    beq .skip_shift : nop
    ibt r1, #30 : cmp r1
    beq .sh_no32 : nop
    iwt r0, #(!S32_IN+1024) : sms (!V_INPTR), r0
    iwt r0, #!S32_IN        : sms (!V_OUTPTR), r0
    iwt r0, #2048           : sms (!V_NBYTES), r0
    %gsu_call(GsuCopyMem)
.sh_no32:
    iwt r0, #(!S32_PROJ+512) : sms (!V_INPTR), r0
    iwt r0, #!S32_PROJ       : sms (!V_OUTPTR), r0
    iwt r0, #512             : sms (!V_NBYTES), r0
    %gsu_call(GsuCopyMem)
    iwt r0, #(!S64_IN+2048) : sms (!V_INPTR), r0
    iwt r0, #!S64_IN        : sms (!V_OUTPTR), r0
    iwt r0, #2048           : sms (!V_NBYTES), r0
    %gsu_call(GsuCopyMem)
.skip_shift:

    ; 8. Bayer4 -> RGB555 LUT -> STRIP_IDX + 2x2 Hardware PLOT (2 rows) -> RPIX -> STOP!
    iwt r15, #GsuPlotStrip
    nop

GsuBlock15End:
assert pc() <= $01A000, "GsuBlock15 (GsuStripOrch2) exceeded 512 bytes!"
