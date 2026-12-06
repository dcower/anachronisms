; =============================================================================
; VMU-SSM-512B — 2024 State-Space Language Model (MinGRU + BitNet b1.58)
; Running Natively on a 1998 Sega Dreamcast VMU (Sanyo LC8670 8-bit CPU)
;
; Hardware Budget Strictly Enforced:
;   - CPU:   Sanyo LC8670 ("Potato", ~600 kHz standalone RC / 6 = 100 kHz cyc)
;   - WRAM:  Strictly <= 512 bytes total (Bank 0: 256B, Bank 1: 256B, 0B VTRBF)
;   - XRAM:  192 bytes (48x32 1-bit monochrome LCD across XBNK 0 & 1 + icons)
;   - Flash: <= 64 KB single-bank LDC execution (0x0000..0x1FFF kernel,
;            0x2000..0xFFFF ssm_weights.bin — zero host-side cheats)
;   - Audio: Timer 1 (T1CNT/T1LR/T1LC) 1-bit piezo buzzer character blips
; =============================================================================

; --- Sanyo LC8670 Special Function Registers (0x100..0x1FF) ---
ACC     = $100
PSW     = $101          ; b7:CY b6:AC b4:IRBK1 b3:IRBK0 b2:OV b1:RAMBK0 b0:P
B       = $102
C       = $103
TRL     = $104
TRH     = $105
SP      = $106          ; Hardware stack pointer (Bank 0, grows up $80..$FF)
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
; COMPLETE 512-BYTE WRAM MAP (EVERY SINGLE BYTE DOCUMENTED)
; =============================================================================
;
; --- WRAM BANK 0 ($00..$FF = 256 bytes): System, Config, Pointers, UI, Stack ---
B0_R0       = $00       ; Indirect pointer R0 (RAM)
B0_R1       = $01       ; Indirect pointer R1 (RAM)
B0_R2       = $02       ; Indirect pointer R2 (SFR / XRAM $180..$1FB)
B0_R3       = $03       ; Indirect pointer R3 (SFR)

CFG_L       = $04       ; Number of SSM layers (<= 2)
CFG_D       = $05       ; Model/state dimension D (multiple of 4, <= 64)
CFG_D4      = $06       ; D / 4 (packed ternary bytes per row)
CFG_DFF     = $07       ; FFN hidden dimension D_ff (multiple of 4)
CFG_DFF4    = $08       ; D_ff / 4 (packed ternary bytes per FFN row)
CFG_V       = $09       ; Vocabulary size V (<= 128)
B1_H0       = $0A       ; Bank 1 base address of h[0] ($10)
B1_H1       = $0B       ; Bank 1 base address of h[1] ($10 + D)
B1_X        = $0C       ; Bank 1 base address of x    ($10 + 2*D)
B1_TMP      = $0D       ; Bank 1 base address of tmp  ($10 + 3*D)
PTR_VOC_L   = $0E       ; ROM pointer to vocab[V*4]
PTR_VOC_H   = $0F

PTR_SIG_L   = $10       ; ROM pointer to SIGMOID_LUT[256]
PTR_SIG_H   = $11
PTR_TANH_L  = $12       ; ROM pointer to TANH_LUT[256]
PTR_TANH_H  = $13
PTR_EXP_L   = $14       ; ROM pointer to EXP_LUT[256]
PTR_EXP_H   = $15
PTR_EMB_L   = $16       ; ROM pointer to emb[V*D]
PTR_EMB_H   = $17
PTR_LAY_L   = $18       ; ROM pointer to layers[0]
PTR_LAY_H   = $19
PTR_LM_L    = $1A       ; ROM pointer to lm_head
PTR_LM_H    = $1B
CUR_PTR_L   = $1C       ; Current matrix/section ROM cursor
CUR_PTR_H   = $1D
AUX_PTR_L   = $1E       ; Secondary ROM cursor (bias table / row pointer)
AUX_PTR_H   = $1F

WH_PTR_L    = $20       ; W_h row pointer during fused MinGRU loop
WH_PTR_H    = $21
BZ_PTR_L    = $22       ; b_z pointer during MinGRU loop
BZ_PTR_H    = $23
BH_PTR_L    = $24       ; b_h pointer during MinGRU loop
BH_PTR_H    = $25
SC_Z        = $26       ; scale_u8 for W_z
SH_Z        = $27       ; shift_u8 - 8 for W_z
SC_H        = $28       ; scale_u8 for W_h
SH_H        = $29       ; shift_u8 - 8 for W_h
MAT_SC      = $2A       ; Active matrix scale_u8
MAT_SH      = $2B       ; Active matrix shift_u8 - 8
CUR_LAYER   = $2C       ; Active layer index (0..L-1)
CUR_H_BASE  = $2D       ; Bank 1 base of h[CUR_LAYER]
ROW_IDX     = $2E       ; Row loop index (0..ROW_MAX-1)
ROW_MAX     = $2F       ; Row loop bound
PRE_Z       = $30       ; Scalar pre_z (i8)
PRE_H       = $31       ; Scalar pre_h (i8)
GATE_Z      = $32       ; Scalar z = SIGMOID[pre_z^$80] (u8)
GATE_HT     = $33       ; Scalar ht = TANH[pre_h^$80] (i8)
GATE_H      = $34       ; Scalar old h[l][i] (i8)
MUL_HI1     = $35       ; Unsigned MUL temp hi1
MUL_LO1     = $36       ; Unsigned MUL temp lo1
MUL_HI2     = $37       ; Unsigned MUL temp hi2
MUL_LO2     = $38       ; Unsigned MUL temp lo2
DOT_BIAS    = $39       ; Active row bias (i8)
DOT_RES     = $3A       ; Active scaled dot result (i8)
VEC_BASE    = $3B       ; Bank 1 base addr of input vector for dot_ternary_row
VEC_K4      = $3C       ; Packed byte count K/4 for dot_ternary_row
DOT_SIGN    = $3D       ; Sign flag for 16-bit accumulator scaling
TMP16_L     = $3E       ; General 16-bit scratch
TMP16_H     = $3F

TOP_TOK0    = $40       ; Top-4 candidate token IDs (sorted best-first)
TOP_TOK1    = $41
TOP_TOK2    = $42
TOP_TOK3    = $43
TOP_LOG0    = $44       ; Top-4 candidate logits (i8, sorted highest-first)
TOP_LOG1    = $45
TOP_LOG2    = $46
TOP_LOG3    = $47
TOP_W0      = $48       ; Top-4 exp weights (0..63)
TOP_W1      = $49
TOP_W2      = $4A
TOP_W3      = $4B
TOP_SUM     = $4C       ; Sum of TOP_W[0..3] (u8 <= 252)
TOP_THRESH  = $4D       ; Sample threshold ((RNG_L * TOP_SUM) >> 8)
CAND_TOK    = $4E       ; Candidate token ID during top-4 insertion
CAND_LOG    = $4F       ; Candidate logit during top-4 insertion
RNG_L       = $50       ; 16-bit Galois LFSR low byte
RNG_H       = $51       ; 16-bit Galois LFSR high byte
SEED_L      = $52       ; User seed low byte (default $98 -> $1998)
SEED_H      = $53       ; User seed high byte (default $19 -> $1998)
TEMP_MUL    = $54       ; Sampling temp_mul: 0=greedy, 4=low, 2=bal, 1=wild
CUR_TOK     = $55       ; Current token ID
GEN_STEP    = $56       ; Tokens generated in current sequence
CHAR_COUNT  = $57       ; Characters rendered on LCD (max 60)
CUR_COL     = $58       ; LCD text column (0..11)
CUR_ROW     = $59       ; LCD text row (0..4)
PREV_P3     = $5A       ; Previous P3 button latch (edge detection)
ROM_STATUS  = $5B       ; 0=boot, 1=generating, 2=done_idle
BUZZ_PITCH  = $5C       ; Timer 1 reload value for piezo blip
GLYPH_IDX   = $5D       ; Char index (ascii - $20)
GLYPH_ROW   = $5E       ; Scanline counter (0..5)
GLYPH_TMP   = $5F       ; Renderer scratch
GEN_LOG     = $60       ; $60..$7B (28B): generated token ID trace buffer
DRAW_XADDR  = $7C       ; XRAM low address ($80..$FB)
DRAW_XBNK   = $7D       ; XRAM bank (0 or 1)
DRAW_ODD    = $7E       ; 0 = even col (hi nibble), 1 = odd col (lo nibble)
DRAW_NIB    = $7F       ; Current 4-bit glyph row nibble
; $80..$BF (64B): Hardware CPU Stack (SP starts at $7F, grows upward)
; $C0..$FF (64B): Unused / free headroom

; --- WRAM BANK 1 ($00..$FF = 256 bytes): Dedicated SSM Neural Engine ---
B1_R0       = $00       ; Bank 1 indirect pointer R0 (input vector walk)
B1_R1       = $01       ; Bank 1 indirect pointer R1 (read/write helper)
B1_R2       = $02       ; Bank 1 indirect pointer R2 (unused)
B1_R3       = $03       ; Bank 1 indirect pointer R3 (unused)
DOT_ACC_L   = $04       ; 16-bit signed ternary dot accumulator (low)
DOT_ACC_H   = $05       ; 16-bit signed ternary dot accumulator (high)
DOT_IDX     = $06       ; Byte index within packed weight row (0..K/4-1)
DOT_K4      = $07       ; Packed weight byte count (K/4)
DOT_TRITS   = $08       ; Current packed byte (4 trits, LSB-first)
DOT_VAL     = $09       ; Current signed int8 activation @R0
DOT_TLEFT   = $0A       ; Remaining trits in current byte (4..1)
; $0B..$0F (5B): Reserved hot-loop scratch
; $10..$FF (240B): Dynamic SSM vectors (3*D + D_ff <= 240):
;   h[0] = $10 .. $10+D-1
;   h[1] = $10+D .. $10+2*D-1
;   x    = $10+2*D .. $10+3*D-1
;   tmp  = $10+3*D .. $10+3*D+D_ff-1

WEIGHTS_BASE = $2000    ; Fixed ROM base of ssm_weights.bin (<= 56 KB)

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
    .byte "VMU SSM 512B    "                ; $00..$0F: 16B VMS menu short desc
    .byte "2024 MinGRU SSM in 512B VMU WRAM" ; $10..$2F: 32B Dreamcast long desc
    .byte "ANACH-LAB", 0, 0, 0, 0, 0, 0, 0  ; $30..$3F: 16B app ID (NUL-padded)
    .word $0001                             ; $40..$41: 1 icon frame
    .word $0001                             ; $42..$43: animation speed
    .word $0000                             ; $44..$45: no graphic eyecatch
    .word $0000                             ; $46..$47: CRC-16 (patched by build_rom.py)
    .word $0000, $0000                      ; $48..$4B: payload size (patched by build_rom.py)
    .byte 0,0,0,0, 0,0,0,0, 0,0,0,0, 0,0,0,0, 0,0,0,0 ; $4C..$5F: 20B reserved

    .org $0260
    .include "icon_data.inc"                ; $0260..$027F palette + $0280..$047F 32x32 icon

; =============================================================================
; MAIN KERNEL CODE ($0480..$1FFF)
; =============================================================================
    .org $0480

start:
    mov #$00, IE                ; Disable interrupts for deterministic timing
    mov #$7F, SP                ; Reset hardware stack in Bank 0 ($80..$BF)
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

    ; Default interactive parameters: seed = $1998 (Dreamcast!), temp_mul = 2 (BAL)
    mov #$00, ROM_STATUS
    mov #$98, SEED_L
    mov #$19, SEED_H
    mov #$02, TEMP_MUL
    mov #$FF, PREV_P3

    ; Parse ssm_weights.bin 32-byte header at $2000 into Bank 0 config cache
    callf load_model_header

    ; Generate initial poem/fortune immediately on boot!
    callf run_generation

; --- Interactive Event Loop (P3 active-low: A=new, B=temp, L/R/U/D=seed) ---
main_idle_loop:
    mov #$02, ROM_STATUS
    callf draw_status_bar
    mov #$01, PCON              ; HALT CPU until button event / wake

poll_buttons:
    ld P3
    st TMP16_L                  ; current P3
    xor #$FF                    ; active-high pressed mask
    and PREV_P3                 ; newly pressed bits = (~cur) & prev
    st TMP16_H                  ; edge-triggered press mask
    ld TMP16_L
    st PREV_P3

    ld TMP16_H
    bz main_idle_loop

    ; Button A (bit 4): advance seed by +1 and generate new poem
    bp TMP16_H, 4, .btn_a
    ; Button B (bit 5): cycle temperature mode (2 -> 4 -> 1 -> 0 -> 2)
    bp TMP16_H, 5, .btn_b
    ; D-pad Right (bit 3): seed += 1
    bp TMP16_H, 3, .btn_right
    ; D-pad Left (bit 2): seed -= 1
    bp TMP16_H, 2, .btn_left
    ; D-pad Up (bit 0): seed += 16
    bp TMP16_H, 0, .btn_up
    ; D-pad Down (bit 1): seed -= 16
    bp TMP16_H, 1, .btn_down
    jmpf main_idle_loop

.btn_a:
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

.btn_up:
    ld SEED_L
    add #$10
    st SEED_L
    ld SEED_H
    addc #$00
    st SEED_H
    br .do_gen

.btn_down:
    ld SEED_L
    sub #$10
    st SEED_L
    ld SEED_H
    subc #$00
    st SEED_H
    br .do_gen

.btn_b:
    ; Cycle TEMP_MUL: 2 (BAL) -> 4 (LOW) -> 1 (WILD) -> 0 (GREEDY) -> 2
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
    jmpf main_idle_loop

; =============================================================================
; LOAD MODEL HEADER ($2000..$201F) -> Bank 0 Config & ROM Pointers
; =============================================================================
load_model_header:
    mov #<WEIGHTS_BASE, TRL
    mov #>WEIGHTS_BASE, TRH

    mov #$05, ACC               ; offset $05: L
    ldc
    st CFG_L

    mov #$06, ACC               ; offset $06: D
    ldc
    st CFG_D
    ror
    ror
    and #$3F
    st CFG_D4                   ; D / 4

    mov #$07, ACC               ; offset $07: D_ff
    ldc
    st CFG_DFF
    ror
    ror
    and #$3F
    st CFG_DFF4                 ; D_ff / 4

    mov #$08, ACC               ; offset $08: V
    ldc
    st CFG_V

    ; Compute dynamic Bank 1 vector offsets: h0=$10, h1=$10+D, x=$10+2D, tmp=$10+3D
    mov #$10, B1_H0
    mov #$10, ACC
    add CFG_D
    st B1_H1
    add CFG_D
    st B1_X
    add CFG_D
    st B1_TMP

    ; Load u16 LE offsets from header + WEIGHTS_BASE ($2000)
    ; off_vocab at $0A..$0B
    mov #$0A, ACC
    ldc
    st PTR_VOC_L
    mov #$0B, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_VOC_H

    ; off_luts at $0C..$0D -> SIGMOID (+0), TANH (+$100), EXP (+$200)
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

    ; off_emb at $0E..$0F
    mov #$0E, ACC
    ldc
    st PTR_EMB_L
    mov #$0F, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_EMB_H

    ; off_layers at $10..$11
    mov #$10, ACC
    ldc
    st PTR_LAY_L
    mov #$11, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_LAY_H

    ; off_lm_head at $12..$13
    mov #$12, ACC
    ldc
    st PTR_LM_L
    mov #$13, ACC
    ldc
    add #>WEIGHTS_BASE
    st PTR_LM_H
    ret

; =============================================================================
; RUN FULL SEQUENCE GENERATION (Seed -> MinGRU SSM -> 48x32 LCD + Piezo Blips)
; =============================================================================
run_generation:
    mov #$01, ROM_STATUS
    callf clear_lcd
    callf clear_hidden_states

    ; Initialize LFSR from SEED (ensure nonzero: 0 -> $ACE1)
    ld SEED_L
    st RNG_L
    ld SEED_H
    st RNG_H
    or RNG_L
    bnz .seed_ok
    mov #$E1, RNG_L
    mov #$AC, RNG_H
.seed_ok:
    mov #$00, CUR_TOK           ; Start with <BOS> = 0
    mov #$00, GEN_STEP
    mov #$00, CHAR_COUNT
    mov #$00, CUR_COL
    mov #$00, CUR_ROW
    callf draw_status_bar

.gen_loop:
    ; Blink FLASH access icon ON while streaming weights via LDC
    mov #$02, XBNK
    mov #$01, $184
    mov #$00, XBNK

    ; Run one full SSM forward + Top-4 sampling step -> updates CUR_TOK
    callf ssm_step

    ; Blink FLASH access icon OFF
    mov #$02, XBNK
    mov #$00, $184
    mov #$00, XBNK

    ; Record generated token in GEN_LOG[0..27] if room
    ld GEN_STEP
    be #28, .skip_log
    bp PSW, 7, .do_log          ; CY=1 means GEN_STEP < 28
    br .skip_log
.do_log:
    add #GEN_LOG
    st B0_R0
    ld CUR_TOK
    st @R0
.skip_log:
    inc GEN_STEP

    ; Stop on <EOS> (token 1)
    ld CUR_TOK
    be #$01, .gen_done

    ; Render token's 1..4 ASCII characters onto 48x32 LCD + piezo blips
    callf render_token
    ; Stop if screen full (CUR_ROW >= 5 or CHAR_COUNT >= 60 or GEN_STEP >= 60)
    ld CUR_ROW
    be #$05, .gen_done
    ld CHAR_COUNT
    be #60, .gen_done
    ld GEN_STEP
    be #60, .gen_done
    jmpf .gen_loop

.gen_done:
    ; Completion 2-note retro chime!
    mov #$B8, BUZZ_PITCH
    callf piezo_blip
    mov #$D4, BUZZ_PITCH
    callf piezo_blip
    ret

; =============================================================================
; ONE BIT-EXACT SSM STEP: CUR_TOK -> MinGRU + FFN Layers -> LM Head -> CUR_TOK
; =============================================================================
ssm_step:
    ; 1. Load token embedding x[0..D-1] = emb[CUR_TOK][0..D-1] into Bank 1
    callf load_embedding

    ; 2. Iterate over L layers (CUR_LAYER = 0 .. CFG_L-1)
    ld PTR_LAY_L
    st CUR_PTR_L
    ld PTR_LAY_H
    st CUR_PTR_H
    mov #$00, CUR_LAYER
    ld B1_H0
    st CUR_H_BASE

.layer_loop:
    ; 2a. Fused MinGRU Gate: W_z(D x D), W_h(D x D) -> update h[l] in-place
    callf run_mingru_gate

    ; 2b. Residual Output Projection: x[j] = clamp(x[j] + dot(W_o[j], h[l]), -127, 127)
    ld CUR_H_BASE
    st VEC_BASE
    ld CFG_D4
    st VEC_K4
    ld CFG_D
    st ROW_MAX
    callf run_matvec_add_x

    ; 2c. ReLU FFN Up Projection: tmp[m] = max(0, dot(W_up[m], x))
    callf run_ffn_up

    ; 2d. ReLU FFN Down Residual: x[j] = clamp(x[j] + dot(W_dn[j], tmp), -127, 127)
    ld B1_TMP
    st VEC_BASE
    ld CFG_DFF4
    st VEC_K4
    ld CFG_D
    st ROW_MAX
    callf run_matvec_add_x

    ; Next layer
    inc CUR_LAYER
    ld B1_H1
    st CUR_H_BASE
    ld CUR_LAYER
    bne CFG_L, .layer_loop

    ; 3. LM Head (streaming Top-4 logits) + Top-4 LFSR sampling -> CUR_TOK
    callf run_lm_head_and_sample
    ret

; =============================================================================
; BANK 1 HELPER: Clear h[0] and h[1] (2*D bytes starting at B1_H0)
; =============================================================================
clear_hidden_states:
    ld B1_H0
    st B                        ; B = start addr in Bank 1
    ld CFG_D
    add CFG_D
    st C                        ; C = 2*D bytes
    set1 PSW, 1                 ; Switch to Bank 1
    ld B
    st B1_R0
    ld C
    st DOT_IDX
.clr_h:
    mov #$00, @R0
    inc B1_R0
    dbnz DOT_IDX, .clr_h
    clr1 PSW, 1                 ; Back to Bank 0
    ret

; =============================================================================
; BANK 1 HELPER: Load embedding emb[CUR_TOK][0..D-1] -> Bank 1 x[0..D-1]
; =============================================================================
load_embedding:
    ; Offset = CUR_TOK * CFG_D (16-bit via MUL)
    ld CUR_TOK
    st C
    ld CFG_D
    st B
    mov #$00, ACC
    mul                         ; ACC = hi, C = lo
    st TMP16_H
    ld C
    add PTR_EMB_L
    st TRL
    ld TMP16_H
    addc PTR_EMB_H
    st TRH

    ld B1_X
    st B                        ; dest addr in Bank 1
    ld CFG_D
    st C                        ; count D
    set1 PSW, 1                 ; Switch to Bank 1
    ld B
    st B1_R0
    mov #$00, DOT_IDX
    ld C
    st DOT_K4
.emb_loop:
    ld DOT_IDX
    ldc
    st @R0
    inc B1_R0
    inc DOT_IDX
    ld DOT_IDX
    bne DOT_K4, .emb_loop
    clr1 PSW, 1                 ; Back to Bank 0
    ret

; =============================================================================
; BANK 1 SCALAR ACCESS HELPERS (Safe across Bank 0 <-> Bank 1)
; =============================================================================
; read_b1_byte: input B = Bank 1 addr -> output ACC = byte value
read_b1_byte:
    set1 PSW, 1
    ld B
    st B1_R1
    ld @R1
    clr1 PSW, 1
    ret

; write_b1_byte: input B = Bank 1 addr, ACC = value to store
write_b1_byte:
    st C                        ; preserve value in SFR C
    set1 PSW, 1
    ld B
    st B1_R1
    ld C
    st @R1
    clr1 PSW, 1
    ret

; =============================================================================
; HOT INNER LOOP: dot_ternary_row
; Inputs:
;   TRH:TRL  = ROM address of packed ternary weight row (K/4 bytes)
;   VEC_BASE = Bank 1 address of input vector (K bytes, i8)
;   VEC_K4   = K / 4 (<= 16)
; Outputs (in Bank 0):
;   B = acc_hi, C = acc_lo (signed 16-bit ternary dot product)
;   TRH:TRL unchanged (caller advances by K/4)
; =============================================================================
dot_ternary_row:
    ld VEC_BASE
    st B                        ; pass VEC_BASE via SFR B
    ld VEC_K4
    st C                        ; pass K/4 via SFR C
    set1 PSW, 1                 ; === ENTER BANK 1 (ZERO BANK SWITCHES IN LOOP) ===
    ld B
    st B1_R0
    ld C
    st DOT_K4
    mov #$00, DOT_ACC_L
    mov #$00, DOT_ACC_H
    mov #$00, DOT_IDX

.byte_loop:
    ld DOT_IDX
    ldc                         ; ACC = ROM[TRH:TRL + DOT_IDX] (2 cycles!)
    bnz .do_trits               ; Non-zero byte -> process 4 unrolled trits
    ld B1_R0                    ; Fast-path: 4 zero trits in ~10 cycles!
    add #$04
    st B1_R0
    jmpf .byte_next
.do_trits:
    st DOT_TRITS

    ; --- Unrolled Trit 0 (bits 1:0: 00=0, 01=+1, 10=-1, 11=0) ---
    bp DOT_TRITS, 0, .t0_b0
    bn DOT_TRITS, 1, .t0_end    ; 00 -> 0 (4 cycles!)
    ld @R0                      ; 10 -> -1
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
    bp DOT_TRITS, 1, .t0_end    ; 11 -> 0
    ld @R0                      ; 01 -> +1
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

    ; --- Unrolled Trit 1 (bits 3:2) ---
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

    ; --- Unrolled Trit 2 (bits 5:4) ---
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

    ; --- Unrolled Trit 3 (bits 7:6) ---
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

    ; Return 16-bit signed accumulator in SFRs {B, C}
    ld DOT_ACC_H
    st B
    ld DOT_ACC_L
    st C
    clr1 PSW, 1                 ; === EXIT BANK 1 ===
    ret

; =============================================================================
; SCALE, ADD BIAS & CLAMP 16-BIT SIGNED ACCUMULATOR TO INT8 [-127, 127]
; Inputs (Bank 0): {B, C} = signed 16-bit acc, MAT_SC, MAT_SH, DOT_BIAS
; Output: ACC = DOT_RES = clamp(val + bias, -127, 127)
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
    ; Unsigned 16x8->24 hardware MUL: {ACC=mag_hi, C=mag_lo} * B=MAT_SC -> {B, ACC, C}
    ld B
    st TMP16_H
    ld MAT_SC
    st B
    ld TMP16_H
    mul                         ; prod >> 8 is immediately in {B, ACC}!
    st C                        ; preserve prod[15:8] in C before loading MAT_SH

    ; Shift unsigned 16-bit {B, C} right by MAT_SH (0..7)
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
    st C                        ; {B, C} = unsigned 16-bit q
.shift_skip:
    ld DOT_SIGN
    bz .apply_bias
    ; Negate 16-bit {B, C} -> signed val = -q
    mov #$00, ACC
    sub C
    st C
    mov #$00, ACC
    subc B
    st B

.apply_bias:
    ; {B, C} += sign_ext(DOT_BIAS)
    ld C
    add DOT_BIAS
    st C
    ld B
    addc #$00
    bn DOT_BIAS, 7, .bias_pos
    dec ACC
.bias_pos:
    st B

; Fall through to clamp_i16_to_i7 (clamps signed 16-bit {B, C} to [-127, +127])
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
    be #$81, .clamp_done        ; Sets CY=1 iff C < $81 (i.e. <= -128)
    bp PSW, 7, .ret_n127
    br .clamp_done
.ret_n127:
    mov #$81, ACC

.clamp_done:
    st DOT_RES
    ret

; =============================================================================
; POINTER UTILITY: parse_matrix_meta
; Given CUR_PTR = start of M x K matrix block, ROW_MAX = M, VEC_K4 = K/4:
;   - Sets AUX_PTR = b_ptr = CUR_PTR + M*(K/4)
;   - Loads MAT_SC = ROM[b_ptr + M], MAT_SH = ROM[b_ptr + M + 1] - 8
;   - Sets TMP16 = next_matrix = b_ptr + M + 2
; =============================================================================
parse_matrix_meta:
    ld ROW_MAX
    st C
    ld VEC_K4
    st B
    mov #$00, ACC
    mul                         ; {ACC, C} = M * (K/4)
    st TMP16_H
    ld C
    add CUR_PTR_L
    st AUX_PTR_L
    ld TMP16_H
    addc CUR_PTR_H
    st AUX_PTR_H

    ; Read scale & shift at AUX_PTR + ROW_MAX
    ld AUX_PTR_L
    st TRL
    ld AUX_PTR_H
    st TRH
    ld ROW_MAX
    ldc
    st MAT_SC
    ld ROW_MAX
    inc ACC
    ldc
    sub #$08
    st MAT_SH

    ; TMP16 = AUX_PTR + ROW_MAX + 2 (start of next matrix block)
    ld ROW_MAX
    add #$02
    add AUX_PTR_L
    st TMP16_L
    ld AUX_PTR_H
    addc #$00
    st TMP16_H
    ret

; =============================================================================
; FUSED MINGRU GATE (In-place update on h[CUR_LAYER], zero extra vector RAM!)
; Consumes W_z(D x D) and W_h(D x D) starting at CUR_PTR, leaves CUR_PTR at W_o
; =============================================================================
run_mingru_gate:
    ld B1_X
    st VEC_BASE
    ld CFG_D4
    st VEC_K4
    ld CFG_D
    st ROW_MAX

    ; Parse W_z metadata (CUR_PTR = W_z)
    callf parse_matrix_meta
    ld AUX_PTR_L
    st BZ_PTR_L
    ld AUX_PTR_H
    st BZ_PTR_H
    ld MAT_SC
    st SC_Z
    ld MAT_SH
    st SH_Z

    ; Save W_z start in CUR_PTR, parse W_h starting at TMP16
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
    ; Push next_matrix (W_o) onto stack, restore CUR_PTR = W_z
    pop TRH                     ; old W_z hi
    pop TRL                     ; old W_z lo
    push TMP16_L                ; save W_o lo
    push TMP16_H                ; save W_o hi
    ld TRL
    st CUR_PTR_L
    ld TRH
    st CUR_PTR_H

    mov #$00, ROW_IDX

.mg_row_loop:
    ; 1. pre_z = dot(W_z[i], x)
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    callf dot_ternary_row       ; {B, C} = acc
    ; Load bias b_z[i]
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

    ; 2. pre_h = dot(W_h[i], x)
    ld WH_PTR_L
    st TRL
    ld WH_PTR_H
    st TRH
    callf dot_ternary_row       ; {B, C} = acc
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

    ; 3. z = SIGMOID_LUT[pre_z ^ $80], ht = TANH_LUT[pre_h ^ $80]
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

    ; 4. Read h[l][i] from Bank 1
    ld CUR_H_BASE
    add ROW_IDX
    st B
    callf read_b1_byte
    st GATE_H

    ; 5. Branchless unsigned hardware MUL MinGRU update:
    ;    h_new = (((255 - z)*(h^$80) + z*(ht^$80) + 128) >> 8) ^ $80
    mov #$FF, ACC
    sub GATE_Z
    st B
    ld GATE_H
    xor #$80
    st C
    mov #$00, ACC
    mul                         ; ACC = hi1, C = lo1
    st MUL_HI1
    ld C
    st MUL_LO1

    ld GATE_Z
    st B
    ld GATE_HT
    xor #$80
    st C
    mov #$00, ACC
    mul                         ; ACC = hi2, C = lo2
    st MUL_HI2
    ld C
    add MUL_LO1
    st MUL_LO2
    ld MUL_HI2
    addc MUL_HI1
    st MUL_HI2

    ld MUL_LO2
    add #$80                    ; +128 rounding
    ld MUL_HI2
    addc #$00
    xor #$80                    ; back to signed i8

    ; Write updated h[l][i] to Bank 1
    st GATE_H
    ld CUR_H_BASE
    add ROW_IDX
    st B
    ld GATE_H
    callf write_b1_byte

    ; Advance W_z and W_h row pointers by CFG_D4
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
    ; Restore CUR_PTR = W_o from stack
    pop CUR_PTR_H
    pop CUR_PTR_L
    ret

; =============================================================================
; RESIDUAL MATVEC INTO x: x[j] = clamp(x[j] + dot(W[j], VEC_BASE), -127, 127)
; Used for both W_o(D x D, h[l]) and W_dn(D x D_ff, tmp). Advances CUR_PTR!
; =============================================================================
run_matvec_add_x:
    callf parse_matrix_meta
    push TMP16_L                ; save next matrix pointer
    push TMP16_H
    mov #$00, ROW_IDX

.rx_loop:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    callf dot_ternary_row       ; {B, C} = acc

    ld AUX_PTR_L
    st TRL
    ld AUX_PTR_H
    st TRH
    ld ROW_IDX
    ldc
    st DOT_BIAS
    callf scale_and_bias_dot    ; DOT_RES = dot (i8)

    ; Read x[j] from Bank 1, add signed 16-bit (x[j] + DOT_RES), clamp to [-127, 127]
    ld B1_X
    add ROW_IDX
    st B
    callf read_b1_byte          ; ACC = x[j] (i8)
    st TMP16_L                  ; save x[j]
    ; Sign-extend x[j] into {B, C}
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
    callf clamp_i16_to_i7       ; ACC = clamped i8

    st DOT_RES
    ld B1_X
    add ROW_IDX
    st B
    ld DOT_RES
    callf write_b1_byte

    ; Advance weight row pointer by VEC_K4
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
; Advances CUR_PTR to W_dn!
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
    callf scale_and_bias_dot    ; ACC = DOT_RES (i8)

    ; ReLU: if negative (bit 7 set), clamp to 0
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
; STREAMING LM HEAD (V x D) -> SORTED TOP-4 -> TOP-4 LFSR SAMPLER -> CUR_TOK
; Zero V-sized RAM buffer! Zero 16-bit DIV!
; =============================================================================
run_lm_head_and_sample:
    ld PTR_LM_L
    st CUR_PTR_L
    ld PTR_LM_H
    st CUR_PTR_H
    ld B1_X
    st VEC_BASE
    ld CFG_D4
    st VEC_K4
    ld CFG_V
    st ROW_MAX
    callf parse_matrix_meta

    ; Init top-4 to (tok=$FF, logit=-128=$80)
    mov #$FF, TOP_TOK0
    mov #$FF, TOP_TOK1
    mov #$FF, TOP_TOK2
    mov #$FF, TOP_TOK3
    mov #$80, TOP_LOG0
    mov #$80, TOP_LOG1
    mov #$80, TOP_LOG2
    mov #$80, TOP_LOG3

    mov #$00, ROW_IDX

.lm_loop:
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
    callf scale_and_bias_dot    ; ACC = logit (i8)

    st CAND_LOG
    ld ROW_IDX
    st CAND_TOK
    callf insert_top4

    ld CUR_PTR_L
    add VEC_K4
    st CUR_PTR_L
    ld CUR_PTR_H
    addc #$00
    st CUR_PTR_H

    inc ROW_IDX
    ld ROW_IDX
    be CFG_V, .lm_done
    jmpf .lm_loop

.lm_done:
    ; Greedy mode (TEMP_MUL == 0): pick TOP_TOK0 without advancing LFSR
    ld TEMP_MUL
    bnz .do_sample
    ld TOP_TOK0
    st CUR_TOK
    ret

.do_sample:
    ; 16-bit Galois LFSR step: rng = (rng >> 1) ^ (0xB400 if lsb else 0)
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

    ; Compute w[k] = EXP_LUT[min(255, (TOP_LOG0 - TOP_LOG[k]) * TEMP_MUL)]
    ld PTR_EXP_L
    st TRL
    ld PTR_EXP_H
    st TRH
    mov #$00, TOP_SUM
    mov #$00, ROW_IDX           ; k = 0..3

.w_loop:
    ld ROW_IDX
    add #TOP_LOG0
    st B0_R0
    ld TOP_LOG0
    sub @R0                     ; unsigned diff in 0..254
    st TMP16_L

    ; Multiply by TEMP_MUL in {1, 2, 4} with saturation at 255
    ld TEMP_MUL
    be #$01, .scale_ok
    ; x2
    clr1 PSW, 7
    ld TMP16_L
    rolc
    bn PSW, 7, .x2_ok
    mov #$FF, ACC
.x2_ok:
    st TMP16_L
    ld TEMP_MUL
    be #$02, .scale_ok
    ; x4
    clr1 PSW, 7
    ld TMP16_L
    rolc
    bn PSW, 7, .x4_ok
    mov #$FF, ACC
.x4_ok:
    st TMP16_L

.scale_ok:
    ld TMP16_L
    ldc                         ; ACC = EXP_LUT[diff_scaled] (0..63)
    st TMP16_H
    ld ROW_IDX
    add #TOP_W0
    st B0_R0
    ld TMP16_H
    st @R0
    add TOP_SUM
    st TOP_SUM

    inc ROW_IDX
    ld ROW_IDX
    bne #$04, .w_loop

    ; thresh = ((RNG_L) * TOP_SUM) >> 8 using 8x8 hardware MUL!
    ld RNG_L
    st C
    ld TOP_SUM
    st B
    mov #$00, ACC
    mul                         ; ACC = (RNG_L * TOP_SUM) >> 8
    st TOP_THRESH

    ; Pick first k in 0..3 with cum > TOP_THRESH (i.e., TOP_THRESH < cum)
    mov #$00, TMP16_L           ; cum = 0
    mov #$00, ROW_IDX           ; k = 0
.pick_loop:
    ld ROW_IDX
    add #TOP_W0
    st B0_R0
    ld TMP16_L
    add @R0
    st TMP16_L                  ; cum += w[k]

    ; Check if TOP_THRESH < cum (BNE sets CY=1 iff ACC < operand)
    ld TOP_THRESH
    bne TMP16_L, .chk_lt
    br .pick_next               ; equal -> not strictly greater
.chk_lt:
    bp PSW, 7, .picked          ; CY=1 -> TOP_THRESH < cum -> PICKED!
.pick_next:
    inc ROW_IDX
    ld ROW_IDX
    bne #$03, .pick_loop        ; fallback to k=3 if somehow reached

.picked:
    ld ROW_IDX
    add #TOP_TOK0
    st B0_R0
    ld @R0
    st CUR_TOK
    ret

; =============================================================================
; INSERT (CAND_TOK, CAND_LOG) INTO SORTED TOP-4 (Strictly > displaces -> lower tok wins ties)
; =============================================================================
insert_top4:
    ; Signed compare helper: a > b iff (b ^ $80) < (a ^ $80)
    ld CAND_LOG
    xor #$80
    st TMP16_L                  ; cand_u = CAND_LOG ^ $80

    ; Quick reject if cand_u <= TOP_LOG3 ^ $80
    ld TOP_LOG3
    xor #$80
    bne TMP16_L, .chk3
    ret
.chk3:
    bp PSW, 7, .ins_at_least_3  ; CY=1 -> top3_u < cand_u -> cand > top3!
    ret

.ins_at_least_3:
    ; Check slot 2
    ld TOP_LOG2
    xor #$80
    bne TMP16_L, .chk2
    br .put3
.chk2:
    bp PSW, 7, .ins_at_least_2
.put3:
    ld CAND_TOK
    st TOP_TOK3
    ld CAND_LOG
    st TOP_LOG3
    ret

.ins_at_least_2:
    ; Shift 2 -> 3
    ld TOP_TOK2
    st TOP_TOK3
    ld TOP_LOG2
    st TOP_LOG3

    ; Check slot 1
    ld TOP_LOG1
    xor #$80
    bne TMP16_L, .chk1
    br .put2
.chk1:
    bp PSW, 7, .ins_at_least_1
.put2:
    ld CAND_TOK
    st TOP_TOK2
    ld CAND_LOG
    st TOP_LOG2
    ret

.ins_at_least_1:
    ; Shift 1 -> 2
    ld TOP_TOK1
    st TOP_TOK2
    ld TOP_LOG1
    st TOP_LOG2

    ; Check slot 0
    ld TOP_LOG0
    xor #$80
    bne TMP16_L, .chk0
    br .put1
.chk0:
    bp PSW, 7, .put0
.put1:
    ld CAND_TOK
    st TOP_TOK1
    ld CAND_LOG
    st TOP_LOG1
    ret

.put0:
    ; Shift 0 -> 1, insert at 0
    ld TOP_TOK0
    st TOP_TOK1
    ld TOP_LOG0
    st TOP_LOG1
    ld CAND_TOK
    st TOP_TOK0
    ld CAND_LOG
    st TOP_LOG0
    ret

; =============================================================================
; TOKEN -> 4x6 LCD RENDERER (XRAM Bank 0 & 1) + PIEZO TEXT BLIPS
; =============================================================================
render_token:
    ; ptr = PTR_VOC + CUR_TOK * 4
    ld CUR_TOK
    st C
    mov #$04, B
    mov #$00, ACC
    mul                         ; {ACC, C} = CUR_TOK * 4
    st TMP16_H
    ld C
    add PTR_VOC_L
    st CUR_PTR_L
    ld TMP16_H
    addc PTR_VOC_H
    st CUR_PTR_H

    mov #$00, ROW_IDX           ; char index 0..3 within token

.tok_char_loop:
    ld CUR_PTR_L
    st TRL
    ld CUR_PTR_H
    st TRH
    ld ROW_IDX
    ldc                         ; ACC = ASCII char (0 = end of token)
    bz .tok_done

    ; Check newline ($0A)
    be #$0A, .do_newline

    ; Wrap if CUR_COL >= 12
    ld CUR_COL
    bne #12, .col_ok
    mov #$00, CUR_COL
    inc CUR_ROW
.col_ok:
    ld CUR_ROW
    be #$05, .tok_done
    ld CHAR_COUNT
    be #60, .tok_done

    ; Reload char and draw it
    ld ROW_IDX
    ldc
    st TMP16_L                  ; save ASCII char for pitch + draw
    callf draw_ascii_char

    ; Piezo text blip (subtle musical pitch derived from ASCII char)
    ld TMP16_L
    be #$20, .no_space_blip     ; quiet on spaces!
    and #$1F
    add #$C4
    st BUZZ_PITCH
    callf piezo_blip
.no_space_blip:
    inc CUR_COL
    inc CHAR_COUNT
    br .tok_next

.do_newline:
    mov #$00, CUR_COL
    inc CUR_ROW
    ld CUR_ROW
    be #$05, .tok_done

.tok_next:
    inc ROW_IDX
    ld ROW_IDX
    bne #$04, .tok_char_loop

.tok_done:
    ret

; =============================================================================
; DRAW ONE 4x6 ASCII GLYPH AT (CUR_COL 0..11, CUR_ROW 0..4) INTO XRAM
; Input: ACC = ASCII character ($20..$5F; lowercase auto-folded to uppercase)
; =============================================================================
draw_ascii_char:
    ; Fold lowercase 'a'..'z' ($61..$7A) -> 'A'..'Z' ($41..$5A)
    st GLYPH_IDX
    be #$61, .fold_lc
    bp PSW, 7, .chk_lo          ; < $61 -> not lowercase
.fold_lc:
    ld GLYPH_IDX
    sub #$20
    st GLYPH_IDX
.chk_lo:
    ld GLYPH_IDX
    sub #$20
    bn PSW, 7, .idx_ok          ; CY=0 -> >= $20
    mov #$00, ACC               ; fallback to space
.idx_ok:
    and #$3F                    ; clamp 0..63
    st GLYPH_IDX

    ; Odd column flag: DRAW_ODD = CUR_COL & 1
    ld CUR_COL
    and #$01
    st DRAW_ODD

    ; Compute glyph ROM pointer = FONT_4X6 + GLYPH_IDX * 3 -> AUX_PTR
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

    ; Starting pixel y = CUR_ROW * 6 -> GLYPH_TMP
    ld CUR_ROW
    st C
    mov #$06, B
    mov #$00, ACC
    mul
    ld C
    st GLYPH_TMP                ; current y (0..29)

    mov #$00, GLYPH_ROW         ; dy = 0..5

.row6_loop:
    ; Fetch packed font byte at AUX_PTR + (dy >> 1)
    ld AUX_PTR_L
    st TRL
    ld AUX_PTR_H
    st TRH
    ld GLYPH_ROW
    ror
    and #$03
    ldc
    ; Even dy -> high nibble (>> 4); odd dy -> low nibble (& $0F)
    bp GLYPH_ROW, 0, .use_lo_nib
    ror
    ror
    ror
    ror
.use_lo_nib:
    and #$0F
    st DRAW_NIB

    ; Compute XRAM bank & address for pixel row y = GLYPH_TMP
    ld GLYPH_TMP
    mov #$00, DRAW_XBNK
    bn ACC, 4, .y_top           ; y < 16 -> bank 0
    mov #$01, DRAW_XBNK         ; y >= 16 -> bank 1
.y_top:
    and #$0F                    ; row = y & 15
    st TMP16_H
    ; base = ((row >> 1) << 4) + ((row & 1) ? 6 : 0) + (CUR_COL >> 1) + $80
    and #$0E                    ; (row >> 1) << 1
    rol
    rol
    rol                         ; ((row >> 1) << 4)
    st DRAW_XADDR
    bn TMP16_H, 0, .even_y
    ld DRAW_XADDR
    add #$06
    st DRAW_XADDR
.even_y:
    ld CUR_COL
    ror
    and #$07                    ; col >> 1 (0..5)
    add DRAW_XADDR
    add #$80
    st DRAW_XADDR

    ; Write nibble into XRAM via @R2 (SFR $100 + R2)
    ld DRAW_XBNK
    st XBNK
    ld DRAW_XADDR
    st B0_R2
    ld DRAW_ODD
    bnz .write_odd_col

    ; Even column -> upper nibble (bits 7..4)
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
    ; Odd column -> lower nibble (bits 3..0)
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
; DRAW BOTTOM 2-PIXEL STATUS BAR (Rows 30 & 31 in XRAM Bank 1: $1F0..$1FB)
; Shows subtle dotted divider + temperature mode indicator + seed ticks!
; =============================================================================
draw_status_bar:
    mov #$01, XBNK
    ; Row 30 ($1F0..$1F5): subtle dotted separator line
    mov #$AA, $1F0
    mov #$AA, $1F1
    mov #$AA, $1F2
    mov #$AA, $1F3
    mov #$AA, $1F4
    mov #$AA, $1F5
    ; Row 31 ($1F6..$1FB): left=temp mode bar, right=seed low byte binary dots
    mov #$00, $1F7
    mov #$00, $1F8
    mov #$00, $1F9
    ld SEED_H
    st $1FA
    ld SEED_L
    st $1FB
    ; Temp indicator at $1F6: GRDY=$80, LOW=$C0, BAL=$E0, WILD=$F0
    ld TEMP_MUL
    be #$00, .sb_t0
    be #$04, .sb_t4
    be #$02, .sb_t2
    mov #$F0, $1F6
    br .sb_done
.sb_t0:
    mov #$80, $1F6
    br .sb_done
.sb_t4:
    mov #$C0, $1F6
    br .sb_done
.sb_t2:
    mov #$E0, $1F6
.sb_done:
    mov #$00, XBNK
    ret

; =============================================================================
; PIEZO BUZZER SHORT BLIP (Timer 1 PWM: T1LR = BUZZ_PITCH, 50% duty cycle)
; =============================================================================
piezo_blip:
    ld BUZZ_PITCH
    st T1LR
    ; 50% duty cycle: T1LC = (256 + T1LR) / 2 = $80 + (T1LR >> 1)
    ror
    and #$7F
    add #$80
    st T1LC
    mov #$40, T1CNT             ; T1LRUN = 1 (piezo ON)
    ; ~300 cycle (~3 ms at 100 kHz) subtle blip
    mov #75, TMP16_H
.blip_wait:
    nop
    dbnz TMP16_H, .blip_wait
    mov #$00, T1CNT             ; T1LRUN = 0 (piezo OFF)
    ret

; =============================================================================
; 4x6 BITMAP FONT TABLE (192 bytes)
; =============================================================================
    .include "font_4x6.inc"

; =============================================================================
; END OF KERNEL (Must remain <= $2000; ssm_weights.bin appended at $2000)
; =============================================================================
KERNEL_END:
