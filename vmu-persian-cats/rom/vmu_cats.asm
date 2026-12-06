; =============================================================================
; CAT512 — 1998 Sega Dreamcast VMU 512-Byte Persian Cat Generator (VCAT v1)
; Powered by a 24-Token VQ-Tile 3-Layer 1.58-Bit MinGRU + Multi-Tile ReLU FFN
; Strictly Inside 512 Bytes of WRAM & <= 64 KB Single-Bank LDC Flash ROM
;
; Hardware Budget Strictly Enforced (ZERO host-side cheats):
;   - CPU:   Sanyo LC8670 ("Potato", 600 kHz RC / 6 = 100 kHz cyc; 6 MHz docked)
;   - WRAM:  Strictly <= 512 bytes total (Bank 0: 256B, Bank 1: 256B, 0B VTRBF)
;            Includes 192B persistent 3-layer MinGRU state: h[0..1] in Bank 1 (128B)
;            + h[2] in Bank 0 $C0..$FF (64B)!
;   - XRAM:  192 bytes (48x32 1-bit monochrome LCD = 6x4 grid of 8x8 tiles + icons)
;   - Flash: <= 64 KB single-bank LDC execution (0x0000..0x17FF kernel,
;            0x1800..0xFFFF vmu_cats.bin — up to 59,392 B weights + codebook!)
;   - Audio: Timer 1 (T1CNT/T1LR/T1LC) 1-bit piezo buzzer blips & tile clicks
;   - Input: Port 3 active-low: A=new cat, B=cycle coat (ANY/WHT/GNG/SLV/BLK/CAL),
;            Up=toggle COAT/SEED/TEMP overlay, Down=cycle temp, L/R=seed, MODE=splash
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
; COMPLETE 512-BYTE WRAM MAP (VCAT v1 — EVERY SINGLE BYTE DOCUMENTED)
; =============================================================================
;
; --- WRAM BANK 0 ($00..$FF = 256 bytes): System, Config, Top-12, UI, Stack, h[2] ---
B0_R0       = $00       ; Indirect pointer R0 (RAM)
B0_R1       = $01       ; Indirect pointer R1 (RAM)
B0_R2       = $02       ; Indirect pointer R2 (SFR / XRAM $180..$1FB)
B0_R3       = $03       ; Indirect pointer R3 (SFR)

CFG_L       = $04       ; Number of MinGRU layers (1..3, shipped 3)
CFG_D       = $05       ; Model/state dimension D (multiple of 4, shipped 64)
CFG_D4      = $06       ; D / 4 (packed ternary bytes per row = 16)
CFG_DFF     = $07       ; FFN tile dimension D_ff (multiple of 4, shipped 48)
CFG_DFF4    = $08       ; D_ff / 4 (12)
CFG_V_L     = $09       ; Embedding vocab size V low byte (264 -> $08)
CFG_NPOS    = $0A       ; Spatial tile positions n_pos (24 = 6x4 screen)
CFG_TOPK    = $0B       ; Top-K sampling width (12)
B1_H0       = $0C       ; Bank 1 base of h[0] ($10)
B1_H1       = $0D       ; Bank 1 base of h[1] ($10 + D = $50)
B1_X        = $0E       ; Bank 1 base of x    ($10 + 2*D = $90)
B1_TMP      = $0F       ; Bank 1 base of tmp  ($10 + 3*D = $D0)

PTR_CB_L    = $10       ; ROM pointer to 256x8B 1-bit visual tile codebook
PTR_CB_H    = $11
PTR_SIG_L   = $12       ; ROM pointer to SIGMOID_LUT[256]
PTR_SIG_H   = $13
PTR_TANH_L  = $14       ; ROM pointer to TANH_LUT[256]
PTR_TANH_H  = $15
PTR_EXP_L   = $16       ; ROM pointer to EXP_LUT[256]
PTR_EXP_H   = $17
PTR_EMB_L   = $18       ; ROM pointer to off_emb (EMB_LUT[16] + INT4 emb[V*D/2])
PTR_EMB_H   = $19
PTR_LAY_L   = $1A       ; ROM pointer to layers[0]
PTR_LAY_H   = $1B
PTR_LM_L    = $1C       ; ROM pointer to lm_head (M_tiles=256 INT4 sign-mag)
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
PRE_Z       = $32       ; Scalar pre_z (i8) / emb unpack dest addr
PRE_H       = $33       ; Scalar pre_h (i8) / emb unpack packed byte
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

TOP_TOK0    = $40       ; $40..$4B (12B): Top-12 candidate tile IDs (u8 0..255!)
TOP_LOG0    = $4C       ; $4C..$57 (12B): Top-12 candidate logits (i8, highest-first)

TOP_SUM     = $58       ; Sum of Top-12 exp weights (u8 <= 252; 2-pass, zero TOP_W RAM!)
TOP_THRESH  = $59       ; Sample threshold ((RNG_L * TOP_SUM) >> 8)
CAND_TOK    = $5A       ; Candidate tile ID (u8) during Top-12 insert
CAND_LOG    = $5B       ; Candidate logit during Top-12 insert
RNG_L       = $5C       ; 16-bit Galois LFSR low byte
RNG_H       = $5D       ; 16-bit Galois LFSR high byte
SEED_L      = $5E       ; User seed low byte (default $98 -> $1998)
SEED_H      = $5F       ; User seed high byte (default $19 -> $1998)

TEMP_MUL    = $60       ; Sampling temp_mul: 2=BAL, 4=CLM, 1=WLD, 0=GRD
COAT_IDX    = $61       ; Active coat index: 0=ANY..5=CAL -> start_tok = 256 + COAT_IDX
CUR_TOK     = $62       ; Current token ID low byte
TILE_POS    = $63       ; Current tile index p (0..23)
TILE_ROW    = $64       ; Current tile row (0..3 = p // 6)
TILE_COL    = $65       ; Current tile col (0..5 = p % 6) / HUD text col (0..11)
CUR_ROW     = $66       ; HUD text row (0)
PREV_P3     = $67       ; Previous P3 button state (edge detection)
ROM_STATUS  = $68       ; 0=splash, 1=generating, 2=cat_idle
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
HUD_ON      = $74       ; 0 = pure 48x32 cat, 1 = top-row COAT/SEED/TEMP overlay ON
HDR_INV     = $75       ; 0 = normal text, $0F = invert glyph nibble
B0_DOT_ACCL = $76       ; Bank-0 dot_ternary_row_b0 accumulator low
B0_DOT_ACCH = $77       ; Bank-0 dot_ternary_row_b0 accumulator high
B0_DOT_IDX  = $78       ; Bank-0 dot_ternary_row_b0 byte index
B0_DOT_K4   = $79       ; Bank-0 dot_ternary_row_b0 K/4
B0_DOT_TRIT = $7A       ; Bank-0 dot_ternary_row_b0 packed byte
B0_DOT_VAL  = $7B       ; Bank-0 dot_ternary_row_b0 current activation
K_IDX       = $7C       ; Loop index for Top-12 insertion / sampling
K_MAXM1     = $7D       ; CFG_TOPK - 1 (11)
CFG_MT_L    = $7E       ; M_tiles low byte (256 -> $00)
CFG_MT_H    = $7F       ; M_tiles high byte (256 -> $01)

; $80..$9F (32B): Hardware CPU Stack (SP starts at $7F, grows upward; peak ~12B!)
CFG_V_H     = $A0       ; Embedding vocab size V high byte (264 -> $01)
CFG_NFFN    = $A1       ; Sequential FFN tiles per layer (2..4)
CFG_FLAGS   = $A2       ; Feature flags: b0=INT4_emb, b1=INT4_lm_head, b2=INT4_pos_emb
FFN_IDX     = $A3       ; Current FFN tile counter (0..CFG_NFFN-1)
CUR_TOK_H   = $A4       ; Current token ID high byte (1 for coat start tokens 256..261, 0 for tiles)
ROW_IDX_H   = $A5       ; Row loop index high byte (for M_tiles = 256)
PTR_POS_L   = $A6       ; ROM pointer to off_pos (POS_LUT[16] + INT4 pos_emb[24*32])
PTR_POS_H   = $A7
CFG_D2      = $A8       ; D / 2 (packed INT4 bytes per row = 32 for D=64)
TILE_BUF0   = $A9       ; $A9..$AE (6B): Top-row generated tile IDs (p=0..5) for clean HUD restore!
; $AF..$BF (17B): Spare Bank 0 headroom (0 bytes touched)
B0_H2       = $C0       ; $C0..$FF (64B): Layer 2 persistent MinGRU hidden state h[2]!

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
; $0A..$0F (6B): Reserved Bank 1 scratch (0 bytes touched)
; $10..$FF (240B): Dynamic SSM vectors (for L=3, D=64, D_ff=48):
;   h[0] = $10..$4F (64B), h[1] = $50..$8F (64B), x = $90..$CF (64B), tmp = $D0..$FF (48B)

WEIGHTS_BASE = $1800    ; Fixed ROM base of vmu_cats.bin (up to 59,392 B <= 64 KB LDC!)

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
    .byte "VMU CAT512      "                ; $00..$0F: 16B VMS menu short desc
    .byte "512B VMU Persian Cat Generator  " ; $10..$2F: 32B Dreamcast long desc
    .byte "ANACH-CAT512", 0, 0, 0, 0        ; $30..$3F: 16B app ID (NUL-padded)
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

    ; Default interactive parameters: seed = $1998, temp_mul = 2 (BAL), coat = 0 (ANY)
    mov #$00, ROM_STATUS
    mov #$98, SEED_L
    mov #$19, SEED_H
    mov #$02, TEMP_MUL
    mov #$00, COAT_IDX
    mov #$00, HUD_ON
    mov #$00, HDR_INV
    mov #$FF, PREV_P3

    ; Parse vmu_cats.bin 32-byte VCAT v1 header at $1800 into Bank 0 config cache
    callf load_model_header

    ; Display crisp 48x32 Persian Cat Boot Splash & startup chime!
    callf show_boot_splash

; --- Interactive Event Loop (P3 active-low) ---
; A = new cat, B = cycle coat (ANY..CAL), Up = toggle COAT/SEED/TEMP overlay,
; Down = cycle temp, Left/Right = step seed, MODE = boot splash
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
    inc COAT_IDX
    ld COAT_IDX
    bne #$06, .do_gen
    mov #$00, COAT_IDX
    br .do_gen

.btn_up:
    ld ROM_STATUS
    bz .do_gen
    ld HUD_ON
    xor #$01
    st HUD_ON
    bz .hide_hud
    callf draw_hud_overlay
    mov #$D4, BUZZ_PITCH
    callf piezo_blip
    jmpf main_idle_loop
.hide_hud:
    callf restore_top_tiles
    mov #$C4, BUZZ_PITCH
    callf piezo_blip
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
; BOOT SPLASH SCREEN (48x32 Cute Persian Cat + "CAT512" + "A:NEW B:COAT")
; =============================================================================
show_boot_splash:
    mov #$00, ROM_STATUS
    mov #$00, HUD_ON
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
; LOAD VCAT v1 MODEL HEADER ($1800..$181F) -> Bank 0 Config & ROM Pointers
; =============================================================================
load_model_header:
    mov #<WEIGHTS_BASE, TRL
    mov #>WEIGHTS_BASE, TRH

    mov #$05, ACC               ; $05: L (1..3)
    ldc
    st CFG_L

    mov #$06, ACC               ; $06: D (64)
    ldc
    st CFG_D
    ror
    and #$7F
    st CFG_D2                   ; D / 2 = 32
    ror
    and #$3F
    st CFG_D4                   ; D / 4 = 16

    mov #$07, ACC               ; $07: D_ff (48)
    ldc
    st CFG_DFF
    ror
    ror
    and #$3F
    st CFG_DFF4                 ; D_ff / 4 = 12

    mov #$08, ACC               ; $08..$09: V (u16 LE, 264)
    ldc
    st CFG_V_L
    mov #$09, ACC
    ldc
    st CFG_V_H

    mov #$18, ACC               ; $18: top_k (12)
    ldc
    bnz .topk_ok
    mov #12, ACC
.topk_ok:
    st CFG_TOPK
    dec ACC
    st K_MAXM1

    mov #$19, ACC               ; $19: n_pos (24)
    ldc
    bnz .npos_ok
    mov #24, ACC
.npos_ok:
    st CFG_NPOS

    mov #$1A, ACC               ; $1A: n_ffn (2..4)
    ldc
    bnz .nffn_ok
    mov #$02, ACC
.nffn_ok:
    st CFG_NFFN

    mov #$1B, ACC               ; $1B: flags ($07 = INT4 emb + INT4 lm_head + INT4 pos_emb)
    ldc
    st CFG_FLAGS

    mov #$1E, ACC               ; $1E..$1F: M_tiles (u16 LE, 256 -> $00, $01)
    ldc
    st CFG_MT_L
    mov #$1F, ACC
    ldc
    st CFG_MT_H

    ; Dynamic Bank 1 vector offsets: h0=$10, h1=$10+D, x=$10+2D, tmp=$10+3D
    mov #$10, B1_H0
    mov #$10, ACC
    add CFG_D
    st B1_H1
    add CFG_D
    st B1_X
    add CFG_D
    st B1_TMP

    ; Load u16 LE section offsets + WEIGHTS_BASE ($1800)
    mov #$0A, ACC               ; $0A..$0B: off_codebook
    ldc
    st PTR_CB_L
    mov #$0B, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_CB_H

    mov #$0C, ACC               ; $0C..$0D: off_luts (SIGMOID, TANH, EXP)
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

    mov #$0E, ACC               ; $0E..$0F: off_emb
    ldc
    st PTR_EMB_L
    mov #$0F, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_EMB_H

    mov #$10, ACC               ; $10..$11: off_layers
    ldc
    st PTR_LAY_L
    mov #$11, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_LAY_H

    mov #$12, ACC               ; $12..$13: off_lm_head
    ldc
    st PTR_LM_L
    mov #$13, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_LM_H

    mov #$1C, ACC               ; $1C..$1D: off_pos
    ldc
    st PTR_POS_L
    mov #$1D, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_POS_H
    ret

; =============================================================================
; RUN FULL 24-TILE PERSIAN CAT GENERATION (Coat Start Token -> 6x4 8x8 Tiles)
; =============================================================================
run_generation:
    mov #$01, ROM_STATUS
    mov #$00, HUD_ON
    callf clear_lcd
    callf clear_hidden_states

    ; Initialize 16-bit Galois LFSR RNG from SEED (0 -> $ACE1)
    ld SEED_L
    st RNG_L
    ld SEED_H
    st RNG_H
    or RNG_L
    bnz .seed_ok
    mov #$E1, RNG_L
    mov #$AC, RNG_H
.seed_ok:

    ; Start token = 256 + COAT_IDX ($0100..$0105)
    ld COAT_IDX
    st CUR_TOK
    mov #$01, CUR_TOK_H

    mov #$00, TILE_POS
    mov #$00, TILE_ROW
    mov #$00, TILE_COL

.tile_loop:
    ; Draw subtle 8x8 scanning box at active tile + light FLSH icon while computing!
    mov #<TILE_BOX_8X8, TRL
    mov #>TILE_BOX_8X8, TRH
    callf blit_ptr_8x8

    mov #$02, XBNK
    mov #$01, $184              ; FLSH icon ON
    mov #$00, XBNK

    callf ssm_step

    mov #$02, XBNK
    mov #$00, $184              ; FLSH icon OFF
    mov #$00, XBNK

    ; Cache top-row tiles (p=0..5) in TILE_BUF0..5 so `Up` HUD toggles cleanly!
    ld TILE_POS
    be #$06, .skip_save_top
    bn PSW, 7, .skip_save_top
    add #TILE_BUF0
    st B0_R0
    ld CUR_TOK
    st @R0
.skip_save_top:

    ; Blit freshly generated 8x8 visual tile from codebook straight into VMU XRAM!
    callf blit_tile_8x8

    ; Soft ascending piezo tick per tile
    ld TILE_POS
    and #$07
    rol
    add #$CC
    st BUZZ_PITCH
    callf piezo_blip

    ; Advance raster cursor (TILE_POS, TILE_COL 0..5, TILE_ROW 0..3)
    inc TILE_COL
    ld TILE_COL
    bne #$06, .col_ok
    mov #$00, TILE_COL
    inc TILE_ROW
.col_ok:
    inc TILE_POS
    ld TILE_POS
    be CFG_NPOS, .gen_done
    jmpf .tile_loop

.gen_done:
    mov #$BC, BUZZ_PITCH
    callf piezo_blip
    mov #$D6, BUZZ_PITCH
    callf piezo_blip
    ret

; =============================================================================
; ONE BIT-EXACT VCAT v1 STEP: CUR_TOK + POS[TILE_POS] -> 3 Layers -> LM Head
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
; LOAD EMBEDDING emb[CUR_TOK_H:CUR_TOK] + INT4 SPATIAL pos_emb[TILE_POS] -> x
; x[k] = clamp_i8(EMB_LUT[emb_nib(tok, k)] + POS_LUT[pos_nib(p, k)])
; =============================================================================
load_embedding:
    bp CFG_FLAGS, 0, .emb_int4

    ; INT8 Embedding fallback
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
    br .maybe_add_pos

.emb_int4:
    ; CUR_PTR = PTR_EMB + 16 + CUR_TOK * (D/2)
    ld CUR_TOK
    st C
    ld CFG_D2
    st B
    ld CUR_TOK_H
    mul                         ; {ACC, C} = tok * 32 (<= 263*32 = 8416)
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
    st PRE_Z                    ; Bank 1 dest address in x[0..D-1]

.emb4_loop:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    st PRE_H                    ; packed byte [hi_nib : lo_nib]

    ; Low nibble -> EMB_LUT[lo_nib] -> x[2*bi]
    ld PTR_EMB_L
    st TRL
    ld PTR_EMB_H
    st TRH
    ld PRE_H
    and #$0F
    ldc
    st DOT_RES
    ld PRE_Z
    st B
    ld DOT_RES
    callf write_b1_byte
    inc PRE_Z

    ; High nibble -> EMB_LUT[hi_nib] -> x[2*bi + 1]
    ld PTR_EMB_L
    st TRL
    ld PTR_EMB_H
    st TRH
    ld PRE_H
    ror
    ror
    ror
    ror
    and #$0F
    ldc
    st DOT_RES
    ld PRE_Z
    st B
    ld DOT_RES
    callf write_b1_byte
    inc PRE_Z

    inc ROW_IDX
    ld ROW_IDX
    bne CFG_D2, .emb4_loop

.maybe_add_pos:
    bn CFG_FLAGS, 2, .emb_done

    ; --- Add INT4 Spatial Positional Embedding: x[k] = clamp_i8(x[k] + POS_LUT[pos_nib(p, k)]) ---
    ; CUR_PTR = PTR_POS + 16 + TILE_POS * (D/2)
    ld TILE_POS
    st C
    ld CFG_D2
    st B
    mov #$00, ACC
    mul                         ; {ACC, C} = p * 32 (<= 23*32 = 736)
    st TMP16_H
    ld C
    add #$10                    ; + 16 bytes for POS_LUT[16]
    st TMP16_L
    ld TMP16_H
    addc #$00
    st TMP16_H

    ld TMP16_L
    add PTR_POS_L
    st CUR_PTR_L
    ld TMP16_H
    addc PTR_POS_H
    st CUR_PTR_H

    mov #$00, ROW_IDX           ; bi = 0 .. CFG_D2-1
    ld B1_X
    st PRE_Z                    ; Bank 1 dest address in x[0..D-1]

.pos4_loop:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    st PRE_H                    ; packed pos byte [hi_nib : lo_nib]

    ; Low nibble -> POS_LUT[lo_nib] -> x[2*bi] = clamp_i8(x[2*bi] + pe0)
    ld PTR_POS_L
    st TRL
    ld PTR_POS_H
    st TRH
    ld PRE_H
    and #$0F
    ldc
    st DOT_RES
    callf add_clamp_x_at_prez
    inc PRE_Z

    ; High nibble -> POS_LUT[hi_nib] -> x[2*bi+1] = clamp_i8(x[2*bi+1] + pe1)
    ld PTR_POS_L
    st TRL
    ld PTR_POS_H
    st TRH
    ld PRE_H
    ror
    ror
    ror
    ror
    and #$0F
    ldc
    st DOT_RES
    callf add_clamp_x_at_prez
    inc PRE_Z

    inc ROW_IDX
    ld ROW_IDX
    bne CFG_D2, .pos4_loop

.emb_done:
    ret

; =============================================================================
; SHARED HELPER: Bank1[PRE_Z] = clamp_i8(Bank1[PRE_Z] + DOT_RES)
; Preserves PRE_Z, PRE_H, ROW_IDX, CUR_PTR!
; =============================================================================
add_clamp_x_at_prez:
    ld PRE_Z
    st B
    callf read_b1_byte
    st TMP16_L
    mov #$00, B
    bn TMP16_L, 7, .acx_pos
    mov #$FF, B
.acx_pos:
    ld TMP16_L
    add DOT_RES
    st C
    ld B
    addc #$00
    bn DOT_RES, 7, .acx_dpos
    dec ACC
.acx_dpos:
    st B
    callf clamp_i16_to_i7
    ld PRE_Z
    st B
    ld DOT_RES
    callf write_b1_byte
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
    st PRE_Z
    callf add_clamp_x_at_prez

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
; STREAMING LM HEAD (M_tiles = 256, INT4 or Ternary) -> TOP-12 (u8) -> 2-PASS LFSR
; Zero V-sized RAM! Zero TOP_W RAM! Zero 16-bit DIV!
; =============================================================================
run_lm_head_and_sample:
    ld PTR_LM_L
    st CUR_PTR_L
    ld PTR_LM_H
    st CUR_PTR_H
    ld B1_X
    st VEC_BASE

    ld CFG_D4
    bn CFG_FLAGS, 1, .lm_stride_ok
    callf halve_x_s7            ; Pre-shift x[k] >>= 1 in-place for INT4 lm_head!
    ld CFG_D2
.lm_stride_ok:
    st VEC_K4

    ; 16-bit W_lm size = M_tiles * VEC_K4 via hardware MUL (256 * 32 = 8192 = $2000)
    ld CFG_MT_L
    st C
    ld VEC_K4
    st B
    ld CFG_MT_H
    mul                         ; {ACC, C} = M_tiles * row_bytes
    st TMP16_H
    ld C
    add CUR_PTR_L
    st AUX_PTR_L                ; AUX_PTR = b_lm[0..M_tiles-1]
    ld TMP16_H
    addc CUR_PTR_H
    st AUX_PTR_H

    ; scale_ptr = AUX_PTR + M_tiles
    ld AUX_PTR_L
    add CFG_MT_L
    st TRL
    ld AUX_PTR_H
    addc CFG_MT_H
    st TRH
    mov #$00, ACC
    ldc
    st MAT_SC
    mov #$01, ACC
    ldc
    sub #$08
    st MAT_SH

    ; Initialize TOP_TOK0[0..K-1] = 0, TOP_LOG0[0..K-1] = -128 ($80)
    mov #$00, K_IDX
.init_tk:
    ld K_IDX
    add #TOP_TOK0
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
    callf insert_topk

    ; Advance CUR_PTR += VEC_K4
    ld CUR_PTR_L
    add VEC_K4
    st CUR_PTR_L
    ld CUR_PTR_H
    addc #$00
    st CUR_PTR_H

    ; 16-bit increment ROW_IDX_H:ROW_IDX and compare against CFG_MT_H:CFG_MT_L
    inc ROW_IDX
    ld ROW_IDX
    bnz .lm_chk_end
    inc ROW_IDX_H
.lm_chk_end:
    ld ROW_IDX
    bne CFG_MT_L, .lm_next
    ld ROW_IDX_H
    be CFG_MT_H, .lm_done
.lm_next:
    jmpf .lm_loop

.lm_done:
    mov #$00, CUR_TOK_H         ; Sampled visual tile ID is strictly 0..255!
    ld TEMP_MUL
    bnz .do_sample
    ld TOP_TOK0
    st CUR_TOK
    ret

.do_sample:
    ; Ensure RNG != 0 before stepping Galois LFSR
    ld RNG_L
    or RNG_H
    bnz .rng_nz
    mov #$E1, RNG_L
    mov #$AC, RNG_H
.rng_nz:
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
; LOOPED TOP-12 INSERTION (u8 tile IDs 0..255, Lower tile ID wins ties)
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

    ; Shift TOK (K_IDX - 1) -> K_IDX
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

    dec K_IDX
    br .itk_shift_loop

.itk_store:
    ld K_IDX
    add #TOP_TOK0
    st B0_R0
    ld CAND_TOK
    st @R0
    ld K_IDX
    add #TOP_LOG0
    st B0_R0
    ld CAND_LOG
    st @R0
    ret

; =============================================================================
; 8x8 XRAM TILE BLITTER (Zero Runtime Dithering — Direct Flash -> VMU XRAM!)
; Inputs: CUR_TOK (0..255), TILE_ROW (0..3), TILE_COL (0..5)
; Honors VMU's exact 4-byte XRAM bank-gap (+$06 even->odd, +$0A odd->even)!
; =============================================================================
blit_tile_8x8:
    ld CUR_TOK
    st C
    mov #$08, B
    mov #$00, ACC
    mul                         ; {ACC, C} = CUR_TOK * 8 (<= 2040)
    st TMP16_H
    ld C
    add PTR_CB_L
    st TRL
    ld TMP16_H
    addc PTR_CB_H
    st TRH

blit_ptr_8x8:
    ; Bank 0 for TILE_ROW 0..1 (rows 0..15), Bank 1 for TILE_ROW 2..3 (rows 16..31)
    mov #$00, XBNK
    bn TILE_ROW, 1, .bt_bnk_ok
    mov #$01, XBNK
.bt_bnk_ok:
    mov #$80, ACC
    bn TILE_ROW, 0, .bt_base_ok
    mov #$C0, ACC
.bt_base_ok:
    add TILE_COL
    st B0_R2

    mov #$00, ROW_IDX
.bt_loop:
    ld ROW_IDX
    ldc
    st @R2
    ld B0_R2
    add #$06
    st B0_R2
    inc ROW_IDX

    ld ROW_IDX
    ldc
    st @R2
    ld B0_R2
    add #$0A
    st B0_R2
    inc ROW_IDX

    ld ROW_IDX
    bne #$08, .bt_loop

    mov #$00, XBNK
    ret

; =============================================================================
; TOGGLEABLE TOP-ROW HUD OVERLAY ("WHT 1998 BAL" at y=0..6) & CLEAN RESTORE
; =============================================================================
draw_hud_overlay:
    mov #$00, HDR_INV
    mov #$00, CUR_ROW
    mov #$00, TILE_COL

    ; Cols 0..2: 3-char COAT label
    ld COAT_IDX
    st C
    mov #$03, B
    mov #$00, ACC
    mul
    st TMP16_H
    ld C
    add #<COAT_LABELS
    st CUR_PTR_L
    ld TMP16_H
    addc #>COAT_LABELS
    st CUR_PTR_H
    callf .draw_3_chars

    ; Col 3: space
    mov #$20, ACC
    callf draw_ascii_char
    inc TILE_COL

    ; Cols 4..7: 4-digit hex SEED_H:SEED_L
    ld SEED_H
    callf .draw_hex_byte
    ld SEED_L
    callf .draw_hex_byte

    ; Col 8: space
    mov #$20, ACC
    callf draw_ascii_char
    inc TILE_COL

    ; Cols 9..11: 3-char TEMP label
    ld TEMP_MUL
    be #$02, .tl_bal
    be #$04, .tl_clm
    be #$01, .tl_wld
    mov #$09, ACC               ; "GRD"
    br .tl_go
.tl_bal:
    mov #$00, ACC               ; "BAL"
    br .tl_go
.tl_clm:
    mov #$03, ACC               ; "CLM"
    br .tl_go
.tl_wld:
    mov #$06, ACC               ; "WLD"
.tl_go:
    add #<TEMP_LABELS
    st CUR_PTR_L
    mov #>TEMP_LABELS, ACC
    addc #$00
    st CUR_PTR_H
    callf .draw_3_chars

    ; Crisp dark divider at y=6 ($1B0..$1B5) and clean olive gap at y=7 ($1B6..$1BB)
    mov #$00, XBNK
    mov #$FF, $1B0
    mov #$FF, $1B1
    mov #$FF, $1B2
    mov #$FF, $1B3
    mov #$FF, $1B4
    mov #$FF, $1B5
    mov #$00, $1B6
    mov #$00, $1B7
    mov #$00, $1B8
    mov #$00, $1B9
    mov #$00, $1BA
    mov #$00, $1BB
    mov #$00, HDR_INV
    ret

.draw_3_chars:
    mov #$00, ROW_IDX
.d3_loop:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    callf draw_ascii_char
    inc TILE_COL
    inc ROW_IDX
    ld ROW_IDX
    bne #$03, .d3_loop
    ret

.draw_hex_byte:
    st PRE_H
    ror
    ror
    ror
    ror
    and #$0F
    callf .draw_hex_nib
    ld PRE_H
    and #$0F
.draw_hex_nib:
    mov #<HEX_CHARS, TRL
    mov #>HEX_CHARS, TRH
    ldc
    callf draw_ascii_char
    inc TILE_COL
    ret

; Re-blit TILE_BUF0..5 across tile_row=0, col=0..5 -> 100% pristine cat!
restore_top_tiles:
    mov #$00, TILE_ROW
    mov #$00, TILE_COL
.rt_loop:
    ld TILE_COL
    add #TILE_BUF0
    st B0_R0
    ld @R0
    st CUR_TOK
    callf blit_tile_8x8
    inc TILE_COL
    ld TILE_COL
    bne #$06, .rt_loop
    ret

; =============================================================================
; DRAW ONE 4x6 ASCII GLYPH AT (TILE_COL 0..11, y = 0..5) INTO XRAM BANK 0
; =============================================================================
draw_ascii_char:
    sub #$20
    and #$3F
    st GLYPH_IDX

    ld TILE_COL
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

    mov #$00, GLYPH_TMP
    mov #$00, GLYPH_ROW
    mov #$00, XBNK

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

    ; Bank 0 row address for y = 0..5: ((y & $0E) << 3) + (y & 1 ? 6 : 0) + (col >> 1) + $80
    ld GLYPH_TMP
    and #$0E
    rol
    rol
    rol
    st DRAW_XADDR
    bn GLYPH_TMP, 0, .even_y
    ld DRAW_XADDR
    add #$06
    st DRAW_XADDR
.even_y:
    ld TILE_COL
    ror
    and #$07
    add DRAW_XADDR
    add #$80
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
    bne #$06, .row6_loop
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
    mov #60, TMP16_H
.blip_wait:
    nop
    dbnz TMP16_H, .blip_wait
    mov #$00, T1CNT
    ret

; =============================================================================
; COAT/TEMP TABLES & GRAPHICS ASSETS (All inside $0480..$17FF)
; =============================================================================
TILE_BOX_8X8:
    .byte $FF, $81, $81, $81, $81, $81, $81, $FF

COAT_LABELS:
    .byte "ANYWHTGNGSLVBLKCAL"

TEMP_LABELS:
    .byte "BALCLMWLDGRD"

HEX_CHARS:
    .byte "0123456789ABCDEF"

    .include "font_4x6.inc"
    .include "splash_art.inc"

KERNEL_END:
