; ============================================================================
; SNES SuperFX (GSU-2 @ 21.47 MHz) Turbo Fast Persian Cat GAN Engine (PCFT v1)
; ============================================================================
; Implements snes-persian-fast/ml/SPEC.md (PCFT v1) bit-for-bit on genuine
; 1993 SuperFX GSU-2 hardware in 64 KB single-bank SRAM (RAMBR = $00):
;   - V_CMD = 0 (~0.7s): PRNG -> Mapping MLP -> Truncation -> 6x Fused Styles
;                -> Stages 0 (4x4, C=64, 2 DS blks), 1 (8x8, C=32, 2 DS blks),
;                   2 (16x16, C=32, 1 DS blk -> RES16_RAW)
;                -> Instant 16x16 Preview Head (prev_norm -> SiLU -> to_rgb_16
;                   -> Bayer4 -> 32KB RGB555_LUT -> PREV16_IDX + 8x8 PLOT!)
;   - V_CMD = 1 (~0.22s/slice, V_STRIP = 0..15):
;                (strip==0: up_proj[3] RES16_RAW -> RES16_BUF)
;                -> Bilinear 16->32 [y32_in_lo..y32_in_hi]
;                -> Stage 3 ConvNeXt (b5, 32x32, C=32, mid=32) [y32_lo..y32_hi]
;                -> out_norm -> SiLU -> to_rgb_ps (32->12, 2x2 Pixel-Shuffle)
;                -> Bayer4 -> 32KB RGB555_LUT -> STRIP_IDX + 2x2 PLOT!
; ============================================================================

; ---- Cart SRAM Direct Variables ($70:0000..$70:01FE, even, RAMBR=$00) ----
!V_CMD        = $0000    ; 0 = global + 16x16 preview, 1 = strip V_STRIP (0..15)
!V_SEED       = $0002    ; uint16 seed (0..65535)
!V_COAT       = $0004    ; uint16 coat_id (0..5)
!V_STRIP      = $0006    ; uint16 strip index (0..15)
!V_RET        = $0008    ; return PC (level 1)
!V_RET2       = $000A    ; return PC (level 2)
!V_REC_ID     = $000C    ; record index 0..43 in Bank $41:$8940 table
!V_WBANK      = $000E    ; record ROM bank ($42..$4F)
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
!V_C          = $0044    ; channel count (32 or 64)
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
!V_BLK_ID     = $0072    ; block index 0..5
!V_RES_PTR    = $0074    ; residual source ptr (x_crop)
!V_MID_BUF    = $0076    ; scratch buffer for pw_out / pw1 output
!V_TMP0       = $0078    ; saved block V_OUTPTR
!V_TMP1       = $007A    ; saved block NPIX
!V_BLK_TYPE   = $007C    ; 0 = DS AdaResBlock (mid=0), 1 = StyleConvNeXt (mid>0)
!V_TMP3       = $007E
!V_Y64_LO     = $0080
!V_Y32_OUT_LO = $0088
!V_Y32_OUT_HI = $008A
!V_Y32_IN_LO  = $008C
!V_Y32_IN_HI  = $008E
!V_BLK_REC    = $0090    ; base record ID (10 + bi*5)
!V_NBYTES     = $0094    ; byte count for SiLU / ResAdd / Copy
!V_TRUNC_PSI  = $0096    ; trunc_psi_q15 loaded from $41:8900
!V_DST_W      = $00A0    ; bilinear dst width (2 * SRC_W)
!V_BLK_RET    = $00A2    ; return PC for GsuRunBlock / GsuMapAndStyle
!V_PLOT_ROW   = $00A4    ; row inside plot loop
!V_PLOT_COL   = $00A6    ; col inside plot loop
!V_PLOT_SRC   = $00A8    ; ptr into RGB buffer
!V_PLOT_IDX   = $00AA    ; ptr into PREV16_IDX / STRIP_IDX buffer

; ---- Fixed SRAM Buffer Addresses (64 KB Single-Bank $70:0000..$FFFF) ----
!VEC_Z        = $02C0    ; 64 B (z_u8 / w_u8)
!VEC_W2       = $0300    ; 64 B (mapping ping-pong)
!ADA_TMP      = $0340    ; 128 B (ada_proj output, max 2*64)
!FB_BASE      = $0400    ; 16 KB (SCBR=$01: 128x128 8bpp Mode 3 PLOT FB)
!RES16_BUF    = $4400    ; 8 KB (16x16x32 post up_proj[3], computed on strip 0!)
!STYLE_BUF    = $6400    ; 1,024 B (6 blocks x ch x 4B: gain_q12, shift_q5)
!STYLE_B0     = $6400    ; 64*4 = 256B
!STYLE_B1     = $6500    ; 64*4 = 256B
!STYLE_B2     = $6600    ; 32*4 = 128B
!STYLE_B3     = $6680    ; 32*4 = 128B
!STYLE_B4     = $6700    ; 32*4 = 128B
!STYLE_B5     = $6780    ; 32*4 = 128B
!OUT_STYLE_16 = $6800    ; 128 B (prev_norm_gamma_q12[32] + 0 shifts)
!OUT_STYLE_32 = $6880    ; 128 B (out_norm_gamma_q12[32] + 0 shifts)
!PREV16_IDX   = $6C00    ; 256 B (16x16 raw Mode 3 palette indices for preview!)
!STRIP_IDX    = $6D00    ; 256 B (4x64 raw Mode 3 palette indices for current strip!)
!BAYER_SRAM   = $6E00    ; 32 B (BAYER4_D3 duplicated)

; Global Phase Arena ($7000..$EFFF = 32 KB)
!BUF_A        = $7000    ; 8 KB ($7000..$8FFF)
!BUF_B        = $9000    ; 8 KB ($9000..$AFFF)
!BUF_C        = $B000    ; 8 KB ($B000..$CFFF)
!RES16_RAW    = $D000    ; 8 KB ($D000..$EFFF: Stage 2 16x16x32, persistent!)

; Strip Phase Arena ($7000..$92FF = 8.75 KB; $D000..$EFFF RES16_RAW untouched!)
!S32_IN       = $7000    ; 4 KB (<=4 x 32 x 32)
!S32_OUT      = $8000    ; 2 KB (2 x 32 x 32)
!S32_MID      = $8800    ; 2 KB (2 x 32 x 32, pw1 scratch)
!S32_RGB12    = $9000    ; 768 B (2 x 32 x 12, to_rgb_ps output)

; ---- Bank $41 ROM Table Offsets ----
!LUT_BANK     = $41
!RGB555_LUT   = $0000    ; 32,768 B
!SILU_LUT     = $8200    ; 256 B
!GAUSS_LUT    = $8300    ; 256 B
!INVSQRT_LO   = $8400    ; 512 B
!INVSQRT_HI   = $8600    ; 512 B
!BAYER_ROM    = $8800    ; 32 B
!MODEL_CFG    = $8900    ; global config words (trunc_psi_q15 at +0)
!REC_TABLE    = $8940    ; 44 x (bank: u16, addr: u16)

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
    bne .go_strip
    nop
    iwt r15, #GsuGlobalOrch
    nop
.go_strip:
    iwt r15, #GsuStripOrch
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
; BLOCK 5 ($01:8A00): GsuRmsNormAda — Pure Bit-Shift Channel RMSNorm + Ada!
; Supports C=32 (>>5) and C=64 (>>6) directly with ZERO division!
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

    ; C in {32, 64}: shift right 5 for 32, or 6 for 64!
    ibt r12, #5
.ms5:
    with r3 : lsr : with r2 : ror
    dec r12 : bne .ms5 : nop
    lms r0, (!V_C)
    ibt r1, #32 : cmp r1 : beq .have_ms : nop
    with r3 : lsr : with r2 : ror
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
; BLOCK 7 ($01:8E00): GsuSiluInPlace + GsuResAdd + GsuCopyRom + GsuCopySram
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

GsuCopySram:
    cache
    lms r1, (!V_INPTR)
    lms r2, (!V_OUTPTR)
    lms r12, (!V_NBYTES)
    move r13, r15
.cs_lp:
    ldb (r1) : inc r1
    stb (r2)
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
; BLOCK 9 ($01:9200): GsuTruncAndStyles — Trunc + 6x Fused Styles + Prev/Out Norms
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
    ibt r1, #6 : cmp r1
    beq .st_out_norms : nop
    iwt r15, #.st_blk_lp
    nop

.st_out_norms:
    ; Load prev_norm_gamma_q12 (rec 40, 32ch) -> OUT_STYLE_16 ($6800)
    ibt r0, #40 : sms (!V_REC_ID), r0
    %gsu_call(LoadRecPtr)
    cache
    lms r14, (!V_WADDR)
    iwt r1, #!OUT_STYLE_16
    ibt r2, #0
    ibt r12, #32
    move r13, r15
.pn_lp:
    getb : inc r14 : getbh : inc r14
    stw (r1) : inc r1 : inc r1
    from r2 : stw (r1) : inc r1 : inc r1
    loop
    nop

    ; Load out_norm_gamma_q12 (rec 42, 32ch) -> OUT_STYLE_32 ($6880)
    ibt r0, #42 : sms (!V_REC_ID), r0
    %gsu_call(LoadRecPtr)
    cache
    lms r14, (!V_WADDR)
    iwt r1, #!OUT_STYLE_32
    ibt r2, #0
    ibt r12, #32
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
; BLOCK 10 ($01:9400): GsuRunBlock — Unified DS AdaResBlock & StyleConvNeXt!
; V_BLK_TYPE == 0: DW -> RMSNorm+Ada -> SiLU -> PW_out(rec+3) -> ResAdd
; V_BLK_TYPE != 0: DW -> RMSNorm+Ada -> PW1(rec+3) -> SiLU -> PW2(rec+4) -> ResAdd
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

    ; 1. dw_conv3x3 (base_rec + 0): V_INPTR -> V_TMP0
    sms (!V_REC_ID), r0
    %gsu_call(GsuRunDW)

    ; V_NPIX = (V_Y_OUT_HI - V_Y_OUT_LO + 1) * V_W_FULL
    lms r0, (!V_Y_OUT_HI)
    lms r1, (!V_Y_OUT_LO) : sub r1 : inc r0
    lms r6, (!V_W_FULL) : lmult
    sms (!V_NPIX), r4
    sms (!V_TMP1), r4

    ; 2. RMSNorm + Fused StyleMod (in-place on V_TMP0)
    lms r0, (!V_TMP0) : sms (!V_INPTR), r0
    %gsu_call(GsuRmsNormAda)

    ; 3. Branch on V_BLK_TYPE (0 = DS AdaResBlock, 1 = StyleConvNeXt)
    lms r0, (!V_BLK_TYPE)
    moves r0, r0
    bne .convnext : nop

    ; ---- DS AdaResBlock (mid == 0): SiLU(V_TMP0) -> pw_out(V_TMP0 -> V_MID_BUF) ----
    lms r6, (!V_C) : lms r0, (!V_TMP1) : lmult : sms (!V_NBYTES), r4
    lms r0, (!V_TMP0) : sms (!V_INPTR), r0
    %gsu_call(GsuSiluInPlace)
    lms r0, (!V_BLK_REC) : add #3 : sms (!V_REC_ID), r0
    lms r0, (!V_TMP0)    : sms (!V_INPTR), r0
    lms r0, (!V_MID_BUF) : sms (!V_OUTPTR), r0
    lms r0, (!V_TMP1)    : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)
    ; ResAdd: V_TMP0 = ResAdd(V_RES_PTR, V_MID_BUF)
    lms r6, (!V_C) : lms r0, (!V_TMP1) : lmult : sms (!V_NBYTES), r4
    lms r0, (!V_MID_BUF) : sms (!V_INPTR), r0
    lms r0, (!V_TMP0)    : sms (!V_OUTPTR), r0
    %gsu_call(GsuResAdd)
    lms r15, (!V_BLK_RET)
    nop

.convnext:
    ; ---- StyleConvNeXt (mid > 0): pw1 -> SiLU -> pw2 -> ResAdd ----
    lms r0, (!V_BLK_REC) : add #3 : sms (!V_REC_ID), r0
    lms r0, (!V_TMP0)    : sms (!V_INPTR), r0
    lms r0, (!V_MID_BUF) : sms (!V_OUTPTR), r0
    lms r0, (!V_TMP1)    : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)
    lms r6, (!V_COUT) : lms r0, (!V_TMP1) : lmult : sms (!V_NBYTES), r4
    lms r0, (!V_MID_BUF) : sms (!V_INPTR), r0
    %gsu_call(GsuSiluInPlace)
    lms r0, (!V_BLK_REC) : add #4 : sms (!V_REC_ID), r0
    lms r0, (!V_MID_BUF) : sms (!V_INPTR), r0
    lms r0, (!V_TMP0)    : sms (!V_OUTPTR), r0
    lms r0, (!V_TMP1)    : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)
    ; ResAdd: V_TMP0 = ResAdd(V_RES_PTR, V_TMP0)
    lms r6, (!V_C) : lms r0, (!V_TMP1) : lmult : sms (!V_NBYTES), r4
    lms r0, (!V_TMP0) : sms (!V_INPTR), r0 : sms (!V_OUTPTR), r0
    %gsu_call(GsuResAdd)
    lms r15, (!V_BLK_RET)
    nop

GsuBlock10End:
assert pc() <= $019600, "GsuBlock10 (GsuRunBlock) exceeded 512 bytes!"

; ============================================================================
; BLOCK 11 ($01:9600): GsuPlotPreview16 — 16x16 Bayer4 -> LUT -> 8x8 PLOT!
; Reads 16x16x4 RGB bytes from !BUF_B ($9000), writes 256B Mode 3 indices to
; !PREV16_IDX ($6C00), and plots 8x8 solid blocks into 128x128 FB ($0400)!
; ============================================================================
org $019600

GsuBlock11Start:
GsuPlotPreview16:
    cache
    ibt r0, #!LUT_BANK : romb
    iwt r0, #!BUF_B      : sms (!V_PLOT_SRC), r0
    iwt r0, #!PREV16_IDX : sms (!V_PLOT_IDX), r0
    ibt r0, #0           : sms (!V_PLOT_ROW), r0

.p16_row_lp:
    ibt r0, #0 : sms (!V_PLOT_COL), r0

.p16_col_lp:
    ; d = BAYER_SRAM[(row & 3)*4 + (col & 3)] -> R3
    lms r0, (!V_PLOT_ROW) : and #3 : add r0 : add r0 : move r2, r0
    lms r0, (!V_PLOT_COL) : and #3 : add r2
    iwt r1, #!BAYER_SRAM : to r4 : add r1
    to r3 : ldb (r4)

    lms r4, (!V_PLOT_SRC)
    iwt r5, #31
    ; r5 -> R7
    ldb (r4) : inc r4
    add r3 : lsr : lsr : lsr
    cmp r5 : blt .p16_r5 : nop : move r0, r5
.p16_r5:
    move r7, r0

    ; g5 << 5 -> R7
    ldb (r4) : inc r4
    add r3 : lsr : lsr : lsr
    cmp r5 : blt .p16_g5 : nop : move r0, r5
.p16_g5:
    add r0 : add r0 : add r0 : add r0 : add r0
    or r7 : move r7, r0

    ; b5 << 10 -> R0 = bgr555
    ldb (r4) : inc r4 : inc r4 ; skip pad ch3
    sms (!V_PLOT_SRC), r4
    add r3 : lsr : lsr : lsr
    cmp r5 : blt .p16_b5 : nop : move r0, r5
.p16_b5:
    add r0 : add r0 : swap
    or r7

    move r14, r0
    getb                     ; R0 = mode3_idx (4..255)

    lms r4, (!V_PLOT_IDX)
    stb (r4) : inc r4
    sms (!V_PLOT_IDX), r4

    ; Plot solid 8x8 block at (col*8, row*8) using hardware COLOR + PLOT!
    color
    lms r0, (!V_PLOT_COL) : add r0 : add r0 : to r1 : add r0 ; R1 = col * 8
    lms r0, (!V_PLOT_ROW) : add r0 : add r0 : to r2 : add r0 ; R2 = row * 8
    ibt r3, #8
    ibt r12, #8
    move r13, r15
.p16_blk_lp:
    plot : plot : plot : plot : plot : plot : plot : plot
    with r1 : sub r3
    inc r2
    loop
    nop

    lms r0, (!V_PLOT_COL) : inc r0 : sms (!V_PLOT_COL), r0
    ibt r1, #16 : cmp r1
    beq .p16_row_next : nop
    iwt r15, #.p16_col_lp
    nop

.p16_row_next:
    lms r0, (!V_PLOT_ROW) : inc r0 : sms (!V_PLOT_ROW), r0
    ibt r1, #16 : cmp r1
    beq .p16_done : nop
    iwt r15, #.p16_row_lp
    nop

.p16_done:
    rpix                     ; Flush GSU-2 hardware PLOT pixel cache to SRAM!
    stop
    nop

GsuBlock11End:
assert pc() <= $019800, "GsuBlock11 (GsuPlotPreview16) exceeded 512 bytes!"

; ============================================================================
; BLOCK 12 ($01:9800): GsuPlotStripPS — 2x2 Pixel-Shuffle Unpack + Bayer + PLOT!
; Reads 2x32x12 [TL_RGB, TR_RGB, BL_RGB, BR_RGB] from !S32_RGB12 ($9000),
; emits 4x64 Mode 3 indices to !STRIP_IDX ($6D00) & 2x2 PLOT into tile row s!
; ============================================================================
org $019800

GsuBlock12Start:
GsuPlotStripPS:
    cache
    ibt r0, #!LUT_BANK : romb
    iwt r0, #!STRIP_IDX : sms (!V_PLOT_IDX), r0
    ibt r0, #0          : sms (!V_PLOT_ROW), r0

.ps_row_lp:
    ibt r0, #0 : sms (!V_PLOT_COL), r0
    lms r0, (!V_Y64_LO)
    lms r1, (!V_PLOT_ROW) : add r1
    sms (!V_GY), r0          ; gy = y64_lo + row4 (0..63)

    ; Compute start ptr = !S32_RGB12 + (row4 >= 2 ? 384 : 0) + ((row4 & 1) ? 6 : 0)
    iwt r2, #!S32_RGB12
    lms r0, (!V_PLOT_ROW)
    and #2 : beq .ps_no_ry1 : nop
    iwt r1, #384
    with r2 : add r1
.ps_no_ry1:
    lms r0, (!V_PLOT_ROW)
    and #1 : beq .ps_no_dy1 : nop
    ibt r1, #6
    with r2 : add r1
.ps_no_dy1:
    sms (!V_PLOT_SRC), r2

.ps_col_lp:
    ; d = BAYER_SRAM[(gy & 3)*4 + (col & 3)] -> R3
    lms r0, (!V_GY) : and #3 : add r0 : add r0 : move r2, r0
    lms r0, (!V_PLOT_COL) : and #3 : add r2
    iwt r1, #!BAYER_SRAM : to r4 : add r1
    to r3 : ldb (r4)

    lms r4, (!V_PLOT_SRC)
    iwt r5, #31
    ; r5 -> R7
    ldb (r4) : inc r4
    add r3 : lsr : lsr : lsr
    cmp r5 : blt .ps_r5 : nop : move r0, r5
.ps_r5:
    move r7, r0

    ; g5 << 5 -> R7
    ldb (r4) : inc r4
    add r3 : lsr : lsr : lsr
    cmp r5 : blt .ps_g5 : nop : move r0, r5
.ps_g5:
    add r0 : add r0 : add r0 : add r0 : add r0
    or r7 : move r7, r0

    ; b5 << 10 -> R0 = bgr555; if (col & 1) == 1, skip 6B to next x32 pixel!
    to r8 : ldb (r4) : inc r4
    lms r0, (!V_PLOT_COL) : and #1
    beq .ps_no_skip : nop
    ibt r1, #6
    with r4 : add r1
.ps_no_skip:
    sms (!V_PLOT_SRC), r4
    from r8 : add r3 : lsr : lsr : lsr
    cmp r5 : blt .ps_b5 : nop : move r0, r5
.ps_b5:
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
    beq .ps_row_next : nop
    iwt r15, #.ps_col_lp
    nop

.ps_row_next:
    lms r0, (!V_PLOT_ROW) : inc r0 : sms (!V_PLOT_ROW), r0
    ibt r1, #4 : cmp r1
    beq .ps_done : nop
    iwt r15, #.ps_row_lp
    nop

.ps_done:
    rpix                     ; Flush GSU-2 hardware PLOT pixel cache to SRAM!
    stop
    nop

GsuBlock12End:
assert pc() <= $019A00, "GsuBlock12 (GsuPlotStripPS) exceeded 512 bytes!"

; ============================================================================
; BLOCK 13 ($01:9A00): GsuGlobalOrch — Mapping + Stage 0 (4x4) + Stage 1 (8x8)
; ============================================================================
org $019A00

GsuBlock13Start:
GsuGlobalOrch:
    ; 1. PRNG + Mapping MLP + Truncation + 6x Fused Styles + Prev/Out Norms
    %gsu_call(GsuMapAndStyle)

    ; 2. Copy const_4x4_u8 (rec 5, 1024B) -> BUF_A ($7000)
    ibt r0, #5 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_A : sms (!V_OUTPTR), r0
    iwt r0, #1024   : sms (!V_NBYTES), r0
    %gsu_call(GsuCopyRom)

    ; ---- STAGE 0 (4x4, C=64, mid=0 DS AdaResBlock, 2 blocks: bi=0,1) ----
    ibt r0, #0  : sms (!V_BLK_TYPE), r0
    ibt r0, #4  : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    ibt r0, #0  : sms (!V_Y_IN_LO), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #3  : sms (!V_Y_OUT_HI), r0
    ibt r0, #64 : sms (!V_C), r0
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

    ; up_proj[1] (rec 6, 4x4: 64->32): BUF_A -> BUF_B
    ibt r0, #6 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_A : sms (!V_INPTR), r0
    iwt r0, #!BUF_B : sms (!V_OUTPTR), r0
    ibt r0, #16     : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; bilinear 4x4 -> 8x8 (C=32): BUF_B -> BUF_A
    ibt r0, #32 : sms (!V_C), r0
    ibt r0, #4  : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #0  : sms (!V_SRC_Y0), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #7  : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_B : sms (!V_INPTR), r0
    iwt r0, #!BUF_A : sms (!V_OUTPTR), r0
    %gsu_call(GsuBilinear2x)

    ; ---- STAGE 1 (8x8, C=32, mid=0 DS AdaResBlock, 2 blocks: bi=2,3) ----
    ibt r0, #0 : sms (!V_BLK_TYPE), r0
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

    iwt r15, #GsuGlobalOrch2
    nop

GsuBlock13End:
assert pc() <= $019C00, "GsuBlock13 (GsuGlobalOrch) exceeded 512 bytes!"

; ============================================================================
; BLOCK 14 ($01:9C00): GsuGlobalOrch2 — Stage 2 (16x16) + 16x16 Preview Head!
; ============================================================================
org $019C00

GsuBlock14Start:
GsuGlobalOrch2:
    ; up_proj[2] (rec 7, 8x8: 32->32): BUF_A -> BUF_B
    ibt r0, #7 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_A : sms (!V_INPTR), r0
    iwt r0, #!BUF_B : sms (!V_OUTPTR), r0
    ibt r0, #64     : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; bilinear 8x8 -> 16x16 (C=32): BUF_B -> BUF_A
    ibt r0, #32 : sms (!V_C), r0
    ibt r0, #8  : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #0  : sms (!V_SRC_Y0), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #15 : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_B : sms (!V_INPTR), r0
    iwt r0, #!BUF_A : sms (!V_OUTPTR), r0
    %gsu_call(GsuBilinear2x)

    ; ---- STAGE 2 (16x16, C=32, mid=0 DS AdaResBlock, 1 block: bi=4) ----
    ; Writes Stage 2 output (8KB) directly into persistent !RES16_RAW ($D000)!
    ibt r0, #0  : sms (!V_BLK_TYPE), r0
    ibt r0, #16 : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    ibt r0, #0  : sms (!V_Y_IN_LO), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #15 : sms (!V_Y_OUT_HI), r0
    ibt r0, #4  : sms (!V_BLK_ID), r0
    iwt r0, #!BUF_A     : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!RES16_RAW : sms (!V_OUTPTR), r0
    iwt r0, #!BUF_C     : sms (!V_MID_BUF), r0
    iwt r0, #!STYLE_B4  : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunBlock)

    ; ---- INSTANT 16x16 PREVIEW HEAD (runs BEFORE up_proj[3]!) ----
    ; Copy RES16_RAW ($D000, 8KB) -> BUF_A ($7000) so RES16_RAW stays intact!
    iwt r0, #!RES16_RAW : sms (!V_INPTR), r0
    iwt r0, #!BUF_A     : sms (!V_OUTPTR), r0
    iwt r0, #8192       : sms (!V_NBYTES), r0
    %gsu_call(GsuCopySram)

    ; prev_norm (OUT_STYLE_16) -> SiLU -> to_rgb_16 (rec 41: 32->4, out_mode=1) -> BUF_B
    ibt r0, #32  : sms (!V_C), r0
    iwt r0, #256 : sms (!V_NPIX), r0
    iwt r0, #!BUF_A        : sms (!V_INPTR), r0
    iwt r0, #!OUT_STYLE_16 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRmsNormAda)

    iwt r0, #8192   : sms (!V_NBYTES), r0
    iwt r0, #!BUF_A : sms (!V_INPTR), r0
    %gsu_call(GsuSiluInPlace)

    ibt r0, #41     : sms (!V_REC_ID), r0
    iwt r0, #!BUF_A : sms (!V_INPTR), r0
    iwt r0, #!BUF_B : sms (!V_OUTPTR), r0
    iwt r0, #256    : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; Plot 16x16 preview as 8x8 blocks into FB_BASE & save PREV16_IDX -> RPIX -> STOP!
    iwt r15, #GsuPlotPreview16
    nop

GsuBlock14End:
assert pc() <= $019E00, "GsuBlock14 (GsuGlobalOrch2) exceeded 512 bytes!"

; ============================================================================
; BLOCK 15 ($01:9E00): GsuStripOrch — 16-Strip 32x32 + 2x2 Pixel-Shuffle -> 64x64!
; ============================================================================
org $019E00

GsuBlock15Start:
GsuStripOrch:
    ; On strip 0 only: run up_proj[3] (rec 8, 16x16: 32->32) RES16_RAW -> RES16_BUF!
    lms r0, (!V_STRIP)
    moves r0, r0
    bne .skip_up3 : nop
    ibt r0, #8 : sms (!V_REC_ID), r0
    iwt r0, #!RES16_RAW : sms (!V_INPTR), r0
    iwt r0, #!RES16_BUF : sms (!V_OUTPTR), r0
    iwt r0, #256        : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)
.skip_up3:

    ; Compute exact 32x32 strip windows for V_STRIP (0..15):
    ;   y64_lo = strip * 4
    ;   y32_lo = strip * 2, y32_hi = y32_lo + 1
    ;   y32_in_lo = max(0, y32_lo - 1), y32_in_hi = min(31, y32_hi + 1)
    lms r0, (!V_STRIP)
    add r0                   ; strip * 2 = y32_lo
    sms (!V_Y32_OUT_LO), r0
    move r1, r0
    add r0                   ; strip * 4 = y64_lo
    sms (!V_Y64_LO), r0
    from r1 : add #1 : sms (!V_Y32_OUT_HI), r0
    move r2, r0

    from r1 : sub #1 : bpl .g32il : nop : ibt r0, #0
.g32il:
    sms (!V_Y32_IN_LO), r0
    from r2 : add #1 : ibt r4, #31 : cmp r4 : blt .g32ih : nop : move r0, r4
.g32ih:
    sms (!V_Y32_IN_HI), r0

    ; 1. Bilinear 16x16 -> 32x32 (C=32): RES16_BUF -> S32_IN [y32_in_lo..y32_in_hi]
    ibt r0, #32 : sms (!V_C), r0
    ibt r0, #16 : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #0  : sms (!V_SRC_Y0), r0
    lms r0, (!V_Y32_IN_LO) : sms (!V_Y_OUT_LO), r0
    lms r0, (!V_Y32_IN_HI) : sms (!V_Y_OUT_HI), r0
    iwt r0, #!RES16_BUF : sms (!V_INPTR), r0
    iwt r0, #!S32_IN    : sms (!V_OUTPTR), r0
    %gsu_call(GsuBilinear2x)

    ; 2. Stage 3 StyleConvNeXt Block (bi=5, mid=32, 32x32, C=32): S32_IN -> S32_OUT
    ;    x_crop = S32_IN + (y32_lo - y32_in_lo) * 1024!
    lms r0, (!V_Y32_OUT_LO) : lms r1, (!V_Y32_IN_LO) : sub r1
    iwt r6, #1024 : lmult
    iwt r0, #!S32_IN : add r4 : sms (!V_RES_PTR), r0

    ibt r0, #1  : sms (!V_BLK_TYPE), r0
    ibt r0, #5  : sms (!V_BLK_ID), r0
    ibt r0, #32 : sms (!V_C), r0 : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    lms r0, (!V_Y32_IN_LO)  : sms (!V_Y_IN_LO), r0
    lms r0, (!V_Y32_OUT_LO) : sms (!V_Y_OUT_LO), r0
    lms r0, (!V_Y32_OUT_HI) : sms (!V_Y_OUT_HI), r0
    iwt r0, #!S32_IN   : sms (!V_INPTR), r0
    iwt r0, #!S32_OUT  : sms (!V_OUTPTR), r0
    iwt r0, #!S32_MID  : sms (!V_MID_BUF), r0
    iwt r0, #!STYLE_B5 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunBlock)

    ; 3. Output Head: out_norm -> SiLU -> to_rgb_ps (rec 43: 32->12, out_mode=1)
    ibt r0, #32 : sms (!V_C), r0
    ibt r0, #64 : sms (!V_NPIX), r0
    iwt r0, #!S32_OUT      : sms (!V_INPTR), r0
    iwt r0, #!OUT_STYLE_32 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRmsNormAda)

    iwt r0, #2048    : sms (!V_NBYTES), r0
    iwt r0, #!S32_OUT : sms (!V_INPTR), r0
    %gsu_call(GsuSiluInPlace)

    ibt r0, #43        : sms (!V_REC_ID), r0
    iwt r0, #!S32_OUT   : sms (!V_INPTR), r0
    iwt r0, #!S32_RGB12 : sms (!V_OUTPTR), r0
    ibt r0, #64        : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; 4. Unpack 2x32x12 -> 4x64 Bayer4 -> RGB555_LUT -> STRIP_IDX + 2x2 PLOT!
    iwt r15, #GsuPlotStripPS
    nop

GsuBlock15End:
assert pc() <= $01A000, "GsuBlock15 (GsuStripOrch) exceeded 512 bytes!"

