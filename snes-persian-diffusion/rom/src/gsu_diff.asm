; ============================================================================
; SNES SuperFX (GSU-2 @ 21.47 MHz) Multi-Step 64x64 Rectified Flow U-Net
; ============================================================================
; Implements snes-persian-diffusion/ml/SPEC.md (PFDF v1) bit-for-bit in 64 KB
; single-bank Cart SRAM (RAMBR = $00):
;   - V_CMD = 0: PRNG noise init into X_STATE ($D000, 12KB) + plot full 64x64
;   - V_CMD = 1: Copy STYLE_BUF ($C800, 1920B) + Encoder (32->16->8->4)
;   - V_CMD = 2: Bottleneck (4x4) + Global Decoder (8->16) -> RES16_DEC ($4400)
;   - V_CMD = 3: Live 8-Strip Decoder Scan-Wave (strip 0..7):
;                Bilinear2x + SKIP32 -> blk9 -> out_norm -> SiLU -> head(16->12)
;                -> Rectified Flow x1-pred update into X_STATE
;                -> 4x4 Bayer + 32KB RGB555_LUT + 2x2 Hardware PLOT -> RPIX!
; ============================================================================

; ---- Cart SRAM Direct Variables ($70:0000..$70:01FE, even, RAMBR=$00) ----
!V_CMD        = $0000    ; 0=NoiseInit, 1=Encoder, 2=Bot+Dec16, 3=StripDec32
!V_SEED       = $0002    ; uint16 seed (0..65535)
!V_COAT       = $0004    ; uint16 coat_id (0..5)
!V_TSLOT      = $0006    ; uint16 timestep slot (0..7)
!V_ALPHA      = $0008    ; uint16 alpha_q15 (0 = final step!)
!V_STRIP      = $000A    ; uint16 strip index (0..7)
!V_RET        = $000C    ; return PC (level 1)
!V_RET2       = $000E    ; return PC (level 2)
!V_REC_ID     = $0010    ; record index 0..78 in Bank $41:$8940 table
!V_WBANK      = $0012    ; record ROM bank ($42..$47)
!V_WADDR      = $0014    ; record ROM offset
!V_CIN        = $0016    ; PW c_in / DW c
!V_COUT       = $0018    ; PW c_out / DW k(9)
!V_PRESHIFT   = $001A    ; signed int16 (-4..+8)
!V_OUTMODE    = $001C    ; 0=int8+128, 1=uint8
!V_BIASPTR    = $001E    ; ROM addr of bias_folded[0]
!V_MULTPTR    = $0020    ; ROM addr of mult_q15[0]
!V_WPTR       = $0022    ; ROM addr of weights[0]
!V_INPTR      = $0024    ; SRAM src ptr
!V_OUTPTR     = $0026    ; SRAM dst ptr
!V_NPIX       = $0028    ; number of pixels
!V_CUR_IN     = $002A    ; running pixel in ptr
!V_CUR_OUT    = $002C    ; running pixel out ptr
!V_SA_LO      = $002E    ; (sum_a << 7) lo16
!V_SA_HI      = $0030    ; (sum_a << 7) hi16
!V_CO_IDX     = $0032    ; output channel index
!V_WCUR       = $0034    ; running weight ROM ptr
!V_ACC0_LO    = $0036
!V_ACC0_HI    = $0038
!V_ACC1_LO    = $003A
!V_ACC1_HI    = $003C
!V_ACC2_LO    = $003E
!V_ACC2_HI    = $0040
!V_ACC3_LO    = $0042
!V_ACC3_HI    = $0044
!V_STYLE_PTR  = $0046    ; SRAM ptr to (gain_q12, shift_q5) pairs
!V_C          = $0048    ; channel count
!V_W_FULL     = $004A    ; full image width
!V_H_FULL     = $004C    ; full image height
!V_Y_IN_LO    = $004E    ; global y of row 0 in V_INPTR
!V_Y_OUT_LO   = $0050    ; first global output row
!V_Y_OUT_HI   = $0052    ; last global output row (inclusive)
!V_ROW_STRIDE = $0054    ; W_FULL * C
!V_GY         = $0056    ; current global y
!V_GX         = $0058    ; current global x
!V_PIX_LEFT   = $005A    ; remaining pixels
!V_TAP0       = $005C    ; 9 tap SRAM base ptrs ($005C..$006C, 0 = OOB pad 128)
!V_TAP1       = $005E
!V_TAP2       = $0060
!V_TAP3       = $0062
!V_TAP4       = $0064
!V_TAP5       = $0066
!V_TAP6       = $0068
!V_TAP7       = $006A
!V_TAP8       = $006C
!V_SRC_W      = $006E    ; bilinear / avgpool src width
!V_SRC_H      = $0070    ; bilinear / avgpool src height
!V_SRC_Y0     = $0072    ; bilinear src row 0 global y
!V_SRC_STRIDE = $0074    ; src row stride (SRC_W * C)
!V_BLK_REC    = $0076    ; block DW record ID (PW = V_BLK_REC + 1)
!V_RES_PTR    = $0078    ; residual source ptr (x_crop)
!V_MID_BUF    = $007A    ; scratch buffer for PW output
!V_TMP0       = $007C    ; saved block V_OUTPTR / scratch
!V_TMP1       = $007E    ; saved block total NPIX / scratch
!V_TMP2       = $0080    ; chunk offset / scratch
!V_TMP3       = $0082    ; chunk counter / scratch
!V_Y32_LO     = $0084
!V_Y32_HI     = $0086
!V_Y32_IN_LO  = $0088
!V_Y32_IN_HI  = $008A
!V_NBYTES     = $008C    ; byte count for SiLU / ResAdd / CopyRom
!V_DST_W      = $008E    ; bilinear dst width (2 * SRC_W) / pool dst width
!V_BLK_RET    = $0090    ; return PC for GsuRunDSBlock / GsuPlotPatchStrip
!V_PLOT_ROW   = $0092    ; row 0..7 inside GsuPlotPatchStrip
!V_PLOT_COL   = $0094    ; col 0..63 inside GsuPlotPatchStrip
!V_PLOT_SRC   = $0096    ; ptr into S32_PRED (4x32x12)
!V_PLOT_IDX   = $0098    ; ptr into STRIP_IDX (8x64)
!V_Y64_LO     = $009A    ; strip * 8
!V_POOL_R0    = $009C    ; avgpool even-row base ptr
!V_POOL_R1    = $009E    ; avgpool odd-row base ptr
!V_POOL_Y     = $00A0    ; avgpool dst rows left
!V_POOL_X     = $00A2    ; avgpool dst cols left
!V_NOISE_S    = $00A4    ; strip loop counter inside V_CMD=0

; ---- Fixed SRAM Buffer Addresses (64 KB Single-Bank $70:0000..$FFFF) ----
!BAYER_SRAM   = $0200    ; 32 B (BAYER4_D3 duplicated)
!OUT_STYLE    = $0220    ; 64 B (16x (out_norm_gamma_q12, 0))
!FB_BASE      = $0400    ; 16 KB (SCBR=$01: 128x128 8bpp PLOT FB; scratch during CMD 1,2!)
!BUF_A        = $0400    ; 16 KB ($0400..$43FF) during enc32; 4 KB ($0400..$13FF) for pools
!BUF_14       = $1400    ; 8 KB ($1400..$33FF) for down16/enc8/bot4/dec8/dec16
!BUF_20       = $2000    ; 3 KB ($2000..$2BFF) for bot4 ping-pong / pos_4x4 / up8
!BUF_24       = $2400    ; 4 KB ($2400..$33FF) for enc8/dec8 ping-pong / pos_8x8
!BUF_2C       = $2C00    ; 2 KB ($2C00..$33FF) for bot4 PW scratch
!BUF_34       = $3400    ; 8 KB ($3400..$53FF) for enc16/dec16/enc8/dec8 PW scratch
!RES16_DEC    = $4400    ; 4 KB ($4400..$53FF: 16x16x16 post-up32; enc32 chunk scratch!)
!SKIP32       = $5400    ; 16 KB ($5400..$93FF: 32x32x16 persistent encoder skip!)
!SKIP16       = $9400    ; 8 KB ($9400..$B3FF: 16x16x32 encoder skip; blk8 output!)
!SKIP8        = $B400    ; 3 KB ($B400..$BFFF: 8x8x48 encoder skip)

; Strip Phase Arena ($9400..$C7FF = 13 KB during V_CMD=3!)
!S32_IN       = $9400    ; 3 KB (<= 6 x 32 x 16)
!S32_OUT      = $A000    ; 2 KB (4 x 32 x 16)
!S32_MID      = $A800    ; 2 KB (4 x 32 x 16, PW scratch)
!S32_PRED     = $B000    ; 1.5 KB (4 x 32 x 12, head output & rgb8 staging)
!STRIP_IDX    = $B600    ; 512 B (8 x 64 raw Mode 3 palette indices)

!STYLE_BUF    = $C800    ; 1,920 B ($C800..$CF7F: active-step Ada tables for blk 0..9!)
!STYLE_B0     = $C800    ; +0    (16*4 = 64B)
!STYLE_B1     = $C840    ; +64   (32*4 = 128B)
!STYLE_B2     = $C8C0    ; +192  (48*4 = 192B)
!STYLE_B3     = $C980    ; +384  (48*4 = 192B)
!STYLE_B4     = $CA40    ; +576  (96*4 = 384B)
!STYLE_B5     = $CBC0    ; +960  (96*4 = 384B)
!STYLE_B6     = $CD40    ; +1344 (48*4 = 192B)
!STYLE_B7     = $CE00    ; +1536 (48*4 = 192B)
!STYLE_B8     = $CEC0    ; +1728 (32*4 = 128B)
!STYLE_B9     = $CF40    ; +1856 (16*4 = 64B)

!X_STATE      = $D000    ; 12 KB ($D000..$FFFF: persistent 32x32x12 diffusion state!)

; ---- Bank $41 ROM Table Offsets ----
!LUT_BANK     = $41
!RGB555_LUT   = $0000    ; 32,768 B
!SILU_LUT     = $8200    ; 256 B
!GAUSS_LUT    = $8300    ; 256 B
!INVSQRT_LO   = $8400    ; 512 B
!INVSQRT_HI   = $8600    ; 512 B
!BAYER_ROM    = $8800    ; 32 B
!REC_TABLE    = $8940    ; 79 x (bank: u16, addr: u16)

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
    bne .chk1 : nop
    iwt r15, #GsuCmd0NoiseInit : nop
.chk1:
    dec r0
    bne .chk2 : nop
    iwt r15, #GsuCmd1Enc : nop
.chk2:
    dec r0
    bne .chk3 : nop
    iwt r15, #GsuCmd2Dec : nop
.chk3:
    iwt r15, #GsuCmd3Strip : nop

; LoadRecPtr: reads (!V_REC_ID) from $41:$8940 -> !V_WBANK, !V_WADDR, sets ROMBR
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

; LoadLayerHdr: loads PWLayer or DWLayer 8B header -> V_CIN..V_WPTR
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
    inc r14 : inc r14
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
; BLOCK 1 ($01:8200): GsuRunPW Wrapper + GsuAvgPool2x2
; ============================================================================
org $018200

GsuBlock1Start:
GsuRunPW:
    sms (!V_RET), r11
    %gsu_call(LoadLayerHdr)
    iwt r15, #GsuRunPWBody
    nop

; GsuAvgPool2x2: exact integer (p00 + p01 + p10 + p11 + 2) >> 2 on uint8 HWC!
; Inputs: V_INPTR, V_OUTPTR, V_SRC_W, V_SRC_H, V_C
GsuAvgPool2x2:
    cache
    sms (!V_RET), r11
    lms r6, (!V_C)
    lms r0, (!V_SRC_W)
    lmult
    sms (!V_SRC_STRIDE), r4
    lms r0, (!V_SRC_W) : lsr : sms (!V_DST_W), r0
    lms r0, (!V_SRC_H) : lsr : sms (!V_POOL_Y), r0
    lms r0, (!V_INPTR) : sms (!V_POOL_R0), r0
    add r4             : sms (!V_POOL_R1), r0
    lms r0, (!V_OUTPTR) : sms (!V_CUR_OUT), r0

.ap_y_lp:
    lms r0, (!V_DST_W) : sms (!V_POOL_X), r0
.ap_x_lp:
    lms r1, (!V_POOL_R0)
    lms r2, (!V_POOL_R1)
    lms r7, (!V_C)
    from r1 : to r3 : add r7
    from r2 : to r4 : add r7
    lms r5, (!V_CUR_OUT)
    move r12, r7
    move r13, r15
.ap_c_lp:
    to r8 : ldb (r1) : inc r1
    ldb (r3) : inc r3 : with r8 : add r0
    ldb (r2) : inc r2 : with r8 : add r0
    ldb (r4) : inc r4 : from r8 : add r0
    add #2 : lsr : lsr
    stb (r5) : inc r5
    loop
    nop

    sms (!V_CUR_OUT), r5
    sms (!V_POOL_R0), r3     ; advanced by 2*C!
    sms (!V_POOL_R1), r4     ; advanced by 2*C!
    lms r0, (!V_POOL_X) : dec r0 : sms (!V_POOL_X), r0
    bne .ap_x_lp : nop

    ; Skip odd row (r0 += stride, r1 += stride)
    lms r6, (!V_SRC_STRIDE)
    lms r0, (!V_POOL_R0) : add r6 : sms (!V_POOL_R0), r0
    lms r0, (!V_POOL_R1) : add r6 : sms (!V_POOL_R1), r0
    lms r0, (!V_POOL_Y) : dec r0 : sms (!V_POOL_Y), r0
    bne .ap_y_lp : nop

    lms r15, (!V_RET)
    nop

GsuBlock1End:
assert pc() <= $018400, "GsuBlock1 exceeded 512 bytes!"

; ============================================================================
; BLOCK 2 ($01:8400): GsuRunPWBody — 4-Out-Ch Unrolled UMULT + Inline Requant!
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
; BLOCK 5 ($01:8A00): GsuRmsNormAda — Per-Pixel Channel RMSNorm + Fused AdaMod
; Exact zero-div support for C in {16, 32, 48, 64, 96}!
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

GsuBlock7End:
assert pc() <= $019000, "GsuBlock7 (Misc) exceeded 512 bytes!"

; ============================================================================
; BLOCK 8 ($01:9000): GsuRunDSBlock — Uniform DS AdaResBlock Runner!
; DW3x3(V_BLK_REC) -> RMSNorm+Ada -> SiLU -> PW1x1(V_BLK_REC+1) -> ResAdd!
; Automatically chunks PW+ResAdd into 4 x 256px (4 KB) when NPIX == 1024!
; ============================================================================
org $019000

GsuBlock8Start:
GsuRunDSBlock:
    cache
    sms (!V_BLK_RET), r11
    lms r0, (!V_OUTPTR) : sms (!V_TMP0), r0

    ; 1. DW3x3 (V_BLK_REC): V_INPTR -> V_TMP0
    lms r0, (!V_BLK_REC) : sms (!V_REC_ID), r0
    %gsu_call(GsuRunDW)

    ; V_NPIX = (V_Y_OUT_HI - V_Y_OUT_LO + 1) * V_W_FULL
    lms r0, (!V_Y_OUT_HI)
    lms r1, (!V_Y_OUT_LO) : sub r1 : inc r0
    lms r6, (!V_W_FULL) : lmult
    sms (!V_NPIX), r4
    sms (!V_TMP1), r4

    ; 2. RMSNorm + AdaMod (in-place on V_TMP0)
    lms r0, (!V_TMP0) : sms (!V_INPTR), r0
    %gsu_call(GsuRmsNormAda)

    ; 3. SiLU (in-place on V_TMP0)
    lms r6, (!V_C) : lms r0, (!V_TMP1) : lmult : sms (!V_NBYTES), r4
    lms r0, (!V_TMP0) : sms (!V_INPTR), r0
    %gsu_call(GsuSiluInPlace)

    ; 4. PW1x1 (V_BLK_REC + 1) + ResAdd: check if NPIX == 1024 (enc32 4x4KB chunking!)
    lms r0, (!V_TMP1)
    iwt r1, #1024 : cmp r1
    beq .ds_chunk4 : nop

    ; Standard single-chunk PW1x1 -> MID_BUF, then ResAdd(RES_PTR, MID_BUF) -> V_TMP0
    lms r0, (!V_BLK_REC) : inc r0 : sms (!V_REC_ID), r0
    lms r0, (!V_TMP0)    : sms (!V_INPTR), r0
    lms r0, (!V_MID_BUF) : sms (!V_OUTPTR), r0
    %gsu_call(GsuRunPW)
    lms r6, (!V_C) : lms r0, (!V_TMP1) : lmult : sms (!V_NBYTES), r4
    lms r0, (!V_MID_BUF) : sms (!V_INPTR), r0
    lms r0, (!V_TMP0)    : sms (!V_OUTPTR), r0
    %gsu_call(GsuResAdd)
    lms r15, (!V_BLK_RET)
    nop

.ds_chunk4:
    ; enc32 (32x32x16 = 16KB): 4 chunks of 256 pixels (4096B) using MID_BUF ($4400)!
    ibt r0, #0 : sms (!V_TMP2), r0    ; byte offset = 0, 4096, 8192, 12288
    ibt r0, #4 : sms (!V_TMP3), r0    ; 4 chunks
.c4_lp:
    iwt r0, #256 : sms (!V_NPIX), r0
    lms r0, (!V_BLK_REC) : inc r0 : sms (!V_REC_ID), r0
    lms r1, (!V_TMP2)
    lms r0, (!V_TMP0)    : add r1 : sms (!V_INPTR), r0
    lms r0, (!V_MID_BUF) : sms (!V_OUTPTR), r0
    %gsu_call(GsuRunPW)

    iwt r0, #4096 : sms (!V_NBYTES), r0
    lms r1, (!V_TMP2)
    lms r0, (!V_RES_PTR) : add r1 : sms (!V_RES_PTR), r0
    ; Wait: don't mutate V_RES_PTR across iterations; compute temp or restore!
    ; Even cleaner: advance V_RES_PTR & V_TMP0 directly by 4096 each chunk?
    ; Better: keep V_TMP2 = 0 and advance V_RES_PTR & V_TMP0? We don't need them after!
    lms r0, (!V_MID_BUF) : sms (!V_INPTR), r0
    lms r0, (!V_TMP0)    : add r1 : sms (!V_OUTPTR), r0
    %gsu_call(GsuResAdd)

    ; Restore V_RES_PTR by subtracting V_TMP2, then advance V_TMP2 += 4096
    lms r1, (!V_TMP2)
    lms r0, (!V_RES_PTR) : sub r1 : sms (!V_RES_PTR), r0
    iwt r0, #4096 : add r1 : sms (!V_TMP2), r0
    lms r0, (!V_TMP3) : dec r0 : sms (!V_TMP3), r0
    beq .c4_done : nop
    iwt r15, #.c4_lp : nop
.c4_done:
    lms r15, (!V_BLK_RET)
    nop

GsuBlock8End:
assert pc() <= $019200, "GsuBlock8 (GsuRunDSBlock) exceeded 512 bytes!"

; ============================================================================
; BLOCK 9 ($01:9200): GsuStepUpdate (Rectified Flow) + GsuNoiseToRgb
; ============================================================================
org $019200

GsuBlock9Start:
; GsuStepUpdate: updates X_STATE[strip] in-place & writes rgb8[1536] to S32_PRED!
; Exact SPEC.md §2.6 arithmetic!
GsuStepUpdate:
    cache
    sms (!V_RET), r11
    lms r0, (!V_STRIP)
    iwt r6, #1536 : lmult
    iwt r0, #!X_STATE : to r1 : add r4  ; R1 = X_STATE + strip*1536
    iwt r2, #!S32_PRED                  ; R2 = S32_PRED (in: p_u8, out: rgb8)
    iwt r4, #128
    iwt r5, #255
    iwt r12, #1536
    lms r6, (!V_ALPHA)
    moves r6, r6
    bne .su_interp : nop

    ; Final step (alpha_q15 == 0): rgb8 = p_u8 (already in S32_PRED!), update X_STATE
    move r13, r15
.su_fin_lp:
    ldb (r2) : inc r2
    sub r4
    add #2 : asr : asr
    add r4
    stb (r1) : inc r1
    loop
    nop
    lms r15, (!V_RET) : nop

.su_interp:
    ; Intermediate step (alpha_q15 > 0): exact FMULT; ROL interpolation!
    move r13, r15
.su_int_lp:
    ldb (r1)
    sub r4
    add r0 : add r0          ; xt_q7 = (x_u8 - 128) << 2
    move r3, r0
    ldb (r2)
    sub r4                   ; x1_q7 = p_u8 - 128
    sub r3                   ; diff_q7 = x1_q7 - xt_q7
    fmult : rol              ; delta_q7 = (diff_q7 * alpha_q15) >> 15
    add r3                   ; xn_q7 = xt_q7 + delta_q7
    move r7, r0

    ; X_STATE = clamp_i8((xn_q7 + 2) >> 2) + 128 = clamp_u8(((xn_q7 + 2) >> 2) + 128)
    add #2 : asr : asr
    add r4
    bpl .sx_ge0 : nop
    ibt r0, #0
.sx_ge0:
    cmp r5 : blt .sx_le : nop
    move r0, r5
.sx_le:
    stb (r1) : inc r1

    ; rgb8 = clamp_u8(xn_q7 + 128)
    from r7 : add r4
    bpl .sr_ge0 : nop
    ibt r0, #0
.sr_ge0:
    cmp r5 : blt .sr_le : nop
    move r0, r5
.sr_le:
    stb (r2) : inc r2
    loop
    nop
    lms r15, (!V_RET) : nop

; GsuNoiseToRgb: converts X_STATE[V_STRIP] (1536B) -> rgb8 in S32_PRED!
; Exact SPEC.md §2.2: rgb8 = clamp_u8(((x_u8 - 128) << 2) + 128)
GsuNoiseToRgb:
    cache
    lms r0, (!V_STRIP)
    iwt r6, #1536 : lmult
    iwt r0, #!X_STATE : to r1 : add r4
    iwt r2, #!S32_PRED
    iwt r4, #128
    iwt r5, #255
    iwt r12, #1536
    move r13, r15
.nr_lp:
    ldb (r1) : inc r1
    sub r4
    add r0 : add r0
    add r4
    bpl .nr_ge0 : nop
    ibt r0, #0
.nr_ge0:
    cmp r5 : blt .nr_le : nop
    move r0, r5
.nr_le:
    stb (r2) : inc r2
    loop
    nop
    jmp r11
    nop

GsuBlock9End:
assert pc() <= $019400, "GsuBlock9 (StepUpdate+NoiseToRgb) exceeded 512 bytes!"

; ============================================================================
; BLOCK 10 ($01:9400): GsuPlotPatchStrip — Unpatchify 4x32x12 -> Bayer4 ->
; 32KB RGB555_LUT -> STRIP_IDX (512B) + 2x2 Hardware PLOT into FB_BASE!
; ============================================================================
org $019400

GsuBlock10Start:
GsuPlotPatchStrip:
    cache
    sms (!V_BLK_RET), r11
    ibt r0, #!LUT_BANK : romb
    lms r0, (!V_STRIP)
    add r0 : add r0 : add r0
    sms (!V_Y64_LO), r0      ; y64_lo = strip * 8
    iwt r0, #!STRIP_IDX : sms (!V_PLOT_IDX), r0
    ibt r0, #0          : sms (!V_PLOT_ROW), r0

.pl_row_lp:
    ; Compute S32_PRED start ptr for row_in_strip r = 0..7:
    ;   py_rel = r >> 1, dy = r & 1 -> offset = py_rel * 384 + dy * 6
    lms r0, (!V_PLOT_ROW)
    move r1, r0
    lsr
    iwt r6, #384 : lmult     ; R4 = py_rel * 384
    from r1 : and #1
    beq .pl_dy0 : nop
    from r4 : add #6 : move r4, r0
.pl_dy0:
    iwt r0, #!S32_PRED : add r4
    sms (!V_PLOT_SRC), r0

    lms r0, (!V_Y64_LO)
    add r1
    sms (!V_GY), r0          ; gy = y64_lo + row
    ibt r0, #0 : sms (!V_PLOT_COL), r0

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

    ; g5 = min(31, (g8 + d) >> 3) -> shifted << 5
    ldb (r4) : inc r4
    add r3 : lsr : lsr : lsr
    cmp r5 : blt .g5_ok : nop : move r0, r5
.g5_ok:
    add r0 : add r0 : add r0 : add r0 : add r0
    or r7 : move r7, r0

    ; b5 = min(31, (b8 + d) >> 3) -> shifted << 10
    ldb (r4) : inc r4
    move r8, r0              ; save b8 temporarily
    ; Advance patch ptr: if col is odd (dx=1), skip 6 bytes (other dy of patch)!
    lms r0, (!V_PLOT_COL) : and #1
    beq .ps_even : nop
    from r4 : add #6 : move r4, r0
.ps_even:
    sms (!V_PLOT_SRC), r4

    from r8 : add r3 : lsr : lsr : lsr
    cmp r5 : blt .b5_ok : nop : move r0, r5
.b5_ok:
    add r0 : add r0 : swap   ; b5 << 10
    or r7                    ; R0 = bgr555 (0..32767)

    move r14, r0
    getb                     ; R0 = mode3_idx (4..255)

    lms r4, (!V_PLOT_IDX)
    stb (r4) : inc r4
    sms (!V_PLOT_IDX), r4

    ; Hardware COLOR + 2x2 PLOT into 128x128 Mode 3 FB!
    color
    lms r0, (!V_PLOT_COL) : to r1 : add r0
    lms r0, (!V_GY)       : to r2 : add r0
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
    ibt r1, #8 : cmp r1
    beq .pl_done : nop
    iwt r15, #.pl_row_lp
    nop

.pl_done:
    lms r15, (!V_BLK_RET)
    nop

GsuBlock10End:
assert pc() <= $019600, "GsuBlock10 (GsuPlotPatchStrip) exceeded 512 bytes!"

; ============================================================================
; BLOCK 11 ($01:9600): GsuCmd0NoiseInit — Setup Tables, PRNG Noise, Full Plot!
; ============================================================================
org $019600

GsuBlock11Start:
GsuCmd0NoiseInit:
    cache
    ; 1. Copy BAYER4_DUP (32 B) from Bank $41:$8800 -> BAYER_SRAM ($0200)
    ibt r0, #!LUT_BANK : romb
    iwt r14, #!BAYER_ROM
    iwt r1, #!BAYER_SRAM
    ibt r12, #32
    move r13, r15
.cp_bay:
    getb : inc r14
    stb (r1)
    loop
    inc r1

    ; 2. Build OUT_STYLE ($0220, 64 B) from rec 30 (out_norm_gamma_q12[16]) + shift 0
    ibt r0, #30 : sms (!V_REC_ID), r0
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

    ; 3. PRNG fill X_STATE ($D000, 12,288 B): state = (seed ^ 0xACE1)
    ibt r0, #!LUT_BANK : romb
    lms r0, (!V_SEED)
    iwt r1, #$ACE1
    xor r1
    move r2, r0
    iwt r1, #!X_STATE
    iwt r3, #!GAUSS_LUT
    iwt r6, #25173
    iwt r7, #13849
    iwt r12, #12288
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

    ; 4. Plot all 8 strips of Step 0 TV static into FB_BASE ($0400..$43FF)!
    ibt r0, #0 : sms (!V_NOISE_S), r0
.n_strip_lp:
    lms r0, (!V_NOISE_S) : sms (!V_STRIP), r0
    %gsu_call(GsuNoiseToRgb)
    %gsu_call(GsuPlotPatchStrip)
    lms r0, (!V_NOISE_S) : inc r0 : sms (!V_NOISE_S), r0
    ibt r1, #8 : cmp r1
    beq .n_done : nop
    iwt r15, #.n_strip_lp : nop
.n_done:
    rpix
    stop
    nop

GsuBlock11End:
assert pc() <= $019800, "GsuBlock11 (GsuCmd0NoiseInit) exceeded 512 bytes!"

; ============================================================================
; BLOCK 12 ($01:9800): GsuCmd1Enc — Style Copy + Encoder 32x32 & 16x16
; ============================================================================
org $019800

GsuBlock12Start:
GsuCmd1Enc:
    cache
    ; 1. Copy pre-baked ADA_TABLES[t_slot * 6 + coat] (rec 31..78) -> STYLE_BUF (1920B)
    lms r0, (!V_TSLOT)
    move r1, r0 : add r0 : add r1 : add r0 ; t_slot * 6
    lms r1, (!V_COAT) : add r1
    iwt r1, #31 : add r1
    sms (!V_REC_ID), r0
    iwt r0, #!STYLE_BUF : sms (!V_OUTPTR), r0
    iwt r0, #1920       : sms (!V_NBYTES), r0
    %gsu_call(GsuCopyRom)

    ; 2. stem32 (rec 0, 12->16, 1024px): X_STATE ($D000) -> BUF_A ($0400, 16KB)
    ibt r0, #0 : sms (!V_REC_ID), r0
    iwt r0, #!X_STATE : sms (!V_INPTR), r0
    iwt r0, #!BUF_A   : sms (!V_OUTPTR), r0
    iwt r0, #1024     : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; 3. blk0 (enc32: DW=1, PW=2, 32x32x16): BUF_A -> SKIP32 ($5400), MID=$4400 (chunk4!)
    ibt r0, #1  : sms (!V_BLK_REC), r0
    ibt r0, #16 : sms (!V_C), r0
    ibt r0, #32 : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    ibt r0, #0  : sms (!V_Y_IN_LO), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #31 : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_A     : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!SKIP32    : sms (!V_OUTPTR), r0
    iwt r0, #!RES16_DEC : sms (!V_MID_BUF), r0
    iwt r0, #!STYLE_B0  : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunDSBlock)

    ; 4. AvgPool2x2 (32x32->16x16, C=16): SKIP32 ($5400) -> BUF_A ($0400, 4KB)
    ibt r0, #32 : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #16 : sms (!V_C), r0
    iwt r0, #!SKIP32 : sms (!V_INPTR), r0
    iwt r0, #!BUF_A  : sms (!V_OUTPTR), r0
    %gsu_call(GsuAvgPool2x2)

    ; 5. down16 (rec 3, 16->32, 256px): BUF_A ($0400) -> BUF_14 ($1400, 8KB)
    ibt r0, #3 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_A  : sms (!V_INPTR), r0
    iwt r0, #!BUF_14 : sms (!V_OUTPTR), r0
    iwt r0, #256     : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; 6. blk1 (enc16: DW=4, PW=5, 16x16x32): BUF_14 -> SKIP16 ($9400), MID=BUF_34 ($3400)
    ibt r0, #4  : sms (!V_BLK_REC), r0
    ibt r0, #32 : sms (!V_C), r0
    ibt r0, #16 : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    ibt r0, #0  : sms (!V_Y_IN_LO), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #15 : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_14   : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!SKIP16   : sms (!V_OUTPTR), r0
    iwt r0, #!BUF_34   : sms (!V_MID_BUF), r0
    iwt r0, #!STYLE_B1 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunDSBlock)

    iwt r15, #GsuCmd1Enc2
    nop

GsuBlock12End:
assert pc() <= $019A00, "GsuBlock12 (GsuCmd1Enc) exceeded 512 bytes!"

; ============================================================================
; BLOCK 13 ($01:9A00): GsuCmd1Enc2 — Encoder 8x8 + down4 + pos_4x4 -> STOP
; ============================================================================
org $019A00

GsuBlock13Start:
GsuCmd1Enc2:
    ; 7. AvgPool2x2 (16x16->8x8, C=32): SKIP16 ($9400) -> BUF_A ($0400, 2KB)
    ibt r0, #16 : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #32 : sms (!V_C), r0
    iwt r0, #!SKIP16 : sms (!V_INPTR), r0
    iwt r0, #!BUF_A  : sms (!V_OUTPTR), r0
    %gsu_call(GsuAvgPool2x2)

    ; 8. down8 (rec 6, 32->48, 64px): BUF_A -> BUF_14 ($1400, 3KB)
    ibt r0, #6 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_A  : sms (!V_INPTR), r0
    iwt r0, #!BUF_14 : sms (!V_OUTPTR), r0
    ibt r0, #64      : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; 9. ResAdd(pos_8x8, rec 28, 3072B) into BUF_14
    ibt r0, #28 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_24 : sms (!V_OUTPTR), r0
    iwt r0, #3072    : sms (!V_NBYTES), r0
    %gsu_call(GsuCopyRom)
    iwt r0, #!BUF_14 : sms (!V_RES_PTR), r0 : sms (!V_OUTPTR), r0
    iwt r0, #!BUF_24 : sms (!V_INPTR), r0
    %gsu_call(GsuResAdd)

    ; 10. blk2 (DW=7, PW=8, 8x8x48): BUF_14 -> BUF_24, MID=BUF_34
    ibt r0, #7  : sms (!V_BLK_REC), r0
    ibt r0, #48 : sms (!V_C), r0
    ibt r0, #8  : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    ibt r0, #0  : sms (!V_Y_IN_LO), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #7  : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_14   : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!BUF_24   : sms (!V_OUTPTR), r0
    iwt r0, #!BUF_34   : sms (!V_MID_BUF), r0
    iwt r0, #!STYLE_B2 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunDSBlock)

    ; 11. blk3 (DW=9, PW=10, 8x8x48): BUF_24 -> SKIP8 ($B400), MID=BUF_34
    ibt r0, #9 : sms (!V_BLK_REC), r0
    iwt r0, #!BUF_24   : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!SKIP8    : sms (!V_OUTPTR), r0
    iwt r0, #!STYLE_B3 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunDSBlock)

    ; 12. AvgPool2x2 (8x8->4x4, C=48): SKIP8 -> BUF_A ($0400, 768B)
    ibt r0, #8  : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #48 : sms (!V_C), r0
    iwt r0, #!SKIP8 : sms (!V_INPTR), r0
    iwt r0, #!BUF_A : sms (!V_OUTPTR), r0
    %gsu_call(GsuAvgPool2x2)

    ; 13. down4 (rec 11, 48->96, 16px): BUF_A -> BUF_14 ($1400, 1536B)
    ibt r0, #11 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_A  : sms (!V_INPTR), r0
    iwt r0, #!BUF_14 : sms (!V_OUTPTR), r0
    ibt r0, #16      : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; 14. ResAdd(pos_4x4, rec 29, 1536B) into BUF_14 ($1400) -> hand off to V_CMD=2!
    ibt r0, #29 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_20 : sms (!V_OUTPTR), r0
    iwt r0, #1536    : sms (!V_NBYTES), r0
    %gsu_call(GsuCopyRom)
    iwt r0, #!BUF_14 : sms (!V_RES_PTR), r0 : sms (!V_OUTPTR), r0
    iwt r0, #!BUF_20 : sms (!V_INPTR), r0
    %gsu_call(GsuResAdd)

    stop
    nop

GsuBlock13End:
assert pc() <= $019C00, "GsuBlock13 (GsuCmd1Enc2) exceeded 512 bytes!"

; ============================================================================
; BLOCK 14 ($01:9C00): GsuCmd2Dec — Bottleneck 4x4 + Decoder 8x8
; ============================================================================
org $019C00

GsuBlock14Start:
GsuCmd2Dec:
    ; 1. blk4 (bot4_0: DW=12, PW=13, 4x4x96): BUF_14 -> BUF_20, MID=BUF_2C
    ibt r0, #12 : sms (!V_BLK_REC), r0
    iwt r0, #96 : sms (!V_C), r0
    ibt r0, #4  : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    ibt r0, #0  : sms (!V_Y_IN_LO), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #3  : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_14   : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!BUF_20   : sms (!V_OUTPTR), r0
    iwt r0, #!BUF_2C   : sms (!V_MID_BUF), r0
    iwt r0, #!STYLE_B4 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunDSBlock)

    ; 2. blk5 (bot4_1: DW=14, PW=15, 4x4x96): BUF_20 -> BUF_14, MID=BUF_2C
    ibt r0, #14 : sms (!V_BLK_REC), r0
    iwt r0, #!BUF_20   : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!BUF_14   : sms (!V_OUTPTR), r0
    iwt r0, #!STYLE_B5 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunDSBlock)

    ; 3. up8 (rec 16, 96->48, 16px): BUF_14 -> BUF_20
    ibt r0, #16 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_14 : sms (!V_INPTR), r0
    iwt r0, #!BUF_20 : sms (!V_OUTPTR), r0
    ibt r0, #16      : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; 4. Bilinear2x (4x4->8x8, C=48): BUF_20 -> BUF_14 + ResAdd(SKIP8)
    ibt r0, #48 : sms (!V_C), r0
    ibt r0, #4  : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #0  : sms (!V_SRC_Y0), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #7  : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_20 : sms (!V_INPTR), r0
    iwt r0, #!BUF_14 : sms (!V_OUTPTR), r0
    %gsu_call(GsuBilinear2x)

    iwt r0, #3072    : sms (!V_NBYTES), r0
    iwt r0, #!BUF_14 : sms (!V_RES_PTR), r0 : sms (!V_OUTPTR), r0
    iwt r0, #!SKIP8  : sms (!V_INPTR), r0
    %gsu_call(GsuResAdd)

    ; 5. blk6 (dec8_0: DW=17, PW=18, 8x8x48): BUF_14 -> BUF_24, MID=BUF_34
    ibt r0, #17 : sms (!V_BLK_REC), r0
    ibt r0, #8  : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    ibt r0, #0  : sms (!V_Y_IN_LO), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #7  : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_14   : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!BUF_24   : sms (!V_OUTPTR), r0
    iwt r0, #!BUF_34   : sms (!V_MID_BUF), r0
    iwt r0, #!STYLE_B6 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunDSBlock)

    ; 6. blk7 (dec8_1: DW=19, PW=20, 8x8x48): BUF_24 -> BUF_14, MID=BUF_34
    ibt r0, #19 : sms (!V_BLK_REC), r0
    iwt r0, #!BUF_24   : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!BUF_14   : sms (!V_OUTPTR), r0
    iwt r0, #!STYLE_B7 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunDSBlock)

    iwt r15, #GsuCmd2Dec2
    nop

GsuBlock14End:
assert pc() <= $019E00, "GsuBlock14 (GsuCmd2Dec) exceeded 512 bytes!"

; ============================================================================
; BLOCK 15 ($01:9E00): GsuCmd2Dec2 — Decoder 16x16 + up32 -> RES16_DEC -> STOP
; ============================================================================
org $019E00

GsuBlock15Start:
GsuCmd2Dec2:
    ; 7. up16 (rec 21, 48->32, 64px): BUF_14 -> BUF_A ($0400, 2KB)
    ibt r0, #21 : sms (!V_REC_ID), r0
    iwt r0, #!BUF_14 : sms (!V_INPTR), r0
    iwt r0, #!BUF_A  : sms (!V_OUTPTR), r0
    ibt r0, #64      : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; 8. Bilinear2x (8x8->16x16, C=32): BUF_A -> BUF_14 ($1400, 8KB) + ResAdd(SKIP16)
    ibt r0, #32 : sms (!V_C), r0
    ibt r0, #8  : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #0  : sms (!V_SRC_Y0), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #15 : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_A  : sms (!V_INPTR), r0
    iwt r0, #!BUF_14 : sms (!V_OUTPTR), r0
    %gsu_call(GsuBilinear2x)

    iwt r0, #8192    : sms (!V_NBYTES), r0
    iwt r0, #!BUF_14 : sms (!V_RES_PTR), r0 : sms (!V_OUTPTR), r0
    iwt r0, #!SKIP16 : sms (!V_INPTR), r0
    %gsu_call(GsuResAdd)

    ; 9. blk8 (dec16: DW=22, PW=23, 16x16x32): BUF_14 -> SKIP16 ($9400, now free!), MID=BUF_34
    ibt r0, #22 : sms (!V_BLK_REC), r0
    ibt r0, #16 : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    ibt r0, #0  : sms (!V_Y_IN_LO), r0 : sms (!V_Y_OUT_LO), r0
    ibt r0, #15 : sms (!V_Y_OUT_HI), r0
    iwt r0, #!BUF_14   : sms (!V_INPTR), r0 : sms (!V_RES_PTR), r0
    iwt r0, #!SKIP16   : sms (!V_OUTPTR), r0
    iwt r0, #!BUF_34   : sms (!V_MID_BUF), r0
    iwt r0, #!STYLE_B8 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunDSBlock)

    ; 10. up32 (rec 24, 32->16, 256px): SKIP16 ($9400) -> RES16_DEC ($4400, 4KB!)
    ibt r0, #24 : sms (!V_REC_ID), r0
    iwt r0, #!SKIP16    : sms (!V_INPTR), r0
    iwt r0, #!RES16_DEC : sms (!V_OUTPTR), r0
    iwt r0, #256        : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    stop
    nop

GsuBlock15End:
assert pc() <= $01A000, "GsuBlock15 (GsuCmd2Dec2) exceeded 512 bytes!"

; ============================================================================
; BLOCK 16 ($01:A000): GsuCmd3Strip — Live 8-Strip Decoder Scan-Wave!
; ============================================================================
org $01A000

GsuBlock16Start:
GsuCmd3Strip:
    ; Compute exact 32x32 strip window (4 rows + +/-1 row halo):
    ;   y32_lo = 4 * strip, y32_hi = y32_lo + 3
    ;   y32_in_lo = max(0, y32_lo - 1), y32_in_hi = min(31, y32_hi + 1)
    lms r0, (!V_STRIP)
    add r0 : add r0          ; y32_lo
    sms (!V_Y32_LO), r0
    move r1, r0
    add #3 : sms (!V_Y32_HI), r0
    move r2, r0

    from r1 : sub #1 : bpl .s32l : nop : ibt r0, #0
.s32l:
    sms (!V_Y32_IN_LO), r0
    move r3, r0
    from r2 : add #1 : ibt r4, #31 : cmp r4 : blt .s32h : nop : move r0, r4
.s32h:
    sms (!V_Y32_IN_HI), r0

    ; 1. Bilinear2x (16x16->32x32, C=16): RES16_DEC -> S32_IN [y32_in_lo..y32_in_hi]
    ibt r0, #16 : sms (!V_C), r0
    ibt r0, #16 : sms (!V_SRC_W), r0 : sms (!V_SRC_H), r0
    ibt r0, #0  : sms (!V_SRC_Y0), r0
    lms r0, (!V_Y32_IN_LO) : sms (!V_Y_OUT_LO), r0
    lms r0, (!V_Y32_IN_HI) : sms (!V_Y_OUT_HI), r0
    iwt r0, #!RES16_DEC : sms (!V_INPTR), r0
    iwt r0, #!S32_IN    : sms (!V_OUTPTR), r0
    %gsu_call(GsuBilinear2x)

    ; 2. ResAdd(SKIP32[y32_in_lo..y32_in_hi], S32_IN) -> S32_IN
    lms r0, (!V_Y32_IN_HI) : lms r1, (!V_Y32_IN_LO) : sub r1 : inc r0
    iwt r6, #512 : lmult : sms (!V_NBYTES), r4
    lms r0, (!V_Y32_IN_LO) : iwt r6, #512 : lmult
    iwt r0, #!SKIP32 : add r4 : sms (!V_RES_PTR), r0
    iwt r0, #!S32_IN : sms (!V_INPTR), r0 : sms (!V_OUTPTR), r0
    %gsu_call(GsuResAdd)

    ; 3. blk9 (dec32: DW=25, PW=26, 32x32x16): S32_IN -> S32_OUT [y32_lo..y32_hi]
    lms r0, (!V_Y32_LO) : lms r1, (!V_Y32_IN_LO) : sub r1
    iwt r6, #512 : lmult
    iwt r0, #!S32_IN : add r4 : sms (!V_RES_PTR), r0

    ibt r0, #25 : sms (!V_BLK_REC), r0
    ibt r0, #16 : sms (!V_C), r0
    ibt r0, #32 : sms (!V_W_FULL), r0 : sms (!V_H_FULL), r0
    lms r0, (!V_Y32_IN_LO) : sms (!V_Y_IN_LO), r0
    lms r0, (!V_Y32_LO)    : sms (!V_Y_OUT_LO), r0
    lms r0, (!V_Y32_HI)    : sms (!V_Y_OUT_HI), r0
    iwt r0, #!S32_IN   : sms (!V_INPTR), r0
    iwt r0, #!S32_OUT  : sms (!V_OUTPTR), r0
    iwt r0, #!S32_MID  : sms (!V_MID_BUF), r0
    iwt r0, #!STYLE_B9 : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRunDSBlock)

    ; 4. Output Head: out_norm -> SiLU -> head (rec 27, 16->12, out_mode=1)
    ibt r0, #16  : sms (!V_C), r0
    iwt r0, #128 : sms (!V_NPIX), r0
    iwt r0, #!S32_OUT   : sms (!V_INPTR), r0
    iwt r0, #!OUT_STYLE : sms (!V_STYLE_PTR), r0
    %gsu_call(GsuRmsNormAda)

    iwt r0, #2048    : sms (!V_NBYTES), r0
    iwt r0, #!S32_OUT : sms (!V_INPTR), r0
    %gsu_call(GsuSiluInPlace)

    ibt r0, #27  : sms (!V_REC_ID), r0
    iwt r0, #!S32_OUT  : sms (!V_INPTR), r0
    iwt r0, #!S32_PRED : sms (!V_OUTPTR), r0
    iwt r0, #128       : sms (!V_NPIX), r0
    %gsu_call(GsuRunPW)

    ; 5. Rectified Flow Step Update + Unpatchify/Bayer4/PLOT -> RPIX; STOP!
    %gsu_call(GsuStepUpdate)
    %gsu_call(GsuPlotPatchStrip)
    rpix
    stop
    nop

GsuBlock16End:
assert pc() <= $01A200, "GsuBlock16 (GsuCmd3Strip) exceeded 512 bytes!"
