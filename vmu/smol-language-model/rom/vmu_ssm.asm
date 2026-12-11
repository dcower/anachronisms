; =============================================================================
; r/VMU — 2020s Reddit Titles Hallucinated Inside a 1998 Sega Dreamcast VMU!
; Powered by a 2024 3-Layer MinGRU + BitNet b1.58 + INT4 SSM (VSSM v3)
; Strictly Inside 512 Bytes of WRAM & <= 64 KB Single-Bank LDC Flash ROM
;
; Hardware Budget Strictly Enforced (ZERO host-side cheats):
;   - CPU:   Sanyo LC8670 ("Potato", 600 kHz RC / 6 = 100 kHz cyc; 6 MHz docked)
;   - WRAM:  Strictly <= 512 bytes total (Bank 0: 256B, Bank 1: 256B, 0B VTRBF)
;            Includes 192B persistent 3-layer SSM state: h[0..1] in Bank 1 (128B)
;            + h[2] in Bank 0 $C0..$FF (64B)!
;   - XRAM:  192 bytes (48x32 1-bit monochrome LCD across XBNK 0 & 1 + icons)
;   - Flash: <= 64 KB single-bank LDC execution (0x0000..0x17FF kernel,
;            0x1800..0xFFFF ssm_weights.bin — up to 59,392 B weights!)
;   - Audio: Timer 1 (T1CNT/T1LR/T1LC) 1-bit piezo buzzer blips & upvote chirp
;   - Input: Port 3 active-low: A=new post, B=cycle subreddit, Up=upvote!,
;            Down=cycle temp, Left/Right=prev/next seed, Mode=splash screen
; =============================================================================

; --- Sanyo LC8670 Special Function Registers (0x100..0x1FF) ---
ACC     = $100
PSW     = $101          ; b7:CY b6:AC b4:IRBK1 b3:IRBK0 b2:OV b1:RAMBK0 b0:P
B       = $102
C       = $103
TRL     = $104
TRH     = $105
SP      = $106          ; Hardware stack pointer (Bank 0, grows up $80..$9F)
PCON    = $107          ; Power control (b0:HALT, b1:HOLD)
IE      = $108
OCR     = $10E          ; Oscillation Control ($81 = 600kHz RC / 6)
T1CNT   = $118          ; Timer 1 control (b6:T1LRUN piezo enable)
T1LC    = $11A          ; Timer 1 Low Compare (duty cycle)
T1LR    = $11B          ; Timer 1 Low Reload (pitch period)
MCR     = $120          ; LCD Mode Control ($09 = graphics + refresh ON)
XBNK    = $125          ; LCD XRAM Bank select (0=top, 1=bottom, 2=icons)
VCCR    = $127          ; LCD Display Enable ($80 = ON)
P3      = $14C          ; Active-low buttons: b0:U b1:D b2:L b3:R b4:A b5:B b6:M b7:S

; =============================================================================
; COMPLETE 512-BYTE WRAM MAP (VSSM v3 — EVERY SINGLE BYTE DOCUMENTED)
; =============================================================================
;
; --- WRAM BANK 0 ($00..$FF = 256 bytes): System, Config, Top-12 (u16), UI, Stack, h[2] ---
B0_R0       = $00       ; Indirect pointer R0 (RAM)
B0_R1       = $01       ; Indirect pointer R1 (RAM)
B0_R2       = $02       ; Indirect pointer R2 (SFR / XRAM $180..$1FB)
B0_R3       = $03       ; Indirect pointer R3 (SFR)

CFG_L       = $04       ; Number of SSM layers (1..3)
CFG_D       = $05       ; Model/state dimension D (multiple of 4, <= 64)
CFG_D4      = $06       ; D / 4 (packed ternary bytes per row)
CFG_DFF     = $07       ; FFN tile dimension D_ff (multiple of 4, <= 48 when D=64)
CFG_DFF4    = $08       ; D_ff / 4
CFG_V_L     = $09       ; Vocabulary size V low byte (u16 V <= 512)
CFG_TOK_B   = $0A       ; Bytes per vocab entry (4, 6, or 8)
CFG_TOPK    = $0B       ; Top-K sampling width (4 for v1, 12 for v2/v3)
B1_H0       = $0C       ; Bank 1 base of h[0] ($10)
B1_H1       = $0D       ; Bank 1 base of h[1] ($10 + D)
B1_X        = $0E       ; Bank 1 base of x    ($10 + 2*D)
B1_TMP      = $0F       ; Bank 1 base of tmp  ($10 + 3*D)

PTR_VOC_L   = $10       ; ROM pointer to vocab[V * CFG_TOK_B]
PTR_VOC_H   = $11
PTR_SIG_L   = $12       ; ROM pointer to SIGMOID_LUT[256]
PTR_SIG_H   = $13
PTR_TANH_L  = $14       ; ROM pointer to TANH_LUT[256]
PTR_TANH_H  = $15
PTR_EXP_L   = $16       ; ROM pointer to EXP_LUT[256]
PTR_EXP_H   = $17
PTR_EMB_L   = $18       ; ROM pointer to off_emb (EMB_LUT[16] + INT4 emb[V*D/2] in v3)
PTR_EMB_H   = $19
PTR_LAY_L   = $1A       ; ROM pointer to layers[0]
PTR_LAY_H   = $1B
PTR_LM_L    = $1C       ; ROM pointer to lm_head
PTR_LM_H    = $1D
CUR_PTR_L   = $1E       ; Active ROM matrix cursor
CUR_PTR_H   = $1F

AUX_PTR_L   = $20       ; Secondary ROM cursor (bias table / font glyph)
AUX_PTR_H   = $21
WH_PTR_L    = $22       ; W_h row pointer during fused MinGRU loop
WH_PTR_H    = $23
BZ_PTR_L    = $24       ; b_z pointer during MinGRU loop
BZ_PTR_H    = $25
BH_PTR_L    = $26       ; b_h pointer during MinGRU loop
BH_PTR_H    = $27
SC_Z        = $28       ; scale_u8 for W_z
SH_Z        = $29       ; shift_u8 - 8 for W_z
SC_H        = $2A       ; scale_u8 for W_h
SH_H        = $2B       ; shift_u8 - 8 for W_h
MAT_SC      = $2C       ; Active matrix scale_u8
MAT_SH      = $2D       ; Active matrix shift_u8 - 8
CUR_LAYER   = $2E       ; Active layer index (0..L-1)
CUR_H_BASE  = $2F       ; Base addr of h[CUR_LAYER] (Bank 1 for l=0,1; Bank 0 $C0 for l=2)

ROW_IDX     = $30       ; Row loop index low byte
ROW_MAX     = $31       ; Row loop bound (<= 255 for layers/FFN)
PRE_Z       = $32       ; Scalar pre_z (i8)
PRE_H       = $33       ; Scalar pre_h (i8)
GATE_Z      = $34       ; Scalar z = SIGMOID[pre_z^$80] (u8)
GATE_HT     = $35       ; Scalar ht = TANH[pre_h^$80] (i8)
GATE_H      = $36       ; Scalar old h[l][i] (i8)
MUL_HI1     = $37       ; Unsigned MUL temp hi1
MUL_LO1     = $38       ; Unsigned MUL temp lo1
MUL_HI2     = $39       ; Unsigned MUL temp hi2
MUL_LO2     = $3A       ; Unsigned MUL temp lo2
DOT_BIAS    = $3B       ; Active row bias (i8)
DOT_RES     = $3C       ; Active scaled dot result (i8)
VEC_BASE    = $3D       ; Input vector base address
VEC_K4      = $3E       ; Input packed byte count (K/4 for ternary, K/2 for INT4)
VEC_BANK    = $3F       ; Input vector RAM bank (1 for Bank 1, 0 for Bank 0 h[2])

TOP_TOK0    = $40       ; $40..$4B (12B): Top-K candidate token IDs (LOW byte)
TOP_LOG0    = $4C       ; $4C..$57 (12B): Top-K candidate logits (i8, highest-first)

TOP_SUM     = $58       ; Sum of Top-K exp weights (u8 <= 252; 2-pass, zero TOP_W RAM!)
TOP_THRESH  = $59       ; Sample threshold ((RNG_L * TOP_SUM) >> 8)
CAND_TOK    = $5A       ; Candidate token ID low byte during Top-K insert
CAND_LOG    = $5B       ; Candidate logit during Top-K insert
RNG_L       = $5C       ; 16-bit Galois LFSR low byte
RNG_H       = $5D       ; 16-bit Galois LFSR high byte
SEED_L      = $5E       ; User seed low byte (default $98 -> $1998)
SEED_H      = $5F       ; User seed high byte (default $19 -> $1998)

TEMP_MUL    = $60       ; Sampling temp_mul: 2=BAL, 4=CALM, 1=WILD, 0=GRDY
SUB_IDX     = $61       ; Active subreddit index: 0..3 = subs (toks 4..7), 4 = ALL (tok 0)
CUR_TOK     = $62       ; Current token ID low byte
GEN_STEP    = $63       ; Tokens generated in current sequence
CHAR_COUNT  = $64       ; Characters rendered on LCD (max 48)
CUR_COL     = $65       ; LCD text column (0..11)
CUR_ROW     = $66       ; LCD text row (0..4; Row 0 = header, Rows 1..4 = title)
PREV_P3     = $67       ; Previous P3 button state (edge detection)
ROM_STATUS  = $68       ; 0=splash, 1=generating, 2=post_idle
BUZZ_PITCH  = $69       ; Timer 1 reload value for piezo blip
GLYPH_IDX   = $6A       ; Char index (ascii - $20)
GLYPH_ROW   = $6B       ; Scanline counter (0..5)
GLYPH_TMP   = $6C       ; Current pixel y (0..31)
DRAW_XADDR  = $6D       ; XRAM low address ($80..$FB)
DRAW_XBNK   = $6E       ; XRAM bank (0 or 1)
DRAW_ODD    = $6F       ; 0 = even col (hi nibble), 1 = odd col (lo nibble)

DRAW_NIB    = $70       ; Current 4-bit glyph row nibble
DOT_SIGN    = $71       ; Sign flag for 16-bit accumulator scaling
TMP16_L     = $72       ; General 16-bit scratch low
TMP16_H     = $73       ; General 16-bit scratch high
KARMA_VAL   = $74       ; Fake Reddit karma counter (0..99, incremented by Up button!)
HDR_INV     = $75       ; 0 = normal text, $0F = invert glyph nibble
B0_DOT_ACCL = $76       ; Bank-0 dot_ternary_row_b0 accumulator low
B0_DOT_ACCH = $77       ; Bank-0 dot_ternary_row_b0 accumulator high
B0_DOT_IDX  = $78       ; Bank-0 dot_ternary_row_b0 byte index
B0_DOT_K4   = $79       ; Bank-0 dot_ternary_row_b0 K/4
B0_DOT_TRIT = $7A       ; Bank-0 dot_ternary_row_b0 packed byte
B0_DOT_VAL  = $7B       ; Bank-0 dot_ternary_row_b0 current activation
K_IDX       = $7C       ; Loop index for Top-K insertion / sampling
K_MAXM1     = $7D       ; CFG_TOPK - 1
UPV_FLASH   = $7E       ; Upvote flash toggle flag
CFG_VER     = $7F       ; VSSM format version (1, 2, 3, or 4)

; $80..$9F (32B): Hardware CPU Stack (SP starts at $7F, grows upward; observed max ~12B!)
CFG_V_H     = $A0       ; Vocabulary size V high byte (0 for V<=255, 1..2 for V<=512)
CFG_NFFN    = $A1       ; Sequential FFN tiles per layer (1 for v1/v2, 2..3 for v3/v4)
CFG_FLAGS   = $A2       ; v3/v4 flags: b0=i4_emb b1=i4_lm b2=tied b3=i4_mg b4=i4_up b5=i4_dn b6=prenorm b7=act_lut
FFN_IDX     = $A3       ; Current FFN tile counter (0..CFG_NFFN-1)
CUR_TOK_H   = $A4       ; Current token ID high byte (for V > 255)
CAND_TOK_H  = $A5       ; Candidate token ID high byte during Top-K insert
ROW_IDX_H   = $A6       ; Row loop index high byte (for V > 255 LM head)
CFG_D2      = $A7       ; D / 2 (packed INT4 bytes per row = 32 for D=64)
TOP_TOK_H0  = $A8       ; $A8..$B3 (12B): Top-K candidate token IDs (HIGH byte)
; $B4..$BF (12B): VSSM v4 config, Pre-Norm gain, shared 4-token history (conv + rep), D_ff/2
CFG_FLAGS2  = $B4       ; v4 flags2: b0=glu b1=conv_l0 b2=diag_fb b3=h_init b4=pos_emb b5=pr_lm b6=pr_lay
CFG_DECODE  = $B5       ; v4 decode_cfg: b0=4x12 wrap guard, b1=4-tok rep pen, b7..2=pen>>2
PTR_EXT_L   = $B6       ; ROM pointer to off_extra (conv_w, h_init, pos_emb)
PTR_EXT_H   = $B7
NORM_G      = $B8       ; Active L1 Pre-Norm gain g = INV_NORM_LUT[s>>5] (Q2.6, 64=1.0)
HIST_LEN    = $B9       ; Valid tokens in 4-token history ring (0..4)
HIST_HI     = $BA       ; High bits (b0..b3) of HIST[0..3] for V <= 512
HIST_L0     = $BB       ; HIST[0] low byte (most recent input token)
HIST_L1     = $BC       ; HIST[1] low byte (t-1)
HIST_L2     = $BD       ; HIST[2] low byte (t-2)
HIST_L3     = $BE       ; HIST[3] low byte (t-3)
CFG_DFF2    = $BF       ; D_ff / 2 (packed INT4 bytes per W_dn row = 24 for D_ff=48)
B0_H2       = $C0       ; $C0..$FF (64B): Layer 2 persistent SSM hidden state h[2]!

; --- WRAM BANK 1 ($00..$FF = 256 bytes): Dedicated SSM Neural Engine ---
B1_R0       = $00       ; Bank 1 indirect pointer R0 (input vector walk)
B1_R1       = $01       ; Bank 1 indirect pointer R1 (read/write + SM_LSB walk)
DOT_ACC_L   = $02       ; 16-bit signed dot accumulator (low)
DOT_ACC_H   = $03       ; 16-bit signed dot accumulator (high)
DOT_IDX     = $04       ; Byte index within packed weight row
DOT_K4      = $05       ; Packed weight byte count (K/4 ternary or K/2 INT4)
DOT_TRITS   = $06       ; Current packed byte (4 trits or 2 INT4 nibbles)
DOT_VAL     = $07       ; Current activation / sign scratch
SM_LSB0     = $08       ; $08..$0F (8B): Saved LSBs for lossless sign-mag packing (up to 64 elems)
DOT_TCNT    = $08       ; Alias for 4-trit counter inside dot_ternary_row (disjoint from INT4)
; $10..$FF (240B): Dynamic SSM vectors (for L=3, D=64, D_ff=48):
;   h[0] = $10..$4F (64B), h[1] = $50..$8F (64B), x = $90..$CF (64B), tmp = $D0..$FF (48B)

WEIGHTS_BASE = $1800    ; Fixed ROM base of ssm_weights.bin (up to 59,392 B <= 64 KB LDC!)

; =============================================================================
; RESET & INTERRUPT VECTORS ($0000..$01FF)
; =============================================================================
    .org $0000
    jmpf start

    .org $0003
    reti                ; INT0
    .org $000B
    reti                ; INT1
    .org $0013
    reti                ; INT2 / T0L
    .org $001B
    reti                ; INT3 / Base Timer
    .org $0023
    reti                ; T0H
    .org $002B
    reti                ; T1H / T1L
    .org $0033
    reti                ; SIO0
    .org $003B
    reti                ; SIO1
    .org $0043
    reti                ; RFB
    .org $004B
    reti                ; P3 key interrupt

; =============================================================================
; READ-ONLY GRAPHICS & SUBREDDIT TABLES ($0050..$01FC, 429B in vector gap!)
; =============================================================================
    .org $0050
SUB_START_TOKS:
    .byte $04, $05, $06, $07, $00   ; Start tokens for subs 0..3 + ALL (0)

SUB_LABELS:                         ; 8 bytes each (4 HuggingFace subreddits + ALL)
    .byte "R/ASKRED"                ; SUB_IDX = 0 (tok 4: r/AskReddit)
    .byte "R/AITA  "                ; SUB_IDX = 1 (tok 5: r/AmItheAsshole)
    .byte "R/ELI5  "                ; SUB_IDX = 2 (tok 6: r/explainlikeimfive)
    .byte "R/DADJOK"                ; SUB_IDX = 3 (tok 7: r/dadjokes)
    .byte "R/ALL   "                ; SUB_IDX = 4 (tok 0: <ANY>)

    .include "font_4x6.inc"
    .include "splash_art.inc"

; =============================================================================
; STANDARD DREAMCAST VMS GAME HEADER ($0200..$047F, 640 bytes)
; =============================================================================
    .org $0200
VMS_HEADER:
    .byte "r/VMU 512B      "                ; $00..$0F: 16B VMS menu short desc
    .byte "2020s Reddit SSM in 512B VMU RAM" ; $10..$2F: 32B Dreamcast long desc
    .byte "ANACH-R-VMU", 0, 0, 0, 0, 0      ; $30..$3F: 16B app ID (NUL-padded)
    .word $0001                             ; $40..$41: 1 icon frame
    .word $0001                             ; $42..$43: animation speed
    .word $0000                             ; $44..$45: no graphic eyecatch
    .word $0000                             ; $46..$47: CRC-16 (patched by build_rom.py)
    .word $0000, $0000                      ; $48..$4B: payload size (patched by build_rom.py)
    .byte 0,0,0,0, 0,0,0,0, 0,0,0,0, 0,0,0,0, 0,0,0,0 ; $4C..$5F: 20B reserved

    .org $0260
    .include "icon_data.inc"                ; $0260..$027F palette + $0280..$047F 32x32 icon

; =============================================================================
; MAIN KERNEL CODE ($0480..$17FF)
; =============================================================================
    .org $0480

start:
    mov #$00, IE                ; Disable interrupts for deterministic timing
    mov #$7F, SP                ; Reset hardware stack in Bank 0 ($80..$9F)
    clr1 PSW, 1                 ; Select WRAM Bank 0 as default control bank
    clr1 PSW, 3                 ; IRBK0 = 0
    clr1 PSW, 4                 ; IRBK1 = 0
    mov #$81, OCR               ; 600 kHz RC oscillator / 6 = 100 kHz cycles
    mov #$09, MCR               ; LCD graphics mode + refresh enabled
    mov #$80, VCCR              ; LCD display ON
    mov #$00, T1CNT             ; Piezo buzzer OFF

    ; Light up GAME icon in XRAM Bank 2 ($182 bit 4)
    mov #$02, XBNK
    mov #$10, $182
    mov #$00, $184
    mov #$00, XBNK

    ; Default interactive parameters: seed = $1998, temp_mul = 2 (BAL), sub = 0 (r/ASKRED)
    mov #$00, ROM_STATUS
    mov #$98, SEED_L
    mov #$19, SEED_H
    mov #$02, TEMP_MUL
    mov #$00, SUB_IDX
    mov #$2A, KARMA_VAL         ; Default ^42 karma!
    mov #$00, HDR_INV
    mov #$00, UPV_FLASH
    mov #$FF, PREV_P3

    ; Parse ssm_weights.bin 32-byte header at $1800 into Bank 0 config cache
    callf load_model_header

    ; Display crisp 48x32 r/VMU Snoo + Upvote Boot Splash & startup chime!
    callf show_boot_splash

; --- Interactive Event Loop (P3 active-low) ---
; A = new post, B = cycle subreddit, Up = Upvote!, Down = cycle temp, L/R = seed, MODE = splash
main_idle_loop:
    mov #$01, PCON              ; HALT CPU until button change

poll_buttons:
    ld P3
    st TMP16_L
    xor #$FF
    and PREV_P3
    st TMP16_H
    ld TMP16_L
    st PREV_P3

    ld TMP16_H
    bz main_idle_loop

    bp TMP16_H, 4, .btn_a
    bp TMP16_H, 5, .btn_b
    bp TMP16_H, 0, .btn_up
    bp TMP16_H, 1, .btn_down
    bp TMP16_H, 3, .btn_right
    bp TMP16_H, 2, .btn_left
    bp TMP16_H, 6, .btn_mode
    jmpf main_idle_loop

.btn_mode:
    callf show_boot_splash
    jmpf main_idle_loop

.btn_a:
    ld ROM_STATUS
    bz .do_gen
.btn_right:
    inc SEED_L
    ld SEED_L
    bnz .do_gen
    inc SEED_H
    br .do_gen

.btn_left:
    ld SEED_L
    bnz .dec_lo
    dec SEED_H
.dec_lo:
    dec SEED_L
    br .do_gen

.btn_b:
    inc SUB_IDX
    ld SUB_IDX
    bne #$05, .do_gen
    mov #$00, SUB_IDX
    br .do_gen

.btn_up:
    ld ROM_STATUS
    bz .do_gen
    inc KARMA_VAL
    ld KARMA_VAL
    bne #100, .karma_ok
    mov #$01, KARMA_VAL
.karma_ok:
    mov #$01, UPV_FLASH
    callf draw_subreddit_header
    mov #$C4, BUZZ_PITCH
    callf piezo_blip
    mov #$DC, BUZZ_PITCH
    callf piezo_blip
    mov #$00, UPV_FLASH
    callf draw_subreddit_header
    jmpf main_idle_loop

.btn_down:
    ld TEMP_MUL
    be #$02, .set_t4
    be #$04, .set_t1
    be #$01, .set_t0
    mov #$02, TEMP_MUL
    br .do_gen
.set_t4:
    mov #$04, TEMP_MUL
    br .do_gen
.set_t1:
    mov #$01, TEMP_MUL
    br .do_gen
.set_t0:
    mov #$00, TEMP_MUL

.do_gen:
    callf run_generation
    mov #$02, ROM_STATUS
    jmpf main_idle_loop

; =============================================================================
; BOOT SPLASH SCREEN (48x32 Snoo + Upvote + "R/VMU 512B" + "A:NEW B:SUB")
; =============================================================================
show_boot_splash:
    mov #$00, ROM_STATUS
    mov #<SPLASH_48X32, CUR_PTR_L
    mov #>SPLASH_48X32, CUR_PTR_H
    mov #$00, GLYPH_TMP

.sp_y_loop:
    ld GLYPH_TMP
    callf y_to_xram
    st B0_R2
    ld B
    st XBNK

    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    mov #$00, ROW_IDX
.sp_col_loop:
    ld ROW_IDX
    ldc
    st @R2
    inc B0_R2
    inc ROW_IDX
    ld ROW_IDX
    bne #$06, .sp_col_loop

    ld CUR_PTR_L
    add #$06
    st CUR_PTR_L
    ld CUR_PTR_H
    addc #$00
    st CUR_PTR_H

    inc GLYPH_TMP
    ld GLYPH_TMP
    be #32, .sp_done
    jmpf .sp_y_loop

.sp_done:
    mov #$00, XBNK
    mov #$C0, BUZZ_PITCH
    callf piezo_blip
    mov #$D8, BUZZ_PITCH
    callf piezo_blip
    ret

; =============================================================================
; LOAD MODEL HEADER ($1800..$181F) -> Bank 0 Config & ROM Pointers (v1/v2/v3)
; =============================================================================
load_model_header:
    mov #<WEIGHTS_BASE, TRL
    mov #>WEIGHTS_BASE, TRH

    mov #$04, ACC               ; $04: ver (1, 2, or 3)
    ldc
    st CFG_VER

    mov #$05, ACC               ; $05: L (1..3)
    ldc
    st CFG_L

    mov #$06, ACC               ; $06: D (<= 64)
    ldc
    st CFG_D
    ror
    and #$7F
    st CFG_D2                   ; D / 2 (INT4 packed bytes/row)
    ror
    and #$3F
    st CFG_D4                   ; D / 4 (ternary packed bytes/row)

    mov #$07, ACC               ; $07: D_ff (<= 48 per tile)
    ldc
    st CFG_DFF
    ror
    and #$7F
    st CFG_DFF2                 ; D_ff / 2 (INT4 W_dn bytes/row)
    ror
    and #$3F
    st CFG_DFF4                 ; D_ff / 4 (ternary W_dn bytes/row)

    ; VSSM v4 (and v3-compatible header offsets $08..$1F)
    mov #$08, ACC
    ldc
    st CFG_V_L
    mov #$09, ACC
    ldc
    st CFG_V_H

    mov #$19, ACC               ; $19: tok_bytes (6 or 8)
    ldc
    bnz .v4_tb_ok
    mov #$06, ACC
.v4_tb_ok:
    st CFG_TOK_B

    mov #$1A, ACC               ; $1A: n_ffn (1..3)
    ldc
    bnz .v4_nffn_ok
    mov #$01, ACC
.v4_nffn_ok:
    st CFG_NFFN

    mov #$1B, ACC               ; $1B: flags
    ldc
    st CFG_FLAGS
    mov #$1C, ACC               ; $1C: flags2
    ldc
    st CFG_FLAGS2
    mov #$1D, ACC               ; $1D: decode_cfg
    ldc
    st CFG_DECODE

    mov #$00, PTR_EXT_L
    mov #$00, PTR_EXT_H
    mov #$1E, ACC               ; $1E..$1F: off_extra (u16 LE)
    ldc
    st TMP16_L
    mov #$1F, ACC
    ldc
    st TMP16_H
    or TMP16_L
    bz .hdr_common
    ld TMP16_L
    st PTR_EXT_L
    ld TMP16_H
    add #>WEIGHTS_BASE
    st PTR_EXT_H

.hdr_common:
    mov #$18, ACC               ; $18: top_k (0->4, else 12)
    ldc
    bnz .topk_ok
    mov #$04, ACC
.topk_ok:
    st CFG_TOPK
    dec ACC
    st K_MAXM1

    ; Dynamic Bank 1 vector offsets: h0=$10, h1=$10+D, x=$10+2D, tmp=$10+3D
    mov #$10, B1_H0
    mov #$10, ACC
    add CFG_D
    st B1_H1
    add CFG_D
    st B1_X
    add CFG_D
    st B1_TMP

    ; Load u16 LE offsets from header + WEIGHTS_BASE ($1800) into PTR_VOC..PTR_LM
    mov #$0A, TMP16_L           ; header offset: $0A, $0C, $0E, $10, $12
    mov #PTR_VOC_L, B0_R0       ; dest: PTR_VOC($10), PTR_SIG($12), skip TANH/EXP, PTR_EMB($18)..
.hdr_ptr_loop:
    ld TMP16_L
    ldc
    st @R0
    inc B0_R0
    inc TMP16_L
    ld TMP16_L
    ldc
    add #>WEIGHTS_BASE
    st @R0
    inc B0_R0
    inc TMP16_L
    ld B0_R0
    bne #PTR_TANH_L, .hdr_ptr_chk
    ; Fill PTR_TANH = PTR_SIG+$100, PTR_EXP = PTR_SIG+$200
    ld PTR_SIG_L
    st PTR_TANH_L
    st PTR_EXP_L
    ld PTR_SIG_H
    inc ACC
    st PTR_TANH_H
    inc ACC
    st PTR_EXP_H
    mov #PTR_EMB_L, B0_R0
.hdr_ptr_chk:
    ld TMP16_L
    bne #$14, .hdr_ptr_loop
    ret

; =============================================================================
; DRAW CRISP ROW-0 SUBREDDIT + KARMA HEADER BAR ("R/ASKRED ^42") + Y=6 DIVIDER
; =============================================================================
draw_subreddit_header:
    mov #$00, HDR_INV
    mov #$00, CUR_ROW
    mov #$00, CUR_COL

    ld SUB_IDX
    st C
    mov #$08, B
    mov #$00, ACC
    mul
    st TMP16_H
    ld C
    add #<SUB_LABELS
    st CUR_PTR_L
    ld TMP16_H
    addc #>SUB_LABELS
    st CUR_PTR_H

    mov #$00, ROW_IDX
.sub_hdr_loop:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    callf draw_ascii_char
    inc CUR_COL
    inc ROW_IDX
    ld ROW_IDX
    bne #$08, .sub_hdr_loop

    mov #$20, ACC
    callf draw_ascii_char
    inc CUR_COL
    ld UPV_FLASH
    bz .no_upv_inv
    mov #$0F, HDR_INV
.no_upv_inv:
    mov #$5E, ACC               ; '^' upvote arrow
    callf draw_ascii_char
    mov #$00, HDR_INV
    inc CUR_COL

    ; Cols 10..11: 2-digit decimal KARMA_VAL (00..99) via hardware DIV!
    ld KARMA_VAL
    st C
    mov #10, B
    mov #$00, ACC
    div                         ; C = tens, B = ones
    ld B
    add #$30
    st TMP16_L
    push TMP16_L
    ld C
    add #$30
    callf draw_ascii_char
    inc CUR_COL
    pop ACC
    callf draw_ascii_char

    ; Solid 1-pixel horizontal divider line at y = 6 (XRAM Bank 0 $1B0..$1B5)
    mov #$00, XBNK
    mov #$FF, $1B0
    mov #$FF, $1B1
    mov #$FF, $1B2
    mov #$FF, $1B3
    mov #$FF, $1B4
    mov #$FF, $1B5
    ret

; =============================================================================
; RUN FULL REDDIT POST GENERATION (Subreddit Token -> 3-Layer MinGRU -> LCD)
; =============================================================================
run_generation:
    mov #$01, ROM_STATUS
    callf clear_lcd
    callf clear_hidden_states

    ld SEED_L
    xor SEED_H
    and #$3F
    add #12
    st KARMA_VAL

    mov #$00, UPV_FLASH
    callf draw_subreddit_header

    ld SEED_L
    st RNG_L
    ld SEED_H
    st RNG_H
    or RNG_L
    bnz .seed_ok
    mov #$E1, RNG_L
    mov #$AC, RNG_H
.seed_ok:

    mov #<SUB_START_TOKS, TRL
    mov #>SUB_START_TOKS, TRH
    ld SUB_IDX
    ldc
    st CUR_TOK
    mov #$00, CUR_TOK_H

    mov #$00, GEN_STEP
    mov #$00, CHAR_COUNT
    mov #$00, CUR_COL
    mov #$01, CUR_ROW

.gen_loop:
    ld CUR_ROW
    be #$05, .skip_cur_on
    ld CUR_COL
    be #12, .skip_cur_on
    mov #$0F, HDR_INV
    mov #$20, ACC
    callf draw_ascii_char
    mov #$00, HDR_INV
.skip_cur_on:
    mov #$02, XBNK
    mov #$01, $184
    mov #$00, XBNK

    callf ssm_step

    mov #$02, XBNK
    mov #$00, $184
    mov #$00, XBNK
    ld CUR_ROW
    be #$05, .skip_cur_off
    ld CUR_COL
    be #12, .skip_cur_off
    mov #$20, ACC
    callf draw_ascii_char
.skip_cur_off:

    inc GEN_STEP

    ; Stop on <EOS> (16-bit token == 1)
    ld CUR_TOK_H
    bnz .not_eos
    ld CUR_TOK
    be #$01, .gen_done
.not_eos:

    callf render_token

    ld CHAR_COUNT
    be #192, .gen_done
    ld GEN_STEP
    be #48, .gen_done
    jmpf .gen_loop

.gen_done:
    mov #$BC, BUZZ_PITCH
    callf piezo_blip
    mov #$D6, BUZZ_PITCH
    callf piezo_blip
    ret

; =============================================================================
; ONE BIT-EXACT VSSM v3/v4 STEP: CUR_TOK -> Conv/Pos -> L Layers -> LM Head
; =============================================================================
ssm_step:
    callf load_embedding
    ld CFG_VER
    bne #$04, .after_v4_in
    callf run_v4_input_cond
.after_v4_in:

    ld PTR_LAY_L
    st CUR_PTR_L
    ld PTR_LAY_H
    st CUR_PTR_H
    mov #$00, CUR_LAYER

.layer_loop:
    ld CUR_LAYER
    bz .set_h0
    be #$01, .set_h1
    mov #B0_H2, CUR_H_BASE
    br .h_base_ok
.set_h0:
    ld B1_H0
    st CUR_H_BASE
    br .h_base_ok
.set_h1:
    ld B1_H1
    st CUR_H_BASE
.h_base_ok:

    ; 2a. Fused MinGRU Gate: W_z, W_h (+ optional diag feedback) -> update h[l]
    callf run_mingru_gate

    ; 2b. Residual Output Projection: x += W_o @ h[l] (ALL-INT4)
    ld CUR_H_BASE
    st VEC_BASE
    mov #$01, VEC_BANK          ; 0=B0 INT4 (h[2]), 1=B1 INT4 (h[0]/h[1]/tmp)
    ld CUR_LAYER
    bne #$02, .wo_b_ok
    mov #$00, VEC_BANK          ; Layer 2 h[2] lives in Bank 0 $C0..$FF!
.wo_b_ok:
    ld CFG_D2
    st VEC_K4
    ld CFG_D
    st ROW_MAX
    callf run_matvec_add_x

    ; 2c-2d. n_ffn Sequential FFN Tiles (reuses 48B tmp -> ZERO extra WRAM!)
    mov #$00, FFN_IDX
.ffn_tile_loop:
    callf run_ffn_up
    ld B1_TMP
    st VEC_BASE
    mov #$01, VEC_BANK          ; Bank 1 INT4
    ld CFG_DFF2
    st VEC_K4
    ld CFG_D
    st ROW_MAX
    callf run_matvec_add_x
    inc FFN_IDX
    ld FFN_IDX
    bne CFG_NFFN, .ffn_tile_loop

    inc CUR_LAYER
    ld CUR_LAYER
    be CFG_L, .layers_done
    jmpf .layer_loop

.layers_done:
    callf run_lm_head_and_sample
    ret

; =============================================================================
; INITIALIZE HIDDEN STATES & 4-TOKEN HISTORY (Zeros)
; =============================================================================
clear_hidden_states:
    mov #$00, HIST_LEN
    mov #$00, HIST_HI

    ld B1_H0
    st B
    ld CFG_D
    add CFG_D
    st C
    set1 PSW, 1
    ld B
    st B1_R0
    ld C
    st DOT_IDX
.clr_h_b1:
    mov #$00, @R0
    inc B1_R0
    dbnz DOT_IDX, .clr_h_b1
    clr1 PSW, 1

    ld CFG_L
    bne #$03, .clr_h_done
    mov #B0_H2, B0_R0
    ld CFG_D
    st TMP16_L
.clr_h_b0:
    mov #$00, @R0
    inc B0_R0
    dbnz TMP16_L, .clr_h_b0
.clr_h_done:
    ret

; Read packed INT4 byte ROM[CUR_PTR + ROW_IDX], map lo/hi nibbles through 16B LUT at BZ_PTR -> B=lo, C=hi
read_lut4_pair:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    st GATE_Z
    ld BZ_PTR_L
    st TRL
    ld BZ_PTR_H
    st TRH
    ld GATE_Z
    and #$0F
    ldc
    st B
    ld GATE_Z
    ror
    ror
    ror
    ror
    and #$0F
    ldc
    st C
    ret

; Add ACC (u8) to 16-bit CUR_PTR
add_cur_ptr_a:
    add CUR_PTR_L
    st CUR_PTR_L
    ld CUR_PTR_H
    addc #$00
    st CUR_PTR_H
    ret

; =============================================================================
; COMPUTE INT4 EMBEDDING ROW POINTER FOR {TMP16_H, TMP16_L} -> CUR_PTR_H:L
; Tied (CFG_FLAGS b2): PTR_LM + tok*(D/2); Untied: PTR_EMB + 16 + tok*(D/2)
; =============================================================================
calc_emb_ptr:
    ld TMP16_L
    st C
    ld CFG_D2
    st B
    ld TMP16_H
    mul                         ; {ACC, C} = tok * (D/2) <= 511*32 = 16352
    st TMP16_H
    bp CFG_FLAGS, 2, .cep_tied
    ld C
    add #$10                    ; + 16B EMB_LUT
    st TMP16_L
    ld TMP16_H
    addc #$00
    st TMP16_H
    ld TMP16_L
    add PTR_EMB_L
    st CUR_PTR_L
    ld TMP16_H
    addc PTR_EMB_H
    st CUR_PTR_H
    ret
.cep_tied:
    ld C
    add PTR_LM_L
    st CUR_PTR_L
    ld TMP16_H
    addc PTR_LM_H
    st CUR_PTR_H
    ret

; Compute CUR_PTR = PTR_EXT + (2*D if conv_l0 else 0)
get_ext_after_conv:
    ld PTR_EXT_L
    st CUR_PTR_L
    ld PTR_EXT_H
    st CUR_PTR_H
    bn CFG_FLAGS2, 1, .geac_done
    ld CFG_D
    add CFG_D
    jmpf add_cur_ptr_a
.geac_done:
    ret

; =============================================================================
; LOAD EMBEDDING emb[CUR_TOK_H:CUR_TOK] -> Bank 1 x[0..D-1] (Tied or Untied INT4)
; =============================================================================
load_embedding:
    ld CUR_TOK
    st TMP16_L
    ld CUR_TOK_H
    st TMP16_H
    callf calc_emb_ptr
    ld PTR_EMB_L
    st BZ_PTR_L
    ld PTR_EMB_H
    st BZ_PTR_H
    mov #$00, ROW_IDX           ; bi = 0 .. CFG_D2-1
    ld B1_X
    st TMP16_L                  ; dest Bank 1 address in x[0..D-1]
.emb4_loop:
    callf read_lut4_pair        ; B = lo, C = hi
    push C
    ld B
    st DOT_RES
    ld TMP16_L
    st B
    ld DOT_RES
    callf write_b1_byte
    inc TMP16_L
    pop DOT_RES
    ld TMP16_L
    st B
    ld DOT_RES
    callf write_b1_byte
    inc TMP16_L
    inc ROW_IDX
    ld ROW_IDX
    bne CFG_D2, .emb4_loop
    ret

; =============================================================================
; V4 INPUT CONDITIONING: Flash-fetched k=3 Conv + 4-Tok History + CUR_COL/ROW Pos
; =============================================================================
run_v4_input_cond:
    bn CFG_FLAGS2, 1, .v4_shift_hist
    ; Tap 1: x[k] = clamp_i7(x[k] + mul_i8_q7(conv_w1[k], emb[HIST[0]][k]))
    ld HIST_LEN
    bz .v4_shift_hist
    ld HIST_L0
    st TMP16_L
    ld HIST_HI
    and #$01
    st TMP16_H
    ld PTR_EXT_L
    st WH_PTR_L
    ld PTR_EXT_H
    st WH_PTR_H
    callf conv_tap_add

    ; Tap 2: x[k] = clamp_i7(x[k] + mul_i8_q7(conv_w2[k], emb[HIST[1]][k]))
    ld HIST_LEN
    be #$01, .v4_shift_hist
    ld HIST_L1
    st TMP16_L
    ld HIST_HI
    ror
    and #$01
    st TMP16_H
    ld PTR_EXT_L
    add CFG_D
    st WH_PTR_L
    ld PTR_EXT_H
    addc #$00
    st WH_PTR_H
    callf conv_tap_add

.v4_shift_hist:
    ld HIST_L2
    st HIST_L3
    ld HIST_L1
    st HIST_L2
    ld HIST_L0
    st HIST_L1
    ld CUR_TOK
    st HIST_L0
    ld HIST_HI
    rol
    and #$0E
    or CUR_TOK_H
    st HIST_HI
    ld HIST_LEN
    be #$04, .v4_pos_chk
    inc HIST_LEN

.v4_pos_chk:
    bp CFG_FLAGS2, 4, .v4_do_pos
    ret
.v4_do_pos:
    ; pos_lut base = PTR_EXT + (2*D if conv_l0 else 0)
    callf get_ext_after_conv
    ld CUR_PTR_L
    st BZ_PTR_L
    ld CUR_PTR_H
    st BZ_PTR_H
    ; Compute c_idx (0..11) in PRE_Z, r_idx (0..3) in PRE_H from CUR_COL (0..12), CUR_ROW (1..4)
    ld CUR_ROW
    dec ACC                     ; row = CUR_ROW - 1 (0..3)
    st PRE_H
    ld CUR_COL
    st PRE_Z
    bne #12, .vp_idx_ok
    mov #$00, PRE_Z             ; col >= 12 -> c_idx = 0, r_idx = min(3, row+1)
    ld PRE_H
    be #$03, .vp_idx_ok
    inc PRE_H
.vp_idx_ok:
    ; Add col_emb[c_idx], then row_emb[r_idx] (at index 12 + r_idx)
    ld PRE_Z
    callf add_pos_slot_a
    ld PRE_H
    add #12
    callf add_pos_slot_a
.v4_in_done:
    ret

; Add INT4 pos embedding slot ACC (0..15) via LUT at BZ_PTR into Bank 1 x[0..D-1]
add_pos_slot_a:
    st C
    ld CFG_D2
    st B
    mov #$00, ACC
    mul
    st TMP16_H
    ld C
    add #$10
    st TMP16_L
    ld TMP16_H
    addc #$00
    st TMP16_H
    ld TMP16_L
    add BZ_PTR_L
    st CUR_PTR_L
    ld TMP16_H
    addc BZ_PTR_H
    st CUR_PTR_H

    mov #$00, ROW_IDX
    mov #$00, VEC_BASE
.alv_loop:
    callf read_lut4_pair        ; B = lo, C = hi
    push C
    ld B
    callf add_delta_to_x_k
    inc VEC_BASE
    pop ACC
    callf add_delta_to_x_k
    inc VEC_BASE
    inc ROW_IDX
    ld ROW_IDX
    bne CFG_D2, .alv_loop
    ret

add_delta_to_x_k:
    st GATE_HT
    ld B1_X
    add VEC_BASE
    st B
    callf read_b1_byte
    st B
    ld GATE_HT
    callf add_clamp_i7
    st GATE_HT
    ld B1_X
    add VEC_BASE
    st B
    ld GATE_HT
    jmpf write_b1_byte

; Conv tap: x[k] = clamp_i7(x[k] + mul_i8_q7(ROM[WH_PTR+k], emb[{TMP16_H,TMP16_L}][k]))
conv_tap_add:
    callf calc_emb_ptr
    ld PTR_EMB_L
    st BZ_PTR_L
    ld PTR_EMB_H
    st BZ_PTR_H
    mov #$00, ROW_IDX
    mov #$00, VEC_BASE
.ct_loop:
    callf read_lut4_pair        ; B = lo, C = hi
    push C
    ld B
    callf .ct_do_elem
    inc VEC_BASE
    pop ACC
    callf .ct_do_elem
    inc VEC_BASE
    inc ROW_IDX
    ld ROW_IDX
    bne CFG_D2, .ct_loop
    ret

.ct_do_elem:
    st C                        ; C = emb[tok][k]
    ld WH_PTR_L
    st TRL
    ld WH_PTR_H
    st TRH
    ld VEC_BASE
    ldc
    st B                        ; B = conv_w[k]
    callf mul_i8_q7
    jmpf add_delta_to_x_k

; =============================================================================
; BANK-AWARE HIDDEN STATE & BANK 1 SCALAR HELPERS
; =============================================================================
read_b1_byte:
    set1 PSW, 1
    ld B
    st B1_R1
    ld @R1
    clr1 PSW, 1
    ret

write_b1_byte:
    st C
    set1 PSW, 1
    ld B
    st B1_R1
    ld C
    st @R1
    clr1 PSW, 1
    ret

read_cur_h:
    ld CUR_LAYER
    be #$02, .rh_b0
    ld CUR_H_BASE
    add ROW_IDX
    st B
    jmpf read_b1_byte
.rh_b0:
    ld ROW_IDX
    add #B0_H2
    st B0_R0
    ld @R0
    ret

write_cur_h:
    st C
    ld CUR_LAYER
    be #$02, .wh_b0
    ld CUR_H_BASE
    add ROW_IDX
    st B
    ld C
    jmpf write_b1_byte
.wh_b0:
    ld ROW_IDX
    add #B0_H2
    st B0_R0
    ld C
    st @R0
    ret

; =============================================================================
; V4 ARITHMETIC HELPERS: mul_i8_q7, add_clamp_i7, L1 Pre-Norm, fold_prenorm_scale
; =============================================================================
; Signed Q0.7 multiply: ACC = 0 if B==0 or C==0 else sign(B*C) * ((|B|*|C|) >> 7)
mul_i8_q7:
    ld B
    bz .mq7_zero
    ld C
    bz .mq7_zero
    mov #$00, DOT_SIGN
    bn B, 7, .mq7_bpos
    mov #$01, DOT_SIGN
    mov #$00, ACC
    sub B
    st B
.mq7_bpos:
    bn C, 7, .mq7_cpos
    not1 DOT_SIGN, 0
    mov #$00, ACC
    sub C
    st C
.mq7_cpos:
    mov #$00, ACC
    mul                         ; {ACC=hi, C=lo} = |a| * |b| <= 16129 ($3F01)
    st TMP16_L
    ld C
    rolc                        ; CY = bit 7 of lo
    ld TMP16_L
    rolc                        ; ACC = (hi << 1) | lo.7 = (|a|*|b|) >> 7 (0..126)
    bn DOT_SIGN, 0, .mq7_done
    bz .mq7_done
    xor #$FF
    inc ACC
.mq7_done:
    ret
.mq7_zero:
    mov #$00, ACC
    ret

; Signed saturating add: ACC = DOT_RES = clamp_i7((int8)B + (int8)ACC)
add_clamp_i7:
    st TMP16_L
    ld B
    st DOT_RES
    mov #$00, B
    bn DOT_RES, 7, .ac_bpos
    mov #$FF, B
.ac_bpos:
    ld DOT_RES
    add TMP16_L
    st C
    ld B
    addc #$00
    bn TMP16_L, 7, .ac_apos
    dec ACC
.ac_apos:
    st B
    jmpf clamp_i16_to_i7

; Scale-Folded Dynamic L1 Pre-Norm: NORM_G = INV_NORM_LUT[min(255, sum(|x|) >> 5)]
compute_l1_prenorm:
    ld B1_X
    st B
    ld CFG_D
    st C
    set1 PSW, 1                 ; === ENTER BANK 1 ===
    ld B
    st B1_R0
    ld C
    st DOT_IDX
    mov #$00, DOT_ACC_L
    mov #$00, DOT_ACC_H
.l1_loop:
    ld @R0
    bn ACC, 7, .l1_pos
    xor #$FF
    inc ACC
.l1_pos:
    add DOT_ACC_L
    st DOT_ACC_L
    bn PSW, 7, .l1_nc
    inc DOT_ACC_H
.l1_nc:
    inc B1_R0
    dbnz DOT_IDX, .l1_loop
    ld DOT_ACC_H
    st B
    ld DOT_ACC_L
    st C
    clr1 PSW, 1                 ; === EXIT BANK 1 ===

    ; idx = min(255, {B, C} >> 5)
    ld B
    and #$E0
    bnz .l1_idx255
    ld C
    rol
    rol
    rol
    and #$07
    st TMP16_L
    ld B
    rol
    rol
    rol
    and #$F8
    or TMP16_L
    br .l1_lookup
.l1_idx255:
    mov #$FF, ACC
.l1_lookup:
    st TMP16_L
    ld PTR_SIG_L
    st TRL
    ld PTR_EXP_H
    inc ACC                     ; INV_NORM_LUT = EXP_LUT + $100
    st TRH
    ld TMP16_L
    ldc
    st NORM_G
    ret

; Fold Q2.6 NORM_G into (MAT_SC, MAT_SH = shift_u8 - 8) -> MAT_SC in 1..255, MAT_SH in 0..7
fold_prenorm_scale:
    ld MAT_SC
    st C
    ld NORM_G
    st B
    mov #$00, ACC
    mul                         ; {ACC=hi, C=lo} = scale_u8 * g_u8
    st B
    ld MAT_SH
    add #$06                    ; (shift_u8 - 8) + 6 (>= 6)
    st MAT_SH
.fp_loop1:
    ld B
    bz .fp_loop2
    ld MAT_SH
    bz .fp_cap255
    dec MAT_SH
    clr1 PSW, 7
    ld B
    rorc
    st B
    ld C
    rorc
    st C
    br .fp_loop1
.fp_loop2:
    ld MAT_SH
    and #$F8                    ; MAT_SH >= 8 <=> eff_sh > 15
    bz .fp_clamp1
    dec MAT_SH
    clr1 PSW, 7
    ld C
    rorc
    st C
    br .fp_loop2
.fp_clamp1:
    ld C
    bnz .fp_store
    mov #$01, ACC
.fp_store:
    st MAT_SC
    ret
.fp_cap255:
    mov #$FF, MAT_SC
    ret

; =============================================================================
; LOSSLESS SIGN-MAGNITUDE VECTOR PACK/UNPACK IN BANK 1 (VEC_BASE, K = 2*VEC_K4)
; Converts vec[k] (i8) <-> (sign<<7) | (|v|>>1), saving LSBs in SM_LSB0..7 ($08..$0F)
; Preserves full [-128..+127] range 100% losslessly; eliminates abs/shift per MAC!
; =============================================================================
pack_vec_sm_b1:
    ld VEC_BASE
    st B
    ld VEC_K4
    ror
    ror
    and #$0F
    st C
    set1 PSW, 1                 ; === ENTER BANK 1 ===
    ld B
    st B1_R0
    mov #SM_LSB0, B1_R1
    ld C
    st DOT_K4
.pv_outer:
    mov #$08, DOT_IDX
    mov #$00, DOT_TRITS
.pv_inner:
    mov #$00, DOT_VAL
    ld @R0
    bn ACC, 7, .pv_pos
    xor #$FF
    inc ACC
    mov #$80, DOT_VAL
.pv_pos:
    clr1 PSW, 7
    rorc                        ; ACC = |v|>>1 (0..64), CY = lsb(|v|)
    or DOT_VAL                  ; OR/ST/LD preserve PSW.CY on LC8670!
    st @R0
    ld DOT_TRITS
    rorc                        ; shift CY into bit 7 -> after 8x: lsb[j] in bit j
    st DOT_TRITS
    inc B1_R0
    dbnz DOT_IDX, .pv_inner
    ld DOT_TRITS
    st @R1
    inc B1_R1
    dbnz DOT_K4, .pv_outer
    clr1 PSW, 1                 ; === EXIT BANK 1 ===
    ret

unpack_vec_sm_b1:
    ld VEC_BASE
    st B
    ld VEC_K4
    ror
    ror
    and #$0F
    st C
    set1 PSW, 1                 ; === ENTER BANK 1 ===
    ld B
    st B1_R0
    mov #SM_LSB0, B1_R1
    ld C
    st DOT_K4
.uv_outer:
    mov #$08, DOT_IDX
    ld @R1
    st DOT_TRITS
.uv_inner:
    ld DOT_TRITS
    rorc                        ; CY = lsb[j] in forward order j=0..7!
    st DOT_TRITS
    ld @R0
    st DOT_VAL
    and #$7F                    ; |v|>>1 (0..64), preserves PSW.CY!
    rolc                        ; |v| (0..128)
    bn DOT_VAL, 7, .uv_pos
    xor #$FF
    inc ACC                     ; two's complement (even 128 -> -128!)
.uv_pos:
    st @R0
    inc B1_R0
    dbnz DOT_IDX, .uv_inner
    inc B1_R1
    dbnz DOT_K4, .uv_outer
    clr1 PSW, 1                 ; === EXIT BANK 1 ===
    ret

; =============================================================================
; HOT INNER LOOP (V4 INT4, BANK 1): dot_int4_row_v4 (PRE-PACKED SIGN-MAG!)
; Input @R0 already holds (x_sign<<7) | (|x|>>1) via pack_vec_sm_b1!
; Uses DOT_TRITS bit3 directly for low-nibble sign, dbnz DOT_K4 short loop (122B!)
; =============================================================================
dot_int4_row_v4:
    ld VEC_BASE
    st B
    ld VEC_K4
    st C
    set1 PSW, 1                 ; === ENTER BANK 1 ===
    ld B
    st B1_R0
    ld C
    st DOT_K4
    mov #$00, DOT_ACC_L
    mov #$00, DOT_ACC_H
    mov #$00, DOT_IDX

.i4v4_loop:
    ld DOT_IDX
    ldc                         ; ACC = packed INT4 byte [hi_nib : lo_nib]
    st DOT_TRITS

    ; --- Low nibble (k+0): bit 3 of DOT_TRITS = lo_sign (hi nib bits 7..4 intact!) ---
    and #$07
    bz .v4lo_skip
    st B
    ld @R0
    bn ACC, 7, .v4lo_xpos
    not1 DOT_TRITS, 3
    and #$7F
.v4lo_xpos:
    st C
    xor ACC                     ; 1-cycle zero ACC
    mul                         ; {B=0, ACC=hi(0..1), C=lo} = ax * wmag
    bp DOT_TRITS, 3, .v4lo_sub
    xch C                       ; ACC = lo, C = hi (eliminates st B on + path!)
    add DOT_ACC_L
    st DOT_ACC_L
    ld DOT_ACC_H
    addc C
    st DOT_ACC_H
    br .v4lo_skip
.v4lo_sub:
    st B
    ld DOT_ACC_L
    sub C
    st DOT_ACC_L
    ld DOT_ACC_H
    subc B
    st DOT_ACC_H
.v4lo_skip:
    inc B1_R0

    ; --- High nibble (k+1): uses DOT_TRITS bit 7 directly (zero st DOT_TRITS!) ---
    ld DOT_TRITS
    ror
    ror
    ror
    ror
    and #$07
    bz .v4hi_skip
    st B
    ld @R0
    bn ACC, 7, .v4hi_xpos
    not1 DOT_TRITS, 7
    and #$7F
.v4hi_xpos:
    st C
    xor ACC
    mul
    bp DOT_TRITS, 7, .v4hi_sub
    xch C
    add DOT_ACC_L
    st DOT_ACC_L
    ld DOT_ACC_H
    addc C
    st DOT_ACC_H
    br .v4hi_skip
.v4hi_sub:
    st B
    ld DOT_ACC_L
    sub C
    st DOT_ACC_L
    ld DOT_ACC_H
    subc B
    st DOT_ACC_H
.v4hi_skip:
    inc B1_R0

    inc DOT_IDX
    dbnz DOT_K4, .i4v4_loop

    ld DOT_ACC_H
    st B
    ld DOT_ACC_L
    st C
    clr1 PSW, 1                 ; === EXIT BANK 1 ===
    ret

; =============================================================================
; LOSSLESS SIGN-MAG PACK/UNPACK IN BANK 0 (Layer 2 h[2], LSBs in B1 SM_LSB0..7)
; =============================================================================
pack_vec_sm_b0:
    ld VEC_BASE
    st B0_R0
    ld VEC_K4
    ror
    ror
    and #$0F
    st B0_DOT_K4
    set1 PSW, 1
    mov #SM_LSB0, B1_R1
    clr1 PSW, 1
.p0_outer:
    mov #$08, B0_DOT_IDX
    mov #$00, B0_DOT_TRIT
.p0_inner:
    mov #$00, B0_DOT_VAL
    ld @R0
    bn ACC, 7, .p0_pos
    xor #$FF
    inc ACC
    mov #$80, B0_DOT_VAL
.p0_pos:
    clr1 PSW, 7
    rorc
    or B0_DOT_VAL
    st @R0
    ld B0_DOT_TRIT
    rorc
    st B0_DOT_TRIT
    inc B0_R0
    dbnz B0_DOT_IDX, .p0_inner
    ld B0_DOT_TRIT
    st C
    set1 PSW, 1
    ld C
    st @R1
    inc B1_R1
    clr1 PSW, 1
    dbnz B0_DOT_K4, .p0_outer
    ret

unpack_vec_sm_b0:
    ld VEC_BASE
    st B0_R0
    ld VEC_K4
    ror
    ror
    and #$0F
    st B0_DOT_K4
    set1 PSW, 1
    mov #SM_LSB0, B1_R1
    clr1 PSW, 1
.u0_outer:
    mov #$08, B0_DOT_IDX
    set1 PSW, 1
    ld @R1
    st C
    inc B1_R1
    clr1 PSW, 1
    ld C
    st B0_DOT_TRIT
.u0_inner:
    ld B0_DOT_TRIT
    rorc
    st B0_DOT_TRIT
    ld @R0
    st B0_DOT_VAL
    and #$7F
    rolc
    bn B0_DOT_VAL, 7, .u0_pos
    xor #$FF
    inc ACC
.u0_pos:
    st @R0
    inc B0_R0
    dbnz B0_DOT_IDX, .u0_inner
    dbnz B0_DOT_K4, .u0_outer
    ret

; =============================================================================
; HOT INNER LOOP (V4 INT4, BANK 0): dot_int4_row_b0_v4 (PRE-PACKED, 122B!)
; =============================================================================
dot_int4_row_b0_v4:
    ld VEC_BASE
    st B0_R0
    ld VEC_K4
    st B0_DOT_K4
    mov #$00, B0_DOT_ACCL
    mov #$00, B0_DOT_ACCH
    mov #$00, B0_DOT_IDX

.i4b0_loop:
    ld B0_DOT_IDX
    ldc
    st B0_DOT_TRIT

    ; --- Low nibble (k+0) ---
    and #$07
    bz .b0lo_skip
    st B
    ld @R0
    bn ACC, 7, .b0lo_xpos
    not1 B0_DOT_TRIT, 3
    and #$7F
.b0lo_xpos:
    st C
    xor ACC
    mul
    bp B0_DOT_TRIT, 3, .b0lo_sub
    xch C
    add B0_DOT_ACCL
    st B0_DOT_ACCL
    ld B0_DOT_ACCH
    addc C
    st B0_DOT_ACCH
    br .b0lo_skip
.b0lo_sub:
    st B
    ld B0_DOT_ACCL
    sub C
    st B0_DOT_ACCL
    ld B0_DOT_ACCH
    subc B
    st B0_DOT_ACCH
.b0lo_skip:
    inc B0_R0

    ; --- High nibble (k+1) ---
    ld B0_DOT_TRIT
    ror
    ror
    ror
    ror
    and #$07
    bz .b0hi_skip
    st B
    ld @R0
    bn ACC, 7, .b0hi_xpos
    not1 B0_DOT_TRIT, 7
    and #$7F
.b0hi_xpos:
    st C
    xor ACC
    mul
    bp B0_DOT_TRIT, 7, .b0hi_sub
    xch C
    add B0_DOT_ACCL
    st B0_DOT_ACCL
    ld B0_DOT_ACCH
    addc C
    st B0_DOT_ACCH
    br .b0hi_skip
.b0hi_sub:
    st B
    ld B0_DOT_ACCL
    sub C
    st B0_DOT_ACCL
    ld B0_DOT_ACCH
    subc B
    st B0_DOT_ACCH
.b0hi_skip:
    inc B0_R0

    inc B0_DOT_IDX
    dbnz B0_DOT_K4, .i4b0_loop
    ld B0_DOT_ACCH
    st B
    ld B0_DOT_ACCL
    st C
    ret

; =============================================================================
; SCALE, ADD BIAS & CLAMP 16-BIT SIGNED ACCUMULATOR TO INT8 [-127, 127]
; =============================================================================
scale_and_bias_dot:
    mov #$00, DOT_SIGN
    bn B, 7, .acc_nonneg
    mov #$01, DOT_SIGN
    mov #$00, ACC
    sub C
    st C
    mov #$00, ACC
    subc B
    st B

.acc_nonneg:
    ld B
    st TMP16_H
    ld MAT_SC
    st B
    ld TMP16_H
    mul
    st C

    ld MAT_SH
    bz .shift_skip
    st TMP16_L
    ld C
.shift_loop:
    clr1 PSW, 7
    xch B
    rorc
    xch B
    rorc
    dbnz TMP16_L, .shift_loop
    st C
.shift_skip:
    ld DOT_SIGN
    bz .apply_bias
    mov #$00, ACC
    sub C
    st C
    mov #$00, ACC
    subc B
    st B

.apply_bias:
    ld C
    add DOT_BIAS
    st C
    ld B
    addc #$00
    bn DOT_BIAS, 7, .bias_pos
    dec ACC
.bias_pos:
    st B

clamp_i16_to_i7:
    bp B, 7, .clamp_neg
    ld B
    bnz .ret_p127
    ld C
    bp ACC, 7, .ret_p127
    br .clamp_done
.ret_p127:
    mov #$7F, ACC
    br .clamp_done

.clamp_neg:
    ld B
    bne #$FF, .ret_n127
    ld C
    be #$81, .clamp_done
    bp PSW, 7, .ret_n127
    br .clamp_done
.ret_n127:
    mov #$81, ACC

.clamp_done:
    st DOT_RES
    ret

; =============================================================================
; 16-BIT SAFE MATRIX METADATA PARSER (Supports scalar OR per-row layer scale!)
; =============================================================================
parse_matrix_meta:
    ld ROW_MAX
    st C
    ld VEC_K4
    st B
    mov #$00, ACC
    mul
    st TMP16_H
    ld C
    add CUR_PTR_L
    st AUX_PTR_L
    ld TMP16_H
    addc CUR_PTR_H
    st AUX_PTR_H

    ld AUX_PTR_L
    add ROW_MAX
    st TRL
    ld AUX_PTR_H
    addc #$00
    st TRH

    mov #$00, ACC
    ldc
    st MAT_SC
    mov #$01, ACC
    ldc
    sub #$08
    st MAT_SH

    ld TRL
    add #$02
    st TMP16_L
    ld TRH
    addc #$00
    st TMP16_H
    ret

; =============================================================================
; SHARED DUAL-MATRIX PARSER (MinGRU W_z + W_h with Scale-Folded Pre-Norm!)
; =============================================================================
parse_dual_prenorm_mats:
    callf parse_matrix_meta
    ld AUX_PTR_L
    st BZ_PTR_L
    ld AUX_PTR_H
    st BZ_PTR_H
    bn CFG_FLAGS, 6, .pd_s1
    callf fold_prenorm_scale
.pd_s1:
    ld MAT_SC
    st SC_Z
    ld MAT_SH
    st SH_Z

    push CUR_PTR_L
    push CUR_PTR_H
    ld TMP16_L
    st CUR_PTR_L
    st WH_PTR_L
    ld TMP16_H
    st CUR_PTR_H
    st WH_PTR_H
    callf parse_matrix_meta
    ld AUX_PTR_L
    st BH_PTR_L
    ld AUX_PTR_H
    st BH_PTR_H
    bn CFG_FLAGS, 6, .pd_s2
    callf fold_prenorm_scale
.pd_s2:
    ld MAT_SC
    st SC_H
    ld MAT_SH
    st SH_H
    pop CUR_PTR_H
    pop CUR_PTR_L
    ret

; Finish a layer row: TR = bias base, MAT_SC/MAT_SH = folded scale/sh, {B,C} = dot acc
finish_prenorm_row:
    ld ROW_IDX
    ldc
    st DOT_BIAS
    jmpf scale_and_bias_dot

; Advance CUR_PTR and WH_PTR by VEC_K4
advance_dual_ptrs:
    ld VEC_K4
    callf add_cur_ptr_a
    ld WH_PTR_L
    add VEC_K4
    st WH_PTR_L
    ld WH_PTR_H
    addc #$00
    st WH_PTR_H
    ret

; =============================================================================
; FUSED MINGRU GATE (ALL-INT4, Pre-Norm, Diag State Feedback!)
; =============================================================================
run_mingru_gate:
    bn CFG_FLAGS, 6, .mg_no_pn
    callf compute_l1_prenorm
.mg_no_pn:
    ld B1_X
    st VEC_BASE
    ld CFG_D2
    st VEC_K4
    ld CFG_D
    st ROW_MAX

    callf parse_dual_prenorm_mats
    ; If diag_fb (flags2 b2), u_z[D] + u_h[D] follow W_h right at TMP16!
    bn CFG_FLAGS2, 2, .mg_no_diag_skip
    ld CFG_D
    add CFG_D
    add TMP16_L
    st TMP16_L
    ld TMP16_H
    addc #$00
    st TMP16_H
.mg_no_diag_skip:
    callf pack_vec_sm_b1
    push TMP16_L
    push TMP16_H
    mov #$00, ROW_IDX

.mg_row_loop:
    ; --- Row of W_z ---
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    callf dot_int4_row_v4
    ld BZ_PTR_L
    st TRL
    ld BZ_PTR_H
    st TRH
    ld SC_Z
    st MAT_SC
    ld SH_Z
    st MAT_SH
    callf finish_prenorm_row
    st PRE_Z

    ; --- Row of W_h ---
    ld WH_PTR_L
    st TRL
    ld WH_PTR_H
    st TRH
    callf dot_int4_row_v4
    ld BH_PTR_L
    st TRL
    ld BH_PTR_H
    st TRH
    ld SC_H
    st MAT_SC
    ld SH_H
    st MAT_SH
    callf finish_prenorm_row
    st PRE_H

    callf read_cur_h
    st GATE_H

    ; --- Optional Diagonal State Feedback: pre_z += u_z*h, pre_h += u_h*h ---
    bn CFG_FLAGS2, 2, .mg_after_diag
    ld CFG_D
    add #$02
    add BH_PTR_L
    st AUX_PTR_L
    ld BH_PTR_H
    addc #$00
    st AUX_PTR_H

    ld ROW_IDX
    callf .mg_diag_mul
    ld PRE_Z
    st B
    ld GATE_Z
    callf add_clamp_i7
    st PRE_Z

    ld ROW_IDX
    add CFG_D
    callf .mg_diag_mul
    ld PRE_H
    st B
    ld GATE_Z
    callf add_clamp_i7
    st PRE_H
.mg_after_diag:

    ld PTR_SIG_L
    st TRL
    ld PTR_SIG_H
    st TRH
    ld PRE_Z
    xor #$80
    ldc
    st GATE_Z

    ld PTR_TANH_L
    st TRL
    ld PTR_TANH_H
    st TRH
    ld PRE_H
    xor #$80
    ldc
    st GATE_HT

    mov #$FF, ACC
    sub GATE_Z
    st B
    ld GATE_H
    xor #$80
    st C
    mov #$00, ACC
    mul
    st MUL_HI1
    ld C
    st MUL_LO1

    ld GATE_Z
    st B
    ld GATE_HT
    xor #$80
    st C
    mov #$00, ACC
    mul
    st MUL_HI2
    ld C
    add MUL_LO1
    st MUL_LO2
    ld MUL_HI2
    addc MUL_HI1
    st MUL_HI2

    ld MUL_LO2
    add #$80
    ld MUL_HI2
    addc #$00
    xor #$80

    callf write_cur_h
    callf advance_dual_ptrs

    inc ROW_IDX
    ld ROW_IDX
    be CFG_D, .mg_done
    jmpf .mg_row_loop

.mg_done:
    callf unpack_vec_sm_b1
    pop CUR_PTR_H
    pop CUR_PTR_L
    ret

.mg_diag_mul:
    st TMP16_L
    ld AUX_PTR_L
    st TRL
    ld AUX_PTR_H
    st TRH
    ld TMP16_L
    ldc
    st B
    ld GATE_H
    st C
    callf mul_i8_q7
    st GATE_Z
    ret

; =============================================================================
; RESIDUAL MATVEC INTO x (ALL-INT4: VEC_BANK 0=Bank 0 h[2], 1=Bank 1 h/tmp)
; =============================================================================
run_matvec_add_x:
    callf parse_matrix_meta
    ld VEC_BANK
    bz .rx_pk_b0
    callf pack_vec_sm_b1
    br .rx_pk_ok
.rx_pk_b0:
    callf pack_vec_sm_b0
.rx_pk_ok:
    push TMP16_L
    push TMP16_H
    mov #$00, ROW_IDX

.rx_loop:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    ld VEC_BANK
    bz .rx_dot_b0
    callf dot_int4_row_v4
    br .rx_dot_ok
.rx_dot_b0:
    callf dot_int4_row_b0_v4
.rx_dot_ok:

    ld AUX_PTR_L
    st TRL
    ld AUX_PTR_H
    st TRH
    callf finish_prenorm_row

    ld B1_X
    add ROW_IDX
    st B
    callf read_b1_byte
    st B
    ld DOT_RES
    callf add_clamp_i7
    ld B1_X
    add ROW_IDX
    st B
    ld DOT_RES
    callf write_b1_byte

    ld VEC_K4
    callf add_cur_ptr_a

    inc ROW_IDX
    ld ROW_IDX
    be ROW_MAX, .rx_done
    jmpf .rx_loop

.rx_done:
    ld VEC_BANK
    bz .rx_unpk_b0
    callf unpack_vec_sm_b1
    br .rx_ret
.rx_unpk_b0:
    callf unpack_vec_sm_b0
.rx_ret:
    pop CUR_PTR_H
    pop CUR_PTR_L
    ret

; =============================================================================
; FFN UP PROJECTION (ALL-INT4, Scale-Folded Pre-Norm + ACT_LUT / ReLU)
; =============================================================================
apply_ffn_act:
    ; Input: ACC = pre_act (i8), Output: ACC = ACT_LUT[pre^$80] or max(0, pre)
    bp CFG_FLAGS, 7, .afa_lut
    bn ACC, 7, .afa_done
    mov #$00, ACC
.afa_done:
    ret
.afa_lut:
    xor #$80
    st TMP16_L
    ld PTR_SIG_L
    st TRL
    ld PTR_EXP_H
    inc ACC                     ; +1 if no prenorm
    bn CFG_FLAGS, 6, .afa_h_ok
    inc ACC                     ; +2 if prenorm present!
.afa_h_ok:
    st TRH
    ld TMP16_L
    ldc
    ret

run_ffn_up:
    bn CFG_FLAGS, 6, .ff_no_pn
    callf compute_l1_prenorm
.ff_no_pn:
    ld B1_X
    st VEC_BASE
    ld CFG_D2
    st VEC_K4
    ld CFG_DFF
    st ROW_MAX
    callf pack_vec_sm_b1

    callf parse_matrix_meta
    bn CFG_FLAGS, 6, .ff_sc_ok
    callf fold_prenorm_scale
.ff_sc_ok:
    push TMP16_L
    push TMP16_H
    mov #$00, ROW_IDX

.up_loop:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    callf dot_int4_row_v4
    ld AUX_PTR_L
    st TRL
    ld AUX_PTR_H
    st TRH
    callf finish_prenorm_row
    callf apply_ffn_act
    st DOT_RES
    ld B1_TMP
    add ROW_IDX
    st B
    ld DOT_RES
    callf write_b1_byte

    ld VEC_K4
    callf add_cur_ptr_a

    inc ROW_IDX
    ld ROW_IDX
    be ROW_MAX, .up_done
    jmpf .up_loop

.up_done:
    callf unpack_vec_sm_b1
    pop CUR_PTR_H
    pop CUR_PTR_L
    ret

; =============================================================================
; STREAMING LM HEAD (V <= 512, v3/v4, Pre-Norm, Per-Row Scale) -> TOP-12 -> LFSR
; =============================================================================
run_lm_head_and_sample:
    ld PTR_LM_L
    st CUR_PTR_L
    ld PTR_LM_H
    st CUR_PTR_H
    ld B1_X
    st VEC_BASE

    bn CFG_FLAGS, 6, .lm_no_pn
    callf compute_l1_prenorm
.lm_no_pn:

    ld CFG_D2
    st VEC_K4

    ; 16-bit W_lm size = V * VEC_K4
    ld CFG_V_L
    st C
    ld VEC_K4
    st B
    ld CFG_V_H
    mul
    st TMP16_H
    ld C
    add CUR_PTR_L
    st AUX_PTR_L                ; AUX_PTR = b_lm[0..V-1]
    ld TMP16_H
    addc CUR_PTR_H
    st AUX_PTR_H

    ; scale_ptr = AUX_PTR + V
    ld AUX_PTR_L
    add CFG_V_L
    st BZ_PTR_L
    st TRL
    ld AUX_PTR_H
    addc CFG_V_H
    st BZ_PTR_H
    st TRH

    bp CFG_FLAGS2, 5, .lm_pr_meta
    mov #$00, ACC
    ldc
    st MAT_SC
    mov #$01, ACC
    ldc
    sub #$08
    st MAT_SH
    bn CFG_FLAGS, 6, .lm_meta_ok
    callf fold_prenorm_scale
    br .lm_meta_ok

.lm_pr_meta:
    ; Per-row scale_lm[0..V-1] at BZ_PTR, shift_u8 at BZ_PTR + V
    ld BZ_PTR_L
    add CFG_V_L
    st TRL
    ld BZ_PTR_H
    addc CFG_V_H
    st TRH
    mov #$00, ACC
    ldc
    sub #$08
    st SH_Z

.lm_meta_ok:
    callf pack_vec_sm_b1
    ; Initialize TOP_TOK[0..K-1] = 0 (u16), TOP_LOG[0..K-1] = -128 ($80)
    mov #$00, K_IDX
.init_tk:
    ld K_IDX
    add #TOP_TOK0
    st B0_R0
    mov #$00, @R0
    ld K_IDX
    add #TOP_TOK_H0
    st B0_R0
    mov #$00, @R0
    ld K_IDX
    add #TOP_LOG0
    st B0_R0
    mov #$80, @R0
    inc K_IDX
    ld K_IDX
    bne CFG_TOPK, .init_tk

    mov #$00, ROW_IDX
    mov #$00, ROW_IDX_H

.lm_loop:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    callf dot_int4_row_v4

    ; Per-row lm_head scale + Pre-Norm fold if flags2 b5
    bn CFG_FLAGS2, 5, .lm_sc_ready
    push B
    push C
    ld BZ_PTR_L
    st TRL
    ld BZ_PTR_H
    add ROW_IDX_H
    st TRH
    ld ROW_IDX
    ldc
    st MAT_SC
    ld SH_Z
    st MAT_SH
    bn CFG_FLAGS, 6, .lm_pr_pop
    callf fold_prenorm_scale
.lm_pr_pop:
    pop C
    pop B
.lm_sc_ready:

    ; Load b_lm[v] at AUX_PTR + {ROW_IDX_H, ROW_IDX}
    ld AUX_PTR_L
    st TRL
    ld AUX_PTR_H
    add ROW_IDX_H
    st TRH
    ld ROW_IDX
    ldc
    st DOT_BIAS
    callf scale_and_bias_dot

    st CAND_LOG
    ld ROW_IDX
    st CAND_TOK
    ld ROW_IDX_H
    st CAND_TOK_H
    callf filter_and_insert_topk

    ld VEC_K4
    callf add_cur_ptr_a

    inc ROW_IDX
    ld ROW_IDX
    bnz .lm_chk_end
    inc ROW_IDX_H
.lm_chk_end:
    ld ROW_IDX
    bne CFG_V_L, .lm_next
    ld ROW_IDX_H
    be CFG_V_H, .lm_done
.lm_next:
    jmpf .lm_loop

.lm_done:
    callf unpack_vec_sm_b1
    ld TEMP_MUL
    bnz .do_sample
    ld TOP_TOK0
    st CUR_TOK
    ld TOP_TOK_H0
    st CUR_TOK_H
    ret

.do_sample:
    clr1 PSW, 7
    ld RNG_H
    rorc
    st RNG_H
    ld RNG_L
    rorc
    st RNG_L
    bn PSW, 7, .lfsr_ok
    ld RNG_H
    xor #$B4
    st RNG_H
.lfsr_ok:

    ; Pass 1: accumulate TOP_SUM (zero TOP_W RAM!)
    ld PTR_EXP_L
    st TRL
    ld PTR_EXP_H
    st TRH
    mov #$00, TOP_SUM
    mov #$00, K_IDX
.sum_loop:
    callf calc_exp_weight_k
    add TOP_SUM
    st TOP_SUM
    inc K_IDX
    ld K_IDX
    bne CFG_TOPK, .sum_loop

    ; thresh = ((RNG_L) * TOP_SUM) >> 8
    ld RNG_L
    st C
    ld TOP_SUM
    st B
    mov #$00, ACC
    mul
    st TOP_THRESH

    ; Pass 2: pick first k in 0..K-1 with cum > TOP_THRESH
    ld PTR_EXP_L
    st TRL
    ld PTR_EXP_H
    st TRH
    mov #$00, TMP16_H
    mov #$00, K_IDX
.pick_loop:
    callf calc_exp_weight_k
    add TMP16_H
    st TMP16_H

    ld TOP_THRESH
    bne TMP16_H, .chk_lt
    br .pick_next
.chk_lt:
    bp PSW, 7, .picked
.pick_next:
    inc K_IDX
    ld K_IDX
    bne K_MAXM1, .pick_loop

.picked:
    ld K_IDX
    add #TOP_TOK0
    st B0_R0
    ld @R0
    st CUR_TOK
    ld K_IDX
    add #TOP_TOK_H0
    st B0_R0
    ld @R0
    st CUR_TOK_H
    ret

calc_exp_weight_k:
    ld K_IDX
    add #TOP_LOG0
    st B0_R0
    ld @R0
    be #$80, .cew_zero          ; unfilled Top-K sentinel (-128) -> weight = 0!
    ld TOP_LOG0
    sub @R0
    st TMP16_L

    ld TEMP_MUL
    be #$01, .cew_ok
    be #$03, .cew_x15
    clr1 PSW, 7
    ld TMP16_L
    rolc
    bn PSW, 7, .cew_x2
    mov #$FF, ACC
.cew_x2:
    st TMP16_L
    ld TEMP_MUL
    be #$02, .cew_ok
    clr1 PSW, 7
    ld TMP16_L
    rolc
    bn PSW, 7, .cew_x4
    mov #$FF, ACC
.cew_x4:
    st TMP16_L
    br .cew_ok
.cew_x15:                       ; T=0.67 (1.5x): min(255, diff + (diff >> 1))
    clr1 PSW, 7
    ld TMP16_L
    rorc
    add TMP16_L
    bn PSW, 7, .cew_15ok
    mov #$FF, ACC
.cew_15ok:
    st TMP16_L
.cew_ok:
    ld TMP16_L
    ldc
    ret
.cew_zero:
    mov #$00, ACC
    ret

; =============================================================================
; V4 DECODE FILTER (4x12 FORMAT GUARD + 4-TOK BPE REP PENALTY) + TOP-K INSERT
; Runs ONLY when raw CAND_LOG > TOP_LOG[K-1] (~20/448 toks -> <0.04% overhead!)
; =============================================================================
filter_and_insert_topk:
    ld CAND_LOG
    xor #$80
    st TMP16_L

    ld K_MAXM1
    add #TOP_LOG0
    st B0_R0
    ld @R0
    xor #$80
    bne TMP16_L, .fit_chk
    ret
.fit_chk:
    bp PSW, 7, .fit_pass0
    ret
.fit_pass0:
    ld CFG_DECODE
    bnz .fit_decode
    jmpf insert_topk_direct

.fit_decode:
    bn CFG_DECODE, 0, .dc_rep_pen

    ; --- Rule B (CFG_DECODE b0): 4x12 Word-Wrap & Special-Token Format Guard ---
    ld CAND_TOK_H
    bnz .dc_check_vocab         ; v >= 256 -> normal vocab token
    ld CAND_TOK
    be #$01, .dc_rep_pen        ; v == 1 (<EOS>): ALWAYS allowed!
    bz .dc_reject               ; v == 0 (<ANY>): disallowed
    be #$02, .dc_chk_nl         ; v == 2 ('\n'): allowed iff CUR_COL > 0 && CUR_ROW < 4
    be #$03, .dc_chk_sp         ; v == 3 (' '): allowed iff 0 < CUR_COL < 12
    sub #$08
    bp PSW, 7, .dc_reject       ; v in 4..7 (<SUB>): disallowed
    br .dc_check_vocab

.dc_chk_nl:
    ld CUR_COL
    bz .dc_reject
    ld CUR_ROW
    be #$04, .dc_reject
    br .dc_rep_pen

.dc_chk_sp:
    ld CUR_COL
    bz .dc_reject
    be #12, .dc_reject
    br .dc_rep_pen

.dc_reject:
    ret

.dc_check_vocab:
    ld CAND_TOK
    st C
    ld CFG_TOK_B
    st B
    ld CAND_TOK_H
    mul                         ; {ACC, C} = v * CFG_TOK_B <= 511*8 = 4088
    st TMP16_H
    ld C
    add PTR_VOC_L
    st TRL
    ld TMP16_H
    addc PTR_VOC_H
    st TRH

    mov #$00, ACC
    ldc
    bz .dc_reject               ; empty vocab entry -> disallow
    bne #$20, .dc_len_start
    ld CUR_COL
    bz .dc_reject               ; disallow leading space at col 0 (e.g. ' A', ' TO')
.dc_len_start:
    mov #$01, PRE_Z
.dc_len_loop:
    ld PRE_Z
    be CFG_TOK_B, .dc_len_done
    ldc
    bz .dc_len_done
    inc PRE_Z
    br .dc_len_loop
.dc_len_done:
    ; Allowed iff CUR_COL + PRE_Z <= 12  <=>  (CUR_COL + PRE_Z) < 13
    ld CUR_COL
    add PRE_Z
    be #13, .dc_reject
    bn PSW, 7, .dc_reject

.dc_rep_pen:
    ; --- Rule A (CFG_DECODE b1): 4-Token BPE Repetition Penalty (v >= 52) ---
    bn CFG_DECODE, 1, .dc_do_ins
    ld CAND_TOK_H
    bnz .dc_rp_scan             ; v >= 256 >= 52
    ld CAND_TOK
    be #52, .dc_rp_scan         ; v == 52
    bp PSW, 7, .dc_do_ins       ; v < 52 -> skip!

.dc_rp_scan:
    ld HIST_LEN
    bz .dc_do_ins
    st PRE_Z                    ; counter j = 0 .. HIST_LEN-1
    mov #HIST_L0, B0_R0
    ld HIST_HI
    st PRE_H
.dc_rp_loop:
    ld @R0
    bne CAND_TOK, .dc_rp_next
    ld PRE_H
    and #$01
    be CAND_TOK_H, .dc_rp_hit
.dc_rp_next:
    inc B0_R0
    ld PRE_H
    ror
    st PRE_H
    dbnz PRE_Z, .dc_rp_loop
    br .dc_do_ins

.dc_rp_hit:
    ld CFG_DECODE
    and #$FC
    bnz .dc_rp_pen_ok
    mov #24, ACC                ; default rep_pen = 24 (1.5 nats in Q4.4)
.dc_rp_pen_ok:
    st TMP16_L
    mov #$00, B
    bn CAND_LOG, 7, .dc_rp_pos
    mov #$FF, B
.dc_rp_pos:
    ld CAND_LOG
    sub TMP16_L
    st C
    ld B
    subc #$00
    st B
    callf clamp_i16_to_i7
    st CAND_LOG
    jmpf insert_topk            ; re-check penalized CAND_LOG > TOP_LOG[K-1]!

.dc_do_ins:
    jmpf insert_topk_direct

; =============================================================================
; GENERALIZED LOOPED TOP-K INSERTION (u16 token IDs, K = 4..12, Lower tok wins ties)
; =============================================================================
insert_topk:
    ld CAND_LOG
    xor #$80
    st TMP16_L

    ld K_MAXM1
    add #TOP_LOG0
    st B0_R0
    ld @R0
    xor #$80
    bne TMP16_L, .itk_chk_last
    ret
.itk_chk_last:
    bp PSW, 7, insert_topk_direct
    ret

insert_topk_direct:
    ld K_MAXM1
    st K_IDX

.itk_shift_loop:
    ld K_IDX
    bz .itk_store

    dec ACC
    add #TOP_LOG0
    st B0_R0
    ld @R0
    xor #$80
    bne TMP16_L, .itk_cmp_prev
    br .itk_store
.itk_cmp_prev:
    bn PSW, 7, .itk_store

    ; Shift LOG, TOK_L, TOK_H: (K_IDX - 1) -> K_IDX
    mov #TOP_LOG0, ACC
    callf .itk_shift_arr
    mov #TOP_TOK0, ACC
    callf .itk_shift_arr
    mov #TOP_TOK_H0, ACC
    callf .itk_shift_arr

    dec K_IDX
    br .itk_shift_loop

.itk_shift_arr:
    add K_IDX
    st B0_R1
    dec ACC
    st B0_R0
    ld @R0
    st @R1
    ret

.itk_store:
    ld K_IDX
    add #TOP_TOK0
    st B0_R0
    ld CAND_TOK
    st @R0
    ld K_IDX
    add #TOP_TOK_H0
    st B0_R0
    ld CAND_TOK_H
    st @R0
    ld K_IDX
    add #TOP_LOG0
    st B0_R0
    ld CAND_LOG
    st @R0
    ret

; =============================================================================
; TOKEN -> 4x6 LCD RENDERER (u16 CUR_TOK * CFG_TOK_B) + PIEZO TEXT CLICKS
; =============================================================================
render_token:
    ld CUR_TOK
    st C
    ld CFG_TOK_B
    st B
    ld CUR_TOK_H
    mul                         ; {ACC, C} = CUR_TOK * CFG_TOK_B (<= 511*8 = 4088)
    st TMP16_H
    ld C
    add PTR_VOC_L
    st CUR_PTR_L
    ld TMP16_H
    addc PTR_VOC_H
    st CUR_PTR_H

    mov #$00, ROW_IDX

.tok_char_loop:
    ld CHAR_COUNT
    be #192, .tok_done
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    bz .tok_done

    be #$0A, .do_newline

    ld CUR_COL
    bne #12, .col_ok
    mov #$00, CUR_COL
    ld CUR_ROW
    be #$04, .wrap_scroll
    inc CUR_ROW
    br .col_ok
.wrap_scroll:
    callf scroll_lcd_up_row
.col_ok:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    st TMP16_L
    callf draw_ascii_char

    ld TMP16_L
    be #$20, .no_space_blip
    and #$1F
    add #$C4
    st BUZZ_PITCH
    callf piezo_blip
.no_space_blip:
    inc CUR_COL
    inc CHAR_COUNT
    br .tok_next

.do_newline:
    inc CHAR_COUNT
    mov #$00, CUR_COL
    ld CUR_ROW
    be #$04, .nl_scroll
    inc CUR_ROW
    br .tok_next
.nl_scroll:
    callf scroll_lcd_up_row

.tok_next:
    inc ROW_IDX
    ld ROW_IDX
    bne CFG_TOK_B, .tok_char_loop

.tok_done:
    ret

; =============================================================================
; DRAW ONE 4x6 ASCII GLYPH AT (CUR_COL 0..11, CUR_ROW 0..4) INTO XRAM
; =============================================================================
draw_ascii_char:
    st GLYPH_IDX
    be #$61, .fold_lc
    bp PSW, 7, .chk_lo
.fold_lc:
    ld GLYPH_IDX
    sub #$20
    st GLYPH_IDX
.chk_lo:
    ld GLYPH_IDX
    sub #$20
    bn PSW, 7, .idx_ok
    mov #$00, ACC
.idx_ok:
    and #$3F
    st GLYPH_IDX

    ld CUR_COL
    and #$01
    st DRAW_ODD

    ld GLYPH_IDX
    st C
    mov #$03, B
    mov #$00, ACC
    mul
    st TMP16_H
    ld C
    add #<FONT_4X6
    st AUX_PTR_L
    ld TMP16_H
    addc #>FONT_4X6
    st AUX_PTR_H

    ld CUR_ROW
    bz .y_is_zero
    st C
    mov #$06, B
    mov #$00, ACC
    mul
    ld C
    add #$02
    br .y_set
.y_is_zero:
    mov #$00, ACC
.y_set:
    st GLYPH_TMP

    mov #$00, GLYPH_ROW

.row6_loop:
    ld AUX_PTR_L
    st TRL
    ld AUX_PTR_H
    st TRH
    ld GLYPH_ROW
    ror
    and #$03
    ldc
    bp GLYPH_ROW, 0, .use_lo_nib
    ror
    ror
    ror
    ror
.use_lo_nib:
    and #$0F
    xor HDR_INV
    st DRAW_NIB

    ld GLYPH_TMP
    be #32, .draw_done

    ld GLYPH_TMP
    callf y_to_xram
    st DRAW_XADDR
    ld B
    st XBNK
    ld CUR_COL
    ror
    and #$07
    add DRAW_XADDR
    st B0_R2
    ld DRAW_ODD
    bnz .write_odd_col

    ld DRAW_NIB
    rol
    rol
    rol
    rol
    and #$F0
    st TMP16_H
    ld @R2
    and #$0F
    or TMP16_H
    st @R2
    br .next_y

.write_odd_col:
    ld @R2
    and #$F0
    or DRAW_NIB
    st @R2

.next_y:
    inc GLYPH_TMP
    inc GLYPH_ROW
    ld GLYPH_ROW
    be #$06, .draw_done
    jmpf .row6_loop

.draw_done:
    mov #$00, XBNK
    ret

; =============================================================================
; CLEAR 48x32 LCD XRAM (Banks 0 & 1)
; =============================================================================
clear_lcd:
    mov #$00, XBNK
    callf .clear_one_bank
    mov #$01, XBNK
    callf .clear_one_bank
    mov #$00, XBNK
    ret

.clear_one_bank:
    mov #$80, B0_R2
.clr_xloop:
    mov #$00, @R2
    inc B0_R2
    ld B0_R2
    bne #$FC, .clr_xloop
    ret

; =============================================================================
; AUTO-SCROLL BODY ROWS 1..4 UP BY 1 TEXT ROW (6 SCANLINES: y=8..31) & CLEAR ROW 4
; =============================================================================
scroll_lcd_up_row:
    mov #8, GLYPH_TMP               ; dst_y = 8..25
.scr_y_loop:
    ld GLYPH_TMP
    callf y_to_xram
    st DRAW_XADDR                   ; dst_addr
    ld B
    st DRAW_XBNK                    ; dst_bnk

    ld GLYPH_TMP
    add #6                          ; src_y = dst_y + 6 (14..31)
    callf y_to_xram
    st DRAW_NIB                     ; src_addr
    ld B
    st DRAW_ODD                     ; src_bnk

    mov #$00, GLYPH_ROW             ; col_byte = 0..5
.scr_col_loop:
    ld DRAW_ODD
    st XBNK
    ld DRAW_NIB
    add GLYPH_ROW
    st B0_R2
    ld @R2
    st TMP16_L

    ld DRAW_XBNK
    st XBNK
    ld DRAW_XADDR
    add GLYPH_ROW
    st B0_R2
    ld TMP16_L
    st @R2

    inc GLYPH_ROW
    ld GLYPH_ROW
    bne #$06, .scr_col_loop

    inc GLYPH_TMP
    ld GLYPH_TMP
    bne #26, .scr_y_loop

    ; Clear Row 4 (y = 26..31 -> XRAM Bank 1 $D0..$FB)
    mov #$01, XBNK
    mov #$D0, B0_R2
.scr_clr_r4:
    mov #$00, @R2
    inc B0_R2
    ld B0_R2
    bne #$FC, .scr_clr_r4
    mov #$00, XBNK
    ret

y_to_xram:
    mov #$00, B
    bn ACC, 4, .ytx_top
    mov #$01, B
.ytx_top:
    and #$0F
    st TMP16_H
    and #$0E
    rol
    rol
    rol
    st TMP16_L
    bn TMP16_H, 0, .ytx_even
    ld TMP16_L
    add #$06
    st TMP16_L
.ytx_even:
    ld TMP16_L
    add #$80
    ret

; =============================================================================
; PIEZO BUZZER SHORT BLIP (Timer 1 PWM: T1LR = BUZZ_PITCH, 50% duty cycle)
; =============================================================================
piezo_blip:
    ld BUZZ_PITCH
    st T1LR
    ror
    and #$7F
    add #$80
    st T1LC
    mov #$40, T1CNT
    mov #75, TMP16_H
.blip_wait:
    nop
    dbnz TMP16_H, .blip_wait
    mov #$00, T1CNT
    ret

KERNEL_END:
