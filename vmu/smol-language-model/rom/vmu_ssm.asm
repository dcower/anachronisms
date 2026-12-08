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
CFG_VER     = $7F       ; VSSM format version (1, 2, or 3)

; $80..$9F (32B): Hardware CPU Stack (SP starts at $7F, grows upward; observed max ~12B!)
CFG_V_H     = $A0       ; Vocabulary size V high byte (0 for V<=255, 1..2 for V<=512)
CFG_NFFN    = $A1       ; Sequential FFN tiles per layer (1 for v1/v2, 2..3 for v3)
CFG_FLAGS   = $A2       ; Feature flags: b0=INT4_emb_lut, b1=INT4_lm_head
FFN_IDX     = $A3       ; Current FFN tile counter (0..CFG_NFFN-1)
CUR_TOK_H   = $A4       ; Current token ID high byte (for V > 255)
CAND_TOK_H  = $A5       ; Candidate token ID high byte during Top-K insert
ROW_IDX_H   = $A6       ; Row loop index high byte (for V > 255 LM head)
CFG_D2      = $A7       ; D / 2 (packed INT4 bytes per row = 32 for D=64)
TOP_TOK_H0  = $A8       ; $A8..$B3 (12B): Top-K candidate token IDs (HIGH byte)
; $B4..$BF (12B): Spare Bank 0 headroom (0 bytes touched)
B0_H2       = $C0       ; $C0..$FF (64B): Layer 2 persistent SSM hidden state h[2]!

; --- WRAM BANK 1 ($00..$FF = 256 bytes): Dedicated SSM Neural Engine ---
B1_R0       = $00       ; Bank 1 indirect pointer R0 (input vector walk)
B1_R1       = $01       ; Bank 1 indirect pointer R1 (read/write helper)
B1_R2       = $02       ; Bank 1 indirect pointer R2 (unused)
B1_R3       = $03       ; Bank 1 indirect pointer R3 (unused)
DOT_ACC_L   = $04       ; 16-bit signed dot accumulator (low)
DOT_ACC_H   = $05       ; 16-bit signed dot accumulator (high)
DOT_IDX     = $06       ; Byte index within packed weight row
DOT_K4      = $07       ; Packed weight byte count (K/4 ternary or K/2 INT4)
DOT_TRITS   = $08       ; Current packed byte (4 trits or 2 INT4 nibbles)
DOT_VAL     = $09       ; Current activation / INT4 nibble scratch
; $0A..$0F (6B): Reserved Bank 1 scratch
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
    mov #$00, DRAW_XBNK
    bn ACC, 4, .sp_top
    mov #$01, DRAW_XBNK
.sp_top:
    and #$0F
    st TMP16_H
    and #$0E
    rol
    rol
    rol
    st DRAW_XADDR
    bn TMP16_H, 0, .sp_even
    ld DRAW_XADDR
    add #$06
    st DRAW_XADDR
.sp_even:
    ld DRAW_XADDR
    add #$80
    st B0_R2
    ld DRAW_XBNK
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
    ror
    and #$3F
    st CFG_DFF4                 ; D_ff / 4

    ; Version-aware parsing for V, tok_bytes, n_ffn, flags:
    ; v1/v2: $08 = V (u8), $09 = tok_bytes (0->4), n_ffn=1, flags=0
    ; v3:    $08..$09 = V (u16 LE <= 512), $19 = tok_bytes, $1A = n_ffn, $1B = flags
    mov #$08, ACC
    ldc
    st CFG_V_L

    ld CFG_VER
    be #$03, .hdr_v3

    ; v1 / v2 path
    mov #$00, CFG_V_H
    mov #$09, ACC
    ldc
    bnz .v2_tb_ok
    mov #$04, ACC
.v2_tb_ok:
    st CFG_TOK_B
    mov #$01, CFG_NFFN
    mov #$00, CFG_FLAGS
    br .hdr_common

.hdr_v3:
    mov #$09, ACC
    ldc
    st CFG_V_H

    mov #$19, ACC               ; $19: tok_bytes (6 or 8)
    ldc
    bnz .v3_tb_ok
    mov #$06, ACC
.v3_tb_ok:
    st CFG_TOK_B

    mov #$1A, ACC               ; $1A: n_ffn (1..3)
    ldc
    bnz .v3_nffn_ok
    mov #$01, ACC
.v3_nffn_ok:
    st CFG_NFFN

    mov #$1B, ACC               ; $1B: flags (b0=INT4_emb_lut, b1=INT4_lm_head)
    ldc
    st CFG_FLAGS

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

    ; Load u16 LE offsets from header + WEIGHTS_BASE ($1800)
    mov #$0A, ACC
    ldc
    st PTR_VOC_L
    mov #$0B, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_VOC_H

    mov #$0C, ACC
    ldc
    st PTR_SIG_L
    st PTR_TANH_L
    st PTR_EXP_L
    mov #$0D, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_SIG_H
    inc ACC
    st PTR_TANH_H
    inc ACC
    st PTR_EXP_H

    mov #$0E, ACC
    ldc
    st PTR_EMB_L
    mov #$0F, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_EMB_H

    mov #$10, ACC
    ldc
    st PTR_LAY_L
    mov #$11, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_LAY_H

    mov #$12, ACC
    ldc
    st PTR_LM_L
    mov #$13, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_LM_H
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
; ONE BIT-EXACT VSSM v3 STEP: CUR_TOK -> L Layers (n_ffn tiles) -> LM Head
; =============================================================================
ssm_step:
    callf load_embedding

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

    ; 2a. Fused MinGRU Gate: W_z, W_h -> update h[l] in-place
    callf run_mingru_gate

    ; 2b. Residual Output Projection: x += W_o @ h[l]
    ld CUR_H_BASE
    st VEC_BASE
    mov #$01, VEC_BANK
    ld CUR_LAYER
    bne #$02, .wo_bank_ok
    mov #$00, VEC_BANK          ; Layer 2 h[2] lives in Bank 0 $C0..$FF!
.wo_bank_ok:
    ld CFG_D4
    st VEC_K4
    ld CFG_D
    st ROW_MAX
    callf run_matvec_add_x

    ; 2c-2d. n_ffn Sequential ReLU FFN Tiles (reuses 48B tmp -> ZERO extra WRAM!)
    mov #$00, FFN_IDX
.ffn_tile_loop:
    callf run_ffn_up
    ld B1_TMP
    st VEC_BASE
    mov #$01, VEC_BANK
    ld CFG_DFF4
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
; CLEAR ALL HIDDEN STATES: h[0], h[1] in Bank 1 + h[2] in Bank 0 ($C0..$FF)
; =============================================================================
clear_hidden_states:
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

; =============================================================================
; LOAD EMBEDDING emb[CUR_TOK_H:CUR_TOK] -> Bank 1 x[0..D-1]
; Supports BOTH v3 INT4+16B LUT (CFG_FLAGS bit 0 == 1) and v1/v2 INT8 (bit 0 == 0)
; =============================================================================
load_embedding:
    bp CFG_FLAGS, 0, .emb_int4

    ; --- v1/v2 INT8 Embedding path ---
    ld CUR_TOK
    st C
    ld CFG_D
    st B
    ld CUR_TOK_H
    mul
    st TMP16_H
    ld C
    add PTR_EMB_L
    st TRL
    ld TMP16_H
    addc PTR_EMB_H
    st TRH

    ld B1_X
    st B
    ld CFG_D
    st C
    set1 PSW, 1
    ld B
    st B1_R0
    mov #$00, DOT_IDX
    ld C
    st DOT_K4
.emb8_loop:
    ld DOT_IDX
    ldc
    st @R0
    inc B1_R0
    inc DOT_IDX
    ld DOT_IDX
    bne DOT_K4, .emb8_loop
    clr1 PSW, 1
    ret

.emb_int4:
    ; --- v3 INT4 Embedding + 16B EMB_LUT at PTR_EMB ---
    ; CUR_PTR = PTR_EMB + 16 + CUR_TOK * (D/2)
    ld CUR_TOK
    st C
    ld CFG_D2
    st B
    ld CUR_TOK_H
    mul                         ; {ACC, C} = tok * (D/2) <= 511*32 = 16352
    st TMP16_H
    ld C
    add #$10                    ; + 16 bytes for EMB_LUT[16]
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

    mov #$00, ROW_IDX           ; bi = 0 .. CFG_D2-1
    ld B1_X
    st TMP16_L                  ; dest Bank 1 address in x[0..D-1]

.emb4_loop:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    st TMP16_H                  ; packed byte [hi_nib : lo_nib]

    ; Unpack low nibble -> EMB_LUT[lo_nib] -> x[2*bi]
    ld PTR_EMB_L
    st TRL
    ld PTR_EMB_H
    st TRH
    ld TMP16_H
    and #$0F
    ldc
    st DOT_RES
    ld TMP16_L
    st B
    ld DOT_RES
    callf write_b1_byte
    inc TMP16_L

    ; Unpack high nibble -> EMB_LUT[hi_nib] -> x[2*bi + 1]
    ld PTR_EMB_L
    st TRL
    ld PTR_EMB_H
    st TRH
    ld TMP16_H
    ror
    ror
    ror
    ror
    and #$0F
    ldc
    st DOT_RES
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
; PRE-LM_HEAD ARITHMETIC RIGHT SHIFT: x[k] = x[k] >> 1 in Bank 1 ([-64..+63])
; Guarantees |acc| <= 64 * 7 * 64 = 28,672 <= 32,767 (100% 16-bit safe!)
; =============================================================================
halve_x_s7:
    ld B1_X
    st B
    ld CFG_D
    st C
    set1 PSW, 1
    ld B
    st B1_R0
    ld C
    st DOT_IDX
.hx_loop:
    ld @R0
    clr1 PSW, 7
    bn ACC, 7, .hx_pos
    set1 PSW, 7                 ; sign-extend negative int8!
.hx_pos:
    rorc
    st @R0
    inc B1_R0
    dbnz DOT_IDX, .hx_loop
    clr1 PSW, 1
    ret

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
; HOT INNER LOOP (INT4 LM_HEAD, BANK 1): dot_int4_row
; Sign-magnitude INT4 weights (lo=k+0, hi=k+1; bit3=sign, bits2:0=wmag 0..7)
; x_s7[0..D-1] already arithmetic right-shifted to [-64..+63] in Bank 1!
; Uses hardware 8x8->16 MUL; returns exact signed 16-bit acc in {B, C}.
; =============================================================================
dot_int4_row:
    ld VEC_BASE
    st B
    ld CFG_D2
    st C
    set1 PSW, 1                 ; === ENTER BANK 1 ===
    ld B
    st B1_R0
    ld C
    st DOT_K4
    mov #$00, DOT_ACC_L
    mov #$00, DOT_ACC_H
    mov #$00, DOT_IDX

.i4_byte_loop:
    ld DOT_IDX
    ldc                         ; ACC = packed INT4 byte [hi_nib : lo_nib]
    bnz .i4_nonzero
    inc B1_R0                   ; Fast-path: both nibbles are 0!
    inc B1_R0
    br .i4_next
.i4_nonzero:
    st DOT_TRITS

    ; Low nibble (k+0)
    and #$0F
    callf .i4_one_nib

    ; High nibble (k+1)
    ld DOT_TRITS
    ror
    ror
    ror
    ror
    and #$0F
    callf .i4_one_nib

.i4_next:
    inc DOT_IDX
    ld DOT_IDX
    bne DOT_K4, .i4_byte_loop

    ld DOT_ACC_H
    st B
    ld DOT_ACC_L
    st C
    clr1 PSW, 1                 ; === EXIT BANK 1 ===
    ret

; Process one sign-magnitude INT4 nibble in ACC against @R0 (x_s7[k])
.i4_one_nib:
    st DOT_VAL                  ; bit3 = w_sign, bits2:0 = wmag
    and #$07
    bz .i4_skip                 ; wmag == 0 -> skip!
    st B                        ; B = wmag (1..7)
    ld @R0                      ; ACC = x_s7[k] (-64..+63)
    bz .i4_skip                 ; x == 0 -> skip!
    bn ACC, 7, .i4_xpos
    xor #$FF
    inc ACC                     ; ACC = |x| (1..64)
    not1 DOT_VAL, 3             ; flip result sign bit!
.i4_xpos:
    st C                        ; C = |x|
    mov #$00, ACC
    mul                         ; {ACC=hi (0..1), C=lo} = |x| * wmag (<= 448)
    bp DOT_VAL, 3, .i4_sub
    st DOT_VAL                  ; prod_hi
    ld DOT_ACC_L
    add C
    st DOT_ACC_L
    ld DOT_ACC_H
    addc DOT_VAL
    st DOT_ACC_H
    br .i4_skip
.i4_sub:
    st DOT_VAL                  ; prod_hi
    ld DOT_ACC_L
    sub C
    st DOT_ACC_L
    ld DOT_ACC_H
    subc DOT_VAL
    st DOT_ACC_H
.i4_skip:
    inc B1_R0
    ret

; =============================================================================
; HOT INNER LOOP (TERNARY, BANK 1): dot_ternary_row (4x unrolled direct bit tests)
; =============================================================================
dot_ternary_row:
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

.byte_loop:
    ld DOT_IDX
    ldc
    bnz .do_trits
    ld B1_R0
    add #$04
    st B1_R0
    jmpf .byte_next
.do_trits:
    st DOT_TRITS

    ; Trit 0 (bits 1:0)
    bp DOT_TRITS, 0, .t0_b0
    bn DOT_TRITS, 1, .t0_end
    ld @R0
    st DOT_VAL
    ld DOT_ACC_L
    sub DOT_VAL
    st DOT_ACC_L
    ld DOT_ACC_H
    subc #$00
    bn DOT_VAL, 7, .t0_ss
    inc ACC
.t0_ss:
    st DOT_ACC_H
    br .t0_end
.t0_b0:
    bp DOT_TRITS, 1, .t0_end
    ld @R0
    st DOT_VAL
    add DOT_ACC_L
    st DOT_ACC_L
    ld DOT_ACC_H
    addc #$00
    bn DOT_VAL, 7, .t0_as
    dec ACC
.t0_as:
    st DOT_ACC_H
.t0_end:
    inc B1_R0

    ; Trit 1 (bits 3:2)
    bp DOT_TRITS, 2, .t1_b0
    bn DOT_TRITS, 3, .t1_end
    ld @R0
    st DOT_VAL
    ld DOT_ACC_L
    sub DOT_VAL
    st DOT_ACC_L
    ld DOT_ACC_H
    subc #$00
    bn DOT_VAL, 7, .t1_ss
    inc ACC
.t1_ss:
    st DOT_ACC_H
    br .t1_end
.t1_b0:
    bp DOT_TRITS, 3, .t1_end
    ld @R0
    st DOT_VAL
    add DOT_ACC_L
    st DOT_ACC_L
    ld DOT_ACC_H
    addc #$00
    bn DOT_VAL, 7, .t1_as
    dec ACC
.t1_as:
    st DOT_ACC_H
.t1_end:
    inc B1_R0

    ; Trit 2 (bits 5:4)
    bp DOT_TRITS, 4, .t2_b0
    bn DOT_TRITS, 5, .t2_end
    ld @R0
    st DOT_VAL
    ld DOT_ACC_L
    sub DOT_VAL
    st DOT_ACC_L
    ld DOT_ACC_H
    subc #$00
    bn DOT_VAL, 7, .t2_ss
    inc ACC
.t2_ss:
    st DOT_ACC_H
    br .t2_end
.t2_b0:
    bp DOT_TRITS, 5, .t2_end
    ld @R0
    st DOT_VAL
    add DOT_ACC_L
    st DOT_ACC_L
    ld DOT_ACC_H
    addc #$00
    bn DOT_VAL, 7, .t2_as
    dec ACC
.t2_as:
    st DOT_ACC_H
.t2_end:
    inc B1_R0

    ; Trit 3 (bits 7:6)
    bp DOT_TRITS, 6, .t3_b0
    bn DOT_TRITS, 7, .t3_end
    ld @R0
    st DOT_VAL
    ld DOT_ACC_L
    sub DOT_VAL
    st DOT_ACC_L
    ld DOT_ACC_H
    subc #$00
    bn DOT_VAL, 7, .t3_ss
    inc ACC
.t3_ss:
    st DOT_ACC_H
    br .t3_end
.t3_b0:
    bp DOT_TRITS, 7, .t3_end
    ld @R0
    st DOT_VAL
    add DOT_ACC_L
    st DOT_ACC_L
    ld DOT_ACC_H
    addc #$00
    bn DOT_VAL, 7, .t3_as
    dec ACC
.t3_as:
    st DOT_ACC_H
.t3_end:
    inc B1_R0

.byte_next:
    inc DOT_IDX
    ld DOT_IDX
    be DOT_K4, .dot_done
    jmpf .byte_loop

.dot_done:
    ld DOT_ACC_H
    st B
    ld DOT_ACC_L
    st C
    clr1 PSW, 1                 ; === EXIT BANK 1 ===
    ret

; =============================================================================
; HOT INNER LOOP (TERNARY, BANK 0): dot_ternary_row_b0 — Reads Layer 2 h[2]!
; =============================================================================
dot_ternary_row_b0:
    ld VEC_BASE
    st B0_R0
    ld VEC_K4
    st B0_DOT_K4
    mov #$00, B0_DOT_ACCL
    mov #$00, B0_DOT_ACCH
    mov #$00, B0_DOT_IDX

.b0_byte_loop:
    ld B0_DOT_IDX
    ldc
    bnz .b0_do_trits
    ld B0_R0
    add #$04
    st B0_R0
    jmpf .b0_byte_next
.b0_do_trits:
    st B0_DOT_TRIT

    ; Trit 0 (bits 1:0)
    bp B0_DOT_TRIT, 0, .b0_t0_b0
    bn B0_DOT_TRIT, 1, .b0_t0_end
    ld @R0
    st B0_DOT_VAL
    ld B0_DOT_ACCL
    sub B0_DOT_VAL
    st B0_DOT_ACCL
    ld B0_DOT_ACCH
    subc #$00
    bn B0_DOT_VAL, 7, .b0_t0_ss
    inc ACC
.b0_t0_ss:
    st B0_DOT_ACCH
    br .b0_t0_end
.b0_t0_b0:
    bp B0_DOT_TRIT, 1, .b0_t0_end
    ld @R0
    st B0_DOT_VAL
    add B0_DOT_ACCL
    st B0_DOT_ACCL
    ld B0_DOT_ACCH
    addc #$00
    bn B0_DOT_VAL, 7, .b0_t0_as
    dec ACC
.b0_t0_as:
    st B0_DOT_ACCH
.b0_t0_end:
    inc B0_R0

    ; Trit 1 (bits 3:2)
    bp B0_DOT_TRIT, 2, .b0_t1_b0
    bn B0_DOT_TRIT, 3, .b0_t1_end
    ld @R0
    st B0_DOT_VAL
    ld B0_DOT_ACCL
    sub B0_DOT_VAL
    st B0_DOT_ACCL
    ld B0_DOT_ACCH
    subc #$00
    bn B0_DOT_VAL, 7, .b0_t1_ss
    inc ACC
.b0_t1_ss:
    st B0_DOT_ACCH
    br .b0_t1_end
.b0_t1_b0:
    bp B0_DOT_TRIT, 3, .b0_t1_end
    ld @R0
    st B0_DOT_VAL
    add B0_DOT_ACCL
    st B0_DOT_ACCL
    ld B0_DOT_ACCH
    addc #$00
    bn B0_DOT_VAL, 7, .b0_t1_as
    dec ACC
.b0_t1_as:
    st B0_DOT_ACCH
.b0_t1_end:
    inc B0_R0

    ; Trit 2 (bits 5:4)
    bp B0_DOT_TRIT, 4, .b0_t2_b0
    bn B0_DOT_TRIT, 5, .b0_t2_end
    ld @R0
    st B0_DOT_VAL
    ld B0_DOT_ACCL
    sub B0_DOT_VAL
    st B0_DOT_ACCL
    ld B0_DOT_ACCH
    subc #$00
    bn B0_DOT_VAL, 7, .b0_t2_ss
    inc ACC
.b0_t2_ss:
    st B0_DOT_ACCH
    br .b0_t2_end
.b0_t2_b0:
    bp B0_DOT_TRIT, 5, .b0_t2_end
    ld @R0
    st B0_DOT_VAL
    add B0_DOT_ACCL
    st B0_DOT_ACCL
    ld B0_DOT_ACCH
    addc #$00
    bn B0_DOT_VAL, 7, .b0_t2_as
    dec ACC
.b0_t2_as:
    st B0_DOT_ACCH
.b0_t2_end:
    inc B0_R0

    ; Trit 3 (bits 7:6)
    bp B0_DOT_TRIT, 6, .b0_t3_b0
    bn B0_DOT_TRIT, 7, .b0_t3_end
    ld @R0
    st B0_DOT_VAL
    ld B0_DOT_ACCL
    sub B0_DOT_VAL
    st B0_DOT_ACCL
    ld B0_DOT_ACCH
    subc #$00
    bn B0_DOT_VAL, 7, .b0_t3_ss
    inc ACC
.b0_t3_ss:
    st B0_DOT_ACCH
    br .b0_t3_end
.b0_t3_b0:
    bp B0_DOT_TRIT, 7, .b0_t3_end
    ld @R0
    st B0_DOT_VAL
    add B0_DOT_ACCL
    st B0_DOT_ACCL
    ld B0_DOT_ACCH
    addc #$00
    bn B0_DOT_VAL, 7, .b0_t3_as
    dec ACC
.b0_t3_as:
    st B0_DOT_ACCH
.b0_t3_end:
    inc B0_R0

.b0_byte_next:
    inc B0_DOT_IDX
    ld B0_DOT_IDX
    be B0_DOT_K4, .b0_dot_done
    jmpf .b0_byte_loop

.b0_dot_done:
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
; 16-BIT SAFE MATRIX METADATA PARSER (Supports M <= 255 for layer/FFN blocks)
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
; FUSED MINGRU GATE (In-place on h[CUR_LAYER] — Bank 1 for l=0,1; Bank 0 for l=2)
; =============================================================================
run_mingru_gate:
    ld B1_X
    st VEC_BASE
    ld CFG_D4
    st VEC_K4
    ld CFG_D
    st ROW_MAX

    callf parse_matrix_meta
    ld AUX_PTR_L
    st BZ_PTR_L
    ld AUX_PTR_H
    st BZ_PTR_H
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
    ld MAT_SC
    st SC_H
    ld MAT_SH
    st SH_H

    pop TRH
    pop TRL
    push TMP16_L
    push TMP16_H
    ld TRL
    st CUR_PTR_L
    ld TRH
    st CUR_PTR_H

    mov #$00, ROW_IDX

.mg_row_loop:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    callf dot_ternary_row
    ld BZ_PTR_L
    st TRL
    ld BZ_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    st DOT_BIAS
    ld SC_Z
    st MAT_SC
    ld SH_Z
    st MAT_SH
    callf scale_and_bias_dot
    st PRE_Z

    ld WH_PTR_L
    st TRL
    ld WH_PTR_H
    st TRH
    callf dot_ternary_row
    ld BH_PTR_L
    st TRL
    ld BH_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    st DOT_BIAS
    ld SC_H
    st MAT_SC
    ld SH_H
    st MAT_SH
    callf scale_and_bias_dot
    st PRE_H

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

    callf read_cur_h
    st GATE_H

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

    ld CUR_PTR_L
    add CFG_D4
    st CUR_PTR_L
    ld CUR_PTR_H
    addc #$00
    st CUR_PTR_H

    ld WH_PTR_L
    add CFG_D4
    st WH_PTR_L
    ld WH_PTR_H
    addc #$00
    st WH_PTR_H

    inc ROW_IDX
    ld ROW_IDX
    be CFG_D, .mg_done
    jmpf .mg_row_loop

.mg_done:
    pop CUR_PTR_H
    pop CUR_PTR_L
    ret

; =============================================================================
; RESIDUAL MATVEC INTO x (Supports VEC_BANK=1 or VEC_BANK=0 for Layer 2 W_o!)
; =============================================================================
run_matvec_add_x:
    callf parse_matrix_meta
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
    callf dot_ternary_row
    br .rx_dot_ok
.rx_dot_b0:
    callf dot_ternary_row_b0
.rx_dot_ok:

    ld AUX_PTR_L
    st TRL
    ld AUX_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    st DOT_BIAS
    callf scale_and_bias_dot

    ld B1_X
    add ROW_IDX
    st B
    callf read_b1_byte
    st TMP16_L
    mov #$00, B
    bn TMP16_L, 7, .xj_pos
    mov #$FF, B
.xj_pos:
    ld TMP16_L
    add DOT_RES
    st C
    ld B
    addc #$00
    bn DOT_RES, 7, .dr_pos
    dec ACC
.dr_pos:
    st B
    callf clamp_i16_to_i7

    st DOT_RES
    ld B1_X
    add ROW_IDX
    st B
    ld DOT_RES
    callf write_b1_byte

    ld CUR_PTR_L
    add VEC_K4
    st CUR_PTR_L
    ld CUR_PTR_H
    addc #$00
    st CUR_PTR_H

    inc ROW_IDX
    ld ROW_IDX
    be ROW_MAX, .rx_done
    jmpf .rx_loop

.rx_done:
    pop CUR_PTR_H
    pop CUR_PTR_L
    ret

; =============================================================================
; FFN UP PROJECTION + ReLU: tmp[m] = max(0, dot(W_up[m], x))
; =============================================================================
run_ffn_up:
    ld B1_X
    st VEC_BASE
    ld CFG_D4
    st VEC_K4
    ld CFG_DFF
    st ROW_MAX
    callf parse_matrix_meta
    push TMP16_L
    push TMP16_H
    mov #$00, ROW_IDX

.up_loop:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    callf dot_ternary_row

    ld AUX_PTR_L
    st TRL
    ld AUX_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    st DOT_BIAS
    callf scale_and_bias_dot

    bn ACC, 7, .relu_ok
    mov #$00, ACC
.relu_ok:
    st DOT_RES
    ld B1_TMP
    add ROW_IDX
    st B
    ld DOT_RES
    callf write_b1_byte

    ld CUR_PTR_L
    add VEC_K4
    st CUR_PTR_L
    ld CUR_PTR_H
    addc #$00
    st CUR_PTR_H

    inc ROW_IDX
    ld ROW_IDX
    be ROW_MAX, .up_done
    jmpf .up_loop

.up_done:
    pop CUR_PTR_H
    pop CUR_PTR_L
    ret

; =============================================================================
; STREAMING LM HEAD (V <= 512, INT4 or Ternary) -> TOP-12 (u16) -> 2-PASS LFSR
; Zero V-sized RAM! Zero TOP_W RAM! Zero 16-bit DIV!
; =============================================================================
run_lm_head_and_sample:
    ld PTR_LM_L
    st CUR_PTR_L
    ld PTR_LM_H
    st CUR_PTR_H
    ld B1_X
    st VEC_BASE

    ; Choose row stride: CFG_D2 (D/2) if INT4 lm_head (flags bit 1), else CFG_D4 (D/4)
    ld CFG_D4
    bn CFG_FLAGS, 1, .lm_stride_ok
    callf halve_x_s7            ; Pre-shift x[k] >>= 1 in-place for INT4 lm_head!
    ld CFG_D2
.lm_stride_ok:
    st VEC_K4

    ; 16-bit W_lm size = V * VEC_K4 via hardware MUL ({CFG_V_H, CFG_V_L} * VEC_K4)
    ld CFG_V_L
    st C
    ld VEC_K4
    st B
    ld CFG_V_H
    mul                         ; {ACC, C} = V * row_bytes (<= 512*32 = 16384)
    st TMP16_H
    ld C
    add CUR_PTR_L
    st AUX_PTR_L                ; AUX_PTR = b_lm[0..V-1]
    ld TMP16_H
    addc CUR_PTR_H
    st AUX_PTR_H

    ; scale_ptr = AUX_PTR + V (16-bit add -> TRH:TRL)
    ld AUX_PTR_L
    add CFG_V_L
    st TRL
    ld AUX_PTR_H
    addc CFG_V_H
    st TRH
    mov #$00, ACC
    ldc
    st MAT_SC
    mov #$01, ACC
    ldc
    sub #$08
    st MAT_SH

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
    bp CFG_FLAGS, 1, .lm_do_int4
    callf dot_ternary_row
    br .lm_dot_done
.lm_do_int4:
    callf dot_int4_row
.lm_dot_done:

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
    callf insert_topk

    ; Advance CUR_PTR += VEC_K4
    ld CUR_PTR_L
    add VEC_K4
    st CUR_PTR_L
    ld CUR_PTR_H
    addc #$00
    st CUR_PTR_H

    ; 16-bit increment ROW_IDX_H:ROW_IDX and compare against CFG_V_H:CFG_V_L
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
    ld TOP_LOG0
    sub @R0
    st TMP16_L

    ld TEMP_MUL
    be #$01, .cew_ok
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
.cew_ok:
    ld TMP16_L
    ldc
    ret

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
    bp PSW, 7, .itk_insert
    ret

.itk_insert:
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

    ; Shift LOG (K_IDX - 1) -> K_IDX
    ld @R0
    st TMP16_H
    ld K_IDX
    add #TOP_LOG0
    st B0_R1
    ld TMP16_H
    st @R1

    ; Shift TOK_L (K_IDX - 1) -> K_IDX
    ld K_IDX
    dec ACC
    add #TOP_TOK0
    st B0_R0
    ld @R0
    st TMP16_H
    ld K_IDX
    add #TOP_TOK0
    st B0_R1
    ld TMP16_H
    st @R1

    ; Shift TOK_H (K_IDX - 1) -> K_IDX
    ld K_IDX
    dec ACC
    add #TOP_TOK_H0
    st B0_R0
    ld @R0
    st TMP16_H
    ld K_IDX
    add #TOP_TOK_H0
    st B0_R1
    ld TMP16_H
    st @R1

    dec K_IDX
    br .itk_shift_loop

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
    mov #$00, DRAW_XBNK
    bn ACC, 4, .y_top
    mov #$01, DRAW_XBNK
.y_top:
    and #$0F
    st TMP16_H
    and #$0E
    rol
    rol
    rol
    st DRAW_XADDR
    bn TMP16_H, 0, .even_y
    ld DRAW_XADDR
    add #$06
    st DRAW_XADDR
.even_y:
    ld CUR_COL
    ror
    and #$07
    add DRAW_XADDR
    add #$80
    st DRAW_XADDR

    ld DRAW_XBNK
    st XBNK
    ld DRAW_XADDR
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
    callf .y_to_xram
    st DRAW_XADDR                   ; dst_addr
    ld B
    st DRAW_XBNK                    ; dst_bnk

    ld GLYPH_TMP
    add #6                          ; src_y = dst_y + 6 (14..31)
    callf .y_to_xram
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

.y_to_xram:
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

; =============================================================================
; SUBREDDIT TABLES & GRAPHICS ASSETS (All inside $0480..$17FF)
; =============================================================================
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

KERNEL_END:
